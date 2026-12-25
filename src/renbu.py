"""Maintain native 連舞∞ on live officers in the single-player field.

TC actor +0x118 is a float gauge and two bytes (cap and current rank).
+0x11e is the independent hit count. The native 連舞 pickup's total
and remaining frames at +0xd8 prevent both idle decay and rank-breaking hits.
No damage multiplier is applied here. Native attacks already read the rank.
"""
import actor_layout as slots_tc
from struct import Struct, pack

from balance import is_officer


GAUGE, PROTECTION = 0x118, 0xd8
LEVEL, TIMER = Struct('<fBB'), Struct('<ff')
MAXIMUM = LEVEL.pack(1000., 3, 3)
DURATION = 1800.
RENEW = TIMER.pack(DURATION, DURATION)


class Renbu:
    def __init__(self):
        self.saved = {}
        self.pending = None
        self.report = {}

    def address(self, field, slot, before, after):
        if (not self.pending or not 1 <= slot < slots_tc.COUNT
                or self.pending[:3] != (slot, before, after)):
            return None
        offset, q, ident = self.pending[3:]
        if (not field.good() or not field.officer_ok(q)
                or field.g.read(field.p + 0x5020 + 616*q.slot + 52, 4) != pack('<I', slot)
                or not field.actor_ok(slot, q, ident)):
            return None
        return field.a + slot*728 + offset

    def _apply(self, key, current, effect, frame, write, restore):
        if len(current) != LEVEL.size or len(effect) != TIMER.size:
            return False
        gauge, cap, rank = LEVEL.unpack(current)
        duration, left = TIMER.unpack(effect)
        if not (0 <= gauge <= 1000 and cap <= 3 and rank <= 3
                and 0 <= left <= duration):
            return False
        original, timer = self.saved.get(key, (None, None))
        if restore:
            if original is not None and current == MAXIMUM:
                write(GAUGE, current, original)
            if timer and duration == DURATION and left > 0:
                start, old = timer
                elapsed = frame - start
                # Leave a later native pickup alone. Don't revive expired time.
                if elapsed >= 0 and abs(DURATION-left-elapsed) <= 3:
                    total, remaining = TIMER.unpack(old)
                    write(PROTECTION, effect, TIMER.pack(total, remaining-elapsed)
                          if remaining > elapsed else bytes(TIMER.size))
            return True

        if current != MAXIMUM:
            if not write(GAUGE, current, MAXIMUM):
                return False
            if original is None:
                original = current
            self.report['refills'] += 1
        # Do not shorten an existing pickup or rewrite its counter every frame.
        if left <= 120:
            if write(PROTECTION, effect, RENEW):
                timer = (frame, effect if not timer or duration != DURATION else bytes(8))
                self.report['renewals'] += 1
                left = DURATION
        if original is not None or timer:
            self.saved[key] = original, timer
        return left > 0

    def step(self, field, frame, ab, rows, groups, player, restore=False):
        self.report = dict(player=False, officers=0, refills=0, renewals=0, skipped=0)
        present = set()
        pc = field.player_combat
        if pc.key and (player is not None or restore):
            key = (0, pc.key)
            present.add(key)
            raw = field.g.read(pc.player.actor + PROTECTION, GAUGE + LEVEL.size - PROTECTION)
            if raw and len(raw) == GAUGE + LEVEL.size - PROTECTION:
                self.report['player'] = self._apply(
                    key, raw[-LEVEL.size:], raw[:TIMER.size], frame, pc._write, restore)
        for slot, row, member, ident, _ in rows:
            if member or slot != row.actor:
                continue
            q = groups.get(row.slot)
            if not q or not is_officer(q) or not field.leader_model(q, ident[2]):
                continue
            # Stat scaling can resize HP after this pass. HP is rechecked by
            # actor_ok before writing but is not part of the lasting identity.
            key = (slot, ident[:-1])
            present.add(key)
            base = slot * 728
            def write(offset, before, after):
                self.pending = slot, before, after, offset, q, ident
                try:
                    return field.write('renbu', slot, before, after)
                finally:
                    self.pending = None
            ok = self._apply(key, ab[base+GAUGE:base+GAUGE+LEVEL.size],
                             ab[base+PROTECTION:base+PROTECTION+TIMER.size],
                             frame, write, restore)
            self.report['officers' if ok else 'skipped'] += 1
        self.saved = {} if restore else {k:v for k,v in self.saved.items() if k in present}
