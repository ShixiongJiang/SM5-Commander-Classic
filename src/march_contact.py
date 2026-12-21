"""Temporary encounters en route to a paid movement or defence objective."""
from dataclasses import dataclass
from math import dist
from struct import unpack_from

from campaign import ROLES
from factions import enemies_bases, hostile_army, native_side, own_bases
from orders import Offline, attack, capture, guard, hold, waypoint, shortname, validpoint
from retreat_speed import point
from story_ai import players
from stratagems import FPS
from vision import clear_path


CONTACT = 2.5  # map squares, measured from the marching chief
LEASH = 1.75


@dataclass(frozen=True)
class Encounter:
    kind: int
    target: int
    identity: tuple = ()
    origin: tuple = ()


@dataclass
class March:
    side: int
    role: int
    goal: tuple
    token: str
    start: int
    contact: Encounter = None
    released: tuple = ()
    defense: tuple = ()

    @property
    def site(self):
        if self.defense and self.defense[3] == 6:
            return self.defense[7]


def watch(c, batch):
    job, intent = batch
    i, cmd, _, _, extra, wake, role, _, side, _ = job
    # Wait, retreat, ambush, trap, ladder and story commands can share the
    # same native types. Only follow the accepted, explicitly paid intent.
    if not intent or extra or wake or role not in ROLES:
        return
    kind, target = intent
    defense = ()
    if kind == '守城' and target in own_bases(c.b, side) and cmd == guard(i, target):
        goal = c.b.scene.forts[target]
        defense = tuple(cmd)
    elif kind == '守點' and cmd[-1] in (0, 1) and cmd == hold(i, *target, upper=cmd[-1]):
        goal = tuple(target)
        defense = tuple(cmd)  # Includes the original upper wall layer.
    elif kind == '移動' and cmd == waypoint(i, *target):
        goal = tuple(target)
    else:
        return
    c.marches[i] = March(side, role, goal, c.token, c.b.frame, defense=defense)


def native(b, i, march):
    """Yield to a changed objective, including a replacement by the scenario."""
    raw = b.read(0x75d498, 4)
    if len(raw) != 4:
        return None
    root, = unpack_from('<I', raw)
    if root < 0x1000000:
        return None
    row = b.read(root+144*i, 144)
    if len(row) != 144 or b.read(0x75d498, 4) != raw:
        return None
    owner, _, target, _, _, kind, mode = unpack_from('<7I', row, 88)
    if owner != i or not row[120] & 1:
        return False
    contact = march.contact
    if contact and contact.kind == 3:
        return kind == 3 and target == contact.target
    if contact:
        return kind == 4 and row[129] == contact.target
    if march.site is not None:
        return (kind == 6 and row[129] == march.site
                and b.scene.cells.get(row[133]) == march.site and point(row, 32) == march.goal)
    if kind != 5 or mode != 5:
        return False
    # The game snaps waypoints to a walkable subcell near the clicked tile.
    x, _, z = unpack_from('<3f', row, 32)
    return dist((x/1000., z/1000.), (march.goal[0]+.5, march.goal[1]+.5)) <= 1.25


def chief(c, i):
    return next((q for q in c.sight.units.get(i, ()) if not q.sub and q.officer_alive
                 and q.role == c.b.roles.get(i) and q.role in ROLES
                 and q.team == native_side(i)), None)


def nearby(sight, a, d, radius=CONTACT):
    gap = dist((a.x, a.z), (d.x, d.z))
    return (gap <= radius and abs(a.y-d.y) <= 1.4
            and sight.across((a.x, a.z), (d.x, d.z))
            and clear_path(sight.grid, a.x, a.z, d.x, d.z, gap))


def withdrawing(c, state, j):
    return (j in c.retiring or j in c.sight.withdrawing or j in c.sight.inactive
            or j in state.get('retreat_speed', {}).get('owners', ())
            or str(j) in state.get('retreat_preparing', {}))


def encounter(c, i, march, state, human):
    """An ordered column engages locally, never through a shut gate or cliff."""
    b, sight, side = c.b, c.sight, march.side
    src = chief(c, i)
    if src is None:
        return
    forts = enemies_bases(b, side)
    current = march.contact
    if current and current.kind == 4:
        return current if current.target in forts else None
    inside = b.scene.base_at(src.x*1000., src.z*1000.)
    if inside in forts:
        return Encounter(4, inside)
    # Require real local defenders outside the boundary. A virtual lookout
    # or a garrison detachment many squares from its fort cannot divert a march.
    for site in sorted(forts):
        for g in sight.units.get(60+site, ()):
            if (nearby(sight, src, g)
                    and b.scene.base_at(g.x*1000., g.z*1000.) == site):
                return Encounter(4, site)
    candidates = []
    for j in hostile_army(b, side):
        if j in human or j not in b.units or withdrawing(c, state, j):
            continue
        d = chief(c, j)
        if not d:
            continue
        identity = (j, d.team, d.role, d.slot)
        same = current and current.identity == identity
        if not nearby(sight, src, d, CONTACT+1 if same else CONTACT) or not c.visible(j, side):
            continue
        if same:
            # The local engagement cannot become an open-ended officer hunt.
            if dist(current.origin, (d.x, d.z)) <= LEASH:
                return current
        elif identity != march.released:
            candidates.append((dist((src.x, src.z), (d.x, d.z)), j, identity, (d.x, d.z)))
    if candidates:
        _, j, identity, origin = min(candidates)
        return Encounter(3, j, identity, origin)


def eligible(c, i, march, state):
    return (c.b.roles.get(i) == march.role and i in c.b.units and native_side(i) == march.side
            and not c._cannot_attack(i, state) and i not in c.busy and i not in c.plans
            and i not in c.targets and i not in c.trap_requests and i not in c.assignments
            and not any(i in getattr(c, k, ()) for k in ('storming', 'storm_capture', 'garrisons')))


def defense_end(b, i, march):
    """Once on station, SM5's own guard AI decides which targets to engage."""
    if not march.defense:
        return
    x, z = b.units[i]
    if march.site is not None:
        if march.site not in own_bases(b, march.side):
            # A missing garrison snapshot can briefly leave all owners unknown.
            return 'lost' if any(march.site in own_bases(b, s) for s in range(3)) else 'unknown'
        if b.scene.base_at(x*1000., z*1000.) == march.site:
            return 'arrived'
    elif dist((x, z), (march.goal[0]+.5, march.goal[1]+.5)) <= 1.25:
        return 'arrived'


def update(c, status):
    b = c.b
    if not c.sight or b.pending or c.jobs or c.inflight or not c.token:
        return
    def fresh(state):
        return state.get('token') == c.token and abs(b.frame-state.get('frame', -FPS)) <= FPS
    if not fresh(c.status):
        return
    human = players(b)
    if human is None:
        return
    for i, march in tuple(c.marches.items()):
        if (march.token and march.token != c.token or i in human
                or not eligible(c, i, march, c.status)):
            del c.marches[i]
            continue
        if b.frame < march.start+6:
            continue
        live = native(b, i, march)
        if live is not True:
            if live is False and b.frame >= march.start+FPS:
                del c.marches[i]
            continue
        old = march.contact
        end = defense_end(b, i, march)
        if end == 'unknown':
            continue
        next_contact = None if end else encounter(c, i, march, c.status, human)
        if next_contact == old:
            if end or (not old and not march.defense and
                       dist(b.units[i], (march.goal[0]+.5, march.goal[1]+.5)) <= 1.25):
                del c.marches[i]
            continue
        if end == 'lost':
            # Never keep a temporary pursuit or issue guard on a lost fort.
            cmd, label = hold(i, *validpoint(b.units[i])), '據點失守，原地防守'
        elif next_contact is None and march.defense:
            cmd = list(march.defense)
            label = '駐守指定地點' if march.site is None else '守'+b.scene.bases[march.site]
        elif next_contact is None:
            cmd, label = waypoint(i, *march.goal), '繼續移往指定地點'
        elif next_contact.kind == 4:
            site = next_contact.target
            cmd, label = capture(i, site), '沿途攻'+b.scene.bases[site]
        else:
            enemy = next_contact.target
            cmd, label = attack(i, enemy), '沿途迎擊'+shortname(enemy)

        def confirm():
            c.refresh_sight()
            state, now = status(b), players(b)
            if (c.marches.get(i) is not march or not c.sight or not fresh(state) or now is None or i in now
                    or not eligible(c, i, march, state) or not native(b, i, march)
                    or defense_end(b, i, march) != end):
                return False
            if end:
                return end != 'lost' or cmd == hold(i, *validpoint(b.units[i]))
            check = encounter(c, i, march, state, now)
            return check == next_contact or bool(check and next_contact and check.identity
                                                and check.identity == next_contact.identity)
        try:
            # This is completion of the original paid order. Never replace
            # c.targets, spend a second point or announce a second command.
            if b.issue(i, cmd, shortname(i)+' '+label, check=confirm) is not False:
                march.start = b.frame
                march.released = old.identity if old else ()
                march.contact = next_contact
                c.states[i] = label
                if end:
                    del c.marches[i]
        except Offline:
            pass
        return
