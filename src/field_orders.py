"""Formation readiness in SM5 battle frames. Never edit the scenario spirit table."""
from dataclasses import dataclass,replace
from collections import Counter
from math import hypot
import json
from balance import is_general,is_officer,soldier_count,troop_type,RANGED
from rest import IDLE_RADIUS
from personality import LABELS,order_trait,STANDARD_ORDER,assault_duration,outdoor_assault
from war_ground import open_line

FPS=60
PREPARE=-1   # Request a stationary hold, never a destination fort.
MIN_ASSAULT_HP=600.  # Thousandths of max HP, exclusive.
WAIT=20*FPS
RAMP=60*FPS   # common denominator for a 20-second or 12-second ramp
# Maximum percent defense and maximum seconds after contact.
LIMITS=((10,20),(13,30),(16,45),(20,60))

def site_limits(scene):
    counts=Counter(scene.cells.get(cell) for cell in scene.grid)
    return {j:LIMITS[1+(counts[j]>25)+(counts[j]>64)] for j in scene.forts}

def native_dispatch(scene,code,owner,team,role):
    # Only the original, audited non-base mission can use its event code.
    # Manual orders still require an enemy fort. No generic 'rush' target.
    if code>=PREPARE:return False
    from assault_events import dispatches,objective
    event=-2-code
    return (any(i==owner and role==r for i,r,_,_ in dispatches(scene).get(event,()))
            and scene.roster[owner][1]==team and objective(scene,event,owner) is None)

def assault_origin(role,team,site,owner):
    # Unknown ownership is never a substitute for friendly control.
    return outdoor_assault(role) if site is None else owner==team

@dataclass
class Guard:
    identity:tuple
    anchor:tuple
    site:int|None
    since:int|None
    earned:int=0
    elapsed:int=0
    progress:int=0
    frozen:float=0.
    last:int|None=None
    end:int=0
    opening:bool=False

    def prime(self,limits):
        """Only for a formation present in the initial battlefield snapshot."""
        self.opening=True
        self.earned=limits[1]*FPS
        self.elapsed=self.earned*100
        self.progress=RAMP

    def remaining_bonus(self,frame):
        if not self.earned or frame>=self.end:return 0.
        return self.frozen*min(self.earned,self.end-frame)/self.earned

    def update(self,frame,pos,reset,hit,limits,store=0,ramp=20):
        high,seconds=limits
        # Group-centre coordinates, never animation offsets. Clear on a
        # march step. During contact, allow only the original in-place
        # fighting tolerance about a fixed anchor, never cumulative drift.
        tolerance=IDLE_RADIUS if hit else .1
        if hypot(pos[0]-self.anchor[0],pos[1]-self.anchor[1])>tolerance:
            self.opening=False
            self.anchor=pos
            self.since=frame
            self.earned=self.end=self.elapsed=self.progress=0
        if reset:
            self.opening=False
            self.anchor=pos
            self.since=None
            self.earned=self.end=self.elapsed=self.progress=0
        elif self.end>frame:
            # Decay from first contact. New attacks or changes in support
            # cannot restart the clock or change its original peak.
            self.last=frame
            return self.remaining_bonus(frame)
        else:
            if self.end:
                self.opening=False
                self.end=self.earned=self.elapsed=self.progress=0
                self.since=None
            if not hit and self.since is None:self.since=frame
            if self.since is not None and self.last is not None:
                # Credit only the interval a support officer actually served.
                delta=max(0,frame-max(self.last,self.since+WAIT))
                self.elapsed=min(seconds*FPS*100,self.elapsed+delta*(100+store))
                self.earned=self.elapsed//100
                self.progress=min(RAMP,self.progress+delta*(60//ramp))
            if hit:
                if self.earned:
                    self.end=frame+self.earned
                    self.frozen=high*self.progress/RAMP
                self.since=None
        self.last=frame
        return high*self.progress/RAMP

@dataclass
class Post:
    identity:tuple
    anchor:tuple
    since:int
    surge_end:int=0
    order:tuple=()
    phase:str=''
    last_ready:int=-1
    prepared_since:int=-1
    interrupted:int=-1
    origin:int|None=None

def guard_key(q):
    # Field soldiers serve the same formation. Native garrisons have no
    # general and patrol separately, so each squad stands on its own.
    return q.owner if q.owner<60 else (q.owner,q.slot)

class Postures:
    def __init__(self):
        self.posts={}
        self.guards={}
        self.opened=False
        self.scene=None
        self.last=None
        self.report={}
        self.defense={}
        self.tower_targets=set()
        self.passing={}
        self.previous={}
        self.base_soldiers={}
        self.stamp=None
        self.requests={}
        self.preparing=set()

    def receive(self,path,token):
        try:
            stat=path.stat()
            stamp=(token,stat.st_ino,stat.st_mtime_ns,stat.st_size)
            if stamp!=self.stamp:
                doc=json.loads(path.read_text('utf8'))
                rows=doc.get('orders',{})
                self.requests={int(i):tuple(v) for i,v in rows.items()
                    if isinstance(v,list) and len(v)==5 and all(type(x)==int for x in v)
                    } if doc.get('token')==token else {}
                self.stamp=stamp
        except FileNotFoundError:
            self.stamp=None
            self.requests={}
        except (OSError,ValueError,TypeError,AttributeError):
            # A writer may be replacing the previous atomic snapshot.
            pass
        return self.requests

    def sample(self,groups,actors):
        # Observe hits without a targeting link (including 射擊台). Do not
        # mistake an actor handoff or a maximum-HP resize for a hit.
        hurt=set()
        now={}
        def track(key,q,hp,epsilon=0.):
            old=self.previous.get(key)
            if old is not None and hp<old-epsilon:hurt.add(guard_key(q))
            now[key]=hp
        for q in groups.values():
            key=(q.team,q.key)
            if is_officer(q):
                if q.observed is not None:track(('a',key,q.actor),q,q.observed,.001)
                elif not q.active&1:track(('r',key),q,q.hp)
            if not q.active and q.capacity and q.reserve>0:
                track(('s',key,q.capacity),q,q.reserve)
            track(('n',key,q.full),q,q.count)
        for slot,q,k,percent in actors:
            track(('m',q.team,q.key,slot,k),q,percent,.001)
        self.previous=now
        return hurt

    def settled_health(self,q,hp):
        # SM5 can regenerate above the rest cap between ticks. Compare
        # the next sample to the actual accepted write, not that transient
        # peak. Preserve other squads, the actor source and real hit flags.
        key=(q.team,q.key)
        source=('a',key,q.actor) if q.active&1 else ('r',key)
        if source in self.previous:self.previous[source]=hp

    def step(self,frame,scene,groups,leaders,gates,ownership,blocked,stunned,shocked,
             requests,actors=(),*,patrols=(),ranged=None,affiliations=None,player=None):
        sides=affiliations or {}
        # P1 can hold a defensive position and receive the same local
        # support. Never add the human to order, assault or AI rosters.
        holders=leaders
        if player is not None and player.slot not in groups and player.owner not in leaders:
            groups={**groups,player.slot:player}
            holders={**leaders,player.owner:player}
        else:player=None
        if (self.last is not None and frame<self.last) or (self.scene is not None and self.scene is not scene):
            self.__init__()
        gap=self.last is not None and frame-self.last>2*FPS
        self.last=frame
        self.defense={}
        self.report={}
        self.passing={}
        self.preparing=set()
        if self.scene is not scene:
            self.scene=scene
            self.limits=site_limits(scene)
            self.guards.clear()
        # Use the same two-second opening window as SM5's spirit setup.
        # Exactly one valid snapshot per battle. An officer arriving later
        # or a slot recycled by the engine cannot claim an opening bonus.
        first_sample=not self.opened and gates is not None and bool(groups)
        if first_sample:self.opened=True
        opening=first_sample and 0<=frame<=2*FPS
        hurt=self.sample(groups,actors)
        engaged=set(hurt)
        combat=set(hurt)
        contacts={}
        self.tower_targets=set()
        # The field has already removed marching supply waves. Sum only the
        # remaining live slots, including split groups of a large formation.
        soldiers=Counter()
        shooters=Counter()
        deputies=Counter()
        self.base_soldiers={j:0 for j in ownership if j in scene.forts}
        for a in groups.values():
            i=a.owner
            if i<60:
                chief=leaders.get(i)
                if chief and chief.team==a.team and a.count:
                    n=soldier_count(a)
                    soldiers[i]+=n
                    # Plain offline formations have no per-member templates.
                    bows=(ranged.get(a.slot,0) if ranged is not None else
                          n if troop_type(a.role) in RANGED else 0)
                    if bows:shooters[i]+=min(n,bows)
                    if (a.sub and is_officer(a) and
                            (a.observed is None or a.observed>0)):deputies[i]+=1
            elif i-60 in self.base_soldiers and ownership[i-60]==a.team and a.count:
                self.base_soldiers[i-60]+=soldier_count(a)
            d=groups.get(a.target)
            if (not d or a.team==d.team or a.owner in blocked or a.owner in stunned
                    or not a.count or not d.count):continue
            # 射擊台 archers fire from elevated platforms, often 5–6 tiles up
            # and beyond normal bow range. Only a live hostile link counts.
            if a.owner>=60 and scene.bases.get(a.owner-60,'').endswith(('射擊台','射擊臺')):
                self.tower_targets.add(d.slot)
            elif hypot(a.x-d.x,a.z-d.z)>a.reach or not open_line(scene,gates,a,d):
                continue
            engaged.update((guard_key(a),guard_key(d)))
            combat.update((a.owner,d.owner))
            contacts.setdefault(a.owner,set()).add(d.slot)
            contacts.setdefault(d.owner,set()).add(a.slot)
        guards={}
        support={}
        from trait_range import post_aid,within
        for i,q in holders.items():
            if (i in blocked or i in stunned or i in shocked or not q.count or q.sub
                    or not is_general(q) or q.observed is not None and q.observed<=0):continue
            rule=order_trait(q.role)
            if not (rule.store or rule.ramp<20 or rule.guards):continue
            site=scene.base_at(q.x,q.z)
            if site is None or ownership.get(site)!=q.team:continue
            side=sides.get(i,q.team)
            if sides.get(60+site,q.team)!=side:continue
            guards_here=[a for a in groups.values() if a.owner==60+site and a.team==q.team
                         and a.count and within(q,a) and scene.base_at(a.x,a.z)==site]
            # Only 陳倉死守 targets the garrison exclusively. 鐵壁 and
            # 臨危築壘 count it once against the same cap as a field army.
            recipients=set()
            if rule.store or rule.ramp<20:
                candidates=[a for a in holders.values() if a.owner!=i and a.owner<60
                            and a.owner not in blocked and a.owner not in stunned and a.owner not in shocked
                            and a.team==q.team and sides.get(a.owner,a.team)==side
                            and scene.base_at(a.x,a.z)==site and is_general(a)]
                recipients=post_aid(q,candidates+guards_here,player=player)
            if rule.guards and guards_here:recipients.add(60+site)
            for owner in recipients:
                store,ramp,guards_pct=support.get((site,owner),(0,20,0))
                support[site,owner]=(max(store,rule.store),min(ramp,rule.ramp),max(guards_pct,rule.guards))
        def defend(q,reset):
            i=q.owner
            key=guard_key(q)
            pos=q.x,q.z
            site=scene.base_at(*pos)
            if ownership.get(site)!=q.team:site=None
            g=self.guards.get(key)
            who=q.team,q.key
            if i>=60:
                # A tower or outer sentry can spawn just beyond the base
                # footprint. Its initial post belongs to its own garrison.
                home=i-60
                if (opening or (g and g.opening and g.identity==who and
                        hypot(q.x-g.anchor[0],q.z-g.anchor[1])<=IDLE_RADIUS)):
                    site=home
                elif site!=home:site=None
            limits=self.limits.get(site,LIMITS[0])
            store,ramp,guards_pct=support.get((site,i),(0,20,0))
            if i>=60 and guards_pct:limits=(limits[0]+guards_pct,limits[1])
            if not g or g.identity!=who or g.site!=site:
                g=Guard(who,pos,site,frame)
            if opening and not reset and (i>=60 or is_officer(q)):g.prime(limits)
            # Never award new time for an unobserved interval. A clock gap
            # alone does not remove the defense held by the same occupant.
            if gap:g.last=frame
            guards[key]=g
            pct=g.update(frame,pos,reset,key in engaged,limits,store,ramp)
            if pct:self.defense[key]=1.+pct/100
            return g,pct,limits
        if player is not None:
            i=player.owner
            defend(player,gates is None or i in blocked or i in stunned or i in shocked)
        for q in groups.values():
            if (60<=q.owner<80 and q.count and ownership.get(q.owner-60)==q.team):
                defend(q,gates is None or q.owner in stunned or q.owner in shocked or q.owner in blocked)
        active={}
        surge=set()
        for i,q in leaders.items():
            if i>=60 or not q.count or not q.leader:continue
            side=sides.get(i,q.team)
            who=side,q.key
            pos=q.x,q.z
            p=self.posts.get(i)
            if not p or p.identity!=who:
                p=Post(who,pos,frame)
            active[i]=p
            moved=hypot(q.x-p.anchor[0],q.z-p.anchor[1])>IDLE_RADIUS
            if moved:p.anchor=pos
            reset=gap or gates is None or i in blocked or i in stunned or i in shocked
            busy=i in combat
            general=is_general(q)
            rule=order_trait(q.role) if general else STANDARD_ORDER
            prep=rule.prepare*FPS
            duration=assault_duration(q.role) if general else 0
            site=scene.base_at(*pos)
            origin_ok=general and assault_origin(q.role,side,site,sides.get(60+site,ownership.get(site)) if site is not None else None)
            # The displayed actor has its own HP while rendered. Exclude
            # floating point noise at exactly 60% of its scaled maximum.
            hp=q.observed if q.active&1 else q.hp
            healthy=general and hp is not None and MIN_ASSAULT_HP+.0001<hp<=1000.0001
            eligible=healthy and origin_ok and not reset and not busy and frame>=p.surge_end
            # Validate the order against the last actual preparation sample.
            # On the next sample the native march can already be moving.
            order=requests.get(i)
            if not order:
                p.order=()
                p.phase=''
                p.prepared_since=p.last_ready=-1
            elif order!=p.order:
                team,role,base,at,since=order
                valid=(healthy and (team,role)==(side,q.role) and
                       0<=frame-at<=2*FPS and at>=p.surge_end and not reset)
                if base==PREPARE:
                    p.phase='prepare' if valid and eligible else 'cancel'
                    p.anchor=pos
                    p.origin=site
                    p.since=frame
                    p.prepared_since=p.last_ready=p.interrupted=-1
                else:
                    goal_ok=(base in scene.forts and ownership.get(base)==1-q.team
                             or native_dispatch(scene,base,i,team,role))
                    valid=(valid and p.phase=='prepare' and goal_ok
                           and assault_origin(q.role,side,p.origin,sides.get(60+p.origin,ownership.get(p.origin)) if p.origin is not None else None)
                           and at-since>=prep
                           and p.prepared_since==since and -6<=at-p.last_ready<=FPS
                           and (p.interrupted<0 or at<=p.interrupted))
                    p.phase='march' if valid else 'cancel'
                    # Count from issue, even if the first field sample is
                    # delayed. Neither contact nor a new target renews this.
                    if valid:p.surge_end=at+duration*FPS
                p.order=order
            if p.phase=='prepare' and (not eligible or site!=p.origin):
                p.phase='cancel'
            # A successful surprise also breaks a charge when an immunity
            # prevented the stun. The timer can outlive the march order
            # (contact, redirection or a change of target), so clear it
            # independently of the phase. Never restore it after recovery.
            if i in stunned or i in shocked:
                p.surge_end=0
                if p.phase in ('march','engage','hold'):p.phase='cancel'
            encounter=''
            if p.phase in ('march','engage'):
                target=p.order[2]
                if i in blocked or ownership.get(target)==q.team:
                    p.phase='cancel'
                elif gates is not None and (target in ownership or target<PREPARE):
                    # Damage, tower fire and attack links still interrupt
                    # preparation/guard. They cannot establish an encounter
                    # by themselves once an assault is on the road.
                    site=scene.base_at(*pos)
                    at_base=ownership.get(site)==1-q.team
                    foes=[d for d in groups.values() if d.team==1-q.team and
                          d.count and d.owner not in blocked]
                    nearby=[d for d in foes if hypot(q.x-d.x,q.z-d.z)<=1000
                            and open_line(scene,gates,q,d)]
                    regular=[d for d in nearby if d.owner not in patrols]
                    links=contacts.get(i,())
                    fought=[d for d in foes if d.slot in links and d.owner not in patrols]
                    if at_base or regular:
                        encounter='據點' if at_base or any(d.owner>=60 for d in regular) else '部隊'
                        p.phase='engage'
                    if p.phase=='engage':
                        if fought:p.phase='hold'
                        elif not encounter:p.phase='cancel'
                    elif nearby or links:
                        # Only patrols are close. Ignore native distractions
                        # from them or distant fire until a real interception.
                        self.passing[i]=q.role
            if p.surge_end>frame and general and i not in blocked:
                surge.add(i)
            if p.phase!='prepare' or moved:
                p.since=frame
                if p.interrupted<0:p.interrupted=frame
            prepared=p.phase=='prepare' and frame-p.since>=prep
            if p.phase=='prepare' and not prepared:self.preparing.add(i)
            if prepared:
                p.interrupted=-1
                p.last_ready=frame
                p.prepared_since=p.since

            g,pct,limits=defend(q,gates is None or i in blocked or i in stunned or i in shocked)
            self.report[i]=dict(team=q.team,command_side=side,role=q.role,slot=q.slot,since=p.since,soldiers=soldiers[i],
                ranged=shooters[i],deputies=deputies[i],script_power=q.script_power,
                officer_hp=round(hp) if hp is not None and is_officer(q) else None,
                eligible=eligible and frame>=p.surge_end,healthy=healthy,general=general,origin_ok=origin_ok,
                ready=prepared,prepare=prep,surge=duration,point=pos,guard=g.earned if not g.end else 0,guard_end=g.end,
                guard_since=g.since,guard_pct=round(pct,2),limits=limits,site=g.site,
                support=support.get((g.site,i)),
                surge_end=p.surge_end,phase=p.phase,order=p.order,combat=busy,encounter=encounter,
                surge_active=i in surge,spirit=q.spirit+int(i in surge and not q.assault))
            if general and '莽撞' in LABELS.get(q.role,()):
                # Include actual incoming and outgoing squad links. Merely
                # being within sight, taking attrition or tower fire is not
                # engagement with a second field formation.
                self.report[i]['opponents']=sorted({groups[j].owner for j in contacts.get(i,())
                                                   if groups[j].owner<60})
        self.guards=guards
        self.posts=active
        # The field takes a fresh native snapshot each tick. A temporary
        # level applies to every squad in this formation and expires once.
        if surge:
            for slot,q in groups.items():
                if q.owner in surge and q.team==leaders[q.owner].team and not q.assault:
                    groups[slot]=replace(q,spirit=q.spirit+1,assault=True)
                    if not q.sub:leaders[q.owner]=groups[slot]
        return surge
