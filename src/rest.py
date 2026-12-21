"""Battle-local recovery. Internal HP and allowances are thousandths of maximum."""
from dataclasses import dataclass
from math import hypot, floor, isfinite
from balance import is_general, is_officer, ratings
from personality import LABELS, profile
from skills import surrounded

CEILING=1000.
HEAL_CAP=800.          # Standard current HP cap. Never lower pre-existing HP.
WANGZUO_CAP=HEAL_CAP+150.  # 王佐 raises the ceiling, not the recovery budget.
NORMAL_ALLOWANCE=800.  # Cumulative gains per officer. Further rest heals slowly.
FPS=60
WAIT=5*FPS
FIELD_RATE=5
BASE_MULTIPLIER=3
# Credit in 1/200 of a field HP unit keeps slow progress exact in both views.
CREDIT_SCALE=200
RELIEF_LIMIT=100.
LONGDAN_LIMIT=150.
LONGDAN_HP=400.
LONGDAN_RATE=2.       # 0.2% of maximum HP per second, including during combat.
# Formation centres drift slightly as soldiers arrange themselves in idle positions.
IDLE_RADIUS=350
EPS=.0002

def allowance_left(limit,spent,visible):
    left=max(0.,limit-spent)
    # Actor HP uses single-precision floats. A distant officer can only
    # receive whole thousandths, so a fractional remainder must not stall rest.
    if left<.01:return 0.
    return left if visible else floor(left+EPS)

def normal_left(spent,visible):
    return allowance_left(NORMAL_ALLOWANCE,spent,visible)

def rest_rates(q,cmd):
    tactics=cmd.tactics
    friendly=tactics is not None and q.slot in tactics.station
    multiplier=BASE_MULTIPLIER if friendly else 1
    bonus=tactics.rest_bonus(q) if tactics is not None else 0
    # Named subordinates use their own INT. Anonymous deputies share their
    # commander's INT (or 50 when independent), never their healing budget.
    intel=ratings(q.role)[2] if is_general(q) else cmd.bonuses[q.slot][1]
    if not is_general(q) and q.owner in getattr(getattr(tactics,'gold',None),'borrowed',{}):
        if chief:=cmd.officers.get(q.owner):intel=ratings(chief.role)[2]
    slow=(40+max(0,min(intel,100)))*multiplier
    if tactics is not None:
        slow=round(slow*(100+tactics.reaction(q,'supply')-tactics.reaction(q,'strain'))/100)
        slow+=20*tactics.reaction(q,'reserve')
    return friendly,FIELD_RATE*multiplier+bonus,slow

def contacts(groups,concealed=()):
    engaged=set()
    for a in groups.values():
        b=groups.get(a.target)
        if (b and a.count and b.count and a.team!=b.team and a.owner not in concealed
                and b.owner not in concealed and abs(a.y-b.y)<=1400 and hypot(a.x-b.x,a.z-b.z)<=a.reach):
            engaged.update((a.slot,b.slot))
    return engaged

def identity(q,chief):
    # Each named role is unique within a scenario. Follow it through promotion,
    # reassignment, ambush, and transfers between rendered and simulated combat.
    if is_general(q):return 'G/%d'%q.role
    # Anonymous deputies repeat the same model in different units.
    return 'D/%d/%d/%d/%d/%d'%(q.team,q.owner,chief,q.sub,q.role)

@dataclass
class Tracking:
    hp:float
    frame:int
    source:tuple
    anchor:tuple
    since:int
    last_tick:int
    native:float=0.
    credit:int=0
    surrounded_since:int|None=None
    longdan_since:int|None=None

class Recovery:
    def __init__(self,used=None):
        self.used={}
        self.relief={}
        self.restore(used or {})
        self.track={}
        self.report={}
        self.chiefs={}
        self.wangzuo=set()
        self.ministry={}
    def battlefield_aid(self,frame,groups,cmd,fighting,inactive,withdrawing):
        """黃天 pulses on the healer's combat clock, never a target's arrival."""
        from trait_range import within,distance
        pulses={}
        clocks={}
        def available(q):
            return (is_general(q) and q.count and q.owner not in inactive and q.owner not in withdrawing
                    and q.owner not in getattr(cmd,'preparing',()) and not cmd.locked(q)
                    and ((q.observed is not None and 0<q.observed<=CEILING)
                         if q.active&1 else q.actor==150))
        for source in groups.values():
            if ('黃天' not in LABELS.get(source.role,()) or source.slot not in fighting
                    or not available(source)):continue
            key=(source.team,source.owner,source.role)
            start,last=self.ministry.get(key,(frame,frame))
            if not 0<=frame-last<=2*FPS:start=frame
            if frame-start>=10*FPS:
                start+=10*FPS
                eligible=[]
                for a in groups.values():
                    if a.team!=source.team or not available(a) or not within(source,a):continue
                    current=a.observed if a.active&1 else a.hp
                    used=self.used.get(identity(a,self.chiefs.get(a.owner,-1)),0.)
                    if current<self.heal_cap(a) and normal_left(used,bool(a.active&1))>EPS:
                        eligible.append((current,distance(source,a),a.slot))
                if eligible:pulses[min(eligible)[2]]=20.
            clocks[key]=start,frame
        self.ministry=clocks
        return pulses
    def heal_cap(self,q):
        return WANGZUO_CAP if (q.team,q.key) in self.wangzuo else HEAL_CAP
    def restore(self,amounts):
        for key,value in amounts.items():
            if isinstance(value,(int,float)) and isfinite(value) and value>=0:
                self.used[key]=max(self.used.get(key,0.),value)
    def step(self,frame,groups,cmd,damaged,write):
        fighting=contacts(groups)
        self.report={}
        self.chiefs.update({i:q.role for i,q in cmd.officers.items()})
        # Resolve the army-wide passive from this frame's live officers, not
        # the stage roster. Overlapping holders still grant the same ceiling.
        inactive=getattr(cmd.tactics,'inactive',())
        withdrawing=getattr(cmd,'withdrawing',())
        sides={q.team for q in groups.values() if '王佐' in LABELS.get(q.role,())
               and is_general(q) and q.count and q.owner not in inactive
               and q.owner not in withdrawing and not cmd.locked(q)
               and ((q.observed is not None and 0<q.observed<=CEILING)
                    if q.active&1 else q.actor==150)}
        self.wangzuo={(q.team,q.key) for q in groups.values()
                       if q.team in sides and q.owner not in withdrawing and is_general(q)}
        contact=contacts(groups,cmd.concealed) if getattr(cmd,'concealed',()) else fighting
        pulses=self.battlefield_aid(frame,groups,cmd,contact,inactive,withdrawing)
        seen=set()
        for q in groups.values():
            if not is_officer(q):continue
            visible=bool(q.active&1)
            observed=q.observed if visible else q.hp
            if observed is None or not 0<observed<=CEILING or (not visible and q.actor!=150):continue
            key=identity(q,self.chiefs.get(q.owner,-1))
            if key in seen:continue
            seen.add(key)
            source=(q.slot,q.actor,visible)
            point=q.x,q.z
            t=self.track.get(key)
            spent=self.used.get(key,0.)
            if t is None:
                t=Tracking(observed,frame,source,point,frame,frame+WAIT)
                self.track[key]=t
            change=observed-t.hp
            switch=t.source!=source
            gap=frame-t.frame>120 or frame<t.frame
            # Rendering may round down a whole HP point. Do not treat that
            # as a fresh hit. Even small gains remain subject to both caps.
            rounding=switch and -5.<change<=EPS
            hurt=q.slot in damaged or (change < -EPS and not rounding)
            relax=cmd.tactics.reaction(q,'relax') if cmd.tactics else 0
            drift=cmd.tactics.reaction(q,'aid') if cmd.tactics else 0
            fatigue=cmd.tactics.reaction(q,'weariness') if cmd.tactics else 0
            wait=max(2*FPS,WAIT+(fatigue-relax)*FPS)
            moved=hypot(q.x-t.anchor[0],q.z-t.anchor[1])>IDLE_RADIUS+drift*100
            paused=q.owner in getattr(cmd,'preparing',()) or q.owner in getattr(cmd,'withdrawing',())
            if paused or gap or moved or hurt or q.slot in fighting:
                t.anchor=point
                t.since=frame
                t.last_tick=frame+wait
                t.native=0.
                t.credit=0
            if frame<t.last_tick:t.last_tick=t.since+wait
            idle=frame-t.since>=wait
            friendly,normal,slow=rest_rates(q,cmd)
            # Normal gains beyond the regular allowance require slow rest.
            # During rest the engine's gain counts toward this second's rate.
            # Damage corrections and max-HP scaling are never refunds or heals.
            gain=change>EPS and not rounding and (paused or not hurt)
            base=t.hp if gain else observed
            cap=self.heal_cap(q)
            upper=max(base,cap)
            room=min(upper-base,normal_left(spent,visible))
            native=0. if paused else min(room,max(0.,observed-base))
            if idle:native=min(native,max(0.,normal-t.native))
            target=base+native
            # A single treatment per patient per tick. Consume the bandage
            # only after a successful HP write, even at an exhausted limit.
            bandage=0
            if cmd.tactics and not paused and q.owner not in inactive and is_general(q):
                bandage=cmd.tactics.reaction(q,'firstaid')
            treatment=max(pulses.get(q.slot,0.),bandage)
            if treatment and not paused:
                target+=max(0.,min(treatment,base+room-target))
            relief=self.relief.get(key,0.)
            before_relief=target
            rule=profile(q.role)
            # Only the ordinary 膽力 trait requires encirclement.
            independent=is_general(q) and rule.longdan
            limit=LONGDAN_LIMIT if independent else RELIEF_LIMIT
            under_pressure=(not paused and is_general(q) and rule.relief and not independent and not cmd.locked(q)
                            and q.slot in fighting and surrounded(cmd.nearby[q.slot]))
            if not under_pressure:t.surrounded_since=None
            elif gap or t.surrounded_since is None:t.surrounded_since=frame
            elif frame-t.surrounded_since>=5*FPS and not hurt and not switch:
                target+=max(0.,min(10.,allowance_left(limit,relief,visible),base+room-target))
                if target==before_relief:t.surrounded_since=frame
            credited=t.native+native if idle else 0.
            credit=t.credit
            if idle and frame-t.last_tick>=FPS:
                seconds=(frame-t.last_tick)//FPS
                t.last_tick+=seconds*FPS
                for _ in range(seconds):
                    if target>=upper-EPS:break
                    if target<base+room-EPS:
                        extra=cmd.tactics.reaction(q,'escortcare',True) if cmd.tactics else 0
                        target=min(base+room,target+max(0.,normal+extra-credited))
                    elif credited<=EPS:
                        # Start INT-based rest on the next whole second.
                        # Fractional slow gains follow the officer across views.
                        whole,credit=divmod(credit+slow,CREDIT_SCALE)
                        target=min(upper,target+whole)
                    credited=0.
                credited=0.
            # The off-camera field stores whole thousandths. Do not round a
            # fractional allowance upward or lower a pre-existing high HP.
            if not visible and abs(target-observed)>EPS:
                target=max(1,floor(target+1e-8))
            # A hit reaching the native finishing floor starts one new
            # interval. Otherwise a 2-per-second tick can recycle 11 -> 13
            # -> 11 for an entire distant fight. Never reset on view rounding,
            # blocking or ordinary hits above the floor.
            normal_target=target
            ticks=0
            if independent:
                if paused or target>=LONGDAN_HP-EPS or relief>=LONGDAN_LIMIT-EPS:
                    t.longdan_since=None
                elif (gap or t.longdan_since is None or
                      (10 < target <= 11+EPS and change < -EPS and not rounding)):
                    t.longdan_since=frame
                else:
                    ticks=(frame-t.longdan_since)//FPS
                    target+=min(ticks*LONGDAN_RATE,LONGDAN_HP-target,
                                allowance_left(LONGDAN_LIMIT,relief,visible))
            final=observed
            if abs(target-observed)>EPS:
                final=write(q,target)
                if final is None:
                    # The game advanced or recycled this slot. Re-read before
                    # charging a gain or retrying a rejected native increase.
                    continue
            if bandage:cmd.tactics.reaction(q,'firstaid',True)
            if not paused and final>base+EPS:
                ordinary=final-base
                if independent and target>normal_target+EPS and final>normal_target+EPS:
                    relief=min(limit,relief+final-normal_target)
                    ordinary=normal_target-base
                    if limit-relief<.01:relief=limit
                    self.relief[key]=relief
                    t.longdan_since+=ticks*FPS
                    if final>=LONGDAN_HP-EPS:t.longdan_since=None
                elif under_pressure and target>before_relief+EPS and final>before_relief+EPS:
                    relief=min(limit,relief+final-before_relief)
                    if limit-relief<EPS:relief=limit
                    self.relief[key]=relief
                    t.surrounded_since=frame
                if ordinary>EPS:
                    spent+=ordinary
                    if abs(spent-NORMAL_ALLOWANCE)<.01:spent=NORMAL_ALLOWANCE
                    self.used[key]=spent
            t.hp,t.frame,t.source=final,frame,source
            t.native=credited
            t.credit=credit if final<upper-EPS else 0
            remaining=normal_left(spent,visible)
            rate=normal if remaining else slow/CREDIT_SCALE
            self.report[key]=dict(slot=q.slot,hp=round(final/10.,3),used=round(spent/10.,3),
                                  remaining=round(remaining/10.,3),rest=idle,slow=not remaining,
                                  friendly_base=friendly,heal_cap=cap/10.,
                                  rate=round(rate/10.,4) if idle and final<cap-EPS else 0.)
            if rule.relief or independent:
                self.report[key].update(relief=round(relief/10.,3),relief_limit=limit/10.,longdan=independent)
        # Keep allowances across absences. A returning actor needs to rest again.
        for key in self.track.keys()-seen:
            del self.track[key]
