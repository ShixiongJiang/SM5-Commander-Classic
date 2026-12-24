"""離間 contacts for SM5's normally non-hostile formations.

SM5 filters hits between members of the same army. Keep that army identity
intact and feed verified contacts to the existing guarded HP settlement.
Movement and selection of the friendly formation belong to the order layer.
"""
from collections import defaultdict
from dataclasses import dataclass
from math import hypot, isclose

from balance import is_officer, soldier_count
from combat_rules import REFERENCE, engagement, factors
from skills import FPS, unobstructed
from vision import clear_path
from stratagems import followers


@dataclass
class Strike:
    sources: tuple
    target: int
    officer_damage: float = 0.
    soldier_damage: float = 0.
    betrayal = True
    fire_site = None


def _identity(q):
    # Actor numbers are recycled when the camera moves. Keep only the
    # formation identity for timing and revalidate the current body below.
    return q.team, q.key, q.sub, q.kind, q.full, q.leader


def _officer_hp(q):
    if not is_officer(q):
        return 0
    if q.active & 1:
        return q.observed if (0 < q.actor < 150 and q.observed is not None
                              and 0 < q.observed <= 1000) else 0
    return q.hp if q.actor == 150 and q.observed is None else 0


def _soldiers(q):
    return soldier_count(q) and (q.active & ~int(is_officer(q)) or
                                 not q.active and 0 < q.reserve <= q.capacity <= 1000000)


def _nearest(a, candidates, cmd, gates):
    start = (a.x / 1000, a.z / 1000)
    rank = []
    for d in candidates:
        if abs(a.y - d.y) > 1400:
            continue
        gap = hypot(d.x - a.x, d.z - a.z)
        if not 0 <= gap <= a.reach or not unobstructed(cmd, gates, start, d):
            continue
        if not clear_path(cmd.scene.grid, *start, d.x / 1000, d.z / 1000, gap / 1000):
            continue
        rank.append((gap, not is_officer(d), d.slot, d))
    return min(rank)[-1] if rank else None


class Betrayal:
    """Require one continuous second of contact for each attacking squad."""

    def __init__(self):
        self.last = None
        self.contact = {}
        self.strikes = []
        self.rounding = {}

    def _remote(self, strike, contacts, field, damage, unit=1., count=1):
        """Keep only a paid hit's fractional rounding error, never missed damage.

        Field fills the strike after each successful write. A rejected or
        clipped payment cannot increase the next pulse. Officer bars count
        integer thousandths, reserves count shared native units.
        """
        key = strike.target, field
        prior = self.rounding.get(key)
        if prior:
            links, paid, expected, carry = prior
            if links == contacts and expected > 0 and isclose(getattr(paid, field), expected):
                damage = max(0., damage + carry)
        expected = round(damage * count / unit) * unit
        self.rounding[key] = contacts, strike, expected, damage - expected / count
        return damage

    def step(self, frame, groups, cmd, skills, gates, morale, targets, *, native_hits=()):
        """Run after real skills. Targets maps an affected owner to a friendly owner."""
        prior = self.contact if self.last is not None and 0 <= frame - self.last <= 2 * FPS else {}
        self.last, self.contact, self.strikes = frame, {}, []
        if not prior or not targets:
            self.rounding.clear()
        if not targets:
            return
        by_owner = defaultdict(list)
        leaders = {}
        linked = followers(cmd.scene)
        for q in groups.values():
            # Field.tick supplies observed HP only after matching the live
            # actor and formation. A half-loaded officer cannot carry contact.
            if q.count <= 0 or (is_officer(q) and not _officer_hp(q)):
                continue
            by_owner[q.owner].append(q)
            # Some editor formations are headed by an ordinary soldier.
            direct = q.owner in cmd.direct and q.leader and not is_officer(q) and _soldiers(q)
            if not q.sub and (_officer_hp(q) > 0 or direct):
                leaders[q.owner] = q

        due = defaultdict(list)
        links = {}
        for owner, target in targets.items():
            # Overflow squads have their own owner slots but inherit only
            # the current order of their still-living primary formation.
            parent = linked.get(owner, owner)
            if parent != owner and targets.get(parent) != target:
                continue
            chief, other = leaders.get(parent), leaders.get(target)
            if (not chief or linked.get(target, target) == parent or target in cmd.concealed or
                    owner in cmd.withdrawing or owner in cmd.retreat_preparing or
                    parent in cmd.withdrawing or parent in cmd.retreat_preparing or
                    cmd.locked(chief) or chief.slot in skills.shield or
                    skills.report.get(chief.slot, {}).get('phase')):
                continue
            if not 60 <= target < 80 and (not other or other.team != chief.team):
                continue
            candidates = [d for d in by_owner[target] if d.team == chief.team
                          and d.slot not in skills.shield and (_officer_hp(d) > 11 or _soldiers(d))]
            if not candidates:
                continue
            for a in by_owner[owner]:
                if (a.team != chief.team or a.target >= 0 or a.slot in native_hits or cmd.locked(a) or
                        a.slot in skills.shield or skills.report.get(a.slot, {}).get('phase') or
                        not (_officer_hp(a) > 0 if is_officer(a) else _soldiers(a))):
                    continue
                d = _nearest(a, candidates, cmd, gates)
                if not d:
                    continue
                key = (_identity(chief), _identity(a), _identity(other) if other else None, _identity(d))
                ready = prior.get(key, frame + FPS)
                if frame >= ready:
                    due[d.slot].append(a)
                    links[a.slot] = key
                    # No catch-up damage after a long frame or a blocked strike.
                    ready = frame + FPS
                self.contact[key] = ready

        # A break in contact, including a changed officer in a reused slot,
        # also resets the residual before an identical contact can restart.
        if self.rounding:
            self.rounding = {key: row for key, row in self.rounding.items()
                             if all(link in self.contact for link in row[0])}

        # The engine exposes one officer and one soldier pulse per formation.
        # Each attacking squad contributes only to its own verified contact.
        # A real special already present in either channel always has priority.
        officers = set(skills.defenders.values())
        for slot, attackers in sorted(due.items(), key=lambda item: (not is_officer(groups[item[0]]), item[0])):
            d = groups[slot]
            formation = d.team, d.owner
            officer = _officer_hp(d) > 11 and formation not in officers and slot not in skills.hits
            soldiers = _soldiers(d) and formation not in skills.troop_pulses
            if not officer or d.active & 1:
                self.rounding.pop((slot, 'officer_damage'), None)
            if not soldiers or d.active:
                self.rounding.pop((slot, 'soldier_damage'), None)
            if not (officer or soldiers):
                continue
            power = sum(engagement(a, cmd, factors(a.team, a.spirit, morale, a.script_power, a.assault)[0])
                        for a in attackers)
            defense = factors(d.team, d.spirit, morale, d.script_power, d.assault,
                              one_heart=(d.team,d.owner) in cmd.one_heart)[1]
            # Same per-second scale as ordinary formation combat. Soldier
            # pulses use thousandths of each paying soldier's own HP.
            raw = 15. * power / REFERENCE
            if raw <= 0:
                continue
            strike = Strike(tuple(a.slot for a in attackers), slot)
            contacts = tuple(links[i] for i in sorted(strike.sources))
            self.strikes.append(strike)
            source = strike.sources[0]
            if officer:
                damage = raw / (cmd.vitality(d) * cmd.defense_factor(d, dm=defense))
                if not d.active & 1:
                    exact = self._remote(strike, contacts, 'officer_damage', damage)
                    skills.rounding[slot] = d.key, round(exact), exact - round(exact)
                skills.hits[slot] = damage, strike, source
                skills.defenders[slot] = formation
                skills.special_hits.add(slot)  # Clocked settlement, no additional native hit needed.
                officers.add(formation)
            if soldiers:
                damage = raw / (cmd.escort(d).durability * cmd.defense_factor(d, officer=False, dm=defense))
                if not d.active:
                    count = soldier_count(d)
                    unit = 1000. * max(1, count + d.full - d.count) / d.capacity
                    damage = self._remote(strike, contacts, 'soldier_damage', damage, unit, count)
                skills.troop_pulses[formation] = damage, slot, source, strike
