"""Recover native group records at launch without editing the saved squads.

Each native unit has nine usable groups and a terminal reserve. Scripted
reinforcements must fit their own row until their event activates them.
Keep slot zero and every officer/deputy at its original index. Ordinary
soldiers may fill spare places of the same kind under the same owner.
"""
from functools import lru_cache


def _parts(row, extra=None):
    """Return a private expanded layout, or skip special and noncontiguous rows."""
    import deployment as d
    if row[1] not in (0, 1) or row[12] < 0:
        return
    parts, overflow = [], []
    for j, (model, kind) in enumerate(zip(row[12::2], row[13::2])):
        if (model, kind) == (-1, -1):
            continue
        if (len(parts) != j or kind not in d.EDITABLE or
                not (d.has_leader(model) or 350 <= model <= 360)):
            return
        cap = d.SIZES[kind]
        n = row.sizes.get(j, cap)
        if n < 1 or (n > cap and (extra is not None or kind not in d.PRESETS)):
            return
        parts.append((model, kind, min(n, cap)))
        # savings() receives the logical rows. compact() receives the same
        # expansion already calculated by Plan.materialize().
        while n > cap:
            n -= cap
            overflow.append((d.SQUADS[d.PRESETS[kind]][1], kind, min(n, cap)))
    return parts + (overflow if extra is None else extra)


def _ordinary(model, kind, _n):
    import deployment as d
    return kind in d.PRESETS and model == d.SQUADS[d.PRESETS[kind]][1]


def _buckets(parts, named=False):
    """Keep the slot of every named member, deputy and unusual model fixed."""
    import deployment as d
    buckets = {}
    fixed = 0
    for j, part in enumerate(parts):
        model, kind, n = part
        plain = _ordinary(*part)
        if not plain:
            fixed = j
        if kind not in d.PRESETS or not (plain or model in d.DEPUTY_NAMES
                                        or named and model in d.ROLES):
            continue
        buckets.setdefault(kind, []).append((j, n, plain))
    return len(parts) - 1 - fixed, buckets


@lru_cache(maxsize=4096)
def _saving(parts, named=False):
    import deployment as d
    tail, buckets = _buckets(parts, named)
    available = 0
    for kind, group in buckets.items():
        cap = d.SIZES[kind]
        # Removing one group consumes exactly one template's worth of
        # spaces. Even an empty deputy squad must keep its leader.
        donors = sum(1 for j, n, plain in group if j and plain)
        available += min(donors, sum(cap - n for j, n, plain in group) // cap)
    return min(tail, available)


def savings(rows, *, named=False):
    """Maximum recoverable group count, before applying the global limit."""
    total = 0
    for row in rows[2:]:
        if row.sizes:
            parts = _parts(row)
            if parts:
                total += _saving(tuple(parts), named)
    return total


def _choice(parts, named=False):
    """Find a one-group saving, preferring a plain pair and no reordering."""
    import deployment as d
    tail, buckets = _buckets(parts, named)
    if not tail:
        return
    best = None
    for kind, group in buckets.items():
        cap = d.SIZES[kind]
        if sum(cap - n for j, n, plain in group) < cap:
            continue
        destinations = sorted((not plain, n, j) for j, n, plain in group if n < cap)
        for src, count, plain in group:
            if not src or not plain:
                continue
            left = count
            changes = []
            for deputy, n, j in destinations:
                if j == src:
                    continue
                add = min(left, cap - n)
                changes.append((j, add))
                left -= add
                if not left:
                    # The last ordinary group can occupy a vacated earlier
                    # position. This moves at most one unrelated group.
                    key = (deputy, len(changes), src != len(parts)-1, count, -src)
                    if best is None or key < best[0]:
                        best = key, src, changes
                    break
    return best


def _merge(parts, choice):
    _, src, changes = choice
    for j, add in changes:
        model, kind, n = parts[j]
        parts[j] = model, kind, n + add
    parts[src] = parts[-1]
    parts.pop()


def compact(field, pending, budget, *, named=False, need_slot=False):
    """Save only required records, committing the new launch layout on success."""
    import deployment as d
    counts = [sum(m >= 0 for m in row[12::2]) + len(pending.get(i, ()))
              for i, row in enumerate(field)]
    shortage = sum(counts) - budget
    dormant = [i for i in range(2, len(field)) if field[i][6] and counts[i] > 9]
    if shortage <= 0 and not dormant:
        return 0
    layouts = {}
    for i, row in enumerate(field[2:], 2):
        if not row.sizes and not pending.get(i):
            continue
        parts = _parts(row, pending.get(i, []))
        if parts and _saving(tuple(parts), named):
            layouts[i] = parts
    saved = 0
    # A global saving elsewhere cannot make space in a dormant owner's row.
    for i in dormant:
        for _ in range(counts[i] - 9):
            choice = _choice(layouts[i], named) if i in layouts else None
            if not choice:
                raise ValueError('劇情增援不能提前派出隨行士兵，請減少人數')
            _merge(layouts[i], choice)
            saved += 1
    if saved < shortage:
        options = {i: _choice(parts, named) for i, parts in layouts.items()}
        while saved < shortage:
            # When a player requests a company, first free a whole
            # overflow owner if a single compatible merge can do so.
            best = min((((not (need_slot and len(layouts[i])==10), choice[0]), i)
                        for i, choice in options.items() if choice),
                       default=None)
            if best is None:
                raise ValueError('本關編隊空間不足，請減少人數')
            i = best[1]
            _merge(layouts[i], options[i])
            options[i] = _choice(layouts[i], named)
            saved += 1
    for i, parts in layouts.items():
        if len(parts) == counts[i]:
            continue
        row = field[i]
        keep = min(len(parts), counts[i] - len(pending.get(i, ())))
        row[12:] = [v for m, k, n in parts[:keep] for v in (m, k)] + [-1] * (20 - 2*keep)
        row.sizes = {j: n for j, (_, k, n) in enumerate(parts[:keep]) if n < d.SIZES[k]}
        if i in pending:
            pending[i][:] = parts[keep:]
    return saved
