"""Formation status traits. Resolve once when the effect is applied."""

_ALLY = {'十勝之策', '神眼', '明鏡', '督勵', '諫止'}
_ENEMY = {'虛實', '扇動', '封殺', '言毒', '才媛', '鳳雛'}
STATUS_AURAS = (_ALLY | _ENEMY) - {'十勝之策'}
_STATUS_EFFECT = {
    '神眼': '新受五種異常時間減半',
    '虛實': '新受五種異常時間延長35%',
    '明鏡': '新受混亂時間減半',
    '督勵': '新受止步時間減半',
    '諫止': '新受挑釁時間減半',
    '扇動': '新受混亂時間延長25%',
    '封殺': '新受止步時間延長25%',
    '言毒': '新受挑釁時間延長25%',
    '才媛': '新受五種異常時間延長25%',
    '鳳雛': '施展異常的成功率相對降低25%',
}


def status_text(name, role=None):
    from trait_range import tier_limit
    count = tier_limit(role) if role is not None else '1–3'
    subject = '其他友隊' if name in _ALLY else '男將率領的敵隊' if name == '才媛' else '敵隊'
    return f'最近{count}支{subject}{_STATUS_EFFECT[name]}'

DESCRIPTIONS = {
    '十勝之策': '本隊及最近2支友隊新受五種異常時間減半，同類取最高',
    '洞察': '本隊及同據點己方守軍免疫五種異常',
    '伏龍': '本隊免異常，施計伏襲必成，異常延長25%，可解陷阱',
    **{name: status_text(name) for name in sorted(STATUS_AURAS)},
    '規律': '本隊及同據點己方守軍免疫混亂',
    '果敢': '本隊免疫止步，含落石',
    '沈著': '本隊及同據點己方守軍免疫挑釁',
    '優柔': '本隊新受止步時間延長30%',
    '短慮': '本隊新受五種異常時間延長30%',
    '粗忽': '本隊新受混亂時間延長30%',
    '泰然': '本隊在己方據點外且附近無友軍主隊時免疫五種異常',
    '輿望': '本隊駐守己方據點時免疫離間',
    '策士': '本隊主動挑釁、離間、偽報成功率加10點',
    '論客': '本隊主動離間成功率加15點，與策士取高',
}

# Use officer identity, never the borrowed appearance. User-created officers
# have no gender field, so neither gender-specific effect assumes one.
_WOMEN = frozenset((7, 15, 38, 39, 40))


def female_officer(role):
    return role in _WOMEN


def male_officer(role):
    from historical import OFFICERS
    return (0 <= role < 326 or role in OFFICERS) and not female_officer(role)


_GARRISON = {'洞察', '規律', '沈著'}
_IMMUNE = {'混亂': '規律', '挑釁': '沈著', '止步': '果敢'}
_SHORT = {'混亂': '明鏡', '挑釁': '諫止', '止步': '督勵'}
_LONG = {'混亂': '扇動', '挑釁': '言毒', '止步': '封殺'}
_WEAK = {'混亂': '粗忽', '止步': '優柔'}


def personal_tactic(tags, kind, base):
    """Personal casting bonus before the nearby hostile and adviser modifiers."""
    if '伏龍' in tags:
        return 100.
    extra = 15 if kind == '離間' and '論客' in tags else 10 if '策士' in tags else 0
    return min(100., base + extra)


def personal_immunity(tags, kind):
    return ('洞察' in tags or '伏龍' in tags or '孤軍泰然' in tags or
            _IMMUNE.get(kind) in tags or (kind == '離間' and '守城輿望' in tags))


class StatusField:
    """One snapshot for all simultaneous victims, including unaffected units.

    The caster's own formation has its own place. Named deputies may carry
    traits but never occupy an extra formation slot or pull a distant leader
    into range. A garrison only inherits its explicit governor immunities.
    """

    def __init__(self, scene, groups, inactive=(), *, affiliations=None,
                 ownership=None, station=None, rivals=False):
        from collections import defaultdict
        from balance import is_general
        from personality import LABELS
        from specialties import hp
        from trait_range import first, within

        self.own = defaultdict(set)
        self.aid = defaultdict(set)
        self.hostile = defaultdict(set)
        self.blocked = set(inactive)
        sides = affiliations or {}
        owners = ownership or {}
        attached = set(getattr(scene, 'linked', {})) | set(getattr(scene, 'escorts', {}))
        live = [q for q in groups.values() if q.owner not in self.blocked and q.count
                and (q.owner >= 2 or getattr(q,'human',False)) and q.owner not in attached
                and is_general(q) and hp(q) > 0
                and not getattr(q, 'aux_guard', False)]
        chiefs = {q.owner:q for q in live if not q.sub}
        self.chiefs = chiefs

        def team(q):
            return sides.get(q.owner, q.team)

        def home(q):
            if station is not None:
                site = station.get(q.slot)
            elif hasattr(scene, 'base_at'):
                site = scene.base_at(q.x, q.z)
                if site is None or owners.get(site) != q.team:
                    return None
            else:
                return None
            if site is not None and sides.get(60+site, team(q)) == team(q):
                return site

        for q in live:
            lead = chiefs.get(q.owner)
            if lead is None or (q.sub and not within(q, lead)):
                continue
            tags = DESCRIPTIONS.keys() & LABELS.get(q.role, ())
            if not tags:
                continue
            own = self.own[q.owner]
            own.update(tags)
            site = home(q)
            if site is not None:
                self.own[60+site].update(tags & _GARRISON)
                if '輿望' in tags:
                    own.add('守城輿望')
            friendly = tags & _ALLY
            if friendly or ('泰然' in tags and site is None):
                friends = [v for v in chiefs.values() if v.owner != q.owner
                           and team(v) == team(q) and within(q, v)]
                if '泰然' in tags and site is None and not friends:
                    own.add('孤軍泰然')
                for v in first(q, friends):
                    self.aid[v.owner].update(friendly - {'十勝之策'})
                if '十勝之策' in friendly:
                    self.aid[q.owner].add('十勝之策')
                    for v in first(q, friends, count=2):
                        self.aid[v.owner].add('十勝之策')
            hostile = tags & _ENEMY
            if hostile:
                enemies = [v for v in chiefs.values() if team(v) != team(q)
                           and (v.team != q.team or rivals) and within(q, v)]
                for v in first(q, enemies):
                    self.hostile[v.owner].update(hostile - {'才媛'})
                if '才媛' in hostile:
                    for v in first(q, [v for v in enemies if male_officer(v.role)]):
                        self.hostile[v.owner].add('才媛')
        # P1's escorted squads are distinct native owners, not additional
        # aura slots. Only the verified company shares P1's status rules.
        human=chiefs.get(0)
        if human and getattr(human,'company',None):
            for q in groups.values():
                if (q.owner in human.company and q.owner not in self.blocked
                        and q.count and team(q)==team(human) and q.team==human.team):
                    for bucket in (self.own,self.aid,self.hostile):
                        if 0 in bucket:bucket[q.owner].update(bucket[0])

    def guaranteed(self, src):
        return src is not None and '伏龍' in self.own.get(src.owner, ())

    def chance(self, src):
        return .75 if '鳳雛' in self.hostile.get(src.owner, ()) else 1.

    def strategy_chance(self, src, kind, base):
        tags = self.own.get(src.owner, ())
        chance = personal_tactic(tags, kind, base)
        return chance if self.guaranteed(src) else chance * self.chance(src)

    def factor(self, dst, kind, src=None):
        """Immunity first. One strongest ally and one strongest hostile aura."""
        if dst.owner in self.blocked or not dst.count:
            return 1.
        own = self.own.get(dst.owner, ())
        if personal_immunity(own, kind):
            return 0.
        friends = self.aid.get(dst.owner, ())
        enemies = self.hostile.get(dst.owner, ())
        relief = .5 if ('十勝之策' in friends or '神眼' in friends or _SHORT.get(kind) in friends) else 1.
        prolong = (1.35 if '虛實' in enemies else 1.25
                   if '才媛' in enemies or _LONG.get(kind) in enemies else 1.)
        weakness = 1.3 if '短慮' in own or _WEAK.get(kind) in own else 1.
        return relief * prolong * weakness * (1.25 if self.guaranteed(src) else 1.)


def field(tactics):
    """Construct on demand. Most battle ticks never apply a new status."""
    result = getattr(tactics, '_status_field', None)
    if result is None:
        result = StatusField(tactics.scene, getattr(tactics,'passive_groups',tactics.groups), tactics.inactive,
                             station=tactics.station, affiliations=getattr(tactics, 'affiliations', None),
                             rivals=getattr(tactics, 'rivals', False))
        tactics._status_field = result
    return result
