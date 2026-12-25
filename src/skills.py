"""Battle-local tactics for SM5 Commander. No base-stat or animation changes."""
import actor_layout as slots_tc
from collections import defaultdict
from dataclasses import dataclass,field,replace
from hashlib import blake2s
from math import hypot,log
from functools import lru_cache
from struct import unpack_from
from campaign import read_record
from balance import is_general,is_officer,local_numbers,ratings,soldier_count,NEUTRAL
from vision import gate_limit
from woodland import forest_id
from personality import LABELS,profile,resolve,TIER,Rule
from specialties import Battlefield,ARRAY_WARD,grant,might,fierce
from gold_fire import fireproof
from trait_range import post_aid,within,formation_owner
from character_actions import Reactions
from gold_command import CommandTraits
from campaign_traits import ArmyTraits,RULES as ARMY_RULES
from special_upgrades import load_techniques
from rockfall import AUTO_TARGETS,ROCK_LIMIT,rock_seconds
from duel_rules import special_rate

FPS=60
RADIUS=2650
FIRST=3*FPS
INTERVAL=10*FPS
# Index zero is an officer without a reputation tier.
SPECIAL_MINUTES=(30,4,6,8,20,30)

def special_chance(tier,window=INTERVAL,modifier=0,*,role=None):
    """Percent per combat window, with the same relative change for the opening."""
    multiplier=special_rate(ratings(role)[2]) if role is not None else 1.
    return min(100.,multiplier*(100+bound(modifier,-25,40))*window/(FPS*60*SPECIAL_MINUTES[tier]))

CHARGE=FPS
SPECIAL='特殊技'
PREP='無雙蓄力'
MUSOU='無雙'
FIRE='火計'
# Percentage of maximum HP per base ignition, shared with native fire.
BASE_FIRE_CAP=(4,40,25,16,8,4)

def burn_slice(tier,ticks,tick,boost=0,ward=0,*,budget=None):
    """One second of a remote fort burn, in thousandths of max HP.

    Firepower moves part of the final damage earlier. The total before
    mitigation is always the tier limit, including with a late camera cut.
    """
    cap=10*BASE_FIRE_CAP[tier] if budget is None else budget
    def total(i):
        weight=i*(100*ticks+boost*(ticks-i))
        raw=cap*weight//(100*ticks*ticks)
        return raw*(100-ward)//100
    return total(tick+1)-total(tick)

# Record 8 uses 13 variants of five special families. Use the actual
# officer role, including when SM5 borrows a different appearance.
FAMILIES=('神速',)*3+('強襲',)*2+('齊射',)*4+(FIRE,)*2+('落石',)*2
def roster_skills():
    data=read_record(8)
    return {i:FAMILIES[unpack_from('<I',data,72*i+60)[0]] for i in range(326)}
SKILL_TYPES=roster_skills()
TECHNIQUES=load_techniques(SKILL_TYPES)
def register_profiles():
    from custom_generals import VIRTUAL
    for i,entry in VIRTUAL.items():
        SKILL_TYPES[i]=entry['skill']
        TECHNIQUES[i]=TECHNIQUES[41]  # NPC without a playable skill tree
register_profiles()
# Radius from impact, maximum hostile formations, soldier HP per thousand.
# Melee follows contact. Fire uses this table only for off-camera field casts.
EFFECTS={'神速':(1000,1,25),'強襲':(900,1,50),'齊射':(1800,3,30),
         '落石':(1300,2,44),FIRE:(1500,2,40)}

def special_area_stats(role):
    return EFFECTS[SKILL_TYPES[role]]

def special_seconds(role,r,focus,*,field=True,shenjiang=False):
    if SKILL_TYPES[role]=='落石':
        return rock_seconds(ratings(role)[2],r.seconds+focus)
    limit=6 if SKILL_TYPES[role]==FIRE and not field else 8
    return bound(4+r.seconds+focus,3,limit)

def special_power(role,r,reduction=0,*,skill=None):
    basic=power(SPECIAL,r)
    strength=basic*(1.10 if (skill or SKILL_TYPES[role])=='落石' else 1.)
    # 消火 and full immunity can go below the normal two-point floor.
    adjusted=min(9.,strength)*(1-bound(reduction,0,100)/100)
    return adjusted if reduction>50 else max(2.,adjusted)

def offscreen(q):
    if is_officer(q):return not q.active&1 and q.actor==slots_tc.EMPTY
    return not q.active

def unobstructed(cmd,gates,start,d):
    return not gates or gate_limit(cmd.scene.grid,gates,start,(d.x/1000,d.z/1000))>=1.

def bound(value,lower,upper):
    return max(lower,min(upper,value))

def power(phase,r,reduction=0,tier=0):
    # Thousandths of the recipient's maximum HP before the separate
    # officer-to-officer 猛將 multiplier.
    guard=1.-bound(reduction,0,35)/100
    if phase==MUSOU:return max(4.,min(12.,8*(1+r.musou_power/100))*guard)
    if phase==SPECIAL:return max(2.,min(6.,4*(1+r.skill_power/100))*guard)
    return 0.

def musou_might(q,d,cmd):
    """Match ordinary 猛將 eligibility. Only the personal 無雙 hit qualifies."""
    if (not d or q.team==d.team or not q.count or not d.count
            or not is_general(q) or not is_general(d)
            or cmd.locked(q) or cmd.locked(d)
            or (cmd.battle and (q.slot not in cmd.battle.active or d.slot not in cmd.battle.active))):
        return 0.
    return might(ratings(q.role)[1])

def formation(q):return q.team,q.owner

def close(a,b):
    return abs(a.y-b.y)<=1400 and hypot(a.x-b.x,a.z-b.z)<=RADIUS

def contact(a,b):
    return (b and a.team!=b.team and is_officer(b) and a.count and b.count and
            abs(a.y-b.y)<=1400 and hypot(a.x-b.x,a.z-b.z)<=a.reach)

def roll(token,team,owner,frame):
    data=f'{token}/{team}/{owner}/{frame}'.encode()
    return int.from_bytes(blake2s(data,digest_size=4).digest(),'big')*100/(1<<32)

@dataclass(frozen=True)
class Support:
    special:int=0
    musou:int=0
    calm:int=0
    fort:int=0
    fort_calm:int=0
    immune:bool=False
    medic:int=0
    shield:int=0

class Tactics:
    """A single snapshot of local allies, fort control and conditional traits."""
    def same_army(self,q,a):
        """SM5 can put two independent armies in the same combat bucket."""
        return q.team==a.team and (not self.affiliations or
                self.affiliations.get(q.owner,q.team)==self.affiliations.get(a.owner,a.team))

    def opposed(self,q,a):
        return q.team!=a.team or (self.rivals and not self.same_army(q,a))

    def owns_site(self,q,site):
        return (site is not None and self.ownership.get(site)==q.team and
                (not self.affiliations or self.affiliations.get(60+site,q.team)
                 ==self.affiliations.get(q.owner,q.team)))

    def __init__(self,scene,groups,positions=None,ownership=None,stunned=(),frame=0,nearby=None,
                 paused=(),special=(),reactions=None,*,withdrawing=(),static_export=False,
                 affiliations=None,rivals=False):
        self.scene=scene
        self.affiliations=affiliations or {}
        self.rivals=rivals
        # A synthetic contact used to export fixed coefficients has no live orders.
        self.static_export=static_export
        self.reactions=reactions
        self.groups=groups
        self.chiefs=getattr(scene,'chiefs',{})
        self.frame=frame
        self.withdrawing=frozenset(withdrawing)
        self.numbers=nearby if nearby is not None else local_numbers(groups,self.withdrawing)
        self.members=defaultdict(list)
        self.station={}
        self.sites={}
        self.aid={}
        self.personal_aid={}
        self.stunned=stunned
        # Only active sources may provide support. Keep concealed or
        # withdrawing officers in the roster for identity/target checks.
        self.inactive=set(stunned).union(paused,self.withdrawing)
        if reactions is not None:reactions.withdrawing=self.withdrawing
        self.generals=[q for q in groups.values() if is_general(q)]
        self.company_leader=next((q for q in self.generals if getattr(q,'human',False)
                                  and q.count and q.company and q.owner not in self.inactive),None)
        self.company_officers=tuple(a for a in self.generals if self.company_leader is not None
                and a.owner in self.company_leader.company and self.same_army(self.company_leader,a)
                and a.count and a.owner not in self.inactive and (a.observed is None or a.observed>0))
        if ownership is None:
            ownership={q.owner-60:q.team for q in groups.values() if 60<=q.owner<80 and q.count}
        self.ownership=ownership
        for q in groups.values():
            if hasattr(scene,'base_at'):
                x,z=(positions or {}).get(q.slot,(q.x,q.z))
                site=scene.base_at(x,z)
                if site is not None:
                    self.sites[q.slot]=site
                    if self.owns_site(q,site):self.station[q.slot]=site
            if is_general(q):self.members[formation(q)].append(q)
        self.friends={q.slot:[] if q.owner in self.withdrawing else [a for a in self.generals if self.same_army(q,a) and a.slot!=q.slot
                              and a.owner not in self.inactive and close(q,a)] for q in self.generals}
        self.effective={q.slot:self.resolve(q,groups.get(q.target)) for q in self.generals}
        self.battle=Battlefield(self,paused,special)
        self.gold=CommandTraits(self,SKILL_TYPES)
        self.insight={(a.team,a.owner) for a in self.generals if '洞察' in LABELS.get(a.role,())
                      and a.count and a.owner not in self.inactive and (a.observed is None or a.observed>0)}
        self.discipline=set()
        self.fort_support={}
        for a in self.generals:
            if (a.owner in self.inactive or not a.count or a.slot not in self.station):continue
            r=self.effective[a.slot]
            if not (r.discipline or r.ward or r.events or self.reaction(a,'firewall')):continue
            allies=[v for v in self.groups.values() if self.same_army(a,v) and v.count and v.owner not in self.inactive
                    and self.station.get(v.slot)==self.station[a.slot] and within(a,v)]
            covered=post_aid(a,allies,player=self.company_leader)
            selected={v.slot for v in allies if v.owner in covered}
            self.fort_support[a.slot]=selected
            if r.discipline:self.discipline.update(selected)
        for q in self.generals:
            if q.owner in self.withdrawing:
                self.aid[q.slot]=Support()
                continue
            sp=mu=calm=fort=ward=medic=shield=provision=0
            immune=(q.team,q.owner) in self.insight
            site=self.station.get(q.slot)
            for a in self.friends[q.slot]:
                r=self.effective[a.slot]
                sp=max(sp,r.inspire)
                mu=max(mu,r.rally)
                if '諫止' not in LABELS[a.role]:calm=max(calm,r.calm)
                medic=max(medic,r.medic)
                shield=max(shield,r.shield)
            if site is not None:
                for a in self.generals:
                    if a.team!=q.team or a.owner in self.inactive or site!=self.station.get(a.slot):continue
                    r=self.effective[a.slot]
                    fort=max(fort,r.fort)
                    ward=max(ward,r.fort_calm)
                    immune=immune or q.slot in self.discipline
                    provision=max(provision,r.provision)
            own_sp,ally_sp=self.battle.parts(q,'special')
            own_sp+=self.gold.special.get((q.team,q.owner),0)
            if SKILL_TYPES.get(q.role)==FIRE and q.owner not in self.inactive and '火攻' in LABELS.get(q.role,()):own_sp+=30
            own_mu,ally_mu=self.battle.parts(q,'musou')
            self.personal_aid[q.slot]=(own_sp,own_mu)
            self.aid[q.slot]=Support(own_sp+max(sp,ally_sp),own_mu+max(mu,ally_mu),
                    calm,fort,ward,immune or q.slot in self.battle.protected,max(medic,provision),shield)
        self.special=special
        self.army=ArmyTraits(self,special)

    def reaction(self,q,key,consume=False):
        if self.reactions is None or q.owner in self.withdrawing:return 0
        return self.reactions.get(self.frame,q,key,consume)

    def parts(self,q,*keys,consume=False):
        if self.reactions is None or q.owner in self.withdrawing:return 0,0
        own=ally=0
        for key in keys:
            if hasattr(self.reactions,'parts'):
                a,b=self.reactions.parts(self.frame,q,key,consume)
            else:a,b=0,self.reaction(q,key,consume)
            own+=a
            ally=max(ally,b)
        return own,ally

    def skill_duration(self,q,r,*,field=True,consume=False):
        personal,ally=self.battle.parts(q,'focus')
        own,other=self.parts(q,'focus',consume=consume)
        return special_seconds(q.role,r,personal+own+max(ally,other),field=field)

    def condition(self,key,q,d,kind=None):
        local=self.numbers[q.slot]
        if key=='ready':return 5*q.count>=4*q.full
        if key=='outpost':return q.slot in self.station
        if key=='field':return q.slot not in self.sites
        if key=='river':
            from water_terrain import near_water
            return near_water(self.scene,q.x,q.z)
        if key=='rallied':return q.spirit>=2 and q.full>0 and 5*q.count>=4*q.full
        if key=='steady':return q.spirit>=2
        if key=='low':return q.spirit<2
        if key=='few':return local.allies<local.enemies
        if key=='many':return len(self.friends[q.slot])>=2
        if key=='strong':return local.enemies>0 and local.allies>=local.enemies*2
        if key=='peace':return not local.enemies
        if key=='early':return self.frame<60*FPS
        if key=='late':return self.frame>=120*FPS
        if key=='leading':
            return not q.sub and (len(self.members[formation(q)])>1 or
                                  q is self.company_leader and bool(self.company_officers))
        if key=='hurt':return (q.hp if q.observed is None else q.observed)<=500
        if key in ('埋伏','奇襲'):return key==kind
        if key=='reckless':return d is not None and d.team==q.team and any(
            t in ('短慮','莽撞','粗忽','惡名','酒亂','高慢') for t in LABELS.get(d.role,()))
        if key=='sub':return bool(q.sub or formation_owner(q,self.company_leader)!=q.owner)
        if d is None or q.team==d.team:return False
        if key=='duel':return q.target==d.slot and d.target==q.slot
        if key=='above':return q.y>=d.y+500
        if key=='range':return 0<q.reach*.6<=hypot(q.x-d.x,q.z-d.z)<=q.reach
        if key=='flank':
            other=getattr(self,'passive_groups',self.groups).get(d.target)
            return bool(other and self.same_army(q,other) and
                        formation_owner(other,self.company_leader)!=formation_owner(q,self.company_leader))
        if key=='lowfoe':return d.spirit<2
        if key=='hurtfoe':return (d.hp if d.observed is None else d.observed)<=500
        if key=='siege':return d.slot in self.station
        if key=='fire':return kind==FIRE or kind==SPECIAL and SKILL_TYPES.get(d.role)==FIRE
        me=ratings(q.role)
        foe=NEUTRAL if d.owner in self.withdrawing else ratings(d.role)
        if key=='smarter':return me[2]>foe[2]
        if key=='weaker':return me[1]>foe[1]
        if key=='strongfoe':return me[1]<foe[1]
        if key=='other':return me[3]>foe[3]
        raise ValueError(key)

    def resolve(self,q,d=None,kind=None):
        if q.owner in self.withdrawing:return Rule()
        return resolve(q.role,tuple(ev for ev in profile(q.role).events if self.condition(ev[0],q,d,kind)))

    def group_modifier(self,q,key,other,kind):
        if q.owner in self.withdrawing:return 0
        mods=[getattr(self.resolve(a,other,kind),key) for a in self.members[formation(q)]
              if a.sub and a.slot!=q.slot and a.owner not in self.inactive and close(a,q)]
        return getattr(self.resolve(q,other,kind),key)+.5*(max([0]+mods)+min([0]+mods))

    def confusion(self,src,dst,kind=None):
        return self.confusion_result(src,dst,kind)[0]

    def confusion_result(self,src,dst,kind=None):
        from gold_status import duration_factor
        support=self.aid.get(dst.slot,Support())
        if dst.slot in self.battle.protected or support.immune or (dst.team,dst.owner) in self.insight:return 0.,None
        local=duration_factor(self,dst,src)
        if not local:return 0.,None
        bonus,provider=self.battle.plan_source(src,kind)
        attack=self.group_modifier(src,'inflict',dst,kind)
        calm=max(support.calm,support.fort_calm)
        if self.battle.get(dst,'resolve'):calm=max(calm,self.battle.get(dst,'resolve'))
        for a in self.friends.get(dst.slot,()):
            if '諫止' in LABELS[a.role]:
                calm=max(calm,self.resolve(a,dst,kind).calm)
        resist=self.group_modifier(dst,'suffer',src,kind)-calm
        value=bound((1+(attack+bonus)/100)*(1+resist/100),.5,1.5)
        if provider and value<=bound((1+attack/100)*(1+resist/100),.5,1.5):provider=None
        return value*local,provider

    def reduce_skill(self,kind,src,dst,*,skill=None):
        if dst.owner in self.withdrawing:return 0
        # The prepared spell need not match the officer's own special.
        if kind==SPECIAL and src.team!=dst.team and (skill or SKILL_TYPES.get(src.role))==FIRE and fireproof(self,dst):return 100
        fire_bonus=(self.gold.fire_guard.get((dst.team,dst.owner),0)
                    if kind==SPECIAL and src.team!=dst.team and (skill or SKILL_TYPES.get(src.role))==FIRE else 0)
        if kind==SPECIAL and src.team!=dst.team and dst.slot in self.battle.protected:return max(ARRAY_WARD,fire_bonus)
        aid=self.aid.get(dst.slot,Support())
        ward=0
        site=self.station.get(dst.slot)
        if site is not None:
            for a in getattr(self,'passive_generals',self.generals):
                if a.team!=dst.team or a.owner in self.inactive or self.station.get(a.slot)!=site:continue
                if dst.slot in self.fort_support.get(a.slot,()):ward=max(ward,self.resolve(a,src,skill or kind).ward)
        personal=self.resolve(dst,src,skill or kind).guard if dst.slot in self.effective and dst.owner not in self.inactive else 0
        keys=('cover','shelter') if kind==MUSOU else ('protect','nerves')
        own,ally=self.parts(dst,*keys)
        local,external=self.battle.parts(dst,'ward')
        return max(fire_bonus,bound(personal+own+local+max(ally,ward,external,aid.shield if kind==MUSOU else 0),0,35))

    def fire_ward(self,site,side,target=None):
        if target is not None and target.owner in self.withdrawing:return 0
        if target is not None and target.team==side and fireproof(self,target):return 100
        bonus=self.gold.fire_guard.get((side,target.owner),0) if target and target.team==side else 0
        if target is not None and target.team==side and target.slot in self.battle.protected:return max(ARRAY_WARD,bonus)
        # The caster may have left by the next burn tick. A confirmed fire
        # is enough to activate 消火. Other ward effects need a friendly fort.
        if self.ownership.get(site)!=side:return bonus
        ward=0
        for a in getattr(self,'passive_generals',self.generals):
            if a.team!=side or a.owner in self.inactive or self.station.get(a.slot)!=site:continue
            if target is not None and target.slot not in self.fort_support.get(a.slot,()):continue
            r=self.effective[a.slot]
            ward=max(ward,r.ward,self.reaction(a,'firewall'))
            for condition,key,value in r.events:
                if (condition,key)==('fire','ward'):ward=max(ward,value)
        return max(bonus,bound(ward,0,35))

    def rest_bonus(self,q):
        r=self.effective.get(q.slot)
        if q.owner in self.inactive:return 0
        steady=r.rest+self.aid[q.slot].medic if r else 0
        return bound(max(steady,self.reaction(q,'care')),0,4)

def surrounded(local):
    return local.enemies>=max(20,local.allies*2)

BRAVERY_MUSOU_POINTS=10.
BRAVERY_MUSOU_CURVE=log(1./BRAVERY_MUSOU_POINTS)/log(59./99.)

@lru_cache(maxsize=128)
def bravery_musou(bravery):
    """Extra percentage points at 勇 1, 60 and 100 are 0, 1 and 10."""
    return BRAVERY_MUSOU_POINTS*((bound(bravery,1,100)-1)/99.)**BRAVERY_MUSOU_CURVE

def skill_weights(q,local,support,p=None,suppressed=0,hindered=0):
    """Musou chance in points, then the strongest relative boost and penalty."""
    p=p or profile(q.role)
    hp=q.observed if q.observed is not None else q.hp
    m=12+bravery_musou(ratings(q.role)[1])+p.musou+support.musou-bound(hindered,0,10)
    if surrounded(local):m+=p.pressure
    if hp<=500:m+=p.desperate
    boost=bound(p.special+max(support.special,support.fort),0,40)
    penalty=bound(max(p.hesitate,suppressed),0,25)
    return bound(m,5,45),boost,penalty

def activation_rates(q,d,direct,cmd,tactics,incoming,retreat,suppressed):
    """One source for native-player benefits and AI skill checks."""
    r=tactics.resolve(q,d) if d and d is not direct else tactics.effective[q.slot]
    local=cmd.nearby[q.slot]
    aid=tactics.aid[q.slot]
    suppress=hinder=0
    if d and d.slot in tactics.effective and not cmd.locked(d):
        counter=tactics.resolve(d,q)
        hinder=counter.hinder
        if d.owner not in tactics.inactive and d.owner not in retreat:suppress=counter.suppress
    army=tactics.army.for_unit(q)
    suppress=max(suppress,incoming.get(q.slot,0),tactics.reaction(q,'silence'),4 if 2 in army else 0)
    hinder=max(hinder,tactics.reaction(q,'check'))
    hinder=max(hinder,tactics.reaction(q,'hesitant'))
    suppress=max(suppress,tactics.reaction(q,'hesitation'))
    if tactics.reaction(q,'cleanse'):suppress=hinder=0
    if tactics.reaction(q,'deny'):suppress=0
    if tactics.reaction(q,'clear'):hinder=0
    # All self bonuses plus a single nearby source per stat. Keep
    # the two chance units separate (relative % and percentage points).
    self_mu,swift=tactics.parts(q,'swift','rally_call')
    self_sp,pursuit=tactics.parts(q,'pursuit','resolve_cast')
    own_sp,own_mu=tactics.personal_aid.get(q.slot,(0,0))
    ally_mu=max(aid.musou-own_mu,swift,2 if 11 in army else 0)
    ally_sp=max(aid.special-own_sp,aid.fort,pursuit)
    aid=replace(aid,musou=own_mu+self_mu+ally_mu,special=own_sp+self_sp+ally_sp,fort=0)
    m,boost,penalty=skill_weights(q,local,aid,r,suppress,hinder)
    locked=cmd.locked(q) or q.owner in retreat or q.owner in suppressed
    if not locked:r,m=tactics.gold.adjust(q,r,m)
    return r,aid,army,m,boost,penalty,locked

def squad_targets(groups,cmd,retreat):
    """A commander's own engaged squad can deliver a skill to its actual target."""
    targets=defaultdict(list)
    for a in groups.values():
        if a.owner in retreat or cmd.locked(a):continue
        line=getattr(cmd,'line',{}).get(a.slot)
        if line and not line[2] and not (line[3] and cmd.ranged_fraction(a)):continue
        d=groups.get(a.target)
        if contact(a,d):targets[formation(a)].append((a,d))
    return targets

def skill_target(q,d,linked):
    if contact(q,d):return d
    if q.sub or not q.count:return None
    # A nearby detachment must be actively attacking the officer. Do not
    # select enemies from proximity alone, or borrow another army's target.
    choices=[enemy for ally,enemy in linked.get(formation(q),())
             if ally.sub and close(q,ally) and close(q,enemy)]
    if d and d.team!=q.team and d.count and abs(q.y-d.y)<=1400 and hypot(q.x-d.x,q.z-d.z)<=q.reach:
        # An enemy commander attacking this unit can also be countered
        # while the general is busy fighting that commander's soldiers.
        choices.extend(enemy for enemy,ally in linked.get(formation(d),())
                       if ally.slot==q.slot and contact(q,enemy))
    return min(choices,key=lambda e:(hypot(e.x-q.x,e.z-q.z),e.slot),default=None)

@dataclass
class Cast:
    remaining:int=FIRST
    opening:int=FIRST
    pending:list=field(default_factory=list)
    number:int=0
    phase:str=''
    end:int=0
    ready:int=0
    engaged:bool=False
    special:int=0
    musou:int=0
    hits:int=0
    impact:tuple=()
    troop_ready:int=0
    special_hits:int=0
    troop_hits:int=0
    soldier_damage:float=0.
    last_special:tuple=()
    fires:int=0
    fire_request:int=-1
    fire_confirmed:int=0
    fire_end:int=0
    native_roll:int=0
    remote:bool=False
    remote_fires:int=0
    fire_site:int|None=None
    fire_forest:int|None=None
    forest_clock:tuple=()
    fire_power:int=0
    started:int=0
    field_end:int=0
    extra_radius:int=0
    extra_squads:int=0
    fractions:dict=field(default_factory=dict)
    musou_draws:int=0
    normal_interval:int=INTERVAL
    rock_targets:set=field(default_factory=set)

class Skills:
    """Battle-clock effects independent of SM5's optional native AI animations."""
    def __init__(self):
        self.reactions=Reactions()
        self.last=None
        self.casts={}
        self.shield=set()
        self.hits={}
        self.report={}
        self.rolls={}
        self.activated={}
        self.next_hit={}
        self.defenders={}
        self.special_hits=set()
        self.rock_hits=set()
        self.rock_origins={}
        self.rounding={}
        self.troop_pulses={}
        self.next_troop={}
        self.native_losses=set()
        self.intercepts={}
        self.totals={SPECIAL:0,MUSOU:0,'命中':0,'免傷':0}

    def draw_special(self,token,q,number,window,modifier=0):
        return roll((token,'special'),q.team,q.role,number)<special_chance(TIER.get(q.role,0),window,modifier,role=q.role)

    def step(self,frame,groups,cmd,tactics,token,retreat=(),gates=None,*,native_charge=()):
        if self.last is not None and frame<self.last:self.__init__()
        dt=0 if self.last is None else frame-self.last
        self.last=frame
        self.native_losses=set()
        self.battle=tactics.battle
        tactics.reactions=self.reactions
        self.reactions.withdrawing=tactics.withdrawing
        # A native wind-up observed just as the retreat starts must not
        # cancel incoming blows or keep the formation casting.
        retreat=tactics.withdrawing.union(retreat)
        if retreat:native_charge={j for j in native_charge if j in groups and groups[j].owner not in retreat}
        # Union the live animation with simulated preparation before choosing
        # any victims. A native animation must never create a second cast.
        self.shield=set(native_charge)
        self.hits={}
        self.report={}
        self.defenders={}
        self.special_hits=set()
        self.rock_hits=set()
        self.rock_origins={}
        self.rounding={}
        self.troop_pulses={}
        self.next_troop={k:v for k,v in self.next_troop.items() if frame<v}
        targets={}
        self.rolls={k:v for k,v in self.rolls.items() if frame<v[0]}
        self.activated={k:v for k,v in self.activated.items() if frame<v}
        self.next_hit={k:v for k,v in self.next_hit.items() if frame<v}
        busy=set()
        options={}
        suppressed=getattr(cmd,'no_attack',())
        linked=squad_targets(groups,cmd,retreat)
        # A close detachment may supply a real combat target even when the
        # general's own target is blank. Include active charge/release frames.
        if any(q.role in ARMY_RULES for q in getattr(tactics,'passive_generals',tactics.generals)):
            extra=set(native_charge)
            for q in tactics.generals:
                c=self.casts.get((q.team,q.role))
                if c and c.phase and frame<c.end and dt<=120:extra.add(q.slot)
                if q.role in ARMY_RULES and q.slot not in self.battle.engaged:
                    d=skill_target(q,groups.get(q.target),linked)
                    if d and d.owner not in cmd.concealed and unobstructed(cmd,gates,(q.x/1000,q.z/1000),d):
                        extra.update((q.slot,d.slot))
            tactics.army=ArmyTraits(tactics,tactics.special,extra,set(retreat).union(cmd.concealed))
        # Opposing generals actually attacking this officer can suppress a
        # cast even when the officer is occupied with a different target.
        incoming={}
        for links in linked.values():
            for a,victim in links:
                if a.slot not in tactics.effective or a.owner in tactics.inactive:continue
                amount=tactics.effective[a.slot].suppress
                if amount and unobstructed(cmd,gates,(a.x/1000,a.z/1000),victim):
                    incoming[victim.slot]=max(incoming.get(victim.slot,0),amount)
        for q in groups.values():
            if not is_general(q) or q.role not in LABELS:continue
            key=q.team,q.role
            if key in busy:continue
            busy.add(key)
            direct=groups.get(q.target)
            d=skill_target(q,direct,linked)
            # A real attack on soldiers also qualifies. Never cast merely
            # because an idle squad is in the area.
            if (not d and direct and q.count and direct.team!=q.team and direct.count
                    and not is_officer(direct) and soldier_count(direct)
                    and abs(q.y-direct.y)<=1400 and hypot(q.x-direct.x,q.z-direct.z)<=q.reach):
                d=direct
            if d and (d.owner in cmd.concealed or not unobstructed(cmd,gates,(q.x/1000,q.z/1000),d)):d=None
            # A verified native lock can be the only opponent in a duel.
            # P1 never joins groups, the AI cast roster or simulated hit totals.
            hero=getattr(cmd,'player_officer',None)
            if (hero is not None and q.slot in getattr(cmd,'hero_contacts',())
                    and q.team!=hero.team and not (d and d is direct)):
                d=hero
            if q.owner in retreat or q.owner in suppressed:d=None
            if d and d is not hero:targets[q.slot]=d
            tier=TIER.get(q.role,0)
            c=self.casts.setdefault(key,Cast())
            local=cmd.nearby[q.slot]
            r,aid,army,m,boost,penalty,locked=activation_rates(
                q,d,direct,cmd,tactics,incoming,retreat,suppressed)
            modifier=boost-penalty
            line=getattr(cmd,'line',{}).get(q.slot)
            engaged=bool(not locked and d and (d is hero or not line or line[2]>0))
            if locked or dt>120:
                c.phase=''
                c.engaged=False
                c.end=0
            if c.phase==PREP and frame>=c.end:
                c.phase=MUSOU
                c.end+=bound(3+r.burst,2,4)*FPS
            if frame>=c.end:c.phase=''
            if engaged and not c.number and c.remaining==FIRST and c.opening==FIRST and not c.engaged:
                c.opening=c.remaining=bound(FIRST+(r.first-self.battle.get(q,'prepare'))*FPS,2*FPS,5*FPS)
            elapsed=dt if engaged and c.engaged else 0
            c.remaining-=elapsed
            c.engaged=engaged
            musou=False
            if engaged and c.remaining<=0:
                c.musou_draws+=1
                for key1 in ('swift','hesitant'):tactics.reaction(q,key1,True)
                key1=formation(d)
                if key1 not in self.rolls:
                    self.rolls[key1]=(frame+INTERVAL,roll(token,d.team,d.owner,frame))
                musou=self.rolls[key1][1]<m and is_officer(d) and d is not hero
            if engaged and c.remaining<=0:
                for key1 in ('pursuit','hesitation'):tactics.reaction(q,key1,True)
                slow=max(tactics.reaction(q,'delay',True),tactics.reaction(q,'hesitate',True))
                if tactics.reaction(q,'shout',True):slow=0
                shift=slow-tactics.reaction(q,'advance',True)
                c.normal_interval=INTERVAL+bound(shift,-4,4)*FPS
                c.remaining+=c.normal_interval
                window=INTERVAL if c.number else c.opening
                c.number+=1
                if ((SKILL_TYPES.get(q.role)==FIRE and (q.team,q.owner) in tactics.gold.fire) or
                        self.draw_special(token,q,c.number,window,modifier)):
                    c.pending.append(frame)
            if (engaged and not c.phase and (c.pending or musou)
                    and formation(d) not in self.activated
                    and not (c.pending and frame<c.fire_end)):
                target=formation(d)
                kind=SPECIAL if c.pending else MUSOU
                # A busy target defers a success. Chance modifiers affect
                # the roll once, never a second time during scheduling.
                strength=(special_power(q.role,r) if c.pending else
                          power(kind,r,tier=tier)*(1.+musou_might(q,d,cmd))*(1.+fierce(q,d)))
                rank=(bool(c.pending),-c.pending[0] if c.pending else 0,
                      strength,-c.special-c.musou,-q.slot)
                if target not in options or rank>options[target][0]:
                    options[target]=rank,q.slot,c,kind,r,d
            if c.phase==PREP:self.shield.add(q.slot)
            if (engaged and d is not hero and is_officer(d) and c.phase==MUSOU and frame>=c.ready
                    and formation(d) not in self.next_hit):
                own,ally=tactics.parts(q,'fervor')
                fervor=own+max(ally,5 if 16 in army else 0)
                if fervor:r=replace(r,musou_power=r.musou_power+fervor)
                bonus=musou_might(q,d,cmd)
                amount=power(c.phase,r,tactics.reduce_skill(c.phase,q,d),tier)*(1.+bonus)*(1.+fierce(q,d))
                self.defenders[d.slot]=formation(d)
                if amount>self.hits.get(d.slot,(0,))[0]:
                    self.hits[d.slot]=(amount,c,q.slot)
                    # Army support, traits and wards can all give fractional
                    # damage even without 猛將. Whole hits leave any earlier
                    # remainder intact. Only applied() commits a paid pulse.
                    if not d.active&1 and amount!=round(amount):
                        key=('musou',d.key)
                        exact=amount+c.fractions.get(key,0.)
                        self.rounding[d.slot]=(key,round(exact),exact-round(exact))
                    else:self.rounding.pop(d.slot,None)
            gold=tactics.gold.changes.get(q.slot,{})
            if locked:gold={'一心':gold['一心']} if '一心' in gold else {}
            self.report[q.slot]=dict(role=q.role,owner=q.owner,team=q.team,sub=q.sub,
                phase=c.phase,end=c.end if c.phase else 0,musou=round(m,2),withdrawing=q.owner in retreat,
                special=(100. if SKILL_TYPES.get(q.role)==FIRE and (q.team,q.owner) in tactics.gold.fire
                         else round(special_chance(tier,modifier=modifier,role=q.role),4)),
                minutes=round(SPECIAL_MINUTES[tier]*100/(100+modifier)/special_rate(ratings(q.role)[2]),2),
                special_intellect=round(special_rate(ratings(q.role)[2]),4),
                special_boost=boost,special_penalty=penalty,draws=c.number,musou_draws=c.musou_draws,queued=len(c.pending),
                threat=surrounded(local),
                fort=tactics.station.get(q.slot),immune=aid.immune or bool(r.unshaken),
                uses=(c.musou,c.special),hits=c.hits,tier=tier,skill=SKILL_TYPES[q.role],
                special_hits=c.special_hits,troop_hits=c.troop_hits,soldier_damage=round(c.soldier_damage,2),
                last_special=c.last_special,
                skill_seconds=tactics.skill_duration(q,r),
                skill_power=round(special_power(q.role,r),3),
                gold=gold,
                bonuses=self.battle.officers.get(q.slot,{}) if not locked else {},ring=q.slot in self.battle.ring,
                eligible=self.battle.eligible.get(q.slot,[]))
            tactics.army.report(q,self.report[q.slot])
        # Resolve simultaneously, independent of actor order. Respect the
        # defender cooldown without sharing a special draw between casters.
        for target,(_,slot,c,kind,r,d) in options.items():
            self.activated[target]=frame+INTERVAL
            self.totals[kind]+=1
            if kind==MUSOU:
                c.phase=PREP
                c.end=frame+CHARGE
                c.musou+=1
                self.shield.add(slot)
            else:
                c.pending.pop(0)
                self.report[slot]['queued']=len(c.pending)
                c.phase=SPECIAL
                c.fractions={k:v for k,v in c.fractions.items() if k[0]=='musou'}
                c.special+=1
                c.fire_request=-1
                c.fire_end=0
                # Choose one route per roll. Streaming a model into view
                # later must never grant a second native activation.
                src=groups[slot]
                c.started=frame
                c.rock_targets.clear()
                c.remote=offscreen(src) or offscreen(d)
                c.fire_site=c.fire_forest=None
                c.forest_clock=()
                if self.report[slot]['skill']==FIRE:
                    site=tactics.sites.get(slot)
                    if site==tactics.sites.get(d.slot):c.fire_site=site
                    # Keep the ignition cell, not the initial target or the
                    # caster's later position. Native confirmation can replace it.
                    if site is None:c.fire_forest=forest_id(tactics.scene,src.x,src.z)
                    c.fire_power=bound(r.skill_power,0,50)
                    if c.remote:c.remote_fires+=1
                field_cast=c.remote and c.fire_site is None and c.fire_forest is None
                c.field_end=frame+self.report[slot]['skill_seconds']*FPS
                c.end=frame+tactics.skill_duration(src,r,field=field_cast,consume=True)*FPS
                shorten=tactics.reaction(src,'disarm',True)*FPS
                if shorten:
                    c.end=max(frame+3*FPS,c.end-shorten)
                    c.field_end=max(frame+3*FPS,c.field_end-shorten)
                    self.report[slot]['skill_seconds']=(c.field_end-frame)//FPS
                c.extra_radius=tactics.reaction(src,'reach')*100
                c.extra_squads=tactics.reaction(src,'spread')
                c.impact=(d.x,d.y,d.z,d.key,groups[slot].key)
                c.troop_ready=frame+1
            c.ready=frame+1
            self.report[slot].update(phase=c.phase,end=c.end,uses=(c.musou,c.special))
        for slot,row in self.report.items():
            q=groups[slot]
            c=self.casts[q.team,q.role]
            if c.phase==SPECIAL and row['skill']!=FIRE:
                row['skill_seconds']=(c.end-c.started)//FPS
            if row['skill'] not in ('神速','強襲'):
                extra=c.extra_radius if c.phase==SPECIAL else tactics.reaction(q,'reach')*100
                spread=c.extra_squads if c.phase==SPECIAL else tactics.reaction(q,'spread')
                if extra or spread:
                    radius,limit,_=special_area_stats(q.role)
                    row.update(radius=min(2400,radius+extra),
                               squads=AUTO_TARGETS if row['skill']=='落石' else min(4,limit+spread))
            if row['skill']==FIRE:
                active=c.phase==SPECIAL and bool(c.impact) and c.impact[-1]==q.key
                # A pending cast can leave view while the actor is busy.
                # Once requested, even a delayed native action owns the roll.
                if active and not c.remote and c.fire_request<0 and c.fire_confirmed<c.special:
                    d=groups.get(c.impact[3][1])
                    if offscreen(q) or (d and d.key==c.impact[3] and offscreen(d)):
                        c.remote=True
                        c.remote_fires+=1
                        if c.fire_site is None and c.fire_forest is None:
                            c.end=c.field_end
                            row['end']=c.end
                row.update(fires=c.fires,remote_fires=c.remote_fires,remote_fire=active and c.remote,
                           fire_pending=active and not c.remote and c.fire_confirmed<c.special,
                           base_cap=BASE_FIRE_CAP[row['tier']])
                if not row['remote_fire']:continue
            if c.phase!=SPECIAL or not c.impact:continue
            self.special_area(q,c,groups,cmd,tactics,gates,row,targets.get(slot))
        if getattr(cmd,'player_opportunities',None) is not None:
            cmd.player_opportunities.step(self,frame,cmd,tactics,gates,incoming,retreat,suppressed)
        for slot in native_charge:
            if slot in self.report:self.report[slot]['native_charge']=True
        # Simultaneous rolls are resolved after gathering active strikes.
        # Cancel every candidate against an officer entering preparation.
        for slot in self.shield:
            self.hits.pop(slot,None)
            self.special_hits.discard(slot)
            self.defenders.pop(slot,None)
        for key in self.casts.keys()-busy:
            c=self.casts[key]
            c.phase=''
            c.engaged=False
        # Damage above has already been priced. A ward acquired during
        # this frame's reactions must survive for the next eligible hit.
        self.intercepts={}
        for slot in self.hits:
            ward='nerves' if slot in self.special_hits else 'shelter'
            if tactics.reaction(groups[slot],ward):
                self.intercepts[slot]=(groups[slot],ward)
        self.reactions.update(frame,tactics,self,cmd,targets,retreat)
        # 威震華夏 begins on release, after the initial formation snapshot.
        if self.reactions.windows:cmd.refresh_attack_windows()

    def late_area(self,q,c,groups,cmd,tactics,gates,row,paid=()):
        # Native confirmation and prepared effects occur after normal draws.
        self.special_area(q,c,groups,cmd,tactics,gates,row,None,paid=paid)
        for slot,(_,cast,_) in self.hits.items():
            if cast is not c:continue
            self.intercepts.pop(slot,None)
            if tactics.reaction(groups[slot],'nerves'):
                self.intercepts[slot]=(groups[slot],'nerves')

    def special_area(self,q,c,groups,cmd,tactics,gates,row,direct,*,paid=()):
        x,y,z,target,source=c.impact
        if q.key!=source:return
        skill=row['skill']
        # A prepared trap uses its own area, power and budget. It shares the
        # ordinary hit path, including wards and per-formation cooldowns.
        radius,limit,damage=EFFECTS[skill]
        scale=row.get('trap_scale',1.)
        budget=row.get('trap_budget')
        def trap_factor(unit):
            if 'trap_scale' not in row:return 1.
            key=unit.team,unit.owner
            if skill==FIRE and key in tactics.gold.prepared_immune:return 0.
            return tactics.gold.traps.get(key,1.)
        if skill not in ('神速','強襲'):
            radius=min(2400,radius+c.extra_radius)
            limit=min(4,limit+c.extra_squads)
        forest=skill==FIRE and c.fire_site is None and c.fire_forest is not None
        base=skill==FIRE and (c.fire_site is not None or forest)
        if not base:
            scorch=row['trap_scorch'] if 'trap_scorch' in row else tactics.reaction(q,'scorch')
            damage=min(65,round(damage*scale*(100+min(25,scorch))/100))
        if base:
            # Fixed slices of one ignition. A missed second, a changed
            # target or a newly loaded actor cannot refill the budget.
            start,end=c.forest_clock or (c.started,c.end)
            ticks=(end-start)//FPS
            tick=(self.last-start)//FPS
            if not 0<=tick<ticks:return
            if forest:row.update(fire_forest=c.fire_forest,forest_end=end)
            ward=tactics.fire_ward(c.fire_site,1-q.team)
            damage=burn_slice(row['tier'],ticks,tick,ward=ward,budget=budget)
            limit=len(groups)
            row.update(fire_site=c.fire_site,fire_ward=ward,fire_power=c.fire_power)
        if skill in ('神速','強襲'):
            if not direct:return
            x,y,z,target=direct.x,direct.y,direct.z,direct.key
        if self.last<min(c.ready,c.troop_ready):return
        center=(x/1000,z/1000)
        victims=[]
        squads={}
        for d in groups.values():
            if (not d.count or d.team==q.team or d.owner in cmd.concealed or
                d.slot in self.shield or not forest and abs(d.y-y)>1400):continue
            distance=hypot(d.x-x,d.z-z)
            if forest:
                # Connected canopy carries a burn over uneven ground. The
                # effect never reaches a fort, clearing or another forest.
                if d.slot in tactics.sites or forest_id(tactics.scene,d.x,d.z)!=c.fire_forest:continue
            elif base:
                if tactics.sites.get(d.slot)!=c.fire_site:continue
            elif distance>radius:continue
            if not forest and not unobstructed(cmd,gates,center,d):continue
            key=formation(d)
            if skill in ('神速','強襲') and (d.owner!=target[0] or
                    abs(q.y-d.y)>1400 or hypot(q.x-d.x,q.z-d.z)>q.reach or
                    not unobstructed(cmd,gates,(q.x/1000,q.z/1000),d)):continue
            if soldier_count(d) and (key,True) not in paid:
                if (self.last>=c.troop_ready and key not in self.next_troop and
                        (d.active & ~int(is_officer(d)) or not d.active and 0<d.reserve<=d.capacity<=1000000)):
                    rank=(d.owner!=target[0],d.key!=target,distance,d.slot)
                    if key not in squads or rank<squads[key]:squads[key]=rank
            if not is_officer(d) or (key,False) in paid:continue
            if key in self.next_hit:continue
            hp=d.observed if d.active&1 else d.hp
            if hp is None or hp<=11 or not d.active&1 and d.actor!=slots_tc.EMPTY:continue
            # Prefer a nearby general over a deputy in the targeted formation.
            victims.append((d.owner!=target[0],not is_general(d),bool(d.sub),d.key!=target,distance,d.slot))
        if skill=='落石' and getattr(c,'origin',None) is None:
            # Reserve at most two independent formations for the whole cast.
            # Officers and their soldiers share a place, even across streaming
            # transitions. A formation that leaves the impact area cannot be
            # replaced by a third one. Paid traps retain the per-pulse rules.
            from stratagems import followers
            attached=followers(getattr(tactics,'scene',None))
            def parent(j):
                owner=groups[j].owner
                return attached.get(owner,owner)
            if len(c.rock_targets)<AUTO_TARGETS:
                candidates=list(squads.values())
                if self.last>=c.ready:candidates.extend(victims)
                priority=attached.get(target[0],target[0])
                ranks={(parent(v[-1])!=priority,v[-2],parent(v[-1])) for v in candidates}
                for _,_,owner in sorted(ranks):
                    c.rock_targets.add(owner)
                    if len(c.rock_targets)>=AUTO_TARGETS:break
            victims=[v for v in victims if parent(v[-1]) in c.rock_targets]
            squads={k:v for k,v in squads.items() if parent(v[-1]) in c.rock_targets}
            limit=AUTO_TARGETS
        for *_,j in sorted(squads.values())[:limit]:
            if skill==FIRE and fireproof(tactics,groups[j]):continue
            key=formation(groups[j])
            prior=self.troop_pulses.get(key)
            cover=0 if base else min(35,tactics.reaction(groups[j],'canopy'))
            if base:
                local_ward=tactics.fire_ward(c.fire_site,1-q.team,groups[j])
                amount=burn_slice(row['tier'],ticks,tick,ward=local_ward,budget=budget)
            else:
                if j in tactics.battle.protected:cover=max(cover,ARRAY_WARD)
                if skill==FIRE:cover=max(cover,tactics.gold.fire_guard.get((groups[j].team,groups[j].owner),0))
                amount=damage*(100-cover)/100
            amount=round(amount*trap_factor(groups[j]))
            if not amount:continue
            if not prior or amount>prior[0]:self.troop_pulses[key]=(amount,j,q.slot,c)
        if not victims or self.last<c.ready:return
        # Field skills hit one officer. A burning fort can hit one per
        # hostile formation, subject to the same shared defender cooldown.
        seen=set()
        for *_,j in sorted(victims):
            d=groups[j]
            key=formation(d)
            if key in seen:continue
            seen.add(key)
            reduction=tactics.reduce_skill(SPECIAL,q,d,skill=skill)
            if reduction==100:
                # An immune target still absorbs the single field strike.
                if not base:break
                continue
            amount=(burn_slice(row['tier'],ticks,tick,c.fire_power,
                               max(tactics.fire_ward(c.fire_site,1-q.team,d),reduction),budget=budget) if base else
                    special_power(q.role,getattr(c,'prepared_rule',None) or tactics.resolve(q,d),
                                  reduction,skill=skill)*scale)
            amount*=trap_factor(d)
            if not amount:continue
            if self.hits.get(j,(0,))[0]<amount:
                self.hits[j]=(amount,c,q.slot)
                if not base and not d.active&1:
                    # Carry fractions only between successful pulses on the
                    # same distant victim. Otherwise 4.4 always rounds to 4.
                    exact=amount+c.fractions.get(d.key,0.)
                    self.rounding[j]=(d.key,round(exact),exact-round(exact))
                else:self.rounding.pop(j,None)
                self.special_hits.add(j)
                self.defenders[j]=key
            if not base:break

    def troop_damage(self,q):
        hit=self.troop_pulses.get(formation(q))
        return hit[0] if hit and hit[1]==q.slot else 0

    def rock_hit(self,source,slot,cast):
        key=source,slot,cast.started
        self.rock_hits.add(key)
        if getattr(cast,'origin',None) is not None:self.rock_origins[key]=cast.origin

    def troop_applied(self,q,loss):
        key=formation(q)
        _,slot,source,c=self.troop_pulses[key]
        if slot!=q.slot or loss<=0:return
        if getattr(c,'betrayal',False):
            c.soldier_damage+=loss
            return
        row=getattr(c,'prepared',None) or self.report[source]
        if row.get('skill')=='落石':
            self.rock_hit(source,slot,c)
        if key not in self.next_troop:c.troop_hits+=1
        self.next_troop[key]=c.troop_ready=self.last+FPS
        c.soldier_damage+=loss
        row.update(troop_hits=c.troop_hits,soldier_damage=round(c.soldier_damage,2))

    def applied(self,slot,role=None,loss=0):
        if slot in self.shield:self.totals['免傷']+=1
        elif slot in self.hits:
            _,cast,source=self.hits[slot]
            if getattr(cast,'betrayal',False):
                cast.officer_damage+=loss
                return
            row=getattr(cast,'prepared',None) or self.report[source]
            if loss>0 and slot in self.special_hits and row.get('skill')=='落石':
                self.rock_hit(source,slot,cast)
            if slot in self.intercepts:
                recipient,ward=self.intercepts.pop(slot)
                self.reactions.get(self.last,recipient,ward,True)
            cast.ready=self.last+FPS
            self.next_hit[self.defenders[slot]]=self.last+FPS
            cast.hits+=1
            if slot in self.rounding:
                key,expected,carry=self.rounding[slot]
                if loss==expected:cast.fractions[key]=carry
            if slot in self.special_hits:
                cast.special_hits+=1
                cast.last_special=(role,round(loss,2),self.last)
                row.update(special_hits=cast.special_hits,last_special=cast.last_special)
            row['hits']=cast.hits
            self.totals['命中']+=1
