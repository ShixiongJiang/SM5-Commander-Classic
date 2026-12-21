"""Native near-field selection for the single-player follow camera.

SM5 has 150 regular actors. The unit table, including positions for unrendered
officers, lives in the game's permanent arena. Use the selected squad's vector
as the distance origin at the five streaming-only reads. No actor allocation,
player position, global nearest-player query or physical spawn check changes.
"""
import ctypes as ct
import struct
from battledata import Z, w, pack
from more_models import HEAP, MIB, code, flush, protect
from orders import writebytes


# Traditional Chinese PC build. Both prefilters (regular and independent
# formations), then the member distance, new priority and retention score.
# Each site consumes only X and Z from the returned vector. In particular
# the separate player collision test consumes a stack copy and must stay native.
_MEMBER = 'f30f1007f30f1008f30f105008'
SITES = (
    (0x53073f, 0x38, '8b4c2424f30f1001f30f1008f30f105008'),
    (0x530699, 0x28, '8b74241cf30f1006f30f1008f30f105008'),
    (0x52db94, 0x08, _MEMBER),
    (0x52dc60, 0x08, _MEMBER),
    (0x52dd9d, 0x18, 'f30f1008f30f5a442408f30f105008'),
)
ORIGINAL = {at: b'\xe8'+pack(0x4313d0-at-5) for at, _, _ in SITES}


def layout(g, origin=None):
    for at, local, suffix in SITES:
        expected = (bytes.fromhex('69c0f800000003c68d7424') + bytes([local])
                    + (origin or ORIGINAL[at]) + bytes.fromhex(suffix))
        if g.read(at-12, len(expected)) != expected:
            return False
    return True


def arena(g, p):
    # Only the long-lived arena used for this stage. Never point at a
    # temporary actor, a Python buffer, or a slot in the recycling model pool.
    raw = g.read(HEAP, 8)
    if len(raw) != 8:
        return False
    start, size = struct.unpack('<2I', raw)
    return (size == 248*MIB and 0x1000000 <= start < 0x80000000-size
            and start <= p and p+0x35200 <= start+size
            and g.read(0x75d490, 4) == pack(p))


def _replace(g, at, old, new):
    """Switch exactly one stock position read, in a single write."""
    if (at not in ORIGINAL or len(old) != 5 or len(new) != 5
            or ORIGINAL[at] not in (old, new) or not code(g, at) or g.read(at, 5) != old):
        return False
    before, count = w.DWORD(), Z()
    if not protect(g.h, at, 5, 0x40, ct.byref(before)):
        return False
    try:
        if g.read(at, 5) != old:
            return False
        done = writebytes(g.h, at, new, 5, ct.byref(count)) and count.value == 5
    finally:
        protect(g.h, at, 5, before.value, ct.byref(w.DWORD()))
        flush(g.h, at, 5)
    return done and g.read(at, 5) == new


class Stream:
    def __init__(self, game, p):
        self.game, self.p = game, p
        self.owned = {}
        self.focus = None
        self.supported = arena(game, p) and layout(game)

    def select(self, slot):
        if not self.supported:
            return False
        if not 0 < slot < 300 or not arena(self.game, self.p):
            raise ValueError('戰場已切換，停止跟隨')
        # Same length as the original position read. The game itself samples
        # live squad coordinates every frame, even while the actor is absent.
        origin = b'\xb8'+pack(self.p+0x5020+616*slot)
        if self.focus == origin:
            if not layout(self.game, origin):
                raise ValueError('近景設定已變更')
            return True
        if not self.restore() or not layout(self.game):
            raise ValueError('無法確認近景設定')
        try:
            for at, old in ORIGINAL.items():
                self.owned[at] = origin
                if not _replace(self.game, at, old, origin):
                    raise ValueError('無法切換近景')
            if not layout(self.game, origin):
                raise ValueError('無法確認跟隨近景')
            self.focus = origin
            return True
        except Exception:
            self.restore()
            raise

    def restore(self):
        self.focus = None
        conflict = False
        for at in reversed(tuple(self.owned)):
            current = self.game.read(at, 5)
            if len(current) != 5:
                continue
            if current == self.owned[at]:
                if not _replace(self.game, at, current, ORIGINAL[at]):
                    continue
            elif current != ORIGINAL[at]:
                # A different mod owns this site now. Finish restoring ours.
                conflict = True
            del self.owned[at]
        if conflict:
            raise ValueError('近景設定已被其他程式變更')
        return not self.owned
