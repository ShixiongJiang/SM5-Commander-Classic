"""Attacker ladder routes and defender wall posts, using the native order queue.

An assault starts on approach, climbs only at a raised ladder and keeps a live
crew as its priority. The game resolves ascent and every actual contact.
"""
import actor_layout as slots_tc
import struct
from math import dist
from collections import Counter
from orders import HERE,Offline,army,attack,hold,shortname,bases_for,capture
from independent import GATES,GATE_SIZE,GATE_DATA
from confusion import FPS
from balance import ratings
from campaign import ROLES
from story_control import story_locked

REACH=15.                     # map squares from the gate
CAPTAIN,CREW=369,339
LEASE=60*FPS                  # defender post
RETRY=5*FPS                  # lost native wall attack
STALL=6*FPS
MARCH=8*FPS                  # to reach the foot of a ladder
GUIDE_TICK=6                 # native squad navigation, independent of orders
ORDER_TICK=12
FOOT=1.25                      # map squares: standing at a ladder's foot
STATE=0x7b5898

def climber(role):
    # Officers, deputies, and squads of soldiers that have no officer.
    if role is None:return False
    return 345<=role<=360 or role in ROLES

def bravery(role):
    return ratings(role)[1] if role in ROLES else -1

def approaches(c,k,gate):
    """Where the ladders of gate k stand: {ladder: foot square} and the ladders that are raised."""
    from siege import ladder_feet,wall_walk,MANAGERS,MANAGER,LADDER,LADDERS
    b=c.b
    p=b.roster-0x2b8
    cell=lambda x,z:b.read(p+0x57cd8+6*(96*x+z),2)
    known=c.__dict__.setdefault('storm_feet',{})
    from ladder_routes import entrances
    nodes=c.__dict__.setdefault('storm_nodes',{})
    edges=c.__dict__.setdefault('storm_edges',{})
    # Gate layout can arrive after the siege starts, and can be partial.
    key=(p,getattr(b.scene,'index',None),k,gate[:0x40],gate[0xc0:0x140],
         gate[0x280:0x280+32*LADDERS],gate[0xa00:0xa10])
    if key not in known:
        raw=b.read(p+GATES,3*GATE_SIZE)
        if len(raw)!=3*GATE_SIZE:
            nodes[k],edges[k]=set(),{}
            return {},set()
        walks=[wall_walk(raw[o*GATE_SIZE:(o+1)*GATE_SIZE],cell)[1] for o in range(3)]
        walls=set().union(*walks)
        feet=ladder_feet(gate,cell,walls) if walls else {}
        real=entrances(gate,cell,walls,feet)
        # A native 220 order uses a tile centre. Use the square on the
        # field side of the rung, including the bends in Hulao's walls.
        feet.update({n:entry[0] for n,entry in real.items()})
        nodes[k],edges[k]=walks[k],real
        if len(known)>8:known.clear()
        if feet and len(feet)==struct.unpack_from('<I',gate,0xa0c)[0] and nodes[k]:
            known[key]=(feet,nodes[k],real)
    else:feet,nodes[k],edges[k]=known[key]
    m=b.read(p-slots_tc.BEFORE+MANAGERS+MANAGER*k,LADDER*LADDERS)
    up={n for n in feet if len(m)==LADDER*LADDERS and tuple(m[LADDER*n+0x18:LADDER*n+0x1a])==(5,k) and m[LADDER*n+0x1b]&3==3}
    return feet,up

def standing(b,unit,team):
    """A live wall unit of this team, as (x, z), else None."""
    if not 36<=unit<60:return None
    p=b.roster-0x2b8
    r=b.read(b.roster+248*unit,220)
    if len(r)!=220:return None
    x,_,z=struct.unpack_from('<3f',r,0)
    index,_,side,_,role=struct.unpack_from('<IfIII',r,32)
    flags,count=struct.unpack_from('<I',r,68)[0],struct.unpack_from('<I',r,216)[0]
    if (index!=unit or side!=team or role not in (CAPTAIN,CREW) or not flags or flags&7
            or not 0<count<=10 or not (0<x<96000 and 0<z<96000)):return None
    for j in struct.unpack_from('<%dH'%count,r,188):
        g=b.read(p+0x5020+616*j,84)
        if (len(g)==84 and struct.unpack_from('<I',g,24)[0]==j and struct.unpack_from('<I',g,68)[0]==unit
                and struct.unpack_from('<I',g,40)[0] and struct.unpack_from('<I',g,16)[0] and not g[80]&7):
            return x/1000,z/1000
    return None

def besieged(b):
    """(gate, attacking team, door, [(unit, x, z, name)]) for each wall under attack."""
    p=b.roster-0x2b8
    raw=b.read(p+GATES,3*GATE_SIZE)
    if len(raw)!=3*GATE_SIZE:return []
    out=[]
    for k in range(3):
        gate=raw[k*GATE_SIZE:(k+1)*GATE_SIZE]
        key,side,attacker,*aux,_,captain=struct.unpack_from('<9I',gate,GATE_DATA)
        phase=struct.unpack_from('<I',gate,0xa44)[0]
        if key!=k or side>1 or attacker!=1-side or phase not in (1,2) or not gate[0x18]:continue
        x,_,z=struct.unpack_from('<3f',gate,0)
        door=(x/1000,z/1000)
        rows=[]
        # The crews, the gate's own captain unit, and captains that were
        # moved up from the siege ground and no longer belong to a gate.
        for unit in dict.fromkeys((aux[3],captain,*range(36,60))):
            at=standing(b,unit,side)
            if at and (unit in (aux[3],captain) or dist(at,door)<=6.5):
                role=struct.unpack('<I',b.read(b.roster+248*unit+48,4))[0]
                if unit not in (aux[3],captain) and role!=CAPTAIN:continue
                rows.append((unit,*at,'守備兵長' if role==CAPTAIN else '弩砲'))
        if rows:out.append((k,attacker,door,rows))
    return out

def placement(b,i,nodes):
    """Report the primary squad separately from any foothold on the wall."""
    from independent import word
    from siege import squads,machine_detail
    head_node=None
    occupied=False
    for j,_,head in squads(b,b.roster-0x2b8,i):
        if (not head or not 0<j<300 or word(head,68)!=i or not word(head,16)
                or head[80]&7 or machine_detail(0,word(head,44))
                or not 0<word(head,40)<=word(head,36)<=30):continue
        node=word(head,72)
        if not word(head,28) and 0<node<128:head_node=node
        if node in nodes:occupied=True
    return head_node,occupied

def forget(c,i):
    # A fresh command takes ownership of an automatic wall interception.
    getattr(c,'wall_guards',{}).pop(i,None)
    for key in ('storming','storm_started','storm_progress','storm_roles','storm_retry','storm_intent','storm_follow','storm_capture'):
        c.__dict__.get(key,{}).pop(i,None)

def storm(c,stop,*,native_siege=frozenset()):
    """One native order at a time. A target is not evidence of ascent."""
    from independent import word
    from ladder_routes import guide,landing,company,committed,native_gate
    from siege import squads,gate_details,machine_detail
    b,f=c.b,c.frame
    if f<c.__dict__.get('storm_after',0):return False
    c.storm_after=next_guide(c,f)
    c.native_ladders=False
    if (HERE/'siege.off').is_file():return False
    plans=c.__dict__.setdefault('storming',{})
    started=c.__dict__.setdefault('storm_started',{})
    progress=c.__dict__.setdefault('storm_progress',{})
    roles=c.__dict__.setdefault('storm_roles',{})
    retry=c.__dict__.setdefault('storm_retry',{})
    follow=c.__dict__.setdefault('storm_follow',{})
    intents=c.__dict__.setdefault('storm_intent',{})
    try:
        walls=besieged(b)
        p=b.roster-0x2b8
        if not walls and not plans and not follow and not started and not getattr(c,'storm_capture',{}):return False
        sent=b.read(p-slots_tc.BEFORE,80*144)
        state=b.read(STATE,0x1f4)
        gates={k:b.read(p+GATES+k*GATE_SIZE,GATE_SIZE) for k,*_ in walls}
        if len(state)!=0x1f4 or len(sent)!=80*144 or any(len(gate)!=GATE_SIZE for gate in gates.values()):return False
        ways={k:approaches(c,k,gate) for k,gate in gates.items()}
    except (AttributeError,TypeError,struct.error):return False
    sides={k:side for k,side,_,_ in walls}
    players={word(state,r) for r in (0x98,0x190)}
    sc=b.scene
    blocked=players|set(c.targets)|set(c.assignments)|set(c.hidden)|set(c.relief)
    blocked.update(getattr(getattr(c,'sight',None),'inactive',()))
    blocked.update(getattr(c,'retiring',()))
    blocked.update(getattr(c,'plans',()))
    # A builder may have a standard soldier model. The gate assignment and
    # the formation flags are independent of that model and change mid-battle.
    details=set().union(*(gate_details(gate) for gate in gates.values()))
    def field_unit(i,side,records=None):
        if i in details:return False
        pos=248*i+32
        r=b.read(b.roster+pos,40) if records is None else records[pos:pos+40]
        return (len(r)==40 and word(r,0)==i and word(r,8)==side
                and word(r,36) and not r[36]&15 and not machine_detail(word(r,36),None))
    if walls:
        records=b.read(b.roster,60*248)
        if len(records)!=60*248:return False
        for side in set(sides.values()):
            for i in army(side):
                if 2<=i<60 and i in b.units and not field_unit(i,side,records):
                    blocked.add(i)
                    forget(c,i)
    # The caller keeps native formations in stop to prevent new orders.
    # Only those free of all other exclusions can use an existing siege.
    native_siege=native_siege-blocked
    blocked.update(stop)
    chosen={word(sent,144*n+88):sent[144*n+136] for n in range(60)
            if sent[144*n+120]&1 and sent[144*n+136] in gates and word(sent,144*n+88)==n}
    def aims(i):
        return set(struct.unpack_from('<2I',sent,144*i+96)) if 2<=i<60 else set()
    def centre(q):return (q[0]+.5,q[1]+.5)
    def targets(rows):return [row for row in rows if row[3]=='弩砲'] or rows
    live={k:{r[0] for r in targets(rows)} for k,_,_,rows in walls}
    def free(i,side,local=False):
        return (i in b.units and i in army(side) and 2<=i<60 and not story_locked(c,i)
                and (i not in blocked or local and i in native_siege)
                and i not in c.hidden and i not in c.targets and i not in c.relief
                and i not in getattr(c,'plans',{}) and i not in getattr(c,'retiring',{})
                and climber(b.roles.get(i)))
    def manual_ok(i,k):
        if i not in c.manual:return True
        intent=intents.get(i)
        if not intent:return False
        kind,dest=intent
        if started.get(i)==k or i in plans and plans[i][2]==k:return True
        door=doors[k]
        if kind=='移動':
            point=centre(dest)
            return (dist(b.units[i],point)<=2.5 and
                    (dist(point,door)<=2.5 or any(dist(point,centre(q))<=1.6 for q in ways[k][0].values())))
        if kind!='攻城' or dest not in sc.forts:return False
        # A capture beyond a closed door may use its ladders only when the
        # force actually reaches this door on the approach to that objective.
        start,end=b.units[i],sc.forts[dest]
        if dist(start,door)>7:return False
        ram=struct.unpack_from('<3f',gates[k],0x20)[::2]
        dx,dz=(ram[n]/1000-door[n] for n in range(2))
        outside=lambda q:(q[0]-door[0])*dx+(q[1]-door[1])*dz
        if not gates[k][0x38] or outside(end)>=0 or outside(start)<0:return False
        ratio=outside(start)/(outside(start)-outside(end))
        cross=tuple(a+(d-a)*ratio for a,d in zip(start,end))
        return dist(cross,door)<=6.5
    doors={k:door for k,_,door,_ in walls}
    def allowed(i,k):
        if i in native_siege or k not in sides or not free(i,sides[k]) or not manual_ok(i,k):return False
        parent=sc.escorts.get(i)
        return (parent is None or i in c.manual or
                parent in plans and plans[parent][2]==k and free(parent,sides[k]) and manual_ok(parent,k))
    def valid(i,k,unit,role):
        if i in native_siege:
            if (i in c.manual or k not in sides or not free(i,sides[k],True) or chosen.get(i)!=k
                    or i in sc.escorts or not native_gate(b,i,k,unit)):return False
        elif not allowed(i,k):return False
        if b.roles.get(i)!=role or not field_unit(i,sides[k]):return False
        gate=b.read(p+GATES+k*GATE_SIZE+GATE_DATA,40)
        return (len(gate)==40 and struct.unpack_from('<3I',gate)==(k,1-sides[k],sides[k])
                and word(gate,36) in (1,2) and unit in live[k]
                and i not in struct.unpack_from('<4I',gate,12)
                and (unit!=word(gates[k],GATE_DATA+24) or word(gate,24)==unit)
                and standing(b,unit,1-sides[k]) is not None)
    for i,(role,side) in list(roles.items()):
        if b.roles.get(i)!=role or i not in b.units or i not in army(side):forget(c,i)
    for i,k in list(started.items()):
        if not allowed(i,k):started.pop(i,None)
    for i,(unit,until,k,n,stage) in list(plans.items()):
        if not allowed(i,k) or unit not in live[k]:
            plans.pop(i)
            progress.pop(i,None)
            retry.pop(i,None)
    for i,(k,parent) in list(follow.items()):
        if i in plans or story_locked(c,i):continue
        if i not in c.manual and i in b.units and parent in b.units and i not in blocked:
            c.assignments[i]=parent
        if i in c.manual or i not in blocked or i not in b.units or parent not in b.units:follow.pop(i)
    for i,k in list(c.__dict__.setdefault('storm_capture',{}).items()):
        if k in gates or i in blocked or story_locked(c,i):continue
        c.storm_capture.pop(i)
        kind,dest=intents.get(i,(None,None))
        if (kind=='攻城' and i in c.manual and i in b.units
                and dest in sc.forts and dest in bases_for(b,1-int(i in army(1)))):
            c.enqueue(i,capture(i,dest),'攻'+sc.bases[dest])
            return True
    if not walls:return False
    # If both walls are under siege, prefer the ordered gate or the nearest
    # live objective. Do not let gate 0 collect every unit in overlapping radii.
    assignments={}
    for k,side,door,rows in walls:
        for i in army(side):
            if not allowed(i,k):continue
            at=b.units[i]
            linked=sc.escorts.get(i)
            pinned=plans[i][2] if i in plans else started.get(i)
            if pinned is not None and pinned!=k:continue
            if linked is not None and linked in plans and plans[linked][2]!=k:continue
            native=chosen.get(i)==k
            if not native and dist(at,door)>REACH and pinned is None and linked not in plans:continue
            score=(not native,not bool(aims(i)&live[k]),dist(at,door),k)
            if i not in assignments or score<assignments[i]:assignments[i]=score
    layout={i:placement(b,i,c.storm_nodes.get(k,set())) for i,(_,_,_,k) in assignments.items()}
    occupied={i for i,(_,above) in layout.items() if above}
    upper={i for i,(node,_) in layout.items() if node in c.storm_nodes.get(assignments[i][3],())}
    # Guide the route and request an approach from eligible visible actors.
    # SM5 still owns reservations, climbing, combat and damage.
    lanes={k:{n:edge for n,edge in c.storm_edges.get(k,{}).items() if n in ways[k][1]} for k in gates}
    def cell(x,z):return b.read(p+0x57cd8+6*(96*x+z),2)
    tops={k:{n:point for n,lane in paths.items()
             if (point:=landing(gates[k],n,lane,c.storm_nodes[k],cell)) is not None}
          for k,paths in lanes.items()}
    # Native-only is a strategic setting. A formation that SM5 already
    # assigned to this gate can use its raised ladders without an order.
    # Rebuild these transient assignments every sample, never lease them.
    steering={}
    loads=Counter()
    for i in sorted(native_siege,key=lambda j:(-bravery(b.roles.get(j)),j)):
        k=chosen.get(i)
        if not tops.get(k) or not free(i,sides[k],True) or i in c.manual or i in sc.escorts:continue
        x,z=b.units[i]
        x0,z0,x1,z1=struct.unpack_from('<4i',gates[k],0xa10)
        if not (x0<=1000*x<x1 and z0<=1000*z<z1):continue
        for unit in sorted(live[k]):
            if native_gate(b,i,k,unit):
                # Prefer a nearby raised foot and distribute the following
                # companies just as we do for a commander-led assault.
                n=min(tops[k],key=lambda n:(dist((x,z),lanes[k][n][1])+.8*loads[k,n],n))
                loads[k,n]+=1
                steering[i]=(unit,f,k,n,'native')
                break
    c.native_ladders=bool(steering)
    def free_head(i,k):
        # Leave a live fight or native ladder animation alone. A primary
        # already on the wall needs an attack order, never a ground order.
        if not company(b,gates[k],c.storm_nodes[k],i,sides[k]):return False
        for j,_,h in squads(b,p,i):
            if not h or word(h,28) or not 0<j<300:continue
            model=word(h,48)
            if (word(h,68)!=i or getattr(sc,'aliases',{}).get(model,model)!=b.roles.get(i) or model>=326
                    or not word(h,16)&1 or h[80]&7 or not 0<word(h,40)<=word(h,36)<=30
                    or i in upper or word(h,72)!=layout[i][0] or committed(b,j,h,k,c.storm_nodes[k])):return False
            a=p-slots_tc.BEFORE
            ai=b.read(a+0x2d00+176*j,176)
            if (len(ai)!=176 or word(ai,120)!=j or word(ai,124)!=a+144*i
                    or word(ai,128)!=999 or word(ai,136) or word(ai,152)&0x30083!=1):return False
            if not word(ai,152)&8:
                return all(dist(b.units[i],edge)>.45 for _,edge,_ in lanes[k].values())
            return True
        return False
    def climbing(i,k):
        return i not in upper and any(h and not word(h,28) and word(h,48)<326
                and committed(b,j,h,k,c.storm_nodes[k]) for j,_,h in squads(b,p,i))
    actions=[]
    for k,side,door,rows in walls:
        feet,up=ways[k]
        crowd=Counter(n for i,(_,_,gk,n,_) in plans.items() if gk==k and n is not None and i not in upper)
        def pick(at,avoid=None):
            pool=list(up) or list(feet)
            if len(pool)>1 and avoid in pool:pool.remove(avoid)
            return min(pool,key=lambda n:(crowd[n],dist(at,centre(feet[n])),n)) if pool else None
        for i,(_,_,gap,which) in assignments.items():
            if which!=k:continue
            at=b.units[i]
            unit,x,z,name=min(targets(rows),key=lambda row:dist(at,row[1:3]))
            plan=plans.get(i)
            aiming=unit in aims(i)
            if b.roles[i] in ROLES and climbing(i,k):continue
            # A formation can reach a different raised ladder en route.
            # Send it up immediately instead of marching it across the gate.
            arrival=min((n for n in up if dist(at,centre(feet[n]))<=FOOT),
                        key=lambda n:(dist(at,centre(feet[n])),n),default=None)
            if i in upper:
                started[i]=k
                retry.pop(i,None)
            n=None
            priority=2
            if plan:
                _,until,_,n,stage=plan
                since,prev=progress.get(i,(f,at))
                def remaining(point):
                    if n in feet:return dist(point,lanes[k][n][1] if n in lanes[k] else centre(feet[n]))
                    return min((dist(point,centre(feet[r])) for r in up),default=0.)
                # Keep the best approach. Alternating between the gate and
                # the foot of a ladder is not forward progress.
                if remaining(prev)-remaining(at)>.25:
                    since=f
                    progress[i]=(f,at)
                if stage=='ascent':
                    # The destination is on the walk, not at the gate. Give
                    # the engine time to climb, then resume the live attack.
                    if i not in upper and n in tops[k] and f<until:continue
                    if n not in up:n=None if up or i in occupied else pick(at)
                    priority=0
                elif stage=='climb':
                    if aiming:
                        # A primary that cannot leave the gate gets a native
                        # destination on the walk. A subordinate's ascent
                        # protects against a ground recall, not this retry.
                        chief=b.roles[i] in ROLES
                        delay=STALL if chief else STALL*(1<<min(3,retry.get(i,0)))
                        if i in upper or not up or layout[i][0] is None or f-since<delay:
                            if f>=until:plans[i]=(unit,f+RETRY,k,n,stage)
                            continue
                        if chief and tops[k]:
                            if not free_head(i,k):continue
                            local=[r for r in tops[k] if lanes[k][r][2]==layout[i][0]]
                            if local:
                                if len(local)>1 and retry.get(i) and n in local:local.remove(n)
                                rung=min(local,key=lambda r:(dist(at,lanes[k][r][1])+.35*crowd[r],r))
                                actions.append((3,(k-c.__dict__.get('storm_next',0))%3,gap,i,k,rung,unit,name,'ascent'))
                                continue
                            # Still in another region. Ask SM5 to route to a
                            # foot first rather than steering across terrain.
                        if i in occupied:continue
                        # A persistent aim can mask a squad stuck on the ground.
                        # Re-approach another raised ladder, never recall a climber.
                        n=pick(at,n)
                        priority=3
                    else:
                        if f<until:continue
                        n=None
                        priority=1
                elif i in occupied:
                    if aiming:
                        plans[i]=(unit,f+RETRY,k,n,'climb')
                        continue
                    n=None
                    priority=0
                elif arrival is not None and (arrival==n or not retry.get(i)):
                    n=arrival
                    priority=0
                elif up and n not in up:
                    n=pick(at)
                    priority=1
                elif not up and n in feet:
                    # A lowered ladder is a rendezvous, not permission to climb.
                    continue
                elif f>=until:
                    if layout[i][0] is not None and f-since<MARCH and n in feet:
                        plans[i]=(unit,f+MARCH,k,n,stage)
                        continue
                    if (n in up and len(up)>1 and layout[i][0] is not None
                            and f-since>=STALL and not retry.get(i)):
                        n=pick(at,n)
                    else:n=None
                    priority=3
                else:continue
            elif aiming:
                started[i]=k
                plans[i]=(unit,f+RETRY,k,None,'climb')
                roles[i]=(b.roles[i],side)
                progress[i]=(f,at)
                continue
            elif started.get(i)!=k and i not in occupied:
                n=arrival if arrival is not None else pick(at)
            if n is None and feet and not up and i not in occupied:n=pick(at)
            resume=plan and plan[4]=='ascent' and n in up
            climb=resume or n is None or (n in up and dist(at,centre(feet[n]))<=FOOT)
            actions.append((priority,(k-c.__dict__.get('storm_next',0))%3,gap,i,k,n,unit,name,'climb' if climb else 'march'))
    # An imminent change of route must not compete with a squad waypoint.
    changing={a[3] for a in actions}
    guide(b,{**plans,**steering},lanes,aims,
          lambda i,k,u:i not in changing and valid(i,k,u,b.roles.get(i)),tops,c.storm_nodes)
    if f<getattr(c,'storm_dispatch',0):return False
    # Handle an arrival or a lost order first. Within the same stage/gate,
    # give stronger officers the first free ladder. Equal 勇 uses distance.
    for priority,_,_,i,k,n,unit,name,stage in sorted(actions,
            key=lambda row:(row[:2],-bravery(b.roles.get(row[3])),row[2],row[3])):
        climb=stage=='climb'
        if stage=='ascent':
            label='主將登城'
            cmd=hold(i,*map(int,tops[k][n]))
        else:
            label='登城攻'+name if climb else '赴雲梯'
            cmd=attack(i,unit) if climb else hold(i,*ways[k][0][n])
        role=b.roles[i]
        def recheck():
            if not valid(i,k,unit,role):return False
            # A native formation order affects every attached squad.
            if any(h and word(h,68)==i and word(h,16) and not h[80]&7
                   and machine_detail(0,word(h,44)) for _,_,h in squads(b,p,i)):return False
            if role in ROLES and climbing(i,k):return False
            if stage=='ascent':
                if not free_head(i,k):return False
                raw=b.read(p+GATES+k*GATE_SIZE,GATE_SIZE)
                if len(raw)!=GATE_SIZE or landing(raw,n,lanes[k][n],c.storm_nodes[k],cell)!=tops[k][n]:return False
            elif stage=='march':
                return not placement(b,i,c.storm_nodes[k])[1]
            elif not ways[k][0] or i in occupied:return True
            from siege import MANAGERS,MANAGER,LADDER
            candidates=ways[k][1] if n is None else (n,)
            for rung in candidates:
                r=b.read(p-slots_tc.BEFORE+MANAGERS+k*MANAGER+rung*LADDER+24,4)
                if len(r)==4 and r[:3]==bytes((5,k,rung)) and r[3]&3==3:return True
            return False
        try:
            if b.issue(i,cmd,shortname(i)+' '+label,None,False,wall=climb,
                       check=recheck) is False:continue
        except Offline:return False
        c.states[i]=label
        c.storm_dispatch=f+ORDER_TICK
        roles[i]=(role,sides[k])
        progress[i]=(f,b.units[i])
        plans[i]=(unit,f+(RETRY if climb else MARCH),k,n,stage)
        if priority==3:retry[i]=retry.get(i,0)+1
        if climb:started[i]=k
        if i in sc.escorts and i not in c.manual:follow[i]=(k,sc.escorts[i])
        if intents.get(i,(None,))[0]=='攻城':c.storm_capture[i]=k
        c.storm_next=(k+1)%3
        return True
    return False


def next_guide(c,f):
    if not getattr(c,'storming',None) and not getattr(c,'native_ladders',False):return f+ORDER_TICK
    due=getattr(c,'storm_dispatch',0)
    return min(f+GUIDE_TICK,due) if due>f else f+GUIDE_TICK

def ramparts(b,gate):
    """Wall-walk squares beside one gate, nearest the door first, as [(x, z)], and the regions they lie in."""
    from siege import wall_walk
    p=b.roster-0x2b8
    return wall_walk(gate,lambda x,z:b.read(p+0x57cd8+6*(96*x+z),2))

def garrison(c,stop):
    """Send one defender of a besieged gate up to its wall walk. True when an order was sent."""
    b=c.b
    f=c.frame
    posts=c.__dict__.setdefault('garrisons',{})
    if f<c.__dict__.get('garrison_after',0):return False
    c.garrison_after=f+2*FPS
    if (HERE/'siege.off').is_file():return False
    try:
        p=b.roster-0x2b8
        raw,state,sent=b.read(p+GATES,3*GATE_SIZE),b.read(STATE,0x1f4),b.read(p-slots_tc.BEFORE,36*0x90)
    except (AttributeError,TypeError,struct.error):return False
    if len(raw)!=3*GATE_SIZE or len(state)!=0x1f4 or len(sent)!=36*0x90:return False
    def held(k):
        """(defending team, gate bytes) while gate k is under attack."""
        gate=raw[k*GATE_SIZE:(k+1)*GATE_SIZE]
        key,side,attacker=struct.unpack_from('<3I',gate,GATE_DATA)
        phase=struct.unpack_from('<I',gate,0xa44)[0]
        return (side,gate) if key==k and side<2 and attacker==1-side and phase in (1,2) and gate[0x18] else None
    players={struct.unpack_from('<I',state,o)[0] for o in (0x98,0x190)}
    for i,(k,_,until) in list(posts.items()):
        if i not in b.units or i in c.manual or f>=until or story_locked(c,i) or not held(k):posts.pop(i)
    sc=b.scene
    for k in range(3):
        wall=held(k)
        if not wall:continue
        side,gate=wall
        walk,nodes=ramparts(b,gate)
        free=[q for q in walk if q not in {q for g,q,_ in posts.values() if g==k}]
        if not free:continue
        door=struct.unpack_from('<3f',gate,0)
        door=(door[0]/1000,door[2]/1000)
        for i in sorted(army(side),key=lambda i:dist(b.units.get(i,(999.,999.)),door)):
            if (i not in b.units or i>=36 or i in players or i in stop or i in posts or i in c.manual or story_locked(c,i)
                    or i in c.targets or i in c.assignments or i in c.hidden or i in c.relief
                    or i in c.__dict__.get('storming',()) or i in sc.bosses or i in sc.protected
                    or i in sc.escorts):continue
            # The game's own choice of who defends this gate.
            o=0x90*i
            if not sent[o+0x78]&1 or sent[o+0x88]!=k or struct.unpack_from('<I',sent,o+0x58)[0]!=i:continue
            x,z=b.units[i]
            here=b.read(p+0x57cd8+6*(96*int(x)+int(z)),2)
            if len(here)==2 and here[0]==0x80 and here[1] in nodes:continue                # already on the walk
            role=b.roles.get(i)
            q=min(free,key=lambda q:dist((q[0]+.5,q[1]+.5),(x,z)))
            def valid(i=i,role=role,side=side,k=k):
                again=b.read(p+GATES+k*GATE_SIZE+GATE_DATA,0x28)
                return (i in b.units and b.roles.get(i)==role and i in army(side) and i not in c.manual and not story_locked(c,i)
                        and len(again)==0x28 and struct.unpack_from('<I',again,0x24)[0] in (1,2))
            try:
                if b.issue(i,hold(i,*q),shortname(i)+' 登城守備',None,False,check=valid) is False:return False
            except Offline:return False
            c.states[i]='登城守備'
            posts[i]=(k,q,f+LEASE)
            return True
    return False
