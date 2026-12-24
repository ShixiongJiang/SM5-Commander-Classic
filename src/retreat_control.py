"""F6 and F7 withdrawal orders. The engine moves each formation and its escorts."""
from dataclasses import replace
from math import dist
from confusion import FPS
from factions import cpu_side
from orders import Bridge, bases_for, guard, hold, validpoint
from retreat_route import (cell, centre, gate_key, reroute, start_route,
                           after_exit, approach_gate, retreat_path, with_walls,
                           needs_gate_guidance)


def _view(c,i):
    gates=with_walls(c.b,getattr(getattr(c,'sight',None),'gates',None))
    bases=bases_for(c.b,c.side(i))
    return gates,bases,(gate_key(gates),frozenset(bases))


def _remember(c,i,base,route,key):
    c.__dict__.setdefault('retreat_paths',{})[i]=(base,route,key,cell(c.b.units[i]))


def cancel_retreat(c,i,*,gate=None,base=None):
    """End the preparation/debuff immediately and replace the native move once."""
    c.plans.pop(i,None)
    c.stop_retreat(i)
    getattr(c,'retreat_paths',{}).pop(i,None)
    if i not in c.b.units:return
    label='撤退取消，回防城門' if gate else '撤退取消，原地防守'
    c.states[i]=label
    if i not in c.manual and cpu_side(c.side(i),c.status.get('war',{}).get('mode')):
        # Local recovery is automatic. Keep the CPU in command once it regroups.
        until=c.frame+30*FPS
        c.__dict__.setdefault('failed_retreats',{})[i]=until
        c.deployment[i]=(None,until)
    point=gate or validpoint(c.b.units[i])
    c.enqueue(i,hold(i,*point),label,front=True,base=base if gate else None)


def _issue(c,i,base,route,key):
    getattr(c,'gate_wait',{}).pop(i,None)
    # A previously accepted CPU retreat may lose its destination's doors
    # while that base is still friendly. Check other reachable safe forts
    # before converting it to a defense order at a distant sealed doorway.
    if route and route.stopped and i in c.retiring and i not in c.manual:
        side=c.side(i)
        if cpu_side(side,c.status.get('war',{}).get('mode')):
            from field_commander import refuge_choices
            gates,held,key=_view(c,i)
            safe=c.retreat_snapshot(side)
            if gates is None or safe is None:return
            pos=c.b.units[i]
            for dest in refuge_choices(c,side,pos,safe-{base}):
                alternate=start_route(c.b.scene,gates,held,pos,dest)
                if alternate and (alternate.stopped or alternate.gate_hold):continue
                base,route=dest,alternate
                break
    # A newly contested destination can change while the formation is
    # still escaping the old fort. Preserve the exit on that new march.
    prior=c.detours.get(i)
    if route is None and prior and prior.avoid and i in c.retiring and not prior.exit_edge:
        gates,held,key=_view(c,i)
        if gates is None:return
        pos=c.b.units[i]
        if needs_gate_guidance(c.b.scene,gates,held,cell(pos),base,prior.avoid):
            route=reroute(c.b.scene,gates,held,pos,base,
                          replace(prior,gates=gate_key(gates),best=None,failed=frozenset()),False)
    _remember(c,i,base,route,key)
    if route and isinstance(c.b,Bridge):
        c.trace_order(i,f'撤退路線 base={base} from={cell(c.b.units[i])} '
                        f'next={route.point} exit={route.exit_edge} best={route.best} '
                        f'stalls={route.stalls} stopped={route.stopped} gate={route.gate_hold} '
                        f'drop={route.drop_edge}')
    c.withdraw(i,base,route)


def begin_retreat(c,i,base,*,retry=False):
    """Called after the ordinary order/identity checks, before billing the job."""
    gates,held,key=_view(c,i)
    getattr(c,'failed_retreats',{}).pop(i,None)
    prior=c.retreat_paths.get(i) if retry and i in c.retiring else None
    route=_revalidate(getattr(c.b,'scene',None),gates,held,c.b.units[i],base,
                      prior[1] if prior and prior[0]==base else None)
    _issue(c,i,base,route,key)

def _crossed(scene,pos,route):
    if not route or not route.exit_edge or not all(0<t<96 for t in cell(pos)):return False
    x,z=cell(pos)
    u,v=route.exit_edge[0]
    return scene.grid[96*z+x]!=scene.grid[96*v+u]

def _revalidate(scene,gates,held,pos,base,route):
    # A capture or door change on the other side of the map must not
    # erase a valid detour, its failed crossings or its retry history.
    if gates is None:return route
    if route and route.drop_edge:
        # A unit can move out of downhill range during preparation or
        # while waiting in the native order queue. Validate the new leg.
        if route.avoid:
            return reroute(scene,gates,held,pos,base,replace(route,gates=gate_key(gates)),False)
        return start_route(scene,gates,held,pos,base)
    if route and route.legs and not route.stopped:
        if _crossed(scene,pos,route):
            return after_exit(scene,gates,held,pos,base,route)
        start=cell(pos)
        steps=retreat_path(scene,gates,held,start,base,route.avoid|route.failed)
        if (steps and (route.point in steps or route.point==start)
                and (not route.exit_edge or route.exit_edge in zip([start]+steps,steps))):
            return replace(route,gates=gate_key(gates))
        if steps and route.avoid:
            return reroute(scene,gates,held,pos,base,replace(route,gates=gate_key(gates)),False)
    return start_route(scene,gates,held,pos,base)


def queue_route_valid(c,i,base,cmd):
    """Check the queued waypoint again when the native script queue is ready.

    The caller rejects a stale command without paying for it. Missing sight
    during a live refresh is not proof of a closed gate. The controller can
    defer until a complete gate snapshot arrives.
    """
    b=c.b
    if i not in b.units:return False
    if hasattr(b,'sight'):c.refresh_sight()
    gates,held,key=_view(c,i)
    if base not in c.retreat_sites(c.side(i)):return False
    if gates is None and getattr(getattr(c,'sight',None),'gates',None) is not None:
        return None  # Torn siege snapshot. Retry before native dispatch or payment.
    if gates is None or not getattr(getattr(b,'scene',None),'grid',None):return True
    prior=getattr(c,'retreat_paths',{}).get(i)
    if cmd[3]==5:
        # A provisional defense must match the reachable approach at
        # dispatch. Replan if a door reopened while the order was queued.
        route=start_route(b.scene,gates,held,b.units[i],base)
        if route and route.gate_hold:
            return (tuple(cmd[9:11])==route.gate_hold and
                    (route.stopped or dist(b.units[i],centre(route.gate_hold))<=1.25))
        return bool(route and route.stopped and tuple(cmd[9:11])==validpoint(b.units[i]))
    if prior and len(prior)>3 and prior[0]==base and prior[2]==key:
        if prior[3]==cell(b.units[i]):return True
    # A gate changed while a job was queued. Do not send a waypoint behind
    # a door that closed in the meantime, even if a different exit exists.
    route=_revalidate(b.scene,gates,held,b.units[i],base,prior[1] if prior and prior[0]==base else None)
    if route and route.stopped:return False
    return tuple(cmd[9:11])==(route.point if route else b.scene.forts[base])


def advance_retreat(c,i,base):
    """Continue one acknowledged withdrawal without a new cost or countdown."""
    b=c.b
    if i not in b.units or i not in c.retiring:return
    pos=b.units[i]
    gates,held,key=_view(c,i)
    # A missing snapshot may omit both doors and held bases. Keep the
    # acknowledged order until the next complete sample.
    if gates is None:return
    side=c.side(i)
    safe=c.retreat_snapshot(side)
    if safe is None:return
    if base not in safe:
        # Losing a destination before or after the guard changes team has
        # the same outcome. Preserve the paid withdrawal and its countdown.
        if i not in c.manual and cpu_side(side,c.status.get('war',{}).get('mode')):
            from field_commander import refuge_choices
            choices=refuge_choices(c,side,pos,safe)
        else:
            choices=sorted(safe,key=lambda j:(dist(pos,b.scene.forts[j]),j))
        here=b.scene.base_at(pos[0]*1000,pos[1]*1000)
        for dest in choices:
            if here==dest or retreat_path(b.scene,gates,held,cell(pos),dest):
                begin_retreat(c,i,dest)
                return
        cancel_retreat(c,i)
        return
    if b.scene.base_at(pos[0]*1000,pos[1]*1000)==base:
        def arrived():
            if c.plans.get(i)==['撤退',base]:
                c.plans.pop(i,None)
                c.stop_retreat(i)
                getattr(c,'retreat_paths',{}).pop(i,None)
        c.enqueue(i,guard(i,base),'抵達守衛'+b.scene.bases[base],arrived,base=base)
        return
    route=c.detours.get(i)
    if _crossed(b.scene,pos,route):
        # Notice the crossing even if a distant gate changed this frame.
        _issue(c,i,base,after_exit(b.scene,gates,held,pos,base,route),key)
        return
    known=getattr(c,'retreat_paths',{}).get(i)
    crossed_gate=route and route.gate_hold and known and known[3]!=cell(pos)
    if not known or known[0]!=base or key!=known[2] or crossed_gate:
        # Includes a restored withdrawal, an ownership change, an intact
        # gate being shut or breached, and a newly available second gate.
        fresh=_revalidate(b.scene,gates,held,pos,base,route)
        if (fresh and fresh.stopped or (fresh.point if fresh else None)!=(route.point if route else None)
                or bool(fresh and fresh.gate_hold)!=bool(route and route.gate_hold)):
            _issue(c,i,base,fresh,key)
            return
        route=fresh
        if route:c.detours[i]=route
        else:c.detours.pop(i,None)
        _remember(c,i,base,route,key)
    _,at,previous=c.retiring[i]
    remaining=c.retreat_wait(i)
    if remaining:
        c.retreat_launch[i]=c.frame+remaining
        c.retiring[i]=(base,c.retreat_launch[i],pos)
        return
    if i in c.retreat_launch:
        if c.frame<c.retreat_launch[i]:return
        del c.retreat_launch[i]
        if route and route.drop_edge:
            _issue(c,i,base,_revalidate(b.scene,gates,held,pos,base,route),key)
            return
        if route and route.exit_edge:
            # The formation can be displaced in combat during preparation.
            # Aim for the inside approach before trying a different gate.
            route=approach_gate(b.scene,gates,held,pos,base,route)
            _issue(c,i,base,route,key)
            return
        if previous and dist(pos,previous)<.1 and not (route and route.gate_hold):
            # The native AI may have dropped the waypoint during combat.
            _issue(c,i,base,route,key)
            return
    if route and route.gate_hold:
        # A native wall may admit its own side briefly while still intact.
        # Only count time spent at its approach *after* preparation. A real
        # crossing changes the route above, even if the record remains intact.
        waiting=c.__dict__.setdefault('gate_wait',{})
        if dist(pos,centre(route.gate_hold))<=1.25:
            if c.frame-waiting.setdefault(i,c.frame)>=3*FPS:
                cancel_retreat(c,i,gate=route.gate_hold,base=base)
            return
        waiting.pop(i,None)
    dest=b.scene.forts[base]
    point=route.point if route else dest
    arrived=point!=dest and cell(pos)==point and dist(pos,centre(point))<.65
    if route and route.drop_edge:
        lip,landing=route.drop_edge
        x,z=cell(pos)
        # The native move can land beside the requested tile. Once on
        # the lower terrain never steer back to a lip behind the officer.
        landed=(0<x<96 and 0<z<96 and
                b.scene.grid[96*z+x]==b.scene.grid[96*landing[1]+landing[0]])
        if landed or (point==lip and (x,z)==lip):
            fresh=_revalidate(b.scene,gates,held,pos,base,route)
            _issue(c,i,base,fresh,key)
            return
    if arrived and route.avoid and not route.exit_edge:
        # Hand the long march back to SM5 when its normal route no longer
        # returns through the jam. Avoid dozens of one-tile follow-up orders.
        start=cell(pos)
        direct=retreat_path(b.scene,gates,held,start,base)
        if (direct and not any(edge in route.avoid for edge in zip([start]+direct,direct))
                and not needs_gate_guidance(b.scene,gates,held,start,base,route.avoid)):
            _issue(c,i,base,start_route(b.scene,gates,held,pos,base),key)
            return
    # Repeated stalls can be combat or congestion. Give the engine longer
    # to resume, without delaying actual arrivals or gate changes above.
    interval=3+min(6,max(0,route.stalls-3)*2) if route else 3
    if not arrived and c.frame-at<interval*FPS:return
    c.retiring[i]=(base,c.frame,pos)
    stuck=not arrived and (previous is None or dist(pos,previous)<.45)
    if not arrived and not stuck and dist(pos,centre(point))>dist(previous,centre(point))+.5:
        # A valid route around a wall can lead away from the base on screen.
        avoid=route.avoid if route else ()
        before=retreat_path(b.scene,gates,held,cell(previous),base,avoid)
        now=retreat_path(b.scene,gates,held,cell(pos),base,avoid)
        stuck=not now or (bool(before) and len(now)>=len(before))
    if not arrived and not stuck:
        if route is None:
            x,z=cell(pos)
            u,v=cell(previous)
            if (0<x<96 and 0<z<96 and 0<u<96 and 0<v<96
                    and b.scene.grid[96*z+x]!=b.scene.grid[96*v+u]):
                coming=start_route(b.scene,gates,held,pos,base)
                if coming and coming.drop_edge:_issue(c,i,base,coming,key)
        return
    _issue(c,i,base,reroute(b.scene,gates,held,pos,base,route,stuck),key)
