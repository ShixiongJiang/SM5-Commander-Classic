"""One commander's local estimates. No changes to combat, sight, ownership or troop stats."""
from collections import defaultdict
from itertools import combinations
from math import dist, sqrt
from balance import (STANDARD_HP, ratings, officer, damage_taken, soldier, frequency)
from combat_rules import SOLDIER_SHARE, factors
from personality import LABELS
from command_points import FPS, LAUNCH_COST, UNIT
from orders import army, bases_for
from factions import hostile_army, enemies_bases
from vision import officer_contact, own_officers
from retreat_speed import multiplier
from story_ai import free, players
from story_control import story_locked

# Estimates in map squares and battle seconds. Compare the same formation
# arriving normally and with the real +1 spirit, without granting a bonus.
MARCH_SPEED = .60
CONTACT = 5.5


def field_power(post, side, morale, boost=False, marching=False):
    role = post['role']
    lead, _, intel, charm = ratings(role)
    hp = post.get('officer_hp')
    life = min(1., max(0., hp / 1000)) if hp is not None else 1.
    troops = post.get('soldiers', 0)
    ranged = min(troops, post.get('ranged', 0))
    deputies = post.get('deputies', 0)
    named = post.get('general')
    chief = officer(role)
    attack = (chief.attack if named else 0.) + .5 * deputies
    health = (chief.durability * life / damage_taken(role) if named else 0.) + deputies
    for n, model in ((troops-ranged, 350), (ranged, 358)):
        if not n:continue
        unit = soldier(lead, intel, model, charm)
        attack += SOLDIER_SHARE * n * unit.attack * frequency(lead, intel, model)
        health += n * 60. / STANDARD_HP * unit.durability
    active = bool(post.get('surge_active'))
    spirit = post.get('spirit', 2) + int(boost and not active)
    a, d = factors(side, max(0, min(4, spirit)), morale, post.get('script_power', 0), active or boost,
                   one_heart=named and '一心' in LABELS.get(role, ()))
    guard = 0 if marching else post.get('guard_pct', 0)
    return sqrt(max(0., attack * a * health * d * (1 + guard/100)))


class Front:
    """One estimate per formation, counting en-route support at its destination once."""
    def __init__(self, c, commander):
        self.c, self.ai, self.sc = c, commander, c.b.scene
        self.morale = c.status.get('morale') or (400, 400)
        totals = c.status.get('command_morale')
        if totals and commander.side < len(totals) and totals[commander.side] is not None:
            self.morale = (totals[0], totals[commander.side])
        self.locals = defaultdict(dict)
        self.arrivals = defaultdict(dict)
        self.points = {}
        self.guards = {}
        # Estimates use the engine's two combat indices. Index 1 includes
        # only our own native command, never the other CPU's formations.
        self.held = (enemies_bases(c.b, commander.side), bases_for(c.b, commander.side))
        for side, formations in enumerate((hostile_army(c.b, commander.side), army(commander.side))):
            for i in formations:
                if (i not in c.b.units or i in c.retiring or i in c.sight.inactive
                        or i in c.sight.withdrawing or i in c.stagger):continue
                # Seeing a detached soldier does not reveal a general's
                # health, capabilities or the strength of his entire army.
                pos = (c.map_position(i, commander.side) if side else
                       officer_contact(c, i, commander.side))
                if pos is None:continue
                post = c.posture(i)
                if not post:continue
                site = self.sc.base_at(pos[0]*1000, pos[1]*1000)
                if site is None and post.get('combat') and self.sc.forts:
                    nearest = min(self.sc.forts, key=lambda k:dist(pos, self.sc.forts[k]))
                    if dist(pos,self.sc.forts[nearest]) <= CONTACT:site = nearest
                goal = commander.advancing.get(i) if side == 1 else None
                if site is not None:
                    self.locals[side,site][i] = field_power(post, side, self.morale)
                if (goal and goal[0] == post['role'] and goal[1] in ('攻城', '突擊')
                        and goal[2] != site and not post.get('combat')):
                    self.arrivals[goal[2]][i] = field_power(post, side, self.morale, marching=True)

    def garrison(self, j, side):
        if j not in self.held[side] or j in self.held[1-side]:return 0.
        if j in self.guards:return self.guards[j]
        # The public size is a fallback for unseen defenders. A capture
        # budget is a kill requirement, never that many living guards.
        _, limit = self.ai.sizes[j]
        count = round(.4 * limit)
        # A scout beyond the wall cannot see a garrison's exact strength.
        if side == 1 or any(self.sc.base_at(x*1000, z*1000) == j
                            for x, z in own_officers(self.c, self.ai.side)):
            actual = self.c.status.get('base_soldiers', {})
            count = actual.get(str(j), actual.get(j, count))
        residents = [ratings(self.c.b.roles[i]) for i in self.locals[side,j]
                     if self.c.posture(i).get('general')]
        lead = max((s[0] for s in residents), default=60)
        intel = max((s[2] for s in residents), default=60)
        guard = soldier(lead, intel, 350)
        a, d = factors(side, 2, self.morale)
        self.guards[j] = count * sqrt(SOLDIER_SHARE * guard.attack * frequency(lead,intel,350)
                                     * guard.durability * 60 / STANDARD_HP * a * d)
        return self.guards[j]

    def important(self,j):
        tiles, limit = self.ai.sizes[j]
        return (j in self.ai.objectives or tiles > 64 or limit >= 180
                or self.sc.bases[j].endswith(('本陣', '本阵', '城'))
                or any(i in self.sc.commanders for side in (0,1) for i in self.locals[side,j]))

    def balance(self, j, arriving=True):
        own = sum(self.locals[1,j].values()) + self.garrison(j, 1)
        if arriving:own += sum(self.arrivals[j].values())
        foe = sum(self.locals[0,j].values()) + self.garrison(j, 0)
        return own, foe

    def hold(self, i, j, row):
        """Apply the same defense checks whether the formation has help or not."""
        if j is None:return False
        friendly = j in self.held[1]
        if friendly and not row.get('fight') and not self.c.posture(i).get('combat'):return True
        if j not in self.held[0] and not friendly:return False
        own, foe = self.balance(j, arriving=False)
        if not foe:return friendly
        guards = self.locals[1,j]
        foes = sum(1 for k in self.locals[0,j] if self.c.posture(k).get('general'))
        # Retain a viable defense of an important base or a winning fight
        # that would turn into a loss if this formation withdrew.
        if friendly and self.important(j) and own >= foe * .75:return True
        if friendly and own - guards.get(i, 0) <= foe < own:return True
        if not friendly and (self.important(j) or foes == 1) and own >= foe:return True
        return False

    def options(self, j, candidates, slots):
        """Only differences made by 突擊 justify its extra cost and preparation."""
        own, foe = self.balance(j)
        if not 0 < own < foe:return
        values = {}
        for i in candidates:
            if i not in army(self.ai.side) or i in self.locals[1,j] or i in self.arrivals[j]:continue
            p = self.c.posture(i)
            if not p or not p.get('healthy') or p.get('surge_end',0)>self.c.frame:continue
            key = i, j
            if key not in self.points:
                role = p['role']
                seconds = dist(self.c.b.units[i], self.sc.forts[j]) / (
                    MARCH_SPEED * multiplier(role, assault=True))
                if seconds >= p['surge']:continue
                self.points[key] = (field_power(p,1,self.morale,marching=True),
                                    field_power(p,1,self.morale,True,True), seconds)
            values[i] = self.points[key]
        for n in range(1, min(2,slots,len(values))+1):
            for group in combinations(sorted(values),n):
                normal = own + sum(values[i][0] for i in group)
                charged = own + sum(values[i][1] for i in group)
                if normal < foe < charged:
                    yield (group, normal, charged, foe, max(values[i][2] for i in group))


class Charges:
    """One objective per coordinated attack. Each member pays for both steps."""
    def __init__(self, ai):
        self.ai = ai
        self.team = {}
        self.site = None
        self.active = {}

    def cost(self):
        return sum(LAUNCH_COST + int(i not in self.ai.preparing) for i in self.team)

    def can_launch(self,c):
        """Keep enough for every remaining member and any emergency retreat."""
        return c.points.can(self.ai.side,cost=len(self.team)*LAUNCH_COST + int(self.ai.reserve_retreat))

    def sent(self, c, i, kind):
        if kind == '突擊':
            self.active[i] = c.b.roles[i], c.frame + c.posture(i)['surge']*FPS
            self.team.pop(i,None)
            if not self.team:self.site = None
        if kind == '撤退':self.active.pop(i,None)

    def cancel(self,c,keep=()):
        for i in tuple(self.team):
            if i in keep:continue
            role = self.team.pop(i)
            if (self.ai.preparing.pop(i,None) and i in army(self.ai.side) and i not in c.manual
                    and c.b.roles.get(i) == role and c.plans.get(i) == ['突擊準備',None]):
                c.plans.pop(i,None)
                c.preparations.pop(i,None)
                c.deployment.pop(i,None)
                c.states[i] = '取消突擊準備'
        if not self.team:self.site = None
        c.sync_assaults()

    def valid(self,c,i):
        if i not in self.team or not c.assault_site(self.site,self.ai.side):return False
        human = players(c.b)
        if human is None or self.team.keys() & human:return False
        if any(c.b.roles.get(k)!=role or k not in c.b.units or k in c.manual or story_locked(c,k)
               or k in c.stagger or k in c.retiring or k not in army(self.ai.side)
               or c.posture(k).get('combat') for k,role in self.team.items()):return False
        if c.plans.get(i) == ['突擊',self.site] and any(
                not c.assault_ready(k) for k in self.team if k!=i):return False
        front = Front(c,self.ai)
        return any(set(ids)==self.team.keys() for ids,*_ in front.options(self.site,self.team,2))

    def funded(self,c,ids):
        """Budget every preparation now. Anticipate only income before the
        team is ready, at the current rate including scenario modifiers.
        Actual dispatch still checks the live wallet.
        """
        side=self.ai.side
        funds=c.points.available(side)-int(self.ai.reserve_retreat)*UNIT
        if funds<len(ids)*UNIT:return False
        ready=max(c.posture(i).get('prepare',0) for i in ids)//FPS
        return funds+ready*c.points.rates[side]>=len(ids)*int((1 + LAUNCH_COST)*UNIT)

    def start(self,c,goals,candidates):
        candidates = [i for i in candidates if not story_locked(c,i)]
        if not candidates:return False
        self.active = {i:v for i,v in self.active.items()
                       if i in army(self.ai.side) and c.b.roles.get(i)==v[0] and i in c.b.units and v[1]>c.frame
                       and (i in c.assaults or c.posture(i).get('surge_end',0)>c.frame)}
        slots = 2-len(self.active)
        if slots <= 0:return False
        front = Front(c,self.ai)
        offers = []
        castle = getattr(c.b, 'fan_defense', None)
        for j in goals:
            available = [i for i in candidates if castle.permits(c.b,i,'突擊',j)] if castle else candidates
            if not available:continue
            for ids, normal, charged, foe, seconds in front.options(j,available,slots):
                if not self.funded(c,ids):continue
                # Prefer a single troop, then a key objective, a safer
                # projected margin and a shorter march.
                offers.append((len(ids),not front.important(j),-charged/foe,seconds,j,ids))
        if not offers:return False
        _,_,_,_,j,ids = min(offers)
        self.team = {i:c.b.roles[i] for i in ids}
        self.site = j
        if self.ai.send(c,ids[0],'突擊準備',j):return True
        self.cancel(c)
        return False

    def advance(self,c,rows,human):
        j = self.site
        front = Front(c,self.ai)
        available = []
        for i,role in self.team.items():
            ready = i in self.ai.preparing
            row = rows.get(i,{})
            if (row.get('role') != role or row.get('fight') or story_locked(c,i) or c.guarding(i,self.ai.side)
                    or not free(c,i,self.ai.side,role,human,ready)
                    or i in c.targets or i in c.marches or not c.assault_site(j,self.ai.side)):continue
            if ready:
                if (i not in c.preparations or c.plans.get(i)!=['突擊準備',None]
                        or c.frame>self.ai.preparing[i][2]+60*FPS and not c.assault_ready(i)):continue
            elif c.prepare_block(i):continue
            available.append(i)
        # Re-evaluate the current fight before each order. Never redirect
        # a paid preparation to an unrelated target on capture.
        option = next(front.options(j,available,2),None)
        if not option:
            self.cancel(c)
            return False
        ids = option[0]
        if len(ids)<len(self.team):self.cancel(c,ids)
        for i in ids:
            if i not in self.ai.preparing:
                if c.points.can(self.ai.side,cost=1 + int(self.ai.reserve_retreat)):
                    self.ai.send(c,i,'突擊準備',j)
                return True
        if not self.can_launch(c):return True
        if all(c.assault_ready(i) for i in ids):
            self.ai.send(c,ids[0],'突擊',j)
            return True
        return False
