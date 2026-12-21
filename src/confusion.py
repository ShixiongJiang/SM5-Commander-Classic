"""Battle-frame timers shared by the commander panel and the combat rules."""
from dataclasses import dataclass,replace
from math import hypot,tanh
import json
import secrets
from balance import ratings,is_general,SUPPORT_RADIUS,SUPPORT_HEIGHT,BASELINE
from campaign import HERE
from vision import Vision,clear_path,gate_limit
from specialties import contact
from skills import Tactics,roll
from personality import LABELS,order_trait
from gold_status import success_factor
from stone import Stones
from downhill import Downhill

FPS=60
GRACE=4*FPS
AMBUSH_RADIUS=4.3
RAID_RADIUS=5.
LANDING_FRAMES=10*FPS
RAID_LIMIT=90*FPS
AMBUSH_LIMIT_FRAMES=100*FPS
SIGNALS=HERE/'surprise.json'

# Anchor the original curve at 10% for 60 vs 100.
DEFENSE_SCALE=(22.*(1.-tanh(1.))+52.*.6**2)/10.-1.

def surprise_chances(attacker,defender):
    """Percentages for success and recognition. The rest is ordinary combat."""
    a=max(0,min(100,attacker))
    d=max(0,min(100,defender))
    gap=(d-a)/40.
    advantage=max(0.,gap)**2
    # Preserve strong attackers' existing odds. At lower INT, a defender's
    # first ten points of advantage cost only two percentage points.
    success=(22.*(1.-tanh(gap))+52.*(a/100.)**2)/(1.+DEFENSE_SCALE*advantage)
    # At 60 INT this floor falls from 62% to 60% over the first ten points.
    # Beyond that, cubic growth in the divisor gives 54 / 5.4 = 10% at +40.
    extra=max(0.,d-a-10.)/30.
    floor=(56.6+15.*(a/100.)**2+.2*(a-d))/(1.+4.4*extra**3)
    recognition=20.*(1.+tanh(gap+advantage))*(d/100.)**2
    return max(success,floor),recognition

def nearby(a,b,extra=0):
    return (abs(a.y-b.y)<=SUPPORT_HEIGHT and
            (a.x-b.x)**2+(a.z-b.z)**2<=(SUPPORT_RADIUS+extra)**2)

def resolve_score(role):
    return max(ratings(role)[1:3])

def remaining(defense):
    """An officer's own better rating reduces both duration and severity."""
    return 1.-.20*(max(0,min(100,defense)-BASELINE)/(100-BASELINE))**2

def duration(power,defense):
    base=30*(100/30)**((max(0,min(100,power))-60)/40.)
    return round(FPS*base*remaining(defense))

def raid_duration(power,defense):
    base=16*(90/16)**((max(0,min(100,power))-60)/40.)
    return round(FPS*base*remaining(defense))

def penalty(power,defense=BASELINE,kind='埋伏',breach=0.):
    scale=(max(0,min(100,power))/100.)**2
    if kind in ('石兵','詐謀'):return .05+.15*scale
    severity=.10+.50*scale if kind=='埋伏' else min(.40,.08+.32*scale+breach)
    return severity*remaining(defense)

def deception_frames(own,enemy,multiplier=1.):
    """INT 100 removes all extra duration, even under a prolonging aura."""
    attack=(max(0,min(100,own))/100.)**2
    resistance=(max(0,min(100,enemy))/100.)**3
    extra=min(7.,9.*attack*(1.-resistance))
    # Immunity and reductions apply to the whole stun. Amplification
    # applies only to the part that penetrated the defender's resistance.
    seconds=min(1.,multiplier)+extra*multiplier
    return min(8*FPS,round(FPS*seconds))

@dataclass(frozen=True)
class Effect:
    role:int
    team:int
    start:int
    end:int
    reduction:float
    source:int
    kind:str
    source_owner:int=-1
    provider:tuple|None=None
    warned_escorts:tuple=()
    aux_slot:int=-1

# Roster slots revealed by the Chinese scenarios' ambush and surprise events.
# Only actual arrivals after deployment are eligible, never an ordinary spawn.
SCRIPTED={
    210:(22,),211:(30,),213:(24,25),216:(35,),220:(23,24,25),221:(25,26,27),
    229:(28,29,30,31,32,33),234:(20,17,29,25,18,33),235:(8,),
    236:(23,14,18,26,27,28,29,30,31),238:(22,23,14),
    243:(28,29,33,35,30,31,32,34),244:(11,12,13),
}

def send_signal(token,frame,owner,role,target,target_role,kind,*contact):
    """Append an acknowledged tactic. Only the panel writes this short queue."""
    try:
        data=json.loads(SIGNALS.read_text('utf8'))
        prior=data['orders'] if data['token']==token else []
    except (OSError,KeyError,ValueError,TypeError):
        prior=[]
    orders=prior[-31:]+[[frame,owner,role,target,target_role,kind,*contact]]
    tmp=SIGNALS.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(token=token,orders=orders)),encoding='utf8')
    tmp.replace(SIGNALS)

class Confusion:
    def __init__(self):
        self.token=secrets.token_hex(12)
        self.active={}
        self.inherited={}
        self.seen=set()
        self.used_cover={}
        self.deceived={}
        self.arrived=None
        self.waiting={}
        self.script_contacts={}
        self.last=None
        self.stamp=None
        self.queue=[]
        self.exposed={}
        self.surprise=None
        self.struck=set()
        self.tactics=None
        self.stones=Stones()
        self.downhill=Downhill()
    def apply(self,frame,src,dst,kind,warned_escorts=()):
        if dst.team==src.team:return
        context=self.tactics or Tactics(None,{src.slot:src,dst.slot:dst})
        if src.owner in context.withdrawing:return
        effect=self.evaluate(context,frame,src,dst,kind,warned_escorts)
        if effect:self.commit(context,src,dst,effect)
    def evaluate(self,context,frame,src,dst,kind,warned_escorts=()):
        intelligence=ratings(src.role)[2]
        multiplier,provider=context.confusion_result(src,dst,kind)
        if kind=='詐謀':
            # The target's intrinsic INT cap also holds during withdrawal.
            frames=deception_frames(intelligence,ratings(dst.role)[2],multiplier)
            reduction=penalty(intelligence,kind=kind)
        else:
            bravery=ratings(src.role)[1]
            defense=BASELINE if dst.owner in context.withdrawing else resolve_score(dst.role)
            base=(raid_duration if kind=='奇襲' else duration)(intelligence,defense)
            frames=round(base*multiplier)
            breach=order_trait(src.role).breach/100 if dst.slot in context.station else 0.
            reduction=penalty(bravery,defense,kind,breach)
        if not frames:return
        reduction*=1.-min(40,context.reaction(dst,'duress'))/100
        effect=Effect(dst.role,dst.team,frame,frame+frames,reduction,src.role,kind,src.owner,provider,warned_escorts)
        if dst.aux_guard:effect=replace(effect,aux_slot=dst.slot)
        return effect
    def commit(self,context,src,dst,effect):
        frame,kind=effect.start,effect.kind
        frames=effect.end-frame
        old=self.active.get(dst.owner)
        # A weaker second tactic cannot prolong a stronger tactic or stack with it.
        if old and old.end>frame and old.reduction>effect.reduction:return
        if context.reaction(dst,'rally',True):return
        if context.reaction(dst,'stabilize',True):effect=replace(effect,end=frame+frames//2)
        if kind in ('埋伏','奇襲'):
            adjustment=context.reaction(dst,'leak',True)-context.reaction(src,'disarray')
            if adjustment:effect=replace(effect,end=max(frame+FPS,effect.end+adjustment*FPS))
            limit=RAID_LIMIT if kind=='奇襲' else AMBUSH_LIMIT_FRAMES
            if effect.end>frame+limit:effect=replace(effect,end=frame+limit)
        if old and old.end>=effect.end and old.reduction==effect.reduction:return
        self.active[dst.owner]=effect
    def first_deception(self,frame,scene,targets,escorts,pending,gates):
        t=self.tactics
        holders=[q for q in t.generals if '詐謀' in LABELS.get(q.role,())
                 and (q.team,q.role) not in self.deceived and q.slot in t.battle.active
                 and q.owner not in pending]
        if not holders:return
        grid=getattr(scene,'grid',None)
        def clear(a,b):
            if not grid:return True
            p=(a.x/1000,a.z/1000)
            r=(b.x/1000,b.z/1000)
            return (gate_limit(grid,gates,p,r)==1. and
                    clear_path(grid,*p,*r,hypot(p[0]-r[0],p[1]-r[1])))
        # A live attack link in either direction is required. A primary
        # can engage through a nearby detachment, a deputy only in person.
        squads={a.slot:a for a in t.groups.values()}
        blocked=t.inactive|pending
        contacts=set()
        owners={q.owner for q in holders}
        for a in squads.values():
            b=squads.get(a.target)
            if not b or (a.owner not in owners and b.owner not in owners):continue
            if a.owner in blocked or (b.owner in blocked and b.owner not in t.withdrawing):continue
            if not contact(a,b) or not clear(a,b):continue
            contacts.update((a.slot,b.slot))
        if not contacts:return
        # Resolve simultaneous openers from one snapshot. Only the longest
        # eligible effect spends a target's single-use rally or stabilization.
        best={}
        for src in holders:
            if src.slot not in contacts and (src.sub or not any(
                    a.sub and a.owner==src.owner and a.team==src.team and nearby(src,a)
                    for a in map(squads.get,contacts))):continue
            key=src.team,src.role
            if key in self.deceived:continue
            self.deceived[key]=frame
            victims={i:d for i,d in targets.items() if d.team==1-src.team and d.count
                     and i not in pending and (i not in t.inactive or i in t.withdrawing)
                     and nearby(src,d) and clear(src,d)}
            for i,dst in victims.items():
                if escorts.get(i) in victims:continue
                e=self.evaluate(t,frame,src,dst,'詐謀')
                if not e:continue
                rank=e.end,-src.slot
                if i not in best or rank>best[i][0]:best[i]=(rank,src,dst,e)
        for i,(_,src,dst,e) in best.items():
            self.commit(t,src,dst,e)
            if i in self.active:
                self.struck.add(i)
                pending.add(i)
        pending.update(i for i,j in escorts.items() if j in self.active)
    @property
    def recognition(self):
        if self.surprise and self.surprise['outcome']=='識破':return self.surprise
    def best_reader(self,dst,across,leaders,inactive):
        # Pick ONE officer around the primary target before any splash is
        # resolved. A missed check never falls through to the next officer.
        ctx=self.tactics
        generals=ctx.generals if ctx else (q for q in leaders.values() if is_general(q))
        eligible=(q for q in generals if q.team==dst.team and q.count and q.owner not in self.active
                  and q.owner not in inactive and (not ctx or q.owner not in ctx.inactive)
                  and nearby(q,dst) and across(q,dst))
        return max(eligible,key=lambda q:(ratings(q.role)[2],'伏龍' in LABELS.get(q.role,()),
                   order_trait(q.role).recognition,
                   -hypot(q.x-dst.x,q.z-dst.z),-q.slot),default=None)
    def fort_reader(self,site,dst,inactive):
        # Only one live defender in the actual base can attempt 識破.
        # An anonymous squad is not a second source of baseline resistance.
        t=self.tactics
        eligible=(q for q in t.generals if q.team==dst.team and q.count
                  and q.owner not in self.active and q.owner not in t.inactive and q.owner not in inactive
                  and t.station.get(q.slot)==site)
        return max(eligible,key=lambda q:(resolve_score(q.role),
                   '伏龍' in LABELS.get(q.role,()),order_trait(q.role).recognition,-q.slot),default=None)
    def strike(self,frame,leaders,source,target,kind,across,escorts,inactive=(),direct=None,site=None):
        src=leaders[source]
        dst=leaders[target]
        if src.team==dst.team or not across(src,dst):return
        withdrawing=self.tactics.withdrawing if self.tactics else ()
        if src.owner in withdrawing:return
        raid=kind=='奇襲'
        if raid and site is None and self.tactics:
            site=self.tactics.station.get(dst.slot)
        fort=raid and site is not None and self.tactics is not None
        reader=self.fort_reader(site,dst,inactive) if fort else self.best_reader(dst,across,leaders,inactive)
        attack=ratings(src.role)[1 if raid else 2]
        defense=(resolve_score(reader.role) if fort else ratings(reader.role)[2]) if reader else 0
        # 伏龍 only guarantees a defensive read. Attacks still resolve
        # through the ordinary contest and immunity checks.
        read_gain=0.
        if reader and '伏龍' in LABELS.get(reader.role,()):
            success,recognition=0.,100.
        else:
            success,recognition=surprise_chances(attack,defense)
            if reader and kind in ('埋伏','奇襲'):
                # Move a fixed share into 識破 while preserving the ratio of
                # successful attacks to ordinary failures among unread attacks.
                read_gain=min(100.-recognition,order_trait(reader.role).recognition)
                if read_gain:
                    success*=1.-read_gain/(100.-recognition)
                    recognition+=read_gain
        rule=order_trait(src.role)
        # Reassign only a portion of ordinary failure. Never steal a warning,
        # bypass 伏龍 or roll a second time against clustered defenders.
        gain=min(max(0.,100.-recognition-success),rule.ambush if kind=='埋伏' else rule.raid)
        # 鳳雛 transfers a relative share of success to ordinary failure.
        # The defender's recognition probability and single roll stay intact.
        counter=success_factor(self.tactics or Tactics(None,leaders,paused=inactive,stunned=self.active),src)
        success=(success+gain)*counter
        gain*=counter
        # A single draw covers all formations and both sides of the contest.
        # Without a reader only the attacker's execution can fail.
        draw=roll((self.token,'識破',kind,src.role,dst.owner),dst.team,src.owner,frame)
        recognized=recognition==100. or draw<recognition
        outcome='識破' if recognized else '成功' if draw>=100.-success else '失機'
        if outcome=='失機' and self.tactics and self.tactics.reaction(src,'seize',True):
            outcome='成功'
        self.surprise=dict(frame=frame,end=frame+4*FPS,kind=kind,outcome=outcome,downhill=direct is not None,
                           team=dst.team if recognized else src.team,
                           role=reader.role if recognized else src.role,source=src.role,
                           reader=reader.role if reader else None,attack=attack,defense=defense,
                           site=site,owner=source,target=target,
                           success_pct=round(success,2),recognition_pct=round(recognition,2),
                           protected=[],confused=[],trait_gain=round(gain,2),read_gain=read_gain)
        if outcome=='失機':return
        radius=RAID_RADIUS if kind=='奇襲' else AMBUSH_RADIUS
        # Only secondary targets change. Keep the original visibility,
        # direct target, single detection roll, and wall tests.
        spread=0
        if not recognized and self.tactics:
            spread=min(6,self.tactics.reaction(src,'dive' if kind=='奇襲' else 'encircle',True))*100
        if not recognized and kind=='埋伏':spread=max(spread,rule.spread)
        struck={}
        for q in leaders.values():
            if direct is not None and q.owner not in direct:continue
            if q.team==src.team or not across(src,q):continue
            if q.owner!=target and (not nearby(q,dst,spread) or
                  hypot(q.x-src.x,q.z-src.z)>radius*1000+spread):continue
            struck[q.owner]=q
        protected=set()
        if recognized:
            if self.tactics and self.tactics.reactions:
                self.tactics.reactions.signal(reader,'read')
                self.tactics.reactions.signal(src,'resisted')
            # Attached squads can inherit their parent's timer even when
            # outside the splash. A warning also protects them at their own position.
            if fort:
                # Recognizing a raid on the base defeats the entire attempt,
                # even if the best officer is stationed far from the gate.
                protected=set(struck)
            else:
                extra=self.tactics.reaction(reader,'warn',True)*100 if self.tactics else 0
                protected={i for i,q in leaders.items() if q.team==reader.team and i not in withdrawing
                           and (i in struck or escorts.get(i) in struck)
                           and nearby(reader,q,extra) and across(reader,q)}
            if not fort and '伏龍' in LABELS.get(reader.role,()):
                # The guaranteed warning cannot turn 八陣圖 into immunity
                # for an entire army. Keep the reader and two formations.
                from trait_range import first
                targets=[leaders[i] for i in protected if i!=reader.owner]
                chosen={a.owner for a in first(reader,targets,count=2)}
                protected.intersection_update(chosen|{reader.owner})
            protected.update(i for i,parent in escorts.items() if parent in protected and i in leaders and i not in withdrawing)
            self.surprise['protected']=sorted(protected)
        for i,q in struck.items():
            if i in protected:continue
            # A successful surprise breaks 突擊 even on an immune target.
            # A partial warning only breaks it where confusion actually lands.
            if not recognized:self.struck.add(i)
            # One splash must not roll a second independent timer against
            # the escort's neutral stats or bypass an immune commander.
            parent=struck.get(escorts.get(i))
            if parent and parent.team==q.team:continue
            warned=tuple((j,leaders[j].role) for j in protected if escorts.get(j)==i)
            before=self.active.get(i)
            self.apply(frame,src,q,kind,warned)
            if self.active.get(i) is not before:
                self.struck.add(i)
                self.surprise['confused'].append(i)
    def read_orders(self):
        try:
            stat=SIGNALS.stat()
            # Consecutive atomic replacements on Windows may share a timestamp.
            stamp=(stat.st_ino,stat.st_mtime_ns,stat.st_size)
            if stamp!=self.stamp:
                data=json.loads(SIGNALS.read_text('utf8'))
                self.queue=data['orders'] if data['token']==self.token else []
                self.stamp=stamp
        except (OSError,ValueError,KeyError,TypeError):return ()
        return self.queue if isinstance(self.queue,list) else ()
    def step(self,frame,scene,leaders,orders=(),groups=None,tactics=None,retreat=(),gates=None,*,withdrawing=None):
        if self.last is not None and frame<self.last:
            self.__init__()
            orders=()
        self.last=frame
        self.struck.clear()
        # A guard formation has a base owner but no orderable general. Track
        # it locally for contact and stun expiry, never as a named officer.
        guards={}
        if groups:
            for q in groups.values():
                if (60<=q.owner<80 or q.aux_guard) and q.count and q.team in (0,1):
                    prev=guards.get(q.owner)
                    if not prev or (q.sub,q.slot)<(prev.sub,prev.slot):guards[q.owner]=q
        if guards:
            leaders=leaders | {i:q for i,q in guards.items() if i in self.active}
        if self.surprise and frame>=self.surprise['end']:self.surprise=None
        escorts={i:parent for i,parent in getattr(scene,'escorts',{}).items()
                 if i in leaders and parent in leaders and leaders[i].leader and
                 leaders[i].team==leaders[parent].team and 350<=leaders[i].role<=360
                 and scene.roster[i][12]==leaders[i].role and scene.roster[parent][12]==leaders[parent].role}
        self.exposed={i:v for i,v in self.exposed.items() if frame<v[1]}
        if self.script_contacts:
            self.script_contacts={i:v for i,v in self.script_contacts.items() if 0<=frame-v[0]<=2*FPS}
        sight=None
        # The shared pause list also contains concealed officers. Only
        # retreating troops and routed formations lose their sight.
        if withdrawing is None:withdrawing=retreat
        def spotted(src,kind):
            nonlocal sight
            if sight is None:sight=Vision.from_groups(scene,(groups if groups is not None else leaders).values(),gates,withdrawing).add_bases(scene,self.tactics.ownership)
            return sight.observer(src.owner,kind=='埋伏')
        def across(a,b):
            return sight.across((a.x/1000,a.z/1000),(b.x/1000,b.z/1000))
        self.active={j:e for j,e in self.active.items() if frame<e.end and j in leaders
                     and leaders[j].team==e.team and (j>=60 or leaders[j].role==e.role)
                     and (e.aux_slot<0 or leaders[j].aux_guard and leaders[j].slot==e.aux_slot)}
        self.tactics=tactics or Tactics(scene,groups if groups is not None else leaders,stunned=self.active,frame=frame,paused=retreat,withdrawing=withdrawing)
        if self.tactics.reactions:self.tactics.reactions.shorten(frame,self.active,leaders)
        handled=set()
        for row in orders:
            if not isinstance(row,list) or len(row) not in (6,9) or not all(type(n)==int for n in row[:5]+row[6:]):continue
            at,i,role,j,target,kind=row[:6]
            if kind not in ('埋伏','奇襲') or not 0<=frame-at<=120 or tuple(row) in self.seen:continue
            a=leaders.get(i)
            contact_order=len(row)==9
            d=guards.get(j) if contact_order and j>=60 else leaders.get(j)
            if not a or not d:continue
            self.seen.add(tuple(row))
            if i in withdrawing:continue
            if a.team not in (0,1) or (a.role,d.team)!=(role,1-a.team):continue
            if j<60 and d.role!=target:continue
            detected=spotted(a,kind)
            if contact_order:
                start,exposed,slot=row[6:]
                trait=order_trait(a.role)
                # The panel timestamps contact. A helper reading it a few
                # frames later must still find that exact squad in melee.
                deadline=exposed+trait.exposure*FPS
                if (not 0<start<=exposed-trait.hide*FPS or not exposed<=at<deadline or frame>=deadline+12
                        or start<=self.used_cover.get(i,-1) or i in self.active or i in retreat or
                        i in sight.inactive or ((j in sight.inactive or j in retreat) and j not in sight.withdrawing)
                        or not is_general(a)):continue
                self.used_cover[i]=at
                handled.add(i)
                contact=groups.get(slot) if groups is not None else d
                if (not contact or not contact.count or contact.owner!=j or contact.team!=d.team or
                        (groups is not None and contact.slot!=slot) or j>=60 and contact.role!=target):continue
                if not sight.contact((a.x/1000,a.z/1000),a.y/1000,
                        (contact.x/1000,contact.z/1000),contact.y/1000,a.reach/1000):continue
                if j>=60:leaders=leaders|{j:d}
                def connected(p,q):
                    if p is a and q is d:return True  # live melee contact with its formation
                    return across(p,q)
                self.strike(at,leaders,i,j,kind,connected,escorts,sight.inactive)
            elif detected:
                self.exposed[i]=(role,frame+3*FPS,kind)
            else:
                handled.add(i)
                self.strike(at,leaders,i,j,kind,across,escorts,sight.inactive)
        # Native scenario ambushes can hit either army. Allow a short approach
        # after spawning, and never infer an ambush from a camera transition.
        if self.arrived is None:
            self.arrived=set(leaders)
        for i in SCRIPTED.get(scene.index,()):
            if i in leaders and i not in self.arrived:
                self.arrived.add(i)
                q=leaders[i]
                if i in scene.roster and q.role==scene.roster[i][12]:
                    self.waiting[i]=(q.role,q.team,frame+LANDING_FRAMES)
        for i,(role,team,until) in list(self.waiting.items()):
            a=leaders.get(i)
            if not a or (a.role,a.team)!=(role,team) or frame>=until or i in withdrawing:
                self.waiting.pop(i)
                continue
            kind='奇襲' if scene.index==234 or (scene.index==236 and i in (14,18,26,27)) else '埋伏'
            if spotted(a,kind):
                self.waiting.pop(i)
                continue
            radius=RAID_RADIUS if kind=='奇襲' else AMBUSH_RADIUS
            near=[(hypot(q.x-a.x,q.z-a.z),j) for j,q in leaders.items()
                  if q.team!=team and abs(q.y-a.y)<=1400 and across(a,q)]
            if near and min(near)[0]<=1000*radius:
                handled.add(i)
                j=min(near)[1]
                self.strike(frame,leaders,i,j,kind,across,escorts,sight.inactive)
                # Several story formations may spring at once. The HUD only
                # carries the last result, so retain each contact separately.
                if kind=='埋伏':
                    self.script_contacts[i]=(frame,role,team,j,leaders[j].role)
                self.waiting.pop(i)
        if groups and getattr(scene,'grid',None):
            if gates is not None and sight is None:sight=Vision.from_groups(scene,groups.values(),gates,withdrawing).add_bases(scene,self.tactics.ownership)
            targets=leaders|guards
            blocked=set(retreat).difference(withdrawing).union(self.active,self.waiting)
            hits=self.downhill.check(frame,scene,groups,targets,blocked,
                    sight if gates is not None else None,GRACE,handled,self.tactics)
            for i,contacts in hits.items():
                if i in self.active:continue
                # One contest per attacking formation, even if
                # multiple attached squads made contact on the same frame.
                victims={j for _,j,_,_ in contacts if j not in self.active}
                if not victims:continue
                primary=next(j for _,j,_,_ in contacts if j in victims)
                # The fort's first guard can be far away from the actual
                # strike. Centre the reader check on the squad that was hit.
                hit={}
                for _,j,src,slot in contacts:
                    if j not in victims or j not in guards or j in hit:continue
                    q=groups[slot]
                    if abs(groups[src].y-q.y)>1400:
                        # Downhill already verified this same-floor landing.
                        q=replace(q,y=groups[src].y)
                    hit[j]=q
                def connected(p,q):
                    if p.owner==i and q.owner in victims:return True
                    return across(p,q)
                self.strike(frame,targets|hit,i,primary,'奇襲',connected,escorts,sight.inactive,
                            direct=victims,site=self.downhill.forts.get(i))
        # Do not roll Stone again against the child of a disabled formation.
        pending=set(self.active)|{i for i,j in escorts.items() if j in self.active}
        self.first_deception(frame,scene,leaders|guards,escorts,pending,gates)
        for q,d,end in self.stones.step(frame,self.tactics,leaders,pending,self.token,retreat):
            if self.tactics.reactions:self.tactics.reactions.signal(q,'stone')
            # Stone has its own timer. Use the actual caster, including a
            # named deputy, for the same attack and defense multiplier.
            reduction=penalty(ratings(q.role)[2],kind='石兵')
            reduction*=1.-min(40,self.tactics.reaction(d,'duress'))/100
            self.active[d.owner]=Effect(d.role,d.team,frame,end,reduction,q.role,'石兵',q.owner)
            pending.add(d.owner)
            pending.update(i for i,j in escorts.items() if j==d.owner)
        # Native squads share their leader's owner ID. Editor escorts have
        # their own IDs. Derive these effects anew each frame so a reassigned
        # slot cannot retain its old parent's timer or restart it on arrival.
        self.inherited={}
        for i,parent in escorts.items():
            e=self.active.get(parent)
            if not e:continue
            q=leaders[i]
            if (i,q.role) in e.warned_escorts:continue
            own=self.active.get(i)
            if own and (own.reduction,own.end)>=(e.reduction,e.end):continue
            self.inherited[i]=replace(e,role=q.role)
        return self.effects()
    def effects(self):
        return self.active | self.inherited if self.inherited else self.active
    def mark_plans(self,report,frame):
        if self.deceived:
            for row in report.values():
                used=self.deceived.get((row['team'],row['role']))
                if used is None:continue
                row['deception_used']=True
                if frame-used<2*FPS and not row.get('withdrawing'):
                    row['triggered']=[*row.get('triggered',()),'詐謀']
        # A raid can hit multiple formations. Light the provider's row
        # until the last surviving target's actual confusion expires.
        active={}
        for e in self.active.values():
            if e.provider and e.end>frame:
                team,role,index=e.provider
                key=team,role
                if key not in active or active[key][1]<e.end:active[key]=(index,e.end,e.kind)
        if not active:return
        for row in report.values():
            if row.get('withdrawing'):continue
            hit=active.get((row['team'],row['role']))
            if hit:
                index,end,kind=hit
                row['eligible']=[*row['eligible'],index]
                row['plan']=(index,end,kind)

    def report(self):
        return {j:(e.role,e.team,e.end,round(100*e.reduction,2),e.source,e.kind)
                for j,e in self.effects().items()}
