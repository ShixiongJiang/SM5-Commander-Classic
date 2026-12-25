"""Officer-only modifiers for measured native contacts involving P1.

Never enter P1 in the NPC damage simulation. A target, proximity, or an
animation by itself cannot identify the source of a loss.
"""
from copy import copy
from dataclasses import replace
from math import dist
from struct import Struct, error

import actor_layout as layout
import contact_banks as banks
from balance import is_general, is_officer
from charge_guard import WINDUP, contact_flags, descriptor, linked, valid, word
from combat_rules import Combat, frontage, native_finish, officer_modifiers, victim
from specialties import contact

POSITION = Struct('<fff')
LIFE = Struct('<ff')


def personal_multiplier(cmd, source, target):
    """Return only the part not already priced into the actor's ATK."""
    if (not is_general(source) or not is_general(target) or source.team == target.team
            or not source.count or not target.count or source.owner in cmd.withdrawing
            or source.owner in cmd.concealed or cmd.locked(source)):
        return 1.
    # The normal path stores duel and mixed-fight modifiers separately.
    # Both refer only to the officer here, since the actual striker is known.
    pair = {source.slot: source, target.slot: target}
    links = {source.slot: target.slot}
    if target.target == source.slot and contact(target, source):
        links[target.slot] = source.slot
    personal, duel = officer_modifiers(pair, cmd, links)
    return (1. + personal.get(source.slot, 0.)) * duel.get(source.slot, 1.)


def incoming_multiplier(field, cmd, rows, ab, hits, fresh, prior_hp):
    """Incoming keys are already validated by charge_guard.player_hit."""
    if len(hits) != 1 or len(fresh) != 1:
        return 1.
    key = next(iter(fresh))
    if key.musou or key not in hits:
        return 1.
    slot, row, member, _, _ = hits[key]
    source = cmd.groups.get(row.slot)
    if (member or not source or source.key != row.key or not is_general(source)
            or key[0] != field.a + slot * 728 or key[5:7] != (row.key, member)):
        return 1.
    target = replace(cmd.player_officer, observed=prior_hp)
    if competing_contact(field, cmd, rows, ab, target, striker=slot):
        return 1.
    return personal_multiplier(cmd, source, target)


def mask(raw):
    # Both native hands describe the same hit.
    half = len(raw) // 2
    return int.from_bytes(raw[:half], 'little') | int.from_bytes(raw[half:], 'little')


def competing_contact(field, cmd, rows, ab, victim, striker=0):
    """Decline ambiguous HP deltas, including a follower striking off-target."""
    bit = 1 << victim.actor
    for slot, row, member, _, _ in rows:
        if not slot or slot == striker or row.team == victim.team:
            continue
        # A squad lock is not a competing officer hit. Soldiers (including
        # garrison leaders) have their own frontage and must never veto a
        # fresh, verified P1 strike. Keep the stricter incoming-source check.
        if not striker and (member or not is_officer(row)):
            continue
        off = slot * 728
        motion = word(ab, off + 0x58)
        if not 320 <= motion < 512 or motion == WINDUP:
            continue
        swing = word(ab, off + 0x34)
        if not valid(swing):
            continue
        raw = banks.sample(field.g.read, swing)
        if not raw or mask(raw) & bit:
            return True
    return False


class NativeAllowance:
    """Price one measured contact, sharing the real NPC rules in both directions.

    Never put the human body in the NPC iteration or write a second HP bar.
    Only the victim keeps a balance. A new attacker, a different swing or
    another body in the same formation cannot refresh it.
    """
    def __init__(self):
        self.recent = {}

    def price(self, frame, cmd, morale, target, sources, before, after, maximum, stamp, stands,
              *, musou=False):
        # A normal swing uses its confirmed contact as the attacker's lock.
        # Native area attacks retain the original formation links below.
        battle = Combat()
        local = copy(cmd)
        local.player_after = {}
        local.visible_max_hp = {target.slot: maximum}
        local.native_brace = set(getattr(cmd, 'native_brace', ()))
        if getattr(target, 'human', False):
            local.native_brace.add(target.slot)  # 勇 already rolled before contact
        local.unrivalled = dict(cmd.unrivalled)
        if cmd.player_solo:
            local.unrivalled[cmd.player_officer.slot] = cmd.player_solo
        target = replace(target, observed=after)
        groups = {target.slot: target}
        links = {}
        for a in sources:
            if a.team == target.team or not a.count or cmd.locked(a) or a.owner in cmd.concealed:
                continue
            groups[a.slot] = a
            links[a.slot] = target.slot
            if target.target == a.slot and contact(target, a):
                links[target.slot] = a.slot
        if not links:
            return None
        local.groups = {**cmd.groups, **groups}
        if (not musou and len(sources)==1 and getattr(sources[0],'human',False)
                and sources[0].target!=target.slot):
            # A manual swing can hit B while the formation is aiming at A.
            # Price crowding at the victim of that swing only. Preserve the
            # actual army's links and its separate officer damage ledger.
            view=copy(local)
            view.player_officer=replace(sources[0],target=target.slot)
            frontage(cmd.groups,view)
            local.attacker_scales=view.attacker_scales
            local.melee_members=view.melee_members
        if musou:
            # A native 無雙 sweep hits bystanders as well as the selected
            # formation. A hit bit proves contact, not a formation lock.
            # Preserve the same direct/indirect split as a rendered NPC.
            # Keep the field's already-computed crowd and trait modifiers.
            front = frontage(groups, copy(local))
        else:
            front = (dict.fromkeys(((v.team, v.owner) for v in groups.values()), 1.), links, {})
        key = (target.team, target.key, stamp)
        self.recent = {k: row for k, row in self.recent.items() if 0 <= frame-row[0] < 60}
        last, left = self.recent.get(key, (frame-1, float('inf')))
        battle.frame = last
        battle.previous[target.key] = ((target.team, target.actor, True), before, left, 0.)
        battle.last_health[target.team, target.role] = before
        battle.stands = stands
        result = battle.step(frame, groups, morale, local, defer_shares=True, confirmed_front=front)
        if target.key not in battle.previous or (not musou and not battle.last_rates.get(victim(target))):
            return None
        self.recent[key] = frame, battle.previous[target.key][2]
        value = result.get(target.slot, after)
        if target.slot not in battle.braced:
            floor = 1000./maximum
            value = before-floor if before-after<floor else min(value, before-floor)
        return value, local.escort_parts.get(target.slot, {})


class PlayerExchange:
    def __init__(self):
        self.last = None
        self.pending = {}
        self.outgoing = NativeAllowance()

    def sample(self, field, cmd, rows, ab, frame, morale):
        cmd.player_after = {}
        hero = getattr(cmd, 'player_officer', None)
        if not hero:
            self.last = None
            return
        try:
            self._sample(field, cmd, rows, ab, frame, hero, morale)
        except (OSError, error, OverflowError):
            self.last = None
            cmd.player_after.clear()

    def _sample(self, field, cmd, rows, ab, frame, hero, morale):
        old, self.last = self.last, None
        pending, self.pending = self.pending, {}
        actor = field.a - layout.GAP
        read = field.g.read
        body = read(actor, 0x150)
        if (not body or len(body) != 0x150 or word(body, 0) != 0x71fa64
                or not body[8] & 1 or body[0xe8] & 0x20 or word(body, 0x38) & 0xffff
                or word(body, 0x14c) != 0x7b5898 + 0x7c):
            return
        mx, hp = LIFE.unpack_from(body, 256)
        if not 0 < hp <= mx <= 20000:
            return
        stamp = hero.key, body[4:8], body[12:16]
        targets = {slot: ident for slot, row, k, ident, _ in rows
                   if slot and not k and row.team != hero.team and row.actor == slot and is_officer(row)}
        motion = word(body, 0x58)
        if not 320 <= motion < 512 or motion == WINDUP:
            self.last = frame, stamp, None, 0, targets
            return
        desc_raw = read(actor + 0x15c, 4)
        if not desc_raw or len(desc_raw) != 4:
            return
        desc, swing = word(desc_raw, 0), word(body, 0x34)
        if not valid(swing) or not valid(desc):
            return
        key = actor, bytes(body[:8]), motion, desc, swing
        raw = banks.sample(read, swing)
        if not raw or not field.charge_guard.same_swing(field, key):
            return
        marked = mask(raw)
        same = old and old[1] == stamp and old[2] == key
        used = old[3] if same else 0
        if not same:
            pending = {}
        # Consume a contact even when it was blocked, the target is a soldier,
        # or the damage came from several sources. No later retry on that bit.
        self.last = frame, stamp, key, marked | used, targets
        fresh = marked & ~used
        if (not (fresh or pending) or not old or old[1] != stamp or not 0 < frame - old[0] <= 120
                or old[0] != field.combat.frame or not cmd.player_valid()):
            return
        info = descriptor(field.g, desc)
        if not info:
            return
        flags = read(info[2] + 64 * (motion - 320), 4)
        if not flags or len(flags) != 4:
            return
        kind = contact_flags(motion, word(flags, 0))
        if kind is None:
            return
        musou = kind == 'musou'
        for slot, ident in targets.items():
            start = frame if fresh & (1 << slot) else pending.get(slot)
            if (start is None or not 0 <= frame-start <= 4 or not marked & (1 << slot)
                    or old[4].get(slot) != ident):
                continue
            q = cmd.groups[ident[0]]
            if not musou and not is_general(q):
                continue
            prev = field.combat.previous.get(q.key)
            if (not prev or prev[0] != (q.team, slot, True) or q.observed is None
                    or not 11 < q.observed <= prev[1] <= 1000 or native_finish(q.observed)
                    or q.slot in field.skills.shield or q.slot in field.skills.hits
                    or q.slot in getattr(field.skills, 'native_losses', ())
                    or not linked(field, ab, slot) or not field.officer_ok(q)
                    or not field.actor_ok(slot, q, ident)):
                continue
            pos = slot * 728
            if (not dist(POSITION.unpack_from(body, 20), POSITION.unpack_from(ab, pos + 20)) <= hero.reach
                    or read(field.a + pos + 256, 8) != ab[pos + 256:pos + 264]
                    or competing_contact(field, cmd, rows, ab, q)):
                continue
            # Revalidate the same swing and the victim bit after checking all
            # potential contributors. The Field still owns the guarded HP write.
            current = banks.sample(read, swing)
            if (current and mask(current) & (1 << slot)
                    and field.charge_guard.same_swing(field, key) and cmd.player_valid()):
                if q.observed == prev[1]:
                    # SM5 may set the victim bit just before committing HP.
                    # Bridge only this same, still-verified 無雙 contact.
                    if musou:
                        self.pending[slot] = start
                    continue
                price = self.outgoing.price(frame, cmd, morale, q, [hero], prev[1], q.observed,
                                            ident[-1], (stamp, slot, ident), field.combat.stands,
                                            musou=musou)
                if price is not None:cmd.player_after[q.slot] = price
