"""Extra character slots and animation space for expanded battle rosters.

The more-models.on switch applies only to the running game. The body table
grows from 41 to 72 slots. The native animation manager is separate: its
95 MiB region can run out even with space in all the descriptor tables.
Reserve 127 MiB out of SM5's existing 248 MiB pool before a stage loads.
Only the next allocation changes. The game owns and releases the region.
No running allocation is resized. SM5_WIN.exe on disk stays untouched.
Both settings require exact matches to this edition's initialization code.

The routine is whole at every moment, even if the game were to run it between
two writes: first the bytes to allocate grow, then the bytes to clear, then
the count. Putting them back runs the other way. Nothing is written while a
stage is loading, and nothing at all unless the routine is byte for byte the
one this was written for.
"""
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
    return p>=0x1000000 and not slots and not at and g.read(0x768110,4)==pack(0) and g.read(p+0x35194,4)==pack(150)

class MoreModels:
    def __init__(self):
        self.told=None
        self.wait=self.quiet=0.
        self.stuck=False
        self.anim_failed=False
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
            self.animation(g,want==MORE)
            self.say(f'More models: body table of {want} entries for the next stage'
                     +(' (more-models.on)' if want==MORE else ", the game's own size"))
