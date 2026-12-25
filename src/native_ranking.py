"""TC officer selector for the 'treat player as NPC' battle option.

Both of the game's human-only selection passes call this routine. If the
single player would win one of those passes, compare eligible local actors
before committing. Explicit target orders go through the existing candidate
and spatial selector. Selection never writes AI records or cancels a hit.
"""
from hashlib import sha256

from more_models import replace_idle_routine
from musou_damage import menu
import player_options

START, STOP = 0x47ac70, 0x47ad80
STOCK = '083ca7ca514d4e5d6baaa9aa7dbf37cd354f3afe4c9f5592feddb049d0224259'
_HELPERS = (
    (0x47ab20, START, '51657a8a5645d6674ee1cd60e728ae05ccce2dc180d1bccec0cb1ebb773b4f5e'),
    (0x476bd0, 0x476fa0, 'fd7ef2509c6a4c46fa00d0732a579bde8c3bbf07a8d407de571f68d4c3d7eb3a'),
)
# nasm -f bin tests/native_ranking.asm
NEAREST = bytes.fromhex(
    'a194d475008b88f00100005355565751680024744a8b54241c8baa6003000031db8b3d98d4750081c740fb00'
    '0049742c49757c69b0a00000009000000001fee875000000a194d4750069b0980100009000000001fee85f00'
    '0000eb5389fee85600000085db74488b453c8b407c83786c03750431dbeb3881c76054000081c69000000039'
    'fe732839ee74f2f686800000000174e98b463c85c074e28b407c85c074dbf6407a0375d5e80c000000ebce93'
    '59595f5e5d5bc204000f10060f104d000f5cc10f59c00f12c8f30f58c1837c2408017509660f70c855f30f58'
    'c10f2e4424047a2b72127727807c240801752085db741c3b75487517660f7ec1515655e8bcbeffff5984c074'
    '06894c240489f3c3'
)


import actor_layout as _actors
if _actors.EXPANDED:
    # Same selection rules with the separate 300-entry character AI table.
    from struct import pack as _pack
    STOCK = '19b135f4262375e02a03dadc742b527e539175e483161b237e869be578cff6bc'
    _HELPERS = (
        (0x47ab20, START, 'e615830d849ae7218a2a1aa6a38cd911d012b2657cceee1f3ddaace91fd3e3b5'),
        (0x476bd0, 0x476fa0, '0f270a90caaae98f702c66d0b02e69d7356f6feb897830738321a914121341cf'),
    )
    NEAREST = NEAREST.replace(_pack('<I',0xfb40),_pack('<I',_actors.AI),1)
    NEAREST = NEAREST.replace(_pack('<I',150*144),_pack('<I',_actors.COUNT*144),1)


def supported(game,discord=None):
    for lo, hi, digest in _HELPERS:
        data = game.read(lo,hi-lo)
        if (lo==0x476bd0 and discord and discord.enabled
                and data==discord.installed):
            data = discord.stock
        if sha256(data or b'').hexdigest()!=digest:
            return False
    return True


class NativeRanking:
    """Change the selector only at an idle menu, never during an encounter."""
    def __init__(self):
        self.stock = None
        self.next_check = 0.
        self.idle = False
        self.warned = False
        self.active = False

    def poll(self, game, enabled, now, discord=None):
        if now < self.next_check:
            return
        self.next_check = now + .1
        try:
            prior, self.idle = self.idle, menu(game)
            if not prior or not self.idle:
                return
            wanted = enabled and player_options.load().target == 'npc'
            current = game.read(START, STOP-START)
            if sha256(current or b'').hexdigest() == STOCK:
                self.stock = current
                self.active = False
            elif current == NEAREST:
                self.active = True
            else:
                raise ValueError('unknown selector')
            if wanted == self.active:
                return
            goal = NEAREST if wanted else self.stock
            if (goal and supported(game,discord)
                    and replace_idle_routine(game, START, current, goal, menu)):
                self.warned = False
                self.active = wanted
                return ('NPC distance selection active for player contacts' if wanted
                        else 'Native player priority restored')
        except (OSError, ValueError):
            self.idle = False
        if not self.warned:
            self.warned = True
            return 'Target selector unchanged. Could not validate the idle TC game.'
