"""Battle-time 策略點. Consume the combat helper's integrated income, once per side."""
from contextlib import contextmanager
import json
import os
from pathlib import Path

from command_points import FPS, UNIT, commander_role, guandu_growth

START = 0
CAP = 4
# One weight unit is 1/400 of a millionth of a point per minute.
# Keeping integer weights preserves the full 智 curves for both adviser and staff.
WEIGHTS_PER_MINUTE = 400
SCALE = WEIGHTS_PER_MINUTE * 60
DENOMINATOR = SCALE * FPS
BASE_WEIGHT = 40 * UNIT
ADVISER_FACTOR = 184
STAFF_THRESHOLD = 80
STAFF_FACTOR = 50_000
# Slots 2..59 can include at most 58 independent named officers. Each
# 智囊 can contribute at most one additional ordinary staff share.
MAX_WEIGHT = BASE_WEIGHT + ADVISER_FACTOR*UNIT + 2*58*STAFF_FACTOR*(100-STAFF_THRESHOLD)**2


def extra_staff(role,zhi):
    """One extra staff share, never another adviser or another unit."""
    if role is None or zhi<=STAFF_THRESHOLD:return False
    from personality import LABELS
    return '智囊' in LABELS.get(role,())


def opening_points(bridge, side):
    """The 官渡 208 opening stock follows 曹操's command, independent of panel or AI."""
    if getattr(getattr(bridge, 'scene', None), 'index', None) == 208 and commander_role(bridge, side) == 4:
        return 2
    return START


def _cube(zhi):
    return max(1, min(100, int(zhi)))**3


def minimum_weight(row):
    # Even when the adviser is out, the base component is discounted.
    return guandu_growth(BASE_WEIGHT) if row.get('guandu_slow') is True else BASE_WEIGHT


def weight(zhi, combat=False, others=(), active=True, *, guandu_slow=False):
    """The appointed adviser uses cubic 智. Other officers contribute for 智 above 80."""
    adviser = (ADVISER_FACTOR//4 if combat else ADVISER_FACTOR) * _cube(zhi) if active else 0
    staff = STAFF_FACTOR * sum((min(100,int(z))-STAFF_THRESHOLD)**2
                               for z in others if z > STAFF_THRESHOLD)
    total = BASE_WEIGHT + adviser + staff
    return guandu_growth(total) if guandu_slow else total


def per_second(zhi, combat=False, others=(), active=True):
    return weight(zhi, combat, others, active) / (SCALE * UNIT)


def report(total, zhi, combat=False, others=(), active=True, *, guandu_slow=False):
    """Constant-rate snapshot, also used to seed a fresh field clock."""
    others = sorted((z for z in others if z > STAFF_THRESHOLD),reverse=True)
    w = weight(zhi,combat,others,active,guandu_slow=guandu_slow)
    return dict(frames=total,zhi=zhi,combat=combat,eligible=active,others=others,
                weight=w,rate=w/(SCALE*UNIT),income=total*w,guandu_slow=guandu_slow,
                reason='未在場' if not active else '交戰中' if combat else '')


class StrategyPoints:
    def __init__(self, path=None, session='', token=None, *, sides=2, bridge=None):
        if sides not in (2, 3):
            raise ValueError('invalid army count')
        self.sides = range(sides)
        self.path = Path(path) if path else None
        self.session = session
        self.token = None
        # A matching checkpoint replaces the opening stock, even at zero.
        self.accounts = [opening_points(bridge, side) * UNIT for side in self.sides]
        self.spend = [0] * sides
        self.frames = [0] * sides
        self.income = [0] * sides
        self.carry = [0] * sides
        self.zhi = [0] * sides
        self.weights = [0] * sides
        self.rates = [0] * sides
        self.reasons = ['等待同步'] * sides
        self.ready = True
        if token:
            self.bind(token)

    def bind(self, token):
        if not token or (token == self.token and self.ready):
            return
        if self.token and self.token != token:
            raise ValueError('new battle requires a fresh budget')
        self.token = token
        if not self.path:
            return
        # A temporarily unreadable checkpoint must not reissue spent points.
        try:
            row = json.loads(self.path.read_text('utf8'))
            if row['session'] == self.session and row['token'] == token:
                # Preserve the original armies on reconnect from an older release.
                fields = ('balances', 'spent', 'frames', 'income', 'carry')
                if len(self.sides) == 3 and all(isinstance(row[k], list) and len(row[k]) == 2 for k in fields):
                    for key in fields:
                        row[key].append(0)
                for key, limit in (('balances', CAP * UNIT), ('spent', None),
                                   ('frames', None), ('income', None), ('carry', DENOMINATOR - 1)):
                    pair = row[key]
                    if not (isinstance(pair, list) and len(pair) == len(self.sides) and
                            all(type(v) is int and v >= 0 and
                                (limit is None or v <= limit) for v in pair)):
                        raise ValueError('invalid strategy balance')
                self.accounts, self.spend = row['balances'], row['spent']
                self.frames, self.carry = row['frames'], row['carry']
                self.income = row['income']
        except FileNotFoundError:
            pass
        except (OSError, KeyError, TypeError, ValueError):
            self.ready = False
            return
        self.ready = True

    def save(self):
        if not self.path:
            return
        if not self.token or not self.ready:
            raise ValueError('strategy balance is not synchronized')
        doc = dict(session=self.session, token=self.token, frames=self.frames, income=self.income,
                   balances=self.accounts, spent=self.spend, carry=self.carry)
        tmp = self.path.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(doc), 'utf8')
        tmp.replace(self.path)

    def tick(self, frame, reports, token=None):
        if token:
            self.bind(token)
        for side in self.sides:
            self.weights[side] = self.rates[side] = 0
            self.reasons[side] = '等待同步'
            row = reports.get(str(side)) if isinstance(reports, dict) else None
            if not self.ready or not isinstance(row, dict):
                continue
            minimum = minimum_weight(row)
            total, income, w = row.get('frames'), row.get('income'), row.get('weight')
            if (type(total) is not int or not self.frames[side] <= total <= frame or
                    type(income) is not int or type(w) is not int or not minimum <= w <= MAX_WEIGHT):
                continue
            elapsed = total - self.frames[side]
            delta = income - self.income[side]
            if (not minimum * elapsed <= delta <= MAX_WEIGHT * elapsed or
                    type(row.get('zhi')) is not int):
                continue
            self.reasons[side] = row.get('reason') or '待命'
            self.zhi[side] = max(0, min(100, row['zhi']))
            self.weights[side] = w
            self.rates[side] = round(w / SCALE)
            # Elapsed income includes every transition since our last sample,
            # even when a fight started and ended while the panel was closed.
            self.frames[side] = total
            self.income[side] = income
            earned, carry = divmod(delta + self.carry[side], DENOMINATOR)
            self.accounts[side] = min(CAP * UNIT, self.accounts[side] + earned)
            self.carry[side] = carry if self.accounts[side] < CAP * UNIT else 0

    def available(self, side):
        return self.accounts[side] if self.ready and side in self.sides else 0

    def wait(self, side, cost):
        missing = cost * UNIT - self.available(side)
        if missing <= 0:
            return 0
        if not self.rates[side] or cost > CAP:
            return None
        rate = self.weights[side] * FPS
        return (missing * DENOMINATOR - self.carry[side] + rate - 1) // rate

    def label(self, side):
        tenths = self.available(side) * 10 // UNIT
        return f'策略點 {tenths // 10}.{tenths % 10}/{CAP}'

    @contextmanager
    def payment(self, side, cost):
        """Checkpoint before publishing the request. A failed send is refundable."""
        if side not in self.sides or type(cost) is not int or cost <= 0 or self.available(side) < cost * UNIT:
            raise ValueError('insufficient strategy points')
        self.accounts[side] -= cost * UNIT
        self.spend[side] += cost
        try:
            self.save()
            yield
        except Exception:
            self.accounts[side] += cost * UNIT
            self.spend[side] -= cost
            self.save()
            raise
