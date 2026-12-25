"""One battle-wide multiplier for HP, attack and defense in Free Mode.

The engine's unmodified 0x52d450 results are retained for restoration.
Use logical officers for combat and the deployed model only for rendering.
"""
import actor_layout as slots_tc
from struct import Struct, error

from balance import STANDARD_ATTACK, STANDARD_HP, troop_type
from officer_baseline import Baseline

DIFFICULTY = (.60, .70, .80, .90, 1.)
STAGE_STEP = .03
_WORD, _PAIR, _FLOAT, _CORE = (Struct(fmt) for fmt in ('<I','<II','<f','<4I'))


def multiplier(difficulty, strength, level):
    """The game caches the highest human level minus one, with a floor of 19."""
    if difficulty not in range(5) or strength not in range(6) or level not in range(1,51):
        raise ValueError('Invalid battle difficulty, strength or character level')
    return DIFFICULTY[difficulty] * (1. + .04 * max(19, level-1)) * (1. + STAGE_STEP * strength)


class BattleScale:
    def __init__(self, scene, models, weapons, grades, difficulty, strength, level):
        self.factor = multiplier(difficulty, strength, level)
        self.settings = dict(difficulty=difficulty, strength=strength,
                             effective_level=max(20, level), multiplier=self.factor)
        self.scene = scene
        self.models = models
        self.weapons = weapons
        self.variants = {}
        for officer, grade in grades:
            if officer < 41:
                self.variants.setdefault(officer, grade)
        self.cache = {}

    @classmethod
    def read(cls, game, p):
        """Snapshot a validated battle once. Never consult saves or the player's proxy."""
        def word(addr):
            return _WORD.unpack(game.read(addr,4))[0]
        try:
            if (word(0x75d53c) != 0x7680f0 or word(0x75d490) != p
                    or word(0x75d544) != p + slots_tc.SIM):
                return
            mode = game.read(0x768108,8)
            difficulty, strength = _PAIR.unpack(mode)
            growth = _FLOAT.unpack(game.read(p+0xc72f0,4))[0]
            if (not 19 <= growth <= 49 or not growth.is_integer()
                    or difficulty > 4 or strength > 5):
                return
            models = game.read(0x76bc88, 465*72)
            weapons = game.read(0x719560, 58*3)
            grades = game.read(p+0x71b68,80)
            if (not models or len(models) != 465*72 or not weapons or len(weapons) != 174
                    or not grades or len(grades) != 80 or word(0x75d490) != p
                    or word(0x75d544) != p + slots_tc.SIM or game.read(0x768108,8) != mode):
                return
            return cls(game.scene, models, weapons, _PAIR.iter_unpack(grades),
                       difficulty, strength, int(growth)+1)
        except (OSError, TypeError, error):
            return

    def template(self, role):
        if role < 465:
            return troop_type(role)
        # Created officers have a design template but no native row of their
        # own. A later change of costume or rented slot must not change DEF.
        from custom_generals import VIRTUAL
        profile = getattr(self.scene,'custom',{}).get(role) or VIRTUAL.get(role)
        return profile['look'] if profile else 80

    def base(self, role, officer):
        key = role, officer
        if key not in self.cache:
            self.cache[key] = self._base(role, officer)
        return self.cache[key]

    def _base(self, role, officer):
        model = self.template(role)
        if not (0 <= model < 465):
            return
        if not officer and not 350 <= model < 375:
            return
        family, attack, defense, hp = _CORE.unpack_from(self.models, model*72+20)
        if not all(0 < v <= 1000 for v in (attack, defense, hp)):
            return
        grade = self.variants.get(role, 0)
        if grade > 2:
            return
        weapon = 100 if family >= 58 else self.weapons[3*family+grade]
        if officer:
            # Equivalent to balance.normalized at the reference stage, with
            # no second model divisor and no independent 1,000-point clips.
            hp, attack = STANDARD_HP, STANDARD_ATTACK
        return Baseline(hp*self.factor, attack*(weapon+20)/100.*self.factor, defense*self.factor)
