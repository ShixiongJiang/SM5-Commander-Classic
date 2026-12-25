"""Choose a reachable nearby opponent at a free native decision or handoff.

The game's active opponent is +72 and its suggested candidate is +76.
Never clear the active pointer, start a swing, or rewrite an army order.
"""
import actor_layout as slots_tc
from dataclasses import dataclass
from itertools import chain as combine
from math import dist
from struct import Struct

from balance import RANGED, is_general, is_officer, troop_type
from combat_horses import ACTORS, LINK, POSITION, U
from ladder_ai import IDLE, NONE
from stratagems import followers
from vision import clear_path, gate_limit, read_gates
from retreat_route import siege_gates

STALL = 60   # More than two complete 24-frame decision windows.
OFFICER_STALL = 36
OFFICER_RANGE = 400  # Physical contact, including withdrawal and skill checks.
OFFICER_START = 520  # Begin winding up during the approach. SM5 resolves hits.
OFFICER_COOLDOWN = 120
SCAN_DELAY = 4
HINT_REPEAT = 12
MAX_GAP = 8
HP = Struct('<ff')
MOTION = Struct('<H')


def word(data, off):
    return U.unpack_from(data, off)[0]


def officer_row(row):
    slot, q, k, _, _ = row
    return not k and q.actor == slot and is_general(q)


def stationary(npc, general=False, *, observing=False):
    # Guan Du used the officer selector (45/46). At Hu Lao even named
    # officers used the lower-detail 122/123 selector. Never touch the
    # separate ladder approach/climb states or a queued next action.
    state, flags = word(npc,64), word(npc,128)
    if (word(npc,68)!=0x91 or word(npc,88)!=NONE or word(npc,108)!=NONE
            or word(npc,116)>24):
        return False
    if not general:
        return (state in IDLE and flags&0x8003819==1 and word(npc,112)==0
                and not any(npc[32:40]))
    if (npc[140]>3 or state not in ((0,45,46) if npc[140]==3 else (0,*IDLE))
            or bool(flags&2)!=bool(word(npc,72))):
        return False
    if flags in (0x403,0x407):
        # Liu Bei held this 30-frame wait twice in succession, without
        # moving. Count elapsed standing time, but do not act during it.
        return (observing and state in (46,123) and 0<word(npc,112)<=30
                and LINK.unpack_from(npc,32)==(0,1))
    if word(npc,112) or any(npc[32:40]):return False
    if flags in (0x803,0x807):return observing
    return flags in (1,5,0x201,0x205,3,7,0x203,0x207,0x801,0x805)


def approaching(npc, body=None, offset=0):
    """Only a free on-foot approach. Never change steering, ladders or actions."""
    state=word(npc,64)
    if state in (48,50,51):
        # 成都: these selectors also occur while turning, waiting and
        # taking hits. Accept only the observed locked, on-foot run.
        if (npc[140]!=3 or word(npc,128) not in (0x203,0x207)
                or not body or len(body)<offset+0x5a
                or MOTION.unpack_from(body,offset+0x58)[0]!=5):
            return False
    elif state not in (0,8,28,43,45,46,*IDLE):
        return False
    return (word(npc,68)==0x91
            and word(npc,88)==NONE and word(npc,108)==NONE and not word(npc,112)
            and not any(npc[32:40]) and word(npc,116)<=24 and npc[140]<=3
            and word(npc,128) in (1,5,0x201,0x205,3,7,0x203,0x207)
            and bool(word(npc,128)&2)==bool(word(npc,72)))


def moving_officer(npc, body, offset=0):
    return word(npc,64) in (8,28,43) or MOTION.unpack_from(body,offset+0x58)[0]==5


def chain_motion(npc,body,offset=0):
    """A normal attack may change opponent, never action or animation."""
    if not body or len(body)<offset+728 or not npc or len(npc)!=144:return 0
    move=MOTION.unpack_from(body,offset+0x58)[0]
    state,flags=word(npc,64),word(npc,128)
    # TC keeps 0x800 set after accepting a light input and switches to
    # selector 52 to decide the next link. Neither is an idle decision.
    light=state in (50,52) and 320<=move<=338
    if (not 320<=move<=348 or state not in (45,46,48,49,50,51,52,122,123)
            or state==52 and not light
            or word(npc,68)!=145 or word(npc,88)!=NONE or word(npc,108)!=NONE
            or word(npc,112) or any(npc[32:40]) or npc[140]>3
            or flags not in (1,5,0x201,0x205,3,7,0x203,0x207) and not (light and flags in (0xa03,0xa07))
            or bool(flags&2)!=bool(word(npc,72))
            or word(body,offset+0x98)&128 or word(body,offset+0xe8)&0x880020
            or word(body,offset+0x26c)):return 0
    return move


def retired_target(field,i,npc,body,known):
    """An absent row alone may be a live actor filtered during streaming."""
    if not 1<=i<slots_tc.COUNT or not npc or len(npc)!=144 or not body or len(body)!=728:return
    if (word(body,0)==0x71f8a4 and word(body,0x38)&0xffff==i
            and word(body,0x14c)==field.p+slots_tc.META+44*i and word(npc,56)==i):
        maximum,hp=HP.unpack_from(body,0x100)
        if 0<maximum<=20000 and hp<=0:
            return (i,body[:8],npc[56:64])
    if known and not word(npc,128)&1 and body[:8]==bytes(8):
        return (i,body[:8],npc[56:64])


def actor(field, row, npc, body, source, *, observing=False, approach=False):
    slot, q, k, ident, _ = row
    if (not body or len(body) != 728 or not npc or len(npc) != 144
            or not 1 <= slot < slots_tc.COUNT or not 2 <= q.owner < 80
            or not q.count or not q.active & (1 << k)
            or npc[56:64] != LINK.pack(slot, field.ai + 176*q.slot)
            or word(npc, 128) & 0x08000001 != 1
            or word(body, 0x38) & 0xffff != slot or body[0xe8] & 0x20
            or word(body, 0x14c) != field.p + slots_tc.META + 44*slot
            or word(body, 0x26c) or body[4:8] != ident[6]):
        return
    mx, hp = HP.unpack_from(body, 0x100)
    if not 0 < hp <= mx == ident[-1]:
        return
    # A free approach is distinct from an active swing. The latter must
    # pass chain_motion separately at selection and again before writing.
    if source:
        general = officer_row(row)
        motion = MOTION.unpack_from(body,0x58)[0] if general else word(body,0x58)
        if not (approach and general and motion in (0,5) and approaching(npc,body)):
            if motion or not stationary(npc,general,observing=observing):return
    x, y, z = POSITION.unpack_from(npc)
    if 0 < x < 96000 and 0 < z < 96000 and -20000 < y < 40000:
        return x, y, z


def contact(grid, gates, pos, target, reach, *, ranged=False):
    if not pos or not target or gates is None or not grid:
        return False
    x, _, z = pos
    a, _, b = target
    start, end = (x/1000, z/1000), (a/1000, b/1000)
    gap = dist(pos, target)
    return (0 < gap <= (reach if ranged else min(800, reach))
            and gate_limit(grid, gates, start, end) == 1.
            and clear_path(grid, *start, *end, gap/1000))


@dataclass
class Watch:
    identity: tuple
    anchor: tuple
    first: int
    last: int
    retried: bool = False


def order_key(row):
    if not row or len(row)!=144:return None
    kind=word(row,108)
    if kind in (3,7):return kind,word(row,96)
    if kind in (4,6):return kind,row[129],row[133]
    if kind==5:return kind,row[32:44]
    return (kind,)


def ignoring_combat(field,owner,melee):
    setting=field.disengaged.get(owner)
    # A one-way downhill route (4) by itself does not prevent attacking.
    return setting is not None and (not melee or setting[1]!=4)


def officer_rival(cmd,source,unit):
    # SM5 shares one combat team between red and yellow even when at war.
    tactics=getattr(cmd,'tactics',None)
    return (officer_row(source) and getattr(tactics,'rivals',False)
            and tactics.opposed(source[1],unit))


def nearby_opponent(field,cmd,live,actors,ab,gates,pool,row,pos,npc,taunt,order,strict=None,ranged=False):
    """Idle retry or a formation-specific hint after the free decision pass."""
    q=row[1]
    primary=word(npc,72)
    current,rem=divmod(primary-pool,144)
    if primary and (rem or not 1<=current<slots_tc.COUNT):return None,False
    if current not in live:current=None
    pursuit=order and order[0]==3 and order[1] in cmd.withdrawing
    focus=taunt['source'] if taunt else strict if strict is not None else (order[1] if pursuit else None)
    reach=attack_range(row)
    attached=followers(field.scene) if focus is not None else {}
    sides=getattr(field,'affiliations',{})
    def eligible(j):
        target=live[j]
        d=target[1]
        preferred=d.owner==focus or (attached.get(d.owner,d.owner)==focus and
            (strict is None or d.owner not in getattr(cmd,'guard_orders',{})))
        if (d.team==q.team and not officer_rival(cmd,row,d) or d.team not in (0,1) or (taunt or strict is not None) and not preferred
                or preferred and sides.get(d.owner,d.team)!=sides.get(focus,d.team)
                or d.owner in cmd.withdrawing and not preferred
                or d.owner in field.concealed):
            return
        n=actors[j*144:j*144+144]
        if abs(POSITION.unpack_from(n)[0]-pos[0])>reach:return
        dest=actor(field,target,n,ab[728*j:728*(j+1)],False)
        if not contact(field.scene.grid,gates,pos,dest,reach,ranged=ranged):return
        if officer_row(row) and abs(pos[1]-dest[1])>OFFICER_RANGE:return
        return (not preferred, j!=current, bool(taunt and (target[2] or d.sub)), dist(pos,dest), j)
    old=None
    if current is not None:
        old=eligible(current)
        if old and (focus is None or not old[0]):return current,False
    # Only a forced focus or explicit chase of a routed column stays named.
    choices=(v for j in live if (v:=eligible(j)) and (focus is None or not v[0]))
    best=min(choices,default=None)
    if best:return best[-1],best[-1]!=current
    return None,False


def attack_range(row):
    return min(row[1].reach, OFFICER_START) if officer_row(row) else row[1].reach


def startup_contact(grid,gates,pos,target,reach):
    return (pos and target and abs(pos[1]-target[1])<=OFFICER_RANGE
            and contact(grid,gates,pos,target,min(OFFICER_START,reach)))


def discord_pair(field,cmd,q,d,frame):
    """Only the current 離間 plan may override the same-army filter."""
    if (getattr(cmd,'discord_targets',{}).get(q.slot)!=d.slot
            or q.team not in (0,1) or d.team!=q.team or q.slot==d.slot
            or q.slot in field.skills.shield or d.slot in field.skills.shield
            or q.owner in cmd.withdrawing or q.owner in cmd.retreat_preparing
            or q.owner in field.concealed or d.owner in field.concealed
            or cmd.locked(q)):
        return False
    attached=followers(field.scene)
    a,b=(attached.get(u.owner,u.owner) for u in (q,d))
    sides=getattr(cmd,'affiliations',None) or getattr(field,'affiliations',{})
    if (a==b or min(a,b)<2 or sides.get(a,q.team)!=sides.get(b,d.team)
            or getattr(getattr(cmd,'player_officer',None),'command_seat',None) in (a,b)):
        return False
    def afflicted(owner):
        r=cmd.controls.get(owner,{})
        return (r.get('kind')=='離間' and r.get('team')==q.team
                and r.get('start',frame)<=frame<r.get('end',frame))
    if afflicted(a):
        return cmd.controls[a].get('target')==b
    return (afflicted(b) and cmd.controls.get(a,{}).get('kind') in (None,'止步')
            and q.owner not in cmd.no_attack)


def player_seats_clear(read,cmd,*units):
    """The actual player seats can change before a body is unloaded."""
    first=read(0x7b5898+0x98,8)
    second=read(0x7b5898+0x190,4)
    if not first or len(first)!=8 or not second or len(second)!=4:return False
    if first!=bytes(8) and not (getattr(cmd,'player_officer',None) and cmd.player_valid()):
        return False
    return all(u.owner not in (word(first,0),word(second,0)) for u in units)


def wall_duty(cmd,q):
    """Only active defenders. A forced order keeps its own selection rule."""
    walk=getattr(cmd,'wall_defenders',{}).get(q.slot)
    if not walk:return
    focus=getattr(cmd,'focus',None)
    if (q.slot in getattr(cmd,'discord_targets',{}) or q.slot in getattr(focus,'units',{})
            or q.owner in getattr(focus,'missions',()) or q.owner in cmd.withdrawing
            or q.owner in cmd.retreat_preparing or q.owner in cmd.no_attack):
        return
    control=cmd.controls.get(q.owner) if isinstance(cmd.controls,dict) else None
    if q.owner in cmd.controls and not (control and control.get('kind')=='止步'):return
    return walk


def wall_body(field,wall,q,point):
    """Apply the same upper/lower layer test as the formation planner."""
    if not wall:return True
    if not q or not point:return False
    from wall_defense import on_wall
    return on_wall(field.scene,wall,q,point)


@dataclass(frozen=True)
class Comparison:
    player: object
    moving: bool
    previous: tuple | None
    old_pos: tuple | None
    dest: tuple
    redirected: bool
    discord: object = None
    release: bool = False
    wall: tuple | None = None
    chain: int = 0
    gone: tuple | None = None


def local_candidate(field,cmd,live,gates,source,pos,player,ranged,current,moving,neighbors,*,release=False,wall=None,lost=False):
    """Compare all reachable bodies in the same frame, including an eligible P1."""
    q=source[1]
    reach=q.reach if moving and not wall else attack_range(source)
    grid=field.scene.grid
    foes=neighbors[1-q.team].items()
    old_pos=(player.position if current==0 and player else
             neighbors[live[current][1].team].get(current) if current else None)
    if current is not None and not old_pos:return
    officer=officer_row(source)
    if officer and getattr(getattr(cmd,'tactics',None),'rivals',False):
        foes=combine(foes,((j,p) for j,p in neighbors[q.team].items() if officer_rival(cmd,source,live[j][1])))
    player_near=bool(player and (not officer or abs(pos[1]-player.position[1])<=OFFICER_RANGE)
                     and contact(grid,gates,pos,player.position,reach,ranged=ranged)
                     and wall_body(field,wall,getattr(cmd,'player_officer',None),player.position))
    screens=getattr(getattr(cmd,'focus',None),'screens',{}).get(q.slot,{})
    options=[]
    guards={}
    if player_near:
        options.append((dist(pos,player.position),0!=current,0,player.position))
    for j,point in foes:
        d=live[j][1]
        if (abs(pos[0]-point[0])>reach or abs(pos[2]-point[2])>reach
                or officer and abs(pos[1]-point[1])>OFFICER_RANGE
                or d.owner in cmd.withdrawing or d.owner in field.concealed
                or player and d.owner==player.pair[0]):
            continue
        if not contact(grid,gates,pos,point,reach,ranged=ranged) or not wall_body(field,wall,d,point):continue
        option=(dist(pos,point),j!=current,j,point)
        options.append(option)
        if screens and d.owner in screens.values():
            guards[d.owner]=min(option,guards.get(d.owner,option))
    if not options:return
    gap,_,choice,dest=min(options)
    if choice==0 and current is None:
        if len(options)==1 and not lost:return  # P1 alone already uses the native selector
        if any(entry[0]==gap for entry in options[1:]):
            return -1,None,None,True,False  # unclaimed tie: do not bias the player
    # A guard intercepts a new incidental contact as well as a named order.
    screen=guards.get(screens.get(live[choice][1].owner)) if choice and guards else None
    if screen:
        _,_,choice,dest=screen
    if choice==current:return
    old_ineligible=bool(current and (live[current][1].owner in cmd.withdrawing
                                     or live[current][1].owner in field.concealed))
    below=wall and current is not None and not any(v[2]==current for v in options)
    return choice,dest,old_pos,player_near,bool(screen or old_ineligible or release or below)


def visible_bodies(field,live,actors,ab):
    """Check identity once per frame, even in a crowd of 150 actors."""
    result=({}, {})
    for j,other in live.items():
        if other[1].team not in (0,1):continue
        point=actor(field,other,actors[j*144:j*144+144],ab[728*j:728*j+728],False)
        if point:result[other[1].team][j]=point
    return result


class ContactIdle:
    def __init__(self):
        self.clear()

    def clear(self):
        self.watches = {}
        self.pending = None
        self.next_retry = {}
        self.next_hint = {}
        self.report = {}
        self.last_choice = {}
        self.discord_locks = {}
        self.handoffs = {}
        self.last_seen = {}
        self.swings = {}
        self.comparison = None
        self.focus_hint = None

    def consider(self, field, frame, live, actors, ab, gates, cmd, row, pos, npc, player, ranged, neighbors, wall=None,chain=0,released=False):
        slot,q,_,ident,_=row
        pool=field.ai-0x2d00+ACTORS
        primary,cache=LINK.unpack_from(npc,72)
        melee=officer_row(row)
        if not (chain or stationary(npc,melee) or melee and approaching(npc,ab,728*slot)):return False
        # A player replacing a scripted officer may have a nonzero pair.
        # Check that binding even for blue attackers, without offering
        # their own player as an enemy or treating that slot as a source.
        binding=player
        if player and q.owner==player.pair[0]:return False
        discord=getattr(cmd,'discord_targets',{}).get(q.slot)
        if q.team!=1 or discord is not None:player=None
        current=gone=None
        release=discord is None and slot in self.discord_locks
        if release:player=None
        if primary:
            current,rem=divmod(primary-pool,144)
            if rem or not 0<=current<slots_tc.COUNT or (current==0 and not player):return False
            if current and current not in live:
                if not melee or release or discord is not None:return False
                known=0<frame-self.last_seen.get(current,-100)<=MAX_GAP
                gone=retired_target(field,current,actors[144*current:144*(current+1)],
                                    ab[728*current:728*(current+1)],known)
                if not gone:return False
                current=None
            if current and live[current][1].team not in (0,1):return False
            if current and live[current][1].team==q.team and not officer_rival(cmd,row,live[current][1]):
                if discord is not None and discord_pair(field,cmd,q,live[current][1],frame):
                    return True
                # After 離間, replace only our own identified lock and only
                # with a reachable opponent. Never zero a dangling pointer.
                if self.discord_locks.get(slot)!=(ident,current,live[current][3]):return False
                release=discord is None
        if cache:
            index,rem=divmod(cache-pool,144)
            # A cached suggestion can point at a soldier already unloaded by
            # the camera. It is not the current opponent. For an officer's
            # verified lock we can replace that hint without dereferencing it.
            # Still reject malformed, out-of-pool and unverified player links.
            if rem or not 0<=index<slots_tc.COUNT or (index==0 and not player):return False
            if index and index not in live and not (melee and (primary or released)):return False
        order=order_key(field.march.march_orders.get(q.owner))
        if discord is None and order and order[0]==3 and order[1] in cmd.withdrawing:return False
        moving=melee and not chain and moving_officer(npc,ab,728*slot)
        if discord is not None:
            old_pos=neighbors[live[current][1].team].get(current) if current else None
            if current and not old_pos:return False
            reach=q.reach if moving else attack_range(row)
            options=((dist(pos,point),j,point) for j,point in neighbors[q.team].items()
                     if live[j][1].slot==discord and discord_pair(field,cmd,q,live[j][1],frame)
                     and contact(field.scene.grid,gates,pos,point,reach,ranged=ranged))
            best=min(options,default=None)
            if not best:return False
            _,j,dest=best
            player_near,redirected=False,True
        else:
            if not (primary or player or moving or cache or wall or released):return False
            if not wall_body(field,wall,q,pos):return False
            if chain and current is not None:
                point=player.position if not current else neighbors[live[current][1].team].get(current)
                old=live[current][1] if current else getattr(cmd,'player_officer',None)
                if (startup_contact(field.scene.grid,gates,pos,point,q.reach)
                        and wall_body(field,wall,old,point)
                        and (not current or old.owner not in cmd.withdrawing and old.owner not in field.concealed)):
                    return True
            result=local_candidate(field,cmd,live,gates,row,pos,player,ranged,current,moving,neighbors,
                                   release=release,wall=wall,lost=bool(gone or released))
            if not result:return False
            j,dest,old_pos,player_near,redirected=result
        if j<0:return True
        if not primary:
            # No lock to replace. Keep the original officer idle timer and
            # avoid starting fights with spectators or unengaged soldiers.
            if discord is None and not player_near and not moving and not cache and not wall and not released:
                return False
            if cache==pool+144*j:return True
        other=live[j] if j else None
        key=(ident,primary,j,other[3] if other else player.stamp)
        last=self.last_choice.get(slot)
        # A verified officer lock can be reacquired by SM5 even while its
        # hint still names the nearer opponent. Recheck that lock on the
        # next frame, without speeding up idle hints or soldier decisions.
        delay=1 if melee and (primary or released) else HINT_REPEAT
        if last and last[0]==key and 0<=frame-last[1]<delay:return True
        self.pending=(row,other,npc,frame,None,True,order,cmd)
        self.comparison=Comparison(binding,moving,live.get(current),old_pos,dest,redirected,
                                   cmd if discord is not None or release else None,release,
                                   (cmd,wall) if wall else None,chain,gone)
        try:
            dst=pool+144*j
            # Replace an existing lock or suggest a candidate if SM5 cleared
            # it first. Never manufacture an active lock, including mid-hit.
            old,new=(npc[72:80],LINK.pack(dst,dst if cache else 0)) if primary else (npc[76:80],U.pack(dst))
            if field.write('idle_candidate',slot,old,new):
                if discord is not None:self.discord_locks[slot]=(ident,j,other[3])
                else:self.discord_locks.pop(slot,None)
                self.last_choice[slot]=(key,frame)
                if melee and (primary or released) and discord is None and not release:
                    revised=npc[:72]+new+npc[80:] if primary else npc[:76]+new+npc[80:]
                    self.handoffs[slot]=(ident,frame,revised,chain)
                field.decisions.pop(slot,None)
                totals=field.tempo_totals
                name='npc_retargets' if primary else 'npc_candidates'
                totals[name]=totals.get(name,0)+1
                if chain:totals['chain_handoffs']=totals.get('chain_handoffs',0)+1
                if gone:totals['defeated_retargets']=totals.get('defeated_retargets',0)+1
        finally:
            self.pending=self.comparison=None
        return True

    def step(self, field, frame, groups, cmd, rows, actors, ab, gates, *, player_only=False):
        previous, self.watches = self.watches, {}
        self.handoffs.clear()
        last_swings,self.swings=self.swings,{}
        self.last_seen={i:t for i,t in self.last_seen.items() if 0<frame-t<=MAX_GAP}
        pool = field.ai - 0x2d00 + ACTORS
        live = {r[0]:r for r in rows}
        targeter=getattr(field,'target_priority',None)
        player=targeter.npc_target() if targeter and any(r[1].team==1 for r in rows) else None
        discord_targets=getattr(cmd,'discord_targets',{})
        # An unload, a recycled identity, or native reassignment completes
        # recovery. Do not keep touching that slot on later frames.
        for i,(ident,j,enemy) in tuple(self.discord_locks.items()):
            if (i not in live or j not in live or live[i][3]!=ident or live[j][3]!=enemy
                    or live[i][1].team!=live[j][1].team
                    or (word(actors,144*i+72) or word(actors,144*i+76))!=pool+144*j):
                del self.discord_locks[i]
        walls=getattr(cmd,'wall_defenders',None)
        incoming = {}
        focus=getattr(cmd,'focus',None)
        forced=getattr(focus,'units',{})
        missions=getattr(focus,'missions',())
        neighbors=visible_bodies(field,live,actors,ab)
        for j, other in live.items():
            if not 0<j<slots_tc.COUNT:continue
            ref = word(actors,144*j+72)
            if ref:incoming.setdefault(ref,[]).append(j)
        # An update is only valid inside the sampled game frame. Compare
        # officers first so a large crowd cannot monopolise that time just
        # because SM5 loaded its soldiers into the lower slots first.
        for row in sorted(live.values(),key=officer_row,reverse=True):
            slot=row[0]
            npc = actors[144*slot:144*(slot+1)]
            melee = officer_row(row)
            if len(npc) != 144:continue
            q=groups[row[1].slot]
            discord=q.slot in discord_targets
            wall=wall_duty(cmd,q) if walls else None
            if player_only and player is None and not melee and not discord and slot not in self.discord_locks and not wall:continue
            if q.owner in missions and q.owner not in cmd.controls:continue
            control=cmd.controls.get(q.owner) if isinstance(cmd.controls,dict) else None
            rooted=bool(control and control.get('kind')=='止步')
            compare=discord or (q.slot not in forced or slot in self.discord_locks) and (q.owner not in cmd.controls or rooted)
            ordinary=melee and compare and not discord and slot not in self.discord_locks
            chain=chain_motion(npc,ab,728*slot) if ordinary else 0
            prev=last_swings.get(slot) if ordinary else None
            released=bool(prev and prev[0]==row[3] and prev[1] and not word(npc,72)
                          and 0<frame-prev[2]<=MAX_GAP)
            if chain:
                # These selectors can also be a run-to-hit transition. Confirm
                # the source and active lock on a second observation first.
                self.swings[slot]=(row[3],word(npc,72),frame)
                # An unclaimed animation (for example attacking a structure)
                # is not evidence of a lost opponent.
                if not word(npc,72) and not released:continue
                if word(npc,72) and word(npc,64) in (48,50,51) and (not prev or prev[:2]!=self.swings[slot][:2]
                        or not 0<frame-prev[2]<=MAX_GAP):continue
            approach=compare and not rooted and melee and approaching(npc,ab,728*slot)
            if not chain and not approach and not stationary(npc,melee,observing=True):continue
            taunt=control if melee and control and control.get('kind')=='挑釁' else None
            strict=forced.get(q.slot) if not taunt and not player_only else None
            ranged = troop_type(row[3][2]) in RANGED
            if (q.team not in (0,1) or q.slot in field.skills.shield
                    or q.slot in field.combat.braced or field.skills.report.get(q.slot,{}).get('phase')
                    or ignoring_combat(field,q.owner,melee) or q.owner in cmd.withdrawing or cmd.locked(q)
                    or not discord and (q.owner in cmd.controls and not (taunt or rooted) or q.owner in cmd.no_attack)
                    or q.owner in cmd.retreat_preparing):
                continue
            pos = actor(field, row, npc, ab[728*slot:728*(slot+1)], not chain, observing=True,approach=approach)
            if not pos:continue
            if compare and self.consider(field,frame,live,actors,ab,gates,cmd,row,pos,npc,player,ranged,neighbors,wall,chain,released):
                continue
            # Ordinary idle recovery may select a target at the foot of
            # the wall. Leave this post to its restricted comparison only.
            if discord or wall or chain:continue
            if approach and (MOTION.unpack_from(ab,728*slot+0x58)[0] or not stationary(npc,melee,observing=True)):continue
            if player_only or ranged and strict is None:continue
            primary,cache=LINK.unpack_from(npc,72)
            hint=False
            order=None
            if melee or strict is not None:
                order=order_key(field.march.march_orders.get(q.owner))
                if strict is not None and order is None:continue
                j,hint=nearby_opponent(field,cmd,live,actors,ab,gates,pool,row,pos,npc,taunt,order,strict,ranged)
                if j is None:continue
                if not melee and not hint:continue
            elif primary:
                if cache and cache!=primary:continue
                j, rem = divmod(primary - pool, 144)
                if rem or j not in live:continue
            else:
                if cache:continue
                # A soldier can drop his personal target in a crowd while
                # his squad remains engaged. Only retry against an actual
                # attacker from that squad. Never pick a new victim.
                enemy_slot=groups[row[1].slot].target
                attackers=[k for k in incoming.get(pool+144*slot,())
                           if live[k][1].slot==enemy_slot]
                if len(attackers)!=1:continue
                j=attackers[0]
            other = live[j]
            q, d = groups[row[1].slot], groups[other[1].slot]
            if (q.team == d.team and not officer_rival(cmd,row,d) or d.team not in (0,1) or not melee and strict is None and (
                    d.owner in field.disengaged or d.owner in cmd.withdrawing or cmd.locked(d)
                    or d.owner in cmd.controls or d.owner in cmd.no_attack
                    or d.owner in cmd.retreat_preparing)):
                continue
            dest = actor(field, other, actors[144*j:144*(j+1)], ab[728*j:728*(j+1)], False)
            reach = attack_range(row) if hint else min(q.reach, OFFICER_RANGE) if melee else q.reach
            if not contact(field.scene.grid, gates, pos, dest, reach, ranged=ranged):
                continue
            # Switching between native decision states while standing on
            # the same lock is not an action. A new target still starts over.
            plan = (order,taunt['source'] if taunt else strict,primary,hint) if melee or strict is not None else (q.target,npc[64:80])
            key = row[3], plan, j, other[3]
            watch = previous.get(slot)
            if (not watch or watch.identity != key or not 0 < frame-watch.last <= MAX_GAP
                    or dist(pos, watch.anchor) > 60):
                watch = Watch(key, pos, frame, frame)
            watch.last = frame
            self.watches[slot] = watch
            wait = (SCAN_DELAY if melee else HINT_REPEAT) if hint else (OFFICER_STALL if melee else STALL)
            if watch.retried or frame-watch.first < wait:
                continue
            if melee:
                if not stationary(npc,True):continue
                who = q.team, q.owner, q.role
                if frame < (self.next_hint if hint else self.next_retry).get(who,0):
                    continue
            if hint:
                if cache==pool+144*j:continue
                kind,old,new='idle_candidate',npc[76:80],U.pack(pool+144*j)
            else:
                if word(npc,116)<2:continue
                kind,old,new='idle_rethink',npc[116:120],U.pack(1)
            self.pending = (row, other, npc, frame, actors[144*j+72:144*j+80],hint,order,cmd)
            if hint and strict is not None:
                self.focus_hint = (slot, q.slot, other[0], d.owner, strict)
            try:
                if field.write(kind,slot,old,new):
                    watch.retried = True
                    field.decisions.pop(slot, None)
                    stats = field.tempo_totals
                    counter='officer_candidates' if hint else 'idle_rethinks'
                    stats[counter]=stats.get(counter,0)+1
                    if melee:
                        if hint:self.next_hint[who]=frame+24
                        else:self.next_retry[who]=frame+OFFICER_COOLDOWN
                        info = self.report.setdefault(q.owner, {})
                        if info.get('role') != q.role or info.get('side') != q.team:
                            info.clear()
                            info.update(role=q.role, side=q.team, retries=0, frames_advanced=0, candidates=0)
                        if hint:info['candidates']+=1
                        else:
                            info['retries'] += 1
                            info['frames_advanced'] += word(npc,116)-1
                        info.update(frame=frame, waited=frame-watch.first, target=d.owner)
            finally:
                self.pending = None
                self.focus_hint = None
        self.last_seen.update(dict.fromkeys(live,frame))

    def address(self, field, slot, old, new, candidate=False):
        """Recheck both actors before suggesting a target or shortening a decision."""
        if not self.pending:
            return
        source, other, before, frame, target_lock, hint, plan, cmd = self.pending
        melee = officer_row(source)
        root = field.ai - 0x2d00
        read = field.g.read
        if hint!=candidate:return
        comparison=self.comparison
        chain=comparison.chain if comparison else 0
        gone=comparison.gone if comparison else None
        discord=comparison.discord if comparison else None
        if other and discord is None and other[1].team==source[1].team:
            if not officer_rival(cmd,source,other[1]):return
        if discord is not None:
            if not other:return
            if comparison.release:
                if (slot not in self.discord_locks or source[1].slot in discord.discord_targets
                        or source[1].team==other[1].team):return
            elif not discord_pair(field,discord,source[1],other[1],frame):return
            prior=(comparison.previous[1],) if comparison.previous else ()
            if not player_seats_clear(read,discord,source[1],other[1],*prior):return
        wall=comparison.wall if comparison else None
        if wall:
            command,walk=wall
            if wall_duty(command,source[1])!=walk:return
            participants=(r[1] for r in (source,other,comparison.previous) if r is not None)
            if not player_seats_clear(read,command,*participants):return
        player=comparison.player if comparison else None
        moving=bool(comparison and comparison.moving)
        replace_lock=bool(comparison and word(before,72))
        focused=False
        if self.focus_hint is not None:
            if not hint or other is None or plan is None:return
            strict=self.focus_hint[-1]
            if (self.focus_hint!=(slot,source[1].slot,other[0],other[1].owner,strict)
                    or other[1].team==source[1].team
                    or other[1].owner!=strict and followers(field.scene).get(other[1].owner)!=strict):return
            focused=True
        if hint:
            if self.comparison is None and not focused and (not melee or other is None):return
            if other is not None and not 1<=other[0]<slots_tc.COUNT:return
            j=other[0] if other else 0
            pool=root+ACTORS
            dst=pool+144*j
            if replace_lock:
                primary,cache=LINK.unpack_from(before,72)
                prior=comparison.previous
                if (primary!=pool+144*(gone[0] if gone else prior[0] if prior else 0) or dst==primary
                        or not prior and not player and not gone or old!=before[72:80]
                        or new!=LINK.pack(dst,dst if cache else 0)):return
            elif old!=before[76:80] or new!=U.pack(dst):return
        elif new!=U.pack(1) or old!=before[116:120] or not 2<=word(old,0)<=24:return
        secondary=read(0x7b5898+0x190,4)
        if (slot != source[0] or not field.good()
                or read(0x75d498, 4) != U.pack(root) or read(field.clock, 4) != U.pack(frame)
                or not secondary or len(secondary)!=4 or secondary == U.pack(source[1].owner)):
            return
        if discord is None and not wall and not player and read(0x7b5898+0x98,8)!=bytes(8):
            if not comparison or not melee:return
            participants=(r[1] for r in (source,other,comparison.previous) if r is not None)
            if not player_seats_clear(read,cmd,*participants):return
        if gone:
            i=gone[0]
            if not melee or not replace_lock or gone!=retired_target(field,i,
                    read(root+ACTORS+144*i,144),read(field.a+728*i,728),
                    0<frame-self.last_seen.get(i,-100)<=MAX_GAP):return
        gates = read_gates(field.scene, read, field.p)
        gates = siege_gates(field.scene, read, field.p, gates)
        ranged=troop_type(source[3][2]) in RANGED
        if player:
            if (not hint or source[1].owner==player.pair[0]
                    or (other is None or replace_lock and not comparison.previous and not gone) and source[1].team!=1
                    or other and other[1].owner==player.pair[0]
                    or field.target_priority.npc_target()!=player):
                return
        positions = []
        prior=comparison.previous if replace_lock else None
        for row in ((prior,other,source) if prior else (other,source)):
            if row is None:
                if not player:return
                positions.append(player.position)
                continue
            i, q, k, ident, _ = row
            if not field.actor_ok(i,q,ident) or (not k and is_officer(q) and not field.officer_ok(q)):
                return
            # An allegiance switch can precede the visible actor update.
            roster = read(field.p+0x2b8+248*q.owner+32, 40)
            group = read(field.p+0x5020+616*q.slot+24, 57)
            if (not roster or len(roster) != 40 or word(roster,0) != q.owner
                    or word(roster,8) != ident[5] or roster[36] & (7 if row is prior else 15)
                    or not group or len(group) != 57 or word(group,0) != q.slot
                    or word(group,44) != q.owner or group[56] & 7):
                return
            if wall and row is not prior and word(group,48)!=q.node:return
            order = read(root+144*q.owner+88, 36)
            # A target breaking its own lock (1) is still attackable.
            # Concealment (2) blocks both directions. The selector has
            # already excluded retreating troops except explicit pursuits.
            forbidden=2 if (melee or comparison or focused) and i!=slot else 3
            if row is prior:forbidden=0  # read only, this opponent is being dropped
            if (not order or len(order) != 36 or word(order,0) != q.owner
                    or not order[32] & 1 or order[34] & forbidden):
                return
            body = read(field.a + 728*i, 728)
            addr = root + ACTORS + 144*i
            npc = read(addr, 144)
            if i==slot and comparison and plan is None and word(order,20)==3:return
            if i != slot and not melee and not comparison and not focused and before[72:80]==bytes(8):
                if (not npc or npc[72:80]!=target_lock
                        or read(field.ai+176*source[1].slot+136,4)!=U.pack(field.ai+176*q.slot)):
                    return
            if i == slot and plan is not None and order_key(read(root+144*q.owner,144))!=plan:return
            if i == slot and (not npc or npc[:12] != before[:12] or npc[56:76] != before[56:76]
                              or (hint or not melee) and npc[76:80]!=before[76:80]):
                return
            if chain and i==slot and (not melee or chain_motion(npc,body)!=chain):return
            positions.append(actor(field, row, npc, body, i == slot and not chain,approach=bool(comparison)))
            if comparison and i==slot and melee:
                if not positions[-1]:return
                if moving_officer(npc,body)!=moving:return
        reach = source[1].reach if moving and not wall else attack_range(source)
        if melee and not hint:reach=min(reach,OFFICER_RANGE)
        if melee and all(positions) and abs(positions[-1][1]-positions[-2][1])>OFFICER_RANGE:return
        if comparison:
            if not all(positions) or read(field.clock,4)!=U.pack(frame):return
            if wall:
                enemy=other[1] if other else getattr(command,'player_officer',None)
                if (not wall_body(field,walk,source[1],positions[-1])
                        or not wall_body(field,walk,enemy,positions[-2])):return
            # Discard a decision if a target moved, was recycled or the
            # original opponent is now closer. Re-rank next snapshot.
            if positions[-2]!=comparison.dest:return
            if prior and positions[0]!=comparison.old_pos:return
            if replace_lock and not gone and not comparison.redirected and (not comparison.old_pos or
                    contact(field.scene.grid,gates,positions[-1],comparison.old_pos,reach,ranged=ranged)
                    and dist(positions[-1],comparison.old_pos)<=dist(positions[-1],comparison.dest)):
                return
        if contact(field.scene.grid,gates,positions[-1],positions[-2],reach,ranged=ranged):
            return addr + (72 if replace_lock else 76 if hint else 116)
