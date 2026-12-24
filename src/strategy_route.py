"""Terrain decisions shared by the two commanders and the combat reader.

All points are in map squares. Only SM5 moves the troops. No retreat-only
gate permissions, temporary units, new skill checks or resource reservations.
"""
from dataclasses import dataclass
from functools import lru_cache
from math import dist
from types import SimpleNamespace

from retreat_route import DROP_RANGE, allowed, cell, centre, exits, gate_key, path
from stratagems import FPS, valid_point
from vision import gate_limit


def _node(grid, tile):
    return grid[96 * tile[1] + tile[0]]


@lru_cache(maxsize=128)
def _path(area, grid, cells, doors, held, origin, goal, blocked):
    view = SimpleNamespace(area=area, grid=grid, cells=dict(cells), forts={-1: goal})
    return tuple(path(view, dict(doors), held | {-1}, origin, -1, blocked))


def _steps(scene, gates, held, origin, goal, blocked=frozenset()):
    # The stock grid is immutable. Include live access and both endpoint
    # cells in the key so a door closing or the caster moving invalidates it.
    return _path(scene.area, bytes(scene.grid), tuple(scene.cells.items()),
                 gate_key(gates), frozenset(held), origin, goal, blocked)


def _drop(area, source, target):
    links = exits(area)
    return (source, target) in links and (target, source) not in links


def downhill_step(scene, start, goal, gates, held, node):
    """Grant a drop only on the actual high side just before a one-way edge."""
    if (type(node) is not int or not 0 < node < 128 or gates is None
            or not valid_point(start) or not valid_point(goal)
            or not getattr(scene, 'grid', None) or len(scene.grid) != 9216
            or not hasattr(scene, 'cells') or not hasattr(scene, 'area')
            or _node(scene.grid, cell(start)) != node):
        return False
    try:
        for p in _steps(scene, gates, held, cell(start), cell(goal))[:DROP_RANGE]:
            other = _node(scene.grid, p)
            if other != node:
                return _drop(scene.area, node, other)
    except (ValueError, TypeError, AttributeError, IndexError, KeyError):
        # An incomplete live sight sample cannot authorize downhill movement.
        return False
    return False


def _straight(scene, gates, held, start, end):
    """Test every grid crossing, including both sides of a diagonal corner."""
    x, z = start
    dx, dz = end[0]-x, end[1]-z
    sx, sz = (1 if dx > 0 else -1), (1 if dz > 0 else -1)
    i, j = cell(start)
    u, v = cell(end)
    while (i, j) != (u, v):
        fx = (i+(sx > 0)-x)/dx if i != u else 2.
        fz = (j+(sz > 0)-z)/dz if j != v else 2.
        a = (i, j)
        if fx <= fz:
            i += sx
        if fz <= fx:
            j += sz
        b = (i, j)
        if fx == fz:
            for corner in ((a[0], j), (i, a[1])):
                if not (allowed(scene, gates, held, a, corner)
                        and allowed(scene, gates, held, corner, b)):
                    return False
        elif not allowed(scene, gates, held, a, b):
            return False
    return True


@dataclass(frozen=True)
class Leg:
    point: tuple
    goal: tuple
    edge: tuple = None
    failed: frozenset = frozenset()
    retries: int = 0
    attack: bool = False


def can_attack(scene, gates, held, pos, target, height):
    """Shared range test for releasing disengage and sending a pursuit attack."""
    return bool(gates is not None and valid_point(pos) and valid_point(target)
                and getattr(scene, 'grid', None) and len(scene.grid) == 9216
                and dist(pos, target) <= 1.5 and abs(height) <= 1.4
                and all(0 < _node(scene.grid, cell(p)) < 128 for p in (pos, target))
                and gate_limit(scene.grid, gates, pos, target) == 1.
                and _straight(scene, gates, held, pos, target))


def steer(scene, gates, held, pos, target, chase, height, frame, previous=None):
    """Return a legal native waypoint, a close attack, or None for hold."""
    if gates is None or not valid_point(pos) or not valid_point(target):
        return None
    start, goal = cell(pos), cell(target)
    if not all(0 < _node(scene.grid, p) < 128 for p in (start, goal)):
        return None
    if chase and can_attack(scene, gates, held, pos, target, height):
        return Leg(goal, goal, attack=True)
    if start == goal:
        return Leg(goal, goal)

    # Keep the current leg until reached. A new endpoint, displacement or
    # changing gate invalidates the old leg. Steering retries are free.
    old = previous[3] if previous else None
    retries, failed, drifting = 0, frozenset(), False
    if old and not old.attack and old.goal == goal and start != old.point:
        elapsed = frame - previous[1]
        progress = dist(previous[2], centre(old.point)) - dist(pos, centre(old.point))
        drifting = elapsed >= FPS and progress < -.2
        stuck = drifting or elapsed >= 2*FPS and progress < .35
        failed = old.failed
        if stuck:
            retries = old.retries+1
            # A stalled gate should first be approached from the right lane.
            # Only skip that crossing if the approach also failed.
            if old.edge and retries >= 2 and dist(start, old.edge[0]) <= 1.5:
                failed |= {old.edge}
        elif old.retries and progress < .35:
            retries = old.retries

    steps = _steps(scene, gates, held, start, goal, failed)
    if not steps and failed:
        # A temporary jam must never permanently block the sole legal exit.
        failed = frozenset()
        steps = _steps(scene, gates, held, start, goal)
    if not steps:
        return None
    if (old and old.retries and retries == old.retries and old.point in steps
            and _straight(scene, gates, held, pos, centre(old.point))):
        return old
    edge = None
    leg = steps
    for k, (a, b) in enumerate(zip((start,) + steps, steps)):
        src, dst = _node(scene.grid, a), _node(scene.grid, b)
        if src != dst and (src in gates or dst in gates or _drop(scene.area, src, dst)):
            # Put the unit in the correct lane, then just across the gate or
            # cliff. Never give SM5 a point behind a nearer closed gate.
            edge = (a, b)
            leg = steps[:k] if k > 1 else steps[:k+1]
            break
    if retries and (edge or retries > 1 or drifting):
        # Use a nearer corner while pinned in a fight. Keep trying on
        # future ticks even when the target has not changed coordinates.
        leg = leg[:1 if retries % 2 == 0 else 2]
    point = next((p for p in reversed(leg) if _straight(scene, gates, held, pos, centre(p))), leg[0])
    return Leg(point, goal, edge or (start, steps[0]), failed, retries)
