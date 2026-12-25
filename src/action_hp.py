"""Read only settled officer HP. All counters use 1000 units per full bar."""
import actor_layout as slots_tc
from dataclasses import dataclass
from math import isfinite
from struct import Struct

from balance import is_general, is_officer
from army_morale import defeated
from rest import EPS, identity


_OWNER = Struct('<I4xII20xI')    # owner id, team, model, flags
_SQUAD = Struct('<4I16x3I8xI')  # live, rendered, slot, sub, role, actor, hp, owner


@dataclass(slots=True)
class _Officer:
    parent: dict
    row: dict
    owner: int
    team: int
    role: int
    sub: int
    slot: int
    source: tuple
    hp: float
    used: float
    frame: int

    def add(self, key, amount):
        self.row[key] = self.row.get(key, 0) + amount
        if self.sub:
            total = 'deputy_' + key
            self.parent[total] = self.parent.get(total, 0) + amount

    def move(self, final, healed, adjusted, frame):
        loss = self.hp + healed + adjusted - final
        if abs(loss) < EPS:
            adjusted -= loss
            loss = 0.
        elif loss < 0:
            # A scripted refill (or a camera hand-off) isn't treatment.
            adjusted -= loss
            loss = 0.
        if loss:
            self.add('hp_taken', loss)
        if healed:
            self.add('hp_healed', healed)
        if adjusted:
            self.add('hp_adjusted', adjusted)
        if final != self.hp:
            self.add('hp_end', final - self.hp)
        if final == 0:
            self.add('hp_deaths', 1)
            self.row['hp_defeat_frame'] = frame
        self.hp = final
        self.frame = frame
        return loss


def _observed(q):
    value = q.observed if q.active & 1 else q.hp if q.actor == slots_tc.EMPTY else None
    if value is not None and 0 < value <= 1000 and isfinite(value):
        return value


def _same_unit(q, original):
    return (q.slot == original.slot and q.owner == original.owner
            and q.team == original.team and q.role == original.role
            and q.sub == original.sub)


def _confirmed(field, sg, p):
    """Retreat, disappearance, promotion and a live zero HP mirror are not KOs."""
    a = 0x2b8 + 248 * p.owner
    if not sg or len(sg) < a + 72:
        return False
    owner, team, model, flags = _OWNER.unpack_from(sg, a + 32)
    if team == 2 and sg[24] & 4:
        team = 1
    if owner != p.owner or team != p.team:
        return False
    aliases = field.scene.aliases
    if not p.sub:
        if aliases.get(model, model) != p.role:
            return False
        if defeated(flags):
            return True
    b = 0x5020 + 616 * p.slot
    if len(sg) <= b + 80:
        return False
    live, shown, slot, sub, model, actor, hp, owner = _SQUAD.unpack_from(sg, b + 16)
    return (slot == p.slot and sub == p.sub and owner == p.owner
            and aliases.get(model, model) == p.role
            and not (live | shown) & 1 and actor == slots_tc.EMPTY and hp == 0
            and sg[b + 80] & 7 in (2, 6))


class HealthLedger:
    """One instance per battle. Uses the same officer identities as Recovery.

    Each book row has a chief's hp_* columns and summed deputy_hp_* columns.
    deputy_hp is a list of individual deputy histories. End HP is the last
    verified reading, including zero only for a confirmed defeat.
    """
    def __init__(self):
        self.active = {}
        self.frame = -1

    def defeat(self, owner, team, role, frame):
        """Optional last native defeat event after the last combat sample."""
        key = (owner, team, role, 0)
        p = self.active.get(key)
        if p is None or frame < p.frame:
            return {}
        del self.active[key]
        return {p.slot: p.move(0., 0., 0., frame)}

    def step(self, field, frame, groups, cmd, book, sg, corrected):
        """Call after Recovery.step. Return this tick's real losses by squad slot."""
        if frame <= self.frame:
            return {}
        self.frame = frame
        recovery = field.recovery
        losses = {}
        seen = set()
        for original in groups.values():
            if (not original.count or original.team not in (0, 1)
                    or not is_officer(original) or original.aux_guard
                    or original.owner >= 36 and original.owner not in field.scene.extra):
                continue
            q = corrected.get(original.slot, original)
            if not _same_unit(q, original):
                continue
            named = is_general(q)
            # Named deputies may be renumbered. Generic deputies of the same
            # model are different people even when sharing a commander.
            key = (q.owner, q.team, q.role, (1 if named and q.sub else q.sub))
            if key in seen:
                continue
            seen.add(key)
            rec_id = identity(q, recovery.chiefs.get(q.owner, -1))
            track = recovery.track.get(rec_id)
            source = (q.slot, q.actor, bool(q.active & 1))
            # Recovery only advances a track after the write has succeeded.
            # A stale actor, stale frame or failed transaction must wait.
            if track is None or track.frame != frame or track.source != source:
                continue
            final = track.hp
            if not 0 < final <= 1000 or not isfinite(final):
                continue
            used = recovery.used.get(rec_id, 0.)
            # The ordinary 膽力 pulse is already included in "used". Only
            # 一身是膽 has a separate allowance that is additive to it.
            if recovery.report.get(rec_id, {}).get('longdan'):
                used += recovery.relief.get(rec_id, 0.)
            parent = book.row(q)
            if parent is None:
                continue
            p = self.active.get(key)
            if p is None or p.parent is not parent:
                row = parent
                if q.sub:
                    row = dict(role=q.role, named=named, slot=q.slot, sub=q.sub,
                               owner=q.owner, team=q.team, frame=frame)
                    parent.setdefault('deputy_hp', []).append(row)
                # A paid skill can land on the very first observed frame.
                # Only a committed correction supplies a pre-hit measurement.
                initial = final
                raw = _observed(original)
                paid = _observed(q)
                if q.slot in corrected and raw and paid and raw > paid:
                    initial = raw
                p = self.active[key] = _Officer(parent, row, q.owner, q.team, q.role,
                                               q.sub, q.slot, source, initial, used, frame)
                for col, value in (('hp_start', initial), ('hp_end', initial), ('hp_taken', 0.),
                                   ('hp_healed', 0.), ('hp_adjusted', 0.), ('hp_deaths', 0)):
                    p.add(col, value)
            healed = max(0., used - p.used)
            delta = final - p.hp - healed
            # The native mirror truncates on hand-off. Match rest.py's
            # tolerance rather than scoring a hit on every camera change.
            adjusted = delta if source != p.source and -5. < delta < 0 else 0.
            loss = p.move(final, healed, adjusted, frame)
            p.source, p.used, p.slot, p.sub = source, used, q.slot, q.sub
            if loss:
                losses[q.slot] = loss
        for key, p in tuple(self.active.items()):
            if key in seen:
                continue
            q = groups.get(p.slot)
            if q and (q.owner, q.team, q.role, q.sub) != (p.owner, p.team, p.role, p.sub):
                # Promotion and replacement are both identity boundaries.
                del self.active[key]
                continue
            if _confirmed(field, sg, p):
                losses[p.slot] = p.move(0., 0., 0., frame)
                del self.active[key]
        return losses
