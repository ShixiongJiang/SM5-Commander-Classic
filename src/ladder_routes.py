"""Ground approaches for the attacker's formation. Coordinates here are map squares."""
import actor_layout as slots_tc
from math import dist,ceil
from collections import deque
import struct
from independent import word
from campaign import ROLES
from siege import machine_detail,gate_details

def assault_squad(head,flags):
    model=word(head,48)
    return (model<326 or 345<=model<=360) and not machine_detail(flags,word(head,44))

def entrances(gate,cell,walls,feet):
    """Find the two sides of a real rung. Bent walls can turn away from the ram.
    The engine places rungs at tile edges, not at the centre of the next tile.
    Only refine a foot when adjacent walk and field regions confirm the edge.
    """
    out={}
    for n,fallback in feet.items():
        x,_,z=struct.unpack_from('<3f',gate,0x280+n*32)
        x,z=x/1000,z/1000
        choices=[]
        for dx,dz in ((1,0),(-1,0),(0,1),(0,-1)):
            near=(x+.15*dx,z+.15*dz)
            foot=tuple(map(int,near))
            high=cell(int(x-.15*dx),int(z-.15*dz))
            low=cell(*foot)
            if (len(low)==len(high)==2 and low[0]==high[0]==128 and high[1] in walls
                    and 0<low[1]<128 and low[1] not in walls):
                choices.append((dist(foot,fallback),foot,near,low[1]))
        if choices:
            _,foot,near,node=min(choices)
            out[n]=(foot,near,node)
    return out

def landing(gate,n,lane,nodes,cell):
    """A short step through this exact ladder, never a shortcut across a wall."""
    foot,edge,low=lane
    offset=0x280+32*n
    if not gate[offset+24]:return
    x,_,z=struct.unpack_from('<3f',gate,offset)
    x,z=x/1000,z/1000
    if not (1<x<95 and 1<z<95):return
    dx,dz=round((edge[0]-x)/.15),round((edge[1]-z)/.15)
    if abs(dx)+abs(dz)!=1 or dist(edge,(x+.15*dx,z+.15*dz))>.002:return
    high=x-.35*dx,z-.35*dz
    tile=tuple(map(int,high))
    if tile!=(foot[0]-dx,foot[1]-dz) or cell(*foot)!=bytes((128,low)):return
    row=cell(*tile)
    if (len(row)!=2 or row[0]!=128 or row[1] not in nodes or low==row[1]
            or cell(int(x-.15*dx),int(z-.15*dz))!=row):return
    return high

def straight(start,end,node,cell):
    length=dist(start,end)
    if not .28<length<=4.:return False
    steps=ceil(6*length)
    for i in range(steps+1):
        x,z=(p+(q-p)*i/steps for p,q in zip(start,end))
        if cell(int(x),int(z))!=bytes((128,node)):return False
    return True

def committed(b,j,h,k,nodes):
    """The head has an outstanding ladder decision, even if still on the field."""
    a=b.roster-0x2b8-slots_tc.BEFORE
    slot=word(h,52)
    squad=a+0x2d00+176*j
    if word(h,20)&1 and slot<slots_tc.COUNT:
        actor=b.read(a+slots_tc.AI+144*slot,144)
        return (len(actor)==144 and word(actor,56)==slot and word(actor,60)==squad
                and word(actor,64) in (0x7e,0x7f,0x80,3) and actor[128]&1
                and actor[89:91]==bytes((5,k)))
    if slot!=slots_tc.EMPTY or word(h,20):return False
    ai=b.read(squad,176)
    if (len(ai)!=176 or word(ai,120)!=j or word(ai,124)!=a+144*word(h,68)
            or ai[167]!=word(h,72) or ai[169] not in nodes):return False
    x,_,z=struct.unpack_from('<3f',ai,32)
    hx,_,hz=struct.unpack_from('<3f',h)
    if not (0<x<96000 and 0<z<96000 and dist((x,z),(hx,hz))<=850):return False
    cell=b.read(b.roster-0x2b8+0x57cd8+6*(96*int(x//1000)+int(z//1000)),2)
    return cell==bytes((128,ai[169]))

def company(b,gate,nodes,who,side):
    """A second, living friendly formation leader below this same wall.

    Re-read the primary squad. A deputy, a soldier or an ally already on
    the rampart cannot satisfy the condition for the last leader below.
    """
    p=b.roster-0x2b8
    from independent import GATE_DATA
    if len(gate)<max(0xa20,GATE_DATA+4):return False
    k=word(gate,GATE_DATA)
    if k>=3:return False
    x0,z0,x1,z1=struct.unpack_from('<4i',gate,0xa10)
    if not (x0<x1 and z0<z1):return False
    details=gate_details(gate)
    for i,(bx,bz) in getattr(b,'units',{}).items():
        if i==who or i in details or not 2<=i<60 or b.roles.get(i) not in ROLES:continue
        if not (x0-1000<=bx*1000<x1+1000 and z0-1000<=bz*1000<z1+1000):continue
        r=b.read(b.roster+248*i,220)
        if (len(r)!=220 or word(r,32)!=i or word(r,40)!=side or word(r,44)>=326
                or getattr(b.scene,'aliases',{}).get(word(r,44),word(r,44))!=b.roles[i]
                or not word(r,68) or r[68]&15 or not 1<=word(r,216)<=10):continue
        j=struct.unpack_from('<H',r,188)[0]
        if not 0<j<300:continue
        h=b.read(p+0x5020+616*j,84)
        if (len(h)!=84 or word(h,24)!=j or not word(h,16)&1 or word(h,28)
                or word(h,68)!=i or word(h,48)!=word(r,44) or h[80]&7 or not word(h,40)
                or not assault_squad(h,word(r,68))
                or not 0<word(h,72)<128 or word(h,72) in nodes):continue
        x,_,z=struct.unpack_from('<3f',h)
        if x0<=x<x1 and z0<=z<z1 and not committed(b,j,h,k,nodes):return True
    return False

def native_gate(b,i,k,target):
    """Require SM5's current siege assignment even when it keeps the base as its objective."""
    at=b.roster-0x2b8-slots_tc.BEFORE+144*i
    order=b.read(at+88,52)
    if len(order)!=52 or word(order,0)!=i or not order[32]&1 or order[48]!=k:return False
    first,second,_,kind,phase=struct.unpack_from('<5I',order,8)
    if kind in (1,3):return first==second==target
    return kind in (2,4,5) and phase==5 and first==second==80

def ground_step(scene,cell,start,node,lanes,tops,walks,prefer):
    """One field tile toward a raised foot, including the bend at 虎牢關.

    A rampart, a closed fort, a drop or an alternate deck cannot be used as
    the approach. Only the existing ladder transition may cross onto a wall.
    """
    from retreat_route import exits
    if not hasattr(scene,'area') or not hasattr(scene,'grid') or node in walks:return
    first=tuple(map(int,start))
    goals={}
    for n,(tile,edge,low) in lanes.items():
        if n in tops and low not in walks and dist(start,edge)<=8:
            goals.setdefault(tile,[]).append((n!=prefer,dist(start,edge),n,low))
    if not goals or first in goals:return
    links=exits(scene.area)
    def region(tile):
        x,z=tile
        if not (0<x<96 and 0<z<96):return
        r=scene.grid[z*96+x]
        if (0<r<128 and r not in walks and r not in scene.cells
                and cell(x,z)==bytes((128,r))):return r
    if region(first)!=node:return
    queue=deque([(first,node,None,0)])
    seen={first}
    while queue:
        at,r,step,length=queue.popleft()
        if at in goals:
            for _,_,n,low in sorted(goals[at]):
                if r==low:return n,(step[0]+.5,step[1]+.5)
        if length>=10:continue
        x,z=at
        for tile in ((x-1,z),(x+1,z),(x,z-1),(x,z+1)):
            if tile in seen:continue
            v=region(tile)
            if not v or (r!=v and ((r,v) not in links or (v,r) not in links)):continue
            seen.add(tile)
            queue.append((tile,v,step or tile,length+1))

def guidance(j,who,head,ai,base,lanes,cell,preferred,landings=None,*,scene=None,walks=()):
    """Only a free, marching squad's local movement waypoint can change.
    Leave the native attack target, path destination, positions and flags alone.
    """
    if (len(ai)!=176 or not 0<j<300 or not 2<=who<60
            or word(head,24)!=j or word(head,68)!=who or not word(head,16)
            or head[80]&7 or not 0<word(head,40)<=word(head,36)<=30
            or not assault_squad(head,0)
            or word(ai,120)!=j or word(ai,124)!=base+144*who or word(ai,128)!=999
            or word(ai,136) or word(ai,152)&0x3008b!=9):return
    node=word(head,72)
    if not 0<node<128 or ai[167]!=node:return
    x,_,z=struct.unpack_from('<3f',head)
    sx,_,sz=struct.unpack_from('<3f',ai)
    gx,_,gz=struct.unpack_from('<3f',ai,32)
    start=(x/1000,z/1000)
    if not (0<x<96000 and 0<z<96000 and 0<gx<96000 and 0<gz<96000
            and dist((x,z),(sx,sz))<=350):return
    choices=[(dist(start,edge),n,edge) for n,(_,edge,r) in lanes.items() if r==node]
    if choices and min(choices)[0]<=.28:
        _,n,edge=min(choices)
        # The old route stopped .15 squares on the field side. SM5 would
        # then turn a general back to the gate. Cross only at the foot of
        # this raised rung. The game still moves and animates the squad.
        top=(landings or {}).get(n)
        if (top is None or not word(head,16)
                or cell(int(start[0]),int(start[1]))!=bytes((128,node))):return
        high=cell(*map(int,top))
        if (len(high)!=2 or high[0]!=128 or not 0<high[1]<128 or high[1]==node
                or ai[169] not in (node,high[1])):return
        if dist((gx/1000,gz/1000),top)<.1 and (word(head,20) or ai[169]==high[1]):return
        return n,struct.pack('<f',1000*top[0])+ai[36:40]+struct.pack('<f',1000*top[1])
    if ai[169]!=node:return
    for gap,n,edge in sorted(choices,key=lambda row:row[0]-(.8 if row[1]==preferred else 0)):
        if not straight(start,edge,node,cell):continue
        if dist((gx/1000,gz/1000),edge)<.1:return
        return n,struct.pack('<f',1000*edge[0])+ai[36:40]+struct.pack('<f',1000*edge[1])
    step=ground_step(scene,cell,start,node,lanes,landings or {},walks,preferred)
    if step:
        n,point=step
        if dist((gx/1000,gz/1000),point)<.1 and (word(head,20) or cell(*map(int,point))[1]==node):return
        return n,struct.pack('<f',1000*point[0])+ai[36:40]+struct.pack('<f',1000*point[1])

def guide(b,plans,lanes,aims,eligible,landings=None,wall_nodes=None):
    """Steer separate attached squads even while the leader's order is intact.
    Require a live wall objective, raised ladder and confirmed assault or native siege.
    SM5 performs the climb and chooses each combat contact.
    """
    if not plans or not hasattr(b,'current') or not hasattr(b,'h'):return
    from siege import squads,put,private,MANAGERS,MANAGER,LADDER,STATE
    from independent import GATES,GATE_SIZE,GATE_DATA
    p=b.roster-0x2b8
    a=p-slots_tc.BEFORE
    identity=struct.pack('<3I',p,STATE,a)
    if b.read(0x75d490,12)!=identity or not b.current():return
    cache={}
    def read_cell(x,z):return b.read(p+0x57cd8+6*(96*x+z),2)
    def cell(x,z):
        if (x,z) not in cache:cache[x,z]=read_cell(x,z)
        return cache[x,z]
    from wall_assault import bravery
    roles=getattr(b,'roles',{})
    candidates=[]
    sent=set()
    for i,(target,_,k,prefer,stage) in sorted(plans.items(),key=lambda item:-bravery(roles.get(item[0]))):
        tops=(landings or {}).get(k,{})
        ascent=stage=='ascent'
        if stage not in ('climb','ascent','native') or not lanes.get(k) or not eligible(i,k,target):continue
        owner=a+i*144
        order=b.read(owner+88,24)
        if len(order)!=24 or word(order,0)!=i:continue
        if ascent:
            goal=b.read(owner+32,12)
            if (prefer not in tops or prefer not in lanes[k] or len(goal)!=12 or word(order,20) not in (5,14)
                    or word(order,8)!=80 or word(order,12)!=80):continue
            x,_,z=struct.unpack('<3f',goal)
            # SM5 rounds some accepted 220 orders to the local navigation
            # mesh. Only accept a rounded point still on the ordered tile.
            if (x//1000,z//1000)!=tuple(map(int,tops[prefer])):continue
        elif stage=='native':
            if not native_gate(b,i,k,target):continue
        elif (target not in aims(i) or word(order,20) not in (1,3)
                or word(order,8)!=target or word(order,12)!=target):continue
        r=b.roster+248*i+32
        unit=b.read(r,40)
        if len(unit)!=40 or word(unit,0)!=i or not word(unit,36) or unit[36]&15:continue
        raw=b.read(p+GATES+GATE_SIZE*k,GATE_SIZE)
        if len(raw)!=GATE_SIZE or i in gate_details(raw):continue
        nodes=(wall_nodes or {}).get(k,())
        paired=company(b,raw,nodes,i,word(unit,8))
        for j,addr,head in squads(b,p,i):
            if not head or not 0<j<300 or not assault_squad(head,word(unit,36)):continue
            pos=a+0x2d00+176*j
            ai=b.read(pos,176)
            primary=not word(head,28) and word(head,48)<326
            paths={prefer:lanes[k][prefer]} if ascent and not word(head,28) else lanes[k]
            if (word(head,20) and len(ai)==176 and word(head,68)==i and not head[80]&7
                    and word(head,16) and 0<word(head,40)<=word(head,36)<=30
                    and word(ai,120)==j and word(ai,124)==owner and word(ai,128)==999
                    and word(ai,152)&0x30081==1 and not word(ai,136) and ai[166]==1):
                candidates.append((i,j,k,target,unit,order,goal if ascent else None,addr,head,ai,paired))
            if primary and committed(b,j,head,k,nodes):continue
            change=guidance(j,i,head,ai,a,paths,cell,prefer,tops,scene=b.scene,walks=nodes)
            if not change:continue
            n,new=change
            tx,_,tz=struct.unpack('<3f',new)
            cross=n in tops and dist((tx/1000,tz/1000),tops[n])<.001
            tile=int(tx//1000),int(tz//1000)
            high=cell(*tile)
            if len(high)!=2 or high[0]!=128:continue
            boundary=not cross and high[1]!=word(head,72)
            if boundary and (high[1] in nodes or read_cell(*tile)!=high or b.read(addr,12)!=head[:12]):continue
            if cross:
                if primary and (not paired or (k,n) in sent):continue
                # Re-read the rung, field and walk before crossing a region
                # boundary. A stale objective may not authorize a crossing.
                live=b.read(p+GATES+GATE_SIZE*k,GATE_SIZE)
                nodes=(wall_nodes or {}).get(k,())
                if (len(live)!=GATE_SIZE or landing(live,n,lanes[k][n],nodes,read_cell)!=tops[n]
                        or b.read(addr,12)!=head[:12]):continue
                high=read_cell(*map(int,tops[n]))
                if len(high)!=2 or high[1] not in nodes:continue
            gate=b.read(p+GATES+GATE_SIZE*k+GATE_DATA,40)
            rung=b.read(a+MANAGERS+MANAGER*k+LADDER*n+24,4)
            if len(gate)!=40:continue
            if target!=word(gate,24):
                from ladder_ai import captain_objectives
                if gate!=raw[GATE_DATA:GATE_DATA+40] or not captain_objectives(b,p,raw,target,nodes):continue
            if (word(gate,0)!=k or word(gate,36) not in (1,2)
                    or word(gate,8)!=word(unit,8) or word(gate,4)==word(unit,8)
                    or i in struct.unpack_from('<4I',gate,12)
                    or len(rung)!=4 or rung[:3]!=bytes((5,k,n)) or rung[3]&3!=3
                    or (ascent and b.read(owner+32,12)!=goal)
                    or b.read(0x75d490,12)!=identity or b.read(owner+88,24)!=order
                    or b.read(r,40)!=unit or not eligible(i,k,target)
                    or b.read(addr+16,65)!=head[16:81] or b.read(pos+120,52)!=ai[120:172]
                    or not private(b,pos+32,12)):continue
            if cross and primary and not company(b,raw,nodes,i,word(unit,8)):continue
            if not put(b,pos+32,ai[32:44],new):continue
            if cross and primary:sent.add((k,n))
            # An unseen squad needs the next route region as well as the
            # waypoint. With only XY, SM5 steers it back to the gate. Never
            # rewrite the actual region or the position of a soldier.
            if ((cross or boundary) and not word(head,20) and word(head,52)==slots_tc.EMPTY
                    and ai[169]==word(head,72) and ai[169]!=high[1]
                    and b.read(addr,81)==head[:81] and b.read(pos+32,12)==new
                    and b.read(pos+120,52)==ai[120:172] and b.read(owner+88,24)==order
                    and b.read(a+MANAGERS+MANAGER*k+LADDER*n+24,4)==rung
                    and b.read(0x75d490,12)==identity and b.read(r,40)==unit and eligible(i,k,target)
                    and read_cell(*tile)==high
                    and (not cross or not primary or company(b,raw,nodes,i,word(unit,8)))
                    and private(b,pos+169,1)):
                put(b,pos+169,ai[169:170],high[1:2])
    if candidates:
        from ladder_ai import approach
        approach(b,candidates,lanes,landings or {},wall_nodes or {},eligible)
