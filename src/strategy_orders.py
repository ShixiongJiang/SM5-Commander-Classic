"""Paid panel stratagems and native orders for formations under control."""
from collections import deque
from dataclasses import dataclass, replace
from campaign import ROLES, squad_type
from command_points import FPS, UNIT
from order_notices import announce, preparation_notice
from factions import opponents_of, three_way, cpu_side, native_side, hostile_army, tactical_side
from orders import (Bridge, Offline, army, attack, bases_for, distance, hold, land,
                    require, shortname, validpoint, waypoint)
from stratagems import (COSTS, KINDS as CONTROL_KINDS, ORDER_KINDS as KINDS, PREPARATIONS,
                        RANGE, followers, reachable, send_order, valid_point)
from strategy_route import centre, steer


def _players(b):
    if not hasattr(b, 'read'):
        return set()
    from story_ai import players
    return players(b)


def _current(b, i, side, role):
    return (type(i) is int and 2 <= i < 60 and side in (0, 1, 2)
            and i in b.units and i in army(side) and role is not None
            and b.roles.get(i) == role)


def _officer(c, i, side, human):
    b = c.b
    return (type(i) is int and human is not None and i not in human
            and _current(b, i, side, c.identities.get(i)) and c.side(i) == side
            and b.roles[i] in ROLES and i in b.scene.roster
            and not squad_type(b.scene.roster[i]) and i not in getattr(b.scene, 'linked', {})
            and i not in c.stagger and i not in c.hidden)


def _caster_error(c, i, side, human, automatic, *, preview=False, kind=None):
    story = getattr(c, 'story_block', None)
    if story and (reason := story(i)):
        return reason
    if automatic:
        if (not opponents_of(c.b,side) or not cpu_side(side, c.status.get('war', {}).get('mode'))
                or (getattr(c,'panel_request',None) is not None and not cpu_side(side,c.panel_request))
                or i in c.manual):
            return '電腦指揮未啟用'
    elif not c.mass_enabled(side):
        return '觀戰模式不可下令'
    if c.strategy_points is None or not c.strategy_points.ready:
        return '等待策略點同步'
    if not c.frame or not c.token or c.status.get('token') != c.token:
        return '等待戰場同步後再施計'
    if isinstance(c.b, Bridge) and getattr(c.sight, 'gates', None) is None:
        return '等待地圖與城門狀態同步'
    if not _officer(c, i, side, human):
        return '須由可受令的具名武將施計'
    if (i in c.busy or c.hiding(i) or i in c.retiring
            or i in getattr(c.sight, 'inactive', ())
            or i in c.status.get('retreat_speed', {}).get('owners', ())
            or str(i) in c.status.get('retreat_preparing', {})):
        return '部隊暫時無法施計'
    if i in c.strategy_pending:
        return '此隊的計略尚在判定中'
    # Both commanders may identify targets while waiting for income.
    if preview:
        return ''
    # A cast is independent of the existing movement order and its reservation.
    if kind is not None and kind not in COSTS:
        return '計略無效'
    cost = COSTS[kind] if kind is not None else min(COSTS.values())
    if c.strategy_points.available(side) < cost * UNIT:
        return f'施計需要 {cost} 策略點'
    if kind in PREPARATIONS:
        if (c.plans.get(i,(None,))[0] in PREPARATIONS or i in c.assaults
                or c.inflight and c.inflight[0] == i or any(job[0] == i for job in c.jobs)):
            return '部隊正在執行其他任務'
        if str(i) in c.status.get('trap_preparations', {}):
            return '此隊已有準備中的計策或已設伏'
        eligible = c.status.get('trap_eligibility', {}).get(str(i), {})
        if (abs(c.frame-c.status.get('frame', 0)) > FPS or not isinstance(eligible, dict)
                or not isinstance(eligible.get(kind), str)):
            return '等待戰場同步後再準備'
        return eligible[kind]
    return ''


def allowed(c, side, i, kind=None, *, automatic=False):
    return not _caster_error(c, i, side, _players(c.b), automatic, kind=kind)


def _eligible(c, i, side, j, human):
    return (j in hostile_army(c.b, side) and _officer(c, j, native_side(j), human) and c.visible(j, side)
            and distance(c.b.units[i], c.b.units[j]) <= RANGE)


def targets(c, side, i, *, automatic=False):
    human = _players(c.b)
    if _caster_error(c, i, side, human, automatic, preview=True):
        return ()
    return tuple(j for j in hostile_army(c.b, side) if _eligible(c, i, side, j, human))


def _tile(point):
    if valid_point(point):
        return tuple(map(int, point))


def _validate(c, i, kind, target, side, automatic):
    b = c.b
    require(kind in KINDS, '計略無效')
    human = _players(b)
    error = _caster_error(c, i, side, human, automatic, kind=kind)
    require(not error, error)
    if kind in PREPARATIONS:
        require(target is None, '準備計策只能選擇本隊')
        return i, None
    j, point = target, None
    if kind == '偽報':
        require(isinstance(target, (list, tuple)) and len(target) == 2, '請指定敵將與目的地')
        j, point = target[0], _tile(target[1])
        require(point and land(*point), '請選擇可通行的目的地')
    require(_eligible(c, i, side, j, human), f'請選擇 {RANGE:g} 格內可見且未受控的敵將')
    if kind in ('偽報', '挑釁'):
        dest = point if point else b.units[i]
        require(reachable(b.scene, b.units[j], dest, getattr(c.sight, 'gates', None),
                          held=bases_for(b, native_side(j))), '敵軍無法到達該處')
    return j, point


def block(c, i, kind, target, side=0, *, automatic=False):
    try:
        _validate(c, i, kind, target, side, automatic)
    except Offline as exc:
        return str(exc)
    return ''


def cast(c, here, i, kind, target, side, *, automatic=False):
    j, point = _validate(c, i, kind, target, side, automatic)
    try:
        with c.strategy_points.payment(side, COSTS[kind]):
            who = {'command_side':side, 'target_side':native_side(j)} if three_way(c.b) else {}
            request = send_order(here, c.token, c.frame, kind, i, c.b.roles[i], j, c.b.roles[j], point, **who)
    except (OSError, ValueError) as exc:
        raise Offline('計略未傳達，請重試') from exc
    if kind in PREPARATIONS:
        # Do not reopen the button on a poll that predates acknowledgement.
        c.strategy_pending[i] = (request, c.frame + 2*FPS)
        # Leave a previous order intact until Field accepts the preparation.
        c.trap_requests[i] = (request, c.b.roles[i], side)
        c.plans.setdefault(i, [kind, None])
        announce(c, side, i, kind, cast_id=request)
        c.news = f'{shortname(i)}　{kind}'
    else:
        c.strategy_pending[i] = (request, c.frame)
        announce(c, side, i, kind, (j, point) if point else j, request)
        c.news = f'已施計　{shortname(i)} → {shortname(j)}　{kind}'
    return request


@dataclass(frozen=True)
class Control:
    role: int
    team: int
    end: int
    kind: str
    start: int = 0
    source: int = -1
    target: int = -1
    target_role: int = -1
    point: tuple = None
    reduction: float = 0
    confused: bool = False
    mission: tuple = None

    @property
    def label(self):
        return '混亂' if self.confused else self.kind


def _read(c, state):
    """Use only the authenticated battle snapshot, never a panel request file."""
    active = {}
    for key, row in state.get('stratagems', {}).items():
        i = int(key)
        kind = row['kind']
        if kind not in CONTROL_KINDS and kind != '止步':
            continue
        if kind == '挑釁' and (row['source'], row['source_role']) != (row['target'], row['target_role']):
            continue
        side = row.get('command_side', native_side(i))
        if tactical_side(side) != row['team']:continue
        active[i] = Control(row['role'], side, row['end'], kind, row['start'],
                            row['source'], row['target'], row['target_role'], _tile(row['point']))
    for key, (role, side, end, reduction, source, kind) in state.get('confusion', {}).items():
        if end > c.frame and tactical_side(native_side(int(key))) == side:
            active[int(key)] = Control(role, native_side(int(key)), end, kind, source=source,
                                       reduction=reduction, confused=True)
    # Auxiliary rows used for larger formations must follow their owner's lock.
    for child, parent in followers(c.b.scene).items():
        if parent in active and child not in active:
            row = active[parent]
            if _current(c.b, parent, row.team, row.role):
                active[child] = replace(row, role=c.b.roles.get(child))
    return active


def blocked(c, state, i):
    """Close the interval between the panel tick and final native dispatch."""
    if i in c.stagger:
        return True
    if not state or state is c.status:
        return False
    if c.token and state.get('token') != c.token:
        return True
    row = _read(c, state).get(i)
    return bool(row and row.start <= max(c.b.frame, state['frame']) and c.b.frame < row.end
                and _current(c.b, i, row.team, row.role))


def traitor(c, side, target, state=None):
    """A temporary attack target, without changing army, sight or ownership."""
    if target in followers(c.b.scene) or target in c.hidden:
        return
    if state is not None:
        if not c.token or state.get('token') != c.token:
            return
        row = _read(c, state).get(target)
    else:
        row = getattr(c,'controls',{}).get(target)
    if (row and row.kind == '離間' and not row.confused and row.team == side
            and row.start <= max(c.frame,c.b.frame) < row.end
            and _current(c.b,target,side,row.role)):
        return row


COUNTER = '迎擊離間'


def _same_effect(c, row, state=None):
    active = traitor(c, row.team, row.target, state)
    return bool(active and (active.role,active.start,active.end) == (row.target_role,row.start,row.end))


@dataclass
class Intercept:
    """Keep a single paid attack tied to exactly one live 離間 interval."""
    controller: object
    unit: int
    row: Control
    command: list
    leg: object

    def valid(self, state, *, handoff=False):
        c,i,row = self.controller,self.unit,self.row
        human = _players(c.b)
        if not (human is not None and i not in human and row.target not in human
                and _same_effect(c,row,state) and _current(c.b,i,row.team,row.role)
                and c.mass_enabled(row.team) and not c.story_block(i)
                and not blocked(c,state,i)):
            return False
        if handoff:
            # Refresh the pending waypoint in place so the point wallet
            # and the bridge still refer to the same unissued job.
            gates=getattr(c.sight,'gates',None)
            if isinstance(c.b,Bridge):
                from vision import read_gates
                gates=read_gates(c.b.scene,c.b.read,c.b.roster-0x2b8)
            cmd,leg=_command(c,i,row,gates)
            if leg is None:return False
            self.command[:]=cmd
            self.leg=leg
        return True

    def __call__(self):
        # Only an acknowledged order may retry for free.
        c,i = self.controller,self.unit
        if (i in c.manual and i not in c.stagger and _current(c.b,i,self.row.team,self.row.role)
                and not any(job[0]==i for job in c.jobs)):
            c.intercepts[i] = self.row
            c.forced[i] = self.command,c.frame,c.b.units[i],self.leg


def intercept(c,i,side,target,state):
    active=traitor(c,side,target,state)
    require(active and i!=target,'只有離間中的友軍可被迎擊')
    row=Control(c.b.roles[i],side,active.end,COUNTER,start=active.start,
                target=target,target_role=active.role)
    gates=getattr(c.sight,'gates',None)
    cmd,leg=_command(c,i,row,gates)
    require(leg is not None,'無法接近離間中的部隊')
    order=Intercept(c,i,row,cmd,leg)
    require(order.valid(state),'離間已解除或目標已離場')
    return order


def _counter_sync(c):
    for i,row in tuple(getattr(c,'intercepts',{}).items()):
        # A new order always supersedes a counter even if the previous
        # target is still affected. Never hold a replacement or a player.
        available = (i in c.manual and i not in c.stagger and i not in c.plans
                     and _current(c.b,i,row.team,row.role) and not c.story_block(i)
                     and not any(job[0]==i for job in c.jobs))
        if available and _same_effect(c,row) and c.mass_enabled(row.team):
            continue
        del c.intercepts[i]
        last = c.forced.pop(i,None)
        if available:
            c.manual.discard(i)
            c.states[i]='迎擊結束'
            if last and last[0][3]!=5:
                c.releasing[i]=row


def _cancel(c, i, *, story=False):
    if getattr(c,'intercepts',{}).pop(i,None):
        c.forced.pop(i,None)
    from wall_assault import forget
    forget(c, i)
    if c.story:
        c.story.cancel(i)
    from war_cpu import commander_for
    cpu = commander_for(c, i)
    if cpu:
        if cpu.pending and cpu.pending[0][0] == i:
            cpu.pending = None
        cpu.preparing.pop(i, None)
        cpu.advancing.pop(i, None)
        cpu.charges.active.pop(i, None)
        if i in cpu.charges.team:
            cpu.charges.cancel(c, keep=cpu.charges.team.keys() - {i})
    # Let the bridge acknowledge any command already sent, without running
    # its obsolete callback or restoring its movement/guard target.
    if c.inflight and c.inflight[0] == i:
        # A paid withdrawal can be interrupted between dispatch and the
        # bridge acknowledgement. Keep its destination, never its old leg.
        job=c.inflight
        if (not story and job[1][3]==14 and job[-1] is not None and job[3]
                and c.plans.get(i)==['撤退',job[-1]]
                and _current(c.b,i,job[-2],job[6])):
            job[3]()
        c.inflight = None
    c.cancel_hide(i)
    # A control takes priority over the active movement. Preserve only
    # an already accepted withdrawal, never an unissued or unrelated job.
    retreat = c.retiring.get(i)
    if (not story and retreat and c.identities.get(i) == c.b.roles.get(i)
            and c.plans.get(i) == ['撤退',retreat[0]]):
        c.retreat_paths.pop(i,None)
        c.detours.pop(i,None)
        c.retreat_launch.pop(i,None)
    else:
        retreat = None
        c.stop_retreat(i)
    c.busy.discard(i)
    c.halted.discard(i)
    for records in (c.plans, c.targets, c.guard_acks, c.assignments, c.relief,
                    c.deployment, c.assaults, c.preparations, getattr(c, 'garrisons', {}),
                    getattr(c, 'marches', {})):
        records.pop(i, None)
    if retreat:
        c.plans[i]=['撤退',retreat[0]]
    c.signals[:] = [s for s in c.signals if s[1] != i]


def discard_blocked(c):
    if c.stagger and c.jobs:
        c.jobs = deque(job for job in c.jobs if job[0] not in c.stagger)
        if c.points:
            c.points.reconcile(c.jobs)


def sync(c):
    state = c.status
    notice = state.get('stratagem_notice') or {}
    feed = getattr(c, 'order_feed', None)
    if feed is not None:
        for event in state.get('stratagem_notices') or (notice,):
            if event and -FPS <= c.frame - event['frame'] < 5*FPS:
                feed.resolve(event)
    if notice.get('id') and notice['id'] != c.strategy_notice:
        c.strategy_notice = notice['id']
        if -FPS <= c.frame - notice['frame'] <= 3*FPS:
            c.news = notice['text']
    traps = state.get('trap_preparations', {})
    receipts = set()
    for event in state.get('trap_notices', ()):
        if event and -FPS <= c.frame-event['frame'] < 5*FPS:
            receipts.add(event['id'])
            if feed is not None:
                text = preparation_notice(c, event)
                if text:c.news = text
    for i, (request, deadline) in tuple(c.strategy_pending.items()):
        row = traps.get(str(i), {})
        if (notice.get('id') == request or request in receipts or row.get('id') == request
                or state.get('frame', 0) > deadline):
            del c.strategy_pending[i]
            expected = c.trap_requests.pop(i, None)
            if (expected and (row.get('id'), row.get('role'), row.get('command_side', row.get('team'))) == expected
                    and row.get('kind') in PREPARATIONS and state['frame'] < row['ready']
                    and i not in c.retiring and _officer(c, i, expected[2], _players(c.b))):
                # The free native hold is part of this accepted preparation.
                # Never repeat it, even after a missed poll or an interruption.
                try:
                    c.order(i, '待機', None, expected[2], automatic=True)
                except Offline:
                    continue
                c.plans[i] = [row['kind'], c.jobs[-1]]
    if state and 'trap_preparations' in state:
        # The existing plan set excludes these officers from AI relocation,
        # relief, pursuit, retreat and storming. Release as soon as armed.
        preparing = {int(k): row for k, row in traps.items()
                     if row['kind'] in PREPARATIONS and state['frame'] < row['ready']
                     and _current(c.b, int(k), row.get('command_side', row['team']), row['role'])}
        for i, plan in tuple(c.plans.items()):
            if plan[0] in PREPARATIONS and i not in preparing and i not in c.strategy_pending:
                c.plans.pop(i, None)
                # A delayed acknowledgement must not apply an obsolete hold.
                if plan[1] is not None and c.jobs:
                    c.jobs = deque(j for j in c.jobs if j is not plan[1])
        for i, row in preparing.items():
            if (i not in c.retiring and i not in c.stagger
                    and not (getattr(c, 'story_block', None) and c.story_block(i))):
                c.plans.setdefault(i, [row['kind'], None])

    # A missed combat.json poll should not unlock orders. A fresh empty
    # snapshot can end a forced pursuit early (e.g. the caster was defeated).
    previous = c.controls
    current = _read(c, state) if state else previous
    observed = max(c.frame, state.get('frame', 0))
    c.controls = {i: r for i, r in current.items()
                  if r.start <= observed and c.frame < r.end and _current(c.b, i, r.team, r.role)}
    c.stagger = {i: (r.end-c.frame, r.reduction, r.kind) for i, r in c.controls.items()}
    for i, row in previous.items():
        if i in c.controls:
            continue
        last = c.forced.pop(i, None)
        if _current(c.b, i, row.team, row.role):
            if i in c.retiring and c.plans.get(i)==['撤退',c.retiring[i][0]]:
                # Recheck the destination, gates and actual release position.
                # The regular retreat tracker reissues this leg free of charge.
                c.retiring[i]=(c.retiring[i][0],c.frame,c.b.units[i])
                c.retreat_launch[i]=c.frame
                c.states[i]='繼續撤退'
                continue
            guard = getattr(c, 'story_control', None)
            if guard and guard.reason(c.b, i):
                # Hostile control still has priority. Only repair a native
                # pursuit/approach if we actually displaced it.
                if last and (cmd := guard.recovery(c.b, i)):
                    c.releasing[i] = replace(row, mission=cmd)
                c.states.pop(i, None)
                continue
            c.states[i] = '原地防守'
            if not last or last[0][3] != 5:
                c.releasing[i] = row
    for i, row in c.controls.items():
        old = previous.get(i)
        if not old or (old.role, old.team, old.start, old.kind) != (row.role, row.team, row.start, row.kind):
            _cancel(c, i)
            c.forced.pop(i, None)
            c.releasing.pop(i, None)
        elif row.kind=='離間' and (old.target,old.target_role)!=(row.target,row.target_role):
            # A new victim takes priority immediately, even within the
            # refresh interval of the old approach.
            c.forced.pop(i,None)
        c.states[i] = row.label
    discard_blocked(c)


def hold_valid(c, job):
    """Do not deliver a delayed preparatory hold to a player or a replacement."""
    i = job[0]
    plan = c.plans.get(i)
    if plan and plan[0] in PREPARATIONS and plan[1] is job:
        return _officer(c, i, job[8], _players(c.b)) and i not in c.retiring
    return True


def _command(c, i, row, gates):
    cmd, leg = _forced_order(c, i, row, gates)
    castle = getattr(c.b, 'fan_defense', None)
    if castle and (not castle.accepts(c.b, cmd)
                   or row.kind in ('挑釁',COUNTER) and not castle.permits(c.b, i, '敵將', row.target)
                   or row.kind in ('偽報','離間') and not castle.permits(c.b, i, '移動', row.point)):
        # Keep the control active. If the caster returns inside or the
        # flood resolves, the next check may resume the forced march.
        return hold(i, *castle.post(c.b.units[i])), None
    return cmd, leg


def _forced_order(c, i, row, gates):
    b = c.b
    chase = row.kind == '挑釁'
    if chase or row.kind == '偽報':
        goal, height = None, 0.
        if chase and row.target in hostile_army(b, row.team) and _current(b, row.target, native_side(row.target), row.target_role):
            goal = b.units[row.target]
            heights = getattr(b, 'heights', {})
            height = heights.get(i, 0.) - heights.get(row.target, 0.)
        elif not chase and row.point and land(*row.point):
            goal = centre(row.point)
            if distance(b.units[i], goal) < .55:
                return hold(i, *row.point), None
        if goal:
            leg = steer(b.scene, gates, bases_for(b, row.team), b.units[i], goal,
                        chase, height, c.frame, c.forced.get(i))
            if leg:
                cmd = attack(i, row.target) if leg.attack else waypoint(i, *leg.point)
                return cmd, leg
    elif row.kind in ('離間',COUNTER):
        # SM5 rejects attack opcodes between friendly slots. Close using
        # actual walkable legs. In reach, Betrayal settles both directions.
        same = _current(b,row.target,row.team,row.target_role)
        fort = row.target>=60 and row.target-60 in bases_for(b,row.team)
        if row.kind==COUNTER:
            goal = b.units[row.target] if same else None
        else:
            goal = centre(row.point) if (same or fort) and row.point and land(*row.point) else None
        if goal:
            leg=steer(b.scene,gates,bases_for(b,row.team),b.units[i],goal,
                      False,0.,c.frame,c.forced.get(i))
            if leg:
                if row.kind==COUNTER and distance(b.units[i],goal)<.55:
                    return hold(i,*validpoint(b.units[i])),leg
                return waypoint(i,*leg.point),leg
    return hold(i, *validpoint(b.units[i])), None


def _due(c, i, cmd):
    last = c.forced.get(i)
    if last is None:
        return True
    old, at, origin, leg = last
    elapsed = c.frame - at
    if cmd[3] != old[3]:
        return True
    if cmd[3] == 5:
        # A story dispatch can replace a hold even with no visible displacement.
        return ((elapsed >= 2*FPS and i in c.controls and not c.controls[i].confused)
                or elapsed >= FPS//2 and distance(origin, c.b.units[i]) > 1)
    if cmd != old:
        return elapsed >= FPS//2 or leg and tuple(old[9:11]) == tuple(map(int, c.b.units[i]))
    # No reliable native order ID is available. Refresh a stalled pursuit
    # or march periodically, without flooding the shared event channel.
    goal = c.b.units[cmd[5]] if cmd[3] == 3 else (cmd[9]+.5, cmd[10]+.5)
    if elapsed < 2*FPS:
        return False
    gap = distance(c.b.units[i], goal)
    if gap < 1.2 or distance(origin, goal)-gap < .35:
        return True
    c.forced[i] = (old, c.frame, c.b.units[i], leg)
    return False


def drive(c, latest):
    """One native order per acknowledgement. Initial control takes priority."""
    b = c.b
    _counter_sync(c)
    counters=getattr(c,'intercepts',{})
    if not (c.controls or c.releasing or counters) or b.pending or c.inflight or not c.frame:
        return
    human = _players(b)
    if human is None:
        return
    gates = getattr(c.sight, 'gates', None)
    todo = []
    for i, row in tuple(c.releasing.items()):
        if not _current(b, i, row.team, row.role) or i in human:
            del c.releasing[i]
            continue
        if any(job[0] == i for job in c.jobs):
            continue
        if row.mission and c.story_control.recovery(b, i) != row.mission:
            del c.releasing[i]
            continue
        cmd = list(row.mission) if row.mission else hold(i, *validpoint(b.units[i]))
        todo.append((1, 0, i, row, cmd, None))
    for i, row in (*c.controls.items(), *counters.items()):
        if i in human or not c.status or row.kind==COUNTER and row.target in human:
            continue
        if row.kind in ('挑釁','偽報','離間',COUNTER) and gates is None:
            continue
        cmd, leg = _command(c, i, row, gates)
        if i not in c.forced:
            todo.append((0, 0, i, row, cmd, leg))
        elif (not c.jobs or c.frame >= c.refresh_after) and _due(c, i, cmd):
            todo.append((2, c.forced[i][1], i, row, cmd, leg))
    if not todo:
        return
    priority, _, i, row, cmd, leg = min(todo)
    release = priority == 1

    def valid():
        humans = _players(b)
        if humans is None or i in humans or not _current(b, i, row.team, row.role):
            return False
        if row.kind==COUNTER and (c.story_block(i) or not release and row.target in humans):
            return False
        if isinstance(b, Bridge):
            state = latest(b)
            if not c.token or state.get('token') != c.token:
                return False
            current = _read(c, state).get(i)
            if release and current and current.end > b.frame:
                return False
            if not release and row.kind==COUNTER:
                if current or row.target in humans or not _same_effect(c,row,state):
                    return False
            elif not release and current != row:
                return False
        if release:
            if row.mission and c.story_control.recovery(b, i, force=True) != row.mission:
                return False
            return i not in c.stagger and not any(job[0] == i for job in c.jobs)
        current_gates = gates
        if isinstance(b, Bridge) and row.kind in ('挑釁','偽報','離間',COUNTER):
            from vision import read_gates
            current_gates = read_gates(b.scene, b.read, b.roster-0x2b8)
            if current_gates is None:
                return False
        active = counters if row.kind==COUNTER else c.controls
        return (active.get(i) == row and row.start <= b.frame < row.end
                and _command(c, i, row, current_gates)[0] == cmd)

    text = shortname(i) + (' 恢復劇情' if row.mission else ' 原地防守' if release else ' ' + row.label)
    if b.issue(i, cmd, text, None, False, check=valid) is False:
        return
    if release:
        del c.releasing[i]
    else:
        c.forced[i] = (cmd, c.frame, b.units[i], leg)
        # Share an occupied bridge with other formations even if several
        # simultaneous effects need their native order renewed.
        c.refresh_after = c.frame + FPS//4
