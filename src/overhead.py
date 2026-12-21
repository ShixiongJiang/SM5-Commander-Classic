"""Center SM5's overhead HP gauges on the same projected point as the names.

The game draws rectangles at the active HUD scale, but positions the left
edge by subtracting half the unscaled maximum width. Only select the
corresponding scaled half-width in the overhead draw routine. The numeric
constants themselves, HP, fill ratio, player HUD and game files stay intact.
"""
import hashlib
import struct
import time
from battledata import HERE,pack
from more_models import change

CONFIG,DISPLAY,MODE=0x75d660,0x7b5a98,0xd0
WIDTHS=(640,800,1024,1280,1280,1280,1280,1600,1600,1920,1920)
# Existing read-only doubles in the verified Traditional Chinese version.
HALF={640:0x724f90,800:0x725960,1024:0x724a80,
      1280:0x7249d8,1600:0x725828,1920:0x725a48}
STOCK=HALF[1280]
START,END,FACTOR=0x563c40,0x563e15,0x563ca7
SHAPE='d18813f91ab3ca2181d4404ebe480b96ad47ff65541cbd923c545165ca915a97'
WIDTH_TABLE='18924c4353b8050c936860406c0a812e7b80632875a7f4d2c3335a3a54309caa'


def width(g):
    if g.read(CONFIG,4)!=pack(DISPLAY):return
    mode=g.read(DISPLAY+MODE,4)
    if len(mode)==4:
        index=int.from_bytes(mode,'little')
        if index<len(WIDTHS):return WIDTHS[index]


def layout(g):
    raw=g.read(START,END-START)
    if len(raw)!=END-START:return
    off=FACTOR-START
    current=int.from_bytes(raw[off:off+4],'little')
    if current not in HALF.values():return
    original=raw[:off]+pack(STOCK)+raw[off+4:]
    if hashlib.sha256(original).hexdigest()!=SHAPE:return
    if hashlib.sha256(g.read(0x60ef20,0x64)).hexdigest()!=WIDTH_TABLE:return
    return current


def matches(g,ref):
    raw=g.read(ref,8)
    if len(raw)!=8:return False
    expected=next(w for w,address in HALF.items() if address==ref)/2560.
    return abs(struct.unpack('<d',raw)[0]-expected)<1e-8


def align(g,pixels,enabled=True):
    if pixels not in HALF or width(g)!=pixels:return
    target=HALF[pixels] if enabled else STOCK
    current=layout(g)
    if current is None or not matches(g,current) or not matches(g,target):return
    if current==target:return False
    # Change only this instruction's reference. The original 0.5 is used
    # throughout the game. Never change that shared value or the HP scale.
    if width(g)!=pixels or not change(g,FACTOR,current,target):return
    if layout(g)!=target:return
    return True


class Overhead:
    def __init__(self):
        self.previous=None
        self.next=0.

    def poll(self,g):
        now=time.monotonic()
        if now<self.next:return
        self.next=now+1.
        try:
            pixels=width(g)
            if not pixels:return
            enabled=not (HERE/'overhead-bars.off').exists()
            if self.previous==(pixels,enabled):return
            result=align(g,pixels,enabled)
            if result is None:
                self.next=now+5.
                return
            self.previous=(pixels,enabled)
            if result:
                return f'Overhead HP layout {pixels}px '+('centered' if enabled else 'original')
        except (OSError,ValueError,struct.error):
            self.next=now+5.
