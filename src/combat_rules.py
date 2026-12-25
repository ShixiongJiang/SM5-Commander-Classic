"""Commander-mode formation combat in game time. The camera is intentionally absent."""
import actor_layout as slots_tc
from dataclasses import dataclass, replace
import damage_share
from duel_rules import pressure as decision_pressure, style as decision_style
from balance import (OFFICER_HP_MULTIPLIER,is_deputy,is_general,is_officer,soldier_count,level,soften_defense,contact_roster,
                     brace_chance,BRACE_RECOVERY,AVOIDANCE_LIMIT,ratings,factor,SUPPORT_RADIUS,SUPPORT_HEIGHT)
from random import random
from math import hypot,floor,ceil,dist
from struct import Struct
from balance import RANGED, troop_type, unshared_point
from collections import defaultdict,deque
from personality import TIER
from gold_fire import fireproof
from specialties import LastStand,challengers,unrivalled_block,UNRIVALLED_BLOCK_LIMIT,PARRY,exchange_bonus,might,officer_base,ARRAY_WARD,fierce

def native_finish(hp):
    """The game owns the last 1% on the common 1000-point bar."""
    return round(hp)<=10

def native_ward(cmd,q,actor,*,officer=False):
    """Direct enemy flames only. Fort ticks use the per-ignition limit."""
    if actor not in getattr(cmd,'native_pillars',()):return 0.
    caster=cmd.native_pillars[actor]
    tactics=getattr(cmd,'tactics',None)
    if officer and caster and tactics:
        from skills import SPECIAL,FIRE
        return tactics.reduce_skill(SPECIAL,caster,q,skill=FIRE)/100.
    if fireproof(tactics,q):return 1.
    gold=getattr(tactics,'gold',None)
    ward=gold.fire_guard.get((q.team,q.owner),0) if gold else 0
    if q.slot in getattr(getattr(cmd,'battle',None),'protected',()):ward=max(ward,ARRAY_WARD)
    return max(ward,min(35,tactics.reaction(q,'canopy')) if caster and tactics else 0)/100.

@dataclass(frozen=True)
class Group:
    slot:int
    owner:int
    team:int
    role:int
    sub:int
    spirit:int
    x:float
    y:float
    z:float
    count:int
    full:int
    target:int
    reach:int
    leader:bool
    hp:int
    actor:int
    active:int
    kind:int=0
    reserve:int=0
    capacity:int=0
    observed:float|None=None
    yaw:float=0.
    script_power:int=0
    assault:bool=False
    node:int=0
    aux_guard:bool=False
    @property
    def key(self):return self.owner,self.slot,self.role

# The normal scenario ceiling is unchanged. A validated 突擊 adds one local level.
NEUTRAL_SPIRIT=2
SCRIPT_SPIRIT=3
ATTACK=(.60,.82,1.,1.23,1.55)
DEFENSE=(.68,.85,1.,1.19,1.43)
# Spirit keeps its existing weights. Morale is a separate symmetric
# multiplier so even a scripted spirit boost cannot amplify its ceiling.
ATTACK_WEIGHT=.90
DEFENSE_WEIGHT=.25*ATTACK_WEIGHT
MORALE_GAP=400
MORALE_ADVANTAGE=.60
# For equal units the two-way damage ratio is (A_high * D_high) /
# (A_low * D_low). Split its log equally between sides, then 4:1
# between attack and defense. Each side's multipliers are reciprocal.
_ATTACK_SHARE=.5*ATTACK_WEIGHT/(ATTACK_WEIGHT+DEFENSE_WEIGHT)
_DEFENSE_SHARE=.5-_ATTACK_SHARE

def morale_factors(delta):
    gap=min(abs(delta),MORALE_GAP)
    ratio=1.+MORALE_ADVANTAGE*gap/MORALE_GAP
    if delta<0:ratio=1./ratio
    return ratio**_ATTACK_SHARE,ratio**_DEFENSE_SHARE

def factors(team,spirit,morale,script_power=0,assault=False,*,one_heart=False):
    if assault:
        spirit=min(spirit,SCRIPT_SPIRIT+int(script_power==SCRIPT_SPIRIT))
    elif spirit!=SCRIPT_SPIRIT or script_power!=SCRIPT_SPIRIT:
        spirit=min(NEUTRAL_SPIRIT,spirit)
    attack,defense=morale_factors(morale[team]-morale[1-team])
    attack*=1.+ATTACK_WEIGHT*(ATTACK[spirit]-1.)
    spirit_defense=1.+DEFENSE_WEIGHT*(DEFENSE[spirit]-1.)
    # Apply before multiplication so a positive spirit or morale bonus
    # cannot hide the penalty from the other source.
    if one_heart:
        defense=soften_defense(defense)
        spirit_defense=soften_defense(spirit_defense)
    defense*=spirit_defense
    return attack,defense

def victim(q):return (q.owner,q.slot) if q.sub else q.owner

def actor_power(cmd,q,mods,role,officer,raw,morale,*,member=None):
    """Apply the same multiplier curves as distant combat, after initialization."""
    am,dm=factors(q.team,q.spirit,morale,q.script_power,q.assault,
                  one_heart=(q.team,q.owner) in cmd.one_heart)
    ready=cmd.readiness(q)
    damage=cmd.attack_factor(q,mods,officer=officer,role=role,am=am,member=member)
    atk,defense=raw
    return (max(1.,atk*damage*ready),
            max(1.,defense*cmd.armor_factor(q,officer=officer,dm=dm,role=role)))

# Keep the space occupied by a soldier independent of their damage contribution.
FRONTAGE_SHARE=.05575
SOLDIER_SHARE=.015
REFERENCE=1.+20*SOLDIER_SHARE
LIGHT_HIT=10.  # 1% of the bar per contributing squad, before mod caps
AMBUSH_LIMIT=19.  # bounds the extra surprise burst on each target
AMBUSH_STRENGTH=.994
# The longer stun supplies most of the advantage. Taper the extra confirmed
# hit for archers and mixed formations to keep 30 vs 100 close in both views.
AMBUSH_RANGED_WEIGHT=.93
AMBUSH_RANGED_CURVE=.522
AMBUSH_SOLDIERS=30
SOLDIER_LIMIT=6000.  # special troop skill pulses only
OFFICER_FREE=3
MELEE_FREE=3
OFFICER_REACH=400
MELEE_REACH=800
OFFICER_DECAY=.80
MELEE_DECAY=.118

def crowd_factor(count,limit,*,melee=False):
    """Per attacker. Total power grows as n**(1-decay) beyond the limit."""
    if count<=limit:return 1.
    return (limit/count)**(MELEE_DECAY if melee else OFFICER_DECAY)


def shared_efficiency(bands,limit,*,melee=False):
    """Apply the same reduction to everyone in a category.

    Compute total strength by marginal contributions, strongest first.
    A weak reinforcement can therefore never subtract raw attack strength.
    Repartition the total proportionally, so even the first attacker loses
    efficiency. A band is (unscaled power per body, number of bodies).
    """
    n=sum(size for power,size in bands)
    if n<=limit:return 1.
    if len(bands)==1 or all(v==bands[0][0] for v,_ in bands):
        return crowd_factor(n,limit,melee=melee)
    before=used=raw=effective=0.
    for power,size in sorted(bands,reverse=True):
        used+=size
        after=used*crowd_factor(used,limit,melee=melee)
        effective+=(after-before)*power
        raw+=size*power
        before=after
    return effective/raw if raw else 1.

_XYZ=Struct('<fff')

def melee_snapshot(cmd,rows,ab,gates):
    """Use this tick's validated actor rows. Never reuse a previous body slot."""
    bodies={}
    for slot,q,k,ident,_ in rows:
        point=_XYZ.unpack_from(ab,slot*728+20)
        x,y,z=point
        if 0<x<96000 and 0<z<96000 and -20000<y<40000:
            bodies.setdefault(q.slot,{})[k]=(point,troop_type(ident[2]))
    hero=getattr(cmd,'player_officer',None)
    if hero is not None and hero.world_y is not None:
        bodies[hero.slot]={0:((hero.x,hero.world_y,hero.z),hero.role)}
    cmd.melee_bodies=bodies
    cmd.melee_gates=gates
    cmd.attacker_scales=None

def close_attackers(cmd,a,d,melee):
    # Native body height is absolute. Squad height is relative to the
    # terrain, so never compare the two across a camera boundary.
    bodies=getattr(cmd,'melee_bodies',{})
    active=bodies.get(a.slot)
    victim=bodies.get(d.slot,{}).get(0)
    gates=getattr(cmd,'melee_gates',None)
    def close(pos,limit):
        end=victim[0] if victim and active else (d.x,d.y,d.z)
        if active and not victim:pos=(pos[0],a.y,pos[2])
        gap=dist(pos,end)
        if not gap<=min(limit,a.reach):return False
        if gates is not None and gap:
            from vision import gate_limit, clear_path
            start=pos[0]/1000,pos[2]/1000
            finish=end[0]/1000,end[2]/1000
            grid=cmd.scene.grid
            if gate_limit(grid,gates,start,finish)!=1. or not clear_path(grid,*start,*finish,gap/1000):
                return False
        return True
    officer=is_officer(a)
    if not active:
        center=a.x,a.y,a.z
        return (officer and close(center,OFFICER_REACH),
                melee if melee and close(center,MELEE_REACH) else 0.,None)
    chief=officer and 0 in active and close(active[0][0],OFFICER_REACH)
    # Do not project a visible squad leader's position onto every soldier.
    members={k for k,(pos,role) in active.items() if (k or not officer)
             and 350<=role<375 and role not in RANGED and close(pos,MELEE_REACH)}
    return chief,len(members),members

def frontage(groups,cmd=None):
    """Assign independent outgoing factors by target slot. No HP-pool modifier."""
    loads=defaultdict(float)
    links={}
    officers=defaultdict(list)
    infantry=defaultdict(list)
    close={}
    if cmd:
        cmd.attacker_scales={}
        cmd.melee_members={}
        # Set the personal attack before measuring frontage and actor stats.
        cmd.unrivalled=challengers(groups,cmd)
    inactive=getattr(getattr(cmd,'tactics',None),'inactive',())

    # A native lock competes for the same attack space as an NPC. Never
    # send that contact to rates(), which would invent a second hit.
    participants=contact_roster(groups,cmd)
    native_links={}
    for a in participants.values():
        d=participants.get(a.target)
        if (not d or not d.count or not a.count or a.team==d.team or
                not level(cmd,a,d) or hypot(a.x-d.x,a.z-d.z)>a.reach or
                (cmd and cmd.locked(a))):continue
        if a.owner in inactive or (cmd and a.owner in cmd.concealed):continue
        size=int(is_officer(a))+soldier_count(a)*FRONTAGE_SHARE
        if cmd and a.slot in getattr(cmd,'line',{}):
            _,_,melee,fire,*_=cmd.line[a.slot]
            bows=cmd.ranged_fraction(a)
            size=melee*int(is_officer(a))+soldier_count(a)*FRONTAGE_SHARE*((1-bows)*melee+bows*fire)
        if size<=0:continue
        if a.slot not in groups or d.slot not in groups:
            native_links[a.slot]=d.slot
        else:
            k=d.team,d.owner
            loads[k]+=size/(1.+20*FRONTAGE_SHARE)
            links[a.slot]=d.slot
        if cmd:
            melee=soldier_count(a)*(1.-cmd.ranged_fraction(a))
            chief,near,members=close_attackers(cmd,a,d,melee)
            close[a.slot]=chief,near,melee,members
            if chief:officers[d.slot].append((cmd.attack(a),1))
            if near>0:infantry[d.slot].append((cmd.melee_power(a),near))
    if cmd:
        power_links=links | native_links if native_links else links
        factors={j:(shared_efficiency(officers[j],OFFICER_FREE),shared_efficiency(infantry[j],MELEE_FREE,melee=True))
                 for j in set(power_links.values())}
        rotation=getattr(getattr(cmd,'battle',None),'guard_rotation',{})
        for i,j in power_links.items():
            chief,near,total,members=close[i]
            general,scale=factors[j]
            scale+=(1.-scale)*rotation.get(i,0)/100.
            # Price only the close fraction in aggregate combat. Visible
            # actors below receive either their own full penalty or none.
            if members is not None:cmd.melee_members[i]=members,scale
            fraction=min(1.,near/total) if total else 0.
            cmd.attacker_scales[i]=general if chief else 1.,1.-(1.-scale)*fraction
    scales=dict.fromkeys(loads,1.)
    return scales,links,dict(loads)

class Window:
    """Rolling 60-frame history for soldiers and per-target ambush accounting."""
    def __init__(self,limit):
        self.limit=limit
        self.history=defaultdict(deque)
    def spent(self,frame,key):
        samples=self.history[key]
        while samples and samples[0][0]<=frame-60:samples.popleft()
        return sum(v for _,v in samples)
    def room(self,frame,key):
        return max(0.,self.limit-self.spent(frame,key))
    def spend(self,frame,key,value):
        if value>0:self.history[key].append((frame,value))

class Soldiers:
    """Only troop skill pulses share an HP allowance. Ordinary hits use outgoing power."""
    def __init__(self):
        self.window=Window(SOLDIER_LIMIT)
        self.previous={}
        self.frame=None
    def start(self,frame,front):
        if self.frame is not None and (frame<self.frame or frame-self.frame>120):self.__init__()
        self.frame=frame
        self.scales,links,_=front
        self.links=links
        self.contact=set(links.values())
        self.old,self.previous=self.previous,{}
    def scale(self,q):
        return self.scales.get((q.team,q.owner),1.) if q.slot in self.contact else 1.
    def limit(self,q,loss,unit=1.):
        key=q.team,q.owner
        room=self.window.room(self.frame,key)
        keep=min(loss,room/unit)
        if unit!=1.:keep=floor(keep+1e-8)
        self.window.spend(self.frame,key,keep*unit)
        return keep
    def rendered(self,slot,q,identity,hp,native=False,cmd=None):
        self.previous[slot]=(identity,hp)
        prev=self.old.get(slot)
        if not prev or prev[0]!=identity:return
        loss=prev[1]-hp
        if loss<=0 or hp<=0:return
        if native and prev[1]<=1000.001:
            ward=native_ward(cmd,q,slot)
            if ward:return hp+loss*ward
        # Ordinary damage already uses the attacking actor's scaled power.
        return None
    def applied(self,slot,hp):
        self.previous[slot]=(self.previous[slot][0],hp)

def engagement(q,cmd,am=1.):
    # Consider only soldiers in this attacking squad, including followers
    # in the officer's own slot. Local bystanders add no direct damage.
    count=soldier_count(q)
    officer=is_officer(q)
    if not cmd:return am*(int(officer)+count*SOLDIER_SHARE)
    personal=cmd.attack(q,am=am) if officer else 0.
    if not count:return personal
    soldiers=cmd.soldier_power(q,am=am)
    return personal+count*SOLDIER_SHARE*soldiers

def officer_modifiers(groups,cmd,links,solo=None,singles=None,might_hits=None):
    """Keep personal bravery and duelling bonuses off soldier hits.

    The second table is only for the engine's unescorted hit normalization.
    In mixed contacts the same multiplier goes into personal instead.
    """
    if not cmd:return {},{}
    by_target=defaultdict(list)
    for i,j in links.items():by_target[j].append(groups[i])
    if solo is not None:
        # A verified player exchange can contain just two squads. Keep
        # 天下無雙's full-field strength only for officers in this exchange.
        solo.update((i,value) for i,value in cmd.unrivalled.items() if i in groups)
    personal,unescorted={},{}
    def fighting(v):
        return is_general(v) and not cmd.locked(v) and (not cmd.battle or v.slot in cmd.battle.active)
    for j,attackers in by_target.items():
        d=groups[j]
        if not is_general(d):continue
        clear=not (cmd.locked(d) or cmd.nearby[j].allies or cmd.nearby[j].enemies or
                   any(not is_general(a) or cmd.nearby[a.slot].allies or cmd.nearby[a.slot].enemies
                       for a in attackers))
        eligible=fighting(d)
        parry=1.
        if eligible and d.role in PARRY:
            power,limit=PARRY[d.role]
            others=max(0,sum(fighting(a) for a in attackers)-1)
            parry+=power*min(others,limit)*ratings(d.role)[1]/100.
        for a in attackers:
            if not is_general(a):continue
            # Count a mutual pair once, regardless of other incoming links.
            skill=0.
            if eligible and fighting(a) and links.get(j)==a.slot:
                skill=exchange_bonus(a.role,d.role)
                if skill and singles is not None:singles[a.slot]=skill
            extra=officer_base(a.role)-1.
            # Price 猛者 in the personal component. Increasing the actor's
            # general attack stat here would also boost a swing into soldiers.
            if fighting(a):
                finish=fierce(a,d)
                if finish:extra=(1.+extra)*(1.+finish)-1.
            # The attack used by engagement already includes 天下無雙.
            if eligible and fighting(a):
                bonus=might(ratings(a.role)[1])
                factor=(1.+bonus+skill)/parry
                if cmd.battle:factor*=1.-cmd.battle.get(a,'volley_suppression')/100.
                if bonus and might_hits is not None:might_hits[a.slot]=bonus
                if clear:
                    if skill or factor!=1.:unescorted[a.slot]=factor
                elif factor!=1.:
                    extra=(1.+extra)*factor-1.
            if extra:personal[a.slot]=extra
    return personal,unescorted

def has_formation(role):
    return TIER.get(role,5)<=4

def formation_guards(groups,cmd,positions=None):
    """Only the commander can receive guard. No formation changes a soldier."""
    from balance import FORMATION_MIN,formation_protection
    if not cmd:return {}
    positions=positions or {}
    troops=defaultdict(list)
    for q in groups.values():
        men=soldier_count(q)
        if men>0 and q.owner not in getattr(cmd,'withdrawing',()):
            x,z=positions.get(q.slot,(q.x,q.z))
            troops[q.team].append((x,z,q.y,men))
    guard={}
    for q in groups.values():
        if q.count<=0 or not is_general(q) or not has_formation(q.role) or cmd.locked(q):continue
        if q.owner in getattr(cmd,'withdrawing',()) or (cmd.battle and q.slot not in cmd.battle.active):continue
        x,z=positions.get(q.slot,(q.x,q.z))
        count=0
        for sx,sz,sy,n in troops.get(q.team,()):
            if abs(q.y-sy)<=SUPPORT_HEIGHT and (x-sx)**2+(z-sz)**2<=SUPPORT_RADIUS**2:
                count+=n
                if count>=FORMATION_MIN:
                    guard[q.slot]=formation_protection(q.role)
                    break
    return guard

def rates(groups,morale,cmd=None,*,forecast=False,interceptable=None,ambush_caps=None,formation_report=None,hit_scale=None,front=None,ambush_hits=None,duel_hits=None,army_hits=None,
          solo=None,exchanges=None,singles=None,might_hits=None,hit_parts=None):
    # One target per subunit. Use the engine's AI engagement, independent of rendering.
    total={}
    if cmd:cmd.escort_parts={}
    scales,links,_=front or frontage(groups,cmd)
    if solo is None:solo={}
    if might_hits is None:might_hits={}
    personal,duels=officer_modifiers(groups,cmd,links,solo,singles,might_hits)
    if formation_report is not None and cmd:
        for slot,amount in cmd.formation_guard.items():
            if slot in formation_report:formation_report[slot]['formation_guard']=round(100*amount,2)
    normal=defaultdict(float)
    # Use the officer-only scale only for unescorted engagements. A
    # confusion penalty in a separate fight must never count as a duel.
    duel_targets={victim(groups[links[i]]) for i in duels}
    unmodified=defaultdict(float)
    owners={}
    contacts={}
    contact_power=defaultdict(float)
    contact_weight=defaultdict(float)
    vitality={}
    ambush={}
    ambush_victims={}
    involved=set()
    for a in groups.values():
        if a.slot not in links:continue
        d=groups[links[a.slot]]
        # A detached squad is not its commanding officer. Only a direct target
        # contributes to that leader's damage allowance and boss protection.
        if not is_officer(d):continue
        atk=factors(a.team,a.spirit,morale,a.script_power,a.assault)[0]
        power=engagement(a,cmd,atk)
        if power<=0:continue
        # A faster opener or a well-timed defense changes effective exchanges
        # in both representations. This scales only the allowed ordinary rate,
        # never the damage of a skill or an individual actor's displayed stats.
        pace=1.
        if (cmd and is_general(a) and is_general(d)
                and a.owner not in cmd.withdrawing and d.owner not in cmd.withdrawing
                and not cmd.locked(a) and not cmd.locked(d)
                and d.slot in links and cmd.ranged_fraction(a)<1.):
            pace=decision_pressure(decision_style(*ratings(a.role)),decision_style(*ratings(d.role)),
                                   soldier_count(a),cmd.ranged_fraction(a))
            power*=pace
        defense=factors(d.team,d.spirit,morale,d.script_power,d.assault,
                        one_heart=cmd is not None and (d.team,d.owner) in cmd.one_heart)[1]
        # Physical participants were counted once in frontage.
        key=victim(d)
        weight=power/(cmd.defense_factor(d,dm=defense) if cmd else defense)
        owners[key]=d.team,d.owner
        # Distant damage arrives as a whole squad's hit. Normalize per
        # attacker so two simultaneous native hits don't each get the sum.
        contacts[key]=contacts.get(key,0)+1
        # A genuine officer exchange has a measured pressure budget on
        # both sides. A stray soldier, indirect hit or idle target does not.
        if (exchanges is not None and cmd and is_general(a) and is_general(d)
                and ((d.slot in links and is_general(groups[links[d.slot]]))
                     or a.slot in might_hits or ((a.slot in solo or d.slot in solo) and not cmd.locked(d)
                         and (not cmd.battle or a.slot in cmd.battle.active and d.slot in cmd.battle.active)))):
            exchanges[d.slot]=exchanges.get(d.slot,0)+1
        if cmd:
            if hit_scale is not None:
                # Preserve the contact-weighted spirit/morale ratio and the
                # defender's posture even when the weak-hit floor wins.
                contact_power[key]+=power if atk==1. else engagement(a,cmd)*pace
                contact_weight[key]+=weight
        # Personal guard applies to all incoming ordinary contributions once.
        if d.slot in solo:weight/=solo[d.slot][2]
        original=weight
        if cmd:
            # The engine combines a leader and followers in one record.
            # Increase only that leader's contribution to this named target.
            if a.slot in personal:
                weight*=1.+personal[a.slot]*cmd.attack(a,am=atk)*pace/power
            if key not in vitality:
                vitality[key]=d
            # Only the confirmed source may spend this contact's pressure
            # while its victim cannot retaliate. No bonus for bystanders.
            e=cmd.confusion.get(d.owner)
            if (e and e.kind in ('埋伏','奇襲','詐謀','石兵') and cmd.locked(d)
                    and (a.owner==e.source_owner or
                         (a.owner in cmd.attached and cmd.attached[a.owner].owner==e.source_owner))
                    and e.source_owner in cmd.officers and cmd.officers[e.source_owner].role==e.source):
                ambush_victims[key]=d
                w,n,ranged=ambush.get(key,(0.,0,0.))
                count=soldier_count(a)
                ambush[key]=(w+weight,n+count,ranged+count*cmd.ranged_fraction(a))
        if key in duel_targets:
            unmodified[key]+=original
            weight*=duels.get(a.slot,1.)
        elif personal:
            normal[key]+=original
        if cmd and is_general(d) and weight>0:
            # Reconstruct damage shares using only the active front. Terrain,
            # parry, role, officer exchanges and ranks have already been priced.
            # Even a general with no 勇 block can have a paid escort.
            parts=cmd.escort_parts.setdefault(d.slot,defaultdict(float))
            if hit_parts is not None and brace_chance(d.role):hit_parts[d.slot]=parts
            if key in duel_targets:
                parts[a.slot]+=weight
            else:
                officer=cmd.attack(a,am=atk)*pace if is_officer(a) else 0.
                troops=max(0.,power-officer)
                soldier_share=original*troops/power
                if officer:parts[a.slot]+=max(0.,weight-soldier_share)
                # A block can stop the followers of one attacking squad,
                # never the combined volley of all squads in the same HP tick.
                if soldier_share:parts['soldiers',a.slot]+=min(weight,soldier_share)
        total[key]=total.get(key,0.)+weight
        involved.update((victim(a),key))
    # Project only after all attackers have supplied their own shares.
    for key,d in vitality.items():
        vitality[key]=cmd.projected_vitality(d) if forecast else cmd.vitality(d)
    for key in total:
        if army_hits is not None and normal.get(key,0) and total[key]!=normal[key]:
            army_hits[key]=total[key]/normal[key]
        if duel_hits is not None and unmodified.get(key,0) and total[key]!=unmodified[key]:
            duel_hits[key]=total[key]/unmodified[key]
        total[key]*=scales[owners[key]]
        if key in ambush:
            weight,n,ranged=ambush[key]
            e=cmd.confusion[owners[key][1]]
            strength=(max(0.,factor(ratings(e.source)[2],1.)-1.)*min(1.,n/AMBUSH_SOLDIERS)
                      if e.kind=='埋伏' else 0.)
            base=15.*weight*scales[owners[key]]/REFERENCE/vitality[key]
            # Ranged troops already get INT damage and cadence. Taper only the
            # extra surprise multiplier by their share of the engaged soldiers.
            share=ranged/max(1,n)
            bonus=AMBUSH_STRENGTH/(1.+(AMBUSH_RANGED_WEIGHT+AMBUSH_RANGED_CURVE*share)*share)
            # A surprise bonus is a direct strike. Budget that bonus from the
            # officer's estimated exposure. The entire ordinary hit is still
            # charged until soldiers actually pay their portion of it.
            exposed=base if forecast else base*vitality[key]/cmd.projected_vitality(ambush_victims[key])
            extra=max(0.,min(AMBUSH_LIMIT,exposed*(1.+bonus))-exposed)
            burst=base+extra
            ordinary=15.*total[key]/REFERENCE/vitality[key]
            if interceptable is not None and ordinary:
                interceptable[key]=ordinary/(ordinary+extra*strength)
            if ambush_caps is not None and strength>0:
                # Only the ambushing source is capped. Keep any independent
                # ordinary contacts, even when they attack this same target.
                ambush_caps[key]=max(AMBUSH_LIMIT,base)+max(0.,ordinary-base)
            total[key]+=max(0.,burst-base)*strength*REFERENCE*vitality[key]/15.
            # The ambushed officer cannot return fire. Even without an INT
            # bonus this is still a verified direct exchange. Keep the
            # source's ordinary pressure in both views and scale only
            # the surprise component, as in the total budget above.
            if ambush_hits is not None:ambush_hits[key]=base+extra*strength
    if hit_scale is not None and cmd:
        # Visible hit size already reflects actor attack and max HP. The
        # distant engine only sees original stats. Estimate the missing
        # change relative to a 60-rated general, weighted by active attackers.
        for key in total:
            # The minimum for a weak attack belongs to the whole contact.
            # Splitting soldiers into small groups must not multiply it.
            if duel_hits is not None and key in duel_hits:
                # For officer-only contact use the same native hit units as
                # the displayed actor. The mixed-squad reference includes
                # twenty soldiers, none of whom are present in this duel.
                hit_scale[key]=total[key]*OFFICER_HP_MULTIPLIER/vitality[key]/contacts[key]
            else:
                floor_scale=.25*scales[owners[key]]*contact_weight[key]/contact_power[key]
                if solo:
                    slot=next((i for i in solo if victim(groups[i])==key),None)
                    if slot is not None:floor_scale/=solo[slot][2]
                # The ratio above already includes retreat and confusion.
                hit_scale[key]=max(floor_scale,total[key]/REFERENCE*OFFICER_HP_MULTIPLIER/vitality[key])/contacts[key]
    return {i:15.*value/REFERENCE/vitality.get(i,1.)
            for i,value in total.items()},involved

class Combat:
    """Normalize observed hits. Only an active Fire stratagem can burn without a hit.

    The two representations share an allowance in thousandths of max HP per
    game second. The allowance refills over one second. Fractional offscreen
    losses carry between real hits. Camera transitions sample HP afresh
    without refilling the same officer's damage allowance.
    """
    def __init__(self,*,ledger=None):
        self.guard_rounding=damage_share.Rounding()
        self.ledger=ledger  # offline fixtures only. Field debits verified game records.
        self.escort_hits={}
        self.remote_impact={}
        self.frame=None
        self.previous={}
        self.handoff={}
        self.last_rates={}
        self.stands=LastStand()
        self.charging={}
        self.last_health={}
        self.ambush_window=Window(None)
        self.ambush_net=Window(None)
        self.ambush_floor={}
        self.capped={}
        self.brace_ready={}
        self.stopped_parts={}
    @staticmethod
    def select_block(q,parts,groups,light,dodge,bonus,*,before_contact=False,light_names=None):
        # SM5 reports a combined HP change, not individual attackers. Pick
        # one share weighted by its damage for normal 勇. 天下無雙 tests
        # the strongest three named light strikes separately, never twice.
        if not dodge and not parts:return []
        enhanced=()
        if bonus and parts:
            officers=[i for i in parts if not isinstance(i,tuple) and parts[i]>0 and is_general(groups[i])
                      and (light_names is None or i in light_names)]
            enhanced=sorted(officers,key=lambda i:(-parts[i],i))[:UNRIVALLED_BLOCK_LIMIT]
        if not enhanced and not light and not any(isinstance(k,tuple) for k in parts):return []
        draw=random()
        # Native swings roll 勇 before contact. Independent trait evasion
        # remains a post-hit decision, with the same combined probability cap.
        if not before_contact and draw<dodge:return None
        remaining=draw if before_contact else (draw-dodge)/(1.-dodge)
        power=sum(parts.values())
        if power<=0:return []
        stopped=[]
        # A confirmed officer light hit gets the same roll with or without
        # followers. Weight the damage it can stop, not its probability too.
        if enhanced:
            first=enhanced[0]
            remaining-=min(1.,brace_chance(q.role,groups[first].role)+bonus)
            if remaining<0:stopped.append(first)
        for slot,weight in parts.items():
            if stopped:break
            if slot in enhanced:continue
            soldiers=isinstance(slot,tuple)
            if not soldiers and not light:continue
            source=None if soldiers else groups[slot].role
            chance=min(brace_chance(q.role,source),(AVOIDANCE_LIMIT-dodge)/(1.-dodge))
            remaining-=weight/power*chance
            if remaining<0:
                stopped.append(slot)
                break
        for slot in enhanced[1:]:
            source=groups[slot].role
            if random()<min(1.,brace_chance(q.role,source)+bonus):
                stopped.append(slot)
        return stopped
    def deflect(self,frame,q,parts,groups,light,evade,*,bonus=0.,light_names=None):
        dodge=min(.24,evade/100.) if light else 0.
        key=q.team,q.role
        if BRACE_RECOVERY and frame<self.brace_ready.get(key,0):parts={}
        stopped=self.select_block(q,parts,groups,light,dodge,bonus,light_names=light_names)
        if stopped is None:
            self.evaded.add(q.slot)
            self.braced.add(q.slot)
            return 1.
        if not stopped:return 0.
        power=sum(parts.values())
        denied=sum(parts[slot] for slot in stopped)
        share=1. if len(stopped)==len(parts) else min(1.,denied/power)
        self.braced.add(q.slot)
        if BRACE_RECOVERY:self.brace_ready[key]=frame+BRACE_RECOVERY
        self.stopped_parts[q.slot]=stopped
        sources=tuple(None if isinstance(i,tuple) else groups[i].role for i in stopped)
        self.deflected[q.slot]=(sources[0] if len(sources)==1 else sources,share)
        return share
    def step(self,frame,groups,morale,cmd=None,bosses=(),skills=None,*,defer_shares=False,hit_pressure=None,confirmed_front=None):
        maxima=getattr(cmd,'visible_max_hp',{})
        def confirmed_loss(q,raw,kept):
            # Both snapshots use a 1000-point bar. One actor HP can be a
            # different fraction. Distant groups can only lose whole marks.
            # Preserve one point of a real hit through mitigation, never
            # amplify the observation or revive a blocked/evaded strike.
            if kept<=0:return kept
            maximum=maxima.get(q.slot) if q.active&1 else None
            if not maximum and raw<1.:return kept
            unit=1000./maximum if maximum and maximum>0 else 1.
            if not (q.active&1) and hasattr(cmd,'hp_scale') and q.slot in cmd.stats and is_officer(q):
                unit=unshared_point(cmd,q)
            return max(kept,min(raw,unit))
        self.escort_hits={}
        self.remote_impact={}
        self.fire_intercepts=set()
        self.ambush_floor={}
        delta=0 if self.frame is None else frame-self.frame
        if delta<0:
            self.stands=LastStand()
            self.brace_ready.clear()
        self.deflected={}
        self.stopped_parts={}
        hit_parts={}
        if delta<0 or delta>120:
            self.previous.clear()
            self.handoff.clear()
            self.guard_rounding=damage_share.Rounding()
            self.charging.clear()
            self.last_health.clear()
            self.ambush_window=Window(None)
            self.ambush_net=Window(None)
            delta=0
        self.frame=frame
        hit_scale={}
        # A native swing can connect with someone other than the squad's
        # current AI target. The private contact view already has real links.
        self.front=frontage(groups,cmd) if confirmed_front is None else confirmed_front
        ambush_hits={}
        ambush_caps={}
        interceptable={}
        duel_hits={}
        army_hits={}
        exchanges={}
        self.solo={}
        self.singles={}
        might_hits={}
        rate_groups=groups
        if confirmed_front is not None:
            # A large raw hit can cross the 猛者 threshold before this
            # correction. Only the pre-hit bar qualifies the attacker.
            rate_groups={i:replace(a,observed=self.previous[a.key][1]) if a.key in self.previous else a
                         for i,a in groups.items()}
        damage,_=rates(rate_groups,morale,cmd,formation_report=getattr(skills,'report',None),hit_scale=hit_scale,front=self.front,interceptable=interceptable,
                       ambush_hits=ambush_hits,ambush_caps=ambush_caps,duel_hits=duel_hits,army_hits=army_hits,
                       solo=self.solo,exchanges=exchanges,singles=self.singles,might_hits=might_hits,hit_parts=hit_parts)
        for slot,factor in might_hits.items():
            info=getattr(skills,'report',{}).get(slot)
            if info is not None:info['might_bonus']=round(100*factor,2)
        for slot in self.singles:
            info=getattr(skills,'report',{}).get(slot)
            if info is not None:info['single']=True;info['pair_bonus']=round(self.singles[slot]*100,2)
        for slot,(number,attack,parry) in self.solo.items():
            info=getattr(skills,'report',{}).get(slot)
            if info is not None:
                info.update(challengers=number,unrivalled_attack=round(100*(attack-1),2),
                            unrivalled_guard=round(100*(1.-1./parry),2),
                            unrivalled_block=round(100*unrivalled_block(number),2))
        self.duels=set()
        self.formation_hits=set()
        self.ambushes=set()
        self.last_rates=damage
        self.pulses=set()
        self.pulse_loss={}
        self.blocked=set()
        self.braced=set()
        self.evaded=set()
        battle=getattr(skills,'battle',None) or getattr(cmd,'battle',None)
        # Native actors can hit a leader even when their formation is
        # targeting a different squad. Keep HP history through retargets.
        # Proximity permits a defensive cap on an observed loss only.
        self.capped={}
        opponents={side:[a for a in groups.values() if a.team!=side and a.count
                          and (not cmd or not cmd.locked(a) and a.owner not in cmd.concealed)]
                   for side in (0,1)}
        charging={}
        health={}
        candidates={}
        nxt={}
        gaps={}
        out={}
        for q in groups.values():
            if not is_officer(q):continue
            visible=bool(q.active&1)
            hp=q.observed if visible else q.hp
            who=q.team,q.role
            protected=skills and q.slot in skills.shield
            if hp is None or not 0<hp<=1000 or (not visible and q.actor!=slots_tc.EMPTY):
                # Actor handoff can leave one sample without an authoritative
                # HP value. Preserve a live charge only, never revive a death.
                if protected and (hp is None or hp>0) and who in self.charging:
                    charging[who]=self.charging[who]
                if hp is None or 10<hp<=1000:
                    # A loading actor can lack a bar for several samples.
                    # Bridge only the clock. Neither HP nor hit credit can
                    # cross that gap, and after one second it is irrelevant.
                    old=self.previous.get(q.key)
                    pending=self.handoff.get(q.key)
                    if old and old[0][0]==q.team and not native_finish(old[1]):
                        pending=(q.team,frame-delta,old[2])
                    if pending and pending[0]==q.team and frame-pending[1]<60:
                        gaps[q.key]=pending
                continue
            # A general can start preparing while the attacker is changing
            # targets. Track HP independently of contact and damage budgets.
            if is_general(q):health[who]=hp
            rate=damage.get(victim(q),0.)
            # Preserve progress for weak contacts. No extra charge for the
            # first hit, no floor for an idle squad, and no crowd threshold.
            if rate:
                minimum=.25/getattr(cmd,'withdrawal_defense',{}).get(q.owner,1.)
                if q.slot in self.solo:minimum/=self.solo[q.slot][2]
                rate=max(minimum,rate)
            source=(q.team,q.actor,visible)
            prev=self.previous.get(q.key)
            if q.slot in getattr(skills,"native_losses",()):
                # Native fire is already an engine hit. Refund only a live,
                # measured loss of the same record, before any separate pulse.
                if (not protected and prev and prev[0]==source and 0<delta<=120
                    and 0<hp<prev[1]<=1000.001):
                    ward=native_ward(cmd,q,q.actor,officer=True)
                    if ward:
                        loss=prev[1]-hp
                        value=prev[1]-confirmed_loss(q,loss,loss*(1.-ward))
                        out[q.slot]=value if visible else round(value)
                        if visible and ward<1 and cmd.native_pillars[q.actor]:
                            self.fire_intercepts.add(q.slot)
                prev=None
            measured=(not protected and prev and prev[0]==source and delta>0
                      and 11<hp<prev[1] and cmd and q.owner not in cmd.concealed)
            # A confirmed P1 strike was priced by this same step
            # with the attacking player visible only to that exchange. Keep
            # one real write and one subsequent escort payment in the Field.
            if measured and visible and q.slot in getattr(cmd,'player_after',{}):
                after,parts=cmd.player_after[q.slot]
                if after!=hp:out[q.slot]=after
                if after<hp:self.duels.add(q.slot)
                if parts:cmd.escort_parts[q.slot]=parts
                # P1 has a separate, already-debited contact allowance. A
                # squad targeting this officer neither pays for P1 nor gets
                # to replace the player's hit with its own lower damage cap.
                nxt[q.key]=(source,hp,min(rate,prev[2]+rate*delta/60.),0.)
                continue
            unchecked=not rate and measured
            tower=bool(unchecked and not visible and q.slot in cmd.tower_targets and
                       (q.owner in cmd.standing or q.owner in getattr(cmd,"withdrawing",())))
            indirect=bool(unchecked and any(abs(q.y-a.y)<=SUPPORT_HEIGHT and
                        (q.x-a.x)**2+(q.z-a.z)**2<=max(a.reach,SUPPORT_RADIUS)**2
                        for a in opponents.get(q.team,())))
            guard=evade=0
            withdrawing=q.owner in getattr(cmd,'withdrawing',())
            if battle and cmd and not withdrawing and not cmd.locked(q) and (not is_general(q) or q.slot in battle.active):
                guard=battle.get(q,'guard')
                evade=battle.get(q,'evade')
                if q.slot in battle.stands:
                    # Use the last settled HP. A raw engine loss can still
                    # be cancelled by charge immunity, a dodge or a cap.
                    value=self.last_health.get(who,hp)
                    guard=max(guard,self.stands.protect(frame,q,battle,value,not protected,indirect))
                    row=getattr(skills,'report',{}).get(q.slot)
                    if row is not None:
                        row['stand_end']=self.stands.spent.get(f'{q.team}/{q.role}')
            formation=q.team,q.owner
            timed=q.slot in getattr(skills,'special_hits',())
            budget=rate
            remainder=0.
            # The HP sources are not interchangeable, but elapsed battle time
            # is. Scrolling past a fight (or sampling twice on a paused frame)
            # must not give the same officer a second full second of damage.
            if (prev and prev[0][0]==q.team and 0<=delta<=120
                    and (prev[0]==source or prev[0][2]!=visible)
                    and not native_finish(prev[1]) and not native_finish(hp)):
                budget=min(rate,prev[2]+rate*delta/60.)
                if not delta and prev[0]==source and hp==prev[1]:remainder=prev[3]
            elif not prev and q.key in self.handoff:
                team,last,left=self.handoff[q.key]
                if q.team==team:budget=min(rate,left+rate*(frame-last)/60.)
            if protected:
                # Keep the pre-hit value even if a guarded field write races
                # with SM5. A subsequent charge sample may safely retry it.
                anchor=self.charging.get(who,self.last_health.get(who,hp))
                charging[who]=max(anchor,hp)
                value=anchor if visible else round(anchor)
                if delta>0 and value>hp:
                    out[q.slot]=value
                    self.blocked.add(q.slot)
            if prev and prev[0]==source and delta>0:
                loss=prev[1]-hp
                if loss>=0:remainder=prev[3]
                if indirect or tower:
                    # A bystander can only enable defense.
                    kept=loss*(1.-min(65,guard)/100.) if indirect else loss
                    if indirect and not timed:
                        kept*=1.-cmd.formation_guard.get(q.slot,0.)
                        if q.slot in self.solo:kept/=self.solo[q.slot][2]
                    if not visible and cmd:kept/=cmd.standing.get(q.owner,1.)
                    # A verified tower target and observed reserve/leader loss
                    # are required. Never amplify a mere proximity observation.
                    exposed=tower and withdrawing and not timed
                    if exposed:kept/=cmd.retreat_defense(q)
                    if (indirect and evade and loss<=LIGHT_HIT and not (skills and q.slot in skills.hits)
                        and random()<min(.24,evade/100)):
                        kept=0.
                        self.evaded.add(q.slot)
                        self.braced.add(q.slot)
                    kept=confirmed_loss(q,loss,kept)
                    if not visible and q.slot not in self.evaded:
                        exact=kept+remainder
                        kept=min(prev[1]-11 if exposed else loss,max(int(kept>0),round(exact)))
                        remainder=min(.5,exact-kept)
                    if kept!=loss:
                        out[q.slot]=prev[1]-kept
                        self.capped[q.slot]=(round(loss,2),round(kept,2))
                # Use the remote bar's precision only at the native finish
                # boundary. An actor at 10.28 and a group at 10 must both
                # hand off the hit. Never round the actor's actual HP.
                if rate and loss>0 and not protected and not native_finish(hp):
                    room=hp+loss  # at most the target’s own pre-hit HP
                    opening=ambush_hits.get(victim(q),0.)
                    if opening:
                        # A new camera sample or many rounded remote hits
                        # must not refill this target's second of pressure.
                        spent=self.ambush_window.spent(frame,(q.team,q.key))
                        # A distant bar uses whole points. Let the fractional
                        # remainder round up once, within the same rolling cap.
                        ceiling=rate if visible else ceil(rate-1e-8)
                        room=min(room,max(0.,max(1.,ceiling)-spent))
                    # Keep the per-target AI allowance, independent of crowd size.
                    allowed=min(room,budget)
                    if visible:
                        # The actor already has their personal max HP. Only
                        # apply the remaining guard and escort protection.
                        scale=(cmd.stats[q.slot].hp/cmd.vitality(q) if cmd else 1.)*self.front[0][formation]
                        scale*=duel_hits.get(victim(q),1.)
                        scale*=army_hits.get(victim(q),1.)
                        if q.slot in self.solo:scale/=self.solo[q.slot][2]
                        if cmd:scale*=1.-cmd.formation_guard.get(q.slot,0.)
                    else:scale=hit_scale.get(victim(q),1.)
                    # SM5's actor damage varies with stage, difficulty and
                    # camera. In direct officer exchanges spend the same
                    # accrued pressure on a real hit in either view. Never
                    # tick damage on a miss or carry more than one second.
                    contest=q.slot in exchanges
                    adjusted=allowed if contest else min(allowed,loss*scale)
                    # Only a remote hit still priced from raw squad damage
                    # can need a field exposure correction. Officer exchanges
                    # have already spent the same allowance in both views.
                    if not visible and not contest and adjusted>0 and not opening:
                        self.remote_impact[q.slot]=loss*scale/adjusted
                    # A confirmed native hit spends the available ambush
                    # pressure. No banking beyond one second, no timer hits,
                    # and the native game retains all lethal decisions.
                    if opening and hp>11:
                        adjusted=max(adjusted,min(allowed,opening,prev[1]-11.))
                        if visible and adjusted>loss:self.ambushes.add(q.slot)
                    # A post-hit correction preserves the native armor
                    # threshold and never consumes recovery or affects a pulse.
                    adjusted*=1.-min(65,guard)/100
                    # Only a real hit can trigger 勇 or 天下無雙.
                    # Exclude known skill hits, charge protection and confusion.
                    # Paired simulations know the swings before the actor's
                    # attack and HP scaling. Use those units only for light
                    # eligibility; never manufacture a hit or change its cost.
                    # Live play uses the observed loss and native swing gate.
                    impact=loss if hit_pressure is None else hit_pressure.get(q.slot,loss)
                    light=impact<=LIGHT_HIT
                    if contest and victim(q) in duel_hits:
                        light=light and exchanges[q.slot]==1
                    denied=0.
                    if (cmd and adjusted>0 and is_general(q) and not cmd.locked(q)
                            and not timed and not (skills and q.slot in skills.hits)
                            and not withdrawing and (not battle or q.slot in battle.active)):
                        parts=hit_parts.get(q.slot,{})
                        # A sample may combine simultaneous small hits. Count
                        # only squads whose pressure reached this specific slot.
                        # Grouped hits never broaden the separate trait dodge.
                        if parts and not light and victim(q) not in duel_hits:
                            count=sum(j==q.slot for j in self.front[1].values())
                            if count>1 and impact<=LIGHT_HIT*count:
                                light,evade=True,0
                        bonus=0.
                        light_names=None
                        if q.slot in self.solo and parts:
                            # A leader and followers occupy one squad. Count
                            # actual contributors, never nearby spectators.
                            sources={k[1] if isinstance(k,tuple) else k for k,w in parts.items() if w>0}
                            # A squad sample includes the officer and his
                            # soldiers. Use just his share to classify his
                            # swing. A heavy solo strike stays heavy. Actual
                            # native swings are classified before contact.
                            per_squad=impact/(self.solo[q.slot][2]*max(1,len(sources)))
                            light_names={i for i,w in parts.items() if not isinstance(i,tuple)
                                         and w>0 and is_general(groups[i]) and
                                         per_squad*w<=LIGHT_HIT*(w+parts.get(('soldiers',i),0.))}
                            if light_names:
                                bonus=unrivalled_block(self.solo[q.slot][0])
                        # Never reroll a failed real swing or retroactively
                        # refund a different blow which landed alongside it.
                        native=visible and q.slot in getattr(cmd,'native_brace',())
                        share=self.deflect(frame,q,{} if native else parts,groups,light,evade,
                                           bonus=bonus,light_names=light_names)
                        if share:
                            if q.slot in self.deflected:
                                denied=adjusted*share
                                # A blocked strike cannot affect what soldiers
                                # are able to intercept from another source.
                                for part in self.stopped_parts[q.slot]:
                                    parts.pop(part,None)
                            adjusted*=1.-share
                    if visible and adjusted>loss and (contest or victim(q) in duel_hits):
                        adjusted=max(loss,min(adjusted,prev[1]-11.))
                        if adjusted>loss:self.duels.add(q.slot)
                    if visible and adjusted>loss and victim(q) in army_hits:
                        adjusted=max(loss,min(adjusted,prev[1]-11.))
                        if adjusted>loss:self.formation_hits.add(q.slot)
                    adjusted=confirmed_loss(q,loss,adjusted)
                    # Spend the same exact pressure in both views. Charging
                    # only the rounded HP leaves the fraction in the budget
                    # and in the remote carry, amplifying rapid contacts.
                    charged=adjusted
                    if not visible:
                        if adjusted>0:
                            exact=adjusted+remainder
                            adjusted=min(floor(room+1e-8),max(1,round(exact)))
                            remainder=min(.5,exact-adjusted)
                        # Never turn a survivable hit into death or force
                        # last-HP behaviour. Native drops to <=10 pass through.
                        adjusted=min(adjusted,prev[1]-11)
                    if adjusted!=loss:out[q.slot]=prev[1]-adjusted
                    # A deflected hit cannot be saved for the next attack.
                    budget=max(0.,budget-charged-denied)
                    if opening:self.ambush_window.spend(frame,(q.team,q.key),adjusted)
                    if skills and q.slot in skills.hits and charged>0 and not timed:
                        # A paid ordinary contact qualifies for a separate 無雙 hit.
                        # Leave the final percent and kill credit to SM5.
                        before=out.get(q.slot,hp)
                        pulse=skills.hits[q.slot][0]
                        amount=pulse if visible else getattr(skills,'rounding',{}).get(q.slot,(None,round(pulse)))[1]
                        after=max(11.,before-amount)
                        if after<before:
                            best=candidates.get(formation)
                            if not best or (pulse,-q.slot)>(best[0],-best[1]):
                                candidates[formation]=pulse,q.slot,after,before
            # Specials have their own clock. Requiring an extra normal
            # hit here made a successful cast do nothing on quieter ticks.
            if timed and not protected and hp>11 and delta>0:
                before=out.get(q.slot,hp)
                pulse=skills.hits[q.slot][0]
                amount=pulse if visible else getattr(skills,'rounding',{}).get(q.slot,(None,round(pulse)))[1]
                after=max(11.,before-amount)
                best=candidates.get(formation)
                if after<before and (not best or (pulse,-q.slot)>(best[0],-best[1])):
                    candidates[formation]=pulse,q.slot,after,before
            nxt[q.key]=(source,hp,budget,remainder)
        for _,slot,after,before in candidates.values():
            out[slot]=after
            self.pulses.add(slot)
            self.pulse_loss[slot]=before-after
        # Exclude special pulses, lethal samples, first observations and view
        # changes. The remaining ordinary loss is still fully charged until paid.
        if cmd and delta>0 and delta<=120 and (defer_shares or self.ledger is not None or ambush_caps):
            for q in groups.values():
                if not is_general(q) or q.slot in self.blocked:continue
                old=self.previous.get(q.key)
                now=nxt.get(q.key)
                if (not old or not now or old[0]!=now[0] or native_finish(now[1]) or native_finish(old[1])
                    or q.slot in getattr(skills,'native_losses',())
                    or q.slot in getattr(skills,'shield',())):continue
                after=out.get(q.slot,now[1])
                loss=(old[1]-after-self.pulse_loss.get(q.slot,0.))*interceptable.get(victim(q),1.)
                if loss>1e-5 and not native_finish(after) and old[1]>now[1]:
                    self.escort_hits[q.slot]=(old[1],loss,after)
                    if victim(q) in ambush_caps:
                        # The raw budget includes the soldiers' intended share.
                        # Enforce the officer's own limit after real payment,
                        # including when no soldier can afford the transfer.
                        baseline=old[1]-self.pulse_loss.get(q.slot,0.)
                        cap=ambush_caps[victim(q)]
                        room=max(0.,cap-self.ambush_net.spent(frame,(q.team,q.key)))
                        if not q.active&1:room=floor(room+1e-6)
                        self.ambush_floor[q.slot]=(baseline,baseline-room)
            if self.escort_hits and not defer_shares and self.ledger is not None:
                self.ledger.pay(groups,cmd,self.escort_hits,out,battle=self,skills=skills)
            if not defer_shares:
                for j,(baseline,minimum) in self.ambush_floor.items():
                    q=groups[j]
                    hp=out.get(j,nxt[q.key][1])
                    if hp<minimum:out[j]=hp=minimum
                    self.ambush_net.spend(frame,(q.team,q.key),baseline-hp)
        self.guard_samples=self.previous,nxt,getattr(skills,'shield',())
        self.transfers=damage_share.plan(groups,cmd,self.previous,nxt,out,getattr(skills,'shield',()),self.guard_rounding)
        if not defer_shares:
            damage_share.apply_to_results(out,self.transfers)
            self.guard_rounding.commit(self.transfers)
        self.previous=nxt
        self.handoff=gaps
        self.charging=charging
        self.last_health=health
        return out
    def applied(self,q,value):
        # Only advance the expected HP after the guarded write succeeded.
        if q.key in self.previous:
            source,_,budget,remainder=self.previous[q.key]
            self.previous[q.key]=(source,value,budget,remainder)
        if (q.team,q.role) in self.last_health:self.last_health[q.team,q.role]=value
        if (q.team,q.role) in self.charging:self.charging[q.team,q.role]=value
