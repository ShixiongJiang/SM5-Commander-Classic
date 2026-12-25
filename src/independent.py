"""Install an active deployment's extra formations and squad headcounts.

The scenario has 36 fixed rows. SM5 also schedules 24 auxiliary formations,
using a free list distinct from the 20 garrisons. Editor units take only
unused slots. Wall defenders use the captain slot reserved by their gate.
"""
import actor_layout as slots_tc
import struct,math
from campaign import extension_slots,gate_count,identify,scenes,pack,ints,ROLES
from deployment import SIZES,PRESETS,check,GUARD,WALLS,WALL_KIND,WALL_CAPTAINS
from deployment import FORT_GROUPS,GATE_GROUPS,SUPPORT_GROUPS
from battledata import Region,query,ct,Z
from orders import writebytes,log

def word(b,k):return struct.unpack_from('<I',b,k)[0]
def half(b,k):return struct.unpack_from('<H',b,k)[0]
def group(j):return 0x5020+616*j
def owner(i):return 0x2b8+248*i

def live(sc,i,buf,off):
    # When the game recycles a defeated auxiliary, it stops being ours.
    if i not in sc.extra or i not in sc.roster:return False
    row=sc.roster[i]
    if not (word(buf,off+32)==i and word(buf,off+40)==row[1]
            and word(buf,off+48)==sc.models.get(row[12],row[12])
            and word(buf,off+68)&0x20007==0x20000):return False
    size=word(buf,off+216)
    n=sc.extra[i][2]
    if size==n:return True
    # The command panel reads only owners. Verify everything in its snapshot,
    # then require the physical back-references too when given the field.
    if (size!=n+1 or not 1<=n<10 or word(buf,off+68)&0x4000000
            or word(buf,off+212)!=10 or word(buf,off+208)<0x1000000):return False
    ids=struct.unpack_from('<%dH'%size,buf,off+188)
    if len(set(ids))!=size or not all(0<j<300 for j in ids):return False
    if off==owner(i) and len(buf)>=group(300):
        for k,j in enumerate(ids):
            b=group(j)
            if (word(buf,b+24),word(buf,b+28),word(buf,b+68))!=(j,k,i):return False
        if word(buf,group(ids[0])+48)!=word(buf,off+48):return False
    return True

GATES=0x687a8
GATE_SIZE=0xa88
GATE_DATA=0xa20
def gate_slots(sc,p,gates):
    # The five native allocations are made before the pre-battle menu.
    # The last pair is (attacking captain, defending captain). 80 is the
    # game's no-owner sentinel, also used when the player attacks a wall.
    slots={}
    edits=[]
    if not sc.wall:return slots,edits
    count=len(WALLS.get(sc.index,()))
    check(count and set(sc.wall)==set(range(count)) and len(gates)==count*GATE_SIZE
          and ints(sc.parts[2])[22:22+count]==[0]*count,'wall scenario mismatch')
    reserved=set()
    for gate in range(count):
        off=gate*GATE_SIZE+GATE_DATA
        key,side,enemy,*aux,attack,defend=struct.unpack_from('<9I',gates,off)
        check((key,side,enemy)==(gate,0,3),'wall not ready')
        check((attack==80)!=(defend==80),'invalid gate captain')
        slot=attack if attack!=80 else defend
        ids=set(aux+[slot])
        check(len(ids)==5 and all(36<=i<60 for i in ids) and not ids.intersection(reserved)
              and not ids.intersection(extension_slots(sc)),'wall slot conflict')
        reserved.update(ids)
        slots[slot]=sc.wall[gate]
        if attack!=80:
            edits.append((p+GATES+off+28,pack(slot,80),pack(80,slot)))
    check(len(edits) in (0,count),'partial gate assignment')
    return slots,edits

def pending_groups(sc,sg):
    """Unspawned garrisons and siege crews, including the later gate wave."""
    layout=FORT_GROUPS.get(getattr(sc,'index',None))
    pending=sum(max(0,(layout[site] if layout else 7)-word(sg,owner(60+site)+216)) for site in sc.forts)
    crews=GATE_GROUPS[sc.index] if layout else (5,1,4)
    pending+=sum(max(0,n-word(sg,owner(36+gate*5+k)+216))
                 for gate in range(gate_count(sc)) for k,n in enumerate(crews))
    return pending

def prepare(sc,p,sg,ai,model,terrain,gates=b''):
    """Validate the entire deployment and return bounded data edits only."""
    root=p-slots_tc.BEFORE
    edits=[]
    def edit(data,base,offset,new):
        old=data[offset:offset+len(new)]
        check(len(old)==len(new),'incomplete table')
        if old!=new:edits.append((base+offset,old,new))
    def field(k,b):edit(sg,p,k,b)
    def logic(k,b):edit(ai,root,k,b)
    wall,redirect=gate_slots(sc,p,gates)
    check(len(wall)==len(redirect),'gate captains already installed')
    bindings={**sc.extra,**{i:r[:3] for i,r in wall.items()}}
    rows={**sc.roster,**{i:r[3] for i,r in wall.items()}}
    slots=sorted(bindings)
    check(slots and set(sc.extra).issubset(extension_slots(sc)),'invalid slot')
    pool,cap,left,first=struct.unpack_from('<4I',sg,0x356c4)
    check(pool==p+0x35664 and cap==24 and len(sc.extra)<=left<=24 and first<24,'support pool')
    queue=[word(sg,0x35664+4*((first+k)%24)) for k in range(left)]
    check(len(set(queue))==left and all(36<=v<60 for v in queue)
          and set(sc.extra).issubset(queue) and not set(wall).intersection(queue),'support slot already occupied')
    remaining=[v for v in queue if v not in slots]
    if sc.index==202:
        # Patrols check the owner queue, but the second ten-group gate wave
        # has preassigned owners and assumes all its records are available.
        # Splitting out a host's suffix doesn't allocate any group records.
        ptr,capacity,free,head=struct.unpack_from('<4I',sg,0x35650)
        if ptr:
            check(ptr==p+0x351a0 and capacity==300 and free<=capacity and head<capacity,
                  'invalid siege group pool')
            room=free-pending_groups(sc,sg)
            check(room>=0,'insufficient siege groups')
        else:
            # Before the physical ring is published use only the slots
            # already guaranteed by the launch budget.
            room=1 if 0 in getattr(sc,'linked',{}).values() else 3
        # The player's own resupply reserve has priority over optional patrols.
        reserved=sum(v==0 for v in getattr(sc,'linked',{}).values())
        remaining=remaining[:max(0,room-reserved)]
    for k,v in enumerate(remaining):
        field(0x35664+4*((first+k)%24),pack(v))
    field(0x356cc,pack(len(remaining)))
    by_host={}
    teams={0:[],1:[]}
    used=set()
    for i in slots:
        h,start,count=bindings[i]
        row=rows[i]
        side=row[1]
        check(side in teams and 2<=h<36 and 1<=start<start+count<=9,'invalid host')
        teams[side].append(i)
        by_host.setdefault(h,[]).append((start,count,i))
        r=owner(i)
        check(word(sg,r+32)==i and word(sg,r+40)==3 and word(sg,r+68)==0
              and word(sg,r+208)==p+r+188 and word(sg,r+212)==10 and not word(sg,r+216)
              and word(ai,144*i+88)==i and not word(ai,144*i+120),'support not vacant')
    for h,blocks in by_host.items():
        blocks.sort()
        b=owner(h)
        total=word(sg,b+216)
        check(word(sg,b+32)==h and word(sg,b+68)&0x4010007==0x4010000
              and word(sg,b+208)==p+b+188 and word(sg,b+212)==10 and 3<=total<=10
              and word(sg,b+52)==0,'host not ready')
        ids=list(struct.unpack_from('<%dH'%total,sg,b+188))
        check(len(set(ids))==total and not used.intersection(ids)
              and all(0<j<300 for j in ids),'invalid group list')
        used.update(ids)
        for k,j in enumerate(ids):
            o=group(j)
            check(word(sg,o+24)==j and word(sg,o+28)==k and word(sg,o+68)==h,'host changed')
        reserve=group(ids[-1])
        check(word(sg,reserve+48)==467 and not word(sg,reserve+40)
              and sg[reserve+80]==6,'missing reserve')
        cursor=blocks[0][0]
        keep=cursor
        for start,count,i in blocks:
            row=rows[i]
            side,role=row[1],sc.models.get(row[12],row[12])
            check(start==cursor and start+count<total and word(sg,b+40)==side,'host order')
            cursor+=count
            x,z=row[9]//10,row[10]//10
            node=terrain(x,z)
            check(0<node<128 and node==sc.grid[x+96*z],'terrain changed')
            # Resolve a virtual identity before indexing the native model table.
            check(0<=role<467,'model mismatch')
            icon=model(role)
            if i in wall:
                check(side==0 and icon==337 and role==GUARD and row[12:12+count*2:2]==(GUARD,)*count,
                      'guard model mismatch')
            else:check((0<=role<=325 and role==icon) or (345<=role<=360 and 326<=icon<394),'model mismatch')
            pos=struct.pack('<4f',100*row[9],0,100*row[10],1)
            yaw=struct.pack('<f',math.pi*row[11]/4 if i in wall else math.pi if not side else 0.)
            members=ids[start:cursor]
            size=0
            for sub,j in enumerate(members):
                o=group(j)
                q=0x2d00+176*j
                kind=row[13+2*sub]
                n=SIZES[kind]
                member=row[12+2*sub]
                check(word(sg,o+44)==kind and word(sg,o+48)==sc.models.get(member,member)
                      and word(sg,o+36)==n and word(sg,o+40)==n
                      and word(sg,o+16)==(1<<n)-1 and word(sg,o+20)==0
                      and word(sg,o+52)==slots_tc.EMPTY and not sg[o+80]&7 and word(ai,q+120)==j
                      and word(ai,q+124)==root+144*h and word(ai,q+152)==1
                      and not word(ai,q+136),'added group not ready')
                size+=n
                field(o,pos)
                field(o+28,pack(sub)+yaw)
                field(o+68,pack(i,node))
                logic(q,pos*5)
                logic(q+96,yaw*3)
                logic(q+124,pack(root+144*i))
                logic(q+167,bytes([node])*5)
            r=owner(i)
            # Guard a fixed point outside the gate. Use ordinary support AI,
            # keeping siege equipment, its targets and its crews separate.
            guard=i in wall
            field(r-24,pack(4,80,100,node,row[9]*100,row[10]*100) if guard else pack(3,80,20,128,0,0))
            field(r,pos*2)
            field(r+36,yaw+pack(side,380 if guard else icon,role,0)+sg[b+56:b+68])
            field(r+72,pack(1,3,2,2))
            field(r+148,pack(size))
            field(r+184,bytes([side]))
            field(r+188,struct.pack('<%dH'%count,*members))
            field(r+216,pack(count))
            f=144*i
            logic(f,pos)
            logic(f+32,pos*3+yaw*2)
            logic(f+92,pack(80,80,80,4 if guard else 3,0,0,0))
            logic(f+131,bytes([node,128,node,node,node]))
        check(cursor==total-1 and word(sg,b+148)==sum(word(sg,group(j)+40) for j in ids),'host count')
        # Scripted re-entry and ambush reveal read the opening template
        # again. Remove the temporary suffix there too to prevent clones.
        template=0x33c34+132*h+48+8*keep
        suffix=pack(*sc.rows[h][12+2*keep:12+2*cursor])
        check(sg[template:template+len(suffix)]==suffix,'host template changed')
        field(template,b'\xff'*len(suffix))
        field(b+148,pack(sum(word(sg,group(j)+40) for j in ids[:keep])))
        field(b+188+2*keep,struct.pack('<H',ids[-1])+bytes(2*(total-keep-1)))
        field(b+216,pack(keep+1))
        field(reserve+28,pack(keep))
    for side,add in teams.items():
        if not add:continue
        addr=0xc8+side*220
        ptr,lim,n=struct.unpack_from('<3I',sg,addr)
        off=0x89+side*220
        check(ptr==p+off and lim==24 and n+len(add)<=lim
              and not set(sg[off:off+n]).intersection(slots),'support registration')
        field(off+n,bytes(add))
        field(addr+8,pack(n+len(add)))
    for i in slots:
        logic(144*i+120,pack(1))
        field(owner(i)+68,pack(0x20000))
    return edits+redirect

# Record 11, second word of each ordinary troop template. The first
# member has separate HP. Neither the archive nor the shared template
# should change when two squads of the same kind have different sizes.
FOLLOWER_HP={2:8000,3:9000,4:9000,5:5000,6:19000,7:14000,8:29000,9:9000,
             10:9000,11:1000,15:1000,16:2000,17:5000,18:5000,19:5000,20:5000}

def prepare_counts(sc,p,sg,ai,player=None):
    """Build one reversible batch from the final, post-split opening lists."""
    counts=getattr(sc,'counts',{})
    if not counts:return []
    check(len(sg)==0x356d4 and len(ai)==0xfb40,'incomplete opening data')
    requested={}
    for (i,sub),n in counts.items():
        check(type(i)==type(sub)==type(n)==int and 2<=i<60 and i in sc.roster
              and (i<36 or i in sc.extra) and 0<=sub<9,'invalid squad index')
        # If the player selected this officer the game replaces the whole
        # row (including its subordinates) with a single player character.
        # Only skip the verified player. Other mismatches abort the batch.
        if i==player and i<36 and word(sg,owner(i)+48)==465:continue
        requested.setdefault(i,{})[sub]=n
    if not requested:return []
    # Reject stale bindings or an ID shared with a player, garrison, gate
    # or another officer, even when its own back-reference looks plausible.
    refs={}
    for i in range(80):
        b=owner(i)
        size=word(sg,b+216)
        check(size<=10,'invalid opening list')
        for k in range(size):
            j=half(sg,b+188+2*k)
            refs[j]=refs.get(j,0)+1
    edits=[]
    def change(offset,*values):
        data=pack(*values)
        old=sg[offset:offset+len(data)]
        if old!=data:edits.append((p+offset,bytes(old),data))
    for i,subs in requested.items():
        row=sc.roster[i]
        b=owner(i)
        flags=word(sg,b+68)
        late=flags&1
        size=word(sg,b+216)
        check(row[1] in (0,1) and word(sg,b+32)==i and word(sg,b+40)==row[1]
              and word(sg,b+48)==sc.models.get(row[12],row[12]) and not word(sg,b+52)
              and word(sg,b+208)==p+b+188 and word(sg,b+212)==10
              and (live(sc,i,sg,b) if i>=36 else flags&0x4010007==0x4010000+late)
              and max(subs)<(size-1 if i<36 else sc.extra[i][2]),'squad owner not ready')
        ids=struct.unpack_from('<%dH'%size,sg,b+188)
        total=0
        for k,j in enumerate(ids):
            o=group(j)
            check(0<j<300 and refs[j]==1 and word(sg,o+24)==j and word(sg,o+28)==k
                  and word(sg,o+68)==i,'squad list changed')
            total+=word(sg,o+40)
        if i<36 or size>sc.extra[i][2]:
            r=group(ids[-1])
            check(word(sg,r+48)==467 and not word(sg,r+40) and sg[r+80]==6,'missing reserve')
        check(total==word(sg,b+148),'formation count changed')
        for sub,n in subs.items():
            role,kind=row[12+2*sub:14+2*sub]
            check((role in ROLES or 345<=role<=360) and kind in PRESETS and kind in FOLLOWER_HP
                  and 1<=n<SIZES[kind],'invalid squad size')
            j=ids[sub]
            o=group(j)
            q=0x2d00+176*j
            full=SIZES[kind]
            current=word(sg,o+36)
            # Hidden reinforcements have a dormant AI slot until reveal.
            check(current in (n,full) and word(sg,o+40)==current
                  and word(sg,o+16)==(1<<current)-1 and not word(sg,o+20)
                  and word(sg,o+44)==kind and word(sg,o+48)==sc.models.get(role,role)
                  and word(sg,o+52)==slots_tc.EMPTY and word(sg,o+56)==1000 and sg[o+80]&7==late
                  and word(sg,o+76)==current-1 and word(ai,q+120)==j
                  and word(ai,q+124)==(0 if late else p-slots_tc.BEFORE+144*i)
                  and not word(ai,q+136) and word(ai,q+152)==1-late,'squad not ready')
            # Use SM5's integer fraction of the original follower HP.
            # Both capacity and occupancy must shrink, otherwise a base
            # can immediately refill the intentionally empty positions.
            hp=FOLLOWER_HP[kind]*(current-1)//(full-1)
            check(word(sg,o+60)==word(sg,o+64)==hp,'squad HP changed')
            if current==n:continue
            hp=FOLLOWER_HP[kind]*(n-1)//(full-1)
            change(o+16,(1<<n)-1)
            change(o+36,n,n)
            change(o+60,hp,hp)
            change(o+76,n-1)
            total-=current-n
        change(b+148,total)
    return edits

def prepare_reserves(sc,p,sg,ai):
    """Append dormant reinforcement slots using the native 300-group ring.

    Frame zero only. The host and garrison lists and all actor registries
    remain intact. Engine initialization gives a free slot its own empty
    actor pool and inactive AI. Never copy either from a different squad.
    """
    if not sc.extra:return []
    check(len(sg)==0x356d4 and len(ai)==0xfb40,'incomplete opening data')
    ptr,cap,left,first=struct.unpack_from('<4I',sg,0x35650)
    if not ptr or not left:return []
    check(ptr==p+0x351a0 and cap==300 and left<=cap and first<cap,'invalid group pool')
    free=[word(sg,0x351a0+4*((first+k)%cap)) for k in range(left)]
    check(len(set(free))==left and all(0<j<300 for j in free),'invalid free group')
    used=set(free)
    for i in range(80):
        b=owner(i)
        size=word(sg,b+216)
        check(size<=10,'invalid opening list')
        if not size:continue
        check(word(sg,b+32)==i and word(sg,b+208)==p+b+188 and word(sg,b+212)==10,
              'group list changed')
        for k in range(size):
            j=half(sg,b+188+2*k)
            o=group(j)
            check(j<300 and j not in used and word(sg,o+24)==j and word(sg,o+28)==k
                  and word(sg,o+68)==i,'group pool overlaps a formation')
            used.add(j)
    check(len(used)==cap,'incomplete group pool')
    # Leave the same space protected by the editor at launch, even when the
    # renderer has not yet spawned garrisons or the defending ballistas.
    pending=pending_groups(sc,sg)
    if getattr(sc,'index',None)==202:
        # One physical group per available patrol owner. Use the length
        # after splitting, even if the player freed extra space at launch.
        patrols=word(sg,0x356cc)
        check(patrols<=len(extension_slots(sc)),'invalid patrol count')
        pending+=patrols
    elif getattr(sc,'index',None) in FORT_GROUPS:pending+=SUPPORT_GROUPS
    available=left-pending
    if available<=0:return []
    edits=[]
    take=0
    slots=extension_slots(sc)
    followers=getattr(sc,'linked',{})
    for i in sorted(sc.extra,key=lambda i:(followers.get(i)!=0,i)):
        b=owner(i)
        n=sc.extra[i][2]
        check(i in slots and 1<=n<=10,'invalid editor slot')
        if n>=10 or word(sg,b+216)!=n:continue
        check(live(sc,i,sg,b) and not word(sg,b+52)
              and not word(sg,b+68)&0x400000f and sg[b+132:b+140]==pack(300,300)
              and not half(sg,b+188+2*n),'editor formation changed')
        row=sc.roster[i]
        total=0
        for k in range(n):
            o=group(half(sg,b+188+2*k))
            role,kind=row[12+2*k:14+2*k]
            full=word(sg,o+36)
            check(word(sg,o+48)==sc.models.get(role,role) and word(sg,o+44)==kind
                  and 1<=full<=30 and full==word(sg,o+40) and not sg[o+80]&7
                  and word(sg,o+16)==(1<<full)-1,'editor squad changed')
            total+=full
        check(total==word(sg,b+148),'editor formation size changed')
        j=free[take]
        o=group(j)
        q=0x2d00+176*j
        check(struct.unpack_from('<16I',sg,o+16)==(0,0,j,0,0,1,0,2,467,slots_tc.EMPTY,0,0,1,80,128,0)
              and not sg[o+80] and not word(sg,o+564)
              and struct.unpack_from('<5I',sg,o+568)==(p+o+564,p+o+564,p+o+81,30,0)
              and struct.unpack_from('<4I',sg,o+592)==(p+o+441,30,30,0)
              and not word(sg,o+612) and not any(sg[o+81:o+441])
              and sg[o+441:o+561]==pack(*range(30)),'free group is not fresh')
        check(struct.unpack_from('<5I',ai,q+120)==(j,0,999,0,0)
              and not word(ai,q+152) and ai[q+167:q+172]==bytes([128])*5,
              'free group AI active')
        # Match native creation. The old +64 value is the free-slot marker.
        edits.extend(((p+o+28,pack(0),pack(n)),
                      (p+o+64,sg[o+64:o+81],pack(0,i,128,0)+bytes([6])),
                      (p+b+188+2*n,bytes(2),struct.pack('<H',j)),
                      (p+b+216,pack(n),pack(n+1))))
        take+=1
        if take==available:break
    if take:
        edits.insert(0,(p+0x35658,pack(left,first),pack(left-take,(first+take)%cap)))
    return edits

def writable(g,addr,n):
    r=Region()
    return (query(g.h,addr,ct.byref(r),ct.sizeof(r)) and r.state==0x1000 and r.type==0x20000
            and r.protect==4 and addr+n<=r.base+r.length)

def commit(g,edits,ready,write,same=None):
    check(ready() and all(g.read(a,len(b))==b for a,b,c in edits),'deployment changed')
    done=[]
    try:
        for a,b,c in edits:
            check(ready() and g.read(a,len(b))==b,'battle advanced')
            done.append((a,b,c))
            check(write(a,c) and g.read(a,len(c))==c,'deployment write failed')
    except Exception:
        for a,b,c in reversed(done):
            if (same or ready)() and g.read(a,len(c))==c:write(a,b)
        raise

class Installer:
    def __init__(self):
        self.enabled=any(sc.extra or sc.wall or getattr(sc,'counts',None) for sc in scenes().values())
        self.error=None
    def poll(self,g):
        if not self.enabled:return
        read=g.read
        raw=read(0x75d490,12)
        if len(raw)!=12:return
        p,state,a=struct.unpack('<3I',raw)
        if p<0x1000000 or a!=p-slots_tc.BEFORE or state!=0x7b5898 or read(0x768110,4)!=pack(0):return
        sc=identify(g,p+slots_tc.STAGE)
        if not sc:return
        counts=getattr(sc,'counts',None)
        if not (sc.extra or sc.wall or counts):return
        player=read(state+0x98,8)
        if len(player)!=8:return
        unit,slot=struct.unpack('<2I',player)
        if (unit>=36 or slot>=300 or read(p+owner(unit)+48,4)!=pack(465)
                or read(p+group(slot)+48,4)!=pack(465) or read(p+group(slot)+68,4)!=pack(unit)):return
        def same():
            return (read(0x75d490,12)==raw and read(0x75d544,4)==pack(p+slots_tc.SIM)
                    and read(p+slots_tc.STAGE,92)==sc.raw[:92])
        def ready():
            return (same() and read(0x768110,4)==pack(0) and read(p+0x35194,4)==pack(slots_tc.COUNT)
                    and read(state+0x1f0,4)==pack(1) and read(state+0x98,8)==player
                    and read(state+0x190,4)==pack(80) and (not sc.wall or read(state+0x94,4)==pack(0)))
        if not ready() or not writable(g,a,0xfb40) or not writable(g,p,0x356d4):return
        sg=read(p,0x356d4)
        if len(sg)!=0x356d4 or word(sg,0x35190)!=slots_tc.COUNT:return
        gates=b''
        if sc.wall:
            length=GATE_SIZE*len(sc.wall)
            if not writable(g,p+GATES,length):return
            gates=read(p+GATES,length)
            if len(gates)!=length:return
            split=any(word(gates,k*GATE_SIZE+GATE_DATA+28)!=80 for k in sc.wall)
        else:split=any(not live(sc,i,sg,owner(i)) for i in sc.extra)
        reserve=any(word(sg,owner(i)+216)==n and n<10 for i,(_,_,n) in sc.extra.items())
        if not (split or counts or reserve):return
        ai=read(a,0xfb40)
        if len(ai)!=0xfb40:return
        def write(addr,data):
            n=Z()
            return writebytes(g.h,addr,data,len(data),ct.byref(n)) and n.value==len(data)
        try:
            if split:
                edits=prepare(sc,p,sg,ai,lambda role:word(read(0x76bc88+72*role,4),0),
                              lambda x,z:read(p+0x57cd8+6*(96*x+z)+1,1)[0],gates)
                commit(g,edits,ready,write,same)
                log(f'Independent formations {sc.index} {sorted(sc.extra)}')
                if sc.wall:
                    log(f'Wall defense {sc.index} gate, captains, soldiers '+
                        str([(k,sum(WALL_CAPTAINS if t==WALL_KIND else 1 for t in r[13:13+n*2:2]),
                              sum(SIZES[t]-(WALL_CAPTAINS if t==WALL_KIND else 1) for t in r[13:13+n*2:2]))
                             for k,(_,_,n,r) in sc.wall.items()]))
                if counts or sc.extra:
                    if not ready():return
                    sg,ai=read(p,0x356d4),read(a,0xfb40)
            if counts:
                edits=prepare_counts(sc,p,sg,ai,unit)
                if edits:
                    commit(g,edits,ready,write,same)
                    log(f'Deployment headcounts {sc.index} {sorted(counts.items())}')
                    if sc.extra:
                        if not ready():return
                        sg=read(p,0x356d4)
            if sc.extra and (split or reserve):
                edits=prepare_reserves(sc,p,sg,ai)
                if edits:
                    commit(g,edits,ready,write,same)
                    log(f'Reinforcement slots {sc.index} {(len(edits)-1)//4}')
            self.error=None
        except (ValueError,IndexError,struct.error) as e:
            if self.error!=str(e):log('Independent formations pending '+str(e))
            self.error=str(e)
