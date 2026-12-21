"""Emergency paid orders for the active CPU commander and its own escorts."""
from dataclasses import dataclass
from math import dist

from campaign import ROLES
from command_points import UNIT
from factions import hostile_army
from march_contact import chief, nearby, withdrawing
from orders import army, bases_for
from retreat_route import with_walls
from story_ai import reserved_adviser
from story_control import story_locked
from stratagems import reachable

CONTACT = 4.
RECALL = 18.


@dataclass(frozen=True)
class Danger:
    leader: int
    threats: frozenset
    escape: bool


def assess(c, ai, rows, human):
    """Count distinct visible, live primary officers, never their trailing squads."""
    b, side = c.b, ai.side
    leader = b.scene.chiefs.get(side)
    if (leader is None or leader not in army(side) or leader not in b.units
            or c.side(leader) != side or leader in c.manual or human is None or leader in human
            or leader in c.hidden or leader in ai.blocked or leader in b.scene.escorts
            or leader in b.scene.protected or b.roles.get(leader) not in ROLES
            or b.roles[leader] != c.identities.get(leader)
            or b.roles[leader] != b.scene.roster[leader][12]
            or not c.sight or c.sight.gates is None):
        return
    src = chief(c, leader)
    if not src:return
    row = rows.get(leader)
    # A control effect can temporarily remove a leader from war.units.
    # Keep the reserve while the effect lasts, without ordering that leader.
    if row is None:
        if leader not in c.stagger and leader not in c.retiring:return
    elif (row.get('role') != b.roles[leader] or row.get('command_side', side) != side
          or row.get('hp', 0) <= 0):
        return
    enemies = set()
    for j in hostile_army(b, side):
        if j not in b.units or j in c.hidden or withdrawing(c, c.status, j):continue
        d = chief(c, j)
        if (d and nearby(c.sight, src, d, CONTACT) and c.visible(j, side)
                and c.sight.spotted(d.team, (d.x,d.z), d.y, observer_side=side)):
            enemies.add(j)
    if not enemies:return
    injured = (row or {}).get('hp', 1000) <= 650
    if len(enemies) < 2 and not injured and leader not in c.stagger:return
    allies = 0
    for i in rows:
        if (i == leader or i not in army(side) or i not in b.units or i in c.stagger
                or withdrawing(c, c.status, i)):continue
        q = chief(c, i)
        if q and nearby(c.sight, src, q, CONTACT):allies += 1
    overwhelmed = len(enemies) >= 3 and len(enemies) >= allies + 2
    return Danger(leader, frozenset(enemies), injured or overwhelmed)


def scripted(c, ai, i):
    s = c.story
    return (story_locked(c, i) or c.frame < ai.native.get(i, 0) or
            bool(s and (i in s.actors or i in s.preparing or
                        c.frame < s.assigned.get(i, (None, 0))[1])))


def can_leave(c, ai, i):
    return (not scripted(c, ai, i) and i not in c.assignments and i not in c.targets
            and i not in c.busy and i not in c.stagger and i not in c.retiring
            and i not in c.sight.inactive and i not in c.sight.withdrawing
            and not c.retreat_wait(i) and not c.guarding(i, ai.side)
            and i not in c.status.get('retreat_speed', {}).get('owners', ())
            and c.frame >= getattr(c, 'failed_retreats', {}).get(i, 0))


def escorts(c, ai, danger, rows, human, *, pending=None):
    """Only uncommitted allies may be recalled. A guard keeps its paid order."""
    side, b, i = ai.side, c.b, danger.leader
    if c.guarding(i, side):return []
    guard = c.status.get('guard_orders') or {}
    assigned = {k for k in army(side) if k in b.units and (
        guard.get(str(k),guard.get(k)) == i or c.targets.get(k) == (i,b.roles[i],False))}
    if len(assigned) >= (2 if danger.escape or len(danger.threats) >= 3 else 1):return []
    sc = b.scene
    adviser = reserved_adviser(c, side)
    candidates = []
    for k, row in rows.items():
        if (k == i or k not in army(side) or k not in b.units or k in human or k in assigned
                or k == adviser or k in sc.commanders or k in sc.protected or k in sc.escorts
                or k in sc.objectives or k in sc.linked or k in ai.blocked or k in ai.staged
                or k in ai.preparing or k in ai.charges.team or k in c.manual or k in c.assignments
                or k in c.hidden or k in c.stagger or k in c.busy or k in c.plans or k in c.relief
                or k in c.marches or k in c.targets or k in c.assaults or k in c.trap_requests
                or any(k in getattr(c,key,()) for key in ('storming','garrisons','storm_capture'))
                or withdrawing(c, c.status, k) or scripted(c, ai, k)
                or row.get('fight') or row.get('hp', 0) < 500 or row.get('command_side',side) != side
                or row.get('role') not in ROLES or b.roles.get(k) != row['role']
                or c.identities.get(k) != row['role'] or c.side(k) != side
                or c.guarding(k,side,ignore=pending)):
            continue
        post = c.posture(k)
        if not post.get('general') or post.get('combat') or not chief(c,k):continue
        gap = dist(b.units[i], b.units[k])
        if gap <= RECALL:
            candidates.append((gap, -row['hp'], k))
    return [k for _,_,k in sorted(candidates)]


def can_reach(c, ai, k, leader, gates):
    return gates is not None and reachable(c.b.scene, c.b.units[k], c.b.units[leader],
                                          gates, bases_for(c.b, ai.side))


def respond(c, ai, rows, human, held):
    danger = assess(c, ai, rows, human)
    if not danger:return False
    i = danger.leader
    if (danger.escape and held and not story_locked(c, i) and i not in c.retiring and not c.retreat_wait(i)
            and c.frame >= getattr(c, 'failed_retreats', {}).get(i, 0)):
        x, z = c.b.units[i]
        site = c.b.scene.base_at(x*1000, z*1000)
        dest = ai.refuge(c, i, held, site)
        if dest is not None:
            if i in c.stagger:
                ai.reserve_retreat = True
                if c.points.available(ai.side) < 2*UNIT:return False
            elif (can_leave(c, ai, i) and c.can_retreat(i) and i not in c.plans
                  and not any(job[0] == i for job in c.jobs)
                  and ai.send(c, i, '撤退', dest)):
                return True
    # A lost route must not lock the army's wallet. Protect the trapped
    # commander in place or cover the withdrawal already in progress.
    candidates = escorts(c, ai, danger, rows, human)
    if candidates:
        gates = with_walls(c.b, c.sight.gates)
        for k in candidates:
            if can_reach(c, ai, k, i, gates) and ai.send(c, k, '護衛', i):return True
    return False


def valid(c, ai, i, kind, target, units, human):
    """A paid rescue is conditional until the native order is accepted."""
    rows = {int(k):u for k,u in units.items() if int(k) in army(ai.side)}
    danger = assess(c, ai, rows, human)
    if not danger:return False
    if kind == '護衛':
        return (target == danger.leader and i in escorts(c, ai, danger, rows, human,pending=ai.pending[0])
                and can_reach(c, ai, i, target, with_walls(c.b,c.sight.gates)))
    if not danger.escape or i != danger.leader or not can_leave(c, ai, i):return False
    x,z = c.b.units[i]
    return (i in rows and c.posture(i).get('general') and target in c.retreat_sites(ai.side)
            and c.b.scene.base_at(x*1000,z*1000) != target)
