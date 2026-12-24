"""Temporarily aim a paid attack at its interceptor without replacing the paid goal."""
from dataclasses import dataclass
from struct import unpack_from

from factions import native_side
from march_contact import chief, order_row, withdrawing
from orders import Offline, attack, shortname
from story_ai import players
from stratagems import FPS


@dataclass
class Route:
    token: str
    goal: tuple
    source: tuple
    protected: tuple
    sent: int
    guard: tuple = ()


def _identity(c, i):
    if i in c.b.units and c.b.roles.get(i) == c.identities.get(i):
        q = chief(c, i)
        if q:
            return q.owner, q.team, q.role, q.slot


def watch(c, batch):
    # Only paid attacks, including every member of a paid mass attack. Other
    # native type-3 orders can belong to events, taunts or incidental contact.
    job, intent = batch
    i, cmd, _, _, extra, wake, role, goal, side, _ = job
    if (not c.token or not c.sight or extra or wake or not goal or not goal[2]
            or intent not in (('敵將', goal[0]), ('總攻', ('敵將', goal[0])))
            or cmd != attack(i, goal[0])):
        return
    src, dst = _identity(c, i), _identity(c, goal[0])
    if src and dst and src[1:3] == (side, role) and dst[2] == goal[1]:
        c.guard_routes[i] = Route(c.token, goal, src, dst, c.b.frame)


def _get(table, i):
    return table.get(str(i), table.get(i)) if isinstance(table, dict) else None


def _order(b, i):
    row = order_row(b, i)
    if not row:
        return row
    # The assigned officer is +96. +116 is only SM5's incidental contact.
    return unpack_from('<I', row, 108)[0], unpack_from('<I', row, 96)[0]


def _fresh(c, state):
    return (c.token and state.get('token') == c.token
            and isinstance(state.get('guard_candidates'), dict)
            and abs(c.b.frame - state.get('frame', -FPS)) <= FPS)


def _active(c, i, route, state, human):
    # The exact acknowledged goal object distinguishes a new attack on
    # the same opponent from a continuation of the old one.
    return (route.token == c.token and c.guard_routes.get(i) is route
            and c.targets.get(i) is route.goal and c.valid_goal(route.goal, route.source[1], accepted=True)
            and human is not None and i not in human and route.goal[0] not in human
            and _identity(c, i) == route.source and _identity(c, route.goal[0]) == route.protected
            and not c._cannot_attack(i, state)
            and not any(i in getattr(c, key, ()) for key in (
                'assignments', 'busy', 'plans', 'trap_requests', 'marches', 'relief',
                'storming', 'storm_capture', 'garrisons'))
            and not (c.story and (i in c.story.assigned or i in c.story.actors)))


def _selected(c, i, route, state, human):
    """Use the combat reader's decision for the original goal, never the guard's guard."""
    a = route.goal[0]
    j = _get(_get(state['guard_candidates'], i), a)
    if j is None:
        # An explicit empty report releases the current interceptor.
        return route.protected
    if (type(j) is not int or not 2 <= j < 60 or j == a or j in human
            or native_side(j) != route.protected[1] or j in c.hidden
            or withdrawing(c, state, j) or j in c.stagger
            or _get(state.get('guard_orders'), j) != a or _order(c.b, j) != (7, a)):
        return None
    return _identity(c, j)


def update(c, status):
    b = c.b
    if b.pending or c.jobs or c.inflight or not c.sight or not _fresh(c, c.status):
        return
    human = players(b)
    if human is None:
        return
    for i, route in tuple(c.guard_routes.items()):
        if c.status['frame'] <= route.sent:
            continue
        if not _active(c, i, route, c.status, human):
            del c.guard_routes[i]
            continue
        current = route.guard or route.protected
        actual = _order(b, i)
        if actual is None:
            continue
        if actual != (3, current[0]):
            # The scenario or a different command took over. Never fight it.
            del c.guard_routes[i]
            continue
        chosen = _selected(c, i, route, c.status, human)
        if not chosen or chosen == current:
            continue
        if chosen[0] == current[0]:
            # A reinforcement took over the old guard's slot.
            del c.guard_routes[i]
            continue

        def confirm():
            c.refresh_sight()
            now, live = status(b), players(b)
            return (c.sight and not c.jobs and not c.inflight and _fresh(c, now)
                    and now['frame'] >= c.status['frame']
                    and not (c.story_control and c.story_control.reason(b, i, force=True))
                    and _active(c, i, route, now, live)
                    and _order(b, i) == actual and _selected(c, i, route, now, live) == chosen)

        # Channel.poll acknowledges this move without an inflight paid job.
        # Keep the original panel label, budget, story state and message feed.
        label = '恢復進攻' if chosen == route.protected else '護衛攔截'
        try:
            if b.issue(i, attack(i, chosen[0]), label + shortname(chosen[0]), check=confirm) is not False:
                route.guard = () if chosen == route.protected else chosen
                route.sent = b.frame
        except Offline:
            pass
        return
