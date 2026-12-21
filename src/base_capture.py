"""SM5 Commander capture requirements for the matching traditional Chinese edition.

The native rules use one seven-entry data table at map initialization,
on ownership changes and for the recovery ceiling. Leave each fort's
signed, live progress and the soldiers' HP entirely to the game.
"""
from struct import Struct

ORIGINAL=(100,15,60,120,30,200,100)
TOWER=1
def capture_limit(label,original):
    """Integer budget for offline comparisons. The engine uses the site type."""
    if label.endswith(('射擊台','射擊臺','射击台','射击臺')):return original
    return (original*3+1)//2

LIMITS=tuple(n if kind==TOWER else capture_limit('',n) for kind,n in enumerate(ORIGINAL))
TABLE=Struct('<7I')
ADDRESS=0x750388
# Adjacent seven class descriptors and the entire budget vector must match.
HEADER=TABLE.pack(4,2,3,2,3,4,2)
STOCK=TABLE.pack(*ORIGINAL)
COMMANDER=TABLE.pack(*LIMITS)

def read_limits(game):
    data=game.read(ADDRESS-TABLE.size,TABLE.size*2)
    if len(data)!=TABLE.size*2 or data[:TABLE.size]!=HEADER:return None
    limits=data[TABLE.size:]
    return limits if limits in (STOCK,COMMANDER) else None

def set_limits(game,enabled):
    """Only after the existing Game + deployment identity checks in formation."""
    import ctypes as ct
    from battledata import Region,query,Z
    from orders import writebytes
    target=COMMANDER if enabled else STOCK
    current=read_limits(game)
    if current is None:return False
    if current==target:return True
    region=Region()
    if (not query(game.h,ADDRESS,ct.byref(region),ct.sizeof(region)) or
            region.state!=0x1000 or region.protect!=4 or region.type!=0x1000000 or
            region.allocation!=0x400000 or not region.base<=ADDRESS or
            ADDRESS+TABLE.size>region.base+region.length):return False
    # Never change page permissions. The table is ordinary writable game data.
    if read_limits(game)!=current:return False
    n=Z()
    if not writebytes(game.h,ADDRESS,target,len(target),ct.byref(n)) or n.value!=TABLE.size:return False
    return read_limits(game)==target

class CaptureLimits:
    """One idempotent adjustment before SM5 creates any bases. No per-hit edits."""
    def __init__(self):
        self.active=False
        self.enabled=None
        self.next_check=0.
        self.status=None

    def poll(self,game,enabled,now):
        if enabled==self.enabled and now<self.next_check:return
        self.enabled=enabled
        self.next_check=now+1.
        ok=set_limits(game,enabled)
        if ok:self.active=enabled
        status=(enabled,ok)
        if self.status==status:return
        self.status=status
        if not ok:return '據點設定未通過版本或資料檢查，稍後重試'
        return '據點攻佔值 ×1.5，射擊台維持原值' if enabled else '據點攻佔值已還原'

    def close(self,game):
        if self.active and set_limits(game,False):self.active=False

