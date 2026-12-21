"""Downhill raids on fort entry and high-ground attacks, in battle frames."""
from collections import defaultdict,deque
from math import hypot
from functools import lru_cache
from struct import iter_unpack
from heapq import heappop,heappush
from campaign import read_record,split,terrain
from retreat_route import exits
from balance import troop_type
from vision import MELEE,SETUP_FRAMES,clear_path
from personality import order_trait
from war_ground import slope_links

MIN_DROP=600
ARCHER_GRACE_FRAMES=8*60

def measured_drop(high,low):
    # Moving SM5 squads often report Y=0 on perfectly level ground. It
    # cannot be used as a height at either end of a comparison.
    return high!=0 and low!=0 and high-low>=MIN_DROP

@lru_cache(maxsize=18)
def approaches(area):
    """Real one-way drops and the bidirectional approach immediately before each.
    A second region sharing a tile with a high node isn't itself a cliff.
    """
    paths=split(read_record(177+area))[1]
    drops=set()
    roads=defaultdict(set)
    for k,(dst,out,back) in enumerate(iter_unpack('<3B',paths)):
        src=k//8
        if not (0<src<128 and 0<dst<128 and out==2):continue
        if back==0:drops.add((src,dst))
        elif back==2:roads[src].add(dst)
    return frozenset(drops|{(n,d) for h,d in drops for n in roads[h] if n!=d})

@lru_cache(maxsize=18)
def _links(area):
    """Reverse the native directed links for one search per destination."""
    nodes=terrain(area)[0]
    edges=exits(area)
    incoming=defaultdict(list)
    neighbours=defaultdict(set)
    for src,dst in edges:
        if not src:continue
        x,z=nodes[src]
        u,v=nodes[dst]
        cost=max(1,round(1000*hypot(x-u,z-v)))
        incoming[dst].append((src,cost,(dst,src) not in edges))
        neighbours[src].add(dst)
        neighbours[dst].add(src)
    return dict(incoming),dict(neighbours)


def closed_links(scene,gates,held):
    """Block ordinary gate crossings, never turn a sealed gate into a drop.

    A one-way landing from a cliff on another wall has no door at that
    edge. For instance 虎牢關 34→13 is independent of doors 37 and 69.
    """
    if not gates:return frozenset()
    _,neighbours=_links(scene.area)
    edges=exits(scene.area)
    blocked=set()
    for node,doors in gates.items():
        friendly=scene.cells.get(node) in held
        for other in neighbours.get(node,()):
            if any(out==other and (state==3 or state==2 and friendly)
                   for _,_,out,state in doors):continue
            if (((other,node) in edges and (node,other) in edges) or
                    any(out==other for _,_,out,_ in doors)):
                blocked.update(((node,other),(other,node)))
    return frozenset(blocked)


@lru_cache(maxsize=256)
def route_regions(area,node,blocked=frozenset()):
    """Origins with a shortest directed route using at least one drop.

    A nearby ordinary entrance should not enable a distant cliff detour.
    Walk backwards over incoming links only. Their cost is strictly positive
    so all equally short predecessors are known before a node is expanded.
    Keep native direct drops and their original immediate approaches too.
    """
    incoming,_=_links(area)
    costs={node:0}
    downhill=set()
    queue=[(0,node)]
    while queue:
        total,dst=heappop(queue)
        if costs[dst]!=total:continue
        for src,length,drop in incoming.get(dst,()):
            if (src,dst) in blocked:continue
            candidate=total+length
            known=costs.get(src)
            if known is not None and candidate>known:continue
            if candidate!=known:
                costs[src]=candidate
                downhill.discard(src)
                heappush(queue,(candidate,src))
            if drop or dst in downhill:downhill.add(src)
    for high,_,drop in incoming.get(node,()):
        if drop and (high,node) not in blocked:
            downhill.add(high)
            downhill.update(n for n,_,one_way in incoming.get(high,())
                            if n!=node and not one_way and (n,high) not in blocked)
    downhill.discard(node)
    return frozenset(downhill)


def cliff_attacks(scene,orders,groups,leaders,ownership,unavailable,gates=()):
    """Authorize the native route before the first turn away from the cliff.

    All troops keep using the original capture order. Permit stragglers to
    follow their officer after he lands. No sight or raid tests are relaxed.
    """
    if not orders or not hasattr(scene,'area') or gates is None:return {}
    blocked={}
    result={}
    for q in groups.values():
        i=q.owner
        if i not in orders or i in unavailable or i in result:continue
        chief=leaders.get(i)
        if not chief or chief.team!=q.team or not q.count or not q.node:continue
        site,node=orders[i]
        if ownership.get(site)!=1-q.team or scene.cells.get(node)!=site:continue
        if q.team not in blocked:
            held={k for k,t in ownership.items() if t==q.team}
            blocked[q.team]=closed_links(scene,gates,held)
        if q.node in route_regions(scene.area,node,blocked[q.team]):
            result[i]=(site,node)
    return result

class Downhill:
    def __init__(self):
        self.tracks={}
        self.spotted={}
        self.spent={}
        self.positions={}
        self.raided={}
        self.crossings={}
        self.fighting={}
        self.attacked=set()
        self.archer_grace={}
        self.forts={}
        self.last=None

    def check(self,frame,scene,groups,leaders,blocked,vision,window,handled,tactics=None):
        # A sight sample on impact alone cannot work: all melee opponents
        # see in every direction. Remember the last unseen approach by squad.
        self.forts={}
        self.attacked=set()
        if vision is None or (self.last is not None and (frame<self.last or frame-self.last>60)):
            self.tracks.clear()
            self.spotted.clear()
            self.positions.clear()
            self.raided.clear()
            self.crossings.clear()
            self.fighting.clear()
            self.archer_grace.clear()
        self.last=frame
        if vision is None:
            self.tracks.clear()
            self.spotted.clear()
            return {}
        # A unit can be a valid victim even when it has lost scouting
        # and attacking privileges. Hidden and gone squads stay excluded.
        targets_blocked=set(blocked)|(vision.inactive-vision.withdrawing)
        blocked=set(blocked)|vision.inactive
        rows=defaultdict(list)
        for a in groups.values():
            if a.owner<60 and not a.aux_guard and a.count and a.owner in leaders and a.team==leaders[a.owner].team:
                rows[a.owner].append(a)
        tracks={}
        exposed={}
        spent={}
        attacks={}
        grid=scene.grid
        slopes=slope_links(scene.area) if hasattr(scene,'area') else ()
        def tile(q):
            x,z=int(q.x/1000),int(q.z/1000)
            return grid[96*z+x] if 0<=x<96 and 0<=z<96 else 0
        # A base is contested by actual attacks, not mere presence, sight,
        # or an order to march there. Bridge short target changes in melee.
        ownership=tactics.ownership if tactics else {}
        station=tactics.station if tactics else {}
        cells=getattr(scene,'cells',{})
        busy={s:stamp for s,stamp in self.fighting.items()
              if ownership.get(s)==stamp[0] and 0<=frame-stamp[1]<SETUP_FRAMES}
        # A roll opens the fight even before melee. Keep it spent while
        # invaders occupy the fort, including during the garrison's 混亂.
        raided={s:side for s,side in self.raided.items() if s in busy}
        if raided:
            for units in rows.values():
                for a in units:
                    site=cells.get(tile(a))
                    if raided.get(site)==1-a.team:
                        busy[site]=(1-a.team,frame)
        battles=busy.copy()
        # Only a real incoming attack or raid puts an empty site under fire.
        # Outgoing garrison shots and the raid grace timer are kept separate.
        attacked=self.attacked
        defensive_fire=defaultdict(set)
        other_defenders=set()
        positions={}
        crossings={}
        claimed=set()
        def local_base(q):
            site=cells.get(tile(q))
            if site is not None and ownership.get(site)==q.team:return site
            return station.get(q.slot)
        # Include attacks by guards, deputies and independent squads. Use
        # the preceding state for the opening hit, not this frame's new fight.
        if ownership:
            for a in groups.values():
                d=groups.get(a.target)
                if (not d or not a.count or not d.count or a.team==d.team or
                    a.owner in blocked or d.owner in targets_blocked or abs(a.y-d.y)>1400):continue
                gap=hypot(a.x-d.x,a.z-d.z)
                if gap>a.reach:continue
                site=local_base(d)
                if site is None:site=local_base(a)
                if site is None:continue
                p=(a.x/1000,a.z/1000)
                t=(d.x/1000,d.z/1000)
                if vision.across(p,t) and clear_path(grid,*p,*t,gap/1000):
                    battles[site]=(ownership[site],frame)
                    if a.team==ownership[site]:
                        defensive_fire[site].add(d.owner)
                        if not ((a.owner==60+site or a.aux_guard) and troop_type(a.role)==358):
                            other_defenders.add(site)
                    else:
                        attacked.add(site)
        # Only the formation that drew the opening garrison arrows can
        # still descend. Repeated arrows never move the original deadline.
        archer_grace={}
        for site,(identity,until) in self.archer_grace.items():
            owner,role,team,slot=identity
            leader=leaders.get(owner)
            if (site in busy and frame<=until and leader and owner in rows
                    and (leader.role,leader.team,leader.slot)==(role,team,slot)
                    and owner not in blocked and owner not in handled):
                archer_grace[site]=(identity,until)
        for site,owners in defensive_fire.items():
            if site in other_defenders or len(owners)!=1:
                archer_grace.pop(site,None)
                continue
            owner=next(iter(owners))
            if site not in busy and owner in rows and owner not in blocked and owner not in handled:
                leader=leaders[owner]
                identity=(owner,leader.role,leader.team,leader.slot)
                archer_grace[site]=(identity,frame+ARCHER_GRACE_FRAMES)
            elif site in archer_grace and archer_grace[site][0][0]!=owner:
                archer_grace.pop(site)
        def open_for(site,owner):
            return site not in busy or (site in archer_grace and archer_grace[site][0][0]==owner)
        def landing_targets(a,site):
            # Only actual defenders in the destination base can receive
            # the raid. The existing strike code limits nearby splash and
            # selects the strongest defending reader for the whole base.
            p=(a.x/1000,a.z/1000)
            for d in groups.values():
                if (not d.count or d.team==a.team or d.owner not in leaders
                        or d.owner in targets_blocked or d.team!=leaders[d.owner].team
                        or cells.get(tile(d))!=site):continue
                if abs(a.y-d.y)>1400:
                    # Native movement can clear Y on an active cliff landing.
                    # Trust the matching garrison floor only, never another layer.
                    if not (a.y==0 and d.y>0 and a.node and a.node==d.node==tile(a)==tile(d)
                            and (d.owner==60+site or d.aux_guard)
                            and not scene.bases.get(site,'').endswith(('射擊台','射擊臺'))):continue
                gap=hypot(a.x-d.x,a.z-d.z)
                t=(d.x/1000,d.z/1000)
                if vision.across(p,t) and clear_path(grid,*p,*t,gap/1000):
                    yield (gap,d.owner,a.slot,d.slot,site)
        for i,units in rows.items():
            chief=leaders[i]
            grace=window+(order_trait(chief.role).downhill-4)*60
            key=(i,chief.role,chief.team)
            if i in handled:spent[key]=frame
            elif key in self.spent:spent[key]=self.spent[key]
            if i in blocked or i in handled:continue
            visible=vision.observer(i) is not None
            if visible:exposed[key]=self.spotted.get(key,frame)
            # Re-arm only after breaking off, out of sight, for two seconds.
            rearming=key in spent
            if rearming and visible:spent[key]=frame
            contacts=[]
            openings=[]
            fighting=False
            for a in units:
                sid=(key,a.slot,a.role,a.sub)
                # The landing itself triggers the roll, even without an
                # attack target. Navigation nodes can lag behind the tile.
                cell=tile(a)
                site=cells.get(cell)
                previous=self.positions.get(sid)
                positions[sid]=(cell,a.y,a.x,a.z)
                crossed=False
                if previous:
                    old,height,x,z=previous
                    # Check the tiles actually traversed. An old navigation
                    # node or two units standing on opposite sides of an edge
                    # are not evidence that this squad jumped off a cliff.
                    if old!=cell and hypot(x-a.x,z-a.z)<=4500:
                        if height!=0 and a.y!=0:
                            crossed=measured_drop(height,a.y)
                        else:
                            crossed=(old,cell) in slopes
                        if crossed and (old,cell) in slopes:crossings[sid]=(cell,frame)
                    elif old==cell and sid in self.crossings:
                        dest,at=self.crossings[sid]
                        if cell==dest and frame-at<grace:crossings[sid]=(dest,at)
                if (crossed and site is not None and site not in claimed
                        and ownership.get(site)==1-a.team and cells.get(old)!=site
                        and open_for(site,i)):
                    openings.extend(landing_targets(a,site))
                trail=self.tracks.get(sid)
                if trail is None:trail=deque()
                if visible:
                    if frame-exposed[key]<grace and trail:tracks[sid]=trail
                    else:trail.clear()
                else:
                    while trail and frame-trail[0][0]>=grace:trail.popleft()
                    current=(frame,a.x,a.y,a.z)
                    if not trail or frame-trail[-1][0]>=6:trail.append(current)
                    tracks[sid]=trail
                d=groups.get(a.target)
                if (not d or not d.count or a.team==d.team or d.owner not in leaders
                        or d.owner in targets_blocked or d.team!=leaders[d.owner].team):continue
                gap=hypot(a.x-d.x,a.z-d.z)
                if gap>a.reach:continue
                p=(a.x/1000,a.z/1000)
                t=(d.x/1000,d.z/1000)
                if not vision.across(p,t) or not clear_path(grid,*p,*t,gap/1000):continue
                # In the field, a visible ranged target picked on landing
                # must not spend the grace period for melee contact.
                melee=gap<=MELEE*1000
                fort=local_base(d)
                if fort is None and visible and not melee and trail and not rearming:continue
                # SM5 drops moving squads' Y to zero even on elevated ground.
                # Only trust a real landing on the SAME fort floor, with a
                # live melee link and a recorded one-way descent from above.
                stale=abs(a.y-d.y)>1400
                if stale:
                    site=getattr(scene,'cells',{}).get(d.node)
                    if not (melee and a.y==0 and d.y>0 and a.node and a.node==d.node
                            and site is not None and (d.owner==60+site or d.aux_guard)
                            and not scene.bases.get(site,'').endswith(('射擊台','射擊臺'))
                            and tile(d)==tile(a)==a.node
                            and sid in crossings):continue
                fighting=True
                if fort is not None:
                    battles[fort]=(d.team,frame)
                    attacked.add(fort)
                    # Do not fall through to the field rule in an ongoing
                    # siege. A flat entrant never inherits a different corps'
                    # descent. Ranged fire may also come from the high side.
                    if fort in claimed or not open_for(fort,i):continue
                    if measured_drop(a.y,d.y):
                        openings.append((gap,d.owner,a.slot,d.slot,fort))
                    continue
                if rearming or visible and not melee:continue
                # Unseen ranged attacks require current elevation. A moving
                # unit may use its recent high ground only at melee contact.
                if visible and not trail:continue
                origins=trail if melee else (current,)
                landing=melee and sid in crossings and cell==tile(d)
                for _,x,y,z in reversed(origins):
                    if not landing and (stale or not measured_drop(y,d.y)):continue
                    # Do not carry elevation from an unrelated route past the target.
                    if hypot(x-d.x,z-d.z)+100<gap:continue
                    contacts.append((gap,d.owner,a.slot,d.slot))
                    break
            if fighting:
                spent[key]=frame
            elif rearming and frame-spent[key]>=SETUP_FRAMES:
                spent.pop(key)
            if openings:
                fort=min(openings)[-1]
                claimed.add(fort)
                attacked.add(fort)
                spent[key]=frame
                raided[fort]=ownership[fort]
                battles[fort]=(ownership[fort],frame)
                self.forts[i]=fort
                attacks[i]=sorted(row[:4] for row in openings if row[-1]==fort)
            elif contacts:attacks[i]=sorted(contacts)
        self.positions=positions
        self.crossings=crossings
        self.raided=raided
        self.archer_grace={site:v for site,v in archer_grace.items() if site not in attacked}
        self.fighting=battles
        self.tracks,self.spotted,self.spent=tracks,exposed,spent
        return attacks
