"""Keep a live SM5 capture order moving past off-route field targets."""
from dataclasses import dataclass
from math import dist

from retreat_route import cell, centre, gate_key
from strategy_route import _steps
from stratagems import FPS


LEASH = 1.75             # map squares either side of the approach
CLEAR = 3 * FPS          # allow the formation to break contact before reacquisition


def position(q):
    return q.x / 1000., q.z / 1000.


@dataclass
class Contact:
    identity: tuple
    origin: tuple
    last: int
    route: tuple = None
    since: int = 0
    until: int = 0

    def outside(self, scene, gates, held, node, goal, pos, limit):
        if dist(pos, self.origin) <= limit:
            return False
        # Compute only on a potential diversion, once per contact. Use the
        # directed approach, not a line through a cliff, river or shut door.
        if self.route is None:
            # For a sealed destination, estimate the approach through that
            # base's doors. Leave intermediate gates closed. This distance
            # calculation cannot change actual access or issue a waypoint.
            doors = gates.get(node)
            if doors and all(state != 3 for _, _, _, state in doors):
                gates = {**gates, node: [(x, z, other, 3) for x, z, other, _ in doors]}
            steps = _steps(scene, gates, held, cell(self.origin), goal)
            self.route = tuple(map(centre, steps))
        return bool(self.route) and all(dist(pos, p) > limit for p in self.route)


class CaptureMarch:
    def __init__(self):
        self.contacts = {}

    def update(self, frame, scene, orders, groups, leaders, ownership, gates,
               blocked, posts):
        """Return only formations needing the native disengage bit this tick.

        An enemy's soldier or deputy can retain the lock long after its
        commander flees. Targets are squad indices, not formation indices.
        """
        old, self.contacts = self.contacts, {}
        if not orders or gates is None:
            return {}
        doors = gate_key(gates)
        links = {}
        for q in groups.values():
            if q.owner not in orders or q.owner in blocked:
                continue
            d = groups.get(q.target)
            if (not d or not d.count or d.team == q.team or d.owner not in leaders
                    or d.aux_guard or d.owner >= 60 or leaders[d.owner].team != d.team):
                continue
            if not q.sub or q.owner not in links:
                links[q.owner] = d

        returning = {}
        for i, (site, node) in orders.items():
            q = leaders.get(i)
            if (i in blocked or not q or not q.count or not q.leader or q.hp <= 0
                    or ownership.get(site) != 1-q.team or scene.cells.get(node) != site
                    or scene.base_at(q.x, q.z) == site or q.node == node):
                continue
            post = posts.get(i)
            if post is not None:
                post['capture_site'] = site
            d = links.get(i)
            track = old.get(i)
            if d is None and not track:
                continue
            # Garrison fighting, including at an entrance, always takes
            # priority over a stray target retained by a rear squad.
            target = groups.get(q.target)
            if target and (target.owner >= 60 or target.aux_guard):
                continue
            held = frozenset(j for j, side in ownership.items() if side == q.team)
            key = (q.key, q.team, site, node, doors, held)
            pos = position(q)
            if not track or track.identity != key or not 0 <= frame-track.last <= CLEAR:
                if d is None:
                    continue
                track = Contact(key, pos, frame)
            if d is not None:
                track.last = frame
                goal = scene.forts[site]
                # Let a formation exchange blows locally. Do not let it
                # follow that fight sideways/backwards across the map.
                drift = track.outside(scene, gates, held, node, goal, pos, LEASH)
                far = (target is d and dist(pos, position(d)) > max(2., q.reach/1000.)
                       and track.outside(scene, gates, held, node, goal, position(d), LEASH+.5))
                if drift or far:
                    if not track.since:
                        track.since = frame
                    track.until = frame + CLEAR
                    if post is not None:
                        post['capture_return'] = track.since
                elif dist(pos, track.origin) > LEASH or track.until and target is d:
                    # Advance the start of the corridor too. Already traversed
                    # parts of the road must not license a backwards chase.
                    # A new local interception also ends disengagement.
                    track = Contact(key, pos, frame)
            if track.until > frame:
                returning[i] = orders[i]
            else:
                track.since = 0
            self.contacts[i] = track
        return returning
