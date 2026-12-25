"""Rating table: https://wikiwiki.jp/sangokushi14/史実武将
Columns in ratings.json: SM5 name, source name, leadership, strength, intelligence, charisma.
"""
from campaign import ROLES,EXTRA
from dataclasses import dataclass
from collections import defaultdict
from functools import lru_cache
from reserve_units import known_pool,reserve_factor
from field_contact import field_squad,remote_pressure
from unit_matchups import MOUNTS,drill,ORDINARY,FIELD_KINDS,BOW_SQUADS,bow_pace,CLOSE,CLEAR
from math import expm1,log
BASELINE=60
ONE_HEART_RELIEF=40

def limited_defense(multiplier):
    """Full gain to +30%, then a smooth approach to +60% of native DEF."""
    return multiplier if multiplier<=1.30 else 1.60-.09/(multiplier-1.)

def limited_attack(multiplier):
    """Full gain to +70%, then a smooth approach to +120% of base ATK."""
    return multiplier if multiplier<=1.70 else 2.20-.25/(multiplier-1.20)

def soften_defense(factor):
    """一心 refunds part of each defense loss, never amplifying a benefit."""
    return factor+(1.-factor)*ONE_HEART_RELIEF/100. if factor<1. else factor

NEUTRAL=(BASELINE,)*4
# One map square is 1,000 world units. A typical small outpost spans 22
# squares, about the area of a circle of radius 2.65 squares.
CHARM_RADIUS=2650.
SUPPORT_RADIUS=2650.
SUPPORT_HEIGHT=1400.
TROOP_HP=.703
TROOP_ATTACK=.60
GENERAL_HP=1.00
LOW_BRAVERY_HP=.25
GENERAL_ATTACK=1.68
GENERAL_GUARD=.06
INTEL_GUARD=.385
SHIELD_GUARD=.405
CHARM_GUARD=.03
MELEE_TEMPO=.10
RANGED_TEMPO=.40
# The most a commander's rating and a trait together can add to how often a soldier strikes.
TEMPO_LIMIT=1.54
SPECIALIST=.35
BRACE_CHANCE=.50  # soldier attacks, maximum at 勇 100
AVOIDANCE_LIMIT=.50  # dodge and a successful block share a single roll
BRACE_RECOVERY=0  # battle frames; every new eligible damage update can roll
ESCORT_WEIGHT=.056
ESCORT_LIMIT=2.8
ESCORT_SCALE=4.5
RENDE_SOLO=RENDE_ALLY=0.  # Historical report API. No combat effect.
def escort_weight(extra):
    extra=max(0.,extra)
    # Preserve the full contribution of even a pure charisma specialist.
    base=min(extra,CHARM_GUARD/(1.-CHARM_GUARD))
    weight=base+(min(1.,extra)-base)*min(1.,extra/.625)**7
    return ESCORT_WEIGHT*(weight+max(0.,extra-1.)/3.)
@lru_cache(None)
def escort_multiplier(role,rende=0):
    lead,_,intel,charm=ratings(role)
    t,z=(max(0.,min(1.,(n-BASELINE)/(100-BASELINE))) for n in (lead,intel))
    return 1.+ESCORT_SCALE*(1.-(1.-t)**5)*z**3.2
def escort_cover(role,raw,hp=1.,rende=0):
    """Scale the existing cap and cover together. No escort means zero cover."""
    return min(ESCORT_LIMIT*hp,raw)*escort_multiplier(role,rende)
CHARISMA=.20
ALLY_CHARISMA=.10
FORMATION_MIN=20
def command_rating(role):
    """Only the better of 統 and 智 contributes to 戰法 guard."""
    lead,_,intel,_=ratings(role)
    return max(0,min(100,max(lead,intel)))

def formation_protection(role,*,command=None):
    """A flat guard while a commander has a full squad in support."""
    if command is None:command=command_rating(role)
    return .01+.001*max(0,command-60)
# Shared by visible maximum HP and the distant officer damage calculation.
# STANDARD_HP stays at the game's unscaled reference for model normalization.
OFFICER_HP_MULTIPLIER=2.
# Five model families, one common 勇 50 base. Keep the in-game model IDs
# distinct for orders and healing even when their attributes are equal.
DEPUTIES=frozenset(range(345,350))
DEPUTY_RATING=50
DEPUTY_RATINGS=(DEPUTY_RATING,)*4
def ratings(role):
    if role in ROLES:return tuple(ROLES[role][2:])
    if isinstance(role,int) and troop_type(role) in DEPUTIES:return DEPUTY_RATINGS
    return NEUTRAL
# High-end gains accelerate. Below 60 the same curve gives milder penalties,
# so a strategist with low bravery can still survive on the battlefield.
RATING_CURVE=log(3.)/(100-BASELINE)
RATING_SCALE=expm1((100-BASELINE)*RATING_CURVE)
def factor(value,cap):
    if value>=100:return 1.+cap
    return 1.+cap*expm1((max(0,value)-BASELINE)*RATING_CURVE)/RATING_SCALE
def troop_type(role):
    # Faction-specific models repeat every 30 entries in the Chinese edition.
    return (role-345)%30+345 if 345<=role<465 else role
RANGED={358,360}
SHIELDS={351,353}
@dataclass(frozen=True)
class Stats:
    hp:float=1.
    attack:float=1.
    defense:float=1.
    @property
    def durability(self):
        # Effective HP keeps the native armor threshold unchanged. Apply once
        # to visible max HP, or once to distant losses, never to armor too.
        return self.hp*self.defense
@lru_cache(None)
def protection(lead,intel,charm,shield,ally_charm=BASELINE):
    # Keep the calling convention for mods. Leadership affects HP only here.
    def bonus(score,cap):return max(0.,factor(score,cap)-1.)
    return (bonus(intel,SHIELD_GUARD if shield else INTEL_GUARD)
            +bonus(charm,CHARM_GUARD)+bonus(ally_charm,CHARM_GUARD))
@lru_cache(None)
def soldier(lead,intel,role,charm=BASELINE,ally_charm=BASELINE):
    typ=troop_type(role)
    attack=factor(lead,TROOP_ATTACK)
    if typ in RANGED:
        attack+=factor(intel,SPECIALIST)-1.
    reduction=protection(lead,intel,charm,typ in SHIELDS,ally_charm)
    return Stats(factor(lead,TROOP_HP),attack,1./(1.-reduction))
@lru_cache(None)
def frequency(lead,intel,role):
    typ=troop_type(role)
    if not 350<=typ<375:return 1.
    return max(1.,factor(intel,RANGED_TEMPO) if typ in RANGED else factor(lead,MELEE_TEMPO))
@lru_cache(None)
def brace_chance(role,attacker=None):
    """One ordinary soldier hit or a light officer hit. None denotes soldiers."""
    bravery=ratings(role)[1]
    scale=max(0.,factor(bravery,1.)-1.)
    if attacker is None:return BRACE_CHANCE*scale
    # A linear ramp keeps mid-bravery defenders competitive. A superior
    # attacker can reduce this chance, never cancel a defender's bonus.
    gap=bravery-ratings(attacker)[1]
    return min(1.,max(0.,(bravery-BASELINE)/(100-BASELINE)))*min(.28,max(.16,.20+.002*gap))
def general_health(bravery):
    # Preserve the neutral and high-bravery curve. Below 60 soften only
    # the HP penalty. Attack, guard and the independent deputy scale stay put.
    return OFFICER_HP_MULTIPLIER*factor(bravery,LOW_BRAVERY_HP if bravery<BASELINE else GENERAL_HP)
@lru_cache(None)
def officer(role,source=None):
    bravery=ratings(role)[1]
    return Stats(general_health(bravery),
                 factor(bravery,GENERAL_ATTACK if bravery>BASELINE else 1.)*factor(ratings(source)[3],CHARISMA))
def personal_attack(role):
    return officer(role).attack
@lru_cache(None)
def damage_taken(role):
    # A small post-hit reduction, deliberately separate from SM5's armor
    # threshold. Never raise that threshold against ordinary soldiers.
    return 1.-max(0.,factor(ratings(role)[1],GENERAL_GUARD)-1.)
# A standard NPC officer has 210 base HP and 260 base attack in this edition.
# Relative factors below are applied to that reference, never to the deputy's own
# already discounted raw attributes. Difficulty, spirit and morale remain in force.
STANDARD_HP=210.
STANDARD_ATTACK=260.
def unshared_point(cmd,q):
    """One officer HP in bar units. Never round a remote refund above it."""
    # Pure Combat fixtures have one native 1000-point bar in both views.
    # Field supplies the actor table (even when empty) for real HP conversion.
    if not hasattr(cmd,'visible_max_hp'):return 1.
    if q.active&1:
        maximum=cmd.visible_max_hp.get(q.slot)
        return 1000./maximum if maximum else 1.
    from math import ceil
    maximum=STANDARD_HP*cmd.stats[q.slot].durability*getattr(cmd,'hp_scale',1.)
    return max(1,ceil(1000./maximum-1e-8)) if maximum>0 else 1

def same_deputy_model(role,model):
    typ=troop_type(role)
    return typ in DEPUTIES and typ==troop_type(model)
# A formation index describes command relationships. The model determines
# the rank, even if a base has refilled a named officer's slot with a deputy.
def is_general(q):
    # Owner zero by itself is never an officer. Only a verified passive
    # player snapshot can stand in for the selected model in stat calculations.
    return ((2<=q.owner<36 or q.owner in EXTRA or (q.owner==0 and getattr(q,'human',False)))
            and q.role in ROLES and q.leader and 0<q.hp<=1000)
def is_deputy(q):
    return bool((2<=q.owner<36 or q.owner in EXTRA) and q.leader and 0<q.hp<=1000
                and troop_type(q.role) in DEPUTIES)
def is_officer(q):return is_general(q) or is_deputy(q)

def contact_roster(groups,cmd):
    """Include the native player for terrain and shared attack strength only."""
    hero=getattr(cmd,'player_officer',None)
    if hero is None or hero.slot in groups or not hero.count or not is_general(hero):return groups
    return {**groups,hero.slot:hero}

def level(cmd,a,d):
    """Close enough in height for a to fight d. The game keeps a squad's height only until the
    squad first moves, so a wall or cliff directly over the target counts whatever the heights say."""
    if abs(a.y-d.y)<=1400:return True
    row=getattr(cmd,'line',{}).get(a.slot) if cmd else None
    return bool(row and len(row)>7 and row[7])

def soldier_count(q):
    # Live count includes slot zero if its leader bit is set. In a regular
    # squad that slot can itself be a soldier. Officer and special models
    # don't contribute. Templates 13, 26 and 27 have no ordinary followers.
    followers=0 if q.kind in (13,26,27) else max(0,q.count-int(q.leader))
    return followers+int(q.leader and q.count>0 and 350<=troop_type(q.role)<375)

@dataclass(frozen=True)
class Nearby:
    allies:int
    enemies:int
    # Keep the published nearby record compatible. Headcounts never boost attack.
    attack:float=1.

def local_numbers(groups,withdrawing=()):
    """Count living troops around each squad centre, regardless of camera."""
    cells=defaultdict(list)
    for q in groups.values():
        cell=(int(q.x//SUPPORT_RADIUS),int(q.z//SUPPORT_RADIUS))
        cells[cell].append((q,soldier_count(q)))
    result={}
    radius2=SUPPORT_RADIUS**2
    for (cx,cz),local in cells.items():
        nearby=[item for x in range(cx-1,cx+2) for z in range(cz-1,cz+2)
                for item in cells.get((x,z),())]
        for q,_ in local:
            allies=enemies=0
            for other,n in nearby:
                if other.owner in withdrawing or abs(q.y-other.y)>SUPPORT_HEIGHT:continue
                dx,dz=q.x-other.x,q.z-other.z
                if dx*dx+dz*dz>radius2:continue
                if q.team==other.team:allies+=n
                else:enemies+=n
            result[q.slot]=Nearby(allies,enemies)
    return result

@lru_cache(None)
def deputy(role,source=None):
    if troop_type(role) not in DEPUTIES:raise ValueError('not a deputy')
    return officer(role,source)
def normalized(stats,base_hp,base_attack):
    if not (100<=base_hp<=400 and 120<=base_attack<=400):return stats
    return Stats(stats.hp*STANDARD_HP/base_hp,stats.attack*STANDARD_ATTACK/base_attack,stats.defense)
def stationed_ratings(scene,groups,positions=None,inactive=()):
    """Independent maxima for 統, 智 and 魅 among active friendly residents."""
    maxima={}
    for q in groups.values():
        if (q.owner in inactive or q.count<=0 or not is_general(q)
                or (getattr(q,'observed',None) is not None and q.observed<=0)):continue
        x,z=(positions or {}).get(q.slot,(q.x,q.z))
        site=scene.base_at(x,z)
        if site is None:continue
        lead,_,intel,charm=ratings(q.role)
        old=maxima.get((q.team,site),(0,0,0))
        maxima[q.team,site]=(max(old[0],lead),max(old[1],intel),max(old[2],charm))
    return maxima
def guard_ratings(stationed):
    return {k:(max(BASELINE,t),max(BASELINE,z)) for k,(t,z,m) in stationed.items()}
def garrisons(scene,groups,positions=None,inactive=()):
    return guard_ratings(stationed_ratings(scene,groups,positions,inactive))
def charisma_sources(scene,groups,officers,positions,attached,*,inactive=(),affiliations=None):
    """An officer's attack has one donor. Soldiers retain their own commander's
    defense and accept at most one other nearby officer's defense."""
    loc={q.slot:(positions or {}).get(q.slot,(q.x,q.z)) for q in groups.values()}
    candidates=defaultdict(list)
    for q in groups.values():
        if (q.count and is_general(q) and q.owner not in inactive and
                (q.observed is None or q.observed>0)):
            side=affiliations.get(q.owner,q.team) if affiliations else q.team
            candidates[q.team,side].append((ratings(q.role)[3],q.slot,q.y,*loc[q.slot]))
    for team in candidates:
        # A slot tie-breaker makes equal scores independent of iteration order.
        candidates[team].sort(key=lambda row:(-row[0],row[1]))
    sources={}
    charms={}
    ally_charms={}
    for j,(x,z) in loc.items():
        q=groups[j]
        root=officers.get(q.owner) or attached.get(q.owner)
        if root and (root.team!=q.team or root.slot not in groups or not root.count):root=None
        # Standalone deputies can receive the normal nearby aura, but an
        # editor's administrative parent must not confer map-wide bonuses.
        if is_deputy(q):
            charms[j]=ratings(root.role if root else q.role)[3]
            superior=root
        else:
            charms[j]=ratings(root.role)[3] if root else BASELINE
            superior=officers.get(q.owner if q.sub else scene.parents.get(q.owner))
        officer=is_officer(q)
        local=False
        side=affiliations.get(q.owner,q.team) if affiliations else q.team
        for score,slot,sy,sx,sz in candidates[q.team,side]:
            nearby=abs(q.y-sy)<=SUPPORT_HEIGHT and (x-sx)**2+(z-sz)**2<=CHARM_RADIUS**2
            if nearby and not local and (not root or slot!=root.slot):
                # Match identities, not ratings. A tie between two officers
                # counts once each, while an attached escort cannot count
                # its own commander twice. Garrisons have no own commander.
                if root:ally_charms[j]=score
                else:charms[j]=max(charms[j],score)
                local=True
            if officer and slot!=j and j not in sources and (nearby or (superior and superior.slot==slot)):
                sources[j]=slot
            if local and (not officer or j in sources):break
    return sources,charms,ally_charms

def retreat_loss(lead):
    """Fraction of defense lost. Even a perfect withdrawal costs 10%."""
    return .40-.30*(max(0,min(100,lead))/100.)**3

def rear_guard_sources(groups,withdrawing,disabled,positions=None):
    """Withdrawal traits are exceptions to the usual retreat suppression."""
    if not withdrawing:return {}
    from personality import LABELS
    return {q.owner:q.slot for q in groups.values()
            if is_general(q) and q.count and q.owner not in disabled
            and q.owner in withdrawing and '殿軍' in LABELS.get(q.role,())
            and (q.observed is None or q.observed>0)}

class Command:
    def __init__(self,scene,groups,positions=None,confusion=None,models=None,tactics=None,*,retreat_preparing=None):
        self.scene=scene
        self.groups=groups
        self.officers={q.owner:q for q in groups.values() if not q.sub and is_general(q)}
        self.direct={q.owner:q for q in groups.values() if not q.sub and 345<=q.role<=360
                     and q.owner in getattr(scene,'roster',{}) and scene.roster[q.owner][12]==q.role}
        self.confusion=confusion or {}
        self.concealed={}
        self.withdrawing=frozenset(getattr(tactics,'withdrawing',()))
        self.retreat_preparing=retreat_preparing or {}
        # Keep living targets in the combat roster. Only active commanders
        # can supply a base, project charisma, inspire or borrow ratings.
        available=groups
        if self.withdrawing:available={j:q for j,q in groups.items() if q.owner not in self.withdrawing}
        inactive=set(getattr(tactics,'inactive',())).union(self.confusion)
        stationed=stationed_ratings(scene,available,positions,inactive)
        # Guards retain their neutral ratings. Supply needs the best actual
        # 智 in residence, including ratings below 60 and no officer at all.
        self.base=guard_ratings(stationed)
        self.supply_intel={k:z for k,(_,z,m) in stationed.items()}
        self.supply_charm={k:m for k,(_,z,m) in stationed.items()}
        self.tactics=tactics
        self.attack_windows={}
        if tactics and getattr(getattr(tactics,'reactions',None),'windows',None):
            self.refresh_attack_windows(initial=True)
        self.war=None
        self.tower_targets=set()
        self.standing={}
        self.surge_attack={}
        self.surge_defense={}
        self.opening_defense={}
        self.line={}
        self.battle=getattr(tactics,'battle',None)
        self.nearby=tactics.numbers if tactics is not None else local_numbers(groups)
        self.bonuses={}
        self.stats={}
        self.garrison={}
        self.troops={}
        self.drill_targets={}
        self.bow_spacing={}
        self.escort_quality={}
        self.tempo_attack={}
        self.attack_roles={}
        self.ranged_attack={}
        self.mounted_attack={}
        self.mount_terrain={}
        self.attacker_scales=None
        self.escort_parts={}  # ordinary damage weights, rebuilt for each contact
        self.unrivalled={}
        self.ranged_share={}
        self.cover=defaultdict(float)
        self.rende={}
        self.models=models
        from combat_rules import formation_guards
        self.formation_guard=formation_guards(groups,self,positions)
        attached={i:self.officers[parent] for i,parent in getattr(scene,'escorts',{}).items()
                  if i in self.direct and parent in self.officers
                  and self.direct[i].team==self.officers[parent].team
                  and ((parent==0 and i in getattr(self.officers[parent],'company',()))
                       or (parent!=0 and self.officers[parent].role==scene.roster[parent][12]))}
        self.attached=attached
        # The same formation resistance covers its officers and infantry.
        # Some direct combat checks construct a Command without Tactics.
        hearts=getattr(getattr(tactics,'gold',None),'one_heart',None)
        if hearts is None:
            from personality import LABELS
            hearts={(a.team,a.owner) for a in groups.values()
                    if is_general(a) and a.count and (a.observed is None or a.observed>0)
                    and '一心' in LABELS.get(a.role,())}
        self.one_heart=set(hearts)
        for i,chief in attached.items():
            if (chief.team,chief.owner) in hearts:self.one_heart.add((chief.team,i))
        sides=getattr(tactics,'affiliations',None) or {}
        self.sources,self.charms,self.ally_charms=charisma_sources(
            scene,available,self.officers,positions,attached,inactive=inactive,affiliations=sides)
        disabled=(set(getattr(tactics,'inactive',()))-self.withdrawing)|self.confusion.keys()
        # While forming up, the unit cannot attack, but needs no rear-guard
        # slot and pays no defense penalty until its actual departure.
        departing=self.withdrawing.difference(self.retreat_preparing)
        self.rear_guard=rear_guard_sources(groups,departing,disabled,positions)
        self.withdrawal_defense={}
        for i in departing:
            chief=self.officers.get(i) or attached.get(i)
            lead=ratings(chief.role)[0] if chief else BASELINE
            base=1.-retreat_loss(lead)
            if chief and (chief.team,i) in self.one_heart:base=soften_defense(base)
            self.withdrawal_defense[i]=base*(1.30 if i in self.rear_guard else 1.)
        if departing:
            from personality import LABELS
            from trait_range import within,first
            covered=set()
            sides=getattr(tactics,'affiliations',{})
            for a in groups.values():
                if (a.owner in disabled or not a.count or not is_general(a)
                        or a.observed is not None and a.observed<=0):continue
                tags=LABELS.get(a.role,())
                if '惰弱' in tags and a.owner in departing:
                    self.withdrawal_defense[a.owner]=(self.defense_multiplier(a,1.-retreat_loss(ratings(a.role)[0]))
                                                      *self.defense_multiplier(a,.85))
                if '血路' in tags:
                    targets=[d for d in self.officers.values() if d.owner in departing
                             and d.owner!=a.owner and d.team==a.team and d.count
                             and d.owner not in disabled and (d.observed is None or d.observed>0)
                             and sides.get(d.owner,d.team)==sides.get(a.owner,a.team) and within(a,d)]
                    covered.update(d.owner for d in first(a,targets))
            for i in covered:self.withdrawal_defense[i]*=1.2
        # Only another formation's living primary commander can inspire
        # soldiers. Keep this separate from officer attack and troop guard.
        self.ally_attack={}
        positions=positions or {}
        allies=defaultdict(list)
        player=self.officers.get(0)
        company=getattr(player,'company',())
        for chief in self.officers.values():
            if (chief.owner in self.withdrawing or chief.owner in inactive
                    or chief.observed is not None and chief.observed<=0
                    or chief.owner in company and chief.team==player.team):continue
            score=ratings(chief.role)[3]
            if chief.count>0 and score>BASELINE:
                allies[chief.team].append((factor(score,ALLY_CHARISMA),chief.owner,
                                           *positions.get(chief.slot,(chief.x,chief.z)),chief.y))
        for team in allies:allies[team].sort(reverse=True)
        borrowed=getattr(getattr(tactics,'gold',None),'borrowed',{})
        for q in groups.values():
            root=self.officers.get(q.owner) or attached.get(q.owner)
            if q.owner in self.withdrawing:
                # Neutral rating effects for the duration, without mutating
                # the roster. Field scales both HP bars at the same ratio.
                self.charms[q.slot]=BASELINE
                self.bonuses[q.slot]=(BASELINE,BASELINE)
                self.stats[q.slot]=(officer(None) if is_general(q) else
                                    deputy(q.role) if is_deputy(q) else Stats())
                continue
            if root and (root.team!=q.team or root.owner in self.withdrawing):root=None
            if 60<=q.owner<80:
                # SM5's last twenty formation owners map directly to the twenty base slots.
                # The native side of the garrison changes after capture. A visiting field
                # formation never becomes a garrison, even at the center of the base.
                site=q.owner-60
                if site in scene.forts:self.garrison[q.slot]=site
                lead,intel=self.base.get((q.team,site),(BASELINE,BASELINE))
            else:
                lead,_,intel,_=ratings(root.role if root else q.role)
                if root and root.count>0 and allies.get(q.team):
                    x,z=positions.get(q.slot,(q.x,q.z))
                    for boost,owner,sx,sz,sy in allies[q.team]:
                        if owner==root.owner or abs(q.y-sy)>SUPPORT_HEIGHT:continue
                        if sides and sides.get(owner,q.team)!=sides.get(q.owner,q.team):continue
                        if owner==0 and q.owner in company:continue
                        if (x-sx)**2+(z-sz)**2<=CHARM_RADIUS**2:
                            self.ally_attack[q.slot]=boost
                            break
            # Only linked soldiers borrow a command rating. Keep personal
            # stats, formation guard and the roster unchanged.
            if root and root.owner in borrowed:
                lead,intel=borrowed[root.owner]
            if self.battle and self.battle.linked:
                lead=max(lead,self.battle.linked.get(q.slot,lead))
            self.bonuses[q.slot]=(lead,intel)
            source=groups[self.sources[q.slot]].role if q.slot in self.sources else None
            if is_general(q):self.stats[q.slot]=officer(q.role,source)
            elif is_deputy(q):
                v=deputy(q.role,source)
                if self.battle:
                    v=Stats(v.hp*(1+self.battle.get(q,'hp')/100),
                            v.attack*(1+self.battle.get(q,'attack')/100))
                self.stats[q.slot]=v
            else:self.stats[q.slot]=self.trooper(q,q.role)
        # Raw ability contribution for static comparisons only.
        # Hit settlement counts verified, close, paying members separately.
        from escort_rules import near,center
        for q in groups.values():
            n=soldier_count(q)
            if not n or q.owner in self.withdrawing:continue
            chief=self.officers.get(q.owner) or attached.get(q.owner)
            if chief and chief.owner in self.withdrawing:continue
            if not chief and not is_general(q):continue
            extra=max(0.,self.cover_quality(q)-1.)
            # Diminish stacked bonuses above double durability.
            cover=n*escort_weight(extra)
            if q.sub and is_general(q):
                self.cover[q.slot]+=cover
            if chief and chief.team==q.team and near(center(q),center(chief),chief):
                self.cover[chief.slot]+=cover
    def locked(self,q):
        if q.owner in self.concealed:return True
        effect=self.confusion.get(q.owner)
        if not effect or effect.team!=q.team:return False
        if 60<=q.owner<80:return True
        if q.aux_guard:return effect.role==q.role and effect.aux_slot==q.slot
        chief=self.officers.get(q.owner) or self.direct.get(q.owner)
        return bool(chief and chief.role==effect.role and chief.team==q.team)
    def readiness(self,q):
        if q.owner in self.concealed:return 1.
        return 1.-max(0.,min(.60,self.confusion[q.owner].reduction)) if self.locked(q) else 1.
    def defense_multiplier(self,q,value):
        return soften_defense(value) if (q.team,q.owner) in self.one_heart else value
    def defense_readiness(self,q):
        # Do not modify readiness() itself. That would also restore attack.
        return self.defense_multiplier(q,self.readiness(q))
    def retreat_defense(self,q):
        return self.withdrawal_defense.get(q.owner,1.)
    def ordinary_defense(self,q):
        # Applied after the native ceiling. Tower-only corrections keep their
        # own retreat rule and never debit opening exposure a second time.
        return self.retreat_defense(q)*self.defense_multiplier(q,self.opening_defense.get(q.slot,1.))
    def standing_factor(self,q):
        value=self.standing.get(q.owner if q.owner<60 else (q.owner,q.slot),1.)
        return self.defense_multiplier(q,value)
    def refresh_attack_windows(self,initial=False):
        t=self.tactics
        if not t or not t.reactions:return
        # A public reaction key may have separate local and friendly timers.
        active={key[0][-1] for key in t.reactions.windows
                if key[1] in ('edge','weizhen') and len(key[0])==5}
        for j in active|self.attack_windows.keys():
            q=self.groups.get(j)
            if not q:continue
            pair=self.ordinary_parts(q,False,window=True)
            if self.attack_windows.get(j,(0,0))==pair:continue
            if pair==(0,0):self.attack_windows.pop(j,None)
            else:self.attack_windows[j]=pair
            if not initial:
                self.troops.pop(j,None)
                if not is_officer(q):self.stats[j]=self.trooper(q,q.role)
                self.attacker_scales=None

    def ordinary_parts(self,q,defending,window=False,*,officer=True):
        w,a=self.tactics.parts(q,'weizhen')
        own,ally=self.tactics.parts(q,'wall' if defending else 'edge')
        gold=getattr(self.tactics,'gold',None)
        direct,nearby,_=gold.parts(q,defending,officer=officer) if gold and not window else (0,0,0)
        return direct+w+own,max(nearby,min(20,a),min(6 if defending else 18,ally))

    def inspiration(self,q,defending=False,*,officer=True,details=None):
        # Read after the skill step. The release and expiry frames are the
        # same for visible actors, officer combat and unrendered soldiers.
        standing=self.standing_factor(q) if defending else 1.
        if self.tactics is None:return standing
        read=self.tactics.reaction
        gold=getattr(self.tactics,'gold',None)
        # Soldier attack is already settled per model (including timed
        # effects). Applying another factor here would double the same aura.
        if defending:
            own,ally=self.ordinary_parts(q,True,officer=officer)
            if officer and gold:
                own+=gold.personal_defense.get(q.key,0)
        elif officer:
            command=self.battle.get(q,'command_attack') if self.battle else 0
            own,ally=self.ordinary_parts(q,False)
            ally=max(ally,command)
        else:own=ally=0
        bonus=own+ally
        penalty=min(13 if defending else 8,read(q,'expose' if defending else 'weaken'))
        # Apply soldier penalties once for visible actors and offscreen reserves.
        # A general and the soldiers in his own slot use different paths.
        if not officer and self.battle:
            penalties=self.battle.soldier_expose if defending else self.battle.soldier_weaken
            penalty=max(penalty,penalties.get(q.slot,0))
        if gold:penalty=max(penalty,gold.parts(q,defending)[2])
        if defending and (q.team,q.owner) in self.one_heart:
            penalty*=1.-ONE_HEART_RELIEF/100.
        normal=max(.25,1.+(bonus-penalty)/100.)
        if details is not None:
            details.update(own=own,ally=ally,enemy=penalty,standing=standing,factor=normal*standing)
        return normal*standing
    def armor_factor(self,q,*,officer=True,dm=1.,role=None,models=None):
        raw=dm*self.defense_readiness(q)*self.inspiration(q,True,officer=officer)*self.ordinary_defense(q)
        if not officer and (q.slot in self.garrison or getattr(q,'aux_guard',False)):
            # A stationed officer changes the guard's armor, never its HP.
            # Apply the old effective-life multiplier *before* the shared
            # curve so readiness, posture and support all use the same cap.
            models=self.models if models is None else models
            if role is None and models is not None and raw>0:
                # Slot zero has its own HP. Average the actual followers'
                # damage after capping each shield or ordinary model.
                members=models.get(q.kind,()) if isinstance(models,dict) else models[q.kind]
                roles=[r for r in members[1:q.full] if 350<=troop_type(r)<375]
                if roles:
                    loss=sum(roles.count(r)/limited_defense(raw*self._guard_support(q,r))
                             for r in dict.fromkeys(roles))
                    return len(roles)/loss
            raw*=self._guard_support(q,q.role if role is None else role)
        return limited_defense(raw)
    def defense_factor(self,q,*,officer=True,dm=1.,models=None):
        # Formation cover is separately accounted for after a hit.
        defense=self.armor_factor(q,officer=officer,dm=dm,models=models)
        return defense/(1.-self.formation_guard.get(q.slot,0.)) if officer else defense
    def outgoing_scales(self,q):
        if self.attacker_scales is None:
            from combat_rules import frontage
            frontage(self.groups,self)
        return self.attacker_scales.get(q.slot,(1.,1.))
    def attack_factor(self,q,stats,*,officer,role=None,am=1.,member=None):
        # Callers multiply by readiness. Include it when testing the knee
        # so that the final multiplier is priced exactly once.
        if q.owner in self.withdrawing:return stats.attack*limited_attack(am)
        power=stats.attack
        if self.war:power*=self.war.modifier(self,q,False,officer,role)
        general,melee=self.outgoing_scales(q)
        if officer:
            power*=general
            if q.slot in self.unrivalled:power*=self.unrivalled[q.slot][1]
            elif q is getattr(self,'player_officer',None) and self.player_solo:power*=self.player_solo[1]
        elif troop_type(q.role if role is None else role) not in RANGED:
            if member is not None and q.slot in getattr(self,'melee_members',{}):
                near,penalty=self.melee_members[q.slot]
                melee=penalty if member in near else 1.
            power*=melee
        power*=am*self.inspiration(q,officer=officer)
        if officer:
            # Preserve the actor's native normalization and own bravery,
            # while including support from allies and deputy tactics.
            base=stats.attack*personal_attack(q.role)/self.stats[q.slot].attack
        else:
            base=self.troop_base(q,q.role if role is None else role).attack
        ready=self.readiness(q)
        if power*ready<=1.70*base or base<=0:return power
        return base*limited_attack(power*ready/base)/ready
    def attack(self,q,*,am=1.):
        return self.attack_factor(q,self.stats[q.slot],officer=is_officer(q),role=q.role,am=am)*self.readiness(q)
    def guard(self,q):
        return damage_taken(q.role) if is_general(q) and q.owner not in self.withdrawing else 1.
    def vitality(self,q):
        # Personal durability only. Escort HP is never a free damage divisor.
        return self.stats[q.slot].hp/self.guard(q)
    def projected_vitality(self,q):
        from escort_rules import projected_vitality
        return projected_vitality(self,q)
    def field_drill(self,q,role):
        if (q.kind not in FIELD_KINDS or not (2<=q.owner<36 or q.owner in getattr(self.scene,'extra',()))
                or q.owner in self.withdrawing or getattr(q,'aux_guard',False)):return ORDINARY
        model=troop_type(role)
        if model not in (352,354,355,357,358,360):return ORDINARY
        if q.slot not in self.drill_targets:
            other=self.groups.get(q.target)
            kind=-1
            if (other and other.team!=q.team and other.kind in FIELD_KINDS
                    and (2<=other.owner<36 or other.owner in getattr(self.scene,'extra',()))
                    and not getattr(other,'aux_guard',False)
                    and soldier_count(other)>0 and not self.locked(q) and level(self,q,other)
                    and (q.x-other.x)**2+(q.z-other.z)**2<=q.reach**2):
                kind=other.kind
                # Mixed bow/shield squads need an actual shield member.
                if kind==3 and not (other.leader and troop_type(other.role) in SHIELDS):
                    roster=self.models
                    if isinstance(roster,dict):members=roster.get(kind,())
                    else:members=roster[kind] if roster and kind<len(roster) else ()
                    if not any(troop_type(r) in SHIELDS for r in members[1:other.full]):kind=-1
            self.drill_targets[q.slot]=kind
        return drill(q.kind,model,self.drill_targets[q.slot])
    def bow_space(self,q):
        # Once per bow group, including offscreen ones. Another enemy
        # can reach the archers even if they are firing at a distant target.
        if q.slot not in self.bow_spacing:
            best=CLEAR**2
            for other in self.groups.values():
                if other.team==q.team or not other.count or abs(q.y-other.y)>600:continue
                dx=q.x-other.x
                if abs(dx)>=CLEAR:continue
                dist2=dx*dx+(q.z-other.z)**2
                if dist2>=best:continue
                if not (2<=other.owner<36 or other.owner in getattr(self.scene,'extra',())
                        or 60<=other.owner<80 or other.aux_guard):continue
                if other.owner in self.withdrawing or self.locked(other) or other.owner in self.concealed:continue
                if not (soldier_count(other) or is_officer(other)):continue
                best=dist2
                if best<=CLOSE**2:break
            self.bow_spacing[q.slot]=bow_pace(q.kind,best**.5)
        return self.bow_spacing[q.slot]
    def cadence(self,q,role):
        if q.owner in self.withdrawing:return 1.
        base=frequency(*self.bonuses[q.slot],role)*self.field_drill(q,role)[2]
        space=1.
        if (q.kind in BOW_SQUADS and troop_type(role)==358
                and (2<=q.owner<36 or q.owner in getattr(self.scene,'extra',())) and not q.aux_guard):
            space=self.bow_space(q)
        if not self.battle:return min(TEMPO_LIMIT,base)*space
        tempo=base*self.battle.modifiers(q,role)[2]
        if self.battle.shared_rhythm(q,role):
            # Match a volley instead of stacking two speed multipliers.
            volley=frequency(*self.bonuses[q.slot],358)*self.battle.borrowed_tempo(q)
            tempo=max(tempo,volley)
        return min(TEMPO_LIMIT,tempo)*space
    def melee_power(self,q):
        # Uncrowded average per melee soldier, for comparing attacker
        # strengths. Exclude every ranged model from this component.
        if self.models is not None:
            self.formation(q,self.models)
            share=1.-self.ranged_share[q.slot]
            if share<=0:return 0.
            power=(self.tempo_attack[q.slot]-self.ranged_attack[q.slot])/share
        else:
            role=350 if is_officer(q) else q.role
            power=self.trooper(q,role).attack*self.cadence(q,role)
        if self.war:
            if q.slot in self.mount_terrain and self.models is not None:
                base,extra=self.mount_terrain[q.slot]
                power=base*(power+extra*self.mounted_attack[q.slot]/share)
            else:power*=self.line.get(q.slot,(1.,1.))[0]
        return power*self.readiness(q)*self.inspiration(q,officer=False)
    def soldier_power(self,q,models=None,*,am=1.):
        # Average attack * frequency per model, avoiding a cross bonus between
        # the archers and swordsmen of the same mixed squad.
        if models is None:models=self.models
        if models is not None:
            self.formation(q,models)
            # Price each model, then multiply by its rate and share.
            power=sum(self.attack_factor(q,stats,officer=False,role=role,am=am)*weight
                      for role,stats,weight in self.attack_roles[q.slot])
        else:
            role=350 if is_officer(q) else q.role
            power=self.attack_factor(q,self.trooper(q,role),officer=False,role=role,am=am)*self.cadence(q,role)
        return power*self.readiness(q)
    def troop_base(self,q,role):
        if q.owner in self.withdrawing:return Stats()
        base=soldier(*self.bonuses[q.slot],role,self.charms[q.slot],self.ally_charms.get(q.slot,BASELINE))
        life,damage,_=self.field_drill(q,role)
        if life!=1. or damage!=1.:base=Stats(base.hp*life,base.attack*damage,base.defense)
        return base
    def _troop_stats(self,q,role):
        if q.owner in self.withdrawing:return Stats()
        base=self.troop_base(q,role)
        boost=self.ally_attack.get(q.slot,1.)
        if boost!=1. and 350<=troop_type(role)<375:
            base=Stats(base.hp,base.attack*boost,base.defense)
        if not self.battle:return base
        hp,attack,_=self.battle.modifiers(q,role,attack=self.attack_windows.get(q.slot,(0,0)))
        if hp==attack==1.:return base
        return Stats(base.hp*hp,base.attack*attack,base.defense)
    def _guard_base(self,q,role):
        # Detached guards can have an ordinary captain. Keep that captain's
        # intrinsic troop rating even as a field officer's aura comes and goes.
        if getattr(q,'aux_guard',False) and q.owner not in self.withdrawing:
            lead,_,intel,_=ratings(q.role)
            return soldier(lead,intel,role)
        return Stats()
    def _guard_support(self,q,role):
        return self._troop_stats(q,role).durability/self._guard_base(q,role).durability
    def trooper(self,q,role):
        stats=self._troop_stats(q,role)
        # Stats.durability is applied to visible maximum HP and reserve
        # damage. Guard support is already counted in armor_factor().
        if q.slot in self.garrison or getattr(q,'aux_guard',False):
            base=self._guard_base(q,role)
            return Stats(base.hp,stats.attack,base.defense)
        return stats
    def escort(self,q):
        if self.models is None:
            return self.trooper(q,350 if is_officer(q) else q.role)
        return self.formation(q,self.models)
    def cover_quality(self,q):
        # Mounted durability pays actual losses, but is not a new source
        # of command-based damage sharing.
        stats=self.escort(q)
        if self.models is not None:return self.escort_quality[q.slot]
        return stats.durability/self.field_drill(q,350 if is_officer(q) else q.role)[0]
    def actor(self,q,k,role):
        if k==0 and (role==q.role or same_deputy_model(q.role,role)) and is_officer(q):
            return self.stats[q.slot]
        return self.trooper(q,role)
    def ranged_fraction(self,q):
        if self.models is None:
            return float(not is_officer(q) and troop_type(q.role) in RANGED)
        self.formation(q,self.models)
        return self.ranged_share[q.slot]
    def formation(self,q,models):
        if q.slot not in self.troops:
            roles=[r for r in models[q.kind][1:q.full] if 350<=troop_type(r)<375]
            if q.leader and 350<=troop_type(q.role)<375:roles.append(q.role)
            if not roles:roles=[350 if is_officer(q) else q.role]
            self.ranged_share[q.slot]=sum(troop_type(r) in RANGED for r in roles)/len(roles)
            # Same model, same squad and same command snapshot. Keep the
            # original member order for the sums (including mixed formations).
            stats={r:self.trooper(q,r) for r in dict.fromkeys(roles)}
            members=[stats[r] for r in roles]
            self.troops[q.slot]=Stats(*(sum(getattr(m,key) for m in members)/len(members)
                                  for key in ('hp','attack','defense')))
            if any(troop_type(r) in MOUNTS for r in stats):
                hp={r:m.hp/self.field_drill(q,r)[0] for r,m in stats.items()}
                self.escort_quality[q.slot]=sum(hp[r] for r in roles)/len(roles)*self.troops[q.slot].defense
            else:self.escort_quality[q.slot]=self.troops[q.slot].durability
            pace={r:self.cadence(q,r) for r in stats}
            self.attack_roles[q.slot]=tuple((r,m,pace[r]*roles.count(r)/len(roles)) for r,m in stats.items())
            power={r:m.attack*pace[r] for r,m in stats.items()}
            parts=[power[r] for r in roles]
            self.tempo_attack[q.slot]=sum(parts)/len(parts)
            self.ranged_attack[q.slot]=sum(v for v,r in zip(parts,roles) if troop_type(r) in RANGED)/len(parts)
            self.mounted_attack[q.slot]=sum(v for v,r in zip(parts,roles) if troop_type(r) in MOUNTS)/len(parts)
        return self.troops[q.slot]
class Reserves:
    """Scale only new losses between two fully off-camera frames, keeping engine spawns/heals."""
    def __init__(self):
        self.previous={}
        self.frame=None
        self.pending={}
        self.paid={}
        self.fractions={}

    def escort_paid(self,q,frame,points):
        """Only the incremental, committed debit on this pool counts."""
        if frame==self.frame and q.slot in self.pending and points>0:
            self.paid[q.slot]=self.paid.get(q.slot,0)+points

    def residual(self,q):
        """Take the shortfall only once, after any successful interceptions."""
        target=self.pending.pop(q.slot,None)
        key=(q.team,q.key,q.capacity,q.count)
        if target is None:return 0
        extra=max(0.,target-self.paid.pop(q.slot,0))+self.fractions.pop(key,0.)
        amount=max(0,round(extra))
        self.fractions[key]=extra-amount
        return amount

    def step(self,groups,cmd,models,crowd=None,native=(),*,morale=None):
        # Same effective spirit and morale as a rendered soldier, including
        # a validated assault. Its +1 level is already in q.spirit.
        from combat_rules import factors
        frame=getattr(crowd,'frame',None)
        continuous=frame is not None and self.frame is not None and 0<frame-self.frame<=120
        self.frame=frame
        self.pending.clear()
        self.paid.clear()
        if not continuous:self.fractions.clear()
        attackers=defaultdict(list)
        mixed=set()
        local=defaultdict(list)
        powers={}
        changes={}
        for q in groups.values():
            if not q.active and 0<q.reserve<=q.capacity<=1000000:
                powers[q.slot]=cmd.formation(q,models)
                if continuous and field_squad(q,cmd.scene):
                    local[q.team,q.owner].append(q)
            if q.owner in cmd.withdrawing:continue
            d=groups.get(q.target)
            if crowd is not None and getattr(crowd,'links',{}).get(q.slot)!=q.target:continue
            if d and d.team!=q.team and not cmd.locked(q) and level(cmd,q,d) and (q.x-d.x)**2+(q.z-d.z)**2<=q.reach**2:
                if (morale is not None and d.team in (0,1) and q.team in (0,1)
                        and field_squad(d,cmd.scene) and field_squad(q,cmd.scene)):
                    attack=factors(q.team,q.spirit,morale,q.script_power,q.assault)[0]
                    defense=factors(d.team,d.spirit,morale,d.script_power,d.assault,
                                    one_heart=(d.team,d.owner) in cmd.one_heart)[1]
                else:
                    attack=cmd.surge_attack.get(q.owner,1.)
                    defense=cmd.defense_multiplier(d,cmd.surge_defense.get(d.owner,1.))
                    if not field_squad(q,cmd.scene):mixed.add(d.slot)
                if is_officer(q) and not soldier_count(q):
                    power=cmd.attack(q,am=attack)
                else:
                    power=cmd.soldier_power(q,models,am=attack)
                    # Only the leader gets 天下無雙. Measure his increment
                    # after the curve rather than boosting the whole squad.
                    if q.slot in cmd.unrivalled:
                        boost=cmd.unrivalled[q.slot][1]
                        extra=cmd.attack(q,am=attack)-cmd.attack(q,am=attack/boost)
                        power+=extra/(1+soldier_count(q))
                attackers[d.slot].append(power/cmd.defense_factor(d,officer=False,dm=defense,models=models))
        nxt={}
        for j,v in powers.items():
            q=groups[j]
            old=self.previous.get((q.team,q.key))
            value=q.reserve
            carry=0.
            tower=j in cmd.tower_targets and (cmd.standing_factor(q)>1. or q.owner in cmd.withdrawing)
            if (q.owner in getattr(cmd,'preparing',()) and old and
                    old[1:3]==(q.capacity,q.count) and 0<old[0]<value):
                # Reject only regeneration of an unchanged reserve pool.
                changes[j]=old[0]
            # Fort fire is settled once by Burn.reserve on a confirmed tick.
            # Presence in a burning base alone does not earn another refund.
            if old and old[1]==q.capacity and old[2]==q.count and (j in attackers or tower) and j not in native:
                loss=old[0]-value
                if 0<loss<q.capacity*.5:
                    if j in attackers:
                        atk=sum(attackers[j])/len(attackers[j])
                        scale=atk/v.durability
                        scale*=reserve_factor(q,cmd.scene,models)
                    else:
                        # Tower-only damage is native. Apply earned defense once.
                        scale=1./limited_defense(cmd.standing_factor(q)*cmd.retreat_defense(q))
                    diff=loss*(1.-scale)+old[3]
                    shift=round(diff)
                    carry=diff-shift
                    new=max(1,min(old[0],value+shift))
                    if new!=value:changes[j]=new
                    # Wait until real HP payments finish before charging the
                    # balance. Never amplify tower fire, skills, an actor/pool
                    # change, replenishment, a fresh slot or an unverified hit.
                    if (continuous and j in attackers and j not in mixed
                            and j not in cmd.tower_targets and new<old[0]
                            and field_squad(q,cmd.scene) and known_pool(q)):
                        men=sum(soldier_count(other) for other in local[q.team,q.owner]
                                if abs(q.y-other.y)<=SUPPORT_HEIGHT and
                                (other.x-q.x)**2+(other.z-q.z)**2<=SUPPORT_RADIUS**2)
                        self.pending[j]=(old[0]-new)*(remote_pressure(men)-1.)
                elif not loss:carry=old[3]
            nxt[q.team,q.key]=(value,q.capacity,q.count,carry)
        if self.fractions:
            self.fractions={k:v for k,v in self.fractions.items() if
                            k[:2] in nxt and nxt[k[:2]][1:3]==k[2:] and
                            nxt[k[:2]][0]<=self.previous[k[:2]][0]}
        self.previous=nxt
        return changes
    def applied(self,q,value):
        self.previous[q.team,q.key]=(value,*self.previous[q.team,q.key][1:])
