"""Wall rules for every gate map of the local SM5 edition.

While the game is at its menu, one unused squad template and the guard
captain row of its own data table are set. In a battle, idle catapult slots
above the limit are closed, gate strength is doubled, and before the first
frame the guard captains take post on the wall beside the ballista nearest
their gate.

A gate is taken over its wall. While one ballista crew of a gate lives, the
game already lets no ram hurt that gate out of sight and has the crews break
each ram. Out of sight the game also wore the crews down by itself, every
five seconds, for each enemy officer merely sent at the gate, and let
troops at the foot of the wall fight the men on top of it. The loss by
the clock is refunded. Troop losses at each ballista require a live enemy
squad targeting that particular crew within its own attack range. Wall
access is checked on that same squad. Catapult fire is separate. Each
catapult that stands takes a little from one crew every turn, and the crews
shoot at the catapults first, then at the ram, then at troops. A whole gate
takes seven ram blows at Hulao, six elsewhere. Once all crews fall, an
unseen ram advances at that same pace. In sight the game can keep an
engine's body outside the ordinary actor list. Set its model stats early,
while the stage is loading. An idle gate recovers crew strength slowly.

Every ballista crew has a guard captain and five more soldiers of its own,
so captains stand at each ballista, and the guard squad at the post has two
captains and sixteen soldiers.

Each value is compared with the stock one first and is otherwise left
alone. One number in the game's read-only data is changed, the unseen
ram's share. The wall walk has no way down but its stairs: the one-way drops from it in the
stage's path map are closed, so nobody posted there jumps off after an
enemy. Builders must start on the field side. Once a siege is underway
the gate's ground includes the wall walk and ladders again. No
code, file or archive is edited. An empty file named siege.off beside this
one turns the rules off and puts the table rows and the number back.
"""
import actor_layout as slots_tc
import struct,math,hashlib,time
from typing import NamedTuple
from campaign import HERE,identify,pack,ints,gate_count,split,read_record
from battledata import Region,query,ct,Z,k as kernel,function,P,w
from orders import writebytes,log
from independent import GATES,GATE_SIZE,GATE_DATA,word,owner,group,commit
from deployment import check,GUARD,WALL_KIND,WALL_SIZE,WALL_CAPTAINS

MAX_CATAPULTS=2
GATE_FACTOR=2.
STOCK_GATE=40000.
HOLD=20                           # same reach as a commander holding camp
ROWS,ROW,CAPTAINS=0x7687c0,132,13
KINDS,KIND,CREW_KIND=0x769008,384,23
READY=0x769000
MANAGERS,MANAGER=0x18af4,0x670
CATAPULT,CREW=0x4c4,0x1e
OBJECTS,OBJECT,OBJECT_TABLE=0x75d518,0x1b4,0x71ef1c
STATE=0x7b5898
CAPTAIN_FLAGS=0x1e020000
# Every five seconds a ram takes this share of the gate's full strength,
# times five, and more once captains have fallen or another gate is down.
# Nothing else in the game reads the number.
RAM_SHARE=0x7266f8
STOCK_SHARE=bytes.fromhex('000000e04d62603f')
SLOW_SHARE=struct.pack('<d',struct.unpack('<d',STOCK_SHARE)[0]/GATE_FACTOR)
# A ram on screen takes BLOW from the gate each time it swings, and breaks a
# gate that stands at BLOW or less. Both numbers are the game's and stay.
# After each blow, keep one share of the full gate per profile.blows.
BLOW=16000.
BLOWS=6
# A ram in sight swings about every 13 seconds. Out of sight, with no crew left, each of the
# game's five-second strikes is set to what that pace takes, so a gate falls as fast either way.
BLOW_FRAMES=795
BLOW_LIMIT=0x726910
STOCK_LIMIT=struct.pack('<d',BLOW)
assert abs(struct.unpack('<d',STOCK_SHARE)[0]-.002)<1e-9 and GATE_FACTOR>=1 and STOCK_GATE*GATE_FACTOR/BLOWS<=BLOW
NUMBERS=((RAM_SHARE,STOCK_SHARE,SLOW_SHARE,f'Ram strikes take 1/{GATE_FACTOR:g} of their stock share of a gate','Ram strike share'),)
# An earlier build lowered the strength at which a blow breaks a gate. A game
# left running from then gets the stock number back.
RETIRED=((BLOW_LIMIT,struct.pack('<d',400.),STOCK_LIMIT,'Ram blow limit back at its stock 16000'),)
# The game's unseen siege turn comes round for gate k whenever its battle
# clock, counted in frames, leaves the remainder k. One live ballista crew
# then loses WEAR for each enemy officer sent at the gate, two at most,
# doubled for an army no player leads and four times once another gate fell.
CLOCK=0x30c24
TURN=300
WEAR=25.
CREW_TOP=1000
# That loss is always given back: a crew loses strength only to catapults
# and to troops. Each catapult that stands built before the gate and still
# has strength takes STONE from one crew every turn, never the last of it.
STONE=10
# In sight an engine is a real figure with its own health and attack, and
# only a real hit removes it. Visible rams retain their native HP. The
# catapult uses its crew's strength and SPENT attack to avoid double hits.
ACTORS,ACTOR,BODIES,BODY,BODY_KIND=slots_tc.META,44,0x75d51c,728,0x71f8a4
RAM_HP_FACTOR=3
SPENT=1.
# A raised ladder can grant off-screen access. The attacking squad still
# needs a valid combat target and its own weapon reach at the ballista.
CLIMB=2.
# The game's turn kills outright a crew that has no more than the turn takes,
# and a dead crew cannot be given anything back. So within LEND frames
# before a turn such a crew is lent just enough to live through it, and the
# loan is taken back with the turn's loss.
LEND=60
# A turn in which the game shot at no ram, the crews shoot at a catapult by
# themselves, with the middle of the game's own 200 to 350.
VOLLEY=275
# With no troops of the attackers sent at the gate, on its ground or on its
# wall, each living crew gets REST of a full crew's 1000 back every turn.
REST=10
# The crews' own unseen shot takes 200 to 350 from the ram every five
# seconds. While a catapult crew is left to shoot at, that crew takes it
# instead, down to SILENCED, where it throws no more. With no engine left,
# one enemy squad on the gate's ground loses BOLT a turn, never below THIN.
SHOT=(200,350)
SILENCED=1
BOLT,THIN=50,250
LADDER,LADDERS=0x34,20
# The stage's path map: 128 regions, each with eight ways out as
# (region, open this way, open the other way).
REGIONS,REGION,WAYS=0x356d8,0x44c,0x10
WALK=6.5                          # map squares from the door: the stretch of wall that belongs to a gate
protect=function(kernel,'VirtualProtectEx',w.BOOL,P,P,Z,w.DWORD,ct.POINTER(w.DWORD))
IDLE=struct.pack('<12H',*(300,slots_tc.EMPTY,30)*4)
F=struct.Struct('<f')

# Model record 8, columns 6..8. The game can draw an engine without exposing
# its body to sight(). Its leader HP and the crew's 0..1000 bar are distinct.
MODELS,MODEL,MODELS_READY=0x76bc88,72,0x773fe0
class ModelStats(NamedTuple):
    attack:int
    defense:int
    hp:int

class SiegeProfile(NamedTuple):
    guard:ModelStats
    catapult:ModelStats
    ballista:ModelStats
    ram:ModelStats
    blows:int

    # Normalize the existing five-second damage to a fraction of the
    # target's bar. A native shot is identified BEFORE rescaling it.
    @property
    def stone(self):
        return round(STONE*self.catapult.attack/STANDARD.catapult.attack
                     *STANDARD.ballista.defense/self.ballista.defense*STANDARD.ballista.hp/self.ballista.hp)
    @property
    def bolt(self):
        return round(BOLT*self.ballista.attack/STANDARD.ballista.attack)
    def vs_catapult(self,shot=VOLLEY):
        return round(shot*self.ballista.attack/STANDARD.ballista.attack
                     *STANDARD.catapult.defense/self.catapult.defense*STANDARD.catapult.hp/self.catapult.hp)
    def vs_ram(self,shot=VOLLEY):
        # The squad bar is always 1000. Both profiles gained the same HP
        # factor, so their ratio below is unchanged. Divide the previously
        # capped loss, including the old Hulao maximum of 999, exactly once.
        damage=round(shot*self.ballista.attack/STANDARD.ballista.attack
                     *STANDARD.ram.defense/self.ram.defense*STANDARD.ram.hp/self.ram.hp)
        return round(min(CREW_TOP-SILENCED,damage)/RAM_HP_FACTOR)
    def ram_blow(self,top,*,visible):
        # Apply only to a confirmed native loss. Hidden turns are shorter
        # than the animation and never entitle the ram to extra swings.
        return top/self.blows*(1. if visible else TURN/BLOW_FRAMES)
    def troop_bolt(self,have):
        return max(THIN,have-self.bolt)

def volley_target(park,ram):
    """One battery, one target. Silenced catapults no longer draw fire."""
    catapult=max((row for row in park if row[0]>SILENCED),default=None)
    if catapult:return 'catapult',catapult
    return ('ram',None) if ram else ('troops',None)

STOCK=SiegeProfile(ModelStats(240,225,150),ModelStats(280,100,400),
                   ModelStats(120,245,400),ModelStats(80,100,400),5)
# Ballista leader HP only. Scale both profiles equally so a catapult
# still removes exactly the same amount from the 1000-point crew bar.
STANDARD=SiegeProfile(STOCK.guard,ModelStats(80,100,400),
                      ModelStats(120,500,280),ModelStats(80,100,200*RAM_HP_FACTOR),BLOWS)
# Hulao only. Attack, defence, leader HP. Gate damage is a separate native
# event and therefore needs an explicit number of blows, even for a weaker ram.
HULAO=SiegeProfile(ModelStats(135,250,245),ModelStats(110,100,350),
                   ModelStats(354,375,266),ModelStats(70,86,30*RAM_HP_FACTOR),7)
assert all(BLOW/2<STOCK_GATE*GATE_FACTOR/p.blows<=BLOW for p in (STANDARD,HULAO))

def profile(index):
    return HULAO if index in (201,202) else STANDARD

ENGINES=((336,'catapult'),(339,'ballista'),(337,'ram'),(GUARD,'guard'))
EARLIER={(339,7):(300,1000),(337,8):(100,80,200,30),(339,6):(300,282),(339,8):(240,370,380),
         (337,7):(50,),(369,6):(300,),(369,8):(200,270,213)}

def engine_numbers(g,back=False,index=None):
    """Switch only known fields. The model table survives returning to the menu."""
    if not u32(g,MODELS_READY)&1:return []
    done=[]
    target=STOCK if back else profile(index)
    for row,name in ENGINES:
        addr=MODELS+MODEL*row+24
        raw=g.read(addr,12)
        if len(raw)!=12:continue
        for i,(old,new) in enumerate(zip(ints(raw),getattr(target,name))):
            if old==new:continue
            if old not in EARLIER.get((row,6+i),()) and not any(old==getattr(p,name)[i] for p in (STOCK,STANDARD,HULAO)):continue
            at=addr+4*i
            if static(g,at,4) and put(g,at,pack(old),pack(new)):
                field=('attack','defence','health')[i]
                done.append(f'{name.title()} {field} {old} to {new}')
    return done

# A ballista crew is twelve strong and is known to fit on a wall walk, so the
# guard squad borrows its spacing and its soldier models, which every gate
# map has loaded. Kind 28 appears in no stock deployment or siege row. The
# six added places lie between the crew's own, clear of the engine.
def spacing(x,z):return tuple(x)+(0,)*(29-len(x))+tuple(z)+(0,)*(29-len(z))
CREW_X,CREW_Z=(-2,2,-2,2,-3,-3,3,3,-4,4,0),(-3,1,1,-2,-2,-1,1,-1,1,1,1)
MORE_X,MORE_Z=(-2,2,-1,1,-4,4),(-1,-1,1,1,-1,-1)
CREW_SPACING=spacing(CREW_X,CREW_Z)
WALL_SPACING=spacing(CREW_X+MORE_X,CREW_Z+MORE_Z)
CREW_MEN=(467,355,358,358,355,355,358,360,358,360,358,358)
CREW_SIZE,CREW_CAPTAINS=18,1
# The second number of a squad kind is the strength its soldiers share: the
# game divides it among all but the leader, and out of sight a squad's loss
# in a fight falls as it rises. An engine crew has 1000, 91 a man, a line
# squad of twenty 9000, 474 a man. Crew and guards get about a line
# soldier's share, so a stone or a rush no longer clears a ballista at once.
CREW_GRADE=12000
WALL_GRADE=14000
STOCK_CREW=pack(12,1000,65536,10,60,0,0,0,*CREW_SPACING,*CREW_MEN,*(0,)*18)
def crew(grade):
    return pack(CREW_SIZE,grade,65536,10,60,0,0,0,*WALL_SPACING,*CREW_MEN,*(GUARD,)*CREW_CAPTAINS,355,358,355,358,355,*(0,)*12)
def squad(grade):
    return pack(WALL_SIZE,grade,0,100,10,12,0,0,*WALL_SPACING,467,*(GUARD,)*(WALL_CAPTAINS-1),*(355,358)*8,*(0,)*12)
WALL_CREW=crew(CREW_GRADE)
STOCK_SQUAD=pack(9,9000,0,100,10,12,0,0,0,-2,2,-2,-2,2,2,0,*(0,)*21,
                 -2,2,0,0,-2,2,-2,2,*(0,)*21,467,*(353,)*8,*(0,)*21)
WALL_SQUAD=squad(WALL_GRADE)
# The guard squads and the crew of earlier builds, which a game left at its menu may still hold.
OLD_SQUAD=pack(12,9000,0,100,10,12,0,0,*CREW_SPACING,467,*(GUARD,)*3,*(355,)*5,*(358,)*3,*(0,)*18)
STOCK_ROW=pack(380,*(-1,)*5,*(0,)*6,*(GUARD,0)*7,*(-1,)*6,2)
WALL_ROW=pack(380,*(-1,)*5,*(0,)*6,GUARD,WALL_KIND,*(-1,)*18,2)
# Address, what may be replaced, what is written. The squads come first.
PARTS=((KINDS+KIND*WALL_KIND,(STOCK_SQUAD,OLD_SQUAD,squad(9000)),WALL_SQUAD),
       (KINDS+KIND*CREW_KIND,(STOCK_CREW,crew(4000),crew(6000)),WALL_CREW),
       (ROWS+ROW*CAPTAINS,(STOCK_ROW,),WALL_ROW))
def digest(b):return hashlib.sha256(b).hexdigest()
assert digest(STOCK_CREW)=='71fa8dc1af71c1a71d3c976b25cf353b6e095da29ff1fba04ef20b6d95fdbe77'
assert digest(STOCK_SQUAD)=='337f458c91ab954da1bdcb3960e7c2a144dd09308cf64c39ddd040ade1c9b6be'
assert digest(STOCK_ROW)=='dd38c5cd5ad109e759926d08e9e394cd45b75e28304656f889f9dc2222ea0d9c'
assert len(WALL_SQUAD)==KIND==len(WALL_CREW)==len(OLD_SQUAD) and len(WALL_ROW)==ROW
assert WALL_SIZE==1+len(CREW_X+MORE_X)==CREW_SIZE and len(set(zip(CREW_X+MORE_X,CREW_Z+MORE_Z)))==WALL_SIZE-1

def u32(g,addr):
    raw=g.read(addr,4)
    return struct.unpack('<I',raw)[0] if len(raw)==4 else 0

def region(g,addr,n,kinds,protection):
    r=Region()
    return bool(query(g.h,addr,ct.byref(r),ct.sizeof(r)) and r.state==0x1000 and r.type in kinds
                and r.protect in protection and addr+n<=(r.base or 0)+r.length)
def private(g,addr,n):return region(g,addr,n,(0x20000,),(4,))
def static(g,addr,n):return region(g,addr,n,(0x1000000,),(4,8))

def put(g,addr,old,new):
    """Replace only the bytes that were just read."""
    if len(old)!=len(new) or g.read(addr,len(old))!=old:return False
    if old==new:return True
    n=Z()
    return bool(writebytes(g.h,addr,new,len(new),ct.byref(n)) and n.value==len(new)
                and g.read(addr,len(new))==new)

def fixed(g,addr,old,new):
    """Replace a number in the game's read-only data, only where the stock one was just read.

    True once it holds the new value, False when it holds anything else, None when it cannot be read."""
    have=g.read(addr,len(old))
    if len(have)!=len(old):return None
    if have==new:return True
    if have!=old or not region(g,addr,len(old),(0x1000000,),(2,4,8)):return False
    before=w.DWORD()
    if not protect(g.h,addr,len(old),4,ct.byref(before)):return False
    done=put(g,addr,old,new)
    protect(g.h,addr,len(old),before.value,ct.byref(w.DWORD()))
    return done

def wall_walk(gate,cell,reach=WALK):
    """Squares of the wall walk beside one gate, nearest the door first, and the regions they lie in.

    The squares that hold a ballista and the guard captains' own post are left out."""
    spot=wall_post(gate,cell)
    if not spot:return [],set()
    door=struct.unpack_from('<3f',gate,0)
    door=(door[0]/1000,door[2]/1000)
    post=(int(spot[0]//1000),int(spot[1]//1000))
    # The walk runs on from every raised ballista, on both sides of the gatehouse.
    edge=[post]
    for n in range(min(4,word(gate,0xa04))):
        x,y,z=struct.unpack_from('<3f',gate,0xc0+0x20*n)
        q=(int(x//1000),int(z//1000))
        if gate[0xc0+0x20*n+0x18] and abs(y-spot[4])<1 and q not in edge and len(cell(*q))==2 and cell(*q)[0]==0x80 and 0<cell(*q)[1]<128:
            edge.append(q)
    seen,out,nodes=set(edge),[],{cell(*q)[1] for q in edge}
    while edge:
        cx,cz=edge.pop(0)
        for i,j in ((1,0),(-1,0),(0,1),(0,-1)):
            q=(cx+i,cz+j)
            if (q in seen or not (0<q[0]<95 and 0<q[1]<95) or cell(*q)!=cell(cx,cz)
                    or math.dist((q[0]+.5,q[1]+.5),door)>reach):continue
            seen.add(q)
            edge.append(q)
            out.append(q)
    out.sort(key=lambda q:math.dist((q[0]+.5,q[1]+.5),door))
    return out,nodes

def drops(sc):
    """One-way ways down in a stage's path map, from its terrain file: {region: [(way, lower region)]}."""
    ways=list(struct.iter_unpack('<3B',split(read_record(177+sc.area))[1]))
    out={}
    for n in range(128):
        for slot in range(8):
            dest,there,back=ways[8*n+slot]
            # Open downward only, and the same pair seen from below is closed upward.
            if dest<128 and (there,back)==(2,0) and any(ways[8*dest+s]==(n,0,2) for s in range(8)):
                out.setdefault(n,[]).append((slot,dest))
    return out

def unit(g,p,n):
    """The record of one live unit, else None."""
    if n>=80:return None
    r=g.read(p+0x2a0+0xf8*n,0xf8)
    return r if len(r)==0xf8 and word(r,0x40)<3 else None

def machine_detail(flags,kind):
    """Construction, ram, catapult or ballista duty. Builders can look like ordinary infantry."""
    return bool(flags & 0x00f00000) or kind in (21,22,23,24)

def gate_details(gate):
    """The four engine assignments, excluding the separate assault and guard captains."""
    if len(gate)<GATE_DATA+40 or word(gate,GATE_DATA+36) not in (1,2):return set()
    return {i for i in struct.unpack_from('<4I',gate,GATE_DATA+12) if 2<=i<80}

def builder_ground(gate,area,nodes,grid):
    """SM5 creates builders beside the first attacker in the trigger rectangle.

    Keep the largest wall-free rectangle containing the ram pad. Walls
    can bend around the approach, even along a whole side of the field.
    """
    if not nodes or not gate[0x38] or len(grid)!=96*96:return area
    x0,z0,x1,z1=area
    if not (0<=x0<x1<=96000 and 0<=z0<z1<=96000):return area
    door=struct.unpack_from('<3f',gate,0)[::2]
    ram=struct.unpack_from('<3f',gate,0x20)[::2]
    if not all(0<t<96000 for t in (*door,*ram)):return area
    if math.dist(door,ram)<500 or not (x0<=ram[0]<x1 and z0<=ram[1]<z1):return area
    rx,rz=(int(v//1000) for v in ram)
    rows={}
    for z in range(z0//1000,(z1+999)//1000):
        left,right=x0,x1
        for x in range(x0//1000,(x1+999)//1000):
            if grid[z*96+x] not in nodes:continue
            if x<rx:left=(x+1)*1000
            else:right=min(right,x*1000)
        rows[z]=left,right
    best,score=area,0
    for top in range(rz,z0//1000-1,-1):
        left,right=x0,x1
        for row in range(top,(z1+999)//1000):
            left,right=max(left,rows[row][0]),min(right,rows[row][1])
            if not left<=ram[0]<right:break
            if row<rz:continue
            start,end=max(z0,top*1000),min(z1,(row+1)*1000)
            size=(right-left)*(end-start)
            if size>score:best,score=(left,start,right,end),size
    return best

def squads(g,p,n,limit=10,r=None):
    """Squads of one unit in its own order, as (number, address, first 96 bytes or None)."""
    r=r or unit(g,p,n)
    if not r:return []
    count=min(word(r,0xf0),limit,10)
    at=word(r,0xe8)
    raw=r[0xd4:0xd4+2*count] if at==p+0x2a0+0xf8*n+0xd4 else g.read(at,2*count)
    if len(raw)!=2*count:return []
    out=[]
    for j in struct.unpack('<%dH'%count,raw):
        addr=p+0x5020+0x268*j
        head=g.read(addr,0x60) if j<300 else b''
        out.append((j,addr,head if len(head)==0x60 and word(head,0x18)==j else None))
    return out

def crews(g,p,gate):
    """Live ballista crews of one gate, counted as the game's own ram rule counts them."""
    return [(j,addr,head) for j,addr,head in squads(g,p,word(gate,0xa38),word(gate,0xa04))
            if head is not None and not head[0x50]&7]

def ram_seen(g,p,gate):
    """True for a ram on screen, False for one the game moves out of sight, None where no ram stands."""
    r=unit(g,p,word(gate,0xa30))
    rows=squads(g,p,word(gate,0xa30),r=r)
    if not r or word(r,0x4c)>=len(rows):return None
    head=rows[word(r,0x4c)][2]
    if head is None or head[0x50]&7 or not head[0x10]&1:return None
    return bool(head[0x14]&1)

def guards(g,p,gate):
    """Live squads of the gate's own captain unit, while that unit is still its guard."""
    n=word(gate,0xa40)
    r=unit(g,p,n)
    # The game gives a fallen guard's number to another unit.
    if not r or word(r,0x48)!=GUARD or word(r,0x40)!=word(gate,0xa24):return []
    return [(j,addr,head) for j,addr,head in squads(g,p,n,r=r)
            if head is not None and not head[0x50]&7 and word(head,0x28)]

def battery(g,p,gate):
    """Live catapult crews of one gate that the game moves out of sight."""
    n=word(gate,0xa34)
    r=unit(g,p,n)
    if not r or word(r,0x40)!=word(gate,0xa28):return []
    return [(j,addr,head) for j,addr,head in squads(g,p,n,r=r)
            if head is not None and not head[0x50]&7 and head[0x10]&1 and not head[0x14]&1]

def battering(g,p,gate):
    """The live ram squad of a gate while out of sight, as (number, address, strength), else None."""
    n=word(gate,0xa30)
    r=unit(g,p,n)
    rows=squads(g,p,n,r=r)
    if not r or word(r,0x40)!=word(gate,0xa28) or word(r,0x4c)>=len(rows):return None
    j,addr,head=rows[word(r,0x4c)]
    if head is None or head[0x50]&7 or not head[0x10]&1 or head[0x14]&1:return None
    return j,addr,word(head,0x38)

def engines(g,a,k,p=None,gate=None):
    """Catapults of gate k that stand built and manned, less those whose crew is shot down to nothing."""
    m=g.read(a+MANAGERS+MANAGER*k+CATAPULT,4*CREW)
    up=sum(len(m)==4*CREW and tuple(m[CREW*n+0x18:CREW*n+0x1a])==(2,k) and m[CREW*n+0x1b]&3==3 for n in range(4))
    if p is None or not up:return up
    return max(0,up-sum(word(head,0x38)<=SILENCED for _,_,head in battery(g,p,gate)))

def actors(g,p,wanted):
    """The figures in sight of the given squads, as (health address, squad, member, most, health, bar)."""
    rows,base=g.read(p+ACTORS,ACTOR*slots_tc.COUNT),u32(g,BODIES)
    if len(rows)!=ACTOR*slots_tc.COUNT or not base or not wanted:return []
    out=[]
    for slot in range(1,slots_tc.COUNT):
        index,_,j,m=struct.unpack_from('<4I',rows,ACTOR*slot+12)
        if index!=slot or j not in wanted or m>=30 or rows[ACTOR*slot+40]&1:continue
        addr=base+slots_tc.FIRST+BODY*slot
        body=g.read(addr,268)
        if len(body)!=268 or word(body,0)!=BODY_KIND:continue
        most,health,bar=struct.unpack_from('<3f',body,256)
        if 0<health<=most<=1e6 and 0<=bar<=most*1.1:out.append((addr,j,m,most,health,bar))
    return out

def ladder_feet(gate,cell,walls):
    """The ground square at the foot of each ladder place of a gate, as {ladder: (x, z)}.

    A ladder's place is its top, on the wall walk. Its foot lies outward, on the side of the
    door where the ram stands, on the first square that is ground and no wall walk of any gate."""
    door,ram=struct.unpack_from('<3f',gate,0),struct.unpack_from('<3f',gate,0x20)
    ox,oz=ram[0]-door[0],ram[2]-door[2]
    if not gate[0x18] or not gate[0x38] or not (math.isfinite(ox) and math.isfinite(oz)) or max(abs(ox),abs(oz))<500:return {}
    dx,dz=((1 if ox>0 else -1),0) if abs(ox)>abs(oz) else (0,(1 if oz>0 else -1))
    out={}
    for n in range(min(LADDERS,word(gate,0xa0c))):
        o=0x280+0x20*n
        x,_,z=struct.unpack_from('<3f',gate,o)
        if not gate[o+0x18] or not (1000<=x<95000 and 1000<=z<95000):continue
        for step in range(1,4):
            q=(int(x//1000)+dx*step,int(z//1000)+dz*step)
            if not (0<q[0]<95 and 0<q[1]<95):break
            here=cell(*q)
            if len(here)==2 and here[0]==0x80 and 0<here[1]<128 and here[1] not in walls:
                out[n]=q
                break
    return out

def ladders(g,a,k):
    """Ladders of gate k that stand against its wall."""
    m=g.read(a+MANAGERS+MANAGER*k,LADDER*LADDERS)
    return sum(len(m)==LADDER*LADDERS and tuple(m[LADDER*n+0x18:LADDER*n+0x1a])==(5,k) and m[LADDER*n+0x1b]&3==3
               for n in range(LADDERS))

def watched(g,p,st,gate):
    """True while a player stands on a gate's ground, or where that cannot be told."""
    state=g.read(st,0x1f4)
    if len(state)!=0x1f4:return True
    x0,z0,x1,z1=struct.unpack_from('<4i',gate,0xa10)
    for n in range(min(word(state,0x1f0),2)):
        at=g.read(p+0x2b8+0xf8*word(state,0x98+0xf8*n),12)
        if len(at)!=12:return True
        x,_,z=struct.unpack('<3f',at)
        if not (math.isfinite(x) and math.isfinite(z)) or (x0<=int(x)<x1 and z0<=int(z)<z1):return True
    return False

def wear(g,p,a,st,gates,k):
    """What the game takes from one ballista crew of gate k at its unseen turn, by its own sum.

    Nothing while the gate is not under attack, a player stands on its ground, or no enemy
    officer is sent against it."""
    gate=gates[k*GATE_SIZE:(k+1)*GATE_SIZE]
    side,attacker=struct.unpack_from('<2I',gate,0xa24)
    state,orders=g.read(st,0x1f4),g.read(a,36*0x90)
    if side>=3 or word(gate,0xa44)!=2 or len(state)!=0x1f4 or len(orders)!=36*0x90:return 0
    x0,z0,x1,z1=struct.unpack_from('<4i',gate,0xa10)
    for n in range(min(word(state,0x1f0),2)):
        at=g.read(p+0x2b8+0xf8*word(state,0x98+0xf8*n),12)
        if len(at)!=12:return 0
        x,_,z=struct.unpack('<3f',at)
        if not (math.isfinite(x) and math.isfinite(z)) or (x0<=int(x)<x1 and z0<=int(z)<z1):return 0
    sent=0
    for n in range(36):
        o=0x90*n
        who=word(orders,o+0x58)
        if (orders[o+0x78]&1 and orders[o+0x88]==k and who<80 and who not in (word(state,0x98),word(state,0x190))
                and u32(g,p+0x2a0+0xf8*who+0x40)==attacker):sent+=1
    led=attacker in (word(state,0x94),word(state,0x18c))
    rush=any(o!=k and word(gates,o*GATE_SIZE+0xa24)<3 and word(gates,o*GATE_SIZE+0xa44)==3 for o in range(3))
    return int(WEAR*min(sent,2)*(1. if led else 2.)*(4. if rush else 1.))

def templates(g):
    """True once the captain row and both squads are in place, None before the game built its table."""
    if not u32(g,READY)&1:return None
    have=[g.read(addr,len(new)) for addr,_,new in PARTS]
    if all(h==new for h,(_,_,new) in zip(have,PARTS)):return True
    if any(h!=new and h not in old or not static(g,addr,len(new)) for h,(addr,old,new) in zip(have,PARTS)):return False
    # The squads first. The row never names a template that is not ready.
    return all(put(g,addr,h,new) for h,(addr,_,new) in zip(have,PARTS))

def stock(g):
    """Put back the three rows. The captain row first, so it never names our squad after the squad is gone."""
    done=True
    for addr,old,new in reversed(PARTS):
        if g.read(addr,len(new))==new:done=static(g,addr,len(new)) and put(g,addr,new,old[0]) and done
    return done

def wall_post(gate,cell):
    """A step along the wall from the ballista nearest the gate, on the same wall walk.

    Returns x, z, facing, region and height, or None when the gate has no raised
    ballista. The point keeps the ballista's own distance from the parapet.
    """
    dx,dy,dz=struct.unpack_from('<3f',gate,0)
    best=None
    for n in range(min(4,word(gate,0xa04))):
        o=0xc0+0x20*n
        x,y,z,_,yaw=struct.unpack_from('<5f',gate,o)
        if (not gate[o+0x18] or not (1000<=x<95000 and 1000<=z<95000) or y-dy<500
                or not math.isfinite(yaw)):continue
        gap=math.hypot(x-dx,z-dz)
        if best is None or gap<best[0]:best=(gap,x,z,yaw,y)
    if not best:return None
    _,x,z,yaw,top=best
    cx,cz=int(x//1000),int(z//1000)
    here=cell(cx,cz)
    if len(here)!=2 or here[0]!=0x80 or not 0<here[1]<128:return None
    node=here[1]
    walk=bytes((0x80,node))
    # Squares that hold a ballista and its crew.
    taken={(int(bx//1000),int(bz//1000)) for bx,_,bz in
           (struct.unpack_from('<3f',gate,0xc0+0x20*n) for n in range(min(4,word(gate,0xa04))) if gate[0xc0+0x20*n+0x18])}
    # The ballista faces outward, so the wall runs across its facing. The
    # two-layer square over the gate passage is never used.
    along=((0,1),(0,-1)) if abs(math.sin(yaw))>=abs(math.cos(yaw)) else ((1,0),(-1,0))
    def free(steps):
        return [(math.hypot(x+1000*i-dx,z+1000*j-dz),i,j) for i,j in steps
                if 0<cx+i<95 and 0<cz+j<95 and (cx+i,cz+j) not in taken and cell(cx+i,cz+j)==walk]
    # Where two ballistae stand side by side on their own platforms, the walk runs behind them.
    beside=free(along) or free([s for s in ((0,1),(0,-1),(1,0),(-1,0)) if s not in along])
    if beside:
        _,i,j=min(beside)
        x,z=x+1000*i,z+1000*j
    return x,z,yaw,node,top

class GateContact(NamedTuple):
    climbers:int
    scaled:bool
    targets:frozenset

class Siege:
    def __init__(self):
        self.table=None
        self.battle=None
        self.frame=0
        self.posted=set()
        self.notes=set()
        self.error=None
        self.due=0.
        self.numbers={}
        self.seen={}
        self.crew={}
        self.turn={}
        self.steps={}
        self.grounds=set()
        self.entry_zones={}
        self.falls=None
        self.rams={}
        self.walks={}
        self.resting={}
        self.feet={}
        self.tick={}
        self.lent={}
        self.engine={}                    # catapults in sight: the strength the rules count for each
        self.known={}                     # and the last strength each had out of sight
        self.debt={}                      # stones owed by a crew in sight, taken from its figures
        self.health={}                    # figures in sight: the health the rules left each with
    def note(self,key,text):
        if key not in self.notes:
            self.notes.add(key)
            log(text)
    def poll(self,g):
        now=time.monotonic()
        if now<self.due:return
        self.due=now+.1
        if (HERE/'siege.off').is_file():
            if self.table is not False and stock(g):
                if self.table:log('Siege rules off, stock gate captains for the next stage')
                self.table=False
            # Put back only recognized values from this mod.
            if engine_numbers(g,True):log('Siege rules off, engines at their stock numbers')
            back=[fixed(g,addr,new,old) for addr,old,new,_,_ in NUMBERS if g.read(addr,len(new))==new]
            back+=[fixed(g,addr,ours,theirs) for addr,ours,theirs,_ in RETIRED if g.read(addr,len(ours))==ours]
            if any(back):log('Siege rules off, rams strike at their stock strength')
            self.numbers.clear()
            # The ways down from the wall walks of the battle in progress.
            if any([put(g,addr,new,old) for addr,(old,new) in self.steps.items()]):log('Siege rules off, wall walks open again')
            self.steps.clear()
            if self.battle and g.read(0x75d490,4)==pack(self.battle[0]):
                for addr,(full,field) in self.entry_zones.items():
                    if private(g,addr,16):put(g,addr,field,full)
            self.entry_zones.clear()
            self.grounds.clear()
            return
        try:self.step(g)
        except (ValueError,IndexError,struct.error) as e:
            if self.error!=str(e):log('Siege pending '+str(e))
            self.error=str(e)
    def step(self,g):
        state=templates(g)
        if state!=self.table and state is not None:
            log('Gate captains: one wall squad of %d with %d captains, and %d captain with %d more soldiers in every ballista crew'
                %(WALL_SIZE,WALL_CAPTAINS,CREW_CAPTAINS,CREW_SIZE-12-CREW_CAPTAINS) if state
                else 'Gate captain table differs from stock, left unchanged')
        self.table=state
        # The stage record is identifiable before the actor pool is ready.
        # Waiting for frame one can leave already spawned guards at menu stats.
        raw=g.read(0x75d490,12)
        p,st,a=struct.unpack('<3I',raw) if len(raw)==12 else (0,0,0)
        sc=identify(g,p+slots_tc.STAGE) if p>=0x1000000 and a==p-slots_tc.BEFORE and st==STATE else None
        for text in engine_numbers(g,index=sc.index if sc else None):
            log(text+', for the stages loaded from now on')
        for addr,old,new,done,name in NUMBERS:
            slow=fixed(g,addr,old,new)
            if slow is None:continue
            if slow!=self.numbers.get(addr):log(done if slow else name+' differs from stock, left unchanged')
            self.numbers[addr]=slow
        for addr,ours,theirs,text in RETIRED:
            if g.read(addr,len(ours))==ours and fixed(g,addr,ours,theirs):log(text)
        if not sc or not gate_count(sc) or g.read(p+0x35190,4)!=pack(slots_tc.COUNT):return
        frame=u32(g,0x768110)
        if self.battle!=(p,sc.index) or frame<self.frame:
            self.posted.clear()
            self.notes.clear()
            self.seen.clear()
            self.crew.clear()
            self.turn.clear()
            self.steps.clear()
            self.grounds.clear()
            self.entry_zones.clear()
            self.falls=None
            self.rams.clear()
            self.walks.clear()
            self.resting.clear()
            self.feet.clear()
            self.tick.clear()
            self.lent.clear()
            for kept in (self.engine,self.known,self.debt,self.health):kept.clear()
        self.battle,self.frame=(p,sc.index),frame
        if frame:self.due+=.4
        gates=g.read(p+GATES,3*GATE_SIZE)
        if len(gates)!=3*GATE_SIZE:return
        for k in range(3):
            b=gates[k*GATE_SIZE:(k+1)*GATE_SIZE]
            key,side=struct.unpack_from('<2I',b,GATE_DATA)
            if key!=k or side>2:continue
            self.catapults(g,a,sc,k)
            self.wall(g,sc,p,k,b,gates)
            self.strength(g,sc,p,k,b,frame)
            if frame:
                contact=self.crews(g,sc,p,a,st,gates,k)
                self.sight(g,sc,p,st,b,k,contact)
            if frame or k in self.posted:continue
            try:
                self.post(g,raw,sc,k,b)
                self.error=None
            except (ValueError,IndexError,struct.error) as e:
                # One gate that is not ready never holds up the others.
                self.note(('pending',k,str(e)),f'Siege pending gate {k} '+str(e))
    def catapults(self,g,a,sc,k):
        base=a+MANAGERS+MANAGER*k
        m=g.read(base,MANAGER)
        if len(m)!=MANAGER or m[0x66c]!=k or not m[0x66e]&1:return
        closed=[]
        for n in range(MAX_CATAPULTS,4):
            c=m[CATAPULT+CREW*n:CATAPULT+CREW*(n+1)]
            # Enabled, idle and unmanned. A slot under construction is never touched.
            if c[:24]!=IDLE or tuple(c[0x18:0x1d])!=(2,k,n,1,0):continue
            addr=base+CATAPULT+CREW*n+0x1b
            if private(g,addr,1) and put(g,addr,b'\1',b'\0'):closed.append(n+1)
        if closed:log(f'Siege {sc.index} gate {k} catapult slots {closed} closed, limit {MAX_CATAPULTS}')
    def climbers(self,g,p,a,gate,k):
        return self.contacts(g,p,a,gate,k,()).climbers
    def contacts(self,g,p,a,gate,k,rows):
        """Resolve each crew's incoming attacks from the current squad AI records.

        A gate order names the parent unit of all four crews. Only the squad
        target in the battle AI identifies the individual ballista in combat.
        Retain the old gate-wide counts for the separate guard formation.
        """
        walk=self.walks.get(k,set())
        raw,units=g.read(p+0x5020,300*0x268),g.read(p+0x2a0,80*0xf8)
        if len(raw)!=300*0x268 or len(units)!=80*0xf8:return GateContact(0,False,frozenset())
        if walk and not self.feet.get(k):
            self.feet[k]=ladder_feet(gate,lambda x,z:g.read(p+0x57cd8+6*(96*x+z),2),set().union(*self.walks.values()))
        m=g.read(a+MANAGERS+MANAGER*k,LADDER*LADDERS) if walk else b''
        raised={n for n in range(LADDERS) if len(m)==LADDER*LADDERS
                and tuple(m[LADDER*n+0x18:LADDER*n+0x1a])==(5,k) and m[LADDER*n+0x1b]&3==3}
        up=[(x+.5,z+.5) for n,(x,z) in self.feet.get(k,{}).items() if n in raised]
        attacker=word(gate,0xa28)
        # Under an order at the men on this wall the game sends an officer's own squad up a ladder
        # while the wall is in sight. Out of sight such a unit on the gate's ground counts the same,
        # once a ladder stands.
        orders=g.read(a,80*0x90) if raised else b''
        aims={word(gate,0xa38),word(gate,0xa40)}-{80}
        sent={who for who in range(80 if len(orders)==80*0x90 else 0)
              if aims&set(struct.unpack_from('<2I',orders,0x90*who+0x60))}
        x0,z0,x1,z1=struct.unpack_from('<4i',gate,0xa10)
        # Same target pointer, active bit and range convention as Field.collect.
        ai=a+0x2d00
        machines={ai+176*j:(j,head) for j,_,head in rows
                  if head[0x10]&1 and word(head,0x44)==word(gate,0xa38)}
        links=g.read(ai,300*176) if machines else b''
        found,targets=set(),set()
        scaled=False
        details=gate_details(gate)
        ranges={}
        for j in range(300):
            o=0x268*j
            who=word(raw,o+0x44)
            if (word(raw,o+0x18)!=j or raw[o+0x50]&7 or not word(raw,o+0x10) or who>=80
                    or word(units,0xf8*who+0x40)!=attacker):continue
            if who in details or machine_detail(word(units,0xf8*who+0x5c),word(raw,o+0x2c)):continue
            on_wall=word(raw,o+0x48) in walk
            if on_wall:scaled=True
            x,y,z=struct.unpack_from('<3f',raw,o)
            if walk:
                if not on_wall:
                    if word(raw,o+0x14) or not raised:continue
                    if not (who in sent and x0<=x<x1 and z0<=z<z1
                            or any(math.dist((x/1000,z/1000),q)<=CLIMB for q in up)):continue
                found.add(who)
            # Check every squad, including several belonging to one officer.
            # One squad's climb cannot qualify another squad's target.
            b=176*j
            if (len(links)!=300*176 or word(links,b+120)!=j or not word(links,b+152)&1
                    or word(links,b+124)!=a+0x90*who or word(units,0xf8*who+0x38)!=who
                    or not 0<word(raw,o+0x28)<=word(raw,o+0x24)<=30
                    or attacker>=3 or attacker==word(gate,0xa24) or units[0xf8*who+0x5c]&3
                    or word(raw,o+0x30) in (336,337,339)):continue
            target=machines.get(word(links,b+136))
            if not target:continue
            dest,head=target
            if word(links,176*dest+120)!=dest or (walk and not on_wall and word(head,0x14)):continue
            tx,ty,tz=struct.unpack_from('<3f',head)
            kind=word(raw,o+0x2c)
            if (kind>=29 or not (0<x<96000 and 0<z<96000 and 0<tx<96000 and 0<tz<96000
                    and -20000<y<40000 and -20000<ty<40000)):continue
            if kind not in ranges:
                data=g.read(KINDS+kind*KIND+16,4)
                ranges[kind]=min(6000,max(1000,100*word(data,0))) if len(data)==4 else 0
            reach=ranges[kind]
            if reach and (x-tx)**2+(z-tz)**2<=reach**2:targets.add(dest)
        return GateContact(len(found),scaled,frozenset(targets))
    def wall(self,g,sc,p,k,gate,gates):
        """Close the drops from a gate's wall walk, and count the walk and the ladders as the gate's ground."""
        if not any(struct.unpack_from('<4I',gate,0xa00)):return
        def cell(x,z):return g.read(p+0x57cd8+6*(96*x+z),2)
        walk,nodes=wall_walk(gate,cell)
        if not nodes:return
        self.walks[k]=nodes
        if self.falls is None:self.falls=drops(sc)
        shut=[]
        for n in sorted(nodes):
            for slot,dest in self.falls.get(n,()):
                addr=p+REGIONS+REGION*n+WAYS+3*slot
                old,new=bytes((dest,2,0)),bytes((dest,0,0))
                if g.read(addr,3)==old and private(g,addr,3) and put(g,addr,old,new):
                    self.steps[addr]=(old,new)
                    shut.append((n,dest))
        if shut:
            self.note(('steps',k,tuple(shut)),f'Wall walk {sc.index} gate {k}: no way down but the stairs, drops closed '
                      +', '.join(f'{n} to {dest}' for n,dest in shut))
        at=p+GATES+k*GATE_SIZE+0xa10
        old=gate[0xa10:0xa20]
        if k in self.grounds:
            if at in self.entry_zones:self.ground_phase(g,at,gate,old)
            return
        if not any(old):return
        x0,z0,x1,z1=struct.unpack('<4i',old)
        spots=list(walk)
        for off,count in ((0xc0,min(4,word(gate,0xa04))),(0x280,min(20,word(gate,0xa0c)))):
            for n in range(count):
                x,_,z=struct.unpack_from('<3f',gate,off+0x20*n)
                if gate[off+0x20*n+0x18] and 0<x<96000 and 0<z<96000:spots.append((int(x//1000),int(z//1000)))
        wide=[min([x0]+[1000*q[0] for q in spots]),min([z0]+[1000*q[1] for q in spots]),
              max([x1]+[1000*q[0]+1000 for q in spots]),max([z1]+[1000*q[1]+1000 for q in spots])]
        others=[struct.unpack_from('<4i',gates,o*GATE_SIZE+0xa10) for o in range(3)
                if o!=k and word(gates,o*GATE_SIZE+0xa24)<3 and any(struct.unpack_from('<4I',gates,o*GATE_SIZE+0xa00))]
        new=[x0,z0,x1,z1]
        for side in range(4):
            # One side at a time, and only as far as the ground of another gate.
            trial=list(new)
            trial[side]=wide[side]
            for b in others:
                if trial[0]<b[2] and b[0]<trial[2] and trial[1]<b[3] and b[1]<trial[3]:
                    trial[side]=max(trial[side],b[side+2]) if side<2 else min(trial[side],b[side-2])
            if trial[side]<new[side] if side<2 else trial[side]>new[side]:new=trial
        if x0>=x1 or z0>=z1:return
        full=struct.pack('<4i',*new)
        field=struct.pack('<4i',*builder_ground(gate,tuple(new),nodes,sc.grid))
        want=field if word(gate,0xa44)==0 else full
        if want!=old and (not private(g,at,16) or g.read(at+16,40)!=gate[GATE_DATA:GATE_DATA+40]
                          or not put(g,at,old,want)):return
        if full!=old:
            log(f'Siege {sc.index} gate {k} ground {x0//1000},{z0//1000}-{x1//1000},{z1//1000} widened to '
                f'{new[0]//1000},{new[1]//1000}-{new[2]//1000},{new[3]//1000} for its wall walk and ladders')
        if not gate[0x38]:return
        self.grounds.add(k)
        if full!=field:
            self.entry_zones[at]=(full,field)
    def ground_phase(self,g,at,gate,old):
        full,field=self.entry_zones[at]
        # The engine needs the broader area once the assault is active,
        # including when every combatant has made it onto the rampart.
        phase=word(gate,0xa44)
        want=field if phase==0 else full
        if (old in (full,field) and old!=want and private(g,at,16)
                and g.read(at+16,40)==gate[GATE_DATA:GATE_DATA+40]):
            put(g,at,old,want)
    def crews(self,g,sc,p,a,st,gates,k):
        """Refund native wear first, then check each remaining loss independently."""
        gate=gates[k*GATE_SIZE:(k+1)*GATE_SIZE]
        clock=u32(g,a+CLOCK)
        self.resting.pop(k,None)
        self.tick.pop(k,None)
        rows=crews(g,p,gate)
        men=rows+[row for row in guards(g,p,gate) if row[0] not in {j for j,_,_ in rows}]
        now={j:word(head,0x38) for j,_,head in men}
        before,last,was=self.crew.get(k,{}),self.turn.get(k),self.rams.get(k)
        self.crew[k],self.turn[k],self.rams[k]=now,clock,battering(g,p,gate)
        if last is None or clock<last or not before:return
        turns=(clock-k)//TURN-(last-k)//TURN
        self.tick[k]=min(max(turns,0),4)
        lost=wear(g,p,a,st,gates,k) if turns>0 else 0
        drop={j:before[j]-now[j] for j in now if before.get(j,0)>now[j]}
        give={}
        for _ in range(min(turns,4) if lost>0 else 0):
            # The game's own loss by the clock is always given back. It only ever picks a crew out of sight.
            hit=[(drop[j],j) for j,_,head in rows if drop.get(j,0)>=lost and head[0x10]&1 and not head[0x14]&1]
            if not hit:break
            _,j=next((h for h in hit if h[0]==lost),max(hit))
            give[j]=give.get(j,0)+lost
            drop[j]-=lost
            self.note(('wear',k,lost),f'Siege {sc.index} gate {k} ballista crews keep their strength, {lost} a turn given back')
        contact=None
        if any(drop.values()):
            contact=self.contacts(g,p,a,gate,k,rows)
            walk=self.walks.get(k,set())
            ours={j for j,_,_ in rows}
            for j,_,head in men:
                if not drop.get(j,0) or not head[0x10]&1:continue
                # Even a rendered machine may have no readable leader actor.
                # Check its strength mirror as well as its figures in sight().
                if j in ours:
                    if j in contact.targets:continue
                elif contact.climbers or word(head,0x48) not in walk or word(head,0x14):continue
                give[j]=give.get(j,0)+drop[j]
                self.note(('below',k),f'Siege {sc.index} gate {k} refunded damage without eligible contact')
        for j,addr,_ in men:
            new=min(now[j]+give.get(j,0),CREW_TOP)
            if new>now[j] and private(g,addr+0x38,4) and put(g,addr+0x38,pack(now[j]),pack(new)):now[j]=new
        if turns>0 and rows and not self.near(g,p,a,gate,k):
            # Nobody is coming for this gate: the crews recover a little, in sight and out of it.
            self.resting[k]=True
            for j,addr,head in rows:
                new=min(now[j]+REST*min(turns,4),CREW_TOP)
                if (new>now[j] and head[0x10]&1 and not word(head,0x14) and private(g,addr+0x38,4)
                        and put(g,addr+0x38,pack(now[j]),pack(new))):
                    now[j]=new
                    self.note(('rest',k),f'Siege {sc.index} gate {k} no attackers near, its ballista crews recover {REST} a turn')
        if turns>0:
            # The turn is over: the loans come back.
            for j,amount in self.lent.pop(k,{}).items():
                addr=next((addr for i,addr,_ in rows if i==j),None)
                if addr and private(g,addr+0x38,4) and put(g,addr+0x38,pack(now[j]),pack(max(1,now[j]-amount))):now[j]=max(1,now[j]-amount)
        if TURN-(clock-k)%TURN<=LEND and k not in self.lent:
            due=wear(g,p,a,st,gates,k)
            loans={}
            for j,addr,head in rows:
                if (0<now[j]<=due<CREW_TOP and head[0x10]&1 and not head[0x14]&1 and private(g,addr+0x38,4)
                        and put(g,addr+0x38,pack(now[j]),pack(due+1))):
                    loans[j],now[j]=due+1-now[j],due+1
            if loans:self.lent[k]=loans
        for j in set(before)-set(now):
            if 0<before[j]<=lost*turns:
                log(f'Siege {sc.index} gate {k} ballista crew {j} fell to the unseen turn at {before[j]}')
        park=self.machines(g,p,gate,k)
        if turns>0:
            # The catapults throw first, then the ballistae answer. In sight or out of it, the same sums.
            throwing=min(engines(g,a,k),sum(row[0]>SILENCED for row in park))
            hit=[(now[j],j,addr,bool(head[0x14]&1)) for j,addr,head in rows if now[j]>1 and head[0x10]&1]
            if throwing and hit:
                have,j,addr,shown=max(hit)
                stone=profile(sc.index).stone
                amount=stone*throwing*min(turns,4)
                if shown:self.debt[j]=self.debt.get(j,0)+amount       # taken from its figures at this look
                elif private(g,addr+0x38,4) and put(g,addr+0x38,pack(have),pack(max(1,have-amount))):now[j]=max(1,have-amount)
                self.note(('stone',k,throwing),f'Siege {sc.index} gate {k} {throwing} catapult{"s"*(throwing>1)} take{"s"*(throwing==1)} '
                          f'{stone*throwing} a turn from a ballista crew')
            if rows:self.aim(g,sc,p,a,st,gate,k,was,park)
        return contact
    def machines(self,g,p,gate,k):
        """The live catapults of gate k as (strength by the rules, squad, address, in sight).

        In sight the game keeps a catapult's strength from its figure, so the rules keep their own
        count of it, and write that count back the moment it is out of sight again."""
        n=word(gate,0xa34)
        r=unit(g,p,n)
        if not r or word(r,0x40)!=word(gate,0xa28):return []
        out=[]
        for j,addr,head in squads(g,p,n,r=r):
            if head is None or head[0x50]&7 or not head[0x10]&1:
                self.engine.pop((k,j),None)
                self.known.pop((k,j),None)
                continue
            have,shown=word(head,0x38),bool(head[0x14]&1)
            if shown:have=self.engine.setdefault((k,j),self.known.get((k,j),have))
            else:
                count=self.engine.pop((k,j),None)
                if (count is not None and have>max(SILENCED,count) and private(g,addr+0x38,4)
                        and put(g,addr+0x38,pack(have),pack(max(SILENCED,count)))):have=max(SILENCED,count)
                self.known[(k,j)]=have
            out.append((have,j,addr,shown))
        return out
    def sight(self,g,sc,p,st,gate,k,contact=None):
        """In sight the same sums as out of it, kept on the figures themselves."""
        rows=crews(g,p,gate)
        walk=self.walks.get(k,set())
        rest=self.resting.pop(k,False)
        ours={j for j,_,_ in rows}
        men=rows+[row for row in guards(g,p,gate) if word(row[2],0x48) in walk and row[0] not in ours]
        shown={j:word(head,0x14) for j,_,head in men if word(head,0x14)}
        figures=[row for row in actors(g,p,shown) if shown[row[1]]&(1<<row[2])]
        if figures and contact is None:
            contact=self.contacts(g,p,p-slots_tc.BEFORE,gate,k,rows)
        seen=set()
        for addr,j,m,most,health,bar in figures:
            seen.add((j,m))
            kept=self.health.get((j,m))
            want=health
            calm=j not in contact.targets if j in ours else not contact.scaled
            if calm and kept is not None:
                want=max(health,kept)
            if j in ours:
                # Separately charged stones are independent of troop contact.
                if j in self.debt:want=max(1.,want-most*self.debt[j]/CREW_TOP)
                if rest:want+=most*REST/CREW_TOP
            want=F.unpack(F.pack(min(most,want)))[0]
            if (want!=health and private(g,addr+260,8)
                    and put(g,addr+260,struct.pack('<2f',health,bar),struct.pack('<2f',want,max(want,bar)))):
                health=want
                self.note(('level',k),f'Siege {sc.index} gate {k} visible health checked per crew')
            self.health[(j,m)]=health
            if j in ours and not m and j in self.crew.get(k,{}):
                # The strength mirror can lag a visible hit by several polls.
                # Preserve an accepted hit when SM5 switches to off-screen HP.
                bar_now=max(1,round(CREW_TOP*health/most))
                self.crew[k][j]=min(self.crew[k][j],bar_now)
        for j,addr,head in rows:
            amount=self.debt.pop(j,0)
            if not amount or (j,0) in seen:continue
            have=word(head,0x38)
            left=max(1,have-amount)
            # No readable leader. Charge the stone to the strength bar once.
            if (have>left and head[0x10]&1 and private(g,addr+0x38,4)
                    and put(g,addr+0x38,pack(have),pack(left))):
                self.crew[k][j]=left
        for key in [key for key in self.health if key not in seen and key[0] in {j for j,_,_ in men}]:del self.health[key]
        if not walk or not rows:return
        for j,_,head in rows:
            # Whether the ballista itself, the crew's leader, is a figure these rules can read.
            if head[0x14]&1:
                own=[row for row in figures if row[1]==j and not row[2]]
                self.note(('own',k,bool(own)),f'Siege {sc.index} gate {k} ballista in sight: its own figure has {own[0][4]:.0f} of {own[0][3]:.0f}' if own
                          else f'Siege {sc.index} gate {k} ballista in sight has no figure of its own the rules can read')
        # Never overwrite a ram's native health, even with a live ballista.
        n=word(gate,0xa34)
        r=unit(g,p,n)
        if not r or word(r,0x40)!=word(gate,0xa28):return
        for j,_,head in squads(g,p,n,r=r):
            if head is None or head[0x50]&7 or not head[0x14]&1:continue
            found=[row for row in actors(g,p,{j}) if not row[2]]
            if not found:self.note(('blind',k,'catapult'),f'Siege {sc.index} gate {k} catapult in sight has no figure the rules can read')
            for addr,_,_,most,health,bar in found:
                count=self.engine.get((k,j),CREW_TOP)
                left=float(SILENCED) if count<=SILENCED else F.unpack(F.pack(max(SILENCED,most*count/CREW_TOP)))[0]
                if (health>left and private(g,addr+260,8)
                        and put(g,addr+260,struct.pack('<2f',health,bar),struct.pack('<2f',left,max(left,bar)))):
                    self.note(('broken',k,j,left<=SILENCED),f'Siege {sc.index} gate {k} catapult in sight left with {left:g} of {most:.0f} while a ballista crew lives')
                power=g.read(addr+304,4)
                if (len(power)==4 and SPENT<F.unpack(power)[0]<=2000
                        and private(g,addr+304,4) and put(g,addr+304,power,F.pack(SPENT))):
                    self.note(('spent',k,j),f'Siege {sc.index} gate {k} catapult in sight throws with attack {SPENT:g}, was {F.unpack(power)[0]:.0f}')
    def near(self,g,p,a,gate,k):
        """True while troops of the attacking side are sent at gate k or stand on its ground or wall, or where that cannot be told."""
        raw,units,orders=g.read(p+0x5020,300*0x268),g.read(p+0x2a0,80*0xf8),g.read(a,36*0x90)
        if len(raw)!=300*0x268 or len(units)!=80*0xf8 or len(orders)!=36*0x90:return True
        attacker=word(gate,0xa28)
        for n in range(36):
            o=0x90*n
            who=word(orders,o+0x58)
            if orders[o+0x78]&1 and orders[o+0x88]==k and who<80 and word(units,0xf8*who+0x40)==attacker:return True
        x0,z0,x1,z1=struct.unpack_from('<4i',gate,0xa10)
        walk=self.walks.get(k,())
        for j in range(300):
            o=0x268*j
            who=word(raw,o+0x44)
            # Troops only: an engine left standing before the gate keeps nobody awake.
            if (word(raw,o+0x18)!=j or raw[o+0x50]&7 or not word(raw,o+0x10) or who>=80
                    or word(units,0xf8*who+0x40)!=attacker or units[0xf8*who+0x5e]&0xf0):continue
            if word(raw,o+0x48) in walk:return True
            x,_,z=struct.unpack_from('<3f',raw,o)
            if math.isfinite(x) and math.isfinite(z) and x0<=int(x)<x1 and z0<=int(z)<z1:return True
        return False
    def scaled(self,g,p,gate,k):
        """True while a live squad of the attacking side stands on gate k's wall walk."""
        return self.contacts(g,p,p-slots_tc.BEFORE,gate,k,()).scaled
    def aim(self,g,sc,p,a,st,gate,k,was,park=None):
        """What the unseen ballistae of gate k shot at this turn: catapults first, then the ram, then troops.

        A ram on screen is beyond every rule: only the hits the game itself lands on it count."""
        stats=profile(sc.index)
        ram=self.rams.get(k)
        if park is None:park=self.machines(g,p,gate,k)
        target,catapult=volley_target(park,ram)
        shot=was[2]-ram[2] if was and ram and was[0]==ram[0] else 0
        def strike(amount):
            # The strongest catapult takes it. One in sight is counted by the rules, and its figure follows.
            have,j,addr,shown=catapult
            left=max(SILENCED,have-amount)
            if shown:
                self.engine[(k,j)]=left
                return True
            return private(g,addr+0x38,4) and put(g,addr+0x38,pack(have),pack(left))
        # Reject lethal samples and losses outside the native volley range
        # before any refund, including redirection to a catapult.
        if ram and not 0<ram[2]<=CREW_TOP:return
        if shot>=SHOT[0] and (shot>SHOT[1] or was[2]>CREW_TOP):return
        if shot>=SHOT[0] and catapult:
            # The game's own shot at the ram, moved to a catapult.
            j0,addr0,left=ram
            if strike(stats.vs_catapult(shot)) and private(g,addr0+0x38,4) and put(g,addr0+0x38,pack(left),pack(min(left+shot,CREW_TOP))):
                self.rams[k]=(j0,addr0,min(left+shot,CREW_TOP))
                self.note(('aim',k,1),f'Siege {sc.index} gate {k} ballistae shoot at the catapults first, the ram is spared')
            return
        if catapult:
            # No shot of the game's to move: the crews shoot by themselves, every turn, whoever is on the wall.
            volley=stats.vs_catapult()
            if strike(volley):
                self.note(('aim',k,2),f'Siege {sc.index} gate {k} ballistae shoot at the catapults, {volley} a turn')
            return
        if ram and shot>=SHOT[0]:
            # No catapult took the shot. SM5 has already deducted its part.
            # Never write a death, revive a destroyed ram or scale unrelated losses.
            j0,addr0,left=ram
            new=max(SILENCED,was[2]-stats.vs_ram(shot))
            if new!=left and private(g,addr0+0x38,4) and put(g,addr0+0x38,pack(left),pack(new)):
                self.rams[k]=(j0,addr0,new)
            return
        if ram and shot<SHOT[0] and watched(g,p,st,gate):
            # While a player stands on the gate's ground the game takes no turn, so its own shot at
            # an unseen ram never comes. With no catapult left to shoot at, the crews shoot the ram.
            j0,addr0,left=ram
            volley=stats.vs_ram()
            new=max(SILENCED,left-volley)
            if new<left and private(g,addr0+0x38,4) and put(g,addr0+0x38,pack(left),pack(new)):
                self.rams[k]=(j0,addr0,new)
                self.note(('aim',k,4),f'Siege {sc.index} gate {k} ballistae shoot at the ram out of sight, {volley} a turn, while a player stands on its ground')
            return
        if target!='troops' or was or word(gate,0xa44)!=2 or watched(g,p,st,gate):return
        if unit(g,p,word(gate,0xa30)) and any(head is not None and not head[0x50]&7 for _,_,head in squads(g,p,word(gate,0xa30))):return
        best=self.bolt_target(g,p,st,gate)
        if best:
            have,j=best
            addr=p+0x5020+0x268*j+0x38
            if private(g,addr,4) and put(g,addr,pack(have),pack(stats.troop_bolt(have))):
                self.note(('aim',k,3),f'Siege {sc.index} gate {k} ballistae shoot at the troops on its ground, {stats.bolt} a turn')
    @staticmethod
    def bolt_target(g,p,st,gate,*,visible=False):
        """Read-only selector. Live fallback never writes a rendered squad."""
        raw,units=g.read(p+0x5020,300*0x268),g.read(p+0x2a0,80*0xf8)
        if len(raw)!=300*0x268 or len(units)!=80*0xf8:return
        attacker=word(gate,0xa28)
        x0,z0,x1,z1=struct.unpack_from('<4i',gate,0xa10)
        players={word(g.read(st+o,4).ljust(4,b'\xff'),0) for o in (0x98,0x190)}
        best=None
        for j in range(300):
            o=0x268*j
            have,who=word(raw,o+0x38),word(raw,o+0x44)
            if (word(raw,o+0x18)!=j or raw[o+0x50]&7 or not raw[o+0x10]&1 or bool(word(raw,o+0x14))!=visible or have<=THIN
                    or who>=80 or who in players):continue
            x,_,z=struct.unpack_from('<3f',raw,o)
            if not (math.isfinite(x) and math.isfinite(z) and x0<=int(x)<x1 and z0<=int(z)<z1):continue
            # Troops only: the men who build and work the engines are left to their work.
            if word(units,0xf8*who+0x40)!=attacker or units[0xf8*who+0x5e]&0xf0:continue
            if best is None or have>best[0]:best=(have,j)
        return best
    def strength(self,g,sc,p,k,gate,frame=0):
        m=u32(g,OBJECTS)
        if not m or u32(g,m)!=OBJECT_TABLE:return
        rec=u32(g,m+8)+OBJECT*k
        before=self.seen.get(k)
        if word(gate,0xa44)==3 or g.read(rec+0x1b0,1)!=b'\1':
            if before:
                self.seen[k]=0.
                log(f'Siege {sc.index} gate {k} has fallen, frame {frame}, last strength {before:.0f}')
            return
        hp=u32(g,u32(g,rec)+0x164)
        raw=g.read(hp+12,8)
        if len(raw)!=8:return
        now,top=struct.unpack('<2f',raw)
        if top==STOCK_GATE and 0<now<=top and private(g,hp+12,8):
            if put(g,hp+12,raw,struct.pack('<2f',now*GATE_FACTOR,top*GATE_FACTOR)):
                log(f'Siege {sc.index} gate {k} strength {now:.0f}/{top:.0f} x{GATE_FACTOR:g}')
                now,top=now*GATE_FACTOR,top*GATE_FACTOR
        if not 0<=now<=top or top<=0:return
        if before and now<before:
            lost=before-now
            blows=max(1,round(lost/BLOW))
            cause=f'last loss {lost:.0f}'
            # A ram on screen takes the game's 16000 at each blow. Keep
            # the configured fraction, whether the ballistae are manned or not.
            stats=profile(sc.index)
            needed=stats.blows
            seen=ram_seen(g,p,gate)
            if abs(lost-blows*BLOW)<1 and seen is not False:
                want=before-blows*stats.ram_blow(top,visible=True)
                if want>=1 and want>now and private(g,hp+12,4) and put(g,hp+12,F.pack(now),F.pack(want)):
                    now=want
                    cause=f'ram blow of {before-now:.0f}, {needed} break a whole gate'
            elif seen is False and not crews(g,p,gate):
                # The game's own strike of a ram out of sight: one, two, four or eight times its unit.
                times=lost/(top*struct.unpack('<d',SLOW_SHARE)[0]*5.)
                if round(times) in (1,2,4,8) and abs(times-round(times))<.01:
                    # Never to nothing: the game's next strike breaks a gate that is left 1.
                    want=max(1.,before-stats.ram_blow(top,visible=False))
                    if want!=now and private(g,hp+12,4) and put(g,hp+12,F.pack(now),F.pack(want)):
                        now=want
                        cause=f'unseen ram strike of {before-now:.0f}, the pace of {needed} blows in sight'
            # Written once for each tenth of the gate, and for any single loss of a tenth or more.
            # A gate at nothing is about to be written down as fallen, with the strength it had.
            if now>=1 and (before-now>=top/10 or int(10*now/top)<int(10*before/top)):
                log(f'Siege {sc.index} gate {k} strength {now:.0f}/{top:.0f}, frame {frame}, {cause}')
        self.seen[k]=now if now>=1 or not before else before
    def post(self,g,raw,sc,k,b):
        read=g.read
        p,st,a=struct.unpack('<3I',raw)
        key,side,_,*aux,attack,u=struct.unpack_from('<9I',b,GATE_DATA)
        m=u32(g,OBJECTS)
        if u>=80 or attack!=80 or not b[0x18] or not m or u32(g,st+0x1f0)!=1:return
        sg=read(p,0x356d4)
        ai=read(a,0xfb40)
        if len(sg)!=0x356d4 or len(ai)!=0xfb40 or word(sg,0x35190)!=slots_tc.COUNT:return
        r,f=owner(u),144*u
        if word(sg,r+32)!=u or word(sg,r+40)!=side or word(sg,r+48)!=GUARD:return
        flags=word(sg,r+68)
        native=flags==CAPTAIN_FLAGS
        if not native and flags!=0x20000:return
        count=word(sg,r+216)
        if native and count==8:
            # The stock seven lone captains were created before the table was set.
            self.posted.add(k)
            self.note(('stock',k),f'Wall post {sc.index} gate {k}: stock captains, restart the stage from the menu')
            return
        check(count==1+native and word(sg,r+208)==p+r+188,'wall unit list')
        j=struct.unpack_from('<H',sg,r+188)[0]
        check(0<j<300,'wall squad number')
        o,q=group(j),0x2d00+176*j
        check(word(sg,o+24)==j and not word(sg,o+28) and word(sg,o+68)==u
              and word(sg,o+44)==WALL_KIND and word(sg,o+48)==GUARD
              and word(sg,o+36)==WALL_SIZE==word(sg,o+40) and word(sg,o+16)==(1<<WALL_SIZE)-1
              and not sg[o+80]&7 and word(ai,q+120)==j and word(ai,q+124)==a+f,'wall squad not ready')
        if native:
            spare=group(struct.unpack_from('<H',sg,r+190)[0])
            check(word(sg,spare+48)==467 and not word(sg,spare+40) and word(sg,spare+68)==u
                  and ints(sg[r-24:r])==[9,80,100,128,0,0] and ints(ai[f+92:f+108])==[80,80,80,4]
                  and word(b,GATE_DATA+8)==3,'gate captain changed')
        else:check(ints(sg[r-24:r-12])==[4,80,100] and ints(ai[f+92:f+108])==[80,80,80,4],'wall guard changed')
        spot=wall_post(b,lambda x,z:read(p+0x57cd8+6*(96*x+z),2))
        if not spot:
            # A stage lays its gates out a few seconds before the first
            # frame. Until then there is nothing to judge.
            if not any(struct.unpack_from('<4I',b,0xa00)):return
            self.posted.add(k)
            self.note(('ground',k),f'Wall post {sc.index} gate {k}: no raised ballista, unit {u} keeps its place')
            return
        x,z,yaw,node,top=spot
        check(sc.grid[int(x//1000)+96*int(z//1000)]==node,'wall terrain changed')
        edits=[]
        def edit(data,base,offset,new):
            old=data[offset:offset+len(new)]
            check(len(old)==len(new),'incomplete table')
            if old!=new:edits.append((base+offset,old,new))
        def field(off,new):edit(sg,p,off,new)
        def logic(off,new):edit(ai,a,off,new)
        # The stock ballista crews carry the wall height in the same three
        # places and leave the planning copies at zero.
        pos=struct.pack('<4f',x,0,z,1)
        high=struct.pack('<4f',x,top,z,1)
        turn=F.pack(yaw)
        if native:
            # The same state as a gate that never had sortie captains: no
            # posts to hold outside, and an ordinary holding unit.
            start=p+GATES+k*GATE_SIZE
            edit(b,start,GATE_DATA+32,pack(80))
            edit(b,start,0xa58,pack(*(10,)*7))
            edit(b,start,0xa74,bytes(5))
            field(r+68,pack(0x20000))
            logic(f+92,pack(80,80,80,4,0,0,0))
        field(o,high)
        field(o+32,turn)
        field(o+72,pack(node))
        logic(q,pos*5)
        logic(q+96,turn*3)
        logic(q+167,bytes([node])*5)
        field(r-24,pack(4,80,HOLD,node,int(x),int(z)))
        field(r,high+pos)
        field(r+36,turn)
        logic(f,pos)
        logic(f+32,high+pos*2+turn*2)
        logic(f+131,bytes([node,128,node,node,node]))
        def same():return read(0x75d490,12)==raw and read(p+slots_tc.STAGE,92)==sc.raw[:92]
        def ready():
            return same() and not u32(g,0x768110) and u32(g,st+0x1f0)==1 and u32(g,OBJECTS)==m
        if not all(private(g,addr,len(new)) for addr,_,new in edits):return
        def write(addr,data):
            n=Z()
            return writebytes(g.h,addr,data,len(data),ct.byref(n)) and n.value==len(data)
        commit(g,edits,ready,write,same)
        self.posted.add(k)
        log(f'Wall post {sc.index} gate {k} unit {u} at {int(x//1000)},{int(z//1000)} region {node} '
            +('captains moved up from the siege ground' if native else 'guards moved up from the approach'))
