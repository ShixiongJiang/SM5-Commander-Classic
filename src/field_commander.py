"""Paid field decisions for one native faction. The native event stream is read-only."""
from collections import Counter
from math import dist
from campaign import ROLES
from command_points import FPS, UNIT, order_cost
from orders import Bridge, Offline, army, bases_for
from factions import opponents_of, hostile_army, enemies_bases
from retreat_route import cell, gate_key, retreat_path as path, start_route, with_walls
from scenario import ints, split
from scenario_power import actions
from story_ai import completed, free, players, reserved_adviser
from story_control import story_locked
from supply_field import posts
from army_morale import site_sizes
from battle_forecast import Front, Charges
from stratagems import reachable
from vision import officer_contact
import commander_rescue
import last_pursuit

RECON_INTERVAL = 20*FPS
RETREAT_HP = 320  # thousandths, same threshold as the original F7 controller


def refuge_choices(c, side, pos, candidates, supply_sites=None):
    """Rank safe destinations identically for a new or redirected AI retreat."""
    sc = c.b.scene
    east = sc.index == 208 and side == 1
    # Yuan Shao regroups east of 烏巢. Do not send wounded troops into
    # 烏巢 itself even if the east post falls.
    if east:candidates = candidates - {0}
    if supply_sites is None:supply_sites = posts(sc)
    contested = set()
    for enemy in hostile_army(c.b,side):
        if enemy not in c.b.units or enemy in c.sight.inactive:continue
        point = officer_contact(c,enemy,side)
        if point is not None:contested.add(sc.base_at(point[0]*1000,point[1]*1000))
    def rank(j):
        return (east and j != 1, j in contested, j not in supply_sites, dist(pos,sc.forts[j]), j)
    return tuple(sorted(candidates,key=rank))


def missions(sc, side=1):
    """A staged optional combatant may reinforce its own front early.
    Require an explicit staging waypoint followed by a single fort order.
    Never borrow a primary objective, commander, escort or defector.
    """
    switch = {a[1] for _, _, a in actions(sc, 250)}
    removed = {a[1] for _, _, a in actions(sc, 410)}
    obj = ints(split(sc.parts[10])[2])
    optional = {i for tag, i in zip(obj[60::5], obj[61::5]) if tag == 0}
    mobile = (optional & sc.bosses) - sc.commanders - sc.objectives - sc.protected - switch
    stage, release, dispatch = {}, {}, {}
    for e, branch, a in actions(sc, 220):
        i = a[1]
        if i not in sc.roster or sc.roster[i][1] != side:continue
        if sc.modes[e] not in (2000, 4000, 6000):continue
        # Avoid reordering a force already sent out by a story event.
        if a[6] or a[4] or a[8]:
            dispatch[e] = dispatch.get(e, set()) | {i}
        if (i not in mobile or i in release or sc.modes[e] != 6000
                or tuple(sc.roster[i][5:9]) != (3, 0, 0, 1)
                or branch != 1 or ints(sc.events[e][:32])[6] or a[2:4] != [4, 14]):
            continue
        if not a[6] and a[8]:
            stage.setdefault(i, e)
        elif i in stage and a[6] and not a[8] and a[7] in sc.forts:
            release[i] = (stage[i], e, a[7])
    blocked = switch | (removed - release.keys())
    return release, blocked, dispatch


class Offensive:
    def __init__(self, sc, side=1):
        self.side = side
        self.think_after = self.move_after = self.rescue_after = 0
        self.staged, self.blocked, self.dispatch = missions(sc, side)
        self.seen = None
        self.native = {}
        self.used = set()
        self.probes = {}
        self.pursuit_job = None
        self.probe_job = None
        self.probe_after = 0
        self.failed_probes = {}
        self.preparing = {}
        self.advancing = {}
        self.pending = None
        self.next_prep = 0
        self.supply_sites = set(posts(sc))
        self.sizes = site_sizes(sc)
        objectives = ints(split(sc.parts[10])[2])[:90]
        self.objectives = {j for tag,j in zip(objectives[::5],objectives[1::5]) if tag in (2,3) and j in sc.forts}
        self.charges = Charges(self)
        self.routes = {}
        self.reserve_retreat = False

    def release(self, c):
        # A player taking F7 inherits issued movement, never a future
        # automated launch or a new debit. Keep all script orders intact.
        for i in tuple(self.preparing):
            if i in army(self.side) and i not in c.manual and c.plans.get(i) == ['突擊準備', None]:
                c.preparations.pop(i, None)
                c.plans.pop(i, None)
                c.states.pop(i, None)
        if self.side == 2:c.yellow_offensive = None
        else:c.offensive = None
        c.sync_assaults()

    def sent(self, c, job):
        # No route or timing commitment on a rejected queue entry.
        if not self.pending or self.pending[0] is not job:return
        _, kind, target = self.pending
        self.pending = None
        if job is self.pursuit_job:last_pursuit.sent(c, self, job)
        i, role, f = job[0], job[6], c.frame
        self.charges.sent(c, i, kind)
        if kind == '突擊準備':
            ready = f + c.posture(i)['prepare']
            self.preparing[i] = (role, target, ready)
            self.next_prep = f + 20*FPS
        else:
            self.preparing.pop(i, None)
            if kind in ('撤退','護衛'):self.advancing.pop(i, None)
            if job is self.probe_job:
                self.probes[target] = f
                self.probe_after = f + RECON_INTERVAL
                self.probe_job = None
            if kind in ('攻城', '突擊', '守城'):
                self.advancing[i] = (role, kind, target, f)
            if i in self.staged:self.used.add(i)
        c.deployment[i] = (target, f + (18 if kind == '移動' else 45)*FPS)
        c.trace_order(i, f'電腦軍令 -{order_cost(kind):g} {kind} {target}')

    def valid(self, c, job):
        if not self.pending or self.pending[0] is not job:return True
        if not c.sight or not c.token or abs(c.frame-c.status.get('frame',0)) > FPS:return False
        i, role = job[0], job[6]
        if story_locked(c,i):return False
        if i not in army(self.side) or c.side(i) != self.side or not opponents_of(c.b, self.side):return False
        retreat = self.pending[1] == '撤退'
        if not retreat and i == reserved_adviser(c, self.side) and job is not self.pursuit_job:return False
        if self.pending[1] == '敵將':
            # A fresh paid attack is conditional until dispatch. Once sent,
            # an explicit pursuit keeps following the named retreating unit.
            if isinstance(c.b,Bridge):c.refresh_sight()
            if officer_contact(c,self.pending[2],self.side) is None:return False
            if job is self.pursuit_job:return last_pursuit.valid(c, self, job)
        if self.pending[1] in ('突擊準備', '突擊') and not self.charges.valid(c,i):return False
        if job is self.probe_job:
            # The target was public terrain. Recheck actual gates and ownership
            # before committing a point if the native queue was busy.
            held = bases_for(c.b,self.side)
            if isinstance(c.b,Bridge):c.refresh_sight()
            if (not c.sight or c.sight.gates is None or i not in c.b.units
                    or enemies_bases(c.b,self.side)
                    or any(officer_contact(c,j,self.side) is not None for j in hostile_army(c.b,self.side)
                           if j not in c.sight.inactive)
                    or not reachable(c.b.scene,c.b.units[i],self.pending[2],c.sight.gates,held)):
                return False
        if i in self.staged and not retreat:
            # The native release can occur while the bridge is busy.
            stage, event, _ = self.staged[i]
            flags = completed(c.b)
            if flags is None or not flags & (1 << stage) or flags & (1 << event):return False
        units = c.status.get('war', {}).get('units', {})
        row = units.get(str(i), units.get(i, {}))
        if self.pending[1] == '守城':
            # A relief destination can fall while the native queue is busy.
            if self.pending[2] not in bases_for(c.b,self.side) - enemies_bases(c.b,self.side):return False
        if self.pending[1] == '護衛' or retreat and i == c.b.scene.chiefs.get(self.side):
            if isinstance(c.b,Bridge):c.refresh_sight()
            return (row.get('role') == role and (not retreat or job[-1] == self.pending[2])
                    and commander_rescue.valid(c,self,i,*self.pending[1:],units,players(c.b)))
        if retreat:
            held = c.retreat_sites(self.side) - enemies_bases(c.b, self.side)
            if (not 0 < row.get('hp', 0) < RETREAT_HP or job[-1] not in held
                    or i not in c.b.units or c.frame-c.status['frame'] > FPS):return False
            x, z = c.b.units[i]
            site = c.b.scene.base_at(x*1000, z*1000)
            if site == job[-1] or site is not None and Front(c,self).hold(i,site,row):return False
        return (row.get('role') == role and c.posture(i).get('general')
                and not c.guarding(i, self.side) and i not in c.retiring
                and (retreat or not row.get('fight')))

    def refuge(self, c, i, held, current=None, *, gate_fallback=False):
        """Prefer an uncontested supply base with a legal route home."""
        sc, pos, gates = c.b.scene, c.b.units[i], with_walls(c.b,c.sight.gates)
        if gates is None:return None
        start = cell(pos)
        safe = held.intersection(c.retreat_sites(self.side))
        castle = getattr(c.b, 'fan_defense', None)
        if castle:safe = {j for j in safe if castle.permits(c.b,i,'撤退',j)}
        if sc.index == 208 and self.side == 1 and current == 1 and 1 in safe:return None
        choices = refuge_choices(c,self.side,pos,safe-{current},self.supply_sites)
        # Do not buy the same failed approach again after the recovery
        # cooldown. An actual route to any base always takes precedence.
        defend = gate_fallback and i not in getattr(c,'failed_retreats',{})
        key = start, frozenset(held), gate_key(gates), current, defend, choices
        if i in self.routes and self.routes[i][0] == key:return self.routes[i][1]
        for j in choices:
            if path(sc, gates, held, start, j):
                self.routes[i] = key, j
                return j
        if defend:
            for j in choices:
                route = start_route(sc,gates,held,pos,j)
                if route and route.gate_hold:
                    self.routes[i] = key, j
                    return j
        # An unreachable formation must not stall other orders or repeat
        # pathfinding while terrain, ownership and position are unchanged.
        self.routes[i] = key, None

    def retreat(self, c, rows):
        """One paid order, ahead of new attacks and pending launches."""
        self.reserve_retreat = False
        b, sc = c.b, c.b.scene
        held = bases_for(b, self.side) - enemies_bases(b, self.side)
        if (not c.sight or not c.token or not c.points.can(self.side) or not opponents_of(b, self.side)
                or abs(c.frame-c.status['frame']) > FPS or not hasattr(b, 'read')):return False
        human = players(b)
        if human is None:return False
        if commander_rescue.respond(c,self,rows,human,held):return True
        if self.saving_retreat(c) or not held:return False
        hurt = sorted((u['hp'], not u['fight'], i) for i, u in rows.items()
                      if 0 < u['hp'] < (400 if u['fight'] else RETREAT_HP))
        if not hurt:return False
        front = None
        for hp, _, i in hurt:
            role = rows[i]['role']
            # Keep named attack orders, player orders and scripted missions.
            if (i in human or i not in army(self.side) or i not in b.units or c.side(i) != self.side
                    or story_locked(c,i)
                    or role not in ROLES or b.roles.get(i) != role or c.identities.get(i) != role
                    or i in sc.commanders or i in sc.protected or i in sc.escorts or i in self.blocked
                    or i in sc.bosses and not (i in self.staged and i in self.used)
                    or i in c.manual or i in c.targets or i in c.assignments or i in c.hidden or i in c.busy
                    or i in c.stagger or i in c.retiring or i in c.sight.inactive
                    or i in c.sight.withdrawing or i in c.status.get('retreat_speed', {}).get('owners', ())
                    or getattr(c,'failed_retreats',{}).get(i,0)>c.frame
                    or c.retreat_wait(i) or c.guarding(i, self.side) or not c.can_retreat(i)
                    or not c.posture(i).get('general') or any(job[0]==i for job in c.jobs)
                    or c.story and (i in c.story.actors or i in c.story.preparing)
                    or i in c.plans and c.plans[i][0] not in ('突擊', '突擊準備')):
                continue
            x, z = b.units[i]
            here = sc.base_at(x*1000, z*1000)
            if here is not None:
                if not front:front = Front(c,self)
                if front.hold(i,here,rows[i]):continue
            site = self.refuge(c, i, held, here, gate_fallback=True)
            if site is None:continue
            from war_cpu import recovering_here
            if recovering_here(c,self,i,site,rows[i]):continue
            if hp >= RETREAT_HP:
                # Keep the last point while an exposed, fighting leader
                # is close to needing it. No hold or debit while waiting.
                self.reserve_retreat = True
                break
            return self.send(c, i, '撤退', site)
        return False

    def saving_retreat(self, c):
        return self.reserve_retreat and c.points.available(self.side) < 2*UNIT

    def events(self, c, f):
        flags = c.story.seen if c.story else None
        if flags is None and getattr(c.b, 'channel', None):flags = completed(c.b)
        if flags is None:return 0
        fresh = flags & ~(self.seen or 0)
        self.seen = flags
        if fresh:
            for e, ids in self.dispatch.items():
                if fresh & (1 << e):
                    for i in ids:self.native[i] = f + 60*FPS
        return flags

    def save_launch(self, c):
        # Protect outstanding launch costs from discretionary spending.
        if self.saving_retreat(c):return True
        if not self.preparing:return False
        return not c.points.can(self.side,cost=1 + self.charges.cost() + int(self.reserve_retreat))

    def recon(self,c,eligible,held):
        # With no enemy base or sight contact, scout publicly known locations.
        # Rotate through reachable sites before revisiting one. Include the
        # perimeter of our own network even when we hold every base.
        gates=c.sight.gates
        if not eligible or gates is None or c.frame<self.probe_after:return
        sc=c.b.scene
        terrain=(gate_key(gates),frozenset(held))
        candidates=[]
        for i in eligible:
            if story_locked(c,i):continue
            start=c.b.units[i]
            for j,point in sc.forts.items():
                gap=dist(start,point)
                if gap<=4 or self.failed_probes.get((i,point))==(cell(start),terrain):continue
                cost=gap + .4*dist(point,(48,48)) + 12*(j in held)
                candidates.append((self.probes.get(point,-1),cost,i,point))
        # Bound pathfinding per turn. Retry a blocked pairing only after
        # movement, a gate change or a change in base ownership.
        for _,_,i,point in sorted(candidates)[:2]:
            start=c.b.units[i]
            if not reachable(sc,start,point,gates,held):
                self.failed_probes[i,point]=(cell(start),terrain)
                continue
            if self.send(c,i,'移動',point):
                self.probe_job=self.pending[0]
                return

    def decide(self, c, rows, stop, actions_now):
        b, f = c.b, c.frame
        sc = b.scene
        if not c.sight or not c.token or abs(f-c.status['frame']) > FPS or not opponents_of(b, self.side):return
        human = players(b) if hasattr(b, 'read') else None
        if human is None:return
        done = self.events(c, f)
        if last_pursuit.pursue(c, self, rows, stop):return
        held = bases_for(b, self.side) - enemies_bases(b, self.side)
        goals = {j for j in sc.forts if c.assault_site(j, self.side)}
        busy = set(stop) | set(c.manual) | set(c.relief) | set(c.targets)
        # A temporary native order supersedes our previous assignment. Do
        # not add these slots to the campaign's permanent exclusion set.
        locked = {i for i in army(self.side) if i in b.units and story_locked(c,i)}
        busy.update(locked)
        for i in locked:
            self.native.pop(i,None)
            if (i in self.advancing or i in self.preparing) and c.deployment.get(i,(None,))[0] is not None:
                c.deployment.pop(i,None)
        if locked.intersection(self.charges.team):
            self.charges.cancel(c,self.charges.team.keys()-locked)
        counts = Counter()
        for i, (role, kind, j, at) in list(self.advancing.items()):
            # A capture opens up another forward order. Leave a short
            # interval for the unit to consolidate or begin preparation.
            rally = kind == '守城'
            arrived = rally and rows.get(i, {}).get('site') == j
            if (i not in army(self.side) or i not in b.units or b.roles.get(i) != role or i in c.manual or i in locked
                    or j not in (held if rally else goals) or arrived
                    or f-at >= (35 if rally else 95)*FPS):
                del self.advancing[i]
                if i in army(self.side) and c.deployment.get(i, (None,))[0] == j:c.deployment.pop(i, None)
            elif not rally:counts[j] += 1
        # 策略點 remain usable even when every 軍令 is committed to a
        # retreat or launch. The caster's current movement is unchanged.
        from strategy_cpu import consider
        if consider(c,self,rows,busy,human):return
        adviser = reserved_adviser(c, self.side)
        if adviser is not None:
            busy.add(adviser)
            if adviser in self.charges.team:
                self.charges.cancel(c, self.charges.team.keys() - {adviser})
        if self.charges.team and self.charges.advance(c,rows,human):return
        if not c.points.can(self.side) or self.save_launch(c):return
        own = set(rows) & set(army(self.side)) & set(b.units)
        choices = []
        candidates = []
        retake = getattr(c, 'yellow_retake' if self.side == 2 else 'retake', {})
        can_stage = bool(goals and not self.charges.team and f >= self.next_prep)
        scouts = []
        patrols = []
        # Each commander relies on its own scouts.
        for other in hostile_army(b, self.side):
            if other in c.sight.inactive or other not in b.units:continue
            pos = officer_contact(c, other, self.side)
            if pos is not None:scouts.append((other, pos))
        pressure = Counter()
        for _, pos in scouts:
            if goals:
                j = min(goals, key=lambda k:dist(pos, sc.forts[k]))
                if dist(pos, sc.forts[j]) <= 9:pressure[j] += 1
        for i in sorted(own - busy - self.blocked - sc.commanders - sc.protected):
            u = rows[i]
            role = u['role']
            if (i in self.advancing or i in self.preparing or i in sc.escorts
                    or i in sc.bosses and i not in self.staged
                    or role not in ROLES or i not in sc.roster or sc.roster[i][1] != self.side
                    or c.guarding(i, self.side) or not free(c, i, self.side, role, human)
                    or f < c.deployment.get(i, (None, 0))[1]
                    or c.story and (i in c.story.actors or f < c.story.assigned.get(i, (None, 0))[1])):
                continue
            r = c.posture(i)
            if not r.get('general'):continue
            if u['fight'] or r['combat']:
                continue
            if u['hp'] < 480 or r['surge_end'] > f or i in c.assaults:continue
            start = b.units[i]
            if i in self.staged:
                stage, event, j = self.staged[i]
                if i not in self.used and done & (1 << stage) and not done & (1 << event) and j in goals:
                    choices.append((150-10*counts[j]+r['surge']/100, i, '攻城', j))
                continue
            if f < self.native.get(i, 0):continue
            if not goals:
                if scouts:
                    gap, enemy = min((dist(start, pos), k) for k, pos in scouts)
                    choices.append((90-gap, i, '敵將', enemy))
                else:patrols.append(i)
                continue
            # Form pairs on the nearest fronts. Extra attackers increasingly
            # prefer another approach, especially against a visible stack.
            def cost(j):
                tower = '射擊' in sc.bases[j]
                return (dist(start, sc.forts[j]) + 16*tower + 4*counts[j]
                        + 14*max(0, counts[j]-1) + 3*min(5, pressure[j])
                        - 12*int(retake.get(j,0)>f))
            if can_stage and not c.prepare_block(i):candidates.append(i)
            ordinary = goals - {self.charges.site}
            castle = getattr(b, 'fan_defense', None)
            if castle:ordinary = {j for j in ordinary if castle.permits(b,i,'攻城',j)}
            if not ordinary:continue
            j = min(ordinary, key=lambda z:(cost(z), z))
            effort = cost(j)
            force = min(100, r.get('soldiers', 0))*.08
            if counts[j] < 4:
                choices.append((90 + .08*r['surge'] + force - .4*effort, i, '攻城', j))
        if candidates and self.charges.start(c,goals,candidates):return

        # Flanking still needs a legal, non-player issuer.
        for score, i, kind, j in actions_now:
            if (i in own and i not in self.blocked and i not in human and i not in sc.commanders
                    and i not in busy and free(c, i, self.side, rows[i]['role'], human)
                    and not c.guarding(i, self.side) and not (c.story and i in c.story.actors)
                    and i not in self.advancing):
                choices.append((score, i, kind, j))
        if choices:
            _, i, kind, j = max(choices)
            self.send(c, i, kind, j)
        elif patrols:
            self.recon(c,patrols,held)

    def send(self, c, i, kind, target):
        if i not in army(self.side) or c.side(i) != self.side or not opponents_of(c.b, self.side):return False
        if story_locked(c,i):return False
        try:
            c.order(i, kind, None if kind == '突擊準備' else target, self.side, automatic=True, paid=True)
        except Offline:
            return False
        self.pending = (next(job for job in c.jobs if job[0] == i), kind, target)
        return True
