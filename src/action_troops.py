"""Read-only soldier accounting for the field's existing, immutable snapshots.

Two independent checks per formation:
  entered + joined + other = remaining + lost + left
  sent = marching + joined + march_lost + march_unknown

Count roster members, not actors or reserve HP. SupplyField excludes its
physical waves from groups until delivery. The same soldier must never be
counted as both an en-route loss and a newly assigned soldier.
"""
from struct import Struct

from balance import soldier_count
from independent import group, owner, word
from supply_field import binding


MEN_FIELDS = tuple('men_' + k for k in (
    'entered', 'joined', 'other', 'remaining', 'lost', 'left',
    'sent', 'marching', 'march_lost', 'march_unknown'))
_RAW = Struct('<14I')


def _missing(sg, j, key, n, aliases):
    """Only book deaths against the same squad in a still active army.

    A dead officer's remaining soldiers can leave the field. Script removals,
    a recycled slot and a change of allegiance are departures, not deaths.
    """
    i, team, sub, role, kind, full = key
    a, b = owner(i), group(j)
    if not sg or len(sg) < b + 81:
        return 0
    side = word(sg, a + 40)
    side = 1 if side == 2 and sg[24] & 4 else side
    flags = word(sg, a + 68)
    if word(sg, a + 32) != i or team != side or not flags or flags & 7:
        return 0
    mask, _, slot, idx, _, cap, count, ty, raw, _, _, _, _, parent = _RAW.unpack_from(sg,b+16)
    if (slot != j or parent != i or idx != sub or cap != full or ty != kind
            or aliases.get(raw, raw) != role or mask.bit_count() != count or mask >> cap):
        return 0
    # No leader bit: a defeated ordinary captain may leave followers alive.
    # Collect filters out these squads. They do not all die with the captain.
    if not mask & 1 and sg[b+80] & 6:
        return max(0, n-count)
    return 0


def _captain(field, sg, w, row, current):
    """A replacement captain drops out of waves one tick before collect sees it."""
    if not sg or not w.count or not w.matches(sg):
        return False
    j = w.slot
    b = group(j)
    if (sg[b+80] & 7 or not word(sg,b+16) & 1 or word(sg,b+40) != w.count
            or binding(field.scene,field.p,sg,w.owner) != w.link):
        return False
    # SupplyField only releases a valid living captain in formation range.
    role = field.scene.aliases.get(w.model,w.model)
    key = (w.owner,w.team,word(sg,b+28),role,w.kind,w.full)
    current[j] = row,key,w.count,word(sg,b+16)
    return True


class TroopLedger:
    def __init__(self):
        self.slots = {}
        self.waves = {}
        self.frame = -1

    def step(self, field, frame, groups, cmd, book, sg=None):
        """Call once after SupplyField.step, with the same groups and sg."""
        if frame <= self.frame:
            return
        self.frame = frame
        aliases = field.scene.aliases
        waves = field.supply.waves
        current = {}
        owners = {}
        for j,q in groups.items():
            if j in waves:
                continue
            row = book.row(q)
            if row is None:
                continue
            if 'men_march_unknown' not in row:
                for name in MEN_FIELDS:
                    row.setdefault(name,0)
            owners[q.team,q.owner] = row
            n = soldier_count(q)
            key = (q.owner,q.team,q.sub,q.role,q.kind,q.full)
            mask = word(sg,group(j)+16) if sg else 0
            if q.leader and n != q.count:
                mask &= ~1
            current[j] = row,key,n,mask if mask.bit_count() == n else None

        # The prior Wave object is intentionally retained. Physical() updates
        # its count before removing it and can reuse the slot on the same tick.
        incoming = {}
        for j,(wave,row,old) in self.waves.items():
            active = waves.get(j) is wave
            attached = owners.get((wave.team,wave.owner)) is row
            after = wave.count
            row['men_marching'] -= old
            if not attached or not 0 <= after <= old:
                row['men_march_unknown'] += old
                continue
            if active:
                incoming[j] = wave,row,after
                row['men_marching'] += after
            if wave.captain:
                row['men_march_lost'] += old-after
                if not active and after:
                    if j not in current and _captain(field,sg,wave,row,current):
                        row['men_joined'] += after
                        row['men_remaining'] += after
                        # Establish its baseline before the normal slot pass.
                        self.slots[j] = current[j]
                    else:
                        row['men_march_unknown'] += after
                continue
            if not active:
                row['men_march_unknown'] += after
            drop = old-after
            if not drop:
                continue
            # A terminal wave may refill several same-type squads. Use newly
            # occupied soldier bits as well as net gains so simultaneous falls
            # in other member slots don't hide an arrival. Never credit more
            # arrivals than the physical wave lost.
            seen = False
            for k in wave.recipients:
                before = self.slots.get(k)
                now = current.get(k)
                if (not before or not now or before[0] is not row or now[0] is not row
                        or before[1] != now[1]):
                    continue
                seen = True
                change = max(0,now[2]-before[2])
                if before[3] is not None and now[3] is not None:
                    change = max(change,(now[3] & ~before[3]).bit_count())
                n = min(change,drop)
                if n:
                    row['men_joined'] += n
                    row['men_remaining'] += n
                    self.slots[k] = row,before[1],before[2]+n,None
                    drop -= n
                    if not drop:
                        break
            row['men_march_lost' if seen else 'men_march_unknown'] += drop

        for j,wave in waves.items():
            if j in incoming or (j in self.waves and wave is self.waves[j][0]):
                continue
            row = owners.get((wave.team,wave.owner))
            if row is not None:
                incoming[j] = wave,row,wave.count
                row['men_sent'] += wave.count
                row['men_marching'] += wave.count
        self.waves = incoming

        for j,(row,key,n,_) in self.slots.items():
            new = current.get(j)
            if new and new[0] is row and new[1] == key:
                change = new[2]-n
                if change:
                    row['men_remaining'] += change
                    row['men_lost' if change < 0 else 'men_other'] += abs(change)
                continue
            if n:
                losses = 0 if new else _missing(sg,j,key,n,aliases)
                row['men_lost'] += losses
                row['men_left'] += n-losses
                row['men_remaining'] -= n
        for j,(row,key,n,_) in current.items():
            old = self.slots.get(j)
            if not old or old[0] is not row or old[1] != key:
                row['men_entered'] += n
                row['men_remaining'] += n
        self.slots = current
