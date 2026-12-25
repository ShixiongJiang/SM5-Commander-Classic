"""Single-use traps. Preparation needs a stationary, unengaged formation.
Only actual entry after arming detonates a trap. Positions use map tiles.
"""
import actor_layout as slots_tc
from functools import lru_cache
from math import dist
from dataclasses import replace
from struct import unpack_from
from balance import is_general
from rest import IDLE_RADIUS
from personality import LABELS
from stratagems import FPS,PREPARATIONS,followers,location
from war_ground import overlooks,slope_links
from woodland import forest_id
from prepared_effects import PreparedEffects,placement
from campaign import terrain

FIRE,ROCK=PREPARATIONS
PREP_TIME=30*FPS
ROCK_REACH=4.5

def region(scene,q):
    if 0<=q.x<96000 and 0<=q.z<96000:
        return scene.grid[int(q.z//1000)*96+int(q.x//1000)]
    return 0

@lru_cache(maxsize=18)
def low_regions(area):
    # A one-way drop is measured by the original route map, not a guess
    # from the camera Y coordinate (zero for many moving squads).
    result={}
    for upper,lower in overlooks(area)|slope_links(area):
        if upper!=lower:result.setdefault(upper,set()).add(lower)
    return {k:tuple(sorted(v)) for k,v in result.items()}

@lru_cache(maxsize=18)
def cliff_edges(area):
    """Tiles within actual range of at least one connected lower tile."""
    grid=terrain(area)[1]
    low=low_regions(area)
    result={}
    for p,high in enumerate(grid):
        if high not in low:continue
        x,z=p%96,p//96
        feet=set()
        for v in range(max(0,z-5),min(96,z+6)):
            for u in range(max(0,x-5),min(96,x+6)):
                key=grid[v*96+u]
                if key in low[high] and (u-x)**2+(v-z)**2<=(ROCK_REACH+.71)**2:
                    feet.add(key)
        if feet:result[p]=tuple(sorted(feet))
    return result

def foot(scene,q):
    if not (0<=q.x<96000 and 0<=q.z<96000):return ()
    return cliff_edges(scene.area).get(int(q.z//1000)*96+int(q.x//1000),())

def moved(start,point):
    if dist(start,point)<=IDLE_RADIUS/1000:return False
    # Native 待機 may walk a few steps to the centre of the same tile.
    middle=tuple(int(v)+.5 for v in start)
    return (tuple(map(int,start))!=tuple(map(int,point)) or
            dist(point,middle)>dist(start,middle) or
            dist(point,start)>dist(start,middle)+.04)

def in_area(scene,r,d):
    if r['kind']==FIRE:
        if r['site'] is not None:return scene.base_at(d.x,d.z)==r['site']
        return r['forest'] is not None and forest_id(scene,d.x,d.z)==r['forest']
    if region(scene,d) not in r['feet'] or dist(r['point'],location(d))>ROCK_REACH:return False
    # A known equal or higher walk at the same x/z must not be hit.
    return not (r['height'] and d.y and r['height']<=d.y)

def same_area(a,b):
    if a['team']!=b['team'] or a['kind']!=b['kind']:return False
    if a['kind']==FIRE:return (a['site'],a['forest'])==(b['site'],b['forest'])
    return dist(a['point'],b['point'])<1 and not set(a['feet']).isdisjoint(b['feet'])


def rock_position(ab, impact):
    """Visual ground from the closest loaded actor, fixed at the hit's X/Z.

    Off-camera squad heights are often zero, including on high terrain.
    Wait for a nearby model if the area has not streamed in yet.
    """
    if not ab:return
    x,_,z=impact[:3]
    best=1400**2
    point=None
    for slot in range(1,min(slots_tc.COUNT,len(ab)//728)):
        pos=slot*728
        if unpack_from('<I',ab,pos)[0]!=0x71f8a4:continue
        ax,ay,az=unpack_from('<3f',ab,pos+20)
        gap=(ax-x)**2+(az-z)**2
        if not gap<best:continue
        floor=unpack_from('<f',ab,pos+0x1d0)[0]
        maximum,hp=unpack_from('<2f',ab,pos+256)
        if (0<hp<=maximum<=20000 and -20000<floor<40000 and
                -75<=ay-floor<=600 and unpack_from('<H',ab,pos+0x38)[0]==slot):
            best,point=gap,(x,floor,z)
    return point

def primary_bodies(leaders,attached,ab):
    """Physical primary positions, never map contacts or advance squads."""
    result={}
    for i,d in leaders.items():
        if i in attached or d.sub or not d.count or not is_general(d):continue
        if d.active&1:
            # Field.actor_rows validated model, team, leader, slot and HP.
            # An actor still streaming in is unknown, not a crossing.
            if not ab or not d.observed or d.observed<=0 or not 1<=d.actor<slots_tc.COUNT:continue
            x,y,z=unpack_from('<3f',ab,728*d.actor+20)
            d=replace(d,x=x,y=y,z=z)
        elif d.actor!=slots_tc.EMPTY or d.observed is not None and d.observed<=0:continue
        if 0<d.x<96000 and 0<d.z<96000 and -20000<d.y<40000:
            result[d.slot]=d
    return result

class Traps:
    def __init__(self):
        self.effects=PreparedEffects()
        self.active={}
        self.outside={}
        self.placements={}
        self.options={}
        self.notices=[]

    def announce(self,r,frame,phase,reason='',target=None,initial=False):
        uid=r['id'] if initial else r['id']+'-'+phase
        self.notices.append(dict(id=uid,frame=frame,kind=r['kind'],phase=phase,
                team=r['team'],command_side=r.get('command_side',r['team']),source=r['source'],role=r['role'],site=r.get('site'),
                point=location(target) if target else r.get('point'),
                target=target.owner if target else None,reason=reason,
                target_slot=target.slot if target else None,target_role=target.role if target else None,
                target_sub=target.sub if target else None))

    def step(self,frame,scene,groups,leaders,tactics,posts,orders,blocked,players,tower_targets,ab=None,*,affiliations=None):
        sides=affiliations or {}
        if self.notices and self.notices[0]['frame']+5*FPS<=frame:
            self.notices=[r for r in self.notices if r['frame']+5*FPS>frame]
        attached=followers(scene)
        busy={i for i,p in posts.items() if p.get('combat')}
        busy.update(groups[j].owner for j in tower_targets if j in groups)
        # A tower's target may be an attached, separately numbered detachment.
        for i,parent in attached.items():
            if i in busy:busy.add(parent)
        def eligible(q):
            i=q.owner
            p=posts.get(i)
            if (not p or not p.get('general') or i in players or i in attached or
                    q.team not in (0,1) or not q.count or not is_general(q) or
                    q.observed is not None and q.observed<=0):return '此隊無法布置計策'
            if i in blocked:return '部隊狀態不允許準備'
            if i in busy:return '交戰或遭射擊中，無法準備'
            if p.get('phase') in ('prepare','march') or p.get('surge_active'):return '突擊中，無法準備'
            return ''
        self.options={}
        for i,q in leaders.items():
            if not is_general(q):continue
            point=location(q)
            site=tactics.sites.get(q.slot)
            forest=None if site is not None else forest_id(scene,q.x,q.z)
            feet=foot(scene,q)
            reason=eligible(q)
            self.options[str(i)]={FIRE:reason or ('' if site is not None or forest is not None
                                                    else '火計須在據點或森林準備'),
                                  ROCK:reason or ('' if feet else '落石須在高地或崖邊準備'),
                                  'site':site,'forest':forest,'feet':feet,'point':point}
        for req in orders:
            kind=req['kind']
            if kind not in PREPARATIONS:continue
            i=req['source']
            q=leaders.get(i)
            opt=self.options.get(str(i),{})
            r=dict(id=req['id'],source=i,team=q.team if q else -1,role=req['source_role'],
                   kind=kind,started=frame,ready=frame+(20*FPS if q and "築城" in LABELS.get(q.role,()) else PREP_TIME),end=0,point=opt.get('point'),
                   site=opt.get('site') if kind==FIRE else None,forest=opt.get('forest') if kind==FIRE else None,
                   feet=opt.get('feet',()) if kind==ROCK else (),height=q.y if q else 0)
            if i in sides:r['command_side']=sides[i]
            problem=opt.get(kind,'武將不在場')
            if not q or i!=req['target'] or q.role!=req['source_role'] or q.role!=req['target_role']:
                problem='武將已變更'
            elif i in self.active or any(same_area(r,t) for t in self.active.values()):
                problem='已布置此計策'
            if problem:
                self.announce(r,frame,'cancel',problem,initial=True)
                continue
            self.active[i]=r
            self.outside[i]=set()
            self.announce(r,frame,'start',initial=True)
        self.effects.bodies=(primary_bodies(leaders,attached,ab)
                             if self.active or self.effects.active else {})
        for i,r in tuple(self.active.items()):
            if frame<r['ready']:
                q=leaders.get(i)
                problem=('武將已離隊' if not q or (q.team,q.role)!=(r['team'],r['role'])
                         or sides.get(i,q.team)!=r.get('command_side',r['team']) else eligible(q))
                if not problem and (moved(r['point'],location(q)) or
                        r['kind']==FIRE and not in_area(scene,r,q) or
                        r['kind']==ROCK and not set(foot(scene,q)).intersection(r['feet'])):
                    problem='離開布置位置'
                if problem:
                    self.announce(r,frame,'cancel',problem)
                    self.active.pop(i)
                    self.outside.pop(i)
                    self.placements.pop(i,None)
                    continue
                # The last valid preparation sample owns the trap. At the
                # ready tick the caster may already be gone or reassigned.
                self.placements[i]=placement(q,tactics,r['started'])
            # Track crossings during preparation too. An enemy already
            # inside at completion must go out and come back. A streaming
            # gap is neither an exit nor an entry.
            previous=self.outside[i]
            entrants=[]
            for d in self.effects.bodies.values():
                if d.team!=1-r['team']:continue
                key=(d.team,d.owner,d.role)
                if not in_area(scene,r,d):
                    previous.add(key)
                elif key in previous:
                    previous.remove(key)
                    entrants.append(d)
            if frame<r['ready']:continue
            if not r.get('armed'):
                r['armed']=True
                self.announce(r,frame,'ready')
            # Resolve simultaneous crossings together: a friendly specialist
            # entering on this tick can protect the other entrants as well.
            if not entrants:continue
            breaker=next((a for a in entrants if (a.team,a.owner) in tactics.gold.disarm),None)
            if breaker:
                self.announce(r,frame,'cancel','陷阱遭拆除',target=breaker)
                self.active.pop(i)
                self.outside.pop(i)
                self.placements.pop(i,None)
                continue
            d=min(entrants,key=lambda v:(dist(location(v),r['point']),v.slot))
            setup=self.placements[i]
            row=self.effects.trigger(frame,r['kind'],setup.origin,d,tactics,r['site'],setup=setup)
            if row:
                self.announce(r,frame,'trigger',target=d)
                self.active.pop(i)
                self.outside.pop(i)
                self.placements.pop(i)
        # Rendering is optional. Keep the original cast, pulses and control
        # windows independent from the camera and from native specials.
        for cast in self.effects.active.values():
            row=cast.prepared
            if row['kind']==ROCK and 'rock_at' not in row and frame<cast.end:
                point=rock_position(ab,cast.impact)
                if point:row['rock_at']=point
        for i,opt in self.options.items():
            q=leaders[int(i)]
            if q.owner in self.active:
                opt[FIRE]=opt[ROCK]='此隊已有準備中的計策或已設伏'
            elif self.active:
                for t in self.active.values():
                    k=t['kind']
                    if not opt[k] and same_area(dict(opt,kind=k,team=q.team),t):
                        opt[k]='友軍已在此處布置相同計策'

    def report(self):
        return {str(i):r.copy() for i,r in self.active.items()}
