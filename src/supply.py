"""Shared base recruitment rules. Coordinates are map tiles, time is SM5 frames.

Supply and travel_time retain the old marker model for offline comparisons.
Live battles dispatch real squads through supply_field.SupplyField.
"""
from dataclasses import dataclass
from math import hypot,log

PERIOD_SECONDS=20
PERIOD=60*PERIOD_SECONDS
QUOTAS=(4,6,10)
MAX_SPEED_BONUS=.40
JOIN=.6
SPEED=1.
REACH=3
TRAVEL_SPEED=6.
APPROACH=3.
EXPONENT=log(.25)/log(.60)

def travel_time(distance,mei=0):
    duration=max(0.,distance-APPROACH)/TRAVEL_SPEED+max(0.,min(distance,APPROACH)-JOIN)/SPEED
    return duration/speed_factor(mei)

def reach_bonus(rating):
    """Shared convex curve. 60 earns a quarter of the maximum bonus."""
    return (min(100,max(0,rating))/100.)**EXPONENT

def recruits(base,zhi):
    return int(base*(1+2*reach_bonus(zhi))+.5+1e-9)

def speed_factor(mei):
    """倍率 relative to the soldier's native march. 魅 60 adds 10%, 100 adds 40%."""
    return 1+MAX_SPEED_BONUS*reach_bonus(mei)

def reach_limit(farthest,zhi):
    return REACH+int(max(0,farthest-REACH)*reach_bonus(zhi)+1e-9)

@dataclass(frozen=True)
class Post:
    site:int
    team:int
    size:int
    x:float
    z:float
    zhi:int=0
    mei:int=0
    extra_reach:int=0

@dataclass(frozen=True)
class Force:
    owner:int
    team:int
    x:float
    z:float
    missing:int
    identity:tuple=()

def allocation(posts,forces,quotas=QUOTAS,route=None):
    """One shared quota per base. Finish the closest shortage, then pass on the rest."""
    stock={p.site:recruits(quotas[p.size-1],p.zhi) for p in posts if p.size in (1,2,3)}
    need={q.owner:q.missing for q in forces if q.missing>0}
    pairs=[]
    for p in posts:
        if not stock.get(p.site):continue
        for q in forces:
            if p.team!=q.team or q.owner not in need:continue
            distance=route(p,q) if route else hypot(q.x-p.x,q.z-p.z)
            if distance is not None:pairs.append((distance,p.site,q.owner))
    result=[]
    for _,site,owner in sorted(pairs):
        n=min(stock[site],need[owner])
        if n<=0:continue
        result.append((site,owner,n))
        stock[site]-=n
        need[owner]-=n
    return result

@dataclass
class March:
    site:int
    owner:int
    team:int
    identity:tuple
    x:float
    z:float
    count:int
    course:tuple=()
    steps:tuple=()

    def walk(self,q,seconds):
        # Move along the road at the travel rate. Slow down for the last
        # three tiles, even when the current tick spans both speeds.
        if self.steps:
            x,z=self.steps[0]
            u,v=self.steps[-1]
            remaining=hypot(x-self.x,z-self.z)+len(self.steps)-1+hypot(q.x-u,q.z-v)
        else:remaining=hypot(q.x-self.x,q.z-self.z)
        fast=min(seconds,max(0.,remaining-APPROACH)/TRAVEL_SPEED)
        travel=fast*TRAVEL_SPEED+(seconds-fast)*SPEED
        # Waypoints end in the recipient's tile. A wall on the last leg
        # must never turn a short straight-line distance into a delivery.
        while True:
            x,z=self.steps[0] if self.steps else (q.x,q.z)
            distance=hypot(x-self.x,z-self.z)
            if distance>travel:
                self.x+=(x-self.x)*travel/distance
                self.z+=(z-self.z)*travel/distance
                return not self.steps and distance-travel<=JOIN+1e-9
            self.x,self.z=x,z
            if not self.steps:return True
            travel-=distance
            self.steps=self.steps[1:]

class Supply:
    def __init__(self,quotas=QUOTAS):
        self.quotas=quotas
        self.last=None
        self.marches=[]
        self.sent=self.joined=0

    def step(self,frame,posts,forces,deliver,routes=None):
        if self.last is not None and frame<self.last:self.__init__(self.quotas)
        if frame==self.last:return
        tick=frame//PERIOD
        previous=self.last if self.last is not None else max(0,frame-1)
        seconds=(frame-previous)/60
        self.last=frame
        sources={p.site:p for p in posts}
        units={q.owner:q for q in forces}
        missing={q.owner:q.missing for q in forces}
        moving=[]
        for m in self.marches:
            p=sources.get(m.site)
            q=units.get(m.owner)
            if not p or not q or p.team!=m.team or q.team!=m.team or q.identity!=m.identity:continue
            m.count=min(m.count,missing[m.owner])
            if m.count<=0:continue
            if routes and not routes.follow(p,q,m):continue
            if m.walk(q,seconds*speed_factor(p.mei)):
                paid=deliver(q.owner,m.count)
                if not 0<=paid<=m.count:raise ValueError('invalid delivered count')
                self.joined+=paid
                m.count-=paid
                missing[q.owner]-=paid
                if not m.count:continue
            missing[q.owner]-=m.count
            moving.append(m)
        self.marches=moving
        if tick<=previous//PERIOD:return
        demand=[Force(q.owner,q.team,q.x,q.z,missing[q.owner],q.identity) for q in forces]
        for site,owner,n in allocation(posts,demand,self.quotas,routes.distance if routes else None):
            p=sources[site]
            q=units[owner]
            self.marches.append(March(site,owner,p.team,q.identity,p.x,p.z,n))
            self.sent+=n

    def report(self):
        return dict(sent=self.sent,joined=self.joined,frame=self.last,
                    marches=[dict(site=m.site,team=m.team,owner=m.owner,x=round(m.x,3),
                                  z=round(m.z,3),count=m.count) for m in self.marches])
