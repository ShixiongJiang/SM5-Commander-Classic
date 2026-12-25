"""Temporary encounters en route to a paid movement or defence objective."""
import actor_layout as slots_tc
from dataclasses import dataclass
from math import dist
from struct import unpack_from

from campaign import ROLES
from factions import enemies_bases, hostile_army, native_side, opponents_of, own_bases
from orders import Offline, attack, capture, guard, hold, waypoint, shortname, validpoint
from retreat_speed import point
from personality import LABELS
from story_ai import players
from stratagems import FPS
from vision import Scout, clear_path


CONTACT = 2.5  # map squares, measured from the marching chief
LEASH = 1.75


@dataclass(frozen=True)
class Encounter:
    kind: int
    target: int
    identity: tuple = ()
    origin: tuple = ()
    pursuit: bool = False


@dataclass
class March:
    side: int
    role: int
    goal: tuple
    token: str
    start: int
    contact: Encounter = None
    defense: tuple = ()
    arrived_at: int | None = None
    # An interrupted native order (outside a paid waypoint march).
    saved: tuple = ()
    pursuit: Encounter = None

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


def order_row(b, i):
    raw = b.read(0x75d498, 4)
    if len(raw) != 4:
        return None
    root, = unpack_from('<I', raw)
    if root < 0x1000000:
        return None
    row = b.read(root+144*i, 144)
    if len(row) != 144 or b.read(0x75d498, 4) != raw:
        return None
    owner, = unpack_from('<I', row, 88)
    if owner != i or not row[120] & 1:
        return False
    return row


def original(row):
    # Ignore the engine's transient attack target at +116.
    return row[96:100], row[108:116], row[32:44], row[129], row[133]


def native(b, i, march):
    """Yield to a changed objective, including a replacement by the scenario."""
    row = order_row(b, i)
    if not row:
        return row
    _, _, target, _, _, kind, mode = unpack_from('<7I', row, 88)
    contact = march.contact
    if contact and contact.kind == 3:
        return kind == 3 and target == contact.target
    if contact:
        # Native type 4 also covers non-base movement. A reused slot byte
        # alone must never give this temporary march control of a new goal.
        site = contact.target
        return (kind == 4 and row[129] == site and b.scene.cells.get(row[133]) == site
                and point(row, 32) == b.scene.forts[site])
    if march.saved:
        return original(row) == march.saved[0]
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


def player_chief(b, side):
    """Read the single live P1 formation as a local target, never as an AI unit."""
    from player_company import active_owner
    from struct import pack
    if 0 not in opponents_of(b, side) or 0 not in b.units:
        return
    owner = active_owner(b)
    if owner is None or owner == 1 or b.read(0x7b5898+0x190,4) != pack('<I',80):
        return
    p = b.roster - 0x2b8
    pair = b.read(0x7b5898+0x98,8)
    if not pair or len(pair) != 8:
        return
    who, slot = unpack_from('<II',pair)
    # Scenario 200 can make the player a neutral proxy. Never infer a
    # hostile relationship from the marker on the command panel.
    if who != owner or slot >= 300 or b.read(b.roster+248*owner+40,4) != bytes(4):
        return
    row = b.read(p+0x5020+616*slot,81)
    flags = b.read(p-slots_tc.BEFORE+144*owner+120,4)
    if (not row or len(row) != 81 or row[80]&7 or not flags or len(flags) != 4
            or not flags[0]&1 or flags[2]&2
            or unpack_from('<4I',row,16) != (1,1,slot,0)
            or unpack_from('<2I',row,36) != (1,1)
            or unpack_from('<2I',row,48) != (465,0)
            or not 0 < unpack_from('<I',row,56)[0] <= 1000
            or unpack_from('<I',row,68)[0] != owner
            or b.read(p+slots_tc.META+12,20) != pack('<5I',0,0,slot,0,465)
            or b.read(0x7b5898+0x98,8) != pair):
        return
    x, y, z = unpack_from('<3f',row)
    if 0 < x < 96000 and 0 < z < 96000 and -20000 < y < 40000:
        return Scout(slot, owner, 0, x/1000, z/1000, y/1000, 0., 465)


@dataclass(frozen=True)
class PlayerEncounterCheck:
    """Only a fresh, incidental contact may use SM5's attack-player order."""
    source: int
    contact: Encounter
    confirm: object

    def __call__(self):
        return self.confirm()

    def accepts(self, b, unit, side, order):
        d = player_chief(b, side)
        return (d is not None and self.source == unit and unit != d.owner
                and self.contact.kind == 3 and self.contact.target == d.owner
                and self.contact.identity == (d.owner, d.team, d.role, d.slot)
                and order == attack(unit, d.owner))


def opponents(c, side, state, human):
    for j in hostile_army(c.b, side):
        if j in human or j not in c.b.units or withdrawing(c, state, j):
            continue
        d = chief(c, j)
        if d:
            yield d
    if state.get('player_target') == 'npc':
        d = player_chief(c.b, side)
        if d and d.owner in human and d.owner not in c.hidden:
            yield d


def rash_contact(c, i, march, state, human, src):
    """莽撞 acquires locally, then keeps the same visible retreating column.

    A real attack link to a standing enemy interrupts this trait. Mere
    proximity to an uninvolved formation does not. No blind map searches.
    """
    if '莽撞' not in LABELS.get(src.role,()):
        return
    side = march.side
    foes = set(hostile_army(c.b,side)) - human
    routed = foes & c.sight.withdrawing
    if not routed:
        return
    posts = state.get('postures',{})
    post = posts.get(str(i),posts.get(i,{}))
    links = set(post.get('opponents',())) if (
        post.get('role',src.role)==src.role and post.get('slot',src.slot)==src.slot) else set()
    engaged = (links & foes) - routed - c.sight.inactive
    def candidate(j):
        if j not in c.b.units or j in c.hidden or not c.visible(j,side):
            return
        d = chief(c,j)
        if not d:return
        return d, (j,d.team,d.role,d.slot)
    if engaged:
        # May be incoming fire against a subordinate. Avoid running far
        # from the column to chase a distant shooter.
        close = []
        for j in engaged:
            info = candidate(j)
            if info and nearby(c.sight,src,info[0]):
                d, identity = info
                close.append((dist((src.x,src.z),(d.x,d.z)),j,identity,(d.x,d.z)))
        if close and (march.pursuit or march.contact):
            _,j,identity,origin = min(close)
            if march.contact and march.contact.identity==identity:return march.contact
            return Encounter(3,j,identity,origin)
        return
    choices = []
    for j in sorted(routed):
        info = candidate(j)
        if not info:continue
        d, identity = info
        if march.pursuit and march.pursuit.identity==identity:
            return march.pursuit
        if not nearby(c.sight,src,d):continue
        if not c.sight.spotted(d.team,(d.x,d.z),d.y,observer_side=side):continue
        choices.append((j not in links,dist((src.x,src.z),(d.x,d.z)),j,identity,(d.x,d.z)))
    if choices:
        _,_,j,identity,origin = min(choices)
        return Encounter(3,j,identity,origin,True)


def watch_rash(c, human):
    """Remember only native objectives that we can resume safely."""
    b=c.b
    for i,role in tuple(b.roles.items()):
        if (i in c.marches or i in human or i in c.relief or i not in b.units
                or i in getattr(c,'wall_guards',{}) or str(i) in c.status.get('wall_posts',{})
                or '莽撞' not in LABELS.get(role,())):continue
        side=native_side(i)
        if side is None:continue
        m=March(side,role,(),c.token,b.frame-6)
        if not eligible(c,i,m,c.status):continue
        src=chief(c,i)
        if not src or not rash_contact(c,i,m,c.status,human,src):continue
        row=order_row(b,i)
        if not row:continue
        kind,mode=unpack_from('<2I',row,108)
        goal=point(row,32)
        if kind in (4,6):
            site=row[129]
            if (site not in (enemies_bases(b,side) if kind==4 else own_bases(b,side))
                    or not goal or b.scene.forts.get(site)!=goal or b.scene.cells.get(row[133])!=site):
                continue
            resume=(capture if kind==4 else guard)(i,site)
        elif kind==5 and mode==5 and goal:
            resume=hold(i,*goal)
        elif kind in (0,1,2):
            resume=hold(i,*validpoint(b.units[i]))
        else:
            # Explicit attacks, escorts and script-only movement have
            # their own owner and must never be converted to a local hunt.
            continue
        m.saved=original(row),tuple(resume)
        c.marches[i]=m


def encounter(c, i, march, state, human):
    """An ordered column engages locally, never through a shut gate or cliff."""
    b, sight, side = c.b, c.sight, march.side
    src = chief(c, i)
    if src is None:
        return
    rash = rash_contact(c,i,march,state,human,src)
    if rash or march.saved:
        return rash
    forts = enemies_bases(b, side)
    current = march.contact
    nearby_pursuit = None
    current_gap = None
    candidates = []
    for d in opponents(c, side, state, human):
        j = d.owner
        identity = (j, d.team, d.role, d.slot)
        same = current and current.identity == identity
        if (not nearby(sight, src, d, CONTACT+1 if same else CONTACT)
                or j not in human and not c.visible(j, side)
                or not sight.spotted(d.team, (d.x, d.z), d.y, observer_side=side)):
            continue
        gap = dist((src.x, src.z), (d.x, d.z))
        if same:
            # A temporary encounter is not a named attack. Compare it
            # with every local opponent on either side, including P1.
            if gap <= CONTACT:
                current_gap = gap
            elif dist(current.origin, (d.x, d.z)) <= LEASH:
                # Only this existing contact can use the pursuit leash.
                nearby_pursuit = current
        else:
            # A previous contact may have returned after a retreat, a
            # sight break or a closed gate. Check its current state above.
            candidates.append((gap, j, identity, (d.x, d.z)))
    if candidates:
        best = min(candidates)
        if current_gap is not None and current_gap <= best[0]:
            return current  # retain the original encounter and origin on ties
        # A stable split between marching columns, even when P1 occupies
        # slot zero. A tie must not introduce a player preference.
        if state.get('player_target') == 'npc' and any(
                gap == best[0] and j in human for gap,j,_,_ in candidates):
            ties = sorted(row for row in candidates if row[0] == best[0])
            best = ties[i % len(ties)]
        gap, j, identity, origin = best
        return Encounter(3, j, identity, origin)
    if current_gap is not None:
        return current
    if nearby_pursuit:
        return nearby_pursuit
    # Resume taking the base once the immediate officer threat has cleared.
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
                    and sight.spotted(g.team, (g.x, g.z), g.y, observer_side=side)
                    and b.scene.base_at(g.x*1000., g.z*1000.) == site):
                return Encounter(4, site)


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


def siege_contacts(c):
    """Reserve the current encounter before automatic wall orders run."""
    if not getattr(c, 'marches', None) or not c.token:
        return set()
    b, state = c.b, c.status
    human = players(b)
    fresh = (c.sight and human is not None and state.get('token') == c.token
             and abs(b.frame - state.get('frame', -FPS)) <= FPS)
    reserved = set()
    for i, march in c.marches.items():
        if (march.token and march.token != c.token or human and i in human
                or not eligible(c, i, march, state)):
            continue
        # update() runs later in this tick. Give a first encounter the same
        # priority as an attack already in progress, including its return
        # to the paid route. An uneventful approach can still use ladders.
        if not march.contact and (not fresh or defense_end(b, i, march)
                                  or not encounter(c, i, march, state, human)):
            continue
        if b.frame < march.start + FPS or native(b, i, march) is not False:
            reserved.add(i)
    return reserved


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
    if c.sight.withdrawing:
        watch_rash(c,human)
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
        if (old and next_contact and old.identity and old.identity==next_contact.identity
                and old.pursuit!=next_contact.pursuit):
            # The same live enemy has begun or finished withdrawing.
            # Retain SM5's existing attack rather than restarting its AI.
            march.contact = next_contact
            march.pursuit = next_contact if next_contact.pursuit else None
            continue
        if next_contact == old:
            if end or (march.saved and not old):
                del c.marches[i]
            elif old is None and not march.defense:
                # The engine snaps the waypoint. Keep checking through the
                # last stride without delaying movement or holding a new order.
                if dist(b.units[i], (march.goal[0]+.5, march.goal[1]+.5)) > 1.25:
                    march.arrived_at = None
                elif march.arrived_at is None:
                    march.arrived_at = b.frame
                elif b.frame - march.arrived_at >= FPS:
                    del c.marches[i]
            continue
        if march.saved and next_contact is None:
            cmd = list(march.saved[1])
            label = '恢復原任務'
            if cmd[3] in (4,6) and cmd[7] not in (
                    enemies_bases(b,march.side) if cmd[3]==4 else own_bases(b,march.side)):
                cmd,label = hold(i,*validpoint(b.units[i])),'原地防守'
        elif end == 'lost':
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
            cmd, label = attack(i, enemy), ('莽撞追擊' if next_contact.pursuit else '沿途迎擊')+('主角' if enemy in human else shortname(enemy))

        def confirm():
            c.refresh_sight()
            state, now = status(b), players(b)
            if (c.marches.get(i) is not march or not c.sight or not fresh(state) or now is None or i in now
                    or not eligible(c, i, march, state) or not native(b, i, march)
                    or defense_end(b, i, march) != end):
                return False
            if end:
                return end != 'lost' or cmd == hold(i, *validpoint(b.units[i]))
            if march.saved and not next_contact and cmd[3] in (4,6):
                if cmd[7] not in (enemies_bases(b,march.side) if cmd[3]==4 else own_bases(b,march.side)):
                    return False
            check = encounter(c, i, march, state, now)
            return check == next_contact or bool(check and next_contact and check.identity
                                                and check.identity == next_contact.identity)
        try:
            # This is completion of the original paid order. Never replace
            # c.targets, spend a second point or announce a second command.
            check = confirm
            if next_contact and next_contact.kind == 3 and next_contact.target in human:
                check = PlayerEncounterCheck(i, next_contact, confirm)
            if b.issue(i, cmd, shortname(i)+' '+label, check=check) is not False:
                march.start = b.frame
                march.arrived_at = None
                march.contact = next_contact
                if next_contact and next_contact.pursuit:
                    march.pursuit = next_contact
                elif not next_contact or not march.pursuit or march.pursuit.target not in c.sight.withdrawing:
                    march.pursuit = None
                c.states[i] = label
                if end or (march.saved and not next_contact):
                    del c.marches[i]
        except Offline:
            pass
        return
