"""Use NPC damage factors for 無雙 and incoming NPC light/heavy hits before HP is spent.

The three branches share one validated, menu-only replacement. The damage
routine itself handles every hit, including finishers and secondary victims.
It never changes actor ownership, targets, move tables or saves. See
tests/musou_damage.asm for the source of the three spans.
"""
from hashlib import sha256
from struct import pack

from more_models import replace_idle_routine

START, STOP = 0x4db570, 0x4dba72
_STOCK = 'ea9d0cf236e1e6f6af5900cbcead8c555280c8eefc2891e7a769c9d633f23f3c'
_FIXED = '063ea98c8b034078c12cdd940ae218146c89ecce1208abf8d719126855839a7d'
_HELPERS = (
    (0x475300, 0x475347, '4a9d87d82b6518a3390a0b0451a1c0eb1f1863e4e4057a24b63e8bbe74503af8'),
    (0x4e20c0, 0x4e20fa, '7b143b810e8306e02ec32019e9668eaa7eb4c0d81dcf0f090e03a34b53fb3916'),
)
_FACTORS = ((0x7249d8, .5), (0x725a48, .75), (0x724a80, .4000000059604645), (0x724d28, 3.))
# nasm -f bin tests/musou_damage.asm. Offsets are relative to START.
_SPANS = (
    (0x017, bytes.fromhex(
        'f686e800000003745ee82f00000075578b8604010000b90000003f3d0000ca42720b'
        '3d00004943733e0fbae916660f6ec1f30f594304f30f114304eb2a85ff742583bf5c'
        '01000000741c6a00b800200000f687e80000000375020c505089f9e8159df9ff84c0'
        'c3')),
    (0x367, bytes.fromhex(
        '807e0a2e772e8a86e80000000a87e8000000a8037407e8d2fcffff7417f30f5a4304'
        'f20f5905d8497200f20f5ac0f30f11430490')),
    (0x3fa, bytes.fromhex(
        'e871ce0400837818047548e84afcffff7541f30f104304f687e8000000037410f30f'
        '5ac0f20f5905804a7200f20f5ac085f67419f686e8000000037410f30f5ac0f20f59'
        '05284d7200f20f5ac0f30f11430490')),
)


def normalized(stock):
    if not stock or len(stock) != STOP-START or sha256(stock).hexdigest() != _STOCK:
        return None
    buf = bytearray(stock)
    for offset, block in _SPANS:
        buf[offset:offset+len(block)] = block
    if sha256(buf).hexdigest() == _FIXED:
        return bytes(buf)


def menu(game):
    return game.read(0x75d490, 4) == bytes(4) and game.read(0x75d5d4, 8) == bytes(8)


def supported(game):
    for start, end, digest in _HELPERS:
        raw = game.read(start, end-start)
        if not raw or sha256(raw).hexdigest() != digest:
            return False
    return all(game.read(addr, 8) == pack('<d', value) for addr, value in _FACTORS)


class MusouDamage:
    def __init__(self):
        self.stock = None
        self.enabled = None
        self.next_check = 0.
        self.idle = False
        self.warning = False

    def poll(self, game, enabled, now):
        if enabled == self.enabled or now < self.next_check:
            return
        self.next_check = now + .1
        try:
            prior, self.idle = self.idle, menu(game)
            if not prior or not self.idle:
                return
            current = game.read(START, STOP-START)
            digest = sha256(current or b'').hexdigest()
            if digest == _STOCK:
                self.stock = current
            if digest == (_FIXED if enabled else _STOCK):
                self.enabled = enabled
                return
            goal = normalized(self.stock) if enabled else self.stock
            if (goal and digest == (_STOCK if enabled else _FIXED) and supported(game)
                    and replace_idle_routine(game, START, current, goal, menu)):
                self.enabled = enabled
                self.warning = False
                return ('NPC damage factors active for Musou and incoming light/heavy hits'
                        if enabled else 'Original native damage factors restored')
        except (OSError, ValueError):
            self.idle = False
        self.next_check = now + 1.
        if not self.warning:
            self.warning = True
            return 'Native damage factors unchanged. Could not validate or update the idle TC game.'
