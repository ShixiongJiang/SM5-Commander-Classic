"""Additional battlefield effects. Each stat combines distinct personal effects and one strongest allied effect."""
from collections import defaultdict
from trait_range import first,orders,expanded,formation_owner
from dataclasses import dataclass
from functools import lru_cache
from balance import (is_general,is_deputy,is_officer,troop_type,SHIELDS,RANGED,
                     SUPPORT_RADIUS,SUPPORT_HEIGHT,ratings,soldier_count,command_rating)

FPS=60
GUARD_MEN=20
GUARD_CAP=20
# Ordinary attack is a percentage. Musou rolls are in percentage points.
WEIWU_OWN=40
WEIWU_ALLY=3
WEIWU_MUSOU=14
WEIWU_ALLY_MUSOU=2
ARRAY_SPECIAL=40  # Relative to the recipient's own special rate.
ARRAY_WARD=50
WOLONG_RANGED=10
# Only modifies the requested share. Soldiers still pay for the entire relief.
TACTICIAN_SCREEN={34:('連環策',50)}
VOLLEY_SUPPRESSION=32
# Tags for the existing battlefield effects of 樂奏, 赤壁烽火 and 連環策.
# Each one is resolved from current local contacts, never a stored order.
COORDINATED=frozenset(('chorus','volley','lure','chain'))
COMMAND_ARTS=frozenset(('rescue_line','silent_raid','joint_watch','read_enemy','dispatch'))
# Only applied to the paid share from nearby fighters. No HP is created.
WATCH_SHARE=450
RESCUE_SHARE=500
RAID_PIN=65
# Personal ordinary hits only. The first opponent is included in the base.
UNRIVALLED={16:(.50,.10,3)}
UNRIVALLED_STEP=.025
UNRIVALLED_BREAK=.57  # extra close escorts required to screen this personal strike
UNRIVALLED_GUARD_STEP=.01
UNRIVALLED_BLOCK=.18
UNRIVALLED_BLOCK_STEP=.01
UNRIVALLED_BLOCK_LIMIT=UNRIVALLED[16][2]

def unrivalled_block(count):
    # Bonus in percentage points on top of 勇, for named light strikes only.
    return UNRIVALLED_BLOCK+UNRIVALLED_BLOCK_STEP*max(0,min(count,UNRIVALLED_BLOCK_LIMIT)-1)

# Ordinary attacks use the attacker's own 勇. Against a named officer the
# positive base curve is softer and 猛將 supplies the upper end instead.
# Deflect overlapping officer attacks. Additional foes must be in direct
# contact and able to fight. Soldiers and deputies retain their full hit.
PARRY={12:(2.20,3)}
SINGLE_COMBAT={12:.25,10:.045,30:.03,3:.05,28:.015,31:.025}
MIGHT_CAP=.25
MIGHT_ORIGIN=75.
MIGHT_TOTAL_CAP=.45

def might(bravery):
    share=min(1.,max(0.,(bravery-MIGHT_ORIGIN)/(100-MIGHT_ORIGIN)))
    return MIGHT_CAP*share*share

def officer_base(role):
    from balance import factor
    bravery=ratings(role)[1]
    raw=factor(bravery,1.)
    return (1.+.65*max(0.,raw-1.))/raw if raw>1. else 1.

def exchange_cap(role):
    return .48 if role==12 else MIGHT_TOTAL_CAP

def exchange_bonus(role,enemy):
    difference=ratings(role)[1]-ratings(enemy)[1]
    return min(exchange_cap(role)-might(ratings(role)[1]),SINGLE_COMBAT.get(role,0.)*(1+difference/100.))

def challengers(groups,cmd):
    if not cmd:return {}
    out={}
    def eligible(a):
        return (a.count>0 and is_general(a) and hp(a)>0 and not cmd.locked(a)
                and a.owner not in cmd.withdrawing
                and (not cmd.battle or a.slot in cmd.battle.active))
    for q in groups.values():
        if q.role not in UNRIVALLED or not eligible(q):continue
        # Count each live enemy slot once, independent of targeting and camera.
        attack,reduction,limit=UNRIVALLED[q.role]
        n=min(limit,sum(1 for a in groups.values() if a.team!=q.team and eligible(a) and close(a,q)))
        human=getattr(cmd,'player_officer',None)
        if (n<limit and human and human.slot not in groups and human.team!=q.team
                and eligible(human) and close(human,q)):n+=1
        # A second and third named enemy each add the same small increment.
        extra=max(0,n-1)
        power=1.+attack+UNRIVALLED_STEP*extra
        guard=reduction+UNRIVALLED_GUARD_STEP*extra
        out[q.slot]=(n,power,1./(1.-guard))
    return out

WHEN={
 'always':'常駐','field':'據點外','fort':'守己方據點','siege':'攻敵方據點',
 'river':'水中、岸邊1格內或船上','rallied':'鬥志正常且兵力≥八成','low':'鬥志≤1','steady':'鬥志≥2',
 'pressed':'接戰且敵兵較多','few':'附近敵兵較多','ring':'被包圍','flank':'敵正攻他隊','duel':'與敵將互攻',
 'early':'開戰首60秒','late':'開戰滿120秒','hurt':'半血以下','full':'兵力≥八成',
 'weaker':'敵勇較低','stronger':'敵勇較高','smart':'己智較高','pursue':'敵半血以下',
 'crowd':'附近友將≥2','ally':'附近有友將','above':'高於敵半格','sub':'任部將',
 'range':'距離≥射程六成','clash':'接戰中',
 'wounded_contact':'體力≤65%且目標在射程內','critical':'體力≤25%','advantage':'己兵至少兩倍','special':'特殊技中',
 'raid':'奇襲時','trap':'埋伏時','plan':'奇襲或埋伏時'}
WHO={'self':'自身','friends':'附近友將','weak':'附近半血友將','army':'本隊士兵',
     'deputy':'本隊副將','near':'附近友兵','guard':'據點守兵',
     'foot':'本隊近戰步兵','bow':'本隊弓兵','rock':'本隊投石兵','shield':'本隊盾兵',
     'horse':'本隊騎兵','riders':'附近騎兵','archers':'附近弓兵','line':'附近盾兵',
     'ranged':'本隊遠程兵','gunners':'守城遠程兵','reserves':'附近副將',
     'escort':'本隊具名部將','vanguard':'本隊突擊兵','infantry':'附近近戰步兵'}
WHAT={'hp':'體力+%d%%','tempo':'頻率+%d%%','attack':'攻擊+%d%%',
      'guard':'普攻減傷%d%%','evade':'輕擊免傷%d%%','ward':'技能減傷%d%%',
      'prepare':'首判提前%d秒','focus':'特殊技延長%d秒','resolve':'受混亂時間−%d%%',
      'scheme':'施混亂時間+%d%%','stand':'普攻減傷%d%%','array':'石兵時長+%d厘秒'}

@dataclass(frozen=True)
class Effect:
    when:str
    who:str
    what:str
    amount:int
    seconds:int=0
    def scaled(self):
        return self.what in ('attack','tempo','hp') and self.when in ('full','few','advantage','smart')
    def peak(self,role,*,command=None):
        if self.what=='guard':
            if command is None:command=100 if role is None else command_rating(role)
            return GUARD_CAP*command/100.
        return self.amount
    def value(self,q,d,t):
        peak=self.peak(q.role)
        if not self.scaled():return peak
        if self.when=='full':ratio=q.count/max(1,q.full)
        elif self.when=='smart':
            if not d:return 0.
            ratio=(ratings(q.role)[2]-ratings(d.role)[2])/40.
        else:
            local=t.numbers[q.slot]
            more,less=local.allies,local.enemies
            if self.when=='few':more,less=less,more
            ratio=(more-less)/max(1,more) if local.enemies else 0.
        return peak*max(0.,min(1.,ratio))
    def text(self,role=None,*,command=None):
        peak=self.peak(role,command=command)
        if self.when=='rescue_line':return f'同心救援，傷將接戰分擔權重×{1+RESCUE_SHARE/100:g}　步攻半血達＋{self.amount}%，援最傷友軍半效'
        if self.when=='silent_raid':return f'潛師襲營，兩小隊隨將合擊　敵將對將普攻－{RAID_PIN}%，步攻＋{self.amount/2:g}%或側擊＋{self.amount}%'
        if self.when=='joint_watch':return f'江東聯防，鬥志≥2分擔權重×{1+WATCH_SHARE/100:g}　接戰20兵減普傷{peak:g}%，同守再護一將'
        if self.when=='read_enemy':return f'十勝料敵，智勝所攻主將　敵將對將普攻及兵攻－{self.amount}%（智差40滿）'
        if self.when=='dispatch':
            return f'調度守軍，優先應對點內最大敵隊　守兵圍攻該隊，近戰效率損失減{self.amount}%'
        if role==4 and self.who=='near' and self.what=='attack':
            return f'本隊士兵攻擊+{WEIWU_OWN}%，附近兩隊將兵攻擊+{self.amount}%'
        if self.when=='flank' and self.who=='friends':return f'解圍時受攻友將普攻減傷至多{peak:g}%（20兵滿）'
        if self.when=='flank' and self.who=='shield':return f'接戰解圍時，本隊盾兵頻率＋{self.amount}%'
        if self.when=='chorus':return f'樂奏　近處兩隊合攻同一敵隊時，合攻士兵頻率＋{self.amount}%'
        if self.when=='volley':return f'友將牽制時本隊遠程兵齊射頻率＋{self.amount}%　親率合擊互攻，單一敵將勇較高時普攻－{VOLLEY_SUPPRESSION}%'
        if self.when=='lure':return '赤壁烽火　孤將互攻，敵勇勝其智及周瑜勇，合擊步兵隨齊射'
        if self.when=='chain':return f'連環策　本隊兩隊合攻，以智代統，依弓兵節奏再快{self.amount}%'
        if (self.when,self.who,self.what)==('ally','friends','guard'):
            return f'自身及友將按各自身邊友兵普攻減傷，20兵滿{peak:g}%'
        if self.scaled():
            rule={'full':'本隊兵力比例','few':'敵兵優勢比例','advantage':'我兵優勢比例','smart':'智優勢÷40'}[self.when]
            return WHO[self.who]+WHAT[self.what]%self.amount+'×'+rule+'（最高一倍）'
        lead='' if self.when=='always' else WHEN[self.when]+'，'
        if self.who=='guard' and self.what=='hp':
            return lead+WHO[self.who]+f'防禦+{self.amount}%（計入防禦上限）'
        if self.what=='guard':
            return lead+WHO[self.who]+f'普攻減傷至多{peak:g}%（20兵滿）'
        note='，持續%d秒，每戰一次'%self.seconds if self.seconds else ''
        if self.what=='array':
            return f'守己方據點且特殊技中，石兵基礎時長+{self.amount/100:g}秒'
        return lead+WHO[self.who]+WHAT[self.what]%self.amount+note

def parse(string):
    result=[]
    for item in string.split(','):
        when,who,what,*values=item.split()
        # Ordinary guard has no individual coefficient in the roster.
        if what=='guard':
            if values:raise ValueError('Guard accepts no per-officer amount')
            entry=Effect(when,who,what,GUARD_CAP)
        else:
            entry=Effect(when,who,what,*map(int,values))
        entry.text()
        result.append(entry)
    return tuple(result)

# These effects replace the old basic rule, without adding another trait.
BASIC={k:parse(v) for k,v in {
 '不屈':'critical self stand 42 7','改修':'fort guard hp 6',
 '匈奴':'field horse tempo 9','粉碎':'siege foot attack 9',
 '調達':'field deputy hp 7','節約':'late shield attack 9',
 '親越':'few foot tempo 8','動員':'crowd army tempo 5',
 '召募':'few deputy guard'}.items()}

# Keyed by the real roster ID. A borrowed appearance never inherits its model's traits.
from officer_identity import TACTICS
from historical import OFFICERS
BOOK={role:parse(spec) for role,spec in TACTICS.items()}

# A 戰法 is a balance adjustment. Several officers may use the same one.
# Common officers get one small, conditional benefit in their own field.
# Do not give it to a named specialist as a second copy of an existing bonus.
SCHOOL={}
def school(labels,spec):
    for tag in labels.split():
        if tag in SCHOOL or tag in BASIC:raise ValueError(tag)
        SCHOOL[tag]=parse(spec)

school('一心 名聲 人脈','ally reserves guard')
school('使役 富豪 工面 徵稅 運搬','crowd deputy hp 6')
school('屯田 築城 堅牢','fort guard hp 5')
school('規律 堅守 石兵','fort guard tempo 5')
school('智囊 策士 幻術 封殺','clash ranged tempo 5')
school('消火 法律 明鏡 諫止','fort friends ward 9')
school('果敢 功名 昂揚','early vanguard tempo 6')
school('豪傑 猛者 莽撞','duel foot attack 6')
school('山戰','above bow attack 6')
school('森戰 賊徒','flank foot tempo 6')
school('水戰 操舵','river army tempo 6')
school('眼力 言毒 扇動','range bow attack 6')
school('詩想 樂奏 文化','ally friends ward 7')
school('血路 醫術 慰撫','few weak guard')
school('小心 慎重 寡欲 泰然','steady shield hp 5')
school('頑健 短慮 粗忽','hurt foot tempo 5')
school('動轉 優柔','late deputy guard')
school('教化 調練 能吏 督勵','full deputy attack 6')
school('論客','clash deputy guard')
# These new lead traits only need a school for the added ordinary officers.
# Existing player-created loadouts keep their original tactic selection.
HISTORY_SCHOOL={k:parse(v) for k,v in {
    '長驅':'field horse tempo 5','親鮮':'field horse tempo 5',
    '山越':'flank foot tempo 5','直情':'duel foot attack 5',
    '解毒':'few weak guard','地利':'above foot tempo 5',
    '護衛':'ally reserves guard','發明':'siege rock tempo 5',
    '振興':'fort guard hp 5'}.items()}

@lru_cache(None)
def effects(role):
    from personality import LABELS
    return tactic_school(role,LABELS.get(role,()))

def custom_tactic_source(tags):
    return next((tag for tag in tags if tag in BASIC or tag in SCHOOL),None)

def tactic_school(role,tags):
    # Stock and historical officers keep their original 戰法 even if all
    # shared 個性 are removed. Only custom profiles derive a new school.
    from personality import ORIGINAL_LABELS
    if role is None or role>=5000:
        tag=custom_tactic_source(tags)
        return (BASIC.get(tag) or SCHOOL[tag]) if tag else ()
    tags=ORIGINAL_LABELS.get(role,())
    if not tags:return ()
    if role in BOOK:return BOOK[role]
    if role in OFFICERS and tags[0] in HISTORY_SCHOOL:return HISTORY_SCHOOL[tags[0]]
    return BASIC.get(tags[0]) or SCHOOL[tags[0]]

def hp(q):
    return q.hp if q.observed is None else q.observed

def fierce(a,d):
    """猛者 belongs to the attacking officer alone and checks the struck officer."""
    from personality import LABELS
    from san14 import FIERCE_DAMAGE
    if (d and a.team!=d.team and a.count and d.count and is_general(a) and is_general(d)
            and 0<hp(d)<=500 and hp(a)>0 and '猛者' in LABELS.get(a.role,())):
        return FIERCE_DAMAGE/100.
    return 0.

def close(a,b):
    return (abs(a.y-b.y)<=SUPPORT_HEIGHT and
            (a.x-b.x)**2+(a.z-b.z)**2<=SUPPORT_RADIUS**2)

def contact(a,b):
    return (b is not None and a.team!=b.team and a.count and b.count and
            abs(a.y-b.y)<=SUPPORT_HEIGHT and (a.x-b.x)**2+(a.z-b.z)**2<=a.reach**2)

LOCAL={'army','deputy','escort','foot','bow','rock','shield','horse','ranged','vanguard'}
TYPES={'bow':'bow','archers':'bow','riders':'horse','horse':'horse','rock':'rock',
       'gunners':'ranged','shield':'shield','line':'shield','ranged':'ranged',
       'foot':'foot','infantry':'foot','vanguard':'vanguard'}
@lru_cache(None)
def classes(role,kind):
    r=troop_type(role)
    if not 350<=r<375:return ()
    if r in RANGED:return ('all','ranged','bow' if r==358 else 'rock')
    from unit_matchups import MOUNTS
    if r in MOUNTS:return ('all','horse')
    if r in SHIELDS:return ('all','foot','shield')
    if r==354:return ('all','foot','vanguard')
    return ('all','foot')

def grant(target,key,n):
    target[key]=max(n,target.get(key,0))


def supported_guard(amount,soldiers):
    """Only ordinary 戰法 guard. Every recipient supplies its own headcount."""
    return min(GUARD_CAP,amount*(min(GUARD_MEN,max(0,soldiers))/GUARD_MEN))

def same_command(source,target,player=None):
    """The player's attached squads can have independent native owner IDs."""
    return (source.team==target.team and
            (source.owner==target.owner or target.owner in getattr(source,'company',()) or
             player is not None and formation_owner(source,player)==formation_owner(target,player)))

def named_subordinate(source,target):
    return (not source.sub and same_command(source,target)
            and bool(target.sub or target.owner!=source.owner))

def own_troops(source,target):
    # A named subordinate leads the soldiers in their own squad. They are
    # another friendly officer for the rest of the formation.
    return (source.owner==target.owner and (not source.sub or source.slot==target.slot)
            or (target.team==source.team and target.owner in getattr(source,'company',())))

class Battlefield:
    """Snapshot of real contacts and local auras. No timers run on wall time."""
    def __init__(self,t,paused=(),special=()):
        player=getattr(t,'company_leader',None)
        self.officers=defaultdict(dict)
        self.officer_parts={}
        self.guard_rotation={}
        self.linked={}
        self.rhythm=set()
        self.soldiers=defaultdict(dict)
        self.troop_orders={}
        self.protected=set()
        self.wolong=set()
        self.plan_recipients={}
        self.screens={}
        self.eligible=defaultdict(list)
        self.engaged=set()
        self.ring=set()
        self.soldier_expose={}
        self.soldier_weaken={}
        self.active_passives=defaultdict(list)
        self.active=set()
        self.plans=defaultdict(list)
        self.stands={}
        self.array={}
        self.cache={}
        foes=defaultdict(set)
        sides=defaultdict(list)
        for q in t.groups.values():
            sides[q.team].append(q)
            d=t.groups.get(q.target)
            if q.owner in t.inactive or not contact(q,d):continue
            self.engaged.update((q.slot,d.slot))
            if is_general(q):foes[d.slot].add(q.slot)
        # Reaction effects use the same strongest-only caps as tactics.
        # Read the prior tick here so no officer benefits from iteration order.
        if t.reactions is not None:
            for q in t.groups.values():
                if q.owner in t.inactive:continue
                if getattr(t.reactions,'typed',None):
                    for (kind,stat),personal,ally in t.reactions.troop_parts(t.frame,q):
                        self.troop_bonus(q,kind,stat,('pulse',kind),personal,ally)
                if not is_officer(q):continue
                for effect,stat in (('endure','guard'),('brace','evade')):
                    personal,ally=t.parts(q,effect)
                    if personal or ally:self.officer_bonus(q,stat,personal,ally)
                if not is_general(q):continue
                for effect,kind in (('drill','all'),('volley','ranged'),('charge','horse')):
                    personal,ally=t.parts(q,effect)
                    if personal or ally:
                        for a in sides[q.team]:
                            if same_command(q,a,player) and close(q,a):
                                local=own_troops(q,a)
                                self.troop_bonus(a,kind,'tempo',effect,personal if local else 0,
                                                 ally if local else max(personal,ally))
        def award(a,e,amount):
            if a.owner in t.withdrawing:return False
            if e.what=='guard':
                if not a.count:return False
                amount=supported_guard(amount,t.numbers[a.slot].allies)
                if amount<=0:return False
            own=a.slot==q.slot or (is_deputy(a) and same_command(q,a) and not q.sub)
            self.officer_bonus(a,e.what,amount if own else 0,0 if own else amount)
            return True
        from personality import LABELS
        for q in t.generals:
            if not q.count or hp(q)<=0 or q.owner in t.inactive:continue
            self.active.add(q.slot)
            local=t.numbers[q.slot]
            if local.enemies>=max(20,2*local.allies) or len(foes[q.slot])>=3:
                self.ring.add(q.slot)
            passive=t.effective[q.slot]
            if passive.ring_special and q.slot in self.ring:
                self.officer_bonus(q,'special',passive.ring_special,0)
                self.active_passives[q.slot].append('一心')
            expose=False
            if passive.soldier_expose:
                opponent=t.groups.get(q.target)
                # An officer must be involved in a live attack in either
                # direction. Idle proximity and soldier-only contact do not count.
                attacking=(contact(q,opponent) and is_general(opponent) and hp(opponent)>0
                           and (opponent.owner not in paused or opponent.owner in t.withdrawing))
                expose=attacking or any(hp(t.groups[j])>0 for j in foes[q.slot])
            if expose or passive.soldier_weaken:
                nearby_foes=[a for a in sides[1-q.team] if soldier_count(a) and close(q,a)
                             and (a.owner not in paused or a.owner in t.withdrawing)]
                if expose and nearby_foes:
                    self.active_passives[q.slot].append('妙算')
                    for a in first(q,nearby_foes,formations=True,count=3,player=player):
                        grant(self.soldier_expose,a.slot,passive.soldier_expose)
                if passive.soldier_weaken:
                    fighters=[a for a in nearby_foes if a.owner not in t.inactive]
                    if fighters:self.active_passives[q.slot].append('詭計')
                    for a in first(q,fighters,formations=True,count=3,player=player):
                        grant(self.soldier_weaken,a.slot,passive.soldier_weaken)
            rules=effects(q.role)
            if not rules and q.role<5000:continue
            d=t.groups.get(q.target)
            if not contact(q,d):d=None
            nearby=None
            if q.role in TACTICIAN_SCREEN and q.count:
                trait,amount=TACTICIAN_SCREEN[q.role]
                if trait in LABELS.get(q.role,()):
                    for a in sides[q.team]:
                        if own_troops(q,a) and close(q,a):
                            grant(self.screens,a.slot,amount)
            def local():
                nonlocal nearby
                if nearby is None:
                    nearby=[a for a in sides[q.team] if a.count and a.owner not in t.inactive and t.same_army(q,a) and
                            (not is_officer(a) or hp(a)>0) and close(q,a)]
                return nearby
            def recipients():
                return [a for a in local() if a.slot!=q.slot and is_general(a)]
            labels=LABELS.get(q.role,())
            if '八陣圖' in labels:
                owners=expanded({q.owner,*(a.owner for a in orders(q,local(),player=player))},player)
                if '八陣圖' in labels:
                    for a in first(q,recipients(),count=3):
                        self.officer_bonus(a,'special',0,ARRAY_SPECIAL)
                    self.protected.update(a.slot for a in local() if a.owner in owners)
            targets=None
            for index,e in enumerate(rules):
                if e.what=='guard' and not q.count:continue
                # A synthetic target can spawn inside an enemy fort. The simulator
                # checks this order against the current defender each tick.
                if (e.when=='siege' and e.who=='army' and e.what=='attack'
                        and getattr(t,'static_export',False) and getattr(t.scene,'dynamic_field_auras',False)):continue
                if e.when in COMMAND_ARTS:
                    if not q.sub and not getattr(t,'static_export',False) and self.command_art(q,d,t,e,local(),sides):
                        self.eligible[q.slot].append(index)
                    continue
                if e.when in COORDINATED:
                    if targets is None:targets=self.coordinated(q,t,first(q,[a for a in local() if soldier_count(a) and contact(a,t.groups.get(a.target))],formations=True,player=player))
                    if self.coordinate(q,t,targets,e,foes):self.eligible[q.slot].append(index)
                    continue
                if e.what=='stand':
                    self.stands[q.slot]=e
                    continue
                if e.what=='scheme':
                    self.plans[q.team].append((q,e,index))
                    if e.who!='self':
                        self.plan_recipients[q.slot]={a.slot for a in first(q,recipients())}
                    continue
                if e.what=='array':
                    if q.slot in t.station and (q.team,q.role) in special:
                        self.array[q.slot]=e.amount
                        self.eligible[q.slot].append(index)
                    continue
                # Relief requires two live contacts. A stale target order,
                # an idle foe or a friend outside support range grants nothing.
                if e.when=='flank' and e.who in ('friends','shield'):
                    if not d or d.hp<=0 or d.owner in t.inactive:continue
                    ally=t.groups.get(d.target)
                    if (not contact(d,ally) or ally.slot==q.slot or not is_general(ally)
                        or ally.team!=q.team or not close(q,ally)):continue
                    if e.who=='friends':
                        if not award(ally,e,e.peak(q.role)):continue
                    else:
                        for squad in sides[q.team]:
                            if same_command(q,squad,player) and close(q,squad):
                                self.give_troops(q,squad,'shield',e.what,e.amount,e)
                    self.eligible[q.slot].append(index)
                    continue
                if (e.when,e.who,e.what)==('ally','friends','guard'):
                    # This aura includes its caster even without another officer.
                    applied=False
                    for ally in [q,*first(q,recipients())]:
                        if ally.team==q.team:
                            applied |= award(ally,e,e.peak(q.role))
                    if applied:self.eligible[q.slot].append(index)
                    continue
                amount=e.value(q,d,t)
                if not amount or (not e.scaled() and not self.check(e.when,t,q,d)):continue
                if q.role==4 and e.who=='near' and e.what=='attack':
                    from personality import LABELS
                    if not q.count or '魏武之略' not in LABELS.get(q.role,()):continue
                    chosen=orders(q,local(),player=player)
                    owners=expanded({a.owner for a in chosen},player)
                    self.officer_bonus(q,'musou',WEIWU_MUSOU,0)
                    for a in chosen:
                        if not is_general(a):continue
                        self.officer_bonus(a,'musou',0,WEIWU_ALLY_MUSOU)
                        self.officer_bonus(a,'command_attack',0,WEIWU_ALLY)
                    for a in local():
                        own=own_troops(q,a)
                        if own or a.owner in owners:
                            power=WEIWU_OWN if own else WEIWU_ALLY
                            grant(self.troop_orders,a.slot,power)
                            self.give_troops(q,a,'all','attack',power,'魏武之略')
                    self.eligible[q.slot].append(index)
                    continue
                if e.what!='guard':self.eligible[q.slot].append(index)
                if e.who=='self':
                    if award(q,e,amount) and e.what=='guard':self.eligible[q.slot].append(index)
                    continue
                if e.who in ('guard','gunners'):
                    site=t.station.get(q.slot)
                    if site is not None:
                        for a in sides[q.team]:
                            if a.owner==60+site and a.owner not in t.withdrawing and t.sites.get(a.slot)==site:
                                self.give_troops(q,a,TYPES.get(e.who,'all'),e.what,amount,e)
                    continue
                rows=local()
                if e.who in ('friends','weak','escort'):
                    rows=first(q,[a for a in recipients() if (e.who!='weak' or hp(a)<=500)
                                  and (e.who!='escort' or named_subordinate(q,a))])
                elif e.who in ('reserves','deputy'):
                    rows=first(q,[a for a in rows if is_deputy(a) and (e.who!='deputy' or same_command(q,a,player))])
                elif e.who not in LOCAL:
                    # Nearby troop tactics count distinct friendly formations.
                    # Leave the local squad in its own formation.
                    troops=[a for a in rows if soldier_count(a)]
                    rows=first(q,troops,formations=True,player=player)
                applied=False
                for a in rows:
                    if e.who in LOCAL and not same_command(q,a,player):continue
                    if e.who in ('friends','weak','escort'):
                        if a.slot==q.slot or not is_general(a):continue
                        if e.who=='weak' and hp(a)>500:continue
                        if e.who=='escort' and not named_subordinate(q,a):continue
                        applied |= award(a,e,amount)
                    elif e.who in ('deputy','reserves'):
                        if is_deputy(a):applied |= award(a,e,amount)
                    else:
                        self.give_troops(q,a,TYPES.get(e.who,'all'),e.what,amount,e)
                if applied and e.what=='guard':self.eligible[q.slot].append(index)
    def command_art(self,q,d,t,e,nearby,sides):
        """Only troops within support range can carry out a leader's order.
        Recompute on each snapshot so stale orders confer no continuing bonus.
        """
        def fighting(a):
            target=t.groups.get(a.target)
            return (a.owner not in t.inactive and hp(a)>0 and contact(a,target)
                    and hp(target)>0 and target.owner not in t.inactive)
        def engaged(a):
            return (a.slot in self.engaged and (fighting(a) or any(
                b.target==a.slot and fighting(b) for team,rows in sides.items()
                if team!=a.team for b in rows)))
        if e.when=='dispatch':
            # The commander directs the base itself. Do not redirect existing
            # targets or apply the relief to field troops, towers or archers.
            site=t.station.get(q.slot)
            if site is None:return False
            enemies=[a for a in t.generals if a.team!=q.team and not a.sub and
                     a.count and hp(a)>0 and t.sites.get(a.slot)==site
                     and a.owner not in t.inactive]
            if not enemies:return False
            def threat(chief):
                men=sum(soldier_count(a) for a in sides[chief.team] if a.count
                        and own_troops(chief,a) and t.sites.get(a.slot)==site
                        and a.owner not in t.inactive)
                return men,-chief.slot
            chief=max(enemies,key=threat)
            chosen=False
            for a in sides[q.team]:
                if (a.owner!=60+site or t.station.get(a.slot)!=site
                        or not soldier_count(a) or not fighting(a)):continue
                foe=t.groups[a.target]
                if t.sites.get(foe.slot)==site and own_troops(chief,foe):
                    grant(self.guard_rotation,a.slot,e.amount)
                    chosen=True
            return chosen
        own=[a for a in nearby if own_troops(q,a) and soldier_count(a)]
        if not own:return False
        if e.when=='rescue_line':
            # Rally one injured neighbouring formation as well as our own.
            ally=min((a for a in nearby if not a.sub and is_general(a) and a.owner!=q.owner
                      and hp(a)<1000 and engaged(a)),
                     key=lambda a:(hp(a),(a.x-q.x)**2+(a.z-q.z)**2,a.slot),default=None)
            wound=min(hp(q) if hp(q)<1000 and engaged(q) else 1000,hp(ally) if ally else 1000)
            strength=e.amount*min(1.,(1000-wound)/500)
            if strength<=0:return False
            hit=False
            for a in nearby:
                personal=own_troops(q,a)
                if not personal and (not ally or not own_troops(ally,a)):continue
                if soldier_count(a) and fighting(a):
                    self.give_troops(q,a,'foot','attack',strength if personal else strength/2,e)
                    if personal:grant(self.screens,a.slot,RESCUE_SHARE)
                    hit=True
            return hit
        if e.when=='joint_watch':
            if q.spirit<2:return False
            line=[a for a in own if fighting(a)]
            men=sum(soldier_count(a) for a in line)
            if not men:return False
            for a in line:grant(self.screens,a.slot,WATCH_SHARE)
            self.officer_bonus(q,'guard',supported_guard(e.peak(q.role),men),0)
            site=t.station.get(q.slot)
            if site is not None:
                allies=[a for a in nearby if a.owner!=q.owner and not a.sub and is_general(a)
                        and t.station.get(a.slot)==site and engaged(a)]
                for a in first(q,allies,count=1):
                    support=min(men,t.numbers[a.slot].allies)
                    self.officer_bonus(a,'guard',0,supported_guard(e.peak(q.role),support))
            return True
        if not d or not is_general(d) or hp(d)<=0 or d.owner in t.inactive:return False
        if e.when=='silent_raid':
            strike=[a for a in own if a.target==d.slot and fighting(a)]
            if len(strike)<2:return False
            other=t.groups.get(d.target)
            flank=fighting(d) and not same_command(q,other,getattr(t,'company_leader',None))
            self.officer_bonus(d,'volley_suppression',0,RAID_PIN)
            for a in strike:
                self.give_troops(q,a,'foot','attack',e.amount if flank else e.amount/2,e)
            return True
        if e.when=='read_enemy':
            diff=ratings(q.role)[2]-ratings(d.role)[2]
            if diff<=0 or d.sub or not any(fighting(a) for a in own):return False
            strength=e.amount*min(1.,diff/40)
            hit=False
            for a in sides[d.team]:
                if (own_troops(d,a) and a.owner not in t.inactive and soldier_count(a)
                        and close(q,a) and fighting(a)):
                    grant(self.soldier_weaken,a.slot,strength)
                    hit=True
            if hit:self.officer_bonus(d,'volley_suppression',0,strength)
            return hit
        return False

    @staticmethod
    def coordinated(chief,t,allies):
        # Count distinct nearby squads actually engaging the same enemy
        # formation. Merely having an order or standing by is insufficient.
        if chief.hp<=0:return {}
        targets=defaultdict(list)
        for a in allies:
            if a.hp<=0 or a.owner in t.inactive or not close(chief,a) or not soldier_count(a):continue
            foe=t.groups.get(a.target)
            if not contact(a,foe) or foe.hp<=0:continue
            targets[foe.owner].append(a)
        return {owner:rows for owner,rows in targets.items() if len(rows)>=2}
    def coordinate(self,q,t,targets,e,foes):
        active=False
        for owner,rows in targets.items():
            if e.when=='chain':
                # The commander must be engaged with the same formation.
                d=t.groups.get(q.target)
                own=[a for a in rows if same_command(q,a,getattr(t,'company_leader',None))]
                if len(own)<2 or not contact(q,d) or d.hp<=0 or d.owner!=owner:continue
                for a in own:
                    self.linked[a.slot]=ratings(q.role)[2]
                    self.give_troops(q,a,'all','tempo',e.amount,e)
                    self.rhythm.add(a.slot)
                active=True
            elif e.when=='chorus':
                for a in rows:self.give_troops(q,a,'all','tempo',e.amount,e)
                active=True
            else:
                for a in rows:
                    d=t.groups[a.target]
                    ally=t.groups.get(d.target)
                    if d.owner in t.inactive or not is_general(d) or not contact(d,ally) or not is_general(ally):continue
                    if ally.owner in t.inactive or ally.hp<=0 or not close(q,ally):continue
                    if e.when=='volley':
                        if not same_command(q,a,getattr(t,'company_leader',None)):continue
                        self.give_troops(q,a,'ranged','tempo',e.amount,e)
                        # Only the officer exposing himself to the coordinated
                        # volley. His troops and other attackers keep their power.
                        if (a.slot==q.slot==ally.slot and len(foes[q.slot])==1
                                and ratings(d.role)[1]>ratings(q.role)[1]):
                            self.officer_bonus(d,'volley_suppression',0,VOLLEY_SUPPRESSION)
                    else:
                        _,valor,intel,_=ratings(d.role)
                        # A general charging ahead can be drawn into the volley.
                        # Cover from another attacking general closes that window.
                        if len(foes[ally.slot])!=1:continue
                        if valor<=max(intel,ratings(q.role)[1]) or ally.target!=d.slot or not contact(ally,d):continue
                        self.rhythm.add(a.slot)
                    active=True
        return active
    def check(self,when,t,q,d):
        if when=='always':return True
        if when=='wounded_contact':
            return d is not None and (q.hp if q.observed is None else q.observed)<=650
        if when=='pressed':return q.slot in self.engaged and t.condition('few',q,d)
        if when=='fort':return q.slot in t.station
        if when=='ring':return q.slot in self.ring
        if when=='clash':return q.slot in self.engaged
        if when=='ally':return bool(t.friends[q.slot])
        if when=='duel':return d is not None and is_officer(d) and d.target==q.slot
        key={'full':'ready','crowd':'many','stronger':'strongfoe','smart':'smarter',
             'pursue':'hurtfoe','advantage':'strong'}.get(when,when)
        return t.condition(key,q,d)
    def get(self,q,key):
        return self.officers.get(q.slot,{}).get(key,0)
    def shared_rhythm(self,q,role):
        return q.slot in self.rhythm and (q.slot in self.linked or 'foot' in classes(role,q.kind))
    def officer_bonus(self,q,stat,personal,ally):
        key=q.slot,stat
        own,best=self.officer_parts.get(key,(0,0))
        own+=personal
        best=max(best,ally)
        self.officer_parts[key]=own,best
        # The ordinary guard cap and independent Last Stand are unchanged.
        total=own+best
        if stat=='guard':total=min(max(GUARD_CAP,own,best),total)
        self.officers[q.slot][stat]=total

    def parts(self,q,stat):
        return self.officer_parts.get((q.slot,stat),(0,0))

    def give_troops(self,source,target,kind,stat,value,effect):
        own=own_troops(source,target)
        self.troop_bonus(target,kind,stat,(source.role,effect),
                         value if own else 0,0 if own else value)

    def wolong_bonus(self,q,a):
        self.wolong.add(a.slot)
        for stat in ('attack','tempo'):
            self.give_troops(q,a,'ranged',stat,WOLONG_RANGED,'伏龍')

    def troop_bonus(self,q,kind,stat,effect,personal,ally):
        # A mixed squad must resolve the best ally separately per model.
        # Deduplicate an ability that selected the same recipient twice.
        entries=self.soldiers[q.slot]
        key=kind,stat,effect
        # The first entry may be a net penalty. Comparing against an
        # imaginary zero here used to remove negative formation traits.
        old=entries.get(key)
        entries[key]=(personal,ally) if old is None else (max(old[0],personal),max(old[1],ally))

    def troop_totals(self,q,tags,borrowed=False,attack=(0,0)):
        own=[0.,attack[0],0.]
        best=[0.,attack[1],0.]
        for (kind,stat,effect),(personal,ally) in self.soldiers.get(q.slot,{}).items():
            if kind not in tags or (borrowed and isinstance(effect,tuple) and effect[-1:] == ('伏龍',)):continue
            k=0 if stat=='hp' else 1 if stat=='attack' else 2
            own[k]+=personal
            # Duplicate copies of a named passive cannot amplify themselves.
            # Reaction parts have already been resolved by distinct source.
            if not personal or not isinstance(effect,tuple) or not isinstance(effect[0],int):
                best[k]=max(best[k],ally)
        own[1]=max(-75.-best[1],own[1])
        return tuple(1.+(a+b)/100. for a,b in zip(own,best))

    def escort_hp(self,q):
        return self.troop_totals(q,('all',))[0]
    def borrowed_tempo(self,q):
        # 連環策 and 赤壁烽火 cannot copy 伏龍's ranged-only bonus to melee.
        return self.modifiers(q,358,borrowed=True)[2]
    def modifiers(self,q,role,*,borrowed=False,attack=(0,0)):
        if not self.soldiers.get(q.slot) and attack==(0,0):return (1.,1.,1.)
        key=(q.slot,q.kind,troop_type(role),borrowed,attack)
        if key not in self.cache:
            tags=classes(role,q.kind)
            self.cache[key]=self.troop_totals(q,tags,borrowed,attack) if tags else (1.,1.,1.)
        return self.cache[key]
    def plan_source(self,q,kind):
        if kind not in ('奇襲','埋伏'):return 0,None
        own=best=0
        source=ally=None
        for a,e,index in self.plans.get(q.team,()):
            if e.when!='plan' and (e.when=='raid')!=(kind=='奇襲'):continue
            if e.who=='self':
                if a.slot!=q.slot:continue
            elif q.slot not in self.plan_recipients.get(a.slot,()):continue
            if a.slot==q.slot:
                own+=e.amount
                source=(a.team,a.role,index)
            elif e.amount>best:
                best,ally=e.amount,(a.team,a.role,index)
        return own+best,ally or source
    def plan(self,q,kind):
        return self.plan_source(q,kind)[0]

class LastStand:
    """One proc per named officer per battle, independent of camera and formation."""
    def __init__(self):
        self.spent={}
    def protect(self,frame,q,battle,health,ready,escort_contact=False):
        key=f'{q.team}/{q.role}'
        rule=battle.stands.get(q.slot)
        if not rule:return 0
        if (key not in self.spent and ready and (escort_contact or q.slot in battle.engaged) and 10<health<=250):
            self.spent[key]=frame+rule.seconds*FPS
        return rule.amount if frame<self.spent.get(key,0) else 0

