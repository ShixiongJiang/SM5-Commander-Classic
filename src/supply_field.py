"""Supply range, directed paths and real, engine-owned SM5 reinforcements."""
import actor_layout as slots_tc
from collections import Counter,deque
from math import hypot,isfinite,pi
import struct
from campaign import read_record,split
from balance import is_general,ratings
from base_capture import TOWER
from deployment import PRESETS,SIZES
from independent import FOLLOWER_HP,group,owner,word,live
from retreat_route import allowed,centre,gate_key,exits,siege_gates,primary_only,crossing
from wall_targets import REGIONS as RAMPARTS
from supply import Post,Force,REACH,PERIOD_SECONDS,reach_bonus,reach_limit,speed_factor
from supply_traits import DESCRIPTIONS,DispatchClock,SupplyTraits
from war_ground import slope_links
from dataclasses import dataclass,replace

# Inner posts of the six siege maps. A field outpost can never draw
# soldiers from the ramparts merely because its own entrance is shut.
CASTLE_POSTS={1:(1,),2:(9,),4:(9,),5:(0,3,4,5,6),12:(2,3,4),16:(1,2,3,12)}

STOCK=0x04000000
IDLE=struct.pack('<II',300,300)
def posts(scene):
    sizes=Counter(scene.cells.get(node) for node in scene.grid)
    kinds=split(read_record(177+scene.area))[3]
    return {i:1+(sizes[i]>25)+(sizes[i]>64) for i in scene.forts
            if kinds[3*i]!=TOWER and not scene.bases[i].endswith(('射擊台','射擊臺','射击台','射击臺'))}

def neighbors(tile):
    x,z=tile
    return ((x-1,z),(x+1,z),(x,z-1),(x,z+1))

class Paths:
    """Keep one predecessor per tile. Expand only an actual march into steps."""
    def __init__(self,start):
        self.via={start:None}
        self.cost={start:0}
    def __contains__(self,tile):
        return tile in self.cost
    def __getitem__(self,tile):
        steps=[]
        while self.via[tile] is not None:
            steps.append(centre(tile))
            tile=self.via[tile]
        return tuple(reversed(steps))
    def tiles(self,end):
        steps=[end]
        while self.via[end] is not None:
            end=self.via[end]
            steps.append(end)
        return tuple(reversed(steps))

class Routes:
    """Directed terrain, gates and distance from the entire base footprint."""
    def __init__(self,scene):
        self.sc=scene
        # Ambush detection also accepts aliases which share a crest tile.
        # A real marching route must have a directed movement link.
        self.slopes=slope_links(scene.area)&exits(scene.area)
        wall=RAMPARTS.get(scene.area,())
        self.wall_drops={(a,b) for a,b in self.slopes
                         if a in wall and b not in wall and (b,a) not in exits(scene.area)}
        self.sizes=posts(scene)
        self.key=None
        self.cache={}
        self.depths={}
        self.links={}
        self.edges=({}, {})
        self.generation=0
        self.rallies={}

    def update(self,gates,ownership,intel=None,charm=None,extra_reach=None):
        key=gate_key(gates),tuple(sorted(ownership.items())),getattr(gates,'keepers',())
        if self.key!=key:
            self.key=key
            self.generation+=1
            self.gates=gates
            self.held=[{i for i,t in ownership.items() if t==side} for side in (0,1)]
            self.cache.clear()
            self.depths.clear()
            self.rallies.clear()
            self.edges=({}, {})
        self.intel=intel or {}
        if gates is None:return []
        return [Post(i,ownership[i],size,*centre(self.sc.forts[i]),
                     self.intel.get((ownership[i],i),0),(charm or {}).get((ownership[i],i),0),
                     (extra_reach or {}).get(i,0))
                for i,size in self.sizes.items() if i in ownership]

    def edge(self,a,b,held,gates):
        if (a,b) in getattr(gates,'blocked',()):return False
        x,z=a
        u,v=b
        if not (0<x<96 and 0<z<96 and 0<u<96 and 0<v<96):return False
        grid=self.sc.grid
        high,low=grid[96*z+x],grid[96*v+u]
        if (high,low) in self.slopes:
            # A drop into a walled base is not a crossing of a door on a
            # different wall. Never treat the reverse direction as a jump.
            if not any((gx-(x+u+1)/2)**2+(gz-(z+v+1)/2)**2<=.85**2
                       for node in (high,low) for gx,gz,out,s in gates.get(node,())):
                return True
        return allowed(self.sc,gates,held,a,b)

    def adjacent(self,p,a):
        edges=self.edges[p.team]
        if a in edges:return edges[a]
        grid=self.sc.grid
        node=grid[96*a[1]+a[0]]
        if a not in self.links:
            self.links[a]=tuple(b for b in neighbors(a) if self.edge(a,b,(),{}))
        links=self.links[a]
        if self.gates or getattr(self.gates,'blocked',()):
            links=tuple(b for b in links if grid[96*b[1]+b[0]]==node
                        or self.edge(a,b,self.held[p.team],self.gates))
        edges[a]=links
        return links

    def depths_from_base(self,p,extended):
        # With no resident officer there is no need to survey the entire
        # battlefield. On an upgrade, extend the same search beyond 3.
        if p.site in self.depths:
            depth,full,farthest=self.depths[p.site]
            if full or not extended:return depth,farthest
            queue=deque(a for a,n in depth.items() if n==REACH)
        else:
            start=self.sc.forts[p.site]
            depth={start:0}
            queue=deque([start])
            while queue:
                a=queue.popleft()
                for b in self.adjacent(p,a):
                    if b in depth:continue
                    if self.sc.cells.get(self.sc.grid[96*b[1]+b[0]])==p.site:
                        depth[b]=0
                        queue.append(b)
            queue=deque(depth)
        while queue:
            a=queue.popleft()
            if not extended and depth[a]>=REACH:continue
            for b in self.adjacent(p,a):
                if b in depth:continue
                depth[b]=depth[a]+1
                queue.append(b)
        farthest=max(depth.values())
        self.depths[p.site]=(depth,extended,farthest)
        return depth,farthest

    def area(self,p):
        zhi=self.intel.get((p.team,p.site),0)
        key=zhi,p.extra_reach
        current=self.cache.get(p.site)
        if current and current[0]==key:return current[2]
        depth,farthest=self.depths_from_base(p,zhi>0 or p.extra_reach>0)
        limit=min(farthest,reach_limit(farthest,zhi)+p.extra_reach)
        if current and current[1]==limit:
            result=current[2]
        else:
            area={a for a,n in depth.items() if n<=limit}
            result=area,self.search(p,self.sc.forts[p.site],area)
        self.cache[p.site]=(key,limit,result)
        return result

    def search(self,p,start,area,end=None):
        queue=deque([start])
        paths=Paths(start)
        return self.expand(p,queue,paths,area,end)

    def expand(self,p,queue,paths,area,end=None):
        while queue:
            a=queue.popleft()
            if a==end:break
            for b in self.adjacent(p,a):
                if (area is not None and b not in area) or b in paths.cost:continue
                paths.via[b]=a
                paths.cost[b]=paths.cost[a]+1
                queue.append(b)
        return paths

    def distance(self,p,q):
        x,z=self.heads[q.owner]
        head,end=(int(x),int(z)),(int(q.x),int(q.z))
        _,paths=self.area(p)
        if head not in paths or end not in paths:
            alt=self.rally(p,head)
            if alt is None:return None
            paths,lip=alt
            if end not in paths:return None
            # Adjacent recipients can have different nearest drop points.
            # The reserve marches to its commander, then joins the squad.
            if paths.tiles(end)[0]!=lip and end not in self.search(p,head,paths,end):return None
        ux,uz=centre(paths.via[head] or self.sc.forts[p.site])
        return (max(0,paths.cost[head]-1)+hypot(x-ux,z-uz),paths.cost[end])

    def rally(self,p,end):
        """A sealed keep can muster directly at a friendly wall lip.

        Survey the ordinary route from the flag for range and stair access.
        Only the part beginning at a verified outward drop can be used for
        movement. No gate is changed or crossed by the actual soldiers.
        """
        sc=self.sc
        if p.site not in CASTLE_POSTS.get(sc.area,()):return
        x,z=sc.forts[p.site]
        node=sc.grid[96*z+x]
        doors=self.gates.get(node,())
        keepers=getattr(self.gates,'keepers',())
        if (not doors or any(d[3]!=1 for d in doors) or not keepers or
                set(keepers)!={p.team} or p.site not in self.held[p.team]):return
        intel=self.intel.get((p.team,p.site),0),p.extra_reach
        if p.site not in self.rallies or self.rallies[p.site][0]!=intel:
            self.rallies[p.site]=(intel,self.rampart_paths(p,node,doors))
        paths=self.rallies[p.site][1]
        if paths is None or end not in paths or paths.via[end] is None:return
        return paths,paths.tiles(end)[0]

    def rampart_paths(self,p,node,doors):
        # Private range survey only. Retain all closed lower-layer wall edges.
        from copy import copy
        sc=self.sc
        x,z=sc.forts[p.site]
        survey=copy(self.gates)
        survey[node]=[(a,b,c,2) for a,b,c,_ in doors]
        route=Routes(sc)
        route.update(survey,dict(self.key[1]),self.intel)
        area,access=route.area(p)
        upper=primary_only(sc.area)
        paths=None
        landings=deque()
        for high,low in sorted(self.wall_drops):
            for a,b in sorted(crossing(sc.area,high,low)):
                if a not in access or b not in area or b not in self.adjacent(p,a):continue
                if upper[96*a[1]+a[0]]!=128 or upper[96*b[1]+b[0]]!=128:continue
                if hypot(b[0]-x,b[1]-z)<=hypot(a[0]-x,a[1]-z):continue
                if paths is None:paths=Paths(a)
                if b in paths:continue
                paths.via[a],paths.cost[a]=None,0
                paths.via[b],paths.cost[b]=a,1
                landings.append(b)
        if paths is None:return
        return self.expand(p,landings,paths,area)

    def follow(self,p,q,m):
        if self.distance(p,q) is None:return False
        end=int(q.x),int(q.z)
        topology=self.generation,self.cache[p.site][1]
        key=topology,end
        if m.course!=key:
            start=int(m.x),int(m.z)
            area,paths=self.area(p)
            if start not in area:return False
            # Finish the current leg while retargeting, so a continuously
            # moving recipient cannot make its column retrace every step.
            leg=()
            if start!=end:
                if m.steps and m.course and m.course[0]==topology:
                    leg=m.steps[:1]
                    start=tuple(map(int,leg[0]))
                else:
                    leg=(centre(start),)
            if start!=self.sc.forts[p.site]:paths=self.search(p,start,area,end)
            if end not in paths:return False
            m.steps=leg+paths[end][:-1]
            m.course=key
        return True

def binding(sc,p,sg,i,restore=False):
    """Validate a live owner, its inline list, and each immutable slot link."""
    a=owner(i)
    flags=word(sg,a+68)
    n=word(sg,a+216)
    if (not 2<=i<60 or word(sg,a+32)!=i or word(sg,a+40)>2 or (flags&7 and not restore) or
        not 1+(i<36)<=n<=10 or word(sg,a+208)!=p+a+188 or word(sg,a+212)!=10 or
        (i<36 and not flags&0x10000) or
        (i>=36 and (i not in sc.extra or i not in sc.roster or not live(sc,i,sg,a)))):return
    ids=struct.unpack_from('<%dH'%n,sg,a+188)
    for k,j in enumerate(ids):
        b=group(j)
        if not 0<j<300 or word(sg,b+24)!=j or word(sg,b+28)!=k or word(sg,b+68)!=i:return
    role=word(sg,a+48)
    if role>=465 or word(sg,group(ids[0])+48)!=role:return
    return (word(sg,a+40),word(sg,a+44),role,ids)

def dead_reserve(buf,b):
    # When a native wave is wiped out, SM5 can leave its pair registered
    # until another native dispatch. Do not edit either native assignment.
    return (buf[b+80]&7==6 and
            all(word(buf,b+k)==0 for k in (16,20,40,76,584)))

def available(sg,i,link):
    a=owner(i)
    if sg[a+132:a+140]==IDLE:return True
    j,k=struct.unpack_from('<II',sg,a+132)
    return j==link[-1][-1] and k in link[-1][:-1] and dead_reserve(sg,group(j))

def exclude_incoming(sg,groups):
    # Attaching to a battle in progress can encounter a captain-led stock
    # wave already in motion. It hasn't joined yet, including for 統 / 智.
    for i in range(2,36):
        a=owner(i)
        j=word(sg,a+132)
        q=groups.get(j)
        if (q and q.owner==i and 0<q.sub<10 and q.sub+1==word(sg,a+216) and
                struct.unpack_from('<H',sg,a+188+2*q.sub)[0]==j):
            groups.pop(j)

def shortage(sg,b,sub):
    mask,shown=struct.unpack_from('<II',sg,b+16)
    full,count,kind,role,actor,hp,pool,cap,_,_,off=struct.unpack_from('<11I',sg,b+36)
    if (kind not in PRESETS or kind not in FOLLOWER_HP or role>=465 or
            not 0<=count<full<=SIZES[kind] or mask>>full or shown&~mask or
            mask.bit_count()!=count or shown.bit_count()!=word(sg,b+584) or
            (mask&~shown&~1).bit_count()!=off or (off and not pool) or pool>cap or
            cap!=FOLLOWER_HP[kind]*(full-1)//(SIZES[kind]-1)):return 0
    if mask&1:
        if sg[b+80]&7 or not 0<hp<=1000:return 0
    else:
        # A fallen general or deputy is never a soldier vacancy. Only a
        # subordinate regular squad may draw a replacement common captain.
        if (not sub or not 350<=role<=360 or hp or actor!=slots_tc.EMPTY or
                sg[b+80]&7!=(2 if count else 6) or (not count and word(sg,b+600)!=30)):return 0
    return full-count

def point(buf,b=0):
    x,z=struct.unpack_from('<f4xf',buf,b)
    if 0<x<96000 and 0<z<96000:return x/1000,z/1000

@dataclass(frozen=True)
class PlayerPost:
    unit:int
    role:int
    pos:tuple
    site:int|None

def player_post(field,sg):
    """Read the human's body, independently of the camera and escort positions."""
    # Slot zero is the editor's player marker. When the selected hero takes
    # a native officer's place, SM5 can bind 465 to another owner and group.
    player=0x7b5898
    raw=field.g.read(player+0x8c,20)
    if not raw or len(raw)!=20:return
    role,_,_,unit,j=struct.unpack('<5I',raw)
    if role>=41 or unit>=36 or j>=300:return
    a,b=owner(unit),group(j)
    side=word(sg,a+40)
    # In the custom Yellow Turbans stage the command-pad proxy is neutral.
    # Its field escorts and their bases remain on the coalition side.
    if (side and not (field.scene.index==200 and side==2) or
            word(sg,a+32)!=unit or word(sg,a+48)!=465 or
            word(sg,b+24)!=j or word(sg,b+48)!=465 or word(sg,b+68)!=unit):return
    body=field.g.read(field.a-slots_tc.GAP,0x150)
    if (not body or len(body)!=0x150 or word(body,0)!=0x71fa64 or
            not body[8]&1 or word(body,0x14c)!=player+0x7c):return
    maximum,hp=struct.unpack_from('<ff',body,0x100)
    x,z=struct.unpack_from('<f4xf',body,20)
    if 0<hp<=maximum<=20000 and 0<x<96000 and 0<z<96000:
        return PlayerPost(unit,role,(x/1000,z/1000),field.scene.base_at(x,z))

def officer_position(sg,ab,q):
    # A visible, verified leader can stand across the base boundary
    # from the formation anchor. Retain the native coordinate precision.
    if ab is not None and q.observed is not None and q.active&1 and 0<q.actor<slots_tc.COUNT:
        x,z=struct.unpack_from('<f4xf',ab,728*q.actor+20)
        if 0<x<96000 and 0<z<96000:return x,z
    return (q.x,q.z) if q.sub else struct.unpack_from('<f4xf',sg,owner(q.owner))


def supply_traits(field,sg,ab,groups,posts,paused,player):
    from personality import LABELS
    traits=SupplyTraits()
    sc=field.scene
    inactive=paused.union(field.confusion.effects())
    for q in groups.values():
        tags=LABELS.get(q.role,())
        if (not tags or q.owner in inactive or not q.count or not is_general(q)
                or q.observed is not None and q.observed<=0
                or q.active&1 and q.observed is None
                or sg[owner(q.owner)+68]&15
                or not any(tag in DESCRIPTIONS for tag in tags)):continue
        if q.owner>=36 and not live(sc,q.owner,sg,owner(q.owner)):continue
        x,z=officer_position(sg,ab,q)
        if not (0<x<96000 and 0<z<96000):continue
        traits.add(tags,q.owner,q.team,x/1000,z/1000,sc.base_at(x,z),posts)
    if player and player.unit not in inactive and not sg[owner(player.unit)+68]&15:
        traits.add(LABELS.get(player.role,()),player.unit,0,*player.pos,player.site,posts)
    traits.finish()
    return traits


def contested_posts(sc,sg,groups,posts,ab=None,player=None):
    """Restrict only occupied base footprints, independently of doors and combat."""
    teams={p.site:p.team for p in posts}
    contested=set()
    residents={}
    if player and teams.get(player.site)==1:
        contested.add(player.site)
    for q in groups.values():
        # A named subordinate can contest a base independently. Generic
        # deputies, captains, ordinary soldiers and dead leaders cannot.
        if (not q.count or not is_general(q) or
                (q.observed is not None and q.observed<=0)):continue
        if q.owner>=36 and not live(sc,q.owner,sg,owner(q.owner)):continue
        x,z=officer_position(sg,ab,q)
        site=sc.base_at(x,z)
        if site not in teams:continue
        if q.team!=teams[site]:contested.add(site)
        elif not q.sub:residents.setdefault(site,set()).add(q.owner)
    return {site:residents.get(site,set()) for site in contested}

def has_terminal(sc,i,link):
    return i<36 or (i in sc.extra and len(link[-1])==sc.extra[i][2]+1)

def idle_slot(sg,tg,p,i,j):
    """Only a real, idle reserve or a defeated regular sub-squad may be activated."""
    b=group(j)
    a=j*176
    return (0<j<300 and dead_reserve(sg,b) and word(sg,b+52)==slots_tc.EMPTY and
            word(sg,b+24)==j and word(sg,b+68)==i and
            word(sg,b+568)==word(sg,b+572)==p+b+564 and
            word(sg,b+576)==p+b+81 and word(sg,b+592)==p+b+441 and
            word(sg,b+580)==word(sg,b+596)==word(sg,b+600)==30 and
            word(sg,b+604)<30 and set(struct.unpack_from('<30I',sg,b+441))==set(range(30)) and
            word(tg,a+120)==j and word(tg,a+124) in (0,p-slots_tc.BEFORE+144*i)
            and not word(tg,a+152)&1)

def seed(sg,tg,p,i,j,k,site,node,n,captain):
    """Build only the native formation prefix and navigation row. Never copy actors."""
    b=group(j)
    d=group(k)
    ai=tg[j*176:(j+1)*176]
    if not idle_slot(sg,tg,p,i,j) or not 0<node<128:return
    kind,role=struct.unpack_from('<II',sg,d+44)
    full=word(sg,d+36)
    if (kind not in FOLLOWER_HP or not 0<n<=full-int(not captain) or
            not 1<=full<=SIZES[kind] or word(sg,d+68)!=i or role>=465):return
    if captain:
        if k!=j or not 350<=role<=360 or not word(sg,b+28) or word(sg,b+56):return
        mask=(1<<n)-1
    else:
        if k==j or not word(sg,d+16)&1:return
        # Prefer the exact missing models. A mixed squad's follower slots
        # can use different models. Bit zero is NEVER an officer replacement.
        mask=0
        vacant=((1<<full)-1)&~(word(sg,d+16)|1)
        for _ in range(n):
            remaining=vacant&~mask or ((1<<full)-1)&~(mask|1)
            mask|=remaining&-remaining
    body=bytearray(sg[b:b+81])
    pos=struct.pack('<4f',site.x*1000,0,site.z*1000,1.)
    body[:16]=pos
    angle=struct.unpack_from('<f',sg,d+32)[0]
    if not isfinite(angle):return
    followers=n-int(captain)
    pooled=FOLLOWER_HP[kind]*followers//(SIZES[kind]-1)
    cap=word(sg,d+64)
    if pooled>cap or mask.bit_count()!=n:return
    struct.pack_into('<II',body,16,mask,0)
    struct.pack_into('<f11I',body,32,angle,full,n,kind,role,slots_tc.EMPTY,1000 if captain else 0,
                     pooled,cap,i,node,followers)
    body[80]=0 if captain else 2
    nav=bytearray(ai)
    nav[:80]=pos*5
    struct.pack_into('<8f',nav,80,0,0,0,1,angle,angle,angle,2*pi)
    struct.pack_into('<13I',nav,112,0,0,j,p-slots_tc.BEFORE+144*i,999,0,0,
                     0xffffffff,0xffffffff,0xffffffff,1,j%36,0)
    nav[164:175]=bytes([0,3,6]+[node]*5+[0]*3)
    return bytes(body),bytes(nav)

@dataclass
class Wave:
    post:int
    team:int
    owner:int
    slot:int
    target:int
    link:tuple
    kind:int
    model:int
    full:int
    count:int
    recipients:dict
    planned:tuple
    drops:tuple=()
    approach:tuple=()
    @property
    def captain(self):
        return self.target==self.slot
    def matches(self,sg):
        b=group(self.slot)
        return (word(sg,b+24)==self.slot and word(sg,b+68)==self.owner and
                word(sg,b+36)==self.full and word(sg,b+44)==self.kind and
                word(sg,b+48)==self.model and word(sg,b+28)>0 and
                word(sg,b+40)<=self.count)
class SupplyField:
    def __init__(self,scene):
        self.routes=Routes(scene)
        self.waves={}
        self.last=None
        self.clock=DispatchClock()
        self.traits=SupplyTraits()
        self.sent=self.joined=0
        self.descending={}
        self.charm={}
        self.muted={}
        self.pending=None
        self.report={}
        self.player_units=frozenset(i for i,parent in getattr(scene,'linked',{}).items()
                                    if parent==0 and 2<=i<60)

    def switch(self,field,sg,i,restore=False):
        """Only change the stock recruitment permission. Never alter garrisons."""
        a=owner(i)
        key=binding(field.scene,field.p,sg,i,restore)
        if not key or (restore and self.muted.get(i)!=key):return
        if (not field.good() or field.g.read(field.p+a+32,20)!=sg[a+32:a+52] or
                field.g.read(field.p+a+188,32)!=sg[a+188:a+220]):return
        if field.write('supply_flag',i,sg[a+71:a+72],bytes([sg[a+71]^4])):
            if restore:self.muted.pop(i,None)
            else:self.muted[i]=key

    def restore(self,field):
        sg=field.g.read(field.p,0x35200)
        if not sg or len(sg)!=0x35200:return
        for i in list(self.muted):
            if not sg[owner(i)+71]&4:self.switch(field,sg,i,True)

    def replace(self,field,kind,j,old,new):
        self.pending=(kind,j,old,new)
        try:return field.write(kind,j,old,new)
        finally:self.pending=None

    def exclude(self,sg,groups):
        # These soldiers are still present in SM5's own target tables. Keep
        # them out of Command, auras, escort HP and ordinary officer speed.
        exclude_incoming(sg,groups)
        for j,w in self.waves.items():
            if j in groups and w.matches(sg):groups.pop(j)

    def spawn(self,field,frame,sg,tg,post,i,link,j,k,n,targets):
        """Check live references twice and activate the physical roster entry last."""
        sc,p,read=field.scene,field.p,field.g.read
        a,b=owner(i),group(j)
        h=group(link[-1][0])
        d=group(k)
        captain=(j==k)
        if (not field.good() or binding(sc,p,sg,i)!=link or
                not word(sg,h+16)&1 or sg[h+80]&7 or not word(sg,h+56) or
                k not in link[-1] or j not in link[-1] or j==link[-1][0] or
                (not captain and (not has_terminal(sc,i,link) or j!=link[-1][-1])) or
                (captain and has_terminal(sc,i,link) and j==link[-1][-1])):return
        z=owner(60+post.site)
        x,y=sc.forts[post.site]
        node=sc.grid[y*96+x]
        if sc.cells.get(node)!=post.site:return
        end=tuple(map(int,point(sg,h)))
        path=self.routes.area(post)[1]
        muster=post
        if end not in path:
            alt=self.routes.rally(post,end)
            if alt is None:return
            path,start=alt
            node=sc.grid[96*start[1]+start[0]]
            muster=replace(post,x=start[0]+.5,z=start[1]+.5)
        made=seed(sg,tg,p,i,j,k,muster,node,n,captain)
        if not made:return
        body,nav=made
        root=field.ai-0x2d00
        row=read(root+144*i,144)
        clock=read(field.clock,4)
        if (not clock or not frame<=word(clock,0)<=frame+6 or
                read(0x75d498,4)!=struct.pack('<I',root) or
                not row or len(row)!=144 or word(row,88)!=i or not row[120]&1 or row[122]&2 or
                read(0x7b5898+0x190,4)==struct.pack('<I',i) or
                read(field.ai+176*link[-1][0]+120,8)!=struct.pack('<II',link[-1][0],root+144*i)):return
        old=tg[176*j:176*(j+1)]
        pair=sg[a+132:a+140]
        def valid():
            state=read(p+a+68,4)
            return (field.good() and state and not word(state,0)&(STOCK|15) and
                    read(p+a+32,20)==sg[a+32:a+52] and
                    read(p+a+188,32)==sg[a+188:a+220] and
                    read(p+z+32,12)==sg[z+32:z+44] and read(p+z+68,4)==sg[z+68:z+72] and
                    read(p+h+16,4)==sg[h+16:h+20] and read(p+h+80,1)==sg[h+80:h+81] and
                    read(p+b,616)==sg[b:b+616] and
                    read(p+d+16,4)==sg[d+16:d+20] and read(p+d+36,16)==sg[d+36:d+52])
        if not valid() or read(p+a+132,8)!=pair:return
        if pair!=IDLE:
            # Native death sometimes leaves a stale forced-merge pair behind.
            if not available(sg,i,link) or not self.replace(field,'supply_pair',i,pair,IDLE):return
        if not self.replace(field,'supply_ai',j,old,nav):return
        if not (valid() and read(p+a+132,8)==IDLE and
                read(field.ai+176*j+120,8)==nav[120:128] and
                self.replace(field,'supply_squad',j,sg[b:b+81],body)):
            current=read(p+b,616)
            if (field.good() and current and current[24:32]==sg[b+24:b+32] and
                    word(current,68)==i and dead_reserve(current,0)):
                self.replace(field,'supply_ai',j,nav,old)
            return
        self.sent+=n
        w=Wave(post.site,post.team,i,j,k,link,word(body,44),word(body,48),word(body,36),n,
               {m:word(sg,group(m)+40) for m in targets},
               (self.routes.generation,end,node))
        self.plan(w,path,end)
        self.waves[j]=w
        return w

    def dispatch(self,field,frame,sg,tg,groups,leaders,posts,paused,ab=None,player=None,restricted=None):
        sc=field.scene
        # Recheck the full footprint at departure only. Existing physical
        # waves remain in play, and a cleared post recovers its usual reach.
        if restricted is None:restricted=contested_posts(sc,sg,groups,posts,ab,player)
        choices=[]
        busy={w.owner for w in self.waves.values()}
        stock={p.site:100*self.traits.quota(p,p.site in restricted) for p in posts}
        remaining=dict.fromkeys(stock,30)
        recipients={}
        self.routes.heads={}
        for i,q in leaders.items():
            if i in paused or i in busy or not q.leader or not q.hp:continue
            escort=i in self.player_units
            if escort and (not player or q.team or player.unit in paused):continue
            link=binding(sc,field.p,sg,i)
            if not link or not available(sg,i,link) or q.slot!=link[-1][0]:continue
            head=point(sg,group(q.slot))
            if not head:continue
            ids=link[-1]
            terminal=has_terminal(sc,i,link)
            regular=ids[:-1] if terminal else ids
            if terminal and not idle_slot(sg,tg,field.p,i,ids[-1]):continue
            for post in posts:
                if post.team!=q.team:continue
                if post.site in restricted:
                    # An escort can be several tiles behind its commander.
                    # Only the human crossing the footprint qualifies the unit.
                    if escort:
                        if player.site!=post.site:continue
                    elif i not in restricted[post.site]:continue
                buckets={}
                for sub,k in enumerate(regular):
                    d=group(k)
                    need=shortage(sg,d,sub)
                    if not need:continue
                    fallen=not word(sg,d+40)
                    if fallen:
                        if not idle_slot(sg,tg,field.p,i,k):continue
                        dest=head
                    else:
                        if not terminal or k not in groups or not word(sg,d+16)&1:continue
                        dest=point(sg,d)
                    if not dest:continue
                    self.routes.heads[k]=player.pos if escort else head
                    distance=self.routes.distance(post,Force(k,q.team,*dest,need))
                    if distance is None:continue
                    # One physical group can supply several same-type squads
                    # under a commander. A dead regular squad marches in its
                    # own original slot with a replacement common captain.
                    key=(k if fallen else ids[-1],word(sg,d+44))
                    buckets.setdefault(key,[]).append((k,need,word(sg,d+36),distance))
                for (j,kind),rows in buckets.items():
                    k,_,full,dist=max(rows,key=lambda r:(r[2],r[1],-r[0]))
                    limit=min(sum(r[1] for r in rows),full-int(k!=j))
                    if limit:
                        recipients[i]=(q.team,*self.routes.heads[k])
                        choices.append((dist[0],post.site,i,-limit,dist[1],k,j,post,link,
                                        tuple(r[0] for r in rows)))
        self.traits.support(recipients)
        for _,site,i,negative,_,k,j,post,link,targets in sorted(choices,key=lambda c:c[:7]):
            if i in busy or not stock[site]:continue
            cost=self.traits.cost(site,i)
            n=min(-negative,stock[site]//cost,remaining[site])
            if not n:continue
            w=self.spawn(field,frame,sg,tg,post,i,link,j,k,n,targets)
            if not w:continue
            stock[site]-=n*cost
            remaining[site]-=n
            busy.add(i)
            if w.drops:self.descending[i]=j

    def plan(self,w,paths,end):
        w.drops=w.approach=()
        if end not in paths:return
        steps=paths.tiles(end)
        grid=self.routes.sc.grid
        nodes=[grid[96*z+x] for x,z in steps]
        for k,pair in enumerate(zip(nodes,nodes[1:])):
            if pair in self.routes.slopes:w.drops+=(pair,)
            if not w.approach and pair in self.routes.wall_drops:
                w.approach=steps[:k+2]

    def guide(self,field,sg,tg,w,pos,node,post):
        """Guide this marching reserve to the lip and across one downward link.

        Leave actual position, current region, combat target, commander orders
        and the siege worker's wall restrictions untouched.
        """
        j=w.slot
        a,b=176*j,group(j)
        nav=tg[a:a+176]
        body=sg[b:b+81]
        root=field.ai-0x2d00
        if (not field.good() or word(nav,120)!=j or word(nav,124)!=root+144*w.owner
                or word(nav,128)!=999 or word(nav,136) or nav[164]
                or word(nav,152)&0x3008b not in (1,9) or nav[167]!=node
                or not w.matches(sg) or not word(body,16) or body[80]&5):return
        here=tuple(map(int,pos))
        grid=field.scene.grid
        if grid[96*here[1]+here[0]]!=node or here not in w.approach:return
        remaining=w.approach[w.approach.index(here):]
        if len(remaining)<2:return
        dest=remaining[1]
        if dest not in self.routes.adjacent(post,here):return
        other=grid[96*dest[1]+dest[0]]
        if other!=node:
            if len(remaining)==2 and (node,other) not in self.routes.wall_drops:return
            if nav[169] not in (node,other):return
        x,z=centre(dest)
        before=nav[32:44]
        desired=struct.pack('<f',1000*x)+before[4:8]+struct.pack('<f',1000*z)
        offscreen=not word(body,20) and word(body,52)==slots_tc.EMPTY
        cross=offscreen and node!=other and nav[169]==node
        if desired==before and not cross:return
        def current():
            return (field.good() and field.g.read(field.p+b,81)==body
                    and field.g.read(field.ai+a+120,52)==nav[120:172])
        if not current():return
        if before!=desired and not self.replace(field,'supply_waypoint',j,before,desired):return
        if cross and current() and field.g.read(field.ai+a+32,12)==desired:
            self.replace(field,'supply_next',j,nav[169:170],bytes([other]))

    def physical(self,field,frame,sg,tg,ab,leaders,paused,ownership,gates,restore=False):
        """Observe live masks and positions. The engine owns wounds, kills and transfers."""
        self.descending={}
        if not self.waves:
            field.march.reinforcements(field,frame,sg,tg,ab,{}, {})
            return
        rows=field.collect(sg,tg,march=True,only=self.waves)
        moving={}
        rates={}
        for j,w in list(self.waves.items()):
            i=w.owner
            a,b=owner(i),group(j)
            if not w.matches(sg) or binding(field.scene,field.p,sg,i)!=w.link:
                self.waves.pop(j)
                continue
            n=word(sg,b+40)
            # Book only observed roster increases. Simultaneous deaths can
            # make this diagnostic an undercount, never an HP or count write.
            confirmed=0
            for k,old in w.recipients.items():
                new=word(sg,group(k)+40)
                confirmed+=max(0,new-old)
                w.recipients[k]=new
            self.joined+=min(w.count-n,confirmed)
            w.count=n
            if not n or not word(sg,b+16) or sg[b+80]&5:
                self.waves.pop(j)
                continue
            q=rows.get(j)
            if not q or q.team!=w.team:continue
            moving[j]=q
            head=leaders.get(i)
            if restore or not head or i in paused or gates is None:continue
            pos=point(sg,b)
            target=point(sg,group(head.slot))
            if not pos or not target:continue
            start,end=tuple(map(int,pos)),tuple(map(int,target))
            post=Post(w.post,w.team,self.routes.sizes[w.post],*centre(field.scene.forts[w.post]))
            # Native squads can detour to engage enemies and reach a different
            # region than planned. Recheck drops from their actual region.
            node=word(sg,b+72)
            if (w.planned!=(self.routes.generation,end,node)
                    or w.approach and start not in w.approach):
                paths=self.routes.search(post,start,None,end)
                self.plan(w,paths,end)
                w.planned=self.routes.generation,end,node
            if w.approach:self.guide(field,sg,tg,w,pos,node,post)
            if w.drops:
                if node==w.drops[0][1]:w.drops=w.drops[1:]
                if w.drops:self.descending[i]=j
            close=(hypot(pos[0]-target[0],pos[1]-target[1])<=3 and
                   node==word(sg,group(head.slot)+72))
            if close and w.captain:
                self.joined+=n
                self.waves.pop(j)
                continue
            if not close and ownership.get(w.post)==w.team:
                rates[j]=self.traits.speed(i,self.charm.get((w.team,w.post),0))
        field.march.reinforcements(field,frame,sg,tg,ab,moving,rates)

    def step(self,field,frame,sg,tg,ab,groups,leaders,ownership,gates,paused,
             intel=None,charm=None,restore=False):
        if restore:
            self.physical(field,frame,sg,tg,ab,leaders,set(),{},None,True)
            return
        for i in range(2,36):
            if sg[owner(i)+71]&4:self.switch(field,sg,i)
        held={i:t for i,t in ownership.items() if not sg[owner(i+60)+68]&15}
        body=player_post(field,sg)
        player=body if self.player_units else None
        if player and player.unit not in paused and held.get(player.site)==0:
            # Preserve the independent highest resident 智 and 魅, including
            # any higher value already supplied by an allied general.
            _,_,zhi,mei=ratings(player.role)
            key=0,player.site
            intel,charm=dict(intel or {}),dict(charm or {})
            intel[key]=max(zhi,intel.get(key,0))
            charm[key]=max(mei,charm.get(key,0))
        self.charm=charm or {}
        self.last=frame
        eligible={i:(held[i],size,*centre(field.scene.forts[i]))
                  for i,size in self.routes.sizes.items() if i in held}
        self.traits=supply_traits(field,sg,ab,groups,eligible,paused,body)
        due=self.clock.advance(frame,{i:held[i] for i in eligible},self.traits.intervals)
        if (due and held) or self.waves:
            gates=siege_gates(field.scene,field.g.read,field.p,gates)
        sources=self.routes.update(gates,held,intel,self.charm,self.traits.reach)
        self.physical(field,frame,sg,tg,ab,leaders,paused,held,gates)
        restricted=contested_posts(field.scene,sg,groups,sources,ab,player) if sources and (
            due or self.traits.mobilize) else {}
        if sources and due:
            self.dispatch(field,frame,sg,tg,groups,leaders,[p for p in sources if p.site in due],
                          paused,ab,player,restricted)
        stations={str(p.site):dict(team=p.team,zhi=p.zhi,mei=p.mei,
                   quota=self.traits.quota(p,p.site in restricted),extension=round(100*reach_bonus(p.zhi),1),
                   period=self.traits.intervals.get(p.site,PERIOD_SECONDS),extra_reach=p.extra_reach,
                   cost=100-self.traits.saving.get(p.site,0),
                   speed=round(speed_factor(p.mei),3)) for p in sources}
        marches=[]
        for j,w in self.waves.items():
            # Never display a predicted point. Newly created squads appear
            # only when the engine returns their live record on a later tick.
            if not w.matches(sg) or not word(sg,group(j)+40):continue
            pos=point(sg,group(j))
            if pos:marches.append(dict(site=w.post,team=w.team,owner=w.owner,slot=j,
                                        x=round(pos[0],3),z=round(pos[1],3),count=w.count))
        self.report=dict(frame=frame,marches=marches,stations=stations,sent=self.sent,
                         joined=self.joined,physical=True,descending=sorted(self.descending))
