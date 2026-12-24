"""Directed terrain and gate waypoints for a withdrawal."""
from dataclasses import dataclass, replace
from functools import lru_cache
from heapq import heappush,heappop
from math import dist
from struct import iter_unpack,unpack_from
from campaign import gate_count,read_record,split,terrain

# Shared with the combat-side authorization for an actual downhill move.
DROP_RANGE = 3

@lru_cache(maxsize=18)
def exits(area):
    links=split(read_record(177+area))[1]
    return frozenset((k//8,d) for k,(d,out,back) in enumerate(iter_unpack('<3B',links))
                     if out==2 and 0<d<128)

def cell(p):
    return int(p[0]),int(p[1])

def centre(tile):
    return tile[0]+.5,tile[1]+.5

class _WallView(dict):
    """Routing view for retreats and marching reinforcements. Siege entrances are not among Vision's fort doors."""
    def __init__(self,gates,walls):
        super().__init__(gates)
        self.walls=tuple(walls)
        self.blocked=frozenset(pair for a,b,closed in walls if closed for pair in ((a,b),(b,a)))

@lru_cache(maxsize=64)
def _wall_edge(area,x,z,axis):
    """Match the physical door to the nearest two-way region crossing."""
    grid=terrain(area)[1]
    links=exits(area)
    edges=[]
    for u in range(max(1,int(x)-2),min(95,int(x)+2)):
        for v in range(max(1,int(z)-2),min(95,int(z)+2)):
            for dx,dz in ((1,0),(0,1)):
                if axis and axis!=(dx,dz):continue
                a,b=grid[96*v+u],grid[96*(v+dz)+u+dx]
                if a==b or (a,b) not in links or (b,a) not in links:continue
                gap=dist((x,z),(u+.5+dx*.5,v+.5+dz*.5))
                if gap<=1.5:edges.append((gap,((u,v),(u+dx,v+dz))))
    return min(edges)[1] if edges else None

def with_walls(b,gates):
    """Include the native siege gate records without changing visibility or collisions."""
    sc=getattr(b,'scene',None)
    if (gates is None or not hasattr(b,'read') or not hasattr(b,'roster')
            or not getattr(sc,'parts',None)):return gates
    return siege_gates(sc,b.read,b.roster-0x2b8,gates)

def siege_gates(sc,read,p,gates):
    """Combine ordinary fort doors and the current outer siege doors."""
    if gates is None or not getattr(sc,'parts',None):return gates
    count=gate_count(sc)
    if not count:return gates
    from independent import GATES,GATE_SIZE,GATE_DATA
    buf=read(p+GATES,count*GATE_SIZE)
    if not buf or len(buf)<count*GATE_SIZE:return None
    walls=[]
    keepers=[]
    for k in range(count):
        off=k*GATE_SIZE
        key,side=unpack_from('<2I',buf,off+GATE_DATA)
        phase=unpack_from('<I',buf,off+GATE_DATA+36)[0]
        if key!=k or side>=3 or phase>3 or not buf[off+0x18]:continue
        x,_,z=unpack_from('<3f',buf,off)
        if not (0<x<96000 and 0<z<96000):continue
        axis=None
        if buf[off+0x38]:
            u,_,v=unpack_from('<3f',buf,off+0x20)
            if abs(u-x)>abs(v-z)*2:axis=(1,0)
            if abs(v-z)>abs(u-x)*2:axis=(0,1)
        edge=_wall_edge(sc.area,x/1000,z/1000,axis)
        if edge:
            walls.append((*edge,phase!=3))
            keepers.append(side)
    if not walls:return gates
    view=_WallView(gates,walls)
    view.keepers=tuple(keepers)
    return view

def allowed(scene,gates,held,a,b,*,outbound=None):
    """Ordinary gate access. Retreats may request a native exit from inside."""
    if gates is None or (a,b) in getattr(gates,'blocked',()):return False
    x,z=a
    u,v=b
    if not (0<x<96 and 0<z<96 and 0<u<96 and 0<v<96):return False
    old,new=scene.grid[96*z+x],scene.grid[96*v+u]
    if not (0<old<128 and 0<new<128):return False
    if new==old:return True
    if (old,new) not in exits(scene.area):return False
    for node,other in ((old,new),(new,old)):
        if node not in gates:continue
        mx,mz=(x+u+1)*.5,(z+v+1)*.5
        if not any(out==other and (s==3 or s==2 and (scene.cells.get(node) in held
                                                     or node==old==outbound))
                   and (gx-mx)**2+(gz-mz)**2<=.85**2 for gx,gz,out,s in gates[node]):
            return False
    return True

@lru_cache(maxsize=18)
def _spans(area):
    """Two-way bridges missing from the primary grid, e.g. 樊城 north camp.

    Require a continuous straight strip on the other layer and native links
    in both directions at both ends. Never walk from one layer onto the other.
    """
    grid=terrain(area)[1]
    upper=primary_only(area)
    links=exits(area)
    spans={}
    for bridge in set(upper)-set(grid):
        ends={b for a,b in links if a==bridge and (b,a) in links}
        if len(ends)!=2:continue
        for i,r in enumerate(upper):
            if r!=bridge:continue
            for d in (1,96):
                a=i-d
                if a<0 or grid[a] not in ends:continue
                b=i
                while b<len(grid) and upper[b]==bridge:b+=d
                if b>=len(grid) or grid[b] not in ends or grid[a]==grid[b]:continue
                if d==1 and a//96!=b//96:continue
                u,v=(a%96,a//96),(b%96,b//96)
                for p,q in ((u,v),(v,u)):spans.setdefault(p,[]).append(q)
    return spans

def path(scene,gates,held,start,base,blocked=(),*,outbound=None,dest=None):
    """Respect one-way terrain, actual gate locations and failed steps."""
    if base not in scene.forts:return []
    if dest is None:dest=scene.forts[base]
    if gates is None or start==dest or base not in held:return []
    if not all(0<i<96 for i in start) or not 0<scene.grid[start[1]*96+start[0]]<128:return []
    def estimate(p):
        return abs(p[0]-dest[0])+abs(p[1]-dest[1])
    todo=[(estimate(start),0.,0,start)]
    cost={start:0}
    via={}
    spans=_spans(scene.area) if getattr(gates,'walls',()) else {}
    while todo:
        _,_,n,p=heappop(todo)
        if cost[p]!=n:continue
        if p==dest:
            steps=[]
            while p!=start:
                steps.append(p)
                p=via[p]
            return steps[::-1]
        x,z=p
        for q in ((x+1,z),(x-1,z),(x,z+1),(x,z-1)):
            if (p,q) in blocked or n+1>=cost.get(q,10000):continue
            if not allowed(scene,gates,held,p,q,outbound=outbound):continue
            via[q]=p
            cost[q]=n+1
            heappush(todo,(n+1+estimate(q),dist(q,dest),n+1,q))
        for q in spans.get(p,()):
            length=n+abs(q[0]-x)+abs(q[1]-z)
            if (p,q) in blocked or length>=cost.get(q,10000):continue
            if scene.grid[z*96+x] in gates or scene.grid[q[1]*96+q[0]] in gates:continue
            via[q]=p
            cost[q]=length
            heappush(todo,(length+estimate(q),dist(q,dest),length,q))
    return []

def retreat_path(scene,gates,held,start,base,blocked=()):
    """Prefer a breach. If trapped, try an intact open exit on the current fort.

    The exception is directional and applies only at the starting node. It
    cannot enable entry into a hostile fort or bypass any closed gate. It
    changes the waypoint requested of the engine, never collision or sight.
    """
    steps=path(scene,gates,held,start,base,blocked)
    if not gates or not all(0<t<96 for t in start):return steps
    node=scene.grid[96*start[1]+start[0]]
    if scene.cells.get(node) in held or not any(d[3]==2 for d in gates.get(node,())):return steps
    # A breach is reliable, but a legal outbound door can save a trip
    # around the entire river. Never let this exception grant entry.
    x,z=scene.forts[base]
    if steps and len(steps)<=2*(abs(x-start[0])+abs(z-start[1])):return steps
    short=path(scene,gates,held,start,base,blocked,outbound=node)
    return short if not steps or (short and 2*len(short)<len(steps)) else steps

def leg(start,steps):
    """Stop at the next bend. SM5 takes over again on the last straight."""
    end=steps[0]
    dx,dz=end[0]-start[0],end[1]-start[1]
    for q in steps[1:]:
        if q!=(end[0]+dx,end[1]+dz):break
        end=q
    return end

def gate_key(gates):
    if gates is None:return None
    key=tuple((node,tuple(doors)) for node,doors in sorted(gates.items()))
    return key+((-1,gates.walls),) if getattr(gates,'walls',()) else key

@lru_cache(maxsize=18)
def primary_only(area):
    return split(read_record(177+area))[2][::5]

@lru_cache(maxsize=128)
def crossing(area,source,target):
    """All grid edges across one directed region boundary."""
    grid=terrain(area)[1]
    edges=set()
    for index,region in enumerate(grid):
        if region!=source:continue
        x,z=index%96,index//96
        for u,v in ((x+1,z),(x-1,z),(x,z+1),(x,z-1)):
            if 0<u<96 and 0<v<96 and grid[96*v+u]==target:
                edges.add(((x,z),(u,v)))
    return frozenset(edges)

def clear_approach(scene,gates,held,start,base,steps,avoid):
    """Prefer another entrance to the same region over a bend on two layers.

    At the western ramp in 官渡 the shortest grid route turns on the cliff
    lip. SM5 can keep steering into the upper face instead of taking the
    adjacent road. Exclude only the ambiguous tiles on that boundary and
    require a complete route through the same next region.
    """
    def region(p):return scene.grid[96*p[1]+p[0]]
    source=region(start)
    if source in gates:return
    k=next((j for j,q in enumerate(steps[:8]) if region(q)!=source),None)
    if k is None or region(steps[k]) in gates:return
    edge=(steps[k-1] if k else start,steps[k])
    target=region(edge[1])
    layers=primary_only(scene.area)
    def mixed(p):return layers[96*p[1]+p[0]]!=128
    if not any(map(mixed,edge)):return
    # An ordinary road can span multiple layers without requiring a
    # detour. Only the reverse direction can traverse the cliff itself.
    links=exits(scene.area)
    if not any((region(q),source) in links and (source,region(q)) not in links
               for q in steps[k+1:k+4]):return
    borders=crossing(scene.area,source,target)
    if all(mixed(p) or mixed(q) for p,q in borders):return
    ambiguous={p for pair in borders for p in pair if mixed(p)}
    # Never walk *onto* a mixed boundary cell. If already on one, take
    # a step back onto a clear approach before changing regions.
    blocked=avoid|{(p,(x,z)) for x,z in ambiguous
                   for p in ((x-1,z),(x+1,z),(x,z-1),(x,z+1))}
    blocked|={pair for pair in borders if pair[0] in ambiguous}
    alternate=retreat_path(scene,gates,held,start,base,blocked)
    entrance=next((q for q in alternate[:10] if region(q)!=source),None)
    if entrance and region(entrance)==target and len(alternate)<=len(steps)+8:
        return alternate,blocked

def forward_point(scene,gates,steps,best,tried):
    """A push back down the same road mustn't send us to the same bend again.

    Stay on the verified path, just past the furthest point reached. Prefer
    a single-layer cell in the next region. Never skip a gate waypoint.
    """
    candidates=[]
    for index,tile in enumerate(steps):
        n=tile[1]*96+tile[0]
        if scene.grid[n] in gates:break
        if len(steps)-index>best:continue
        if index>=len(steps)-best+6:break
        if tile not in tried and primary_only(scene.area)[n]==128:
            candidates.append(tile)
    if not candidates:return None
    def region(p):return scene.grid[p[1]*96+p[0]]
    return next((p for p in candidates if region(p)!=region(steps[0])),candidates[0])

@dataclass(frozen=True)
class Recovery:
    point:tuple
    first:tuple|None
    stalls:int
    failed:frozenset
    gates:tuple|None
    stopped:bool=False
    legs:int=0
    exit_edge:tuple|None=None
    best:int|None=None
    avoid:frozenset=frozenset()
    tried:frozenset=frozenset()
    gate_hold:tuple|None=None
    drop_edge:tuple|None=None


def _descent(scene,gates,start,steps,route=None):
    """Keep a marching order on the upper side until the descent is in range."""
    if not steps or route and route.exit_edge:return route
    links=exits(scene.area)
    def region(p):return scene.grid[96*p[1]+p[0]]
    first=region(start)
    a=start
    for k,b in enumerate(steps):
        src,dst=region(a),region(b)
        # Door, wall and second-layer bridge waypoints have their own rules.
        if abs(a[0]-b[0])+abs(a[1]-b[1])!=1:return route
        if src!=dst:
            if src in gates or dst in gates:return route
            if (src,dst) in links and (dst,src) not in links:
                # Do not ask SM5 to path through a one-way edge it cannot
                # use yet. In range, target the adjacent landing, never the
                # next cliff or a remote base behind it.
                close=k<DROP_RANGE and first==src and all(region(p)==src for p in steps[:k])
                # An immediate drop into the destination fort already
                # resolves the withdrawal on entry. Keep its native order.
                if route is None and close and dst in scene.cells and region(steps[-1])==dst:
                    return None
                point=b if close else a
                if route is None:
                    route=Recovery(point,(start,steps[0]),0,frozenset(),gate_key(gates),best=len(steps))
                return replace(route,point=point,drop_edge=(a,b))
            # The native march can carry us through ordinary regions first.
            # Check the next crossing on entering a new region rather than
            # aiming at a distant cliff beyond several bends or a fort exit.
            if route is None:return None
        if route and b==route.point:break
        a=b
    return route


def exit_edge(scene,gates,start,steps):
    """The chosen exit from the starting fort, including its exact outside cell."""
    node=scene.grid[96*start[1]+start[0]]
    if node not in gates:return None
    inside=start
    for tile in steps:
        if scene.grid[96*tile[1]+tile[0]]!=node:return inside,tile
        inside=tile

def _blocked_route(scene,gates,held,pos,base):
    """Defend the near side only if a complete route is blocked by sealed gates.

    The relaxed graph identifies the relevant barrier. No waypoints from
    that graph are sent to SM5. Validate every approach on the real graph.
    """
    start=cell(pos)
    key=gate_key(gates)
    stopped=Recovery(start,None,0,frozenset(),key,True)
    if base not in held or not all(0<t<96 for t in start):return stopped
    forts={node for node,doors in gates.items() if doors and all(d[3]==1 for d in doors)}
    walls=getattr(gates,'walls',())
    sealed=walls and all(closed for _,_,closed in walls)
    if not forts and not sealed:return stopped
    relaxed=dict(gates)
    for node in forts:
        relaxed[node]=[(x,z,out,3) for x,z,out,_ in gates[node]]
    if walls:relaxed=_WallView(relaxed,[(a,b,False if sealed else closed) for a,b,closed in walls])
    proof=retreat_path(scene,relaxed,held,start,base)
    def region(p):return scene.grid[p[1]*96+p[0]]
    candidates=set()
    siege=False
    for p,q in zip([start]+proof,proof):
        if (p,q) in getattr(gates,'blocked',()):
            siege=True
            candidates={t for a,b,_ in walls for t in (a,b)}
            break
        old,new=region(p),region(q)
        if old==new or old not in forts and new not in forts:continue
        node=old if old in forts else new
        for x,z,out,_ in gates[node]:
            for a,b in crossing(scene.area,node,out):
                middle=((a[0]+b[0]+1)*.5,(a[1]+b[1]+1)*.5)
                if dist(middle,(x,z))<=.85:candidates.add(a if old==node else b)
        break
    near=[]
    for tile in candidates:
        if tile==start:
            near.append((0,0,tile,None))
            break
        steps=path(scene,gates,held,start,base,dest=tile,outbound=region(start))
        if steps:
            near.append((len(steps),dist(pos,centre(tile)),tile,(start,steps[0])))
    if not near:return stopped
    length,_,point,first=min(near)
    # Siege records distinguish intact from breached, not a temporary
    # opening for friendly traffic. Approach first, then observe passage.
    return Recovery(point,first,0,frozenset(),key,not siege,best=length,gate_hold=point)

def start_route(scene,gates,held,pos,base):
    """Preflight the whole route. Let native AI handle an ordinary open march.

    None means no exit waypoint is needed or no current sight sample exists.
    An explicit stopped result means the observed terrain has no legal route.
    """
    if gates is None or not getattr(scene,'grid',None):return None
    start=cell(pos)
    if base in held and scene.base_at(pos[0]*1000,pos[1]*1000)==base:return None
    steps=retreat_path(scene,gates,held,start,base)
    if not steps:return _blocked_route(scene,gates,held,pos,base)
    edge=exit_edge(scene,gates,start,steps)
    if not edge and getattr(gates,'blocked',()):
        # One gate is breached. Guide SM5 to that crossing instead of
        # letting a shorter line pull the formation into the closed one.
        opened={pair for a,b,closed in gates.walls if not closed for pair in ((a,b),(b,a))}
        entry=next((q for p,q in zip([start]+steps,steps) if (p,q) in opened),None)
        if entry:
            return Recovery(entry,(start,steps[0]),0,frozenset(),gate_key(gates),best=len(steps))
    if not edge:return _descent(scene,gates,start,steps)
    # Send the first waypoint immediately outside the chosen gate. An
    # intact closed door on a shorter line must not attract the formation.
    return Recovery(edge[1],(start,steps[0]),0,frozenset(),gate_key(gates),
                    exit_edge=edge,best=len(steps))

def approach_gate(scene,gates,held,pos,base,route):
    """Regain the correct lane if combat pushed us off the exit during preparation."""
    start=cell(pos)
    steps=retreat_path(scene,gates,held,start,base,route.failed|route.avoid)
    if not steps:return start_route(scene,gates,held,pos,base)
    edge=exit_edge(scene,gates,start,steps)
    if not edge:return None
    # A waypoint well inside the fort is easier for the native AI to
    # reach. Near the gate, aim directly at the outside tile.
    point=edge[0] if dist(start,edge[0])>2 else edge[1]
    return Recovery(point,(start,steps[0]),0,route.failed,gate_key(gates),
                    legs=1,exit_edge=edge,best=len(steps),avoid=route.avoid)

def needs_gate_guidance(scene,gates,held,start,base,avoid):
    """Would the shortest terrain shortcut cross back into a fort or a closed door?

    Use that shortcut for diagnosis only. Every issued point comes from
    retreat_path with the current gate and wall restrictions.
    """
    if not gates or not avoid:return False
    def region(p):return scene.grid[p[1]*96+p[0]]
    forts={region(q) for p,q in avoid if region(p)!=region(q) and region(q) in gates}
    if not forts:return False
    shortcut=path(scene,{},held,start,base)
    # Native approach to the destination fort can use its own open door.
    # Only previously cleared gates and intermediate obstacles matter here.
    return not shortcut or any(region(q) in forts or
                               (scene.cells.get(region(q))!=base and not allowed(scene,gates,held,p,q))
                               for p,q in zip([start]+shortcut,shortcut))


def guided_leg(scene,gates,start,steps,avoid):
    # A long waypoint along the edge of a fort lets the engine cut
    # straight back through its entrance. Keep the next bend in reach.
    if any(scene.grid[q[1]*96+q[0]] in gates for _,q in avoid):
        steps=steps[:5]
    return leg(start,steps)


def after_exit(scene,gates,held,pos,base,route):
    """After a detour, don't cross back through the door we just cleared."""
    start=cell(pos)
    if scene.base_at(pos[0]*1000,pos[1]*1000)==base:return None
    inside,outside=route.exit_edge
    avoid=route.avoid|{(outside,inside)}
    if not route.failed and not route.avoid:
        direct=retreat_path(scene,gates,held,start,base)
        # An outbound-only door cannot pull the unit back. At a breached
        # or friendly gate keep steering if native routing would recross.
        back=allowed(scene,gates,held,outside,inside)
        if (not any(edge in avoid for edge in zip([start]+direct,direct))
                and not (back and needs_gate_guidance(scene,gates,held,start,base,avoid))):
            return start_route(scene,gates,held,pos,base)
    steps=retreat_path(scene,gates,held,start,base,avoid)
    if not steps:
        # The state of a gate can change during a crossing. A real dead
        # end must never permanently forbid the only remaining way out.
        return start_route(scene,gates,held,pos,base)
    next_route=Recovery(guided_leg(scene,gates,start,steps,avoid),(start,steps[0]),0,frozenset(),gate_key(gates),
                        legs=route.legs+1,exit_edge=exit_edge(scene,gates,start,steps),
                        best=len(steps),avoid=avoid)
    return _descent(scene,gates,start,steps,next_route)

def reroute(scene,gates,held,pos,base,previous=None,stuck=True):
    """Only a failed search without temporary exclusions proves a dead end."""
    if gates is None:return previous
    dest=scene.forts[base]
    key=gate_key(gates)
    start=cell(pos)
    if base in held and scene.base_at(pos[0]*1000,pos[1]*1000)==base:return None
    if previous and previous.gates!=key:previous=None
    avoid=previous.avoid if previous else frozenset()
    direct=retreat_path(scene,gates,held,start,base,avoid)
    if not direct and avoid:
        avoid=frozenset()
        direct=retreat_path(scene,gates,held,start,base)
    if not direct:return _blocked_route(scene,gates,held,pos,base)
    # Measure actual forward progress on the legal terrain graph. A
    # shorter remaining path clears old failures. A stalled formation
    # still has an active withdrawal as long as a legal path exists.
    best=previous.best if previous else None
    progress=best is not None and len(direct)<best
    best=min(best,len(direct)) if best is not None else len(direct)
    failed=previous.failed if previous and not progress else frozenset()
    stalls=(previous.stalls if previous and not progress else 0)+int(stuck)
    legs=(previous.legs if previous else 0)+1
    if stuck and previous and previous.drop_edge:
        # A repelled formation can restart on a different tile or even in
        # the preceding region. Remember the failed boundary, not that tile.
        a,b=previous.drop_edge
        src,dst=(scene.grid[96*z+x] for x,z in (a,b))
        failed_drop=crossing(scene.area,src,dst)
        if any(step in failed_drop for step in zip([start]+direct,direct)):
            blocked=avoid|failed_drop
            alternate=retreat_path(scene,gates,held,start,base,blocked)
            if alternate and len(alternate)<=2*len(direct):
                edge=exit_edge(scene,gates,start,alternate)
                point=edge[1] if edge else guided_leg(scene,gates,start,alternate,blocked)
                detour=Recovery(point,(start,alternate[0]),stalls,frozenset(),key,legs=legs,
                                exit_edge=edge,best=len(alternate),avoid=blocked)
                return _descent(scene,gates,start,alternate,detour)
    if stuck:
        clear=clear_approach(scene,gates,held,start,base,direct,avoid)
        if clear:
            alternate,blocked=clear
            detour=Recovery(leg(start,alternate),(start,alternate[0]),stalls,frozenset(),key,
                            legs=legs,best=len(alternate),avoid=blocked)
            return _descent(scene,gates,start,alternate,detour)
    if previous and previous.exit_edge and (not stuck or progress):
        # Keep approaching the alternative exit even when the nearer one
        # becomes attractive again on the next sample.
        chosen=retreat_path(scene,gates,held,start,base,previous.failed|avoid) if previous.failed else direct
        if not chosen:chosen=direct
        edge=exit_edge(scene,gates,start,chosen)
        if edge:
            return Recovery(edge[1],(start,chosen[0]),stalls,previous.failed,key,legs=legs,
                            exit_edge=edge,best=best,avoid=avoid)
    if stuck and previous and previous.exit_edge:
        # Blocking the first walking step alone can lead straight back to
        # the same jammed gate. Seek a different legal crossing first.
        blocked=failed|{previous.exit_edge}
        alternate=retreat_path(scene,gates,held,start,base,blocked|avoid)
        if not alternate and failed:
            # Both exits have been tried. Revisit the other legal exit
            # without reopening an impassable or hostile entrance.
            blocked=frozenset({previous.exit_edge})
            alternate=retreat_path(scene,gates,held,start,base,blocked|avoid)
        edge=exit_edge(scene,gates,start,alternate)
        if edge and edge!=previous.exit_edge:
            return Recovery(edge[1],(start,alternate[0]),stalls,blocked,key,legs=legs,
                            exit_edge=edge,best=best,avoid=avoid)
    if stuck and previous and previous.first and previous.first[0]==start:
        failed=failed|{previous.first}
    if stuck and stalls==2 and len(direct)>best and not previous.exit_edge:
        # The short approach and the forward waypoint both pushed the unit
        # back. Try another road, not a parallel tile on the same boundary.
        source=scene.grid[96*start[1]+start[0]]
        for x,z in direct[:8]:
            target=scene.grid[96*z+x]
            if target==source:continue
            px,pz=previous.point
            if source in gates or target in gates or scene.grid[96*pz+px]!=target:break
            blocked=avoid|crossing(scene.area,source,target)
            alternate=retreat_path(scene,gates,held,start,base,blocked)
            # Do not trade a short ramp approach for a tour of the map.
            if alternate and len(alternate)<=2*len(direct):
                detour=Recovery(leg(start,alternate),(start,alternate[0]),stalls,frozenset(),key,
                                legs=legs,best=len(alternate),avoid=blocked)
                return _descent(scene,gates,start,alternate,detour)
            break
    # Failed first steps are hints, never hard closures. A narrow road
    # or the only remaining open gate may require that very same step.
    steps=direct if not failed else retreat_path(scene,gates,held,start,base,failed|avoid)
    if not steps or len(steps)>len(direct)+max(20,len(direct)):
        failed=frozenset()
        steps=direct
    edge=exit_edge(scene,gates,start,steps)
    point=guided_leg(scene,gates,start,steps,avoid)
    if stuck and point!=dest and dist(start,point)>2:point=steps[1]
    tried=previous.tried|{previous.point} if previous and not progress else frozenset()
    if stuck and not edge and len(direct)>best:
        point=forward_point(scene,gates,steps,best,tried) or point
    if point==dest and stuck:
        # Stop just short of a gate on a straight approach. If already
        # there try the first tile across it rather than the fort centre.
        point=next((p for p in steps if scene.base_at(1000*p[0],1000*p[1])==base),dest)
        i=steps.index(point)
        if i:point=steps[i-1]
        if previous and point==previous.point:point=steps[i]
    route=Recovery(point,(start,steps[0]),stalls,failed,key,legs=legs,
                   exit_edge=edge,best=best,avoid=avoid,tried=tried)
    return _descent(scene,gates,start,steps,route)
