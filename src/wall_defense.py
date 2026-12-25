"""Local interception for a formation already guarding an elevated wall.

A defender's paid post remains its objective. Use ordinary SM5 orders and
body target selection, never change team identity or manufacture a hit.
"""
from functools import lru_cache
from math import dist
from dataclasses import dataclass

from wall_targets import tiles, REGIONS
from retreat_route import exits
from retreat_speed import point, word


@lru_cache(maxsize=18)
def sections(area):
    """Connected wall walks. Do not jump a missing span or use the street below."""
    from campaign import split,read_record
    wall=tiles(area)
    if not wall:return {}
    terrain=split(read_record(177+area))[2]
    regions={p:terrain[5*(p[0]+96*p[1])+1-layer] for p,layer in wall.items()}
    edges=exits(area)
    walks={}
    for here in wall:
        if here in walks:continue
        seen={here}
        queue=[here]
        for x,z in queue:
            node=regions[x,z]
            for dest in ((x+1,z),(x-1,z),(x,z+1),(x,z-1)):
                if dest not in wall or dest in seen:continue
                other=regions[dest]
                if node!=other and ((node,other) not in edges or (other,node) not in edges):continue
                queue.append(dest)
                seen.add(dest)
        span=frozenset(seen)
        for dest in span:walks[dest]=span
    return walks


def on_wall(scene,walk,q,point=None):
    """Test projection and the live region. Overhead crossings have two layers."""
    if not walk:return False
    x,_,z=(q.x,q.y,q.z) if point is None else point
    if not (0<x<96000 and 0<z<96000):return False
    tile=int(x//1000),int(z//1000)
    if tile not in walk:return False
    node=getattr(q,'node',0)
    if tiles(scene.area)[tile] or 0<node<128:
        return node in REGIONS[scene.area]
    return True


def _tile(x,z):
    return int(x//1000),int(z//1000)


def _post(row,walk,here):
    if not row or len(row)!=144 or not row[120]&1:return
    kind=word(row,108)
    if kind in (0,1,2,6):return here
    if kind==5 and word(row,112)==5:
        # Native destination type 5 also represents ordered movement (4).
        if word(row,104)==4:return
        goal=point(row,32)
        if goal in walk:return goal


def defending(field,groups,cmd,players):
    """Match wall posts, including scripted defensive orders and captains."""
    from balance import is_general
    scene=field.scene
    cmd.wall_posts={}
    layout=sections(getattr(scene,'area',None))
    if not layout:return {}
    orders=field.march.march_orders
    excluded=set(players).union(cmd.withdrawing,cmd.retreat_preparing,cmd.concealed,
        cmd.controls,getattr(cmd.focus,'missions',()),cmd.no_attack)
    defenders={}
    anchors={}
    for q in groups.values():
        i=q.owner
        if (i in excluded or q.sub or not q.count or not q.leader or cmd.locked(q)
                or q.slot in cmd.discord_targets or q.kind in (21,22,23,24)):continue
        here=_tile(q.x,q.z)
        walk=layout.get(here)
        if not on_wall(scene,walk,q):continue
        if 36<=i<60 and q.role==369:
            anchors[i]=walk
            continue
        if (not is_general(q) or q.observed is not None and q.observed<=0
                or i in getattr(scene,'linked',{})):continue
        row=orders.get(i)
        goal=_post(row,walk,here)
        if goal is None:
            # Continue actor acquisition while the native intercept runs.
            if row and word(row,108)==3 and any(d.owner==word(row,96) and not d.sub
                    and d.count and d.team!=q.team and on_wall(scene,walk,d) for d in groups.values()):
                anchors[i]=walk
            continue
        anchors[i]=walk
        cmd.wall_posts[i]=(q.slot,q.role,*goal)
    for j,q in groups.items():
        walk=anchors.get(q.owner)
        if (walk and q.count and j not in cmd.discord_targets and q.kind not in (21,22,23,24)
                and on_wall(scene,walk,q)):
            defenders[j]=walk
    return defenders


@dataclass(frozen=True)
class Post:
    token: str
    side: int
    role: int
    slot: int
    tile: tuple
    resume: tuple
    active: tuple
    frame: int


def _deck(c,walk,q):
    b=c.b
    tile=int(q.x),int(q.z)
    if tile not in walk:return False
    # The X/Z footprint of a rising ladder climber can already be over the
    # walk. Its live squad is still in the lower region until it dismounts.
    live=getattr(c.sight,'squad_nodes',{}).get(q.slot)
    if live is not None:return live in REGIONS[b.scene.area]
    if tiles(b.scene.area)[tile]:
        node=b.read(b.roster-0x2b8+0x5020+616*q.slot+72,4)
        return bool(node and len(node)==4 and word(node,0) in REGIONS[b.scene.area])
    return True


def _contact(c,i,post,state,human):
    from march_contact import chief,withdrawing
    from factions import hostile_army
    from orders import hold,attack
    b=c.b
    q=chief(c,i)
    walk=sections(b.scene.area)[post.tile]
    if not q or q.slot!=post.slot or not _deck(c,walk,q):return
    options=[]
    for j in hostile_army(b,post.side):
        if j in human or j in c.hidden or withdrawing(c,state,j) or j not in b.units:continue
        for d in c.sight.units.get(j,()):
            if not _deck(c,walk,d):continue
            if not c.sight.spotted(d.team,(d.x,d.z),d.y,observer_side=post.side):continue
            gap=dist((d.x,d.z),(q.x,q.z))
            options.append((gap,j,d.slot,d))
    if not options:return
    _,j,_,d=min(options)
    # An order to attack a leader still below his troops would lead the
    # defender back down the stairs. Meet the advancing squad on its deck.
    if chief(c,j)==d and c.visible(j,post.side):
        return tuple(attack(i,j))
    tile=int(d.x),int(d.z)
    return tuple(hold(i,*tile,upper=tiles(b.scene.area)[tile]))


def _matches(row,order):
    if not row or word(row,108)!=order[3]:return False
    if order[3]==3:return word(row,96)==order[5]
    return word(row,112)==5 and word(row,104)!=4 and point(row,32)==tuple(order[9:11])


def _free(c,i,post,state,human):
    from factions import native_side
    return (post.token==c.token and i in c.b.units and i not in human
            and c.b.roles.get(i)==post.role and native_side(i)==post.side
            and not c._cannot_attack(i,state)
            and not any(i in getattr(c,key,()) for key in ('assignments','busy','plans','targets',
                'storming','storm_capture','trap_requests','assaults','relief')))


def intercept(c,status):
    """A local reaction, subordinate to a fresh command or story takeover."""
    from factions import native_side,own_bases
    from orders import hold,guard,shortname,Offline
    from march_contact import chief,order_row
    from story_ai import players
    from dataclasses import replace
    b=c.b
    state=c.status
    guards=getattr(c,'wall_guards',{})
    waiting=state.get('wall_posts',{})
    if (not (waiting or guards) or not c.token or b.pending or c.inflight or c.jobs
            or not c.sight or not b.frame or not hasattr(b,'read')):return
    def fresh(s):
        return s.get('token')==c.token and abs(b.frame-s.get('frame',-60))<=60
    if not fresh(state):return
    human=players(b)
    if human is None:return
    c.wall_guards=guards
    # Resolve current attacks before scanning for new ones, in particular
    # when the target has just moved through a gate or fallen from the wall.
    for i in dict.fromkeys((*guards,*map(int,waiting))):
        row=order_row(b,i)
        if row is None:continue
        post=guards.get(i)
        if post:
            if not _free(c,i,post,state,human):
                guards.pop(i,None)
                continue
            # A defeated officer can release SM5's order before the next
            # panel update. Restore only an idle row after a confirmed loss.
            released=(row and post.active[3]==3 and word(row,108) in (0,1,2)
                      and post.active[5] not in b.units)
            if not released and not _matches(row,post.active):
                if b.frame-post.frame>=60:guards.pop(i,None)
                continue
        else:
            slot,role,x,z=waiting.get(str(i),waiting.get(i))
            side=native_side(i)
            tile=x,z
            walk=sections(b.scene.area).get(tile)
            if not walk or side is None or i in human:continue
            src=chief(c,i)
            if not src or src.slot!=slot or _post(row,walk,(int(src.x),int(src.z)))!=tile:continue
            resume=tuple(hold(i,x,z,upper=tiles(b.scene.area)[tile]))
            march=c.marches.get(i)
            if march:
                if not march.defense or march.goal!=tile or march.contact:continue
                resume=march.defense
            if word(row,108)==6:
                site=row[129]
                if site not in own_bases(b,side):continue
                resume=tuple(guard(i,site))
            post=Post(c.token,side,role,slot,tile,resume,(),b.frame)
            if not _free(c,i,post,state,human):continue
        d=chief(c,i)
        if not d or d.slot!=post.slot:
            guards.pop(i,None)
            continue
        contact=_contact(c,i,post,state,human)
        if (not contact and not post.active) or contact==post.active:continue
        action=contact or post.resume
        if not post.active and _matches(row,action):continue
        if action[3]==6 and action[7] not in own_bases(b,post.side):
            guards.pop(i,None)
            continue
        def confirm():
            c.refresh_sight()
            now=status(b)
            p=players(b)
            current=order_row(b,i)
            if (not c.sight or p is None or not fresh(now) or not _free(c,i,post,now,p)
                    or not current or row[88:116]!=current[88:116]
                    or word(row,108)!=3 and row[32:44]!=current[32:44]):
                return False
            src=chief(c,i)
            return bool(src and src.slot==post.slot and _contact(c,i,post,now,p)==contact)
        label='城牆迎擊' if contact else '返回城防'
        try:
            if b.issue(i,list(action),shortname(i)+' '+label,check=confirm) is not False:
                if contact:
                    guards[i]=replace(post,active=contact,frame=b.frame)
                    c.marches.pop(i,None)
                else:
                    guards.pop(i,None)
                c.states[i]=label
        except Offline:
            pass
        return
