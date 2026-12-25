"""Live command ownership, separate from SM5's friendly/hostile combat buckets."""
import actor_layout as slots_tc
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

# Native event 390 ends the two rival campaigns in both directions.
# Read its actual completion, not an estimated timer or a dialogue cue.
ALLIANCE_EVENT = {209:35, 217:78}


def rivalry(scene, completed):
    event=ALLIANCE_EVENT.get(getattr(scene,'index',None))
    if event is None or completed is None:return False
    try:
        return completed(event) is False
    except (OSError,RuntimeError,ValueError,IndexError):
        # An unreadable event record is not authority to attack another army.
        return False


def field_rivalry(game, scene, stage):
    """The combat process has no command channel. Check the same native flag."""
    if getattr(scene,'index',None) not in ALLIANCE_EVENT:return False
    def word(p):
        raw=game.read(p,4)
        if not raw or len(raw)!=4:raise OSError('battle state unavailable')
        return int.from_bytes(raw,'little')
    def completed(event):
        manager=word(0x75d550)
        if (not 0x100000<manager<0x7fff0000 or word(0x75d490)!=stage or
                word(manager+0x1b00)!=stage+slots_tc.STAGE+scene.s5):
            return None
        return bool(word(manager+0x1984+4*(event//32)) & (1<<(event%32)))
    return rivalry(scene,completed)


def rivals(b):
    if (getattr(getattr(b,'scene',None),'index',None) not in ALLIANCE_EVENT
            or not getattr(b,'relations',4)&4):return False
    state=getattr(b,'rivals',None)
    if state is None:
        state=rivalry(b.scene,getattr(getattr(b,'channel',None),'completed',None))
    return state is True


def opponents_of(b,side):
    # Diplomacy determines potential targets, never who may issue an order.
    active=three_way(b) and getattr(b,'relations',4)&4
    if side==0:return (1,2) if active else (1,)
    if active and side in (1,2) and rivals(b):return (0,3-side)
    if side==1 or side==2 and active:return (0,)
    return ()

def hostile_army(b,side):
    from orders import army
    sides=opponents_of(b,side)
    if len(sides)==1:return army(sides[0])
    return {i:n for s in sides for i,n in army(s).items()}

def enemies_bases(b,side):
    return set().union(*(own_bases(b,s) for s in opponents_of(b,side)))

def cpu_side(side,mode,controller=None):
    # Revocation takes effect while the combat thread is applying the mode.
    requested=getattr(controller,'panel_request',None)
    if side in (0,1) and requested not in (None, mode):return False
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
