"""Native SM5 NPC combat stats before the mod applies attributes and morale.

The human actor uses a saved skill tree. Its proxy model (465) is a mutable
copy, so callers pass the actual officer model instead. No writes or save
access. Apply balance.normalized and combat_rules.factors once downstream.
"""
import actor_layout as slots_tc
from struct import Struct, error
from typing import NamedTuple


class Baseline(NamedTuple):
    hp: float
    attack: float
    defense: float


_FLOAT = Struct('<f')
_WORD = Struct('<I')
_PAIR = Struct('<II')
_CORE = Struct('<4I')
_MODELS = 0x76bc88
_WEAPONS = 0x719560
_BATTLE = 0x75d490
_SIM = 0x75d544
_MODE = 0x75d53c
_SETTINGS = 0x7680f0


def _f(value):
    return _FLOAT.unpack(_FLOAT.pack(value))[0]


def _stats(core, weapon, strength, difficulty, growth_level):
    # 0x52d450. Match intermediate single-precision stores before applying
    # the NPC weapon multiplier. Only native initialization caps all three.
    _, attack, defense, hp = core
    stage = _f(strength / 5.)
    if difficulty >= 3:
        def scaled(base, bonus):
            return _f(base + _f(base * .04 * growth_level) + _f(stage * bonus))
        hp = scaled(hp, 120)
        attack = scaled(attack, 240)
        defense = scaled(defense, 120)
        weapon += 20
    else:
        def scaled(base, slope, multipliers):
            raw = _f(base * _f(1. + stage * _f(slope)))
            return _f(raw * _f(multipliers[difficulty]))
        hp = scaled(hp, 2., (.9, 1., 1.1))
        attack = scaled(attack, 1.4, (1., 1.3, 1.6))
        defense = scaled(defense, .6, (.8, 1., 1.2))
    attack = _f(attack * (weapon + 2 * strength) / 100.)
    return Baseline(*(min(1000., max(1., value)) for value in (hp, attack, defense)))


def calculate(model, strength, tables, *, level=50, variant=0, difficulty=4):
    """Pure table lookup, using a displayed human level from 1 to 50.

    The first two tables contain 72-byte native model rows and three
    attack ratings per weapon family. A third map-strength table is optional.
    """
    if (type(model) is not int or not 0 <= model < 465 or strength not in range(6)
            or difficulty not in range(5) or not 1 <= level <= 50
            or variant not in (0, 1, 2) or (model >= 41 and variant)):
        raise ValueError('Invalid native officer parameters')
    core = _CORE.unpack_from(tables[0], model * 72 + 20)
    weapon = 100 if core[0] >= 58 else tables[1][core[0] * 3 + variant]
    return _stats(core, weapon, strength, difficulty, max(19, level - 1))


def native_baseline(g, role):
    """Read (max HP, attack, defense) from a validated SM5 battle or return None.

    Call at battle setup. Battle difficulty and effective stage strength
    are already resolved for the current mode. The cached growth level is
    the highest human level minus one, floored at 19 by SM5 (0x52fea0).
    """
    if type(role) is not int or not 0 <= role < 465:
        return None
    try:
        def word(address):
            return _WORD.unpack(g.read(address, 4))[0]

        p = word(_BATTLE)
        sim = word(_SIM)
        if not 0x1000000 <= p < 0x7ff00000 or sim != p + slots_tc.SIM or word(_MODE) != _SETTINGS:
            return None
        settings = g.read(_SETTINGS + 0x18, 8)
        difficulty, strength = _PAIR.unpack(settings)
        if difficulty > 4 or strength > 5:
            return None
        level = 19
        if difficulty >= 3:
            level = _FLOAT.unpack(g.read(sim + 0x54fb0, 4))[0]
            if not 19 <= level <= 49 or not level.is_integer():
                return None
        core = _CORE.unpack(g.read(_MODELS + 72 * role + 20, 16))
        if not all(0 < v <= 1000 for v in core[1:]):
            return None
        weapon = 100
        if core[0] < 58:
            variant = 0
            if role < 41:
                # 0x42aa30 uses the first matching entry, otherwise variant 0.
                entries = g.read(p + 0x71b68, 80)
                if not entries or len(entries) != 80:
                    return None
                variant = next((v for i, v in _PAIR.iter_unpack(entries) if i == role), 0)
                if variant > 2:
                    return None
            weapon, = g.read(_WEAPONS + 3 * core[0] + variant, 1)
        if (word(_BATTLE) != p or word(_SIM) != sim or word(_MODE) != _SETTINGS
                or g.read(_SETTINGS + 0x18, 8) != settings):
            return None
        return _stats(core, weapon, strength, difficulty, level)
    except (OSError, TypeError, ValueError, error):
        return None
