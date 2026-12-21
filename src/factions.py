"""Live command ownership, separate from SM5's friendly/hostile combat buckets."""
from struct import unpack_from

THREE_WAY = frozenset((206, 209, 217, 237))
def three_way(b):
    scene=getattr(b,'scene',b)
    chiefs=getattr(scene,'chiefs',None)
    # Real deployments record the chief for every populated faction. Simple
    # map previews without the roster can use the stock scenario index.
    if isinstance(chiefs,dict):return 2 in chiefs
    return getattr(scene,'index',None) in THREE_WAY

def native_side(i):
    from orders import ALLIES, ENEMIES, YELLOW
    if i in ALLIES:return 0
    if i in ENEMIES:return 1
    if i in YELLOW:return 2
    return None

def tactical_side(side):
    return 1 if side==2 else side

def own_bases(b,side):
    if side not in (0,1,2):return set()
    return getattr(b,('friendly_bases','enemy_bases','yellow_bases')[side],set())

def opponents_of(b,side):
    # Diplomacy determines potential targets, never who may issue an order.
    active=three_way(b) and getattr(b,'relations',4)&4
    if side==0:return (1,2) if active else (1,)
    if side==1 or side==2 and active:return (0,)
    return ()

def hostile_army(b,side):
    from orders import army
    sides=opponents_of(b,side)
    if len(sides)==1:return army(sides[0])
    return {i:n for s in sides for i,n in army(s).items()}

def enemies_bases(b,side):
    return set().union(*(own_bases(b,s) for s in opponents_of(b,side)))

def cpu_side(side,mode):
    return side==1 and mode=='人機' or side==2 and mode in ('人機','雙人')

def affiliations(scene,sg):
    # Combat runs in a separate process. Read its current native roster.
    sides={}
    for i,row in scene.roster.items():
        off=0x2b8+248*i
        side=row[1]
        if len(sg)>=off+72:
            idx,_,actual=unpack_from('<3I',sg,off+32)
            if idx==i and actual in (0,1,2) and unpack_from('<I',sg,off+68)[0]:
                side=actual
        sides[i]=side
    return sides
