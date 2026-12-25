"""離間 contacts for SM5's normally non-hostile formations.

SM5 filters hits between members of the same army. Keep that army identity
intact and feed verified contacts to the existing guarded HP settlement.
Movement and selection of the friendly formation belong to the order layer.
"""
import actor_layout as slots_tc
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
    affected: int = -1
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
        return q.observed if (0 < q.actor < slots_tc.COUNT and q.observed is not None
                              and 0 < q.observed <= 1000) else 0
    return q.hp if q.actor == slots_tc.EMPTY and q.observed is None else 0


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
    """Share one attack clock across all opponents of a squad."""

    def __init__(self):
        self.last = None
        self.contact = {}
        self.cooldown = {}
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

    def plan(self, groups, cmd, skills, gates, targets, *, players=(), native_hits=()):
        """One legal opponent per squad, never an army or ownership change.

        The controlled side actively seeks a friendly victim. Any independent
        ally in reach may return fire, even if a different ally was selected.
        Do not displace a nearer enemy or a forced target with a free hit.
        """
        if not targets:
            return {}
        linked = followers(cmd.scene)
        sides = getattr(cmd, 'affiliations', None) or {}
        controls = getattr(cmd, 'controls', {})
        excluded = set(players) | set(cmd.concealed) | {0, 1}
        by_owner = defaultdict(list)
        leaders = {}
        for q in groups.values():
            i = linked.get(q.owner, q.owner)
            if (q.owner in excluded or i in excluded or not q.count
                    or is_officer(q) and not _officer_hp(q)):
                continue
            by_owner[i].append(q)
            direct = i in cmd.direct and q.leader and not is_officer(q) and _soldiers(q)
            if i == q.owner and not q.sub and (_officer_hp(q) or direct):
                leaders[i] = q
        afflicted = {i for i in targets if i in leaders and i not in linked and targets[i]!=i}
        if not afflicted:
            return {}
        def side(q):
            owner = linked.get(q.owner, q.owner)
            return q.team, sides.get(owner, q.team)

        def payable(q):
            return q.slot not in skills.shield and (_officer_hp(q)>11 or _soldiers(q))

        def available(q):
            return (q.slot not in native_hits and q.slot not in skills.shield
                    and not skills.report.get(q.slot, {}).get('phase')
                    and not cmd.locked(q) and q.owner not in cmd.withdrawing
                    and q.owner not in cmd.retreat_preparing)

        result = {}
        insurgents = [q for i in afflicted for q in by_owner[i]
                      if side(q)==side(leaders[i]) and payable(q)]
        for i, squads in by_owner.items():
            chief = leaders.get(i)
            base = 60 <= i < 80
            if not base and (not chief or not available(chief)):
                continue
            affected = i in afflicted
            if affected:
                t = targets[i]
                if i == t or not (t in leaders or 60 <= t < 80):
                    continue
                candidates = [d for d in by_owner.get(t, ()) if payable(d) and
                              side(d)==side(chief) and (t not in leaders or side(d)==side(leaders[t]))]
            else:
                # Confusion and forced marches block attacks. 止步 still lets
                # a stationary unit fight. Protect active scripted missions.
                if (controls.get(i, {}).get('kind') not in (None, '止步')
                        or i in getattr(getattr(cmd, 'focus', None), 'missions', ())):
                    continue
                candidates = insurgents
            if not candidates:
                continue
            for a in squads:
                if (not available(a) or chief and side(a)!=side(chief)
                        or affected and targets.get(a.owner)!=targets[i]
                        or not (_officer_hp(a) if is_officer(a) else _soldiers(a))):
                    continue
                if not affected and (a.owner in getattr(cmd, 'no_attack', ())
                                     or a.slot in getattr(getattr(cmd, 'focus', None), 'units', {})):
                    continue
                d = _nearest(a, (v for v in candidates if side(v)==side(a)), cmd, gates)
                if not d:
                    continue
                current = groups.get(a.target)
                if (not affected and current and current.count and side(current)!=side(a)
                        and hypot(current.x-a.x,current.z-a.z)<=hypot(d.x-a.x,d.z-a.z)
                        and _nearest(a, (current,), cmd, gates)):
                    continue
                result[a.slot] = d.slot
        return result

    def step(self, frame, groups, cmd, skills, gates, morale, targets, *, native_hits=(), planned=None):
        """First valid contact attacks immediately. Switching cannot refresh a swing."""
        monotonic = self.last is not None and 0 <= frame - self.last <= 2 * FPS
        self.last, self.contact, self.strikes = frame, {}, []
        self.cooldown = {k:f for k,f in self.cooldown.items() if monotonic and targets and f>frame}
        if not monotonic or not targets:
            self.rounding.clear()
        if not targets:
            return
        if planned is None:
            planned = self.plan(groups, cmd, skills, gates, targets, native_hits=native_hits)
        linked = followers(cmd.scene)
        due = defaultdict(list)
        links = {}
        for j, dest in planned.items():
            a, d = groups[j], groups[dest]
            if (j in skills.shield or dest in skills.shield or skills.report.get(j, {}).get('phase')
                    or j in native_hits or cmd.locked(a)):
                continue
            unit = _identity(a)
            key = unit, _identity(d)
            ready = self.cooldown.get(unit, frame)
            if frame >= ready:
                due[dest].append(a)
                links[j] = key
                ready = self.cooldown[unit] = frame + FPS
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
            origin = linked.get(attackers[0].owner, attackers[0].owner)
            affected = origin if origin in targets else linked.get(d.owner,d.owner)
            strike = Strike(tuple(a.slot for a in attackers), slot, affected=affected)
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
