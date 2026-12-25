"""Near-field reference for confirmed, fully remote army contacts.

The Fan Castle contact fit is per unit of incoming pressure, not HP per
second. No contact, no observed loss or no live escort means no extra debit.
Both adapters must fund the officer's refund before crediting any of it
against the correction to ordinary follower losses.
"""
import actor_layout as slots_tc
from unit_matchups import FIELD_KINDS


def field_squad(q, scene):
    index = getattr(scene, 'index', None)
    return (not q.active and q.count > 0 and q.kind in FIELD_KINDS
            and (not q.leader or q.actor==slots_tc.EMPTY)
            and not getattr(q, 'aux_guard', False)
            and isinstance(index, int) and 200 <= index <= 244
            and (2 <= q.owner < 36 or
                 36 <= q.owner < 60 and q.owner in getattr(scene, 'extra', ())))


def _screen(count):
    return min(1., max(0., count / 20.))


# For a full, confirmed screen the contact fit estimates troop exposure
# .92 -> 1.82 and chief exposure 2.16 -> 1.22. Keep the ratios at full
# precision until payment; repeatedly truncating them biases long fights.
LINE_GAIN = 1.82 / .92 - 1.
CHIEF_TRANSFER = 1. - 1.22 / 2.16


def remote_pressure(count):
    """Extra exposure of the line, applied to a measured native loss only."""
    return 1. + LINE_GAIN * _screen(count)


def remote_share(share, count):
    """Intercept only the excess of the officer's remaining ordinary hit."""
    # At low strength only a thin line can get between the chief and a hit.
    # Taper twice so the last few men do not absorb a whole formation's cost.
    return share + (1. - share) * CHIEF_TRANSFER * _screen(count) * min(1.,max(0.,count/16.))
