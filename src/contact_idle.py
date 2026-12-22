"""Recover standing melee decisions without changing attacks or live locks.

The game's active opponent is +72. The optional +76 candidate is passed
through the native hostility, reachability and order checks at selection.
"""
from dataclasses import dataclass
from math import dist
from struct import Struct

from balance import RANGED, is_general, is_officer, troop_type
from combat_horses import ACTORS, LINK, POSITION, U
from ladder_ai import IDLE, NONE
from stratagems import followers
from vision import clear_path, gate_limit, read_gates
from retreat_route import siege_gates

STALL = 60   # More than two complete 24-frame decision windows.
OFFICER_STALL = 36
OFFICER_RANGE = 400  # Native unmounted melee selector, in world units.
OFFICER_COOLDOWN = 120
SCAN_DELAY = 12
MAX_GAP = 8
HP = Struct('<ff')
MOTION = Struct('<H')


def word(data, off):
    return U.unpack_from(data, off)[0]


def officer_row(row):
    slot, q, k, _, _ = row
    return not k and q.actor == slot and is_general(q)


def stationary(npc, general=False, *, observing=False):
    # Guan Du used the officer selector (45/46). At Hu Lao even named
    # officers used the lower-detail 122/123 selector. Never touch the
    # separate ladder approach/climb states or a queued next action.
    state, flags = word(npc,64), word(npc,128)
    if (word(npc,68)!=0x91 or word(npc,88)!=NONE or word(npc,108)!=NONE
            or word(npc,116)>24):
        return False
    if not general:
        return (state in IDLE and flags&0x8003819==1 and word(npc,112)==0
                and not any(npc[32:40]))
    if (npc[140]>3 or state not in ((0,45,46) if npc[140]==3 else (0,*IDLE))
            or bool(flags&2)!=bool(word(npc,72))):
        return False
    if flags in (0x403,0x407):
        # Liu Bei held this 30-frame wait twice in succession, without
        # moving. Count elapsed standing time, but do not act during it.
        return (observing and state in (46,123) and 0<word(npc,112)<=30
                and LINK.unpack_from(npc,32)==(0,1))
    if word(npc,112) or any(npc[32:40]):return False
    if flags in (0x803,0x807):return observing
    return flags in (1,5,0x201,0x205,3,7,0x203,0x207,0x801,0x805)


def actor(field, row, npc, body, source, *, observing=False):
    slot, q, k, ident, _ = row
    if (not body or len(body) != 728 or not npc or len(npc) != 144
            or not 1 <= slot < 150 or not 2 <= q.owner < 80
            or not q.count or not q.active & (1 << k)
            or npc[56:64] != LINK.pack(slot, field.ai + 176*q.slot)
            or word(npc, 128) & 0x08000001 != 1
            or word(body, 0x38) & 0xffff != slot or body[0xe8] & 0x20
            or word(body, 0x14c) != field.p + 0x32200 + 44*slot
            or word(body, 0x26c) or body[4:8] != ident[6]):
        return
    mx, hp = HP.unpack_from(body, 0x100)
    if not 0 < hp <= mx == ident[-1]:
        return
    # Only a standing actor. This rejects windup, hits, block, attacks,
    # movement, ladders and all unrecognized motions.
    if source:
        general = officer_row(row)
        motion = MOTION.unpack_from(body,0x58)[0] if general else word(body,0x58)
        if motion or not stationary(npc,general,observing=observing):return
    x, y, z = POSITION.unpack_from(npc)
    if 0 < x < 96000 and 0 < z < 96000 and -20000 < y < 40000:
        return x, y, z


def contact(grid, gates, pos, target, reach, *, ranged=False):
    if not pos or not target or gates is None or not grid:
        return False
    x, _, z = pos
    a, _, b = target
    start, end = (x/1000, z/1000), (a/1000, b/1000)
    gap = dist(pos, target)
    return (0 < gap <= (reach if ranged else min(800, reach))
            and gate_limit(grid, gates, start, end) == 1.
            and clear_path(grid, *start, *end, gap/1000))


@dataclass
class Watch:
    identity: tuple
    anchor: tuple
    first: int
    last: int
    retried: bool = False


def order_key(row):
    if not row or len(row)!=144:return None
    kind=word(row,108)
    if kind in (3,7):return kind,word(row,96)
    if kind in (4,6):return kind,row[129],row[133]
    if kind==5:return kind,row[32:44]
    return (kind,)


def ignoring_combat(field,owner,melee):
    setting=field.disengaged.get(owner)
    # A one-way downhill route (4) by itself does not prevent attacking.
    return setting is not None and (not melee or setting[1]!=4)


def nearby_opponent(field,cmd,live,actors,ab,gates,pool,row,pos,npc,taunt,order):
    """Keep an effective lock. Look for a new opponent only at arm's reach."""
    q=row[1]
    primary=word(npc,72)
    current,rem=divmod(primary-pool,144)
    if primary and (rem or not 1<=current<150):return None,False
    if current not in live:current=None
    focus=taunt['source'] if taunt else (order[1] if order and order[0]==3 else None)
    attached=followers(field.scene) if focus is not None else {}
    sides=getattr(field,'affiliations',{})
    def eligible(j):
        target=live[j]
        d=target[1]
        preferred=attached.get(d.owner,d.owner)==focus
        if (d.team==q.team or d.team not in (0,1) or taunt and not preferred
                or preferred and sides.get(d.owner,d.team)!=sides.get(focus,d.team)
                or d.owner in cmd.withdrawing and not preferred
                or d.owner in field.concealed):
            return
        n=actors[j*144:j*144+144]
        if abs(POSITION.unpack_from(n)[0]-pos[0])>OFFICER_RANGE:return
        dest=actor(field,target,n,ab[728*j:728*(j+1)],False)
        if not contact(field.scene.grid,gates,pos,dest,min(OFFICER_RANGE,q.reach)):return
        return (not preferred, j!=current, bool(taunt and (target[2] or d.sub)), dist(pos,dest), j)
    old=None
    if current is not None:
        old=eligible(current)
        if old and (focus is None or not old[0]):return current,False
    # Prefer the named target. Only a verified close attacker may interrupt
    # an ordinary pursuit, and a taunted officer never takes this fallback.
    intercept=field.withdraw_contacts.intercepted.get(q.owner) if focus is not None and not taunt else None
    choices=(v for j in live if (v:=eligible(j)) and (focus is None or not v[0]
             or intercept and intercept[0]==focus and live[j][1].slot in intercept[1]))
    best=min(choices,default=None)
    if best:return best[-1],best[-1]!=current
    if current is not None and old and not taunt:return current,False
    return None,False


def attack_range(row):
    return min(row[1].reach, OFFICER_RANGE) if officer_row(row) else row[1].reach


def local_candidate(field, cmd, live, actors, ab, gates, source, pos, player, ranged):
    """Rank a free attacker's reachable opponents. Zero refers to P1's AI record.

    A tie between P1 and a regular actor is left to SM5. Slot zero must
    never win a tie just because of the order of the native actor array.
    """
    reach = attack_range(source)
    grid = field.scene.grid
    if not contact(grid, gates, pos, player.position, reach, ranged=ranged):
        return
    best = dist(pos, player.position)
    choice = 0
    alternative = False
    for j, row in live.items():
        q = row[1]
        if (q.team != 0 or q.owner == player.pair[0] or q.owner in cmd.withdrawing
                or q.owner in field.concealed):
            continue
        npc = actors[j*144:j*144+144]
        if abs(POSITION.unpack_from(npc)[0]-pos[0]) > (best if alternative else reach):
            continue
        dest = actor(field, row, npc, ab[j*728:j*728+728], False)
        if not dest:continue
        gap = dist(pos, dest)
        if (alternative and gap>best) or not contact(grid, gates, pos, dest, reach, ranged=ranged):
            continue
        alternative = True
        if gap < best:
            choice, best = j, gap
        elif gap == best and choice == 0:
            choice = -1
    # Native selection is sufficient when only one target is available.
    return choice if alternative else None


class ContactIdle:
    def __init__(self):
        self.clear()

    def clear(self):
        self.watches = {}
        self.pending = None
        self.next_retry = {}
        self.next_hint = {}
        self.report = {}
        self.last_choice = {}
        self.comparison = None

    def consider(self, field, frame, live, actors, ab, gates, cmd, row, pos, npc, player, ranged):
        # A new, free decision only. Never replace an active personal lock,
        # forced action, queued attack, named pursuit or scripted objective.
        slot,q,_,ident,_ = row
        if (q.team!=1 or q.owner in cmd.controls or word(npc,72)
                or not stationary(npc,officer_row(row))):
            return False
        order = order_key(field.march.march_orders.get(q.owner))
        if order and order[0]==3:return False
        j = local_candidate(field,cmd,live,actors,ab,gates,row,pos,player,ranged)
        if j is None:return False
        if j < 0:return True
        pool=field.ai-0x2d00+ACTORS
        cache=word(npc,76)
        if cache:
            previous,rem=divmod(cache-pool,144)
            if rem or previous==j or previous and previous not in live:return True
        # Leave the engine time to accept or reject the recommendation.
        other=live[j] if j else None
        key=(ident,j,other[3] if other else player.stamp)
        last=self.last_choice.get(slot)
        if last and last[0]==key and 0<=frame-last[1]<SCAN_DELAY:return True
        self.pending=(row,other,npc,frame,None,True,order)
        self.comparison=player
        try:
            if field.write('idle_candidate',slot,npc[76:80],U.pack(pool+144*j)):
                self.last_choice[slot]=(key,frame)
                totals=field.tempo_totals
                totals['npc_candidates']=totals.get('npc_candidates',0)+1
        finally:
            self.pending=self.comparison=None
        return True

    def step(self, field, frame, groups, cmd, rows, actors, ab, gates, *, player_only=False):
        previous, self.watches = self.watches, {}
        pool = field.ai - 0x2d00 + ACTORS
        live = {r[0]:r for r in rows}
        targeter=getattr(field,'target_priority',None)
        player=targeter.npc_target() if targeter and any(r[1].team==1 for r in rows) else None
        if player_only and player is None:return
        incoming = {}
        for j, other in live.items():
            if not 0<j<150:continue
            ref = word(actors,144*j+72)
            if ref:incoming.setdefault(ref,[]).append(j)
        for slot, row in live.items():
            npc = actors[144*slot:144*(slot+1)]
            melee = officer_row(row)
            if len(npc) != 144 or not stationary(npc,melee,observing=True):
                continue
            q=groups[row[1].slot]
            control=cmd.controls.get(q.owner) if melee and isinstance(cmd.controls,dict) else None
            taunt=control if control and control.get('kind')=='挑釁' else None
            ranged = troop_type(row[3][2]) in RANGED
            if (q.team not in (0,1) or (ranged and not player) or q.slot in field.skills.shield
                    or q.slot in field.combat.braced or field.skills.report.get(q.slot,{}).get('phase')
                    or ignoring_combat(field,q.owner,melee) or q.owner in cmd.withdrawing or cmd.locked(q)
                    or q.owner in cmd.controls and not taunt or q.owner in cmd.no_attack
                    or q.owner in cmd.retreat_preparing):
                continue
            pos = actor(field, row, npc, ab[728*slot:728*(slot+1)], True, observing=True)
            if not pos:continue
            if player and self.consider(field,frame,live,actors,ab,gates,cmd,row,pos,npc,player,ranged):
                continue
            if player_only or ranged:continue
            primary,cache=LINK.unpack_from(npc,72)
            hint=False
            order=None
            if melee:
                order=order_key(field.march.march_orders.get(q.owner))
                j,hint=nearby_opponent(field,cmd,live,actors,ab,gates,pool,row,pos,npc,taunt,order)
                if j is None:continue
            elif primary:
                if cache and cache!=primary:continue
                j, rem = divmod(primary - pool, 144)
                if rem or j not in live:continue
            else:
                if cache:continue
                # A soldier can drop his personal target in a crowd while
                # his squad remains engaged. Only retry against an actual
                # attacker from that squad. Never pick a new victim.
                enemy_slot=groups[row[1].slot].target
                attackers=[k for k in incoming.get(pool+144*slot,())
                           if live[k][1].slot==enemy_slot]
                if len(attackers)!=1:continue
                j=attackers[0]
            other = live[j]
            q, d = groups[row[1].slot], groups[other[1].slot]
            if (q.team == d.team or d.team not in (0,1) or not melee and (
                    d.owner in field.disengaged or d.owner in cmd.withdrawing or cmd.locked(d)
                    or d.owner in cmd.controls or d.owner in cmd.no_attack
                    or d.owner in cmd.retreat_preparing)):
                continue
            dest = actor(field, other, actors[144*j:144*(j+1)], ab[728*j:728*(j+1)], False)
            reach = min(q.reach, OFFICER_RANGE) if melee else q.reach
            if not contact(field.scene.grid, gates, pos, dest, reach):
                continue
            # Switching between native decision states while standing on
            # the same lock is not an action. A new target still starts over.
            plan = (order,taunt['source'] if taunt else None,primary,hint) if melee else (q.target,npc[64:80])
            key = row[3], plan, j, other[3]
            watch = previous.get(slot)
            if (not watch or watch.identity != key or not 0 < frame-watch.last <= MAX_GAP
                    or dist(pos, watch.anchor) > 60):
                watch = Watch(key, pos, frame, frame)
            watch.last = frame
            self.watches[slot] = watch
            wait = SCAN_DELAY if hint else (OFFICER_STALL if melee else STALL)
            if watch.retried or frame-watch.first < wait:
                continue
            if melee:
                if not stationary(npc,True):continue
                who = q.team, q.owner, q.role
                if frame < (self.next_hint if hint else self.next_retry).get(who,0):
                    continue
            if hint:
                if cache==pool+144*j:continue
                kind,old,new='idle_candidate',npc[76:80],U.pack(pool+144*j)
            else:
                if word(npc,116)<2:continue
                kind,old,new='idle_rethink',npc[116:120],U.pack(1)
            self.pending = (row, other, npc, frame, actors[144*j+72:144*j+80],hint,order)
            try:
                if field.write(kind,slot,old,new):
                    watch.retried = True
                    field.decisions.pop(slot, None)
                    stats = field.tempo_totals
                    counter='officer_candidates' if hint else 'idle_rethinks'
                    stats[counter]=stats.get(counter,0)+1
                    if melee:
                        if hint:self.next_hint[who]=frame+24
                        else:self.next_retry[who]=frame+OFFICER_COOLDOWN
                        info = self.report.setdefault(q.owner, {})
                        if info.get('role') != q.role or info.get('side') != q.team:
                            info.clear()
                            info.update(role=q.role, side=q.team, retries=0, frames_advanced=0, candidates=0)
                        if hint:info['candidates']+=1
                        else:
                            info['retries'] += 1
                            info['frames_advanced'] += word(npc,116)-1
                        info.update(frame=frame, waited=frame-watch.first, target=d.owner)
            finally:
                self.pending = None

    def address(self, field, slot, old, new, candidate=False):
        """Recheck both actors before suggesting a target or shortening a decision."""
        if not self.pending:
            return
        source, other, before, frame, target_lock, hint, plan = self.pending
        melee = officer_row(source)
        root = field.ai - 0x2d00
        read = field.g.read
        if hint!=candidate:return
        if hint:
            if self.comparison is None and (not melee or other is None):return
            if other is not None and not 1<=other[0]<150:return
            j=other[0] if other else 0
            if old!=before[76:80] or new!=U.pack(root+ACTORS+144*j):return
        elif new!=U.pack(1) or old!=before[116:120] or not 2<=word(old,0)<=24:return
        secondary=read(0x7b5898+0x190,4)
        if (slot != source[0] or not field.good()
                or read(0x75d498, 4) != U.pack(root) or read(field.clock, 4) != U.pack(frame)
                or (self.comparison is None and read(0x7b5898+0x98, 8) != bytes(8))
                or not secondary or len(secondary)!=4 or secondary == U.pack(source[1].owner)):
            return
        gates = read_gates(field.scene, read, field.p)
        gates = siege_gates(field.scene, read, field.p, gates)
        player=self.comparison
        ranged=troop_type(source[3][2]) in RANGED
        if player:
            if (not hint or source[1].team!=1 or word(before,72)
                    or source[1].owner==player.pair[0]
                    or field.target_priority.npc_target()!=player):
                return
        positions = []
        for row in (other, source):
            if row is None:
                if not player:return
                positions.append(player.position)
                continue
            i, q, k, ident, _ = row
            if not field.actor_ok(i,q,ident) or (not k and is_officer(q) and not field.officer_ok(q)):
                return
            # An allegiance switch can precede the visible actor update.
            roster = read(field.p+0x2b8+248*q.owner+32, 40)
            group = read(field.p+0x5020+616*q.slot+24, 57)
            if (not roster or len(roster) != 40 or word(roster,0) != q.owner
                    or word(roster,8) != ident[5] or roster[36] & 15
                    or not group or len(group) != 57 or word(group,0) != q.slot
                    or word(group,44) != q.owner or group[56] & 7):
                return
            order = read(root+144*q.owner+88, 36)
            # A target breaking its own lock (1) is still attackable.
            # Concealment (2) blocks both directions. The selector has
            # already excluded retreating troops except explicit pursuits.
            forbidden=2 if (melee or player) and i!=slot else 3
            if (not order or len(order) != 36 or word(order,0) != q.owner
                    or not order[32] & 1 or order[34] & forbidden):
                return
            body = read(field.a + 728*i, 728)
            addr = root + ACTORS + 144*i
            npc = read(addr, 144)
            if i==slot and player and word(order,20)==3:return
            if i != slot and not melee and not player and before[72:80]==bytes(8):
                if (not npc or npc[72:80]!=target_lock
                        or read(field.ai+176*source[1].slot+136,4)!=U.pack(field.ai+176*q.slot)):
                    return
            if i == slot and plan is not None and order_key(read(root+144*q.owner,144))!=plan:return
            if i == slot and (not npc or npc[:12] != before[:12] or npc[56:76] != before[56:76]
                              or (hint or not melee) and npc[76:80]!=before[76:80]):
                return
            positions.append(actor(field, row, npc, body, i == slot))
        reach = attack_range(source)
        if player and other and (not all(positions) or
                dist(positions[1],positions[0])>=dist(positions[1],player.position)):return
        if player and (read(field.clock,4)!=U.pack(frame)
                       or not contact(field.scene.grid,gates,positions[1],player.position,reach,ranged=ranged)):
            return
        if contact(field.scene.grid, gates, positions[1], positions[0], reach, ranged=ranged):
            return addr + (76 if hint else 116)
