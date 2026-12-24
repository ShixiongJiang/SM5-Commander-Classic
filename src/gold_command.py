"""Formation attributes for one live or simulated battle snapshot."""
from collections import defaultdict
from balance import ratings, is_general, is_officer, soldier_count, ONE_HEART_RELIEF
from character_actions import identity
from personality import LABELS
from specialties import contact, hp, fierce
from trait_range import first, within, post_aid
from adviser_relief import male_officer
from woodland import forest_id
from san14 import AURAS, HEXES, CAMP, DESCRIPTIONS, FIERCE_DAMAGE, PERSONAL_ARMOR, STEADFAST_DEFENSE

ORDER=frozenset(DESCRIPTIONS)|{"王佐之才"}
WATER_TRAITS=frozenset(('水戰','操舵','山越','親鮮','親越','親蠻'))

def living(q):
    return q.count and (not is_officer(q) or hp(q)>0)

def _falls(t,leaders):
    # Only a confirmed death counts. A squad omitted from a partial snapshot
    # or changing sides in a story event is not an elimination.
    r=t.reactions
    if r is None or not hasattr(r,'__dict__'):return {}
    names={'昂揚','怒髮','詩想','消沉'}
    now=t.frame
    prev,history,before=getattr(r,'nearby_losses',({}, {},-1))
    if now<before:prev,history={},{}
    defeated=getattr(r,'defeated',{})
    active={identity(q):q for q in t.generals if not q.sub and living(q)
            and defeated.get(q.owner)!=q.role}
    changes=[]
    for key,previous in prev.items():
        a=t.groups.get(previous.slot)
        # Mirror HP can hit zero while the visible actor still has HP.
        # Never infer a defeat from disappearance or a change of sides alone.
        if defeated.get(previous.owner)==previous.role:
            changes.append(previous)
        elif a is not None and identity(a)==key and hp(a)<=0 and (a.observed is not None or not a.active&1):
            changes.append(a)
    history={k:v for k,v in history.items() if v>now}
    for a in changes:
        for q in leaders:
            if (q.owner!=a.owner and within(q,a) and names.intersection(LABELS.get(q.role,()))):
                if t.same_army(q,a) or t.opposed(q,a):
                    history[identity(q),t.same_army(q,a)]=now+900
    r.nearby_losses=active,history,now
    return history

class CommandTraits:
    def __init__(self,t,skill_types):
        self.borrowed={}
        self.changes={}
        self.values={}
        self.personal_defense={}
        # An officer and their followers can occupy the same group slot.
        # Keep the duel-only portion separate from the formation's total.
        self.officer_only={}
        self.special=defaultdict(int)
        self.recovery=defaultdict(int)
        self.fire=set()
        self.fire_guard={}
        self.one_heart=set()
        self.traps={}
        self.prepared_immune=set()
        self.disarm=set()
        units=defaultdict(list)
        leaders={}
        sources=[]
        hits=defaultdict(set)
        # The editor gives P1's followers independent native owner IDs. Only
        # the verified, currently attached company shares a formation here.
        human=next((a for a in t.generals if getattr(a,'human',False) and living(a)
                    and a.owner not in t.inactive and getattr(a,'company',None)),None)
        attached={(a.team,a.owner):(human.team,human.owner) for a in t.groups.values()
                  if a.owner in human.company and a.owner not in t.inactive
                  and living(a) and t.same_army(human,a)} if human else {}
        for q in t.groups.values():
            if not living(q):continue
            k=q.team,q.owner
            if attached:k=attached.get(k,k)
            units[k].append(q)
            if is_general(q):
                # 本隊 includes a living named deputy. The resistance itself
                # persists through the very conditions that silence commands.
                if '一心' in LABELS.get(q.role,()):self.one_heart.add(k)
                if k not in leaders or (not q.sub and leaders[k] is not human):leaders[k]=q
                if q.owner not in t.inactive:sources.append(q)
            d=t.groups.get(q.target)
            if d and q.owner not in t.inactive and contact(q,d):
                victim=d.team,d.owner
                hits[attached.get(victim,victim)].add(k[1])
        pulse=t.frame%1800<600
        falls=_falls(t,sources)
        # Rank formations by the primary's position, never by the number
        # of its squads or the position of a detached deputy.
        active=[q for q in leaders.values() if not q.sub and q.owner not in t.inactive]
        same=t.same_army
        opposed=t.opposed
        own=defaultdict(dict)
        src=defaultdict(dict)
        dynamic_water=t.static_export and getattr(t.scene,'dynamic_terrain',False)
        for q in sources:
            tags=ORDER.intersection(LABELS.get(q.role,()))
            if t.static_export and getattr(t.scene,'dynamic_contact_traits',None):
                tags=tags-t.scene.dynamic_contact_traits
            if dynamic_water:tags=tags-WATER_TRAITS
            if not tags:continue
            k=q.team,q.owner
            if attached:k=attached.get(k,k)
            own[k].update(dict.fromkeys(tags,q))
            # A rendered officer and their troops share a slot. Only the
            # officer receives this bonus, even when serving as a deputy.
            if 0<hp(q)<=500:
                for name,value in PERSONAL_ARMOR.items():
                    if name not in tags:continue
                    if value<0 and k in self.one_heart:value*=1.-ONE_HEART_RELIEF/100.
                    self.personal_defense[q.key]=self.personal_defense.get(q.key,0)+value
                    self.changes.setdefault(q.slot,{})[name]=abs(value)
            if '王佐之才' in tags and not q.sub:
                lead,_,intel,charm=ratings(q.role)
                self.borrowed[q.owner]=max(lead,charm),intel
            if '破陷' in tags or '伏龍' in tags:self.disarm.add(k)
            if '火神' in tags:self.fire.add(k)
            if '火攻' in tags:self.fire_guard[k]=max(35,self.fire_guard.get(k,0))
            if '解毒' in tags:self.prepared_immune.add(k)
            if '慎重' in tags:self.traps[k]=.7
            elif '直情' in tags and k not in self.traps:self.traps[k]=1.3
            friends=[a for a in active if a.owner!=k[1] and within(q,a) and same(q,a)]
            enemies=[a for a in active if within(q,a) and opposed(q,a)]
            if '任才' in tags and len(friends)>=3:src[k]['任才']=(20,20,'',0)
            if '神威' in tags and len(enemies)>=3:src[k]['神威']=(20,20,'',0)
            if '潛在' in tags and getattr(t.reactions,'fought',{}).get(identity(q),0)>=3600:
                src[k]['潛在']=(10,10,'',0)
            if '人脈' in tags and len(friends)>=2:self.special[k]+=15
            chief_owner=t.chiefs.get(t.affiliations.get(q.owner,q.team))
            if '昂揚' in tags and (identity(q),False) in falls:src[k]['昂揚']=(15,15,'',0)
            if (identity(q),True) in falls:
                if '怒髮' in tags:src[k]['怒髮']=(20,20,'',0)
                if '消沉' in tags:src[k]['消沉']=(-15,-15,'',0)
            for defs,rows,group in ((AURAS,friends,1),(HEXES,enemies,2)):
                # The campaign exporter uses a synthetic contact. Its enemy
                # penalties must only take effect once actual armies meet.
                if group==2 and t.static_export and getattr(t.scene,'dynamic_field_auras',False):continue
                for name in defs.keys() & set(tags):
                    at,de,kind=defs[name]
                    if kind=='victory' and (identity(q),False) not in falls:continue
                    eligible=rows if kind!='male' else [a for a in rows if male_officer(a.role)]
                    for a in first(q,eligible):
                        src[a.team,a.owner][name]=at,de,kind,group
            site=t.station.get(q.slot)
            if not t.owns_site(q,site):continue
            g=q.team,60+site
            for name in CAMP.keys() & set(tags):
                at,de,area=CAMP[name]
                if area in ('river','land'):
                    from water_terrain import water_site
                    if site not in getattr(t.scene,'forts',{}):continue
                    if water_site(t.scene,site)!=(area=='river'):continue
                    area=''
                src[g][name]=(at,de,area,1)
            if '火攻' in tags:self.fire_guard[g]=max(35,self.fire_guard.get(g,0))
            if '火神' in tags:self.fire.add(g)
            if '消火' in tags or '醫術' in tags:
                present=[a for a in t.groups.values() if a.owner not in t.inactive
                         and t.station.get(a.slot)==site and living(a) and same(q,a)]
                if '消火' in tags:
                    for owner in post_aid(q,present,player=human):
                        key=q.team,owner
                        self.fire_guard[key]=max(60,self.fire_guard.get(key,0))
                if '醫術' in tags:
                    officers=[a for a in present if is_officer(a)]
                    treated=post_aid(q,officers,player=human)
                    for a in officers:
                        if a.owner in treated:self.recovery[a.slot]=30
            if '學者' in tags and any(same(q,a) and a.owner==chief_owner
                    and a.owner!=q.owner and t.station.get(a.slot)==site for a in active):
                src[k]['學者']=(10,10,'',0)
        # Consumers outside the formation calculation still use native keys.
        # Officer-only armor remains keyed by the wearer's personal identity.
        for child,root in attached.items():
            for bucket in (self.one_heart,self.fire,self.disarm,self.prepared_immune):
                if root in bucket:bucket.add(child)
            for bucket in (self.special,self.traps):
                if root in bucket:bucket[child]=bucket[root]
            if root in self.fire_guard:
                self.fire_guard[child]=max(self.fire_guard.get(child,0),self.fire_guard[root])
        for k,rows in units.items():
            if k in self.one_heart:
                for a in rows:self.changes.setdefault(a.slot,{})['一心']=ONE_HEART_RELIEF
            tags=own[k]
            if not tags and not src[k]:continue
            if k[1] in t.withdrawing:continue
            chief=leaders.get(k,rows[0])
            station=chief.slot in t.station
            isolated=not station and not any(a.owner!=chief.owner and within(chief,a) and same(chief,a) for a in active)
            pressed=len(hits[k])
            water=False
            if '水戰' in tags or '山越' in tags or '操舵' in tags:
                from water_terrain import near_water
                water=near_water(t.scene,chief.x,chief.z)
            if '地利' in tags:
                territory=station or any(a.team==chief.team and 60<=a.owner<80 and within(chief,a)
                                         for a in t.groups.values() if a.count)
            if '森戰' in tags or '山越' in tags:
                forest=hasattr(t.scene,'grid') and forest_id(t.scene,chief.x,chief.z) is not None
            else:forest=False
            left=sum(soldier_count(a) for a in rows)
            full=left+sum(max(0,a.full-a.count) for a in rows)
            for a in rows:
                d=t.groups.get(a.target)
                siege=bool(d and d.team!=a.team and 60<=d.owner<80)
                breach=siege or (a.slot in t.sites and t.ownership.get(t.sites[a.slot]) not in (None,a.team))
                high=bool(d and d.team!=a.team and a.y-d.y>=500)
                # A pursuit order can retain a target long after contact ends.
                # Price personal exchanges only while the officer can hit.
                duel=bool(d and is_general(d) and contact(a,d) and hp(d)>0)
                chase=bool(d and d.team!=a.team and d.owner in t.withdrawing)
                hurt=is_officer(a) and hp(a)<=500
                local={}
                def put(name,attack,defense,condition=True):
                    if name in tags and condition:local[name]=(attack,defense,'',0)
                if tags:
                    put('掃討',12,0,not siege)
                    put('堅守',0,STEADFAST_DEFENSE)
                    put('遠矢',15,0,siege)
                    put('崩壁',15,0,breach)
                    put('粉碎',20,0,siege)
                    if '發明' in tags and breach:
                        t.battle.troop_bonus(a,'rock','attack','發明',20,0)
                    put('使役',10,10,station)
                    if '地利' in tags:put('地利',10,10,territory)
                    put('水戰',10,10,water)
                    put('山戰',10,10,high)
                    put('匈奴',12,12,high)
                    put('森戰',10,10,forest)
                    put('山越',10,10,forest or water)
                    put('操舵',0,20,water and pressed>=2)
                    put('鬥將',0,min(20,10*(pressed-1)),pressed>=2)
                    put('飛將',0,15,pressed>=2)
                    mutual=duel and is_general(a) and d.target==a.slot and contact(d,a) and d.owner not in t.inactive
                    put('矍鑠',20 if mutual else 10,10)
                    put('一騎',15,10,mutual)
                    # P1's named deputies have independent native owner IDs and
                    # sub=0. Only the actual formation chief wears this bonus.
                    put('豪傑',12,0,duel and not a.sub and is_general(a) and a is chief)
                    if '一騎' in local or '豪傑' in local or ('矍鑠' in local and mutual):
                        exclusive=sum(local[name][0] for name in ('一騎','豪傑') if name in local)
                        if '矍鑠' in local and mutual:exclusive+=10
                        self.officer_only[a.slot]=(exclusive,local['一騎'][1] if '一騎' in local else 0)
                    # Display only. Combat and 無雙 price the personal strike
                    # against its actual recipient, never the squad's attack.
                    if '猛者' in tags and fierce(a,d):
                        self.changes.setdefault(a.slot,{})['猛者']=FIERCE_DAMAGE
                    put('捕縛',20,0,chase)
                    put('膽力',15,15,left*10<=3*full)
                    put('高慢',-15,-15,left*10<=3*full)
                    put('小心',-20,0,chase)
                    put('不屈',0,15,isolated)
                    put('動轉',0,-15,isolated)
                    put('酒亂',-15,-15,isolated)
                    put('英名',15,0,siege and left*2<=full)
                    put('惡名',-25,0,siege and left*2<=full)
                    put('名聲',15,0,siege)
                    if '再起' in tags and station:self.recovery[a.slot]=max(25,self.recovery[a.slot])
                values=[[0,0,0],[0,0,0]]
                for name,(at,de,kind,group) in (src[k]|local).items():
                    if kind=='field' and siege:at=0
                    elif kind=='siege' and not siege:continue
                    elif kind=='breach' and not breach:continue
                    elif kind=='low' and a.spirit>=2:continue
                    elif kind=='pulse' and not pulse:continue
                    elif kind=='wounded' and not hurt:continue
                    elif kind=='pressed' and pressed<2:continue
                    elif kind=='high' and not high:continue
                    elif kind=='damaged' and a.count>=a.full:continue
                    if not at and not de:continue
                    # Local negative traits are signed and summed with buffs.
                    # Hostile auras are positive magnitudes selected later.
                    if de<0 and k in self.one_heart:de*=1.-ONE_HEART_RELIEF/100.
                    self.changes.setdefault(a.slot,{})[name]=max(abs(at),abs(de))
                    for v,value in zip(values,(at,de)):
                        if group==0 or value<0:v[0]+=value
                        else:v[group]=max(v[group],value)
                if a.slot in self.changes:
                    self.values[a.slot]=tuple(map(tuple,values))
                    at,ally,_=self.parts(a,False,officer=False)
                    if at or ally:t.battle.troop_bonus(a,'all','attack','san14',at,ally)

    def parts(self,q,defending,*,officer=True):
        i=int(defending)
        result=self.values.get(q.slot,((0,0,0),(0,0,0)))[i]
        if officer or q.slot not in self.officer_only:return result
        direct,ally,enemy=result
        return direct-self.officer_only[q.slot][i],ally,enemy

    def adjust(self,q,r,m):
        return r,m
