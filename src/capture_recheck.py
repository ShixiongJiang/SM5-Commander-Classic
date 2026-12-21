"""Revalidate an accepted fort attack before asking SM5 to resume its route.

The engine may choose a path before the field reader sees order 4. Never
replace the objective with a waypoint, re-arm a charge or spend points again.
"""
from math import dist
from typing import NamedTuple
from orders import Offline, bases_for, capture
from downhill import route_regions, closed_links
from retreat_route import cell, centre
from retreat_speed import point, word
from strategy_route import _steps, _node, _drop
from stratagems import FPS
from vision import read_gates


class Watch(NamedTuple):
    team: int
    role: int
    site: int
    start: int
    origin: tuple
    surge: tuple
    token: str
    mode: str
    manual: bool
    checked: bool = False
    redirected: int = -1


def watch(c, batch):
    job, intent = batch
    i, cmd, _, _, extra, wake, role, _, team, _ = job
    b = c.b
    if (not c.token or not intent or intent[0] not in ('攻城', '總攻', '突擊')
            or extra or wake or cmd != capture(i, cmd[7]) or i not in b.units
            or not c.assault_site(cmd[7], team)):
        return
    c.capture_checks[i] = Watch(team, role, cmd[7], b.frame, b.units[i],
        c.assaults.get(i), c.token, c.status.get('war', {}).get('mode'), i in c.manual)


def _current(c, i, w, state):
    b = c.b
    r = state.get('postures', {}).get(str(i), {})
    # A verified native capture can survive both the initial six-second
    # path check and local contact. Do not extend charge orders this way.
    marching = not w.surge and r.get('capture_site') == w.site
    if (b.frame < w.start or w.token != state.get('token')
            or not -FPS <= b.frame - state.get('frame', -FPS) <= FPS
            or state.get('war', {}).get('mode') != w.mode or (i in c.manual) != w.manual
            or i not in b.units or b.roles.get(i) != w.role or c.side(i) != w.team
            or (r.get('command_side', r.get('team')), r.get('role')) != (w.team, w.role)
            or not marching and (b.frame-w.start > 6*FPS or r.get('combat', True))
            or r.get('encounter') or c._cannot_attack(i, state)
            or not c.assault_site(w.site, w.team) or c.assaults.get(i) != w.surge
            or c.plans.get(i) != (['突擊', w.site] if w.surge else None)
            or i in c.assignments or i in c.busy or i in c.trap_requests
            or (c.story and (i in c.story.assigned or i in c.story.actors))):
        return False
    return True


def _backwards(b, i, w, gates):
    sc, held = b.scene, bases_for(b, w.team)
    goal, pos = sc.forts[w.site], b.units[i]
    if gates is None or dist(pos, goal) < dist(w.origin, goal)+1.25:
        return False
    start, now = cell(w.origin), cell(pos)
    regions = route_regions(sc.area, _node(sc.grid, goal), closed_links(sc, gates, held))
    if any(_node(sc.grid, t) not in regions for t in (start, now)):
        return False
    before = _steps(sc, gates, held, start, goal)
    after = _steps(sc, gates, held, now, goal)
    if not before or len(after) < len(before)+1:
        return False
    # Legitimate turns may temporarily take a unit away from a fort.
    # It must also be going away from the first stretch of the legal path.
    next_point = centre(before[min(3, len(before)-1)])
    return (dist(pos, next_point) >= dist(w.origin, next_point)+1 and
            any(_drop(sc.area, _node(sc.grid, p), _node(sc.grid, q))
                for p, q in zip((now,)+after, after)))


def _confirmed(c, i, w, status, diversion=None):
    from story_ai import players
    b = c.b
    state = status(b)
    if not _current(c, i, w, state) or state['frame'] < w.start:
        return False
    r = state['postures'][str(i)]
    if w.surge and (r.get('phase') != 'march' or tuple(r.get('order', ())) != w.surge):
        return False
    human = players(b)
    if human is None or i in human:
        return False
    if diversion is not None:
        if (w.surge or r.get('capture_site') != w.site or r.get('capture_return') != diversion
                or b.scene.base_at(*(v*1000 for v in b.units[i])) == w.site):
            return False
    elif r.get('combat', True) or not _backwards(b, i, w, read_gates(b.scene, b.read, b.roster-0x2b8)):
        return False
    # Verify the native objective and relevant permission after Bridge.refresh.
    # Do not touch any route memory or react to a scripted replacement.
    raw = b.read(0x75d498, 4)
    if len(raw) != 4 or word(raw, 0) <= 0x100000:
        return False
    row = b.read(word(raw, 0)+144*i, 144)
    return (len(row) == 144 and word(row, 88) == i and row[120]&1 and row[122]&(1 if diversion is not None else 4)
            and word(row, 108) == 4 and row[129] == w.site
            and b.scene.cells.get(row[133]) == w.site
            and point(row, 32) == b.scene.forts[w.site] and b.read(0x75d498, 4) == raw)


def update(c, status):
    b = c.b
    for i, w in tuple(c.capture_checks.items()):
        # The first field publication can still describe the fight that was
        # in progress when the player clicked. Wait for SM5 to acknowledge.
        if 0 <= b.frame-w.start < FPS:
            continue
        if not _current(c, i, w, c.status):
            c.capture_checks.pop(i, None)
            continue
        if b.pending or c.jobs or c.inflight:
            continue
        r = c.status['postures'][str(i)]
        marching = not w.surge and r.get('capture_site') == w.site
        diversion = r.get('capture_return') if marching else None
        if diversion is not None:
            # The field reader has set disengage and still sees the enemy
            # lock a second later. Refresh once per distinct diversion.
            if diversion == w.redirected or not w.start <= diversion <= b.frame-FPS:
                continue
        elif (w.checked or b.frame-w.start > 6*FPS or r.get('combat', True)
              or not _backwards(b, i, w, getattr(c.sight, 'gates', None))):
            continue
        if marching:
            c.capture_checks[i] = w._replace(checked=True, redirected=diversion or -1)
        else:
            del c.capture_checks[i]
        try:
            # Channel.poll handles the acknowledgement as for a saved escort.
            b.issue(i, capture(i, w.site), '返回攻城路線' if diversion is not None else '重新尋路',
                    check=lambda: _confirmed(c, i, w, status, diversion))
        except Offline:
            pass  # A busy native queue takes precedence over optional upkeep.
        return
