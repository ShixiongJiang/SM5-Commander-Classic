"""Publish battle text and map cues through the stock SM5/TC HUD, without touching scenario events."""
from math import isfinite
from struct import Struct,pack,unpack_from
import ctypes as ct
from independent import writable
from native_sight import HUD, DOTS, SIZE, word
from orders import writebytes,Z
import report_sprites as sprites
from map_markers import pause_open

# The HUD owns a FIFO of 8 world-space locations. The map animates the
# paired rings from its own HUD atlas with two phases 15 frames apart.
FLAGS=0x75d53c
FIFO=0x5c0
HEADER=Struct('<II')
PING=Struct('<iff')
CAPACITY=8
QUEUE_SIZE=HEADER.size+PING.size*CAPACITY
RING_UV=pack('<4f',200/1024,428/512,224/1024,452/512)

def store(b,address,raw):
    size=Z()
    return bool(writable(b,address,len(raw)) and
                writebytes(b.h,address,raw,len(raw),ct.byref(size)) and size.value==len(raw))

def radar_binding(b):
    flags=word(b,FLAGS)
    if flags<0x400000:return
    mask=b.read(flags,4)
    if len(mask)!=4 or mask[0]&2:return
    root=word(b,HUD)
    if root<0x1000000 or word(b,root+4)!=1:return
    hud=word(b,root+16)
    if hud<0x1000000:return
    header=b.read(hud,17)
    if len(header)!=17:return
    parent,player,preference,zoom,restore=unpack_from('<4IB',header)
    if (parent!=root or player!=0 or preference>1 or zoom>1 or restore>1):return
    style=word(b,root+32)
    if style>2:return
    sprite=b.read(hud+SIZE,28)
    if (len(sprite)!=28 or unpack_from('<II',sprite)!=(DOTS,0x300000)
            or not any(sprite[8:12]) or sprite[12:]!=RING_UV):return
    if word(b,HUD)==root and word(b,root+16)==hud:
        return root,hud,style,preference,zoom,restore

def radar_cue(b,point):
    if (not isinstance(point,(tuple,list)) or len(point)!=2 or
            not all(type(v) in (int,float) and isfinite(v) and 0<v<96 for v in point)):
        return False
    binding=radar_binding(b)
    if not binding:return False
    root,hud,style,preference,zoom,restore=binding
    base=root+FIFO
    snapshot=b.read(base,QUEUE_SIZE)
    if len(snapshot)!=QUEUE_SIZE:return False
    count,head=HEADER.unpack_from(snapshot)
    # Reserve room for game reports. Never displace a stock cue or change
    # the head. Skip a handoff while an older cue is about to expire.
    if count>=CAPACITY-1 or head>=CAPACITY:return False
    off=lambda i:HEADER.size+PING.size*((head+i)%CAPACITY)
    last=0
    for i in range(count):
        age,x,z=PING.unpack_from(snapshot,off(i))
        if not 3<=age<=255 or age<last:return False
        last=age
    dest=base+off(count)
    item=PING.pack(255,point[0]*1000,point[1]*1000)
    def same():
        return (word(b,HUD)==root and word(b,root+16)==hud and
                b.read(base,8)==snapshot[:8] and b.read(hud,8)==pack('<II',root,0))
    if not same() or b.read(dest,12)!=snapshot[off(count):off(count)+12]:return False
    if not store(b,dest,item) or b.read(dest,12)!=item or not same():return False
    if not store(b,base,pack('<I',count+1)):return False
    # Match SM5's radar event preference. 2 keeps the zoom, 1 switches
    # temporarily (the game's own expiry restores it), 0 selects overview.
    if zoom and style!=2 and radar_binding(b)==binding:
        if style==1 and preference==1:
            store(b,hud+12,pack('<IB',0,1))
        elif style==0:
            store(b,hud+8,pack('<II',0,0))
        else:store(b,hud+12,pack('<I',0))
    return True



MANAGER=0x75d550
QUIET=12

def ready(b,msg,manager):
    return (sprites.pointer(msg) and sprites.pointer(manager) and
            b.read(msg+4,4)==bytes(4) and word(b,sprites.MESSAGE)==msg and
            word(b,MANAGER)==manager and b.read(manager+0x1a38,4)==bytes(4))

def publish(b,msg,manager,notice):
    """Claim an idle HUD between dialogues. Phase is the engine's start switch."""
    if not ready(b,msg,manager) or pause_open(b):return False
    edits=sprites.prepare(b,msg,notice)
    if not edits or edits[-1]!=(msg+4,bytes(4),pack('<I',1)):return False
    if not writable(b,msg,sprites.SIZE) or not b.current():return False
    if any(not (msg+4<=a<a+len(new)<=msg+sprites.SIZE and len(old)==len(new))
           for a,old,new in edits):return False
    if not ready(b,msg,manager) or pause_open(b):return False
    # The engine may have acquired the window during text measurement.
    # Do not attempt to restore any idle bytes over a new game message.
    for address,old,new in edits:
        if (b.read(address,len(old))!=old or not ready(b,msg,manager) or
                not store(b,address,new)):return False
    return True
