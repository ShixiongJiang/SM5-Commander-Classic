"""The native player gauge uses the selected officer's actual HP in both layouts.

Each slot keeps the first lower sample's frame + 1 (zero when idle), the
highest pending HP fraction, the confirmed fill and its trailing endpoint.
The original geometry and colour tables still draw the bar. No actor writes.
"""
from hashlib import sha256
from struct import pack

from battledata import HERE
from more_models import replace_idle_routine
from map_markers import pause_open

HUDS,STAGE,CLOCK=0x75d5d4,0x75d490,0x768110
READER,TRAIL,DRAW=0x564831,0x564b1b,0x56573b

# Original Traditional Chinese HUD and the old integer display conversion.
_NATIVE_READ=bytes.fromhex(
    'f30f2c850001000057bf01000000'
    '3bc78981dc0700000f8ccf0000003de80300007c05b8e803000033d28981dc070000'
    'f30f2c850401000085c00f9cc2568981e00700002bd723d08bf28b91dc070000'
    '3bf27d0b33d285c00f9cc22bd723d08991e0070000')
_LEGACY_READ=_NATIVE_READ[:14]+bytes.fromhex(
    '563bc70f4cc7f30f1085040100000f57c9f30f5fc1f30f2cd03de80300007e23'
    'b8e80300000f2fc17619f30f5e8500010000f30f2ac8f30f59c1f30f2dd03bd7'
    '0f4cd73bd00f4fd08981dc0700008991e0070000909090')
_NATIVE_TRAIL=bytes.fromhex(
    '8b81e40700008b91e00700003bc274082bc20181e80700008b81e80700003bc77e09'
    '83c0fe8981e80700008b81e807000033d23bc70f9cc2be0c0000008d6ef583ea01'
    '23c28b91ec0700003b91f00700008981e80700008b81e00700008981e4070000')
_NATIVE_DRAW=bytes.fromhex(
    'f30f2a8edc0700008b86e007000085c0f30f5ac90f5ad0f20f59caf20f5ac9f30f114c2408'
    '0f5ad0f30f2ac8f30f5ac9f20f59caf20f5ae9f30f2a8ee80700000f5ac0f30f5ac9f20f59c8'
    'f20f5ac1f30f117c2414f30f11742410f30f1144240c7e10f30f1005248071000f2fc57603'
    '0f28e883f8647f07bb02000000eb0a33db3dc80000000f9ec3')

# SM5 draws an initial hit before player_combat applies the officer rules and
# pays escorts. The second correction took up to five frames in Chengdu.
# Use game frames, not draw calls. For a drop, hold the best sample below the
# confirmed fill for six frames. This also lets a second hit at the deadline
# wait for its own settlement. Death, full refunds and healing are immediate.
# The window never restarts on consecutive hits. P1 and P2 have separate HUDs.
SETTLE_FRAMES=6
_READ=(bytes.fromhex(
    '57 6a01 5f 56 0f57d2 '               # preserve EDI/ESI, EDI=1
    'f30f108500010000 f30f5fc2 '           # max(0, actor maximum)
    'f30f108d04010000 f30f5fca f30f5dc8 ' # clamp actor HP before division
    '8d91dc070000 0f2eca 762d '            # EDX = HUD fields, HP zero -> commit
    'f30f5ec8 0f2e4a08 7323 '              # HP / maximum >= fill -> commit
    'a1')+pack('<I',CLOCK)+bytes.fromhex(
    '40 8b32 85f6 7504 8902 eb0c '         # remember first frame + 1
    'f30f5f4a04 29f0 83f8')+bytes([SETTLE_FRAMES])+bytes.fromhex(
    '7307 f30f114a04 eb09 '                # still waiting -> only store pending
    '31c0 8902 f30f114a08'))               # commit, clear timer
assert len(_READ)==len(_NATIVE_READ)

# Track the trailing endpoint in the same fraction space. Its speed remains
# 0.2% of a full bar per HUD update. Healing catches up immediately.
_TRAIL=bytes.fromhex(
    'f30f1081e8070000 b86f12033b 660f6ec8 '  # old endpoint, 0.002f
    'f30f5cc1 f30f5f81e4070000 '             # max(endpoint - 0.002, fill)
    'f30f5d0524807100 f30f1181e8070000 '     # bound to full
    'be0c000000 8d6ef5 8b91ec070000 '        # preserve native Musou branch
    '3b91f0070000 8b81e0070000').ljust(len(_NATIVE_TRAIL),b'\x90')

# EDI selects the existing single/split layout. Width is in virtual screen
# coordinates, independent of HP. Feed the original frame and vertex builder.
_DRAW=bytes.fromhex(
    'b800802244 85ff 7405 b80000fa43 '         # 650 single, 500 split
    '660f6ec8 89442408 f30f117c2414 f30f11742410 '
    'f30f1096e4070000 0f28ea f30f59e9 '        # fraction * width
    '0f57c0 0f2ee8 7608 f30f5f2d24807100 '    # living sliver >= 1
    'f30f598ee8070000 f30f5ccd f30f5fc8 '      # endpoint - fill, >= 0
    'f30f114c240c 31db 0f2e15e8997100 770b '   # warning at <= 20%
    '43 0f2e1574956e00 7701 43').ljust(len(_NATIVE_DRAW),b'\x90')  # red at <= 10%

# Install consumers before the producer. A previous integer HUD is harmless
# to the float renderer during transition. Restore only with no active HUD.
SITES=(DRAW,TRAIL,READER)
ORIGINAL=(_NATIVE_DRAW,_NATIVE_TRAIL,_NATIVE_READ)
LEGACY=(_NATIVE_DRAW,_NATIVE_TRAIL,_LEGACY_READ)
PROPORTIONAL=(_DRAW,_TRAIL,_READ)
SECTIONS=(
    (0x564810,0x564c60,'48518c02b7715efacb66319c953751b585d728a7e6d8a134eed2ac1526652ac0'),
    (0x5656e0,0x565a4d,'00e8a4ea5b285f33a706a8d0fff215efa24d61b7f7679a75f25221073e762ff6'),
)
CONSTANTS=((0x718024,1.),(0x7199e8,.2),(0x6e9574,.1))


def layout(g):
    """Recognise the stock HUD, the previous revision and safe partial installs."""
    result=[None]*len(SITES)
    for start,end,digest in SECTIONS:
        raw=g.read(start,end-start)
        if not raw or len(raw)!=end-start:return
        for i,addr in enumerate(SITES):
            if not start<=addr<end:continue
            offset=addr-start
            stop=offset+len(ORIGINAL[i])
            result[i]=raw[offset:stop]
            if result[i] not in (ORIGINAL[i],LEGACY[i],PROPORTIONAL[i]):return
            raw=raw[:offset]+ORIGINAL[i]+raw[stop:]
        if sha256(raw).hexdigest()!=digest:return
    if any(g.read(addr,4)!=pack('<f',value) for addr,value in CONSTANTS):return
    return tuple(result)


def idle_stamp(g):
    if g.read(STAGE,4)==bytes(4) and g.read(HUDS,8)==bytes(8):
        return 'menu'
    if pause_open(g):
        frame=g.read(CLOCK,4)
        stage=g.read(STAGE,4)
        if frame and stage and len(frame)==len(stage)==4 and stage!=bytes(4):
            return stage,frame


def configure(g,stamp,target):
    def idle(game):
        return idle_stamp(game)==stamp
    if stamp is None or target not in (ORIGINAL,PROPORTIONAL):return False
    if target==ORIGINAL and stamp!='menu':return False
    current=layout(g)
    if not current or not idle(g):return False
    order=range(len(SITES))
    if target==ORIGINAL:order=reversed(order)
    applied=[]
    for i in order:
        if current[i]==target[i]:continue
        if not replace_idle_routine(g,SITES[i],current[i],target[i],idle):
            # Do not leave a float renderer paired with an integer reader
            # if a later page was unavailable. If play resumed, defer repair
            # to the next safe menu/pause sample.
            for j in reversed(applied):
                if not idle(g) or not replace_idle_routine(g,SITES[j],target[j],current[j],idle):
                    break
            return False
        applied.append(i)
    return layout(g)==target


class PlayerGauge:
    """Only install after successive identical menu or pause samples."""
    def __init__(self):
        self.stamp=None
        self.checked=None

    def poll(self,g):
        try:
            prior,self.stamp=self.stamp,idle_stamp(g)
            if self.stamp is None or prior!=self.stamp:
                self.checked=None
                return
            target=ORIGINAL if (HERE/'player-gauge.off').exists() else PROPORTIONAL
            if self.checked==target:return
            old=layout(g)
            if old is None:return
            if old==target:
                self.checked=target
            elif configure(g,self.stamp,target):
                self.checked=target
                return 'Native player HP gauge '+('actual officer HP' if target==PROPORTIONAL else 'original')
        except (OSError,ValueError):
            self.stamp=self.checked=None
