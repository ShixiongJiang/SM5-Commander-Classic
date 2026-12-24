"""Follow native battle dispatches. Never edit story events or completion bits."""
from math import dist
from struct import unpack_from
from added_officers import added
from assault_events import dispatches, objective
from field_orders import FPS, PREPARE, IDLE_RADIUS
from orders import Offline, army, bases_for, land, pack, validpoint
from scenario import ints
from scenario_power import actions
from wall_assault import STATE, GATES, GATE_SIZE
from war_game import CPU
from factions import cpu_side, three_way, enemies_bases, hostile_army, opponents_of


def reserved_adviser(c, side):
    """Keep a live 軍師 out of optional AI sorties, never override F6/F7 orders."""
    roles = getattr(c, 'advisers', {}).get(side)
    mode = c.status.get('war', {}).get('mode')
    if not roles or (mode != CPU and not cpu_side(side, mode)):return None
    chief, i = roles
    b = c.b
    if (i is None or i == chief or i in c.manual or i not in b.units
            or i not in army(side) or i not in b.scene.roster):return None
    row = b.scene.roster[i]
    if row[1] == side and b.roles.get(i) == row[12]:return i


def players(b):
    raw = b.read(STATE, 0x1f4)
    if len(raw) == 0x1f4:
        return {unpack_from('<I', raw, p)[0] for p in (0x98, 0x190)}


def completed(b):
    """Accept the battle's own script manager, never the dialogue queue."""
    manager = b.channel.manager
    if (manager <= 0x100000 or b.read(0x75d550, 4) != pack(manager)
            or b.read(manager + 0x1b00, 4) != pack(b.start + b.scene.s5)):
        return None
    size = (len(b.scene.events) + 7) // 8
    raw = b.read(manager + 0x1984, size)
    if len(raw) == size:
        return int.from_bytes(raw, 'little')


def free(c, i, side, role, human, preparing=False):
    b = c.b
    return (human is not None and i not in human and i in army(side) and i in b.units
            and c.side(i) == side and b.roles.get(i) == c.identities.get(i) == role
            and i not in c.manual and i not in c.assignments and i not in c.hidden
            and i not in c.targets and i not in c.busy and i not in c.retiring
            and i not in c.stagger and i not in c.relief and i not in b.scene.escorts
            and i not in getattr(c, 'storming', {}) and i not in getattr(c, 'garrisons', {})
            and i not in c.status.get('retreat_speed', {}).get('owners', ())
            and str(i) not in c.status.get('retreat_preparing', {})
            and (not c.sight or i not in c.sight.inactive)
            and (not c.inflight or c.inflight[0] != i)
            and not any(job[0] == i for job in c.jobs)
            and (i not in c.plans or preparing and c.plans[i] == ['突擊準備', None]))


def support_orders(sc):
    """Base and advance orders common to every possible branch of the event.

    Do not duplicate an escort, a retreat route, a special actor pursuit, a
    scripted disappearing unit or the bridge's reusable deployment events.
    """
    table = {}
    for e, branch, a in actions(sc, 220):
        if sc.modes[e] not in (2000, 4000, 6000):
            continue
        i = a[1]
        if i not in sc.roster or sc.roster[i][1] not in (0, 1, 2):
            continue
        if a[6] and a[7] in sc.forts and a[2:4] in ([9, 4], [9, 6], [1, 14], [3, 14]):
            kind = '守城' if a[2:4] in ([9, 6], [3, 14]) else '攻城'
            target = a[7]
        elif (a[2:4] == [9, 3] and a[4] and a[5] in sc.roster
              and (sc.roster[a[5]][1] == 0) != (sc.roster[i][1] == 0)):
            kind, target = '敵將', a[5]
        elif a[2:4] == [1, 14] and a[8] and not a[11] and land(*a[9:11]):
            kind, target = '移動', tuple(a[9:11])
        elif (sc.index == 201 and (e, i) in ((99, 13), (100, 28))
              and a[2:4] == [1, 14] and ints(sc.events[e])[12:16] == [180, 0, e - 99, 2]):
            # 貂蟬 / 侯成 sortie upon the corresponding gate breach.
            kind, target = '破門', e - 99
        else:
            continue
        table.setdefault(e, {}).setdefault(branch, set()).add((i, kind, target))
    result = {}
    for e, branches in table.items():
        common = branches.get(1, set())
        if ints(sc.events[e][:32])[6]:
            common = common & branches.get(2, set())
        if common:
            result[e] = sorted(common)
    return result


class Story:
    def __init__(self, sc):
        self.scene = sc
        self.launch = dispatches(sc)
        self.actors = {i for rows in self.launch.values() for i, *_ in rows}
        self.reserves = added(sc)
        self.support = support_orders(sc) if self.reserves else {}
        self.seen = self.last = None
        self.armed = set()
        self.marching = set()
        self.anchor = {}
        self.bases = {}
        self.tasks = {}
        self.assigned = {}
        self.preparing = {}
        self.counter_preparations = set()

    def cancel(self, i):
        self.counter_preparations.discard(i)
        self.anchor.pop(i, None)
        self.armed.discard(i)
        self.marching.discard(i)
        self.preparing.pop(i, None)
        self.assigned.pop(i, None)

    def disarm(self, c, i):
        self.armed.discard(i)
        self.anchor.pop(i, None)
        if i in c.manual or c.plans.get(i) != ['突擊準備', None]:
            return
        c.plans.pop(i, None)
        c.preparations.pop(i, None)
        c.states.pop(i, None)

    def native(self, c, done, fresh, human):
        """Arm named dispatches in advance without stopping a story route.

        Only a real PREPARE request can earn time. An unready dispatch
        keeps its normal SM5 order, without a speed or spirit bonus.
        """
        sc, f = self.scene, c.frame
        for e, rows in self.launch.items():
            sent = done & (1 << e)
            for i, role, branch, action in rows:
                if branch != 1:
                    continue
                # 魏延 defects immediately before dispatch. He cannot
                # carry preparation across the side change.
                if sc.index == 243 and e == 19:
                    continue
                side = sc.roster[i][1]
                valid = free(c, i, side, role, human, i in self.armed)
                if sent:
                    if i in self.armed:
                        target = objective(sc, e, i)
                        if (valid and fresh & (1 << e) and c.assault_ready(i)
                                and (target is None or c.assault_site(target, side))):
                            # Keep SM5's own route and target. Only audited
                            # non-fort dispatches have a negative event key.
                            goal = target if target is not None else -2-e
                            since = c.posture(i)['since']
                            self.disarm(c, i)
                            self.marching.add(i)
                            c.assaults[i] = (side, role, goal, f, since)
                            c.plans[i] = ['突擊', goal]
                            c.states[i] = '劇情突擊'
                            c.trace_order(i, f'劇情突擊 e{e} 目標={goal}')
                        else:
                            self.disarm(c, i)
                    self.anchor.pop(i, None)
                    continue
                r = c.posture(i)
                if not valid or not r.get('eligible') or not c.origin_valid(i, r):
                    if i in self.armed:
                        self.disarm(c, i)
                    self.anchor.pop(i, None)
                    continue
                pos = r['point']
                anchor, at = self.anchor.setdefault(i, (pos, f))
                if dist(anchor, pos) > IDLE_RADIUS:
                    if i in self.armed:
                        self.disarm(c, i)
                    self.anchor[i] = (pos, f)
                elif i not in self.armed and f - at >= FPS and not c.prepare_block(i):
                    self.armed.add(i)
                    c.preparations[i] = (side, role, PREPARE, f, f)
                    c.plans[i] = ['突擊準備', None]
                    c.states[i] = '劇情突擊準備'
                    c.trace_order(i, f'劇情突擊準備 e{e}')

    def request(self, c, side, kind, target, cause, priority, rush=False):
        # The original event has already dispatched its own actors. Optional
        # extra squads and free counterattacks are mod commander decisions.
        # One reserve per objective. A new loss supersedes an ordinary
        # support request. Never march the entire reserve as one stack.
        key = (side, kind, target)
        if any(goal == key and until > c.frame for goal, until in self.assigned.values()):
            return
        if key not in self.tasks or priority > self.tasks[key][0]:
            self.tasks[key] = (priority, c.frame + 12*FPS, cause, rush)

    def events(self, c, fresh):
        b, sc = c.b, self.scene
        for e, orders in self.support.items():
            if not fresh & (1 << e):
                continue
            for source, kind, target in orders:
                row = sc.roster[source]
                side = row[1]
                if (source not in b.units or source not in army(side) or not opponents_of(b, side)
                        or b.roles.get(source) != row[12]):
                    continue
                if kind == '破門':
                    gate = b.read(b.roster-0x2b8+GATES+GATE_SIZE*target, 12)
                    if len(gate) != 12:
                        continue
                    x, _, z = unpack_from('<3f', gate)
                    if 0 < x < 96000 and 0 < z < 96000:
                        point = validpoint((x/1000, z/1000))
                        self.request(c, side, '移動', point, f'e{e} 破門增援', 4)
                    continue
                rush = kind == '攻城' and any(i == source for i, *_ in self.launch.get(e, ()))
                priority = 3 if kind == '守城' else 1 if kind == '敵將' else 2
                self.request(c, side, kind, target, f'e{e}', priority, rush)
        # A missing or disputed garrison is not a capture. Compare only
        # consecutive confirmed owners and never infer losses on attachment.
        sides = (0, 1, 2) if three_way(b) else (0, 1)
        for side in sides:
            others = set().union(*(bases_for(b, s) for s in sides if s != side))
            for j in bases_for(b, side) - others:
                previous = self.bases.get(j)
                if previous in opponents_of(b, side):
                    self.request(c, previous, '攻城', j, '失守反攻', 3, True)
                self.bases[j] = side

    def valid_job(self, c, i, cmd):
        b = c.b
        human = players(b)
        if i not in self.assigned:
            # Contact can enqueue a hold just before direct player control.
            return human is not None and i not in human
        side, role = self.reserves[i]
        if (human is None or i in human or i in c.manual or i not in army(side) or not opponents_of(b, side)
                or i == reserved_adviser(c, side)
                or i not in b.units or b.roles.get(i) != role or i in c.retiring
                or i in c.status.get('retreat_speed', {}).get('owners', ())
                or str(i) in c.status.get('retreat_preparing', {})):
            return False
        if i in self.preparing and not c.assault_site(self.preparing[i], side):
            return False
        if cmd[3] == 4:
            return c.assault_site(cmd[7], side)
        if cmd[3] == 6:
            return cmd[7] in bases_for(b, side) and cmd[7] not in enemies_bases(b, side)
        return True

    def ready_reserves(self, c, human):
        f = c.frame
        for i, target in list(self.preparing.items()):
            side, role = self.reserves[i]
            takeover = (i in self.counter_preparations and c.points is not None
                        and cpu_side(side, c.status.get('war', {}).get('mode')))
            if (c.inflight and c.inflight[0] == i) or any(job[0] == i for job in c.jobs):
                continue
            if (takeover or i == reserved_adviser(c, side)
                    or not free(c, i, side, role, human, True)
                    or c.plans.get(i) != ['突擊準備', None]
                    or not c.assault_site(target, side)):
                self.preparing.pop(i, None)
                self.counter_preparations.discard(i)
                self.assigned.pop(i, None)
                self.disarm(c, i)
            elif c.assault_ready(i) and not c.jobs and not c.inflight and not c.b.pending:
                try:
                    c.order(i, '突擊', target, side, automatic=True)
                except Offline:
                    continue
                self.preparing.pop(i, None)
                self.assigned[i] = ((side, '攻城', target), f + 45*FPS)
                return

    def assign(self, c, human):
        self.ready_reserves(c, human)
        b, f = c.b, c.frame
        if b.pending or c.jobs or c.inflight or f < 5*FPS:
            return
        for key, (_, until, cause, rush) in sorted(self.tasks.items(), key=lambda pair: -pair[1][0]):
            side, kind, target = key
            if (f > until or not opponents_of(b, side) or kind == '攻城' and not c.assault_site(target, side)
                    or kind == '守城' and target not in bases_for(b, side)):
                del self.tasks[key]
                continue
            if (cause == '失守反攻' and c.points is not None
                    and cpu_side(side, c.status.get('war', {}).get('mode'))):
                # The F7 field commander weighs this loss with all other
                # fronts. Only the original story dispatches bypass it.
                c.__dict__.setdefault('yellow_retake' if side == 2 else 'retake', {})[target] = f + 45*FPS
                del self.tasks[key]
                continue
            if kind == '敵將':
                if (target not in b.units or b.roles.get(target) != self.scene.roster[target][12]
                        or target not in hostile_army(b, side) or not c.sight):
                    continue
                point = c.map_position(target, side)
                if point is None:
                    continue
            else:
                point = target if kind == '移動' else self.scene.forts[target]
            options = []
            adviser = reserved_adviser(c, side)
            for i, (team, role) in self.reserves.items():
                # Extra reserves are discretionary. Native actors and their
                # explicit dispatches are handled independently in native().
                if (side != team or i == adviser or not free(c, i, side, role, human)
                        or i in self.scene.protected or i in self.scene.bosses
                        or f < self.assigned.get(i, (None, 0))[1]
                        or f < c.deployment.get(i, (None, 0))[1]):
                    continue
                r = c.posture(i)
                if not r.get('general') or r['combat'] or r['surge_end'] > f:
                    continue
                prepare = rush and not c.prepare_block(i)
                options.append((rush and not prepare, dist(b.units[i], point), i, prepare))
            if not options:
                continue
            _, _, i, prepare = min(options)
            order = '突擊準備' if prepare else kind
            try:
                c.order(i, order, None if prepare else target, side, automatic=True)
            except Offline:
                continue
            if prepare:
                self.preparing[i] = target
                if cause == '失守反攻':self.counter_preparations.add(i)
            self.assigned[i] = (key, f + 45*FPS)
            c.trace_order(i, f'增援 {cause} {order} {target}')
            del self.tasks[key]
            return

    def step(self, c):
        b, f = c.b, c.frame
        if not self.reserves and self.seen is not None and all(
                self.seen & (1 << e) for e in self.launch):
            return
        if self.last is not None and f - self.last < 6:
            return
        flags, human = completed(b), players(b)
        if flags is None or human is None:
            return
        # Do not replay old missions on panel reconnect, after a large
        # time jump, or when the bridge reuses a completed deployment row.
        first = self.seen is None or f - self.last > FPS
        fresh = 0 if first else flags & ~self.seen
        self.seen = flags if first else self.seen | flags
        self.last = f
        if first:
            self.tasks.clear()
            self.bases.clear()
            for i in tuple(self.armed):
                self.disarm(c, i)
        if self.launch:
            self.native(c, self.seen, fresh, human)
        if self.reserves:
            self.events(c, fresh)
            self.assign(c, human)
