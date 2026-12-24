"""Terrain and melee frontage for Commander battles."""
from collections import defaultdict
from math import hypot,dist
from functools import lru_cache
from struct import iter_unpack
from campaign import split,read_record,terrain
from unit_matchups import MOUNTS
from balance import soldier_count,is_officer,troop_type,contact_roster
from vision import gate_limit,clear_path

def xy(q):return q.x/1000,q.z/1000

def flank(a,b,d):
    # A genuine two-sided attack requires at least 110 degrees of separation.
    x,z=a.x-d.x,a.z-d.z
    u,v=b.x-d.x,b.z-d.z
    p,r=hypot(x,z),hypot(u,v)
    return min(p,r)>=420 and x*u+z*v<=-.3421*p*r

# Bows and stones loosed from a wall top, a cliff edge or a platform onto the ground it overlooks.
STEEP_FIRE=1.50
DOWN_FIRE=1.20

def open_line(sc,gates,a,b,above=False):
    p,r=xy(a),xy(b)
    return (gates is not None and (above or abs(a.y-b.y)<=1400) and gate_limit(sc.grid,gates,p,r)==1.
            and clear_path(sc.grid,*p,*r,dist(p,r)))

@lru_cache(maxsize=18)
def slope_links(area):
    # A single crest tile may have two route nodes, only one of which
    # carries the one-way edge. Include the tile's region as well.
    nodes,grid,_,_=terrain(area)
    links=set()
    paths=split(read_record(177+area))[1]
    for k,(low,out,back) in enumerate(iter_unpack('<3B',paths)):
        high=k//8
        if out!=2 or back or not (0<high<128 and 0<low<128):continue
        links.add((high,low))
        x,z=nodes[high]
        u,v=nodes[low]
        if not (0<x<96 and 0<z<96 and 0<u<96 and 0<v<96):continue
        a,b=grid[96*z+x],grid[96*v+u]
        if 0<a<128 and 0<b<128 and a!=b:links.add((a,b))
    return frozenset(links)

@lru_cache(maxsize=18)
def overlooks(area):
    """(top, foot) regions of the route map: from the top the only way to the foot is to jump down.

    Those are wall walks, cliff edges and platforms. A region joined to the top both ways that
    shares one of its drops stands on the same level, as two stretches of one wall walk do, so
    the top overlooks that neighbour's other feet as well."""
    drops,level=defaultdict(set),defaultdict(set)
    for k,(foot,out,back) in enumerate(iter_unpack('<3B',split(read_record(177+area))[1])):
        top=k//8
        if not (0<top<128 and 0<foot<128) or out!=2:continue
        if back==2:level[top].add(foot)
        elif not back:drops[top].add(foot)
    pairs={(top,foot) for top,feet in drops.items() for foot in feet}
    for top,feet in drops.items():
        for beside in level[top]:
            if feet&drops.get(beside,set()):
                pairs.update((top,foot) for foot in drops[beside] if foot!=top and (foot,top) not in pairs)
    return frozenset(pairs)

class Ground:
    def __init__(self,sc,gates):
        self.sc=sc
        self.gates=gates
        self.slopes=slope_links(sc.area)
        self.drops=overlooks(sc.area)
        self.doors=[(x,z) for doors in (gates or {}).values() for x,z,_,state in doors if state in (1,2,3)]
        self.high={a for a,b in self.slopes}
        self.widths={}

    def node(self,p):
        x,z=p
        if 0<=x<96 and 0<=z<96:return self.sc.grid[int(z)*96+int(x)]
        return 0

    def lane(self,p):
        x,z=p
        n=self.node(p)
        key=int(x),int(z)
        if any(abs(x-u)<1.6 and hypot(x-u,z-v)<=1.6 for u,v in self.doors):
            return '城門',16,16
        if key in self.widths:return self.widths[key]
        fort=self.sc.cells.get(n)
        label=self.sc.bases.get(fort,'')
        def span(dx,dz):
            width=1
            for sign in [-1,1]:
                for k in range(1,7):
                    if not 0<self.node((key[0]+sign*k*dx,key[1]+sign*k*dz))<128:break
                    width+=1
            return width
        width=min(span(1,0),span(0,1),span(1,1),span(1,-1))
        if '關' in label:result='關隘',18,18
        elif '樓船' in label or '江南船' in label:result='船橋',20,24
        elif '射擊台' in label:result='射擊台',24,42
        elif fort is not None:result='據點',32,30
        elif width<=3:result='狹道',22,20
        elif n in self.high:result='坡頂',38,38
        elif width>=10:result='平原',76,72
        else:result='開闊地',48,32
        self.widths[key]=result
        return result


def ranged_part(cmd,q):
    if not soldier_count(q):return 0.
    return cmd.ranged_fraction(q)

def horse_share(cmd,q):
    if not soldier_count(q):return 0.
    def mounted(r):
        return troop_type(r) in MOUNTS
    if q.kind==10:return 1.
    if cmd.models is None:return float(mounted(q.role))
    members=[r for r in cmd.models[q.kind][1:q.full] if 350<=troop_type(r)<375]
    if q.leader and 350<=troop_type(q.role)<375:members.append(q.role)
    return sum(map(mounted,members))/max(1,len(members))

def ranks(cmd,ground):
    """Resolve valid contacts, geometry, elevation and flanking."""
    groups=contact_roster(cmd.groups,cmd)
    cmd.mount_terrain={}
    fronts=defaultdict(list)
    result={}
    if ground.gates is None:return result
    for a in groups.values():
        d=groups.get(a.target)
        if not d or d.team==a.team or cmd.locked(a) or not a.count or not d.count:continue
        gap=hypot(d.x-a.x,d.z-a.z)
        if gap>a.reach:continue
        src=ground.node(xy(a))
        dst=ground.node(xy(d))
        # The game keeps a squad's height only until the squad first moves, and under a wall walk
        # the map has two floors. The squad's own region says which floor it stands on, and the
        # route map says whether that region overlooks the target's.
        steep=(getattr(a,'node',0) or src,getattr(d,'node',0) or dst) in ground.drops
        if abs(a.y-d.y)>1400 and not steep:continue
        n=soldier_count(a)
        bows=n*ranged_part(cmd,a)
        close=n-bows+3*int(is_officer(a))
        if close+bows<=0:continue
        if not open_line(ground.sc,ground.gates,a,d,steep):
            result[a.slot]=(0.,0.,0.,0.,'阻隔',0,0)
            continue
        p=xy(d)
        label,m,b=ground.lane(p)
        origin=ground.lane(xy(a))
        if origin[1]<m and origin[0] in ('狹道','城門','關隘','船橋'):
            label,m,b=origin[0],origin[1],min(b,origin[2])
        # Close fighting keeps its own slope rule. A squad that overlooks its target is never below it.
        downhill=(src,dst) in ground.slopes or a.y-d.y>=600
        uphill=not steep and ((dst,src) in ground.slopes or d.y-a.y>=600)
        fronts[a.team].append((a,d,gap,close,bows,label,m,b,downhill,uphill,steep))
    for entries in fronts.values():
        entries.sort(key=lambda row:(row[2],not is_officer(row[0]),row[0].slot))
        for idx,(a,d,gap,close,bows,label,m,b,down,up,steep) in enumerate(entries):
            near=[]
            for k,row in enumerate(entries):
                other=row[1]
                if (abs(d.y-other.y)<=1400 and (d.x-other.x)**2+(d.z-other.z)**2<=3300**2):
                    near.append((k,row))
            label,m=min(((row[5],row[6]) for k,row in near),key=lambda v:v[1])
            b=min(row[7] for k,row in near)
            # Flanking still rewards real angles, without a hard headcount gate.
            wings=False
            if close and m>16 and gap<=2000:
                wings=any(row[3] and row[2]<=2000 and dist(xy(d),xy(row[1]))<1.8
                          and flank(a,row[0],d) and open_line(ground.sc,ground.gates,row[0],d)
                          for k,row in near if k!=idx)
            melee=fire=1.
            own=ground.lane(xy(a))[0]
            range_mod=STEEP_FIRE if steep else DOWN_FIRE if down else .82 if up else 1.12 if own=='射擊台' else 1.
            charge=1.10 if down else .89 if up else 1.
            if wings:charge*=1.12
            if a.kind in (5,7,8,10) or troop_type(a.role) in MOUNTS:
                terrain=-.22 if label in ('狹道','船橋','關隘','城門') else .12 if label in ('開闊地','平原') else 0.
                # Save the unmounted multiplier separately for real actors.
                # The formation summary continues to show the average.
                cmd.mount_terrain[a.slot]=charge,terrain
                charge*=1.+horse_share(cmd,a)*terrain
            result[a.slot]=(melee*charge,fire*range_mod,melee,fire,label,m,b,steep)
    return result
