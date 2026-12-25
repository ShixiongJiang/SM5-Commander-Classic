"""Local opening exposure for Cao Cao's field formations in 官渡 208."""
import actor_layout as slots_tc
from struct import Struct

YUAN = 12
# e101 confirms the column has moved. e110 and e112 end the supply advantage.
AWAY = sum(1 << e for e in (101, 102, 83, 103, 108))
LOST = (1 << 110) | (1 << 112)
OPENING_DAMAGE = 2.65
COLUMN_DAMAGE = 2.45
OPENING_SECONDS = 600
RADIUS = 12
COLUMN_RADIUS = 26

_WORD = Struct('<I')
_POSTS = (3, 5, 1, 0)  # 白馬, 延津, eastern headquarters and 烏巢


def _events(field):
    """Only trust the current battle's own event table."""
    scene = field.scene
    n = len(scene.events)
    if n <= 112:
        return None
    read = field.g.read
    raw = read(0x75d550, 4)
    if not raw or len(raw) != 4:
        return None
    manager = _WORD.unpack(raw)[0]
    script = _WORD.pack(field.p + slots_tc.STAGE + scene.s5)
    if manager <= 0x100000 or manager > 0xffffe000 or read(manager + 0x1b00, 4) != script:
        return None
    size = (n + 7) // 8
    done = read(manager + 0x1984, size)
    if not done or len(done) != size or read(0x75d550, 4) != raw:
        return None
    return int.from_bytes(done, 'little')


def opening_defense(field, frame, groups, ownership):
    """Return one ordinary defense multiplier per exposed field squad.

    Use the same formation position whether or not its actors are rendered.
    While 烏巢 supplies the sortie, the higher of the local opening and
    commander factors applies. The first loss of the granary ends both.
    """
    scene = field.scene
    if scene.index != 208 or ownership.get(0) != 1 or frame < 0:
        return {}
    from field_orders import FPS
    flags = _events(field)
    if flags is None or flags & LOST:
        return {}
    posts = _POSTS if frame < OPENING_SECONDS * FPS else ()
    yuan = None
    if flags & AWAY:
        yuan = next((q for q in groups.values() if q.owner == YUAN and q.team == 1
                     and not q.sub and q.hp > 0 and q.leader and not q.aux_guard), None)
    if (not posts and yuan is None) or any(i not in scene.forts for i in posts):
        return {}
    people = field.g.read(0x7b5898 + 0x98, 0x190 - 0x98 + 4)
    if not people or len(people) != 0x190 - 0x98 + 4:
        return {}
    human = {_WORD.unpack_from(people)[0], _WORD.unpack_from(people, 0x190 - 0x98)[0]}
    centers = [(1000*x, 1000*z) for x,z in (scene.forts[i] for i in posts)]
    limit = (1000 * RADIUS)**2
    column_limit = (1000 * COLUMN_RADIUS)**2
    result = {}
    for q in groups.values():
        if (q.team != 0 or not 2 <= q.owner < 60 or q.owner in human or q.aux_guard
                or q.owner >= 36 and q.owner not in scene.extra):
            continue
        factor = 1.
        if any((q.x-x)**2 + (q.z-z)**2 <= limit for x,z in centers):
            factor = OPENING_DAMAGE
        if yuan and (q.x-yuan.x)**2 + (q.z-yuan.z)**2 <= column_limit:
            factor = max(factor, COLUMN_DAMAGE)
        if factor > 1:
            result[q.slot] = 1. / factor
    return result
