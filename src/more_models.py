"""Extra character slots and animation space for expanded battle rosters.

The more-models.on switch applies only to the running game. The body table
grows from 41 to 72 slots. The native animation manager is separate: its
95 MiB region can run out even with space in all the descriptor tables.
Reserve 127 MiB out of SM5's existing 248 MiB pool before a stage loads.
Only the next allocation changes. The game owns and releases the region.
No running allocation is resized. SM5_WIN.exe on disk stays untouched.
The stage's temporary lists also grow, only in an idle menu with the
larger animation budget. All changes require exact matches to this edition.

The routine is whole at every moment, even if the game were to run it between
two writes: first the bytes to allocate grow, then the bytes to clear, then
the count. Putting them back runs the other way. The motion loader gets
room for the larger list before the game can produce it. Its stack setup
and teardown are changed together in a single write on one page.
"""
import actor_layout as slots_tc
import struct,hashlib,time,traceback,ctypes as ct
from ctypes import wintypes as w
from campaign import HERE,pack
from battledata import k,function,P,Z,Region,query
from orders import writebytes,log

ROUTINE,LENGTH=0x4eeb90,119
SHAPE='4114eb18afa2b02e9103fe1a8d40927d976394889bd9604087aca3bba8a77078'   # the routine with its three numbers blanked
COUNT,ALLOCATE,CLEAR=0x4eebc0,0x4eebd1,0x4eebea
ENTRIES,MORE,ENTRY=41,72,12   # body keys run from 0 to 71
BODIES,BODY_TAG=0x768688,0x71fee0
protect=function(k,'VirtualProtectEx',w.BOOL,P,P,Z,w.DWORD,ct.POINTER(w.DWORD))
flush=function(k,'FlushInstructionCache',w.BOOL,P,P,Z)

# The player is loaded last. With all three added Musou kits the stage
# 201 action clips need more than 95 MiB before Ma Chao can finish loading.
MIB=1<<20
ANIM_INIT,ANIM_LEN,ANIM_SIZE=0x409940,88,0x409949
ANIM_HASH='6cc3e73aac98ced1325300bd1a47fdbb8efe55dd3c9ea3f0888362d27d18788e'
NORMAL_ANIM,ROOMY_ANIM=95*MIB,127*MIB
ANIM_OWNER,STAGE=0x75d474,0x75d490
PARENT,HEAP=0x75d450,0x776018

def animation_budget(g):
    raw=g.read(ANIM_INIT,ANIM_LEN)
    if len(raw)!=ANIM_LEN:return
    k=ANIM_SIZE-ANIM_INIT
    size,=struct.unpack_from('<I',raw,k)
    if size not in (NORMAL_ANIM,ROOMY_ANIM):return
    if hashlib.sha256(raw[:k]+pack(NORMAL_ANIM)+raw[k+4:]).hexdigest()==ANIM_HASH:
        return size

def animation_idle(g):
    return (g.read(ANIM_OWNER,4)==pack(0) and g.read(STAGE,4)==pack(0)
            and g.read(BODIES,16)==pack(BODY_TAG,0,0,0))

def parent_room(g):
    # Demand a single real free block, plus headroom for other stage data.
    if g.read(PARENT,4)!=pack(HEAP):return False
    header=g.read(HEAP,20)
    if len(header)!=20:return False
    start,total,_,tail,free=struct.unpack('<5I',header)
    if (total!=248*MIB or not 0x1000000<=start<0x7fff0000-total
            or not start<=tail<=start+total-16 or not ROOMY_ANIM+64*MIB<=free<=total):return False
    block=g.read(tail,16)
    if len(block)!=16:return False
    _,following,used,size=struct.unpack('<4I',block)
    return (not following and not used and ROOMY_ANIM+0x1000<=size<=start+total-tail
            and g.read(HEAP,20)==header)

def switch():return HERE/'more-models.on'

def numbers(g):
    """Entries, bytes allocated and bytes cleared as the game has them, or None for any other routine."""
    raw=g.read(ROUTINE,LENGTH)
    if len(raw)!=LENGTH:return
    blank=bytearray(raw)
    for at in (COUNT,ALLOCATE,CLEAR):blank[at-ROUTINE:at-ROUTINE+4]=bytes(4)
    if hashlib.sha256(blank).hexdigest()!=SHAPE:return
    return tuple(struct.unpack_from('<I',raw,at-ROUTINE)[0] for at in (COUNT,ALLOCATE,CLEAR))

def sound(n):
    # Never more entries than were cleared, never more cleared than allocated.
    return bool(n) and n[0] in (ENTRIES,MORE) and n[0]*ENTRY<=n[2]<=n[1] and {n[1],n[2]}<={ENTRIES*ENTRY,MORE*ENTRY}

def capacity(g):
    """Entries the next stage's table will have. 41 when the routine cannot be read."""
    n=numbers(g)
    return n[0] if sound(n) else ENTRIES

def code(g,at):
    r=Region()
    return bool(query(g.h,at,ct.byref(r),ct.sizeof(r)) and r.state==0x1000 and r.type==0x1000000
                and r.protect in (0x20,0x40,0x80) and at+4<=(r.base or 0)+r.length)

def change(g,at,old,new):
    """Replace one number of the routine, only where the old one was just read."""
    if g.read(at,4)!=pack(old) or not code(g,at):return False
    before=w.DWORD()
    if not protect(g.h,at,4,0x40,ct.byref(before)):return False
    n=Z()
    done=bool(writebytes(g.h,at,pack(new),4,ct.byref(n)) and n.value==4)
    protect(g.h,at,4,before.value,ct.byref(w.DWORD()))
    flush(g.h,at,4)
    return done and g.read(at,4)==pack(new)

def loading(g):
    # From the moment a stage lists its units until its table exists.
    raw,head=g.read(0x75d490,4),g.read(BODIES,16)
    if len(raw)!=4 or len(head)!=16:return True
    p,=struct.unpack('<I',raw)
    tag,slots,held,at=struct.unpack('<4I',head)
    if tag!=BODY_TAG:return True
    return p>=0x1000000 and not slots and not at and g.read(0x768110,4)==pack(0) and g.read(p+0x35194,4)==pack(slots_tc.COUNT)

# Final caches have 34 motions (including set 56 and potentially the
# player's 39 in addition to motion 47) and 195 weapon parts. The shorter
# lists below hold distinct motion IDs and NPC weapon grades, respectively.
NORMAL_KITS,ROOMY_KITS=(30,27),(32,28)
MOVE_TABLE,MOVE_TAG,PART_TABLE=0x7686b0,0x71ff6c,0x7686d0

# Check both callers, the final caches and the local list destructor.
# The progress screen only uses the counts. Its scratch output at +40
# can reuse the first two dwords of the already consumed +B8 body output.
# The weapon loader has exactly 28 dwords at +58 before +C8.
KIT_GUARD=((0x5ac070,0xe0),(0x4f0640,0x2d8),(0x4f0b43,0x2c),
           (0x50b540,0x59),(0x4eebf8,0x9d),(0x50ac80,0xf3),
           (0x403a50,0x3f),(0x6d1f80,0x2c))
KIT_HASH='0e1dfe8c8e3916338a1bd63d9af6a9804305107e16064566229be365bd906cd1'
KIT_ROUTINES=(
    # The receiving motion buffer is exactly 120 bytes. Use add esp,-128
    # and sub esp,-128 with the argument 8 bytes further from esp.
    (0x4f0560,0x96,'e313341a8d965f66f5a34c4b0e1525220c62831a437453576aaa04259af4bc94',
     ((0x4f0561,0xec,0xc4),(0x4f0562,0x78,0x80),(0x4f0567,0x80,0x88),
      (0x4f05f1,0xc4,0xec),(0x4f05f2,0x78,0x80))),
    # Weapon scratch +2C..+9B, still below the exception record at +A0.
    # The function spans two pages. Clear the extra word before using it.
    (0x42af00,0x100,'7fd7b8764374f4b2da083352e201825d3ef5ab6d8e7b993ff4d4076a37ad4090',
     ((0x42af48,108,112),(0x42af65,27,28))),
    (0x42b000,0x8a,'484443996e243c624d7a414bc309c251c3cdc1529a2fbd45bea67e58d59f2455',
     ((0x42b01d,27,28),)),
    # Motion scratch +20..+9F. Both loops write each entry before use.
    # The first word reuses the local ownership flag. Store zero (ebp)
    # in the header pointer so exception cleanup cannot free stack data.
    # The count at +1C and the exception record at +A0 are unchanged.
    (0x42ad50,0x1a4,'5ecae9a9a0579a93c8aafa150ce54336730a66ff40effad7b683fc10c5713ebf',
     ((0x42ada9,0x4c,0x6c),(0x42adb0,30,32),(0x42ae1d,0x24,0x20),
      (0x42ae32,30,32),(0x42ae38,0x24,0x20),(0x42ae7c,0x24,0x20),
      (0x42ae91,30,32),(0x42ae97,0x24,0x20),(0x42aebb,0x24,0x20))),
)

def kit_layout(g):
    """Recognize only complete routines in safe installation order."""
    if hashlib.sha256(b''.join(g.read(a,n) for a,n in KIT_GUARD)).hexdigest()!=KIT_HASH:return
    routines=[]
    level=0
    for at,n,digest,edits in KIT_ROUTINES:
        raw=g.read(at,n)
        if len(raw)!=n:return
        small,large=bytearray(raw),bytearray(raw)
        for pos,old,new in edits:
            small[pos-at]=old
            large[pos-at]=new
        if hashlib.sha256(small).hexdigest()!=digest:return
        if raw==large and level==len(routines):level+=1
        elif raw!=small:return
        start,end=edits[0][0],edits[-1][0]+1
        routines.append((start,bytes(small[start-at:end-at]),bytes(large[start-at:end-at])))
    return level,routines

def kit_configured(g):
    if animation_budget(g)!=ROOMY_ANIM or capacity(g)!=MORE:return False
    layout=kit_layout(g)
    return bool(layout and layout[0]==len(KIT_ROUTINES))

def kit_pending(g):
    """The roster can precede the animation pool by several menu polls."""
    if g.read(BODIES,16)!=pack(BODY_TAG,0,0,0):return False
    stage=g.read(STAGE,4)
    if len(stage)!=4 or not 0x1000000<=struct.unpack('<I',stage)[0]<0x7fff0000:return False
    raw=g.read(ANIM_OWNER,4)
    if len(raw)!=4:return False
    owner,=struct.unpack('<I',raw)
    if owner and (not 0x1000000<=owner<0x7fff0000 or g.read(owner+12,4)!=pack(0)):return False
    return kit_configured(g)

def kit_capacity(g):
    """Limits for this load. A future allocation setting alone is insufficient."""
    raw=g.read(ANIM_OWNER,4)
    if len(raw)==4:
        owner,=struct.unpack('<I',raw)
        if (0x1000000<=owner<0x7fff0000 and g.read(owner+12,4)==pack(ROOMY_ANIM-64)
                and kit_configured(g) and g.read(ANIM_OWNER,4)==raw):
            return ROOMY_KITS
    return NORMAL_KITS

def kit_idle(g):
    return (animation_idle(g) and g.read(MOVE_TABLE,16)==pack(MOVE_TAG,0,0,0)
            and g.read(PART_TABLE,16)==pack(BODY_TAG,0,0,0))

def replace_kit_routine(g,at,old,new):
    return replace_idle_routine(g,at,old,new,kit_idle)

def replace_idle_routine(g,at,old,new,idle):
    """One verified routine, entirely on one code page. Repair a short copy."""
    size=len(old)
    if (not size or len(new)!=size or at//4096!=(at+size-1)//4096 or not code(g,at) or not idle(g)
            or g.read(at,size)!=old):return False
    before=w.DWORD()
    if not protect(g.h,at,size,0x40,ct.byref(before)):return False
    try:
        if not idle(g) or g.read(at,size)!=old:return False
        n=Z()
        ok=writebytes(g.h,at,new,size,ct.byref(n))
        found=g.read(at,size)
        if ok and n.value==size and found==new:return True
        if found!=old and found==new[:n.value]+old[n.value:] and idle(g):
            writebytes(g.h,at,old,size,ct.byref(Z()))
        return False
    finally:
        protect(g.h,at,size,before.value,ct.byref(w.DWORD()))
        flush(g.h,at,size)

def set_kit_layout(g,goal):
    for _ in range(len(KIT_ROUTINES)+1):
        if not kit_idle(g):return False
        layout=kit_layout(g)
        if not layout:return False
        level,routines=layout
        if level==goal:return True
        grow=level<goal
        at,small,large=routines[level if grow else level-1]
        if not replace_kit_routine(g,at,small if grow else large,large if grow else small):return False
    return False

class MoreModels:
    def __init__(self):
        self.told=None
        self.wait=self.quiet=0.
        self.stuck=False
        self.anim_failed=False
        self.kits_failed=False
    def kits(self,g,enabled):
        if self.kits_failed or not kit_idle(g):return
        if enabled and animation_budget(g)!=ROOMY_ANIM:return
        layout=kit_layout(g)
        goal=len(KIT_ROUTINES) if enabled else 0
        if not layout or layout[0]==goal:return
        if set_kit_layout(g,goal):
            moves,weapons=ROOMY_KITS if enabled else NORMAL_KITS
            log(f'More models: staging {moves} motion sets and {weapons} weapon grades for next battle')
        else:
            self.kits_failed=True
            restored=set_kit_layout(g,layout[0])
            log('More models: failed to change kit lists, '+('prior layout restored' if restored else 'restart SM5 before next battle'))
    def animation(self,g,enabled):
        if self.anim_failed or not animation_idle(g):return
        have=animation_budget(g)
        want=ROOMY_ANIM if enabled else NORMAL_ANIM
        if have is None or have==want:return
        if enabled and not parent_room(g):return
        if not animation_idle(g) or animation_budget(g)!=have:return
        if change(g,ANIM_SIZE,have,want) and animation_budget(g)==want:
            log(f'More models: native animation space {have//MIB} to {want//MIB} MiB for next battle')
        else:
            self.anim_failed=True
            log('More models: unable to confirm native animation space, leaving current allocation alone')
    def say(self,text):
        if text!=self.told:
            self.told=text
            log(text)
    def poll(self,g):
        try:self.step(g)
        except Exception:
            if time.monotonic()>=self.quiet:
                self.quiet=time.monotonic()+30.
                log('More models paused. '+traceback.format_exc())
    def step(self,g):
        now=time.monotonic()
        if now<self.wait:return
        self.wait=now+1.
        n=numbers(g)
        if not sound(n):
            return self.say('More models: the table routine is not the known one. Left as found, 41 bodies.')
        want=MORE if switch().exists() else ENTRIES
        goal=(want,want*ENTRY,want*ENTRY)
        if n!=goal and not self.stuck and not loading(g):
            # Growing: allocate, clear, count. Shrinking: count, clear, allocate.
            for i in (1,2,0) if want==MORE else (0,2,1):
                if n[i]!=goal[i] and not change(g,(COUNT,ALLOCATE,CLEAR)[i],n[i],goal[i]):
                    self.stuck=True
                    break
            n=numbers(g)
            if self.stuck or n!=goal:
                self.stuck=True
                return self.say(f'More models: the game did not take the change. The body table stays at '
                                f'{capacity(g)} entries. Nothing else is affected.')
        if n==goal:
            if want==MORE:self.animation(g,True)
            self.kits(g,want==MORE)
            if want!=MORE:self.animation(g,False)
            self.say(f'More models: body table of {want} entries for the next stage'
                     +(' (more-models.on)' if want==MORE else ", the game's own size"))
