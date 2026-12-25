"""Give free visible siege attackers a native ladder approach decision.

The stock selector excludes the current formation leader. A request selects
a real ladder and enters the game's approach state only. SM5 owns the
reservation, turn, climb, landing, combat target and collision checks.
"""
import actor_layout as slots_tc
from math import dist
from struct import pack,unpack_from
from independent import word,GATES,GATE_SIZE,GATE_DATA
from ladder_routes import company,landing,straight,assault_squad,gate_details

APPROACH=0x7e
IDLE=(0x7a,0x7b)
NONE=0xffffffff
MAX_DISTANCE=3.

def ready(actor,k):
    return (len(actor)==144 and actor[140]==k and word(actor,64) in IDLE
            and word(actor,68)==0x91 and actor[72:80]==bytes(8)
            and word(actor,88)==NONE and word(actor,108)==NONE
            and word(actor,112)==0 and word(actor,128)&0x8003819==1)

def type_ok(kind):
    return 0<=kind<=33 and kind!=5 and not 22<=kind<=31 and kind!=33

def movable(b,base,p,slot,model):
    addr=base+728*slot
    body=b.read(addr,0x160)
    if (len(body)!=0x160 or word(body,0)!=0x71f8a4 or word(body,0x38)&65535!=slot
            or word(body,0x14c)!=p+slots_tc.META+44*slot or body[0xe8]&0x20):return
    maximum,hp=unpack_from('<ff',body,0x100)
    if not 0<hp<=maximum<=20000:return
    kind=b.read(0x76bc88+72*model+56,4)
    if len(kind)!=4 or not type_ok(word(kind,0)):return
    motion=word(body,0x58)
    if motion>=512 or 64<=motion<=67 or motion in (389,420):return
    desc=word(body,0x15c)
    if not 0x1000000<=desc<0x7ffe0000 or desc%4:return
    d=b.read(desc,24)
    if len(d)!=24 or word(d,0)!=0x71ffbc or word(d,4)!=512:return
    table=word(d,20)
    if not 0x1000000<=table<0x7ffe0000 or table!=word(d,12)+0x1820:return
    flags=b.read(table+64*motion,4)
    if len(flags)!=4 or word(flags,0)&0x40000:return
    return body[:8],body[0x58:0x5c]

def captain_objectives(b,p,gate,target,nodes):
    """Only live defending captains on this wall. A moved post can have gate ID 80."""
    from siege import GUARD,WALL_KIND,WALL_CAPTAINS,squads,unit,wall_post
    if (not 36<=target<60 or word(gate,GATE_DATA+32) not in (target,80)
            or word(gate,GATE_DATA+36) not in (1,2) or not nodes):return []
    r=unit(b,p,target)
    side=word(gate,GATE_DATA+4)
    if (not r or side>1 or word(gate,GATE_DATA+8)!=1-side or word(r,56)!=target
            or word(r,64)!=side or word(r,72)!=GUARD or not word(r,92)
            or r[92]&7 or not 1<=word(r,240)<=10):return []
    def cell(x,z):return b.read(p+0x57cd8+6*(96*x+z),2)
    dx,dy,dz=unpack_from('<3f',gate)
    out=[]
    for j,_,head in squads(b,p,target,r=r):
        if (not head or not 0<j<300 or not word(head,16) or head[80]&7
                or word(head,48)!=GUARD or word(head,68)!=target or word(head,72) not in nodes
                or not 0<word(head,40)<=word(head,36)<=30):continue
        captains=WALL_CAPTAINS if word(head,44)==WALL_KIND else 1
        if not word(head,16)&((1<<captains)-1):continue
        x,y,z=unpack_from('<3f',head)
        node=word(head,72)
        # At 虎牢關, a squad's planning Y can be zero with a visible captain.
        # Recover that actor's actual position only through the matching link.
        rendered=word(head,20)&word(head,16)&1
        if not y and rendered:
            slot=word(head,52)
            if not 0<slot<slots_tc.COUNT:continue
            a=p-slots_tc.BEFORE
            actor=b.read(a+slots_tc.AI+144*slot,144)
            if (len(actor)!=144 or word(actor,56)!=slot or word(actor,60)!=a+0x2d00+176*j
                    or not actor[128]&1 or actor[132]!=node):continue
            x,y,z=unpack_from('<3f',actor)
        if not (0<x<96000 and 0<z<96000) or dist((x,z),(dx,dz))>6500:continue
        tile=cell(int(x//1000),int(z//1000))
        # A captain may stand on the upper layer over the gate passage.
        if len(tile)!=2 or (tile[0] if tile[0]!=128 else tile[1])!=node:continue
        if not y and not rendered:
            post=wall_post(gate,cell)
            if not post:continue
            y=post[4]
        if -20000<y<40000 and y-dy>=500:
            out.append((x/1000,y/1000,z/1000))
    return out

def objectives(b,p,gate,manager,target,nodes):
    """Prefer live ballistae, then keep the accepted attack on a wall captain."""
    from siege import squads
    n=word(gate,0xa04)
    crew=word(gate,GATE_DATA+24)
    if n>4:return []
    out=[]
    for ix,(j,_,head) in enumerate(squads(b,p,crew,n)):
        if (not head or not 0<j<300 or not manager[0x42e+30*ix+27]&1 or
                not word(head,16)&1 or head[80]&7 or word(head,68)!=crew
                or word(head,72) not in nodes or not word(head,40)):continue
        at=0xc0+32*ix
        x,y,z=unpack_from('<3f',gate,at)
        if gate[at+24] and 0<x<96000 and 0<z<96000 and -20000<y<40000:
            out.append((x/1000,y/1000,z/1000))
    if target==crew:return out
    return [] if out else captain_objectives(b,p,gate,target,nodes)

def request(b,addr,actor,k,n,clock,check):
    """Commit the decision last. Remove only our own unconsumed request on failure."""
    from siege import private,put
    if (not ready(actor,k) or not 0<=n<20 or not 0<=k<3 or len(clock)!=4
            or not private(b,addr+64,68) or not check()):return False
    token=bytes((n,5,k,0))
    before=actor[104:108]
    if not put(b,addr+88,actor[88:92],token):return False
    stamped=False
    try:
        if (b.read(addr+56,32)!=actor[56:88] or b.read(addr+108,8)!=actor[108:116]
                or b.read(addr+128,13)!=actor[128:141] or b.read(addr+88,4)!=token):return False
        stamped=put(b,addr+104,before,clock)
        if (not stamped or b.read(addr+88,4)!=token or b.read(addr+56,24)!=actor[56:80]
                or b.read(addr+108,8)!=actor[108:116]):return False
        if put(b,addr+64,actor[64:68],pack('<I',APPROACH)):return True
    finally:
        # Do not take back a reservation already consumed by the engine.
        if (b.read(addr+56,12)==actor[56:68] and b.read(addr+108,4)==actor[108:112]
                and b.read(addr+88,4)==token):
            if stamped:put(b,addr+104,clock,before)
            put(b,addr+88,token,actor[88:92])
    return False

def approach(b,candidates,lanes,tops,walks,eligible):
    from siege import MANAGERS,MANAGER,LADDER,STATE
    from wall_assault import bravery
    p=b.roster-0x2b8
    a=p-slots_tc.BEFORE
    base=b.read(0x75d51c,4)
    if len(base)!=4 or not 0x1000000<=word(base,0)<0x7ffe0000:return
    body=word(base,0)+slots_tc.FIRST
    registry=b.read(p+slots_tc.META,44*slots_tc.COUNT)
    data=b.read(a+slots_tc.AI,144*slots_tc.COUNT)
    if len(data)!=144*slots_tc.COUNT or len(registry)!=44*slots_tc.COUNT:return
    by_squad={row[1]:row for row in candidates}
    active={}
    choices=[]
    traffic={}
    def cell(x,z):return b.read(p+0x57cd8+6*(96*x+z),2)
    for slot in range(1,slots_tc.COUNT):
        actor=data[144*slot:144*(slot+1)]
        reg=registry[44*slot:44*(slot+1)]
        if (word(actor,56)!=slot or not actor[128]&1 or word(reg,12)!=slot or reg[40]&1):continue
        if word(actor,64) in (APPROACH,0x7f,0x80,3) and actor[89]==5 and actor[90]<3:
            key=actor[90],actor[88]
            traffic[key]=traffic.get(key,0)+1
        j,member,model=unpack_from('<3I',reg,20)
        if j not in by_squad or model>=423 or 326<=model<345:continue
        i,_,k,target,unit,order,goal,addr,h,ai,paired=by_squad[j]
        if (not assault_squad(h,word(unit,36)) or not ready(actor,k) or word(actor,60)!=a+0x2d00+176*j
                or word(reg,16)!=word(unit,8) or member>=word(h,36)
                or not (word(h,20)&word(h,16)&(1<<member))):continue
        main=not member and not word(h,28) and word(h,48)<326
        if not member and (model!=word(h,48) or word(h,52)!=slot):continue
        if main and not paired:continue
        node=actor[132]
        if not 0<node<128 or node in walks[k] or node!=word(h,72):continue
        if (k,target) not in active:
            gate=b.read(p+GATES+k*GATE_SIZE,GATE_SIZE)
            mgr=b.read(a+MANAGERS+k*MANAGER,MANAGER)
            if (len(gate)!=GATE_SIZE or len(mgr)!=MANAGER or mgr[0x66c]!=k or not mgr[0x66e]&2
                    or word(gate,GATE_DATA)!=k or word(gate,GATE_DATA+36) not in (1,2)
                    or word(gate,GATE_DATA+8)!=word(unit,8)
                    or word(gate,GATE_DATA+4)!=1-word(unit,8)):continue
            active[k,target]=gate,mgr,objectives(b,p,gate,mgr,target,walks[k])
        gate,mgr,crews=active[k,target]
        if i in gate_details(gate):continue
        x,y,z=(v/1000 for v in unpack_from('<3f',actor))
        if not (0<x<96 and 0<z<96 and -20<y<40
                and cell(int(x),int(z))==bytes((128,node))):continue
        goals=[(cx,cz) for cx,cy,cz in crews if cy-y>=.5]
        if not goals:continue
        bids=[]
        for n,(_,edge,low) in lanes[k].items():
            top=tops[k].get(n)
            if low!=node or not top:continue
            gap=dist((x,z),edge)
            if gap>MAX_DISTANCE or gap>.28 and not straight((x,z),edge,node,cell):continue
            if mgr[n*LADDER+24:n*LADDER+27]!=bytes((5,k,n)) or mgr[n*LADDER+27]&3!=3:continue
            bids.append((gap+.25*min(dist(top,q) for q in goals),n))
        if not bids:continue
        role=getattr(b.scene,'aliases',{}).get(model,model)
        # A formation leader takes precedence over its own rank and file.
        rank=0 if main else 1 if not member and model<350 else 2
        choices.append((rank,-bravery(role),min(bids)[0],slot,j,bids))
    used=set()
    for _,_,_,slot,j,bids in sorted(choices):
        i,_,k,target,unit,order,goal,addr,h,ai,paired=by_squad[j]
        gate,mgr,crews=active[k,target]
        free=[(d+.55*traffic.get((k,n),0),n) for d,n in bids if (k,n) not in used]
        if not free:continue
        _,n=min(free)
        pos=a+slots_tc.AI+144*slot
        actor=data[144*slot:144*(slot+1)]
        reg=registry[44*slot:44*(slot+1)]
        key=movable(b,body,p,slot,word(reg,28))
        if not key:continue
        def check():
            if not eligible(i,k,target) or not b.current():return False
            if not word(reg,24) and not word(h,28) and word(h,48)<326:
                if not company(b,gate,walks[k],i,word(unit,8)):return False
            updated=b.read(p+GATES+k*GATE_SIZE,GATE_SIZE)
            if (len(updated)!=GATE_SIZE or updated[GATE_DATA:GATE_DATA+40]!=gate[GATE_DATA:GATE_DATA+40]
                    or landing(updated,n,lanes[k][n],walks[k],cell)!=tops[k][n]):return False
            fresh=b.read(a+MANAGERS+k*MANAGER,MANAGER)
            if len(fresh)!=MANAGER or fresh[0x66c]!=k or not fresh[0x66e]&2:return False
            loc=b.read(pos,12)
            if len(loc)!=12:return False
            x,y,z=(v/1000 for v in unpack_from('<3f',loc))
            _,edge,node=lanes[k][n]
            if (not (0<x<96 and 0<z<96 and -20<y<40) or dist((x,z),edge)>MAX_DISTANCE
                    or cell(int(x),int(z))!=bytes((128,node)) or
                    not any(cy-y>=.5 for _,cy,_ in objectives(b,p,updated,fresh,target,walks[k]))):return False
            rung=fresh[n*LADDER+24:n*LADDER+28]
            who=a+144*i
            return (len(rung)==4 and rung[:3]==bytes((5,k,n)) and rung[3]&3==3
                    and b.read(0x75d490,12)==pack('<3I',p,STATE,a) and b.read(0x75d51c,4)==base
                    and b.read(who+88,24)==order and (goal is None or b.read(who+32,12)==goal)
                    and b.read(b.roster+i*248+32,40)==unit
                    and b.read(addr+16,65)==h[16:81]
                    and b.read(a+0x2d00+176*j+120,48)==ai[120:168]
                    and b.read(p+slots_tc.META+44*slot+12,29)==reg[12:41]
                    and b.read(body+728*slot,8)==key[0] and b.read(body+728*slot+88,4)==key[1]
                    and b.read(pos+56,60)==actor[56:116] and b.read(pos+128,13)==actor[128:141])
        if request(b,pos,actor,k,n,b.read(a+0x30c24,4),check):
            used.add((k,n))
