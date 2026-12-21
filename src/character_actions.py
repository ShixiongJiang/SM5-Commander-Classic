"""Combat events and conditional support, independent of the camera.

No extra skill casts or changes to the HP budget. The live skill clock
owns events. Allied grants share a recipient cooldown per effect.
"""
from collections import defaultdict
from dataclasses import dataclass,replace
from functools import lru_cache
from balance import is_general,is_deputy,is_officer,soldier_count,ratings
from specialties import close,hp,classes
from trait_variants import (NEW_CONDITIONS,NEW_TARGETS,NEW_TRIGGERS,NEW_OUTCOMES,
                            SQUAD_WINDOWS,TROOP_PULSES)

FPS=60
SUPPRESSION=frozenset(('silence','check','hesitation','hesitant','disarm','delay'))
TRIGGERS={
 'musou':'無雙出招','cast':'特殊技發動','hit':'特殊技命中將','wave':'特殊技命中兵',
 'counter':'遭敵將特殊技鎖定','outnumber':'劣勢接戰','pincer':'夾攻敵將','river':'水域接戰',
 'duel':'與將互攻','hold':'守城接戰','breach':'攻城接戰','low':'鬥志低時接戰',
 'lastduel':'孤身無兵對將且體力≤50%',
 'hurt':'體力≤50%接戰','crisis':'體力≤25%接戰','relief':'附近友軍混亂','switch':'轉攻另一隊',
 'late':'兩分鐘後接戰','high':'居高接戰','open':'野外交戰','rookie':'開戰首分鐘接戰',
 'together':'兩名友將在旁接戰','assist':'以部將接戰','escort':'率部將接戰',
 'recovery':'脫離交戰','rout':'追擊半血敵將','press':'兵力至少兩倍接戰',
 'danger':'受圍接戰','clash':'接戰','ambush':'埋伏致亂','raid':'奇襲致亂',
 'resolve':'解除混亂','parry':'敵將無雙蓄力','rest':'停戰滿五秒',
 'range':'距離達射程六成','allyhurt':'友將體力≤25%','greater':'迎戰勇較高敵將',
 'wits':'以智勝敵接戰','sustain':'連戰二十秒','lone':'無友將接戰',
 'stone':'石兵命中','read':'識破突襲','rejoin':'孤軍迎來友將',
 'loss':'接戰折兵過半','breachout':'敵將離開據點',
 'wear':'連戰四十秒','invasion':'敵進我方據點','breakaway':'被圍後突圍',
 'deputyhurt':'本隊副將半血','spent':'一般療額用完後脫戰','resisted':'敵識破己方突襲',
 'fall':'體力跌破40%','holdfast':'己方據點防線受壓'}
TARGETS={'self':'自身','ally':'最近友將','weak':'體力最低友將','peers':'附近友將',
 'chief':'本隊主將','sub':'本隊部將','deputy':'本隊副將','camp':'同據點友將',
 'host':'本隊將副','enemy':'交戰敵將','guard':'附近副將','foes':'附近交戰敵將',
 'line':'附近友軍各隊','horse':'附近騎隊主將','bow':'附近弓隊主將',
 'foot':'附近步隊主將','shield':'附近盾隊主將','broken':'最近混亂友軍',
 'leader':'附近主將','striker':'施技敵將','support':'附近部將','trapped':'受襲敵將',
 'wounded':'最傷副將','rescuer':'趕來友將','allies':'附近友軍將兵'}
OUTCOMES={
 'firstaid':'急救回復%d‰體力，計入一般療額','rescue':'混亂縮短%d秒','rally':'免下次普通混亂','stabilize':'下次混亂減半',
 'advance':'下輪間隔縮短%d秒','delay':'下次技能判定後多等%d秒',
 'weizhen':'普通攻擊與防禦各+%d%%',
 'relax':'休息等候縮短%d秒','care':'休息每秒多回0.%d%%',
 'supply':'緩回速度+%d%%','aid':'休息容許多移0.%d格',
 'deny':'抵消特技率壓制','silence':'特技率降低%d%%',
 'clear':'抵消無雙率壓制','check':'無雙率減%d點',
 'screen':'免下次普通石兵','protect':'特殊技減傷%d%%','cover':'無雙減傷%d%%',
 'reach':'遠程特技半徑+0.%d格','spread':'遠程特技多波及%d隊兵',
 'kindle':'本隊遠程攻頻+10%%，最近一將火計率+%d%%',
 'seize':'下次突襲失機轉成功','warn':'下次識破多護0.%d格',
 'purge':'解除石兵混亂','focus':'下一次特殊技延長%d秒',
 'cleanse':'解除並免疫技能壓制','hesitate':'下次判定間隔延長%d秒',
 'weariness':'休息多等%d秒','leak':'下次受混亂多%d秒',
 'nerves':'首次受特技減傷%d%%','escortcare':'休息首秒多回0.%d%%',
 'strain':'緩回速度降低%d%%','disarray':'施加突襲混亂少%d秒',
 'hesitation':'下次特技率相對降低%d%%','reserve':'緩回每秒多回0.0%d%%',
 'hesitant':'下次無雙率減%d點','disarm':'下次特技少%d秒',
 'shout':'下輪判定免延遲','shelter':'首次受無雙減傷%d%%',
 'pursuit':'下次特技率相對提高%d%%','swift':'下次無雙率加%d點',
 'drill':'本隊兵攻頻率+%d%%','volley':'本隊遠程兵頻率+%d%%',
 'charge':'本隊騎兵頻率+%d%%','brace':'輕擊免傷率%d%%',
 'endure':'普攻減傷%d%%','fervor':'無雙威力+%d%%',
 'resolve_cast':'特技率相對提高%d%%','rally_call':'無雙率加%d點',
 'duress':'受普通混亂時攻防減幅降低%d%%'}
TRIGGERS.update(NEW_TRIGGERS)
TARGETS.update(NEW_TARGETS)
OUTCOMES.update(NEW_OUTCOMES)

@dataclass(frozen=True)
class Action:
    trigger:str
    target:str
    effect:str
    amount:int
    seconds:int
    def text(self):
        value=OUTCOMES[self.effect]
        if '%d' in value:value=value%self.amount
        span=f'，{self.seconds}秒內' if self.seconds else '，'
        who=TARGETS[self.target]
        if self.effect in ('drill','volley','charge'):
            who={'self':'本隊','host':'本隊','line':'附近各隊'}.get(self.target,who+'所率')
            value=value.removeprefix('本隊')
        return TRIGGERS[self.trigger]+span+who+value

ACTIONS={}
def register(spec):
    for row in spec.strip().splitlines():
        tag,trigger,target,effect,n,*seconds=row.split()
        seconds=int(seconds[0]) if seconds else (0 if effect in ('advance','delay','rescue','purge') else 12)
        rule=Action(trigger,target,effect,int(n),seconds)
        if tag in ACTIONS or any((r.trigger,r.target,r.effect)==(trigger,target,effect) for r in ACTIONS.values()):
            raise ValueError('重複個性 '+tag)
        if len(rule.text())>42:raise ValueError(rule.text())
        ACTIONS[tag]=rule

# These are the event templates. As with all dedicated passives, loadout()
# excludes a tag once its effect is handled by personality.PASSIVES.
register("""
獨眼猛將 hurt enemy delay 2
古之惡來 allyhurt weak stabilize 1 25
狼顧 counter foes silence 19
威震逍遙津 outnumber foes check 8
魏武之略 cast deputy relax 3 20
赤壁烽火 wave peers seize 1 30
連營之計 ambush self spread 1 40
弓腰姬 range self reach 3 20
錦帆突襲 pincer self seize 1 30
江東猛虎 clash foot clear 1
威震華夏 musou allies weizhen 20 4
萬人敵 danger foes delay 2
仁德之主 relief broken rescue 5
連環計 cast foes silence 18
天下無雙 musou foes check 9
虎癡 counter chief protect 33
神速奔襲 switch self spread 1 20
長驅直入 breach own march 13 18
巧變 switch self brace 20 15
鐵壁 hold camp protect 35
建安才略 together peers deny 1 24
弓馬無雙 range own rapid 14 20
白衣渡江 river self seize 1 25
苦肉計 crisis peers advance 2
不惜身命 crisis weak rally 1
突圍救主 allyhurt weak shelter 35 18
小霸王 rookie self clear 1
江東之主 river leader drill 13 20
錦馬超 musou horse advance 2
百步穿楊 high self reach 2 25
奇兵破陣 raid self clear 1
奮勇護軍 parry weak shelter 35 12
連環策 hit foes check 8
西涼霸主 press horse cover 20
河北雄主 together guard endure 22 18
太平道 low peers rally_call 10 18
洛神 counter striker silence 16
春風和絃 recovery peers care 2 18
機巧 hold self reach 1 20
整軍 resolve line rally 1
流星猛擊 hurt enemy silence 13
鎮守險要 invasion camp shelter 35 20
臨危築壘 hold camp care 2
算無遺策 ambush self focus 1 35
十勝之策 rookie leader seize 1 35
陳倉死守 hold fort wall 6 18
先登 breach self pursuit 30 18
西陲屏障 hold deputy cover 30 18
奇襲破營 raid self spread 1 30
驍騎 rookie horse charge 14 24
關前猛將 duel enemy delay 1
承志 assist chief fervor 30 18
花關索 outnumber self relax 2
江東宿將 river own fletch 13 18
河北驍將 press enemy check 7 18
淮南驍將 hurt deputy protect 28 18
老當益壯 late self care 4 25
漢中宿衛 hold own rapid 14 20
陷陣營 breach own push 16 20
白馬義從 open own lance 12 18
平亂 together own march 12 20
沉毅 parry self cover 23
謀定 pincer ally resolve_cast 32 20
濡須堅陣 river self cover 24
討逆 breach enemy silence 20 18
江陵固守 hold camp cover 22
王佐之才 relief line rescue 3
十二奇策 raid self focus 1 30
留府長史 rest guard supply 35 20
奇才 switch ally pursuit 28 18
江上奇兵 river self scorch 23 18
追擊破敵 rout enemy expose 10 7
機辯 wits enemy silence 13
和衷 recovery weak care 2
破陣解圍 relief line purge 1
疑城 hold foes check 6
鄴城死守 crisis camp clear 1
明斷 counter peers protect 24
千里駒 switch self swift 8 16
捨身救主 allyhurt weak protect 35 18
虎豹騎 press own lance 16 18
黃鬚兒 greater self cover 20
統軍 escort deputy care 2
泰山雄兵 high own steel 12 20
持久之策 sustain peers supply 35 20
夷陵守將 invasion self firewall 35 24
黑山飛燕 high own rush 14 18
託孤重臣 allyhurt weak rally_call 9 16
蜀中伏將 ambush own train 11 16
地公 low foes silence 12
虎子 hurt self shout 1 20
奇謀 ambush ally focus 2 25
廣陵守略 hold foes weaken 6 8
白毦兵 escort deputy protect 30 20
先鋒 rookie own rush 14 22
決斷 greater enemy silence 13
江東元老 river peers supply 32 24
雪中奮擊 outnumber self fervor 38 22
直諫 low peers duress 40 30
北疆統御 outnumber own wheel 14 18
陰平奇兵 raid line drill 14 16
伏擊追襲 ambush self reach 3 25
截擊 rout enemy delay 2
調和 rest weak supply 30 20
河北猛將 hurt self cover 20
江夏屏障 hold own canopy 25 18
奇謀制勝 wits self resolve_cast 30 20
新城之守 hold enemy check 8 12
鎮軍 open deputy cover 25 20
毒謀 wits enemy weaken 7 16
協力破敵 pincer enemy expose 8 12
機變 breach self advance 2
聯軍之策 together peers volley 14 25
持重 hold own bash 12 22
平南 open foot aid 5 20
孤城不拔 holdfast self endure 22 19
涼州騎將 open own wheel 14 18
""")

# Shared and composite personalities. Intrinsic vulnerabilities, immunity,
# survival and troop-specific passives retain their dedicated implementations.
register("""
一騎 duel self clear 1
驍將 together self swift 6 16
怒髮 hurt self fervor 26 18
猛者 parry enemy check 5
豪傑 greater self rally_call 6 18
護衛 parry weak cover 25
泰然 resolve self deny 1 18
威風 press foes silence 17 20
英名 escort sub deny 1 25
名聲 hold guard care 3 18
求心 relief line rally_call 8 16
扇動 raid trapped delay 1
樂奏 rest peers relax 3 24
督勵 together line drill 8 18
火攻 breach self kindle 35 24
沈著 resolve self cleanse 1 20
遠矢 range self volley 14 20
操舵 river peers stabilize 1 24
運搬 recovery guard care 1 18
水戰 river own canopy 22 20
果敢 rookie self protect 26 20
發明 hit line scorch 20 12
再起 crisis self relax 3 25
傾國 counter striker check 6
築城 hold camp duress 40 30
勇將 duel self fervor 20 18
昂揚 musou self resolve_cast 26 24
剛將 together self cover 25 18
堅牢 hold camp rally 1
使役 together support relax 3 18
言毒 wits enemy check 7 18
頑健 rest self supply 40 25
堅守 hold self nerves 34 26
掃討 rout self drill 12 20
調練 sustain self drill 12 24
督將 escort sub cover 21
幻術 low enemy check 7 18
醫術 allyhurt weak firstaid 18 2
應援 allyhurt weak brace 23 16
才媛 wits ally pursuit 25 20
論客 counter striker delay 1
法律 relief peers cleanse 1 22
諫止 relief broken purge 1
慰撫 low peers escortcare 6 25
教化 low peers rally 1 25
山戰 high own salvo 11 20
消火 counter camp protect 25
屯田 rest camp supply 35 20
封殺 duel enemy silence 21 20
賊徒 pincer enemy weaken 6 12
功名 clash self pursuit 22 16
徵稅 breach host supply 36 22
富豪 hold camp escortcare 7 22
工面 hold host relax 3 22
能吏 hold camp deny 1 25
森戰 open self brace 12 16
詩想 rest peers deny 1 26
文化 rest peers care 4 24
人脈 together ally shelter 35 20
明鏡 clash self screen 1 28
策士 clash self deny 1 22
智囊 assist chief resolve_cast 24 20
慎重 open self warn 5 28
寡欲 low self duress 40 24
血路 outnumber weak endure 15 15
柱石 hold guard cover 28 20
地利 high self warn 4 20
潛在 late self swift 7 20
崩壁 breach focusfoe expose 11 14
機略 pincer ally advance 2
捕縛 rout enemy check 9 19
""")

# Each dedicated passive still has its original mechanic. Its companion
# event is separately edge-triggered, including the drawbacks.
register("""
短慮 switch self hesitation 20 20
膽力 breakaway self shout 1 25
規律 invasion camp cleanse 1
莽撞 resisted self leak 3 30
石兵 stone self nerves 25 20
不屈 crisis self shelter 35 22
高慢 press self disarray 3 30
酒亂 late self weariness 2 30
惡名 loss self strain 30 30
改修 holdfast camp escortcare 6 25
小心 greater self hesitate 1 20
動員 rejoin rescuer pursuit 25 22
召募 deputyhurt wounded escortcare 8 25
調達 spent deputy reserve 4 30
節約 wear shield relax 2 25
親越 outnumber foot seize 1 30
匈奴 switch horse swift 5 20
優柔 switch self disarm 1 24
粉碎 breachout foot pursuit 14 25
粗忽 rookie self leak 2 25
動轉 low self hesitant 4 25
一身是膽 fall self nerves 30 12
八陣圖 stone camp shout 1 20
""")

from historical import OFFICERS,EXTRA_TRAITS
for _tag,_action in EXTRA_TRAITS.items():register(_tag+' '+_action)
for _row in OFFICERS.values():
    if _row['tier'] and _row['action']!='order':
        register(_row['signature']+' '+_row['action'])

CONDITION={
    'outnumber':'few','pincer':'flank','river':'river','duel':'duel','hold':'outpost',
    'breach':'siege','low':'low','hurt':'hurt','late':'late','high':'above','open':'field',
    'rookie':'early','together':'many','assist':'sub','escort':'leading','rout':'hurtfoe',
    'press':'strong','range':'range','greater':'strongfoe','wits':'smarter',**NEW_CONDITIONS}

@lru_cache(None)
def loadout(role):
    from personality import LABELS,PASSIVES
    return tuple((tag,ACTIONS[tag]) for tag in LABELS.get(role,()) if tag in ACTIONS and tag not in PASSIVES)

def identity(q):
    return (q.team,q.owner,q.sub,q.role)

def recipient_key(q,effect):
    # Two identical garrison squads can share an owner and model. Keep the
    # release-time selection local to the actual squads, across view changes.
    return (*identity(q),q.slot) if effect in SQUAD_WINDOWS else identity(q)

# A primary commands the formation. A named subordinate commands just
# their own squad. Officer-only effects belong to the individual officer.
TROOP_BONUSES=frozenset(TROOP_PULSES)|{'drill','volley','charge','weizhen','wall','edge'}
OFFICER_BONUSES=frozenset(('endure','brace','swift','rally_call','pursuit','resolve_cast',
                           'focus','cover','shelter','protect','nerves','fervor'))

def bonus_key(dest,effect,src,tag):
    # Own traits have independent timers. The same trait on the same
    # recipient can never stack with itself, even through another squad.
    if ((effect in TROOP_BONUSES and src[:2]==dest[:2] and (not src[2] or src==dest[:4])) or
            (effect in OFFICER_BONUSES and src==dest[:4])):
        return dest,effect,tag
    if effect in TROOP_BONUSES or effect in OFFICER_BONUSES:
        # Allied providers keep their own clocks. A stronger ally never
        # refreshes, shortens or erases a weaker ally's original window.
        return dest,effect,'ally',src
    return dest,effect

def types_for(cmd,u):
    if not soldier_count(u):return ()
    roles={u.role}
    if cmd.models is not None:roles.update(cmd.models[u.kind][1:u.full])
    elif is_general(u) or is_deputy(u):roles.add(350)
    return {t for role in roles for t in classes(role,u.kind)}

DRAWBACKS={'hesitation','leak','disarray','weariness','strain','hesitate','disarm','hesitant'}
REST_EFFECTS={'care','relax','supply','aid','escortcare','reserve'}
STANDING=set(CONDITION)|{'lastduel','crisis','danger','clash','rest','lone','wear','sustain',
                         'loss','deputyhurt','allyhurt','holdfast','relief'}

class Reactions:
    """Edge-triggered, sampled after all officers' rolls for a game tick.

    Source cooldowns are per personality. Visiting allies share one lock per
    effect, so a crowd cannot repeatedly shorten confusion or restart buffs.
    """
    def __init__(self):
        self.previous={}
        self.starts={}
        self.resting={}
        self.ready={}
        self.windows={}
        self.own_keys={}
        self.ally_keys={}
        self.providers={}
        self.withdrawing=frozenset()
        self.locks={}
        self.recent={}
        self.snapshots={}
        self.confused=set()
        self.fresh=set()
        self.observed={}
        self.troop_context={}
        self.signals=defaultdict(set)
        self.fought=defaultdict(int)
        self.typed={}
        self.counts=defaultdict(int)
        self.waiting={}
        self.last=None

    def signal(self,q,event):
        self.signals[identity(q)].add(event)

    def get(self,frame,q,key,consume=False):
        k=recipient_key(q,key),key
        if key in SUPPRESSION:
            if self.get_window(frame,(k[0],'cleanse')):return 0
        entry=self.get_window(frame,k)
        if not entry:return 0
        if consume:
            if k in self.own_keys or k in self.ally_keys:self.parts(frame,q,key,True)
            else:self.windows.pop(k)
        return entry[2]

    def parts(self,frame,q,effect,consume=False):
        """Sum of own grants and strongest allied grant, in original units."""
        key=recipient_key(q,effect),effect
        if effect not in TROOP_BONUSES and effect not in OFFICER_BONUSES:
            return 0,self.get(frame,q,effect,consume)
        ally=self._ally_window(frame,key,consume)
        own=0
        for k in self.own_keys.get(key,()):
            w=self._window(frame,k)
            if w:
                own+=w[2]
                if consume:self.windows.pop(k)
        return own,ally[2] if ally else 0

    def shorten(self,frame,active,leaders):
        for owner,e in list(active.items()):
            q=leaders.get(owner)
            if q is None or e.end<=frame:continue
            purge=e.kind=='石兵' and self.get(frame,q,'purge',True)
            seconds=self.get(frame,q,'rescue',True)
            if not (purge or seconds):continue
            end=e.end-seconds*FPS
            if purge or end<=frame:del active[owner]
            else:active[owner]=replace(e,end=end)

    def recipients(self,a,q,d,t,cmd,targets,strikers,excluded):
        who=a.target
        if who=='self':return [q]
        if who in NEW_TARGETS:
            if who=='focusfoe':return [d] if d and d.count and d.owner not in excluded else []
            if who in ('aidline','patient','comrade','partner','best','senior'):
                peers=[v for v in t.friends[q.slot] if v.count and v.owner not in excluded]
                if who=='aidline':return [v for v in peers if v.slot in targets]
                if who=='patient':return [v for v in peers if hp(v)<=500]
                if who=='comrade':return [v for v in peers if d and targets.get(v.slot)==d]
                if who=='partner':
                    return sorted((v for v in peers if not v.sub and v.owner!=q.owner),
                                  key=lambda v:((q.x-v.x)**2+(q.z-v.z)**2,v.slot))[:1]
                if who=='best':return sorted(peers,key=lambda v:(-ratings(v.role)[2],v.slot))[:1]
                return [v for v in t.groups.values() if v.slot!=q.slot and v.team==q.team
                        and v.owner==q.owner and v.count and close(q,v) and is_officer(v)]
            site=t.station.get(q.slot)
            foe=who in ('hunters','enemyline')
            out=[]
            for v in t.groups.values():
                if not v.count or v.owner in excluded or (v.team!=q.team)!=foe or not close(q,v):continue
                if not (is_officer(v) or soldier_count(v)):continue
                if who=='own' and v.owner!=q.owner:continue
                if who=='wings' and v.owner==q.owner:continue
                if who in ('front','enemyline') and v.slot not in t.battle.engaged:continue
                if who=='hunters' and not (v.slot in t.battle.engaged and v.target==q.slot):continue
                if who in ('fort','base') and (site is None or t.station.get(v.slot)!=site):continue
                if who=='base' and v.owner!=60+site:continue
                out.append(v)
            return out
        if who=='allies':
            return [v for v in t.groups.values() if v.slot!=q.slot and v.team==q.team
                    and v.owner not in excluded and v.count and close(q,v)
                    and (is_officer(v) or soldier_count(v))]
        if who=='trapped':
            return [v for v in t.generals if not v.sub and v.team!=q.team
                    and (e:=cmd.confusion.get(v.owner)) and v.owner in self.fresh
                    and e.source==q.role and e.source_owner==q.owner
                    and e.kind==('埋伏' if a.trigger=='ambush' else '奇襲')]
        if who=='striker':return strikers.get(q.slot,())
        if who=='enemy':
            return [d] if d and is_general(d) and d.owner not in excluded else []
        if who=='foes':
            return [v for v in t.generals if v.team!=q.team and v.slot in targets
                    and v.owner not in excluded and close(q,v)]
        if who in ('deputy','guard','host','wounded'):
            chosen=[v for v in t.groups.values() if v.team==q.team and v.owner not in excluded
                    and (who=='guard' or v.owner==q.owner) and close(q,v)
                    and (is_deputy(v) or (who=='host' and is_general(v)))]
            return sorted(chosen,key=lambda v:(hp(v),v.slot))[:1] if who=='wounded' else chosen
        saving=a.effect in ('rescue','purge')
        local=[v for v in t.generals if v.team==q.team and v.count and close(q,v)
               and v.owner not in t.withdrawing
               and (v.owner in cmd.confusion and not v.sub if saving else v.owner not in excluded)]
        if a.effect=='purge':local=[v for v in local if cmd.confusion[v.owner].kind=='石兵']
        if who=='camp':
            site=t.station.get(q.slot)
            return [v for v in local if site is not None and t.station.get(v.slot)==site]
        if who=='line':return [v for v in local if not v.sub]
        if who=='chief':return [v for v in local if v.owner==q.owner and not v.sub]
        if who=='sub':return [v for v in local if v.owner==q.owner and v.sub]
        if who in ('horse','foot','shield','bow'):
            owners={v.owner for v in t.groups.values() if v.team==q.team and close(q,v)
                    and who in types_for(cmd,v)}
            return [v for v in local if not v.sub and v.owner in owners]
        peers=[v for v in local if v.slot!=q.slot]
        if who=='peers':return peers
        if who=='support':return [v for v in peers if v.sub]
        if who=='leader':return [v for v in peers if not v.sub]
        if a.effect=='firstaid':
            from rest import normal_left,EPS
            def available(v):
                return (v.owner not in getattr(cmd,'preparing',()) and
                        ((v.observed is not None and 0<v.observed<=1000) if v.active&1
                         else v.actor==150 and 0<v.hp<=1000))
            if not available(q):return []
            used=getattr(cmd,'rest_used',{})
            peers=[v for v in peers if available(v) and hp(v)<=250
                   and normal_left(used.get(f'G/{v.role}',0.),bool(v.active&1))>EPS]
        if who=='weak':return sorted(peers,key=lambda v:(hp(v),v.slot))[:1]
        if who in ('ally','broken','rescuer'):
            return sorted(peers,key=lambda v:((v.x-q.x)**2+(v.z-q.z)**2,v.slot))[:1]
        raise ValueError(who)

    def activate(self,frame,pending):
        # Resolve purges first so a simultaneous suppressor cannot acquire
        # a lock or light the panel just because it appeared earlier.
        ordered=sorted(pending,key=lambda k:k[1]!='cleanse') if len(pending)>1 else pending
        for item in ordered:
            dest,effect=item[:2]
            a,src,name=pending[item]
            key=bonus_key(dest,effect,src,name)
            # Accept a stronger replacement only during the existing window.
            if effect in SUPPRESSION and self.get_window(frame,(dest,'cleanse')):continue
            old=self._window(frame,key)
            if old and old[2]>=a.amount:continue
            if not old and frame<self.locks.get(key,0):continue
            self.locks[key]=frame+30*FPS
            if effect=='cleanse':
                for kind in SUPPRESSION:
                    self.windows.pop((dest,kind),None)
            until=frame+a.seconds*FPS if a.seconds else frame+(60*FPS if effect in ('advance','delay') else 2*FPS)
            if old:until=min(until,old[1])
            self.windows[key]=frame,until,a.amount
            self.providers[key]=src[1],name
            if len(key)==3:self.own_keys.setdefault((dest,effect),set()).add(key)
            elif len(key)==4:self.ally_keys.setdefault((dest,effect),set()).add(key)
            if effect in TROOP_PULSES:
                active=self.typed.setdefault(dest,{})
                active[effect]=max(active.get(effect,0),until)
            # Save a rest benefit during combat. Once disengaged it gets
            # its full duration, with a hard deadline for unused supplies.
            self.waiting.pop(key,None)
            if effect in REST_EFFECTS and dest in getattr(self,'engaged',set()) and not old:
                self.waiting[key]=(frame+90*FPS,a.seconds*FPS)
            if frame>=self.ready.get((src,name),0):
                self.counts[src,name,False]+=1
                self.ready[src,name]=frame+30*FPS
                self.recent[src,name]=frame+4*FPS

    def rest_windows(self,frame,t,targets):
        # Incoming attacks also interrupt rest. Keep only live identities.
        self.engaged={identity(v) for j,d in targets.items() for v in (t.groups[j],d)}
        self.engaged.update(identity(t.groups[j]) for j in t.battle.engaged if is_officer(t.groups[j]))
        if not self.waiting:return
        live={identity(q) for q in t.groups.values() if is_general(q) or is_deputy(q)}
        for k,(deadline,duration) in list(self.waiting.items()):
            if frame>=deadline or k[0] not in live or k not in self.windows:
                self.windows.pop(k,None)
                self.waiting.pop(k)
            else:
                self.windows[k]=frame,frame+duration,self.windows[k][2]
                if k[0] not in self.engaged:self.waiting.pop(k)

    def _window(self,frame,key):
        w=self.windows.get(key)
        if not w or not w[0]<=frame<w[1]:return None
        if self.withdrawing:
            # Check the original provider too. A cast on a different unit
            # must stop when its source starts retreating. Time keeps running.
            src,_=self.providers.get(key,(None,None))
            if src in self.withdrawing or key[0][1] in self.withdrawing:return None
        return w

    def _ally_window(self,frame,key,consume=False):
        best=self._window(frame,key)
        if consume and best:self.windows.pop(key)
        for k in self.ally_keys.get(key,()):
            w=self._window(frame,k)
            if not w:continue
            if not best or (w[2],w[1])>(best[2],best[1]):best=w
            # One-shot effects on the same hit consume all eligible offers.
            if consume:self.windows.pop(k)
        return best

    def get_window(self,frame,key):
        """Legacy readers, including the panel, see one strongest live window."""
        best=self._ally_window(frame,key)
        for k in self.own_keys.get(key,()):
            w=self._window(frame,k)
            if w and (not best or w[2]>best[2]):best=w
        return best

    def troop_parts(self,frame,q):
        key=(*identity(q),q.slot)
        for effect in self.typed.get(key,()):
            own,ally=self.parts(frame,q,effect)
            if own or ally:
                kind,stat,_=TROOP_PULSES[effect]
                yield (kind,stat),own,ally

    def soldier_pulses(self,frame,q):
        key=(*identity(q),q.slot)
        for effect in self.typed.get(key,()):
            if value:=self.get(frame,q,effect):
                kind,stat,_=TROOP_PULSES[effect]
                yield (kind,stat),value

    def update(self,frame,t,skills,cmd,targets,retreat):
        if self.last is not None and frame<self.last:self.__init__()
        gap=self.last is not None and frame-self.last>120
        dt=frame-self.last if self.last is not None and not gap else 0
        self.last=frame
        self.withdrawing=t.withdrawing
        self.rest_windows(frame,t,targets)
        if gap:
            self.previous.clear()
            self.starts.clear()
            self.resting.clear()
            self.confused.clear()
            self.troop_context.clear()
        if self.typed:
            self.typed={k:{e:end for e,end in v.items() if end>frame}
                        for k,v in self.typed.items() if max(v.values())>frame}
        excluded=t.inactive.union(retreat,cmd.concealed,cmd.confusion)
        living=[q for q in t.generals if q.count and q.slot in skills.report and q.owner not in excluded]
        flags=defaultdict(set)
        strikers=defaultdict(list)
        snapshots={}
        for q in living:
            k=identity(q)
            row=skills.report[q.slot]
            phase=row['phase']
            special=(row.get('fires',0)+row.get('remote_fires',0) if row['skill']=='火計' else row['uses'][1])
            snap=(phase,special,row['special_hits'],row['troop_hits'],row.get('native_charge',False))
            last=self.snapshots.get(k,('',0,0,0,False))
            snapshots[k]=snap
            ev=flags[q.slot]
            d=targets.get(q.slot)
            if phase=='無雙' and last[0]!=phase:ev.add('musou')
            if special>last[1]:
                ev.add('cast')
                if d:
                    flags[d.slot].add('counter')
                    strikers[d.slot].append(q)
            if snap[2]>last[2]:ev.add('hit')
            if snap[3]>last[3]:ev.add('wave')
            if d and ((phase=='無雙蓄力' and last[0]!=phase) or (snap[4] and not last[4])):
                flags[d.slot].add('parry')
            if d and d.team!=q.team and d.owner not in excluded:
                flags[d.slot].add('pursued')
        self.snapshots={identity(v):snapshots.get(identity(v),self.snapshots.get(identity(v),('',0,0,0,False)))
                        for v in t.generals if v.count}
        # Commands can arrive up to two seconds after their stamped frame.
        # Key the event on the actual onset, including a replacement while stunned.
        active={i:(e.start,e.source_owner,e.kind,e.source) for i,e in cmd.confusion.items()}
        self.fresh={i for i,stamp in active.items() if self.observed.get(i)!=stamp}
        self.observed=active
        for i in self.fresh:
            e=cmd.confusion[i]
            if 0<=frame-e.start<=2*FPS and e.kind in ('埋伏','奇襲'):
                for q in living:
                    if q.role==e.source and q.owner==e.source_owner:
                        flags[q.slot].add('raid' if e.kind=='奇襲' else 'ambush')
        pending={}
        formations={}
        current={}
        contexts={}
        for q in living:
            key=identity(q)
            d=targets.get(q.slot)
            before,old=self.previous.get(key,(None,set()))
            events=flags[q.slot]
            events.update(self.signals.get(key,()))
            # Track boundary crossings by the real officer, even when the
            # 3D actor is replaced or the order was processed a tick late.
            site=t.station.get(q.slot)
            enemy_site=t.station.get(d.slot) if d else None
            ring=q.slot in t.battle.ring
            friends=bool(t.friends[q.slot])
            invaded=bool(d and site is not None and t.sites.get(d.slot)==site)
            contexts[key]=(hp(q),friends,ring,enemy_site,invaded)
            prev_hp,had_friends,was_ring,fort,inside=self.troop_context.get(key,(hp(q),friends,False,None,False))
            if hp(q)<400<=prev_hp:events.add('fall')
            if friends and not had_friends:events.add('rejoin')
            if was_ring and not ring:events.add('breakaway')
            if invaded and not inside:events.add('invasion')
            if invaded and ring:events.add('holdfast')
            if d and d.owner==before and fort is not None and t.sites.get(d.slot)!=fort:
                events.add('breachout')
            if q.owner in self.confused:events.add('resolve')
            tags=loadout(q.role)
            if d:
                if before is not None:self.fought[key]+=dt
                self.resting.pop(key,None)
                events.add('clash')
                if before is not None and before!=d.owner:events.add('switch')
                if frame-self.starts.setdefault(key,frame)>=20*FPS:events.add('sustain')
                if frame-self.starts[key]>=40*FPS:events.add('wear')
                if q.count*2<q.full:events.add('loss')
                if hp(q)<=250:events.add('crisis')
                if hp(q)<=500 and not friends and not t.numbers[q.slot].allies and is_general(d):
                    events.add('lastduel')
                if q.slot in t.battle.ring:events.add('danger')
                if not t.friends[q.slot]:events.add('lone')
            else:
                self.starts.pop(key,None)
                if before is not None:
                    events.add('recovery')
                    if getattr(cmd,'rest_used',{}).get(f'G/{q.role}',0)>=800:events.add('spent')
                    self.resting[key]=frame
                if key in self.resting and frame-self.resting[key]>=5*FPS:events.add('rest')
            for tag,a in tags:
                trigger=a.trigger
                if d and trigger=='overrun' and site is not None and t.condition('few',q,d):
                    events.add(trigger)
                if d and trigger=='outwit' and is_general(d) and ratings(d.role)[2]>ratings(q.role)[2]:
                    events.add(trigger)
                if d and trigger=='mixed':
                    # The skill report contains officers only. Count actual
                    # engaged detachments, including ordinary mounted squads.
                    from skills import squad_targets
                    arms=set()
                    for v,enemy in squad_targets(t.groups,cmd,retreat).get((q.team,q.owner),()):
                        if enemy.owner not in cmd.concealed and close(q,v):
                            arms.update(types_for(cmd,v))
                    if {'horse','foot'}<=arms:events.add(trigger)
                if trigger=='deputyhurt' and any(is_deputy(v) and v.team==q.team and v.owner==q.owner
                    and close(q,v) and hp(v)<=500 for v in t.groups.values()):events.add(trigger)
                if trigger in CONDITION and d and t.condition(CONDITION[trigger],q,d):events.add(trigger)
                if trigger=='allyhurt' and any(hp(v)<=250 for v in t.friends[q.slot]):events.add(trigger)
                if trigger=='relief' and any(v.team==q.team and v.owner in cmd.confusion and close(q,v)
                                            and (a.effect!='purge' or cmd.confusion[v.owner].kind=='石兵')
                                            for v in t.generals):events.add(trigger)
                if trigger not in events or frame<self.ready.get((key,tag),0):continue
                if trigger in old and (trigger not in STANDING or a.effect in DRAWBACKS):continue
                from trait_range import pulse
                recipients=pulse(q,self.recipients(a,q,d,t,cmd,targets,strikers,excluded),a.effect in SQUAD_WINDOWS)
                if not recipients:continue
                for v in recipients:
                    dest=bonus_key(recipient_key(v,a.effect),a.effect,key,tag)
                    if dest not in pending or pending[dest][0].amount<a.amount:pending[dest]=a,key,tag
            current[key]=(d.owner if d else None,events)
        self.activate(frame,pending)
        self.previous=current
        self.troop_context=contexts
        self.signals.clear()
        self.confused=set(cmd.confusion)
        self.starts={k:v for k,v in self.starts.items() if k in current}
        self.resting={k:v for k,v in self.resting.items() if k in current}
        self.recent={k:end for k,end in self.recent.items() if frame<end}
        # Display saved progress even while the officer is confused or retreating.
        for q in t.generals:
            if q.slot not in skills.report:continue
            key=identity(q)
            window=self.get_window(frame,(recipient_key(q,'weizhen'),'weizhen'))
            if window:skills.report[q.slot]['weizhen']=(window[1],window[2])
            recent=[tag for tag,a in loadout(q.role) if (key,tag) in self.recent
                    and q.owner not in self.withdrawing]
            recent.extend(t.battle.active_passives.get(q.slot,()))
            if recent:skills.report[q.slot]['triggered']=recent
            if self.fought[key] or any(self.counts.get((key,tag,False)) for tag,_ in loadout(q.role)):
                row=skills.report[q.slot]
                row['contact_seconds']=self.fought[key]//FPS
                row['trait_counts']={tag:self.counts[key,tag,False] for tag,_ in loadout(q.role)}
            cooldowns={tag:end for tag,a in loadout(q.role)
                       if (end:=self.ready.get((key,tag),0))>frame}
            if cooldowns:skills.report[q.slot]['trait_ready']=cooldowns
