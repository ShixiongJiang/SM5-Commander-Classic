"""Access to the two SM5 melee contact masks without changing swing identity.

The original renderer owns two inline 24-byte masks. The expanded renderer
owns a separate pair of 40-byte masks for each of its 1,400 swing records.
The live actor's +0x34 and the swing's +0x70 still refer to real objects.
"""
from struct import Struct

import actor_layout as layout

_WORD = Struct('<I')
_SWING_BYTES = 0x574
_SWING_COUNT = 1400
_TABLE = 0x100
_STRIDE = 88
_GUARD = b'\xbd\x5d\x35\xdb'


def offsets():
    return (0, 40) if layout.CONTACT_DATA else (0, 24)


def address(read, swing):
    """Resolve the current manager's record. Never fall back to inline on failure."""
    base = layout.CONTACT_DATA
    if not base:
        return swing if layout.COUNT == 150 else None
    raw = read(base, 4)
    if not raw or len(raw) != 4 or layout.COUNT != 300:
        return None
    first, = _WORD.unpack(raw)
    index, rem = divmod(swing - first, _SWING_BYTES)
    if not 0x1000000 <= first < 0x7ffe0000 or first & 3 or rem or not 0 <= index < _SWING_COUNT:
        return None
    return base + _TABLE + _STRIDE * index + len(_GUARD)


def sample(read, swing):
    """Read both hands, rejecting short reads, stale records and changed guards."""
    addr = address(read, swing)
    if addr is None:
        return None
    if layout.CONTACT_DATA:
        raw = read(addr - 4, _STRIDE)
        if raw and len(raw) == _STRIDE and raw[:4] == raw[-4:] == _GUARD:
            return raw[4:-4]
    else:
        raw = read(addr, 48)
        if raw and len(raw) == 48:
            return raw
    return None


def owns(read, swing, addr, bit):
    """Only one character bit, never padding, a neighbor or a copied contact."""
    if not bit or bit > 128 or bit & (bit - 1):
        return False
    base = address(read, swing)
    if base is None:
        return False
    n = addr - base
    if not 0 <= n < 2 * offsets()[1] or 8 * (n % offsets()[1]) + bit.bit_length() - 1 >= layout.COUNT:
        return False
    if not layout.CONTACT_DATA:
        return True
    return read(base - 4, 4) == _GUARD and read(base + 80, 4) == _GUARD
