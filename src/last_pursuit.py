"""Paid priority orders against confirmed last commanders, with no global sight grant."""
from math import dist

from command_points import FPS
WINDOW_SECONDS = 10
from factions import cpu_side, hostile_army, opponents_of
from orders import Bridge, army, bases_for
from retreat_route import with_walls
from story_ai import free, players, reserved_adviser
from stratagems import reachable
import vision


def _gates(c):
    return with_walls(c.b, c.sight.gates) if isinstance(c.b, Bridge) else c.sight.gates


def _window(c):
    return c.token, c.frame // (WINDOW_SECONDS * FPS)


def _scripted(c, ai, i):
    # Story.actors is a static list, including the chiefs in 204 and 232.
    # Keep an unplayed launch reserved, then release it once the actual native
    # leg, active preparations and scripted control have finished.
    if c.frame < ai.native.get(i, 0):return True
    story = c.story
    if not story:return False
    if (i in story.preparing or i in story.armed or i in story.marching
            or c.frame < story.assigned.get(i, (None, 0))[1]):
        return True
    if i not in story.actors:return False
    events = [e for e, rows in story.launch.items() if any(j == i for j, *_ in rows)]
    return not events or not all((story.seen or 0) & (1 << e) for e in events)


def _available(c, ai, i, row, humans, queued=None):
    b, side, sc = c.b, ai.side, c.b.scene
    role = row.get('role')
    chief = sc.chiefs.get(side)
    if (i not in army(side) or i not in b.units or i in humans or i in c.manual
            or role is None or b.roles.get(i) != role or c.identities.get(i) != role
            or c.side(i) != side or row.get('command_side', side) != side or row.get('hp', 0) <= 0
            or i in sc.escorts or i in sc.linked or i in c.assignments or i in c.targets
            or i in c.relief or i in c.plans or i in c.busy or i in c.assaults
            or i in ai.charges.team or i in ai.preparing or i in c.trap_requests
            or i in c.marches or i in getattr(c,'storming', ())
            or i in getattr(c,'garrisons', ()) or i in ai.staged and i not in ai.used
            or i != chief and (i in ai.blocked or i in sc.commanders or i in sc.protected)
            or _scripted(c, ai, i) or c._cannot_attack(i, c.status)
            or c.guarding(i, side, ignore=queued) or not c.posture(i).get('general')):
        return False
    return queued is not None or free(c, i, side, role, humans)


def pursue(c, ai, rows, stop):
    """One ordinary named order per urgent window, before voluntary actions."""
    b, side = c.b, ai.side
    if (not getattr(getattr(c, 'sight', None), 'last_chiefs', None) or not c.token or not c.points
            or ai.pending or getattr(ai,'pursuit_window',None) == _window(c)
            or c.status.get('token', c.token) != c.token
            or abs(c.frame-c.status.get('frame',0)) > FPS or not c.points.can(side)
            or not cpu_side(side,c.status.get('war',{}).get('mode'),c)
            or not opponents_of(b,side) or c.sight.gates is None):
        return False
    targets = vision.collapsed_targets(c, side)
    if not targets:
        return False
    humans = players(b) if hasattr(b,'read') else None
    if humans is None:return False
    ai.events(c, c.frame)
    chief, adviser = b.scene.chiefs.get(side), reserved_adviser(c, side)
    # In a three-army battle avoid leaving the second exposed chief unopposed.
    assigned = {j:sum(1 for i,goal in c.targets.items()
                      if i in b.units and c.side(i)==side and goal[2] and goal[0]==j)
                for j in targets if j in hostile_army(b,side)}
    choices = []
    for i, row in rows.items():
        if i in stop or not _available(c, ai, i, row, humans):continue
        priority = 2 if i==adviser else 1 if i==chief else 0
        for j in assigned:
            choices.append((priority, assigned[j], dist(b.units[i],targets[j]), i, j))
    if not choices:return False
    gates = _gates(c)
    if gates is None:return False
    held = bases_for(b, side)
    for _,_,_,i,j in sorted(choices):
        if reachable(b.scene,b.units[i],targets[j],gates,held) and ai.send(c,i,'敵將',j):
            ai.pursuit_job = ai.pending[0]
            return True
    return False


def valid(c, ai, job):
    """A reserve, ownership change or revoked delegation voids an unaccepted chase."""
    i, j, side = job[0], job[7][0], ai.side
    war = c.status.get('war', {})
    targets = vision.collapsed_targets(c, side)
    if (c.status.get('token', c.token) != c.token or not cpu_side(side,war.get('mode'),c)
            or j not in hostile_army(c.b,side)
            or j not in targets or c.sight.gates is None):
        return False
    humans = players(c.b) if hasattr(c.b,'read') else None
    rows = war.get('units', {})
    row = rows.get(str(i), rows.get(i, {}))
    if humans is None or not _available(c, ai, i, row, humans, queued=job):return False
    gates = _gates(c)
    return gates is not None and reachable(c.b.scene,c.b.units[i],targets[j],
                                           gates,bases_for(c.b,side))


def sent(c, ai, job):
    ai.pursuit_window = _window(c)
    ai.pursuit_job = None
    ai.advancing.pop(job[0],None)
