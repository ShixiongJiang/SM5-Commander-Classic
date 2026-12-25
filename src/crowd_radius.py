"""Allow more distant formations into unused single-player actor slots.

The streaming radius is a signed short. The native prefilter adds 1,500,
and member retention adds 3,000. This radius adjustment is independent
of the 300-character streaming budget and native placement checks.
"""
import actor_layout as slots_tc
import ctypes as ct
from struct import Struct

from battledata import Z, pack
from orders import writebytes


POOL, CAPACITY = 0x35190, slots_tc.COUNT
SIM, RADIUS = slots_tc.SIM, 0x54fbc
MODE = 0x7680f0
SHORT = Struct('<h')
NORMAL, EXTENDED = SHORT.pack(8000), SHORT.pack(9500)
PAIR = Struct('<II')
FPS = 60
SPARE, BUSY = 20, 4
COOLDOWN = 15 * FPS


def _free(raw, offset=0):
    if len(raw) >= offset + PAIR.size:
        capacity, available = PAIR.unpack_from(raw, offset)
        if capacity == CAPACITY and available < capacity:
            return available


def _layout(field):
    """Check the active single-player stage and both signed radius reads."""
    read = field.g.read
    sim = field.p + SIM
    if (not field.good() or read(0x75d544, 4) != pack(sim)
            or read(0x75d53c, 4) != pack(MODE)
            or read(0x530563, 7) != bytes.fromhex('0fbf88bc4f0500')
            or read(0x5305f5, 7) != bytes.fromhex('0fbf88bc4f0500')):
        return False
    mode = read(MODE, 24)
    # Scene 49 uses a separate 20,000-unit range. Two-player mode
    # reserves 75 actors and has different queue quotas.
    if len(mode) != 24 or mode[0] & 3 or mode[20:] == pack(49):
        return False
    queues = read(sim + 0x54f60, 80)
    return (queues[64:] == pack(20, 15, 50, 20) and
            all(queues[i*16:i*16+8] == pack(sim + slots_tc.QUEUES + i*slots_tc.QUEUE_BYTES, CAPACITY)
                for i in range(4)))


class CrowdRadius:
    def __init__(self):
        self.owned = False
        self.last = self.since = None
        self.retry = 0
        self.report = dict(expanded=False, expansions=0, restorations=0, conflicts=0)

    def _switch(self, field, extend, frame=None):
        if not _layout(field):
            return False
        game = field.g
        address = field.p + SIM + RADIUS
        prev, new = (NORMAL, EXTENDED) if extend else (EXTENDED, NORMAL)
        if frame is not None:
            now = game.read(MODE + 32, 4)
            if len(now) != 4 or not 0 <= int.from_bytes(now, 'little') - frame <= 8:
                return False
            free = _free(game.read(field.p + POOL, 8))
            if free is None or (free < SPARE if extend else free > BUSY):
                return False
        # The scene can change between the last sample and the write.
        if not field.good() or game.read(0x75d544, 4) != pack(field.p + SIM):
            return False
        current = game.read(address, 2)
        if current != prev:
            if len(current) == 2 and self.owned:
                self.report['conflicts'] += 1
                self.owned = self.report['expanded'] = False
            return False
        count = Z()
        if (not writebytes(game.h, address, new, 2, ct.byref(count))
                or count.value != 2):
            return False
        after = game.read(address, 2)
        if len(after) == 2 and after != new:
            # A competing owner or native stage reset changed it already.
            self.report['conflicts'] += 1
            self.owned = self.report['expanded'] = self.owned and after == EXTENDED
            return False
        self.owned = self.report['expanded'] = extend
        self.report['expansions' if extend else 'restorations'] += 1
        return True

    def step(self, field, frame, sg):
        if frame <= 0 or frame == self.last:
            return
        if self.last is not None and frame < self.last:
            self.restore(field)
        if self.last is None or frame - self.last > FPS // 4:
            self.since = None
        self.last = frame
        # Normally use the snapshot already read by Field.tick. No extra
        # process reads on the hot path between radius changes.
        free = (_free(sg, POOL) if len(sg) >= POOL + 8 else
                _free(field.g.read(field.p + POOL, 8)))
        self.report['free_slots'] = free
        if (free is None or frame < self.retry
                or (free > BUSY if self.owned else free < SPARE)):
            self.since = None
            return
        if self.since is None:
            self.since = frame
        # A full pool can be the result of a successful expansion. Wait for
        # sustained pressure, then avoid repeated spawning and despawning.
        if frame - self.since < (2 * FPS if self.owned else FPS):
            return
        self.since = None
        if self._switch(field, not self.owned, frame):
            self.retry = 0 if self.owned else frame + COOLDOWN
        else:
            self.retry = frame + FPS

    def restore(self, field):
        self.last = self.since = None
        self.retry = 0
        if self.owned:
            self._switch(field, False)
        return not self.owned
