"""Choose a reachable nearby opponent at a free native decision.

The game's active opponent is +72 and its suggested candidate is +76.
Never clear the active pointer, start a swing, or rewrite an army order.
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


def approaching(npc, body=None, offset=0):
    """Only a free on-foot approach. Never change steering, ladders or actions."""
    state=word(npc,64)
    if state in (48,50,51):
        # 成都: these selectors also occur while turning, waiting and
        # taking hits. Accept only the observed locked, on-foot run.
        if (npc[140]!=3 or word(npc,128) not in (0x203,0x207)
                or not body or len(body)<offset+0x5a
                or MOTION.unpack_from(body,offset+0x58)[0]!=5):
            return False
    elif state not in (0,8,28,43,45,46,*IDLE):
        return False
    return (word(npc,68)==0x91
            and word(npc,88)==NONE and word(npc,108)==NONE and not word(npc,112)
            and not any(npc[32:40]) and word(npc,116)<=24 and npc[140]<=3
            and word(npc,128) in (1,5,0x201,0x205,3,7,0x203,0x207)
            and bool(word(npc,128)&2)==bool(word(npc,72)))


def moving_officer(npc, body, offset=0):
    return word(npc,64) in (8,28,43) or MOTION.unpack_from(body,offset+0x58)[0]==5


def actor(field, row, npc, body, source, *, observing=False, approach=False):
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
    # A distance comparison additionally accepts the ordinary running motion.
    # Nothing else may operate on a moving actor.
    if source:
        general = officer_row(row)
        motion = MOTION.unpack_from(body,0x58)[0] if general else word(body,0x58)
        if not (approach and general and motion in (0,5) and approaching(npc,body)):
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


def nearby_opponent(field,cmd,live,actors,ab,gates,pool,row,pos,npc,taunt,order,strict=None,ranged=False):
    """Idle retry or a formation-specific hint after the free decision pass."""
    q=row[1]
    primary=word(npc,72)
    current,rem=divmod(primary-pool,144)
    if primary and (rem or not 1<=current<150):return None,False
    if current not in live:current=None
    pursuit=order and order[0]==3 and order[1] in cmd.withdrawing
    focus=taunt['source'] if taunt else strict if strict is not None else (order[1] if pursuit else None)
    reach=attack_range(row)
    attached=followers(field.scene) if focus is not None else {}
    sides=getattr(field,'affiliations',{})
    def eligible(j):
        target=live[j]
        d=target[1]
        preferred=d.owner==focus or (attached.get(d.owner,d.owner)==focus and
            (strict is None or d.owner not in getattr(cmd,'guard_orders',{})))
        if (d.team==q.team or d.team not in (0,1) or (taunt or strict is not None) and not preferred
                or preferred and sides.get(d.owner,d.team)!=sides.get(focus,d.team)
                or d.owner in cmd.withdrawing and not preferred
                or d.owner in field.concealed):
            return
        n=actors[j*144:j*144+144]
        if abs(POSITION.unpack_from(n)[0]-pos[0])>reach:return
        dest=actor(field,target,n,ab[728*j:728*(j+1)],False)
        if not contact(field.scene.grid,gates,pos,dest,reach,ranged=ranged):return
        return (not preferred, j!=current, bool(taunt and (target[2] or d.sub)), dist(pos,dest), j)
    old=None
    if current is not None:
        old=eligible(current)
        if old and (focus is None or not old[0]):return current,False
    # Only a forced focus or explicit chase of a routed column stays named.
    choices=(v for j in live if (v:=eligible(j)) and (focus is None or not v[0]))
    best=min(choices,default=None)
    if best:return best[-1],best[-1]!=current
    return None,False


def attack_range(row):
    return min(row[1].reach, OFFICER_RANGE) if officer_row(row) else row[1].reach


@dataclass(frozen=True)
class Comparison:
    player: object
    moving: bool
    previous: tuple | None
    old_pos: tuple | None
    dest: tuple
    redirected: bool


def local_candidate(field,cmd,live,gates,source,pos,player,ranged,current,moving,neighbors):
    """Compare all reachable bodies in the same frame, including an eligible P1."""
    q=source[1]
    reach=q.reach if moving else attack_range(source)
    grid=field.scene.grid
    foes=neighbors[1-q.team]
    old_pos=player.position if current==0 and player else foes.get(current)
    if current is not None and not old_pos:return
    player_near=bool(player and contact(grid,gates,pos,player.position,reach,ranged=ranged))
    screens=getattr(getattr(cmd,'focus',None),'screens',{}).get(q.slot,{})
    options=[]
    guards={}
    if player_near:
        options.append((dist(pos,player.position),0!=current,0,player.position))
    for j,point in foes.items():
        d=live[j][1]
        if (abs(pos[0]-point[0])>reach or abs(pos[2]-point[2])>reach
                or d.owner in cmd.withdrawing or d.owner in field.concealed
                or player and d.owner==player.pair[0]):
            continue
        if not contact(grid,gates,pos,point,reach,ranged=ranged):continue
        option=(dist(pos,point),j!=current,j,point)
        options.append(option)
        if screens and d.owner in screens.values():
            guards[d.owner]=min(option,guards.get(d.owner,option))
    if not options:return
    gap,_,choice,dest=min(options)
    if choice==0 and current is None:
        if len(options)==1:return  # P1 alone already uses the native selector
        if any(entry[0]==gap for entry in options[1:]):
            return -1,None,None,True,False  # unclaimed tie: do not bias the player
    # A guard intercepts a new incidental contact as well as a named order.
    screen=guards.get(screens.get(live[choice][1].owner)) if choice and guards else None
    if screen:
        _,_,choice,dest=screen
    if choice==current:return
    old_ineligible=bool(current and (live[current][1].owner in cmd.withdrawing
                                     or live[current][1].owner in field.concealed))
    return choice,dest,old_pos,player_near,bool(screen or old_ineligible)


def visible_bodies(field,live,actors,ab):
    """Check identity once per frame, even in a crowd of 150 actors."""
    result=({}, {})
    for j,other in live.items():
        if other[1].team not in (0,1):continue
        point=actor(field,other,actors[j*144:j*144+144],ab[728*j:728*j+728],False)
        if point:result[other[1].team][j]=point
    return result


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
        self.focus_hint = None

    def consider(self, field, frame, live, actors, ab, gates, cmd, row, pos, npc, player, ranged, neighbors):
        slot,q,_,ident,_=row
        pool=field.ai-0x2d00+ACTORS
        primary,cache=LINK.unpack_from(npc,72)
        melee=officer_row(row)
        if not (stationary(npc,melee) or melee and approaching(npc,ab,728*slot)):return False
        # A player replacing a scripted officer may have a nonzero pair.
        # Check that binding even for blue attackers, without offering
        # their own player as an enemy or treating that slot as a source.
        binding=player
        if player and q.owner==player.pair[0]:return False
        if q.team!=1:player=None
        current=None
        if primary:
            current,rem=divmod(primary-pool,144)
            if (rem or (current==0 and not player) or (current!=0 and
                    (current not in live or live[current][1].team==q.team))):
                return False
        if cache:
            index,rem=divmod(cache-pool,144)
            # A cached suggestion can point at a soldier already unloaded by
            # the camera. It is not the current opponent. For an officer's
            # verified lock we can replace that hint without dereferencing it.
            # Still reject malformed, out-of-pool and unverified player links.
            if rem or not 0<=index<150 or (index==0 and not player):return False
            if index and index not in live and not (melee and primary):return False
        order=order_key(field.march.march_orders.get(q.owner))
        if order and order[0]==3 and order[1] in cmd.withdrawing:return False
        moving=melee and moving_officer(npc,ab,728*slot)
        if not (primary or player or moving or cache):return False
        result=local_candidate(field,cmd,live,gates,row,pos,player,ranged,current,moving,neighbors)
        if not result:return False
        j,dest,old_pos,player_near,redirected=result
        if j<0:return True
        if not primary:
            # No lock to replace. Keep the original officer idle timer and
            # avoid starting fights with spectators or unengaged soldiers.
            if not player_near and not moving and not cache:
                return False
            if cache==pool+144*j:return True
        other=live[j] if j else None
        key=(ident,primary,j,other[3] if other else player.stamp)
        last=self.last_choice.get(slot)
        # A verified officer lock can be reacquired by SM5 even while its
        # hint still names the nearer opponent. Recheck that lock on the
        # next frame, without speeding up idle hints or soldier decisions.
        delay=1 if primary and melee else SCAN_DELAY
        if last and last[0]==key and 0<=frame-last[1]<delay:return True
        self.pending=(row,other,npc,frame,None,True,order)
        self.comparison=Comparison(binding,moving,live.get(current),old_pos,dest,redirected)
        try:
            dst=pool+144*j
            # Change only an existing, verified free lock. Never clear it
            # or manufacture an attack, and never write the human's record.
            old,new=(npc[72:80],LINK.pack(dst,dst if cache else 0)) if primary else (npc[76:80],U.pack(dst))
            if field.write('idle_candidate',slot,old,new):
                self.last_choice[slot]=(key,frame)
                field.decisions.pop(slot,None)
                totals=field.tempo_totals
                name='npc_retargets' if primary else 'npc_candidates'
                totals[name]=totals.get(name,0)+1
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
        focus=getattr(cmd,'focus',None)
        forced=getattr(focus,'units',{})
        missions=getattr(focus,'missions',())
        neighbors=visible_bodies(field,live,actors,ab)
        for j, other in live.items():
            if not 0<j<150:continue
            ref = word(actors,144*j+72)
            if ref:incoming.setdefault(ref,[]).append(j)
        # An update is only valid inside the sampled game frame. Compare
        # officers first so a large crowd cannot monopolise that time just
        # because SM5 loaded its soldiers into the lower slots first.
        for row in sorted(live.values(),key=officer_row,reverse=True):
            slot=row[0]
            npc = actors[144*slot:144*(slot+1)]
            melee = officer_row(row)
            if len(npc) != 144:continue
            q=groups[row[1].slot]
            if q.owner in missions and q.owner not in cmd.controls:continue
            control=cmd.controls.get(q.owner) if isinstance(cmd.controls,dict) else None
            rooted=bool(control and control.get('kind')=='止步')
            compare=q.slot not in forced and (q.owner not in cmd.controls or rooted)
            approach=compare and not rooted and melee and approaching(npc,ab,728*slot)
            if not approach and not stationary(npc,melee,observing=True):continue
            taunt=control if melee and control and control.get('kind')=='挑釁' else None
            strict=forced.get(q.slot) if not taunt and not player_only else None
            ranged = troop_type(row[3][2]) in RANGED
            if (q.team not in (0,1) or q.slot in field.skills.shield
                    or q.slot in field.combat.braced or field.skills.report.get(q.slot,{}).get('phase')
                    or ignoring_combat(field,q.owner,melee) or q.owner in cmd.withdrawing or cmd.locked(q)
                    or q.owner in cmd.controls and not (taunt or rooted) or q.owner in cmd.no_attack
                    or q.owner in cmd.retreat_preparing):
                continue
            pos = actor(field, row, npc, ab[728*slot:728*(slot+1)], True, observing=True,approach=approach)
            if not pos:continue
            if compare and self.consider(field,frame,live,actors,ab,gates,cmd,row,pos,npc,player,ranged,neighbors):
                continue
            if approach and (MOTION.unpack_from(ab,728*slot+0x58)[0] or not stationary(npc,melee,observing=True)):continue
            if player_only or ranged and strict is None:continue
            primary,cache=LINK.unpack_from(npc,72)
            hint=False
            order=None
            if melee or strict is not None:
                order=order_key(field.march.march_orders.get(q.owner))
                if strict is not None and order is None:continue
                j,hint=nearby_opponent(field,cmd,live,actors,ab,gates,pool,row,pos,npc,taunt,order,strict,ranged)
                if j is None:continue
                if not melee and not hint:continue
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
            if (q.team == d.team or d.team not in (0,1) or not melee and strict is None and (
                    d.owner in field.disengaged or d.owner in cmd.withdrawing or cmd.locked(d)
                    or d.owner in cmd.controls or d.owner in cmd.no_attack
                    or d.owner in cmd.retreat_preparing)):
                continue
            dest = actor(field, other, actors[144*j:144*(j+1)], ab[728*j:728*(j+1)], False)
            reach = min(q.reach, OFFICER_RANGE) if melee else q.reach
            if not contact(field.scene.grid, gates, pos, dest, reach, ranged=ranged):
                continue
            # Switching between native decision states while standing on
            # the same lock is not an action. A new target still starts over.
            plan = (order,taunt['source'] if taunt else strict,primary,hint) if melee or strict is not None else (q.target,npc[64:80])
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
            if hint and strict is not None:
                self.focus_hint = (slot, q.slot, other[0], d.owner, strict)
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
                self.focus_hint = None

    def address(self, field, slot, old, new, candidate=False):
        """Recheck both actors before suggesting a target or shortening a decision."""
        if not self.pending:
            return
        source, other, before, frame, target_lock, hint, plan = self.pending
        melee = officer_row(source)
        root = field.ai - 0x2d00
        read = field.g.read
        if hint!=candidate:return
        comparison=self.comparison
        player=comparison.player if comparison else None
        moving=bool(comparison and comparison.moving)
        replace_lock=bool(comparison and word(before,72))
        focused=False
        if self.focus_hint is not None:
            if not hint or other is None or plan is None:return
            strict=self.focus_hint[-1]
            if (self.focus_hint!=(slot,source[1].slot,other[0],other[1].owner,strict)
                    or other[1].team==source[1].team
                    or other[1].owner!=strict and followers(field.scene).get(other[1].owner)!=strict):return
            focused=True
        if hint:
            if self.comparison is None and not focused and (not melee or other is None):return
            if other is not None and not 1<=other[0]<150:return
            j=other[0] if other else 0
            pool=root+ACTORS
            dst=pool+144*j
            if replace_lock:
                primary,cache=LINK.unpack_from(before,72)
                prior=comparison.previous
                if (primary!=pool+144*(prior[0] if prior else 0) or dst==primary
                        or not prior and not player or old!=before[72:80]
                        or new!=LINK.pack(dst,dst if cache else 0)):return
            elif old!=before[76:80] or new!=U.pack(dst):return
        elif new!=U.pack(1) or old!=before[116:120] or not 2<=word(old,0)<=24:return
        secondary=read(0x7b5898+0x190,4)
        if (slot != source[0] or not field.good()
                or read(0x75d498, 4) != U.pack(root) or read(field.clock, 4) != U.pack(frame)
                or (not player and read(0x7b5898+0x98, 8) != bytes(8))
                or not secondary or len(secondary)!=4 or secondary == U.pack(source[1].owner)):
            return
        gates = read_gates(field.scene, read, field.p)
        gates = siege_gates(field.scene, read, field.p, gates)
        ranged=troop_type(source[3][2]) in RANGED
        if player:
            if (not hint or source[1].owner==player.pair[0]
                    or (other is None or replace_lock and not comparison.previous) and source[1].team!=1
                    or other and other[1].team==source[1].team
                    or field.target_priority.npc_target()!=player):
                return
        positions = []
        prior=comparison.previous if replace_lock else None
        for row in ((prior,other,source) if prior else (other,source)):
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
                    or word(roster,8) != ident[5] or roster[36] & (7 if row is prior else 15)
                    or not group or len(group) != 57 or word(group,0) != q.slot
                    or word(group,44) != q.owner or group[56] & 7):
                return
            order = read(root+144*q.owner+88, 36)
            # A target breaking its own lock (1) is still attackable.
            # Concealment (2) blocks both directions. The selector has
            # already excluded retreating troops except explicit pursuits.
            forbidden=2 if (melee or comparison or focused) and i!=slot else 3
            if row is prior:forbidden=0  # read only, this opponent is being dropped
            if (not order or len(order) != 36 or word(order,0) != q.owner
                    or not order[32] & 1 or order[34] & forbidden):
                return
            body = read(field.a + 728*i, 728)
            addr = root + ACTORS + 144*i
            npc = read(addr, 144)
            if i==slot and comparison and plan is None and word(order,20)==3:return
            if i != slot and not melee and not comparison and not focused and before[72:80]==bytes(8):
                if (not npc or npc[72:80]!=target_lock
                        or read(field.ai+176*source[1].slot+136,4)!=U.pack(field.ai+176*q.slot)):
                    return
            if i == slot and plan is not None and order_key(read(root+144*q.owner,144))!=plan:return
            if i == slot and (not npc or npc[:12] != before[:12] or npc[56:76] != before[56:76]
                              or (hint or not melee) and npc[76:80]!=before[76:80]):
                return
            positions.append(actor(field, row, npc, body, i == slot,approach=bool(comparison)))
            if comparison and i==slot and melee:
                if not positions[-1]:return
                if moving_officer(npc,body)!=moving:return
        reach = source[1].reach if moving else attack_range(source)
        if comparison:
            if not all(positions) or read(field.clock,4)!=U.pack(frame):return
            # Discard a decision if a target moved, was recycled or the
            # original opponent is now closer. Re-rank next snapshot.
            if positions[-2]!=comparison.dest:return
            if prior and positions[0]!=comparison.old_pos:return
            if replace_lock and not comparison.redirected and (not comparison.old_pos or
                    contact(field.scene.grid,gates,positions[-1],comparison.old_pos,reach,ranged=ranged)
                    and dist(positions[-1],comparison.old_pos)<=dist(positions[-1],comparison.dest)):
                return
        if contact(field.scene.grid,gates,positions[-1],positions[-2],reach,ranged=ranged):
            return addr + (72 if replace_lock else 76 if hint else 116)
