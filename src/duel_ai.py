"""On-foot combat at native decision boundaries.

SM5 owns targeting, motion, guard facing, evade direction, hit detection and
damage. Submit an existing selector or retain a light selector through
its next decision. Never simulate controller input or write animation data.
"""
import actor_layout as slots_tc
from collections import Counter, defaultdict
from typing import NamedTuple
from math import cos, sin, pi, dist
from balance import ratings, troop_type, is_officer
from unit_matchups import MOUNTS
from contact_idle import actor, contact, officer_row, ignoring_combat, word, MOTION, ACTORS
from contact_idle import discord_pair, player_seats_clear, wall_body, wall_duty
from contact_idle import OFFICER_RANGE, startup_contact, approaching, chain_motion, MAX_GAP
from combat_horses import U
from duel_rules import LIGHT, HEAVY, ROLL, GUARD, NAMES, choose, draw, style
from siege import machine_detail
from stratagems import followers
from vision import gate_limit

# Actor states and motion ids are separate. Single-strike selector 49 leaves
# the combo branch to the officer. A failed request cannot create a hit.
STRIKE=49
ACTIONS={**NAMES,STRIKE:'soldier'}
NONE=0xffffffff
RAYS=tuple((.65*cos(i*pi/8),.65*sin(i*pi/8)) for i in range(16))

def threat(motion):
    if 339<=motion<=348 or motion in (419,423,424,389):return 2
    return int(320<=motion<=338 or motion in (349,350,352,354,377,378,381,382,385,386,387))

def observed(action,motion):
    if action==GUARD:return motion in (11,12)
    if action==ROLL:return motion in (360,361)
    return threat(motion)==(2 if action==HEAVY else 1) and motion!=389

def roll_space(grid,gates,pos):
    # Native direction is random. Stay inside one walkable region for every
    # possible landing and reject edge tiles, walls and closed gates.
    x,z=pos[0]/1000.,pos[2]/1000.
    if not grid or gates is None or not (.65<=x<95.35 and .65<=z<95.35):return False
    node=grid[96*int(z)+int(x)]
    if not 0<node<128:return False
    for a,b in RAYS:
        u,v=x+a,z+b
        if (grid[96*int(v)+int(u)]!=node or grid[96*int(z+b/2)+int(x+a/2)]!=node
                or gate_limit(grid,gates,(x,z),(u,v))!=1.):return False
    return True

def ready(n,body,now,*,advance=False):
    if not n or len(n)!=144 or not body or len(body)!=728:return False
    move=MOTION.unpack_from(body,0x58)[0]
    # 50/51 can be a pending attack while the body still shows a run.
    if move==5 and advance:
        if word(n,64) not in (8,28,43,45,46,48,122,123) or not approaching(n,body):return False
    elif move or word(n,64) not in (45,46,123):return False
    return (word(n,68)==145 and n[140]<=3
        and word(n,128) in (3,7,0x203,0x207) and not any(n[32:40])
        and word(n,88)==word(n,108)==NONE and not word(n,112)
        and 2<=word(n,116)<=24 and 0<=now-word(n,104)<=85-word(n,116)
        and word(n,72) and word(n,76) in (0,word(n,72))
        and not word(body,0x98)&128
        and not word(body,0xe8)&0x880020 and not word(body,0x26c))

def free(field,cmd,q,*,discord=False):
    focus=getattr(cmd,'focus',None)
    control=getattr(cmd,'controls',{}).get(q.owner)
    affected=discord and control and control.get('kind')=='離間'
    return (q.team in (0,1) and q.owner not in cmd.withdrawing
        and q.owner not in getattr(cmd,'retreat_preparing',())
        and (affected or q.owner not in getattr(cmd,'no_attack',())) and not cmd.locked(q)
        and (discord or q.slot not in getattr(cmd,'discord_targets',{}))
        and q.owner not in getattr(focus,'missions',())
        and q.owner not in getattr(getattr(cmd,'tactics',None),'inactive',())
        and (not control or affected or control.get('kind')=='止步')
        and not ignoring_combat(field,q.owner,True))

def physical(field,cmd):
    view=getattr(field,'combat_observer',None) or getattr(field,'target_priority',None)
    read=getattr(view,'combat_target',None)
    if not read or not getattr(cmd,'player_officer',None):return
    p=read()
    if p and p.pair[1]==cmd.player_officer.slot and cmd.player_valid():return p

def hero_contacts(field,cmd,rows,ab,gates):
    """Only verified, in-reach personal locks can start a P1 skill clock."""
    if gates is None or not getattr(cmd,'player_officer',None):return set()
    options=[r for r in rows if r[1].team==1 and officer_row(r)]
    if not options:return set()
    p=physical(field,cmd)
    if not p:return set()
    pool=field.ai-0x2d00+ACTORS
    out=set()
    for row in options:
        i,q=row[:2]
        if not free(field,cmd,q):continue
        n=field.g.read(pool+144*i,144)
        if (not n or len(n)!=144 or word(n,128)&3!=3 or word(n,72)!=pool
                or word(n,76) not in (0,pool)):continue
        pos=actor(field,row,n,ab[728*i:728*i+728],False)
        wall=wall_duty(cmd,q)
        if (contact(field.scene.grid,gates,pos,p.position,min(400,q.reach))
                and wall_body(field,wall,q,pos) and wall_body(field,wall,cmd.player_officer,p.position)):
            out.add(q.slot)
    return out

def stamp(row):
    return row[0],row[3]

def officer_ready(field,cmd,q,*,discord=False):
    return (free(field,cmd,q,discord=discord) and q.slot not in field.skills.shield
        and q.slot not in field.combat.braced and not field.skills.report.get(q.slot,{}).get('phase'))

def focus_allows(field,cmd,q,enemy):
    """A personal lock can lag behind a new 長驅 or guard order."""
    owner=getattr(getattr(cmd,'focus',None),'units',{}).get(q.slot)
    if owner is None:return True
    actual=getattr(enemy,'owner',None)
    return actual is not None and (actual==owner or
        actual not in getattr(cmd,'guard_orders',{}) and followers(field.scene).get(actual)==owner)

class Followup(NamedTuple):
    target: tuple
    frame: int
    switched: bool
    same_light: bool


def light_window(n,body,now):
    """Retain TC selector 50 for one more check in each of the first two swings.

    On a successful opening, TC sets 0x800 (finished) with 0x200 (facing).
    Without finished, the next 12/24-frame decision can reuse light. SM5
    checks its own reach, angle and target and sets finished again. A queued
    move, another selector or a failed opener must never be retried here.
    """
    motion=chain_motion(n,body)
    if (motion not in (320,321) or word(n,64)!=LIGHT or word(n,128) not in (0xa03,0xa07)
            or word(n,76) not in (0,word(n,72)) or word(body,0x98) or word(body,0x9c)
            or MOTION.unpack_from(body,0x178)[0]!=0xffff or MOTION.unpack_from(body,0x17c)[0]!=0xffff):
        return 0
    delay,age=word(n,116),now-word(n,104)
    return motion if 2<=delay<=8 and 0<=age<=120-delay else 0


def between_swings(n,body):
    """The motion may finish before the selector returns to a free state."""
    return (MOTION.unpack_from(body,0x58)[0] in (0,5) and word(n,64) in (45,46,48,49,50,51,122,123)
        and word(n,68)==145 and word(n,88)==word(n,108)==NONE and not word(n,112)
        and not any(n[32:40]) and not word(body,0x98)&128 and not word(body,0xe8)&0x880020
        and not word(body,0x26c))

def rally_window(ranks,leader,pos,affiliations,cool,grid,gates,limit):
    """Pick one close group already attacking the same opponent.

    A chief may direct a nearby fight without switching his own target.
    Prefer his own soldiers, then larger and closer groups. Neither the
    target pointer nor the engine decision countdown may be rewritten.
    """
    side=affiliations.get(leader.owner,leader.team)
    best=None
    for dest,members in ranks.items():
        if len(members)<2 or ('front',dest) in cool:continue
        eligible=[]
        for unit in members:
            q=unit[0][1]
            if (q.team!=leader.team or side!=affiliations.get(q.owner,q.team)
                    or ('soldier',stamp(unit[0])) in cool):continue
            if not contact(grid,gates,pos,unit[2],800):continue
            eligible.append((q.owner!=leader.owner,dist(unit[2],pos),unit[0][0],word(unit[1],116),unit))
        if len(eligible)<2:continue
        eligible.sort()
        for start in sorted({v[3] for v in eligible}):
            group=[v for v in eligible if start<=v[3]<=start+5][:limit]
            if len(group)<2:continue
            rank=(-sum(not v[0] for v in group),-len(group),sum(v[1] for v in group),dest[0])
            if best is None or rank<best[0]:
                best=rank,dest,[v[4] for v in group]
    return best

class LocalCombat:
    def __init__(self):
        self.last=-1
        self.cool={}
        self.pending=None
        self.watch={}
        self.stats=Counter()
        self.sides=(Counter(),Counter())
        self.waves={}
        self.followups={}
        self.links={}

    def report(self):
        return dict(total=dict(self.stats),teams=[dict(x) for x in self.sides])

    def count(self,team,key):
        self.stats[key]+=1
        self.sides[team][key]+=1

    def check(self,frame,live,ab):
        for i,(key,side,motion,until) in tuple(self.links.items()):
            row=live.get(i)
            if row and stamp(row)==key and frame<=until:
                actual=MOTION.unpack_from(ab,728*i+0x58)[0]
                if actual==motion:continue
                if actual==motion+1:self.count(side,'light_link_motion')
            del self.links[i]
        for i,(key,side,action,expires,wave) in tuple(self.watch.items()):
            r=live.get(i)
            if not r or stamp(r)!=key or frame>expires:
                del self.watch[i]
                continue
            motion=MOTION.unpack_from(ab,728*i+0x58)[0]
            if observed(action,motion):
                self.count(side,ACTIONS[action]+'_motion')
                if wave is not None:
                    first,number=self.waves.get(wave,(frame,0))
                    if frame-first<=18:
                        if number==1:self.count(side,'coordinated_motion')
                        self.waves[wave]=first,number+1
                del self.watch[i]
        self.waves={k:v for k,v in self.waves.items() if frame-v[0]<=60}

    def step(self,field,frame,groups,cmd,rows,actors,ab,gates):
        if frame<self.last:self.__init__()
        if (frame==self.last or gates is None or not ab or len(ab)!=728*slots_tc.COUNT
                or not actors or len(actors)!=144*slots_tc.COUNT or not field.scene.grid):return
        self.last=frame
        self.gates_read=False
        # Field collected the models before it resolved actual body HP. Use
        # the current record for wounded reactions and leave reused slots out.
        live={}
        for r in rows:
            q=groups.get(r[1].slot)
            if q and q.key==r[1].key and q.team==r[1].team:
                live[r[0]]=(r[0],q,*r[2:])
        self.check(frame,live,ab)
        self.cool={k:v for k,v in self.cool.items() if v>frame}
        previous,self.followups=self.followups,{}
        handoffs=getattr(getattr(field,'contact_idle',None),'handoffs',{})
        root=field.ai-0x2d00
        clock=field.g.read(root+0x30c24,4)
        if not clock or len(clock)!=4 or not word(clock,0):return
        now=word(clock,0)
        pool=root+ACTORS
        p=player_body=None
        tested=False
        grid=field.scene.grid
        opposed=getattr(getattr(cmd,'tactics',None),'opposed',None)
        contacts=[];leaders=[];ranks=defaultdict(list)
        for i,row in live.items():
            q=row[1]
            officer=officer_row(row)
            # Named deputies are officers. Never count the man leading a
            # formation, a machine crew, a mounted man or an archer as a footman.
            model=troop_type(row[3][2])
            if not officer and (not 350<=model<=357 or model in MOUNTS
                    or not row[2] and is_officer(q) or q.kind in (21,22,23,24)):continue
            n=actors[i*144:i*144+144]
            # ContactIdle already validated and wrote the links this frame.
            switch=handoffs.get(i) if officer else None
            if switch and switch[:2]==(row[3],frame):n=switch[2]
            else:switch=None
            if (officer and not q.sub and ('rally',stamp(row)) not in self.cool
                    and q.owner not in getattr(cmd,'controls',{}) and officer_ready(field,cmd,q)
                    and word(n,128) in (1,5,0x201,0x205,3,7,0x203,0x207)
                    and word(n,88)==word(n,108)==NONE and not word(n,112)):
                body=ab[i*728:i*728+728]
                motion=MOTION.unpack_from(body,0x58)[0]
                if not word(body,0xe8)&0x880020 and (motion in (0,5,11,12) or threat(motion)):
                    origin=actor(field,row,n,body,False)
                    if origin:leaders.append((row,origin))
            lock=word(n,72)
            hint_only=not lock and officer and (switch or stamp(row) in previous)
            if hint_only:
                # A cleared lock can receive a suggestion during a swing.
                # Wait for the game to adopt it before making any request.
                if word(n,128) not in (1,5,0x201,0x205) or not word(n,76):continue
                lock=word(n,76)
            elif not lock or (word(n,128) not in (3,7,0x203,0x207)
                    and not (officer and word(n,128) in (0xa03,0xa07) and word(n,64) in (LIGHT,52))):continue
            j,rem=divmod(lock-pool,144)
            if rem or j==i or (j and j not in live):continue
            target=live.get(j)
            discord=bool(j and discord_pair(field,cmd,q,target[1],frame))
            if not officer_ready(field,cmd,q,discord=discord):continue
            if officer and not discord and not focus_allows(field,cmd,q,
                    target[1] if j else getattr(cmd,'player_officer',None)):continue
            body=ab[i*728:i*728+728]
            pos=actor(field,row,n,body,False)
            if not pos:continue
            if j:
                dst=target[1]
                if (dst.team not in (0,1) or q.team==dst.team and not (discord or opposed and opposed(q,dst))
                        or dst.owner in getattr(cmd,'concealed',())
                        or dst.owner in cmd.withdrawing or dst.slot in field.skills.shield):continue
                bb=ab[728*j:728*j+728]
                point=actor(field,target,actors[144*j:144*j+144],bb,False)
                target_key=stamp(target)
            else:
                if q.team!=1:continue
                if not tested:
                    p=physical(field,cmd);tested=True
                    player_body=field.g.read(field.a-slots_tc.GAP,0x150) if p else None
                bb=player_body
                if not p or not bb or len(bb)!=0x150 or bb[4:8]+bb[12:16]!=p.stamp:continue
                point=p.position;target_key=(0,p.pair,p.stamp)
            if officer:
                if not startup_contact(grid,gates,pos,point,q.reach):continue
            elif not contact(grid,gates,pos,point,min(OFFICER_RANGE,q.reach)):continue
            wall=wall_duty(cmd,q)
            if wall and (not wall_body(field,wall,q,pos)
                    or not wall_body(field,wall,target[1] if j else cmd.player_officer,point)):continue
            key=stamp(row)
            move=MOTION.unpack_from(bb,0x58)[0]
            if move==420:continue
            item=(row,n,pos,target,p if j==0 else None,target_key,move)
            if officer:
                # SM5 may change targets itself on the last animation frame.
                # Keep a real handoff separate from a close, same-target
                # light chain. A recycled slot never inherits either.
                old=previous.get(key)
                recent=old and 0<frame-old.frame<=MAX_GAP
                resume=bool(recent and (old.target[0]!=target_key[0] or old.target==target_key and old.switched))
                close=dist(pos,point)<=OFFICER_RANGE
                same=bool(recent and old.target==target_key and old.same_light and close
                          and ('light_retry',key) not in self.cool)
                swing=chain_motion(n,body)
                if swing:
                    # At normal detail, keep the engine in its native light
                    # branch. A link belongs to the swing, not its victim.
                    token=('link',key,word(n,104),swing)
                    heavy=threat(move)==2 and (not j or word(actors,144*j+72)==pool+144*i)
                    if (close and not heavy and not hint_only and token not in self.cool
                            and light_window(n,body,now) and self.link(field,cmd,frame,item,swing)):
                        self.cool[token]=frame+121
                        self.links[i]=(key,q.team,swing,frame+38)
                        self.count(q.team,'light_link_requests')
                    # Some free selectors return to idle immediately after
                    # the first light. Allow one retry on that path only.
                    retry=(swing==320 and close and word(n,64) in (45,46,122,123)
                           and not hint_only and not resume and not switch)
                    if not hint_only or switch:
                        self.followups[key]=Followup(target_key,frame,resume or bool(switch and switch[3]),retry)
                    elif resume:self.followups[key]=Followup(target_key,old.frame,True,False)
                    continue
                if (resume or same) and (hint_only or not ready(n,body,now,advance=True)):
                    if between_swings(n,body):self.followups[key]=Followup(target_key,old.frame,resume,same)
                    continue
                if hint_only:continue
                closing=MOTION.unpack_from(body,0x58)[0]==5 or not close
                contacts.append((item,bool(switch),resume,same,closing))
            elif not discord and ('soldier',key) not in self.cool and ready(n,body,now):
                ranks[target_key].append(item)
        # All armies may make local decisions. A given victim receives
        # at most one coordinated wave per three seconds across leaders.
        for item,changed,resume,same,closing in contacts:
            row,n,pos,target,player,dest,move=item
            i,q=row[:2]
            key=stamp(row)
            stats=style(*ratings(q.role))
            j=dest[0]
            body=ab[i*728:i*728+728]
            if (resume or same or ('act',key) not in self.cool) and ready(n,body,now,advance=True):
                danger=threat(move)
                if j and word(actors,144*j+72)!=pool+144*i:danger=0
                rooted=q.owner in getattr(cmd,'rooted',())
                action=choose(stats,danger,move in (11,12),q.observed is not None and q.observed<=350,
                    danger and roll_space(grid,gates,pos),rooted,draw(frame,i,j,1),draw(frame,i,j,2))
                # Do not extend defensive reactions to wind-up distance.
                if closing and action in (GUARD,ROLL):continue
                if not danger and (resume or same or (closing or changed) and not action):action=LIGHT
                # An unthreatened defender with an actual wall lock should
                # not yield this free decision back to an idle post.
                if not action and not danger and wall_duty(cmd,q):action=LIGHT
                self.count(q.team,'opportunities')
                self.cool['act',key]=frame+18
                if action and self.request(field,cmd,frame,item,action,turn=changed or resume):
                    if same and action==LIGHT:
                        self.cool['light_retry',key]=frame+60
                        self.count(q.team,'same_target_retries')
                    if resume and action in (LIGHT,HEAVY):self.count(q.team,'combo_followups')
                    if closing:self.count(q.team,'approach_requests')
                    self.cool['act',key]=frame+(72 if action==ROLL else 42 if action==GUARD else 30)
        if not any(len(units)>=2 for units in ranks.values()):return
        side=getattr(cmd,'affiliations',None) or {}
        for row,pos in sorted(leaders,key=lambda pair:(-ratings(pair[0][1].role)[0],pair[0][0])):
            i,q=row[:2]
            key=stamp(row)
            stats=style(*ratings(q.role))
            wall=wall_duty(cmd,q)
            if wall and not wall_body(field,wall,q,pos):continue
            eligible=ranks
            if wall:
                eligible={k:[m for m in members if wall_duty(cmd,m[0][1])==wall]
                          for k,members in ranks.items()}
            option=rally_window(eligible,q,pos,side,self.cool,grid,gates,stats.squad)
            if not option:continue
            _,dest,window=option
            j=dest[0]
            if (field.g.read(field.clock,4)!=U.pack(frame) or not field.actor_ok(i,q,row[3])
                    or not field.officer_ok(q)):continue
            self.cool['rally',key]=frame+120
            self.cool['front',dest]=frame+120
            self.count(q.team,'rally_checks')
            if draw(frame,i,j,3)>=stats.rally:continue
            wave=frame,i,j
            launched=0
            for unit in window:
                if self.request(field,cmd,frame,unit,STRIKE,wave):
                    launched+=1
                    self.cool['soldier',stamp(unit[0])]=frame+180
            if launched>=2:
                self.count(q.team,'rally_requests')
                self.cool['front',dest]=frame+180

    def link(self,field,cmd,frame,item,swing):
        row,n=item[:2]
        self.pending=(frame,cmd,item,LIGHT,wall_duty(cmd,row[1]),False,swing)
        try:
            # Only the completion bit in the selector flags changes. Let
            # the game set it again, even if its own reach check fails.
            return field.write('combat_link',row[0],n[129:130],b'\x02')
        finally:self.pending=None

    def request(self,field,cmd,frame,item,action,wave=None,*,turn=False):
        row,n=item[:2];i,q=row[:2]
        turn=turn and action in (LIGHT,HEAVY) and word(n,116)>2
        self.pending=(frame,cmd,item,action,wall_duty(cmd,q),turn,0)
        try:
            ok=field.write('combat_choice',i,n[64:68],U.pack(action))
            # Wake native facing for this new lock only. Never write yaw,
            # position or the animation clock, including during a swing.
            if ok and turn and field.write('combat_turn',i,n[116:120],U.pack(1)):
                self.count(q.team,'turn_requests')
        finally:self.pending=None
        if ok:
            self.watch[i]=stamp(row),q.team,action,frame+36,wave
            self.count(q.team,ACTIONS[action]+'_requests')
        return ok

    def address(self,field,i,old,new,*,turn=False,link=False):
        if not self.pending or not 1<=i<slots_tc.COUNT:return
        frame,cmd,item,action,wall,allow_turn,swing=self.pending
        if link!=bool(swing):return
        row,snapshot,_,target,player,_,_=item
        q=row[1];read=field.g.read;root=field.ai-0x2d00;pool=root+ACTORS
        if wall!=wall_duty(cmd,q):return
        if wall and not player_seats_clear(read,cmd,*(v[1] for v in (row,target) if v)):return
        discord=False
        if target and q.team==target[1].team:
            discord=discord_pair(field,cmd,q,target[1],frame)
            if discord:
                if action==STRIKE or not player_seats_clear(read,cmd,q,target[1]):return
            else:
                opposed=getattr(getattr(cmd,'tactics',None),'opposed',None)
                if not opposed or not opposed(q,target[1]):return
        if link:
            if turn or action!=LIGHT or old!=b'\x0a' or new!=b'\x02':return
        elif turn:
            if not allow_turn or old!=snapshot[116:120] or new!=U.pack(1):return
        elif old!=snapshot[64:68] or new!=U.pack(action):return
        if (row[0]!=i or action not in ACTIONS
                or (action==STRIKE)==officer_row(row) or not field.good()
                or read(0x75d498,4)!=U.pack(root) or read(field.clock,4)!=U.pack(frame)
                or not field.actor_ok(i,q,row[3]) or not officer_ready(field,cmd,q,discord=discord)):return
        if action==STRIKE:
            info=read(field.p+0x5020+616*q.slot+36,12)
            if not info or len(info)!=12 or machine_detail(word(info,0),word(info,8)):return
        elif not field.officer_ok(q) or not discord and not focus_allows(field,cmd,q,
                target[1] if target else getattr(cmd,'player_officer',None)):return
        # Reject a despawn or allegiance change that has reached the
        # formation records before the renderer has retired the old actor.
        for current in (row,target):
            if current is None:continue
            unit=current[1]
            formation=read(field.p+0x2b8+248*unit.owner+32,40)
            group=read(field.p+0x5020+616*unit.slot+24,57)
            if (not formation or len(formation)!=40 or word(formation,0)!=unit.owner
                    or word(formation,8)!=current[3][5] or formation[36]&7
                    or not group or len(group)!=57 or word(group,0)!=unit.slot
                    or word(group,44)!=unit.owner or group[56]&7):return
            if wall and word(group,48)!=unit.node:return
        if target is None:
            if not player or physical(field,cmd)!=player:return
            point=player.position
            j=0
        else:
            j=target[0]
            if not field.actor_ok(j,target[1],target[3]):return
            point=actor(field,target,read(pool+144*j,144),read(field.a+728*j,728),False)
        addr=pool+144*i
        n=read(addr,144);body=read(field.a+728*i,728)
        clock=read(root+0x30c24,4)
        if turn:
            if n!=snapshot[:64]+U.pack(action)+snapshot[68:]:return
            n=snapshot
        attack=action in (LIGHT,HEAVY)
        if not clock or len(clock)!=4:return
        if link:
            if n!=snapshot or light_window(n,body,word(clock,0))!=swing:return
        elif not ready(n,body,word(clock,0),advance=attack):return
        if (n[56:80]!=snapshot[56:80] or n[104:108]!=snapshot[104:108]
                or word(n,72)!=pool+144*j or word(n,128)!=word(snapshot,128)):return
        pos=actor(field,row,n,body,False)
        if not self.gates_read:
            self.gates=read_current_gates(field)
            self.gates_read=True
        gates=self.gates
        if attack and not link:
            if not startup_contact(field.scene.grid,gates,pos,point,q.reach):return
        elif not contact(field.scene.grid,gates,pos,point,min(OFFICER_RANGE,q.reach)):return
        if wall and (not wall_body(field,wall,q,pos)
                or not wall_body(field,wall,target[1] if target else cmd.player_officer,point)):return
        if action==ROLL and not roll_space(field.scene.grid,gates,pos):return
        if read(field.clock,4)==U.pack(frame) and read(addr+72,4)==U.pack(pool+144*j):
            return addr+(129 if link else 116 if turn else 64)

def read_current_gates(field):
    from vision import read_gates
    from retreat_route import siege_gates
    return siege_gates(field.scene,field.g.read,field.p,read_gates(field.scene,field.g.read,field.p))
