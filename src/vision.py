"""Squad sight and contact for stationary concealment and automatic downhill attacks. Distances are in map squares."""
import actor_layout as slots_tc
from dataclasses import dataclass
from campaign import ROLES
from math import hypot,sin,cos,isfinite,ceil
import struct

RANGE=6.
BASE_RANGE=7.5                # all directions from each controlled fort
CLOSE=1.5
MELEE=1.0                      # one grid square, minimum officer reach
CONCEALED=2.5
HALF_COS=.5                    # 120 degree horizontal field
SETUP_FRAMES=120               # two game seconds
FORTS_OFFSET=0x65508
FORT_SIZE=0x288
DOOR=struct.Struct('<f4xf20xfII')

def read_gates(scene,read,battle,*,records=None):
    """Read up to four independent doors on each live base.

    0 unused, 1 closed, 2 intact and open for garrison traffic, 3 broken.
    Only destruction breaches cover, until SM5 repairs the gate.
    """
    if not getattr(scene,'cells',None):return {}
    buf=read(battle+FORTS_OFFSET,20*FORT_SIZE) if records is None else records
    if not buf or len(buf)!=20*FORT_SIZE:return None
    gates={}
    for node,i in scene.cells.items():
        base=i*FORT_SIZE
        index,kind,region=struct.unpack_from('<III',buf,base+192)
        if (index,region)!=(i,node) or kind>=7:continue
        for j in range(4):
            x,z,yaw,state,outside=DOOR.unpack_from(buf,base+j*48)
            if state not in (1,2,3) or not (0<x<96000 and 0<z<96000 and isfinite(yaw)):continue
            gates.setdefault(node,[]).append((x/1000,z/1000,outside,state))
    return gates

def boundary_open(doors,other,x,z):
    # Allow for the grid edges of a diagonal entrance.
    return any(state==3 and other==outside and (x-gx)**2+(z-gz)**2<=.85**2
               for gx,gz,outside,state in doors)

def gate_limit(grid,gates,start,end):
    """Fraction of this segment before the first wall, in either direction."""
    blocked=getattr(gates,'blocked',None)
    if not gates and not blocked:return 1.
    x,z=start
    tx,tz=end
    if not (0<=x<96 and 0<=z<96 and 0<=tx<96 and 0<=tz<96):return 0.
    i,j=int(x),int(z)
    a,b=int(tx),int(tz)
    dx,dz=tx-x,tz-z
    sx=1 if dx>0 else -1
    sz=1 if dz>0 else -1
    node=grid[96*j+i]
    # Visit every crossing, even across adjacent cells inside close range.
    while i!=a or j!=b:
        u=(i+(sx>0)-x)/dx if i!=a else 2.
        v=(j+(sz>0)-z)/dz if j!=b else 2.
        old=(i,j)
        if u<=v:i+=sx
        if v<=u:j+=sz
        if blocked and (old,(i,j)) in blocked:
            return max(0.,min(u,v,1.-1e-9))
        other=grid[96*j+i]
        if other==node:continue
        t=min(u,v)
        px,pz=x+t*dx,z+t*dz
        if ((node in gates and not boundary_open(gates[node],other,px,pz)) or
            (other in gates and not boundary_open(gates[other],node,px,pz))):
            return max(0.,min(t,1.-1e-9))
        node=other
    return 1.

@dataclass(frozen=True)
class Scout:
    slot:int
    owner:int
    team:int
    x:float
    z:float
    y:float
    yaw:float
    role:int
    sub:int=0
    officer_alive:bool=True

def ranges(watch,concealed=False):
    """Personal sight only. No shared traits for adjacent squads or forts."""
    if not watch.officer_alive or watch.owner>=60 or watch.role not in ROLES:
        return (CONCEALED if concealed else RANGE),CLOSE
    from personality import LABELS
    tags=LABELS.get(watch.role,())
    scale=1.5 if '眼力' in tags else 1
    front=CONCEALED if concealed else RANGE
    return front*scale,CLOSE*scale

def inactive_scouts(scene,rows,chiefs,retreat):
    """A routed officer's remaining squads can still have live soldier records."""
    inactive=set(retreat)
    roster=getattr(scene,'roster',{})
    for q in rows:
        if q.owner>=60:continue  # Garrisons don't need a field general.
        row=roster.get(q.owner)
        # Distinguish real officer formations from independent soldier squads,
        # auxiliary crews and guards. A named subordinate isn't the commander.
        if q.owner in chiefs:continue
        commanded=(row[12] in ROLES or 345<=row[12]<=349) if row else q.owner<36 and (q.role in ROLES or q.sub)
        if commanded:inactive.add(q.owner)
    for i,parent in getattr(scene,'escorts',{}).items():
        if parent in inactive or parent not in chiefs:inactive.add(i)
    return inactive

def _pending(scene, word):
    """Dormant native arrivals can have zero HP until the spawn event."""
    models = getattr(scene, 'models', {})
    for i, row in getattr(scene, 'roster', {}).items():
        if not (2 <= i < 60 and row[6]):
            continue
        r = 0x2b8 + i*248
        # Bit 0 is pending. Defeated (2), departed (4), player replacements
        # and unused entries must not keep an army hidden indefinitely.
        if (word(r+68) & 7 == 1 and word(r+32) == i
                and word(r+48) == models.get(row[12], row[12])):
            yield i, word(r+40)


def _field_contacts(view, pending, active=None):
    """Validate deployed formations and separately track army collapse."""
    sc = view.scene
    chiefs = getattr(sc, 'chiefs', {})
    if pending is None or not chiefs:
        return {}, {}
    roster = sc.roster
    heads = {s: {} for s in chiefs}
    attached = set(getattr(sc, 'escorts', ())) | set(getattr(sc, 'linked', ()))
    for i in pending:
        row = roster.get(i)
        if not (row and 2 <= i < 60 and i not in attached and row[12] in ROLES):
            continue
        side = pending.get(i) if hasattr(pending, 'get') else row[1]
        if side in heads:
            heads[side][i] = None
    for i, scouts in view.units.items():
        if (i not in roster or not 2 <= i < 60 or i in attached or i in view.inactive
                or active is not None and i not in active
                or roster[i][12] not in ROLES):
            continue
        for q in scouts:
            if not q.sub and q.officer_alive and q.role in ROLES and q.team in heads:
                heads[q.team][i] = q
                break
    deployed = {i:q for army in heads.values() for i,q in army.items()
                if q is not None and q.role==roster[i][12] and 0<q.x<96 and 0<q.z<96}
    return deployed, {i:q for i,q in deployed.items()
                      if chiefs.get(q.team)==i and len(heads[q.team])==1}


def _last_chiefs(view, pending, active=None):
    """The formation focus logic uses only the final-pursuit subset."""
    return _field_contacts(view, pending, active)[1]


def last_commander(view, i, side):
    """Check formation collapse only. This does not grant visibility."""
    chief = getattr(view, 'last_chiefs', {}).get(i)
    if (chief and chief.team in opponents_of(view, side)
            and view.scene.chiefs.get(chief.team) == i
            and chief.owner == i and chief.officer_alive and not chief.sub
            and 0 < chief.x < 96 and 0 < chief.z < 96
            and any(chief is q for q in view.units.get(i, ()))
            and (i not in view.inactive or i in view.withdrawing)):
        return chief
    return None


def fallback_marker(view, side, hidden=(), preparing=()):
    """One map contact per viewer when ordinary field sightings run out.

    Use real base footprints. Displaying a marker never creates a scout,
    confers sight for a spell or reveals accompanying soldiers.
    """
    deployed=getattr(view,'deployed',None)
    if not deployed:return None
    foes=opponents_of(view,side)
    key=side,foes,frozenset(hidden),frozenset(preparing)
    if key in view.fallbacks:return view.fallbacks[key]
    view.fallbacks[key]=None
    if not foes:return None
    origins=[q for q in deployed.values() if q.team==side]
    if not origins:return None
    choices=[]
    for i,q in deployed.items():
        if q.team not in foes or i in hidden:continue
        if view.observer(i,observer_side=side):return None
        if i in preparing or view.scene.base_at(q.x*1000,q.z*1000) is not None:continue
        distance=min((a.x-q.x)**2+(a.z-q.z)**2 for a in origins)
        choices.append((distance,i,q))
    if choices:view.fallbacks[key]=min(choices)[2]
    return view.fallbacks[key]


def revealed_unit(c, i, side):
    """Validate a fallback against the current identity before publishing."""
    view = getattr(c, 'sight', None)
    if not getattr(view,'deployed',None) or i not in view.deployed:return None
    # Concealed units cannot be revealed. A unit still setting an ambush
    # remains subject to ordinary sight, without a free marker for its foe.
    exposed=getattr(c,'revealed',{})
    pending={j for j,r in getattr(c,'plans',{}).items() if r and r[0]=='隱藏' and j not in exposed}
    chief = fallback_marker(view,side,getattr(c,'hidden',()),pending)
    if not chief or chief.owner!=i:
        return None
    from factions import native_side
    b = c.b
    if (view.scene is not b.scene or not getattr(c, 'frame', 0)
            or i in view.inactive and i not in view.withdrawing
            or not any(chief is q for q in view.units.get(i,()))
            or i not in b.units or b.roles.get(i) != chief.role
            or getattr(c, 'identities', {}).get(i, chief.role) != chief.role
            or native_side(i) != chief.team or getattr(c, 'sides', {}).get(i, chief.team) != chief.team
            or chief.team not in opponents_of(b, side)):
        return None
    return chief


def public_commander(c,i,side):
    """Last-formation pursuit is legal only with current target information."""
    view=getattr(c,'sight',None)
    q=last_commander(view,i,side)
    if not q or i in getattr(c,'hidden',()):return None
    if revealed_unit(c,i,side) is q:return q
    from factions import native_side
    if (getattr(c,'frame',0) and view.scene is c.b.scene and i in c.b.units and native_side(i)==q.team
            and c.b.roles.get(i)==q.role and getattr(c,'identities',{}).get(i,q.role)==q.role
            and getattr(c,'sides',{}).get(i,q.team)==q.team and q.team in opponents_of(c.b,side)
            and view.spotted(q.team,(q.x,q.z),q.y,observer_side=side)):
        return q


def collapsed_targets(c, side):
    """Public enemy heads with no other independent active or pending formation.

    Pending formations still count. Do not publish hidden heads, subordinate
    units or an unseen position inside a base.
    """
    return {i: (chief.x, chief.z)
            for i in getattr(getattr(c, 'sight', None), 'last_chiefs', {})
            if (chief := public_commander(c, i, side)) is not None}


def read_scouts(b):
    """Live squad centres, including ordinary soldiers and base guards."""
    data=b.read(b.roster-0x2b8,0x35200)
    if not data or len(data)!=0x35200:return None
    def word(off):return struct.unpack_from('<I',data,off)[0]
    if word(0x35190)!=slots_tc.COUNT:return None
    rows=[]
    team_count=3 if three_way(b) else 2
    chiefs=set()
    retreat=set()
    departed=set()
    for j in range(1,300):
        p=0x5020+j*616
        if word(p+24)!=j or not word(p+16) or data[p+80]&7:continue
        owner=word(p+68)
        if not 2<=owner<80 or not 0<word(p+40)<=word(p+36)<=30:continue
        r=0x2b8+owner*248
        flags=word(r+68)
        if word(r+32)!=owner or not flags or flags&3:continue
        if owner<60 and flags&4:departed.add(owner)
        elif owner<60 and flags&8:retreat.add(owner)
        team=word(r+40)
        if team>=team_count:continue
        x,y,z=struct.unpack_from('<fff',data,p)
        if not (0<x<96000 and 0<z<96000 and -20000<y<40000):continue
        yaw=struct.unpack_from('<f',data,p+32)[0]
        role=word(p+48)
        if role>=467:continue
        role=getattr(b.scene,'aliases',{}).get(role,role)
        if (not word(p+28) and word(p+16)&1 and 0<word(p+56)<=1000 and (role in ROLES or 345<=role<=349)
                and struct.unpack_from('<H',data,r+188)[0]==j):chiefs.add(owner)
        alive=bool(word(p+16)&1 and 0<word(p+56)<=1000)
        rows.append(Scout(j,owner,team,x/1000,z/1000,y/1000,yaw,role,word(p+28),alive))
    gates=read_gates(b.scene,b.read,b.roster-0x2b8)
    if not rows or gates is None or not b.current():return None
    view=Vision(b.scene,rows,gates,inactive_scouts(b.scene,rows,chiefs,departed))
    view.squad_nodes={q.slot:word(0x5020+616*q.slot+72) for q in rows}
    # A defeated auxiliary slot can be reused by an unrelated native squad.
    # Apply the same ownership checks as Bridge.refresh, without changing
    # physical sightings of anything currently walking on the battlefield.
    active=chiefs
    if getattr(b.scene,'extra',None):
        from independent import live
        active={i for i in chiefs if i < 36 or live(b.scene,i,data,0x2b8+i*248)}
    view.deployed, view.last_chiefs = _field_contacts(view,dict(_pending(b.scene,word)),active)
    if retreat:view.exclude_retreats(b.scene,retreat)
    if getattr(b,'approaches',None) and b.frame:
        from story_approach import snapshot
        view.story_frame=snapshot(b,data,chiefs)
        if getattr(b.approaches,'water',None):
            from story_approach import water_control
            view.water_held=water_control(b.scene,data,active-departed)
    view.relations=word(24)
    owned={j:side for side,key in enumerate(('friendly_bases','enemy_bases','yellow_bases')) for j in getattr(b,key,())}
    return view.add_bases(b.scene,owned)

def clear_path(grid,x,z,tx,tz,distance):
    # Only intervening non-traversable tiles block line of sight.
    steps=ceil(distance*4)
    first=(int(x),int(z))
    last=(int(tx),int(tz))
    for k in range(1,steps):
        p=int(x+(tx-x)*k/steps),int(z+(tz-z)*k/steps)
        if p==first or p==last:continue
        i,j=p
        if not (0<=i<96 and 0<=j<96 and 0<grid[96*j+i]<128):return False
    return True

from factions import three_way, opponents_of

def own_officers(c, side):
    """Locations where this army has an active officer to report local state."""
    view = getattr(c, 'sight', None)
    sides = getattr(view, 'sides', ())
    if not 0 <= side < len(sides):
        return
    for q in sides[side]:
        if (q.owner >= 60 or q.team != side or q.sub or not q.officer_alive
                or q.owner in view.inactive or q.role != c.b.roles.get(q.owner)
                or (q.role not in ROLES and not 345 <= q.role <= 349)):
            continue
        yield q.x, q.z


def officer_contact(c, i, side, fallback=None):
    """Require officer sight or the single no-sight contact before targeting.

    The panel's map marker may be a trailing squad. That alone must not grant
    its distant commander as a target or reveal the commander's combat stats.
    With no live sight interface an offline caller can supply its scout sample.
    """
    b, view = c.b, getattr(c, 'sight', None)
    if i not in b.units:return None
    position = getattr(c, 'map_position', None)
    if hasattr(b, 'sight') and (not getattr(c, 'frame', 0) or not hasattr(view, 'spotted')):
        return None
    public = revealed_unit(c, i, side)
    if public:
        return public.x, public.z
    if i in getattr(c, 'hidden', ()):return None
    if view is None or not hasattr(view, 'spotted'):
        return position(i, side) if position else fallback
    if i in view.inactive and i not in view.withdrawing:return None
    if position and position(i, side) is None:return None
    from factions import native_side
    team = native_side(i)
    for q in view.units.get(i, ()):
        if (not q.sub and q.officer_alive and q.team == team
                and view.spotted(team, (q.x, q.z), q.y, observer_side=side)
                and q.role == b.roles.get(i)):
            return q.x, q.z
    return None

class Vision:
    def __init__(self,scene,rows,gates=None,inactive=(),*,pending=None):
        self.grid=scene.grid
        self.gates=gates or {}
        self.scene=scene
        self.sides=([],[],[]) if three_way(scene) else ([],[])
        self.units={}
        self.bases=tuple({} for _ in self.sides)
        self.observed={}
        self.contacts={}
        self.buckets=tuple({} for _ in self.sides)
        # A normal search visits a 3x3 neighbourhood of six-square buckets.
        # Keep the handful of 眼力 officers separate, including subordinates.
        self.extended=tuple([] for _ in self.sides)
        self.inactive=set(inactive)
        self.withdrawing=set()
        for q in rows:
            # Retreating troops remain visible, but cannot reveal an attack.
            if q.owner not in self.inactive:
                self.sides[q.team].append(q)
                if ranges(q)[0]>RANGE:self.extended[q.team].append(q)
                else:self.buckets[q.team].setdefault((int(q.x/RANGE),int(q.z/RANGE)),[]).append(q)
            self.units.setdefault(q.owner,[]).append(q)
        self.deployed, self.last_chiefs = _field_contacts(self, pending)
        self.fallbacks={}
    def add_bases(self,scene,ownership):
        self.fallbacks.clear()
        self.bases=tuple({} for _ in self.sides)
        self.observed.clear()
        self.contacts.clear()
        for j,side in ownership.items():
            if side not in range(len(self.sides)) or j not in getattr(scene,'forts',{}):continue
            x,z=scene.forts[j]
            # Virtual lookouts never join the set of real melee targets.
            men=[q for q in self.units.get(60+j,()) if q.team==side]
            nearest=min(men,key=lambda q:(q.x-x)**2+(q.z-z)**2,default=None)
            self.bases[side][j]=Scout(-1-j,60+j,side,x+.5,z+.5,nearest.y if nearest else 0.,0.,-1)
        return self
    def exclude_retreats(self,scene,retreat):
        self.fallbacks.clear()
        self.observed.clear()
        self.contacts.clear()
        paused=set(retreat)
        paused.update(i for i,parent in getattr(scene,'escorts',{}).items() if parent in retreat)
        # An active formation loses scouting on retreat, but remains a target.
        # Do not re-enable departed officers, orphans or stale roster entries.
        self.withdrawing.update((paused & self.units.keys())-self.inactive)
        self.inactive.update(paused)
        for side in (*self.sides,*self.extended):
            side[:]=[q for q in side if q.owner not in self.inactive]
        for buckets in self.buckets:
            for key,rows in buckets.items():
                buckets[key]=[q for q in rows if q.owner not in self.inactive]
    def targets(self,side):
        yield from self.sides[side]
        for owner in self.withdrawing:
            for q in self.units[owner]:
                if q.team==side:yield q
    @classmethod
    def from_groups(cls,scene,groups,gates=None,retreat=(),*,affiliations=None):
        sides=affiliations or {}
        live=[q for q in groups if q.count and q.team in (0,1)]
        chiefs={q.owner for q in live if not q.sub and q.leader and (q.role in ROLES or 345<=q.role<=349) and 0<q.hp<=1000}
        inactive=inactive_scouts(scene,live,chiefs,())
        view=cls(scene,(Scout(q.slot,q.owner,sides.get(q.owner,q.team),q.x/1000,q.z/1000,q.y/1000,q.yaw,q.role,q.sub,
                              bool(q.leader and 0<q.hp<=1000))
                        for q in live),gates,inactive)
        if retreat:view.exclude_retreats(scene,retreat)
        return view
    def across(self,start,end):
        return gate_limit(self.grid,self.gates,start,end)==1.
    def contact(self,p,height,t,other_height,reach=MELEE):
        gap=hypot(p[0]-t[0],p[1]-t[1])
        return (gap<=min(MELEE,reach) and abs(height-other_height)<=1.4 and
                self.across(p,t) and clear_path(self.grid,*p,*t,gap))
    def ray(self,watch,yaw,length):
        dx,dz=sin(yaw)*length,cos(yaw)*length
        t=gate_limit(self.grid,self.gates,(watch.x,watch.z),(watch.x+dx,watch.z+dz))
        return watch.x+t*dx,watch.z+t*dz
    def watchers(self,side,x,z):
        if len(self.sides[side])<20:
            yield from self.sides[side]
            return
        a,b=int(x/RANGE),int(z/RANGE)
        yield from self.extended[side]
        index=self.buckets[side]
        for i in range(a-1,a+2):
            for j in range(b-1,b+2):yield from index.get((i,j),())

    def location(self,owner,observer_side=None):
        if not self.observer(owner,observer_side=observer_side):return None
        q=self.contacts[owner if observer_side is None else (owner,observer_side)]
        return q.x,q.z

    def spotted(self,team,point,height,concealed=False,observer_side=None):
        observers=opponents_of(self,team)
        if observer_side is not None:
            observers=(observer_side,) if observer_side in observers else ()
        for side in observers:
            watch=self._spot(side,point,height,concealed)
            if watch:return watch
        return None
    def _spot(self,side,point,height,concealed):
        x,z=point
        for watch in self.watchers(side,x,z):
            # Low ground cannot see over a crest. An elevated guard can look down.
            if height-watch.y>1.4:continue
            dx,dz=x-watch.x,z-watch.z
            reach,close=ranges(watch,concealed)
            if abs(dx)>reach or abs(dz)>reach:continue
            d=hypot(dx,dz)
            if d>reach:continue
            if d>close:
                if isfinite(watch.yaw) and dx*sin(watch.yaw)+dz*cos(watch.yaw)<HALF_COS*d:continue
            if self.across((watch.x,watch.z),point) and clear_path(self.grid,watch.x,watch.z,x,z,d):return watch
        for watch in self.bases[side].values():
            dx,dz=x-watch.x,z-watch.z
            if abs(dx)>BASE_RANGE or abs(dz)>BASE_RANGE or height-watch.y>1.4:continue
            d=hypot(dx,dz)
            if d<=BASE_RANGE and self.across((watch.x,watch.z),point) and clear_path(self.grid,watch.x,watch.z,x,z,d):
                return watch
        return None
    def observer(self,owner,concealed=False,observer_side=None):
        key=owner,concealed,observer_side
        if key not in self.observed:
            for q in self.units.get(owner,()):
                watch=self.spotted(q.team,(q.x,q.z),q.y,concealed,observer_side)
                if watch:
                    if not concealed:self.contacts[owner if observer_side is None else (owner,observer_side)]=q
                    break
            else:watch=None
            self.observed[key]=watch
        return self.observed[key]
