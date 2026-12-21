"""SM5 Commander traits. Each tactical translation is explicit and inspectable."""
from mod_paths import ASSETS
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import json
from specialties import WEIWU_OWN,BOOK,BASIC,UNRIVALLED,UNRIVALLED_STEP,UNRIVALLED_GUARD_STEP,UNRIVALLED_BLOCK,UNRIVALLED_BLOCK_STEP
from character_actions import ACTIONS

from historical import OFFICERS
DATA={int(i):r for i,r in json.loads((ASSETS/'traits.json').read_text('utf8')).items()}
DATA.update({i:{k:r[k] for k in ('name','source','raw','selected','labels','signature')} for i,r in OFFICERS.items()})
LABELS={i:tuple(r['labels']) for i,r in DATA.items()}
# Preserve each existing officer's tactic school independently of editable traits.
ORIGINAL_LABELS=LABELS.copy()
# Historical gold traits and SM5's officer-specific signatures are separate.
GOLD=frozenset('奸雄 梟雄 伏龍 神將 鬥將 神機 神眼 火神 虛實 矍鑠 洞察 任才 脫兔 飛將 黃天 神威 鳳雛'.split())
SIGNATURES={i:r['signature'] for i,r in DATA.items() if r.get('signature')}

# Campaign balance choices, shared by both armies. Rank the real officer,
# never the generic model standing in for a late addition to the deployment.
FAME_GROUPS=(
    (4,11,13,16,2),  # 曹操、關羽、諸葛亮、呂布、司馬懿
    (3,5,6,10,12,14,24,28,29,30,31,34,65,66,140,231),
    (0,1,8,9,17,18,19,20,21,23,32,33,35,36,37,44,58,70,109,119,143,145,155,261,306),
    (7,15,22,25,26,27,40,69,73,83,93,103,116,128,129,137,157,160,171,173,175,179,
     203,214,224,226,227,228,230,257,262,277,313),
    (38,39,57,62,78,80,85,87,90,101,107,134,136,144,147,151,152,153,168,169,172,
     177,181,193,202,206,207,220,221,222,245,248,251,258,274,275,293,307,308,315))
FAME_GROUPS=tuple(group+tuple(i for i,r in OFFICERS.items() if r['tier']==n)
                  for n,group in enumerate(FAME_GROUPS,1))
TIER={role:n for n,group in enumerate(FAME_GROUPS,1) for role in group}
if TIER.keys()!=SIGNATURES.keys() or BOOK.keys()!=TIER.keys() or sum(map(len,FAME_GROUPS))!=len(TIER):
    raise ValueError('名將分級與專屬個性名單不符')
FAME_CHANCE=FAME_POWER=(0,)*6  # retained for archived report readers

# Special modifiers are relative percentages of the tier's chance.
# Musou uses percentage points. Durations are in seconds.
@dataclass(frozen=True)
class Rule:
    special:int=0
    musou:int=0
    skill_power:int=0
    musou_power:int=0
    seconds:int=0
    burst:int=0
    suffer:int=0
    inflict:int=0
    inspire:int=0
    rally:int=0
    calm:int=0
    fort:int=0
    fort_calm:int=0
    pressure:int=0
    desperate:int=0
    unshaken:bool=False
    discipline:bool=False
    relief:bool=False
    longdan:bool=False

    suppress:int=0
    hesitate:int=0
    hinder:int=0
    guard:int=0
    stone:bool=False
    rest:int=0
    medic:int=0
    provision:int=0
    ward:int=0
    shield:int=0
    forewarn:int=0
    first:int=0
    events:tuple=()
    battlefield:tuple=()
    ring_special:int=0
    soldier_expose:int=0
    soldier_weaken:int=0

# Tactical passives replace the old event on the same signature. Resolve
# only the officer leading the order, never a look-alike model or a deputy.
@dataclass(frozen=True)
class OrderTrait:
    text:str=''
    prepare:int=30
    hide:int=2
    exposure:int=4
    ambush:int=0
    recognition:int=0
    spread:int=0
    downhill:int=4
    raid:int=0
    breach:int=0
    store:int=0
    ramp:int=20
    guards:int=0

ORDER_TRAITS={
    '兵法傳承':OrderTrait('識破埋伏、奇襲率+24點，埋伏成功率最多+20點',ambush=20,recognition=24),
    '威震逍遙津':OrderTrait('本隊突擊可野外準備18秒，出發加成延長30秒',prepare=18),
    '神速奔襲':OrderTrait('本隊突擊可野外準備，準備縮短至15秒',prepare=15),
    '錦帆突襲':OrderTrait('本隊在野外也可準備突擊'),
    '蜀中伏將':OrderTrait('隱藏準備1秒，埋伏成功率最多加12個百分點',hide=1,ambush=12),
    '伏擊追襲':OrderTrait('設伏暴露後，近戰伏擊時限延至6秒',exposure=6),
    '連營之計':OrderTrait('埋伏成功，目標周圍波及半徑多0.8格',spread=800),
    '陰平奇兵':OrderTrait('下坡被發現後，近戰奇襲時限延至6秒',downhill=6),
    '奇兵破陣':OrderTrait('奇襲成功率最多加10個百分點，識破率不變',raid=10),
    '奇襲破營':OrderTrait('奇襲敵據點守軍，混亂攻防降幅多5個百分點，最高40%',breach=5),
    '鐵壁':OrderTrait('同據點友軍駐防時間累積加快50%，上限不變',store=50),
    '臨危築壘':OrderTrait('同據點友軍駐防開始累積後12秒達到最高防禦',ramp=12),
    '陳倉死守':OrderTrait('駐守己方據點，據點兵駐防上限多2個百分點',guards=2),
}
STANDARD_ORDER=OrderTrait()
OFFICER_ORDERS={i:ORDER_TRAITS[t] for i,t in SIGNATURES.items() if t in ORDER_TRAITS}
if any((i in OFFICER_ORDERS)!=(r['action']=='order') for i,r in OFFICERS.items()):
    raise ValueError('史實武將的軍令個性與名冊不符')
def order_trait(role):return OFFICER_ORDERS.get(role,STANDARD_ORDER)

# These are secondary effects of existing officer traits. Only the
# commanding officer can grant them to the formation. See 突擊專長.md.
_FIELD_TRAITS={3:'威震逍遙津',4:'魏武之略',8:'錦帆突襲',10:'一身是膽',11:'威震華夏',
    12:'萬人敵',16:'天下無雙',18:'神速奔襲',24:'白衣渡江',27:'突圍救主',
    28:'小霸王',30:'錦馬超',31:'百步穿楊',32:'奇兵破陣',116:'白馬義從',
    157:'疑城',172:'虎豹騎',227:'雪中奮擊',231:'陰平奇兵'}
_LONG_TRAITS={3:'威震逍遙津',9:'江東猛虎',19:'長驅直入',21:'鐵壁',70:'先登',
    109:'陷陣營',173:'黃鬚兒',177:'泰山雄兵',236:'操舵'}
ASSAULT_TRAITS={**_FIELD_TRAITS,**_LONG_TRAITS}
FIELD_ASSAULT=set()
LONG_ASSAULT=set()
def refresh_assault():
    for current,source in ((FIELD_ASSAULT,_FIELD_TRAITS),(LONG_ASSAULT,_LONG_TRAITS)):
        current.clear()
        current.update(i for i,t in source.items() if t in LABELS.get(i,()))
    assert FIELD_ASSAULT & LONG_ASSAULT=={3}

def outdoor_assault(role):return role in FIELD_ASSAULT

def assault_note(role):
    if role not in FIELD_ASSAULT and role not in LONG_ASSAULT:return ''
    detail=('野外可備' if role in FIELD_ASSAULT else '')+('延長30秒' if role in LONG_ASSAULT else '')
    return f'{ASSAULT_TRAITS[role]}　突擊{detail}'

def assault_seconds(bravery):
    """30–120 game seconds. Higher 勇 contributes increasingly more."""
    v=max(0,min(100,bravery))
    return 30+(90*v*v+5000)//10000

def assault_duration(role):
    from balance import ratings
    return assault_seconds(ratings(role)[1])+(30 if role in LONG_ASSAULT else 0)

# Every name uses one execution path, either a passive or a single reaction.
RING_SPECIAL=30
SOLDIER_EXPOSE=6
SOLDIER_WEAKEN=6
PASSIVES={
    **dict.fromkeys(GOLD|{'疾走','長驅'},Rule()),
    **dict.fromkeys(ORDER_TRAITS,Rule()),
    '一身是膽':Rule(longdan=True), '短慮':Rule(suffer=30),
    '洞察':Rule(unshaken=True), '膽力':Rule(relief=True),
    '規律':Rule(discipline=True), '石兵':Rule(stone=True),
    '天下無雙':Rule(), '八陣圖':Rule(), '殿軍':Rule(),
    '眼力':Rule(), '王佐':Rule(),
    '一心':Rule(ring_special=RING_SPECIAL), '妙算':Rule(soldier_expose=SOLDIER_EXPOSE),
    '詭計':Rule(soldier_weaken=SOLDIER_WEAKEN), '詐謀':Rule(),
    '發明':Rule(seconds=2), '連環策':Rule(seconds=4),
    '狼顧':Rule(seconds=3), '消火':Rule(events=(('fire','ward',35),)),
}
RULES={t:Rule() for t in ACTIONS} | PASSIVES
UNIQUE=set(SIGNATURES.values())
SPECIAL_MODIFIERS={'special','inspire','fort','suppress','hesitate'}
SIGNATURE_TECHNIQUES={}
STRONGEST=SPECIAL_MODIFIERS|{'rally','calm','shield','medic','ward','fort_calm','forewarn','guard','hinder'}

@lru_cache(None)
def profile(role):
    effects=[PASSIVES[t] for t in LABELS.get(role,()) if t in PASSIVES]
    attrs={}
    for k in Rule.__dataclass_fields__:
        values=[getattr(e,k) for e in effects]
        if k in STRONGEST:
            attrs[k]=max(values,default=0)
        else:attrs[k]=sum(values,() if k in ('events','battlefield') else 0)
    return Rule(**attrs)

CONDITIONS={
    'duel':'雙方互攻','many':'附近友將≥2人','hurt':'自身半血以下','weaker':'敵將勇較低',
    'smarter':'己智高於敵智','leading':'率至少一名具名部將','outpost':'駐守己方據點',
    'flank':'敵將正在攻擊他隊','range':'距離達射程六成','river':'水域戰役',
    'field':'據點外','early':'開戰後首60秒','late':'開戰滿兩分鐘','few':'附近敵兵較多',
    'other':'敵將魅較低','siege':'敵將在其據點內','rallied':'鬥志正常且兵力≥八成','sub':'隸屬其他主將',
    'strong':'己方兵數至少兩倍','lowfoe':'敵將鬥志低於2','ready':'本隊兵力≥八成',
    'reckless':'友軍有混亂弱點','low':'鬥志低於2','above':'高於敵將半格',
    'fire':'抵禦火神或火攻','strongfoe':'敵將勇較高','peace':'周圍無敵兵',
    '埋伏':'埋伏','奇襲':'奇襲','steady':'鬥志不低於2','hurtfoe':'敵將半血以下'}

@lru_cache(None)
def resolve(role,active):
    r=profile(role)
    if not active:return r
    attrs=vars(r).copy()
    for _,field,value in active:
        attrs[field]=max(attrs[field],value) if field in STRONGEST else attrs[field]+value
    return Rule(**{k:v for k,v in attrs.items() if k in Rule.__dataclass_fields__})

INTRINSIC={
 '詭計':f'2.65格內最近三支敵軍的士兵攻擊傷害−{SOLDIER_WEAKEN}%，同類取最高',
 '詐謀':'每戰首次接戰，2.65格內依雙方智混亂1～8秒，敵智100限1秒',
 '一心':f'受圍時自身特殊技機率相對提高{RING_SPECIAL}%',
 '妙算':f'與敵將接戰時，附近最近三支敵軍士兵防禦−{SOLDIER_EXPOSE}%',
 '天下無雙':f'普攻+{UNRIVALLED[16][0]:.0%}減{UNRIVALLED[16][1]:.0%}擋+{UNRIVALLED_BLOCK:.0%}第2、3將各+{UNRIVALLED_STEP:.0%}/{UNRIVALLED_GUARD_STEP:.0%}/{UNRIVALLED_BLOCK_STEP:.0%}',
 '伏龍':'必識破、視野揭伏。本隊及近兩隊、駐點守軍遠程攻擊與頻率+10%',
 '眼力':'部隊視距與全向警戒距離為三倍',
 '王佐':'全軍具名武將回血上限由80%提高至95%，不疊加',
 '八陣圖':'守己方據點接戰2秒，石兵必成且延長2秒',
 '殿軍':'本隊及最近三支撤退友軍免除撤退減防',
 '洞察':'本隊免疫混亂，駐守己方據點時守軍同享',
 '火神':'本隊免受敵軍火計傷害，駐守己方據點時守軍同享',
 '鳳雛':'近兩敵隊伏襲、石兵成功率×0.6，攻城特技半徑+0.4格',
 '虛實':'近三敵隊新受混亂時間+30%',
 '神眼':'最近兩支其他友軍新受混亂時間減半',
 '脫兔':'撤退時全隊移速合計+60%',
 '飛將':'突擊期間全隊移速合計+50%',
 '疾走':'平時未接戰全隊移速+12%，不與撤退或突擊疊加',
 '長驅':'突擊出發滿10秒後全隊移速合計+40%',
 '任才':'本隊士兵各取主將及近兩友將最高統、智',
 '神威':'本隊騎兵攻頻+14%，交戰時近兩敵將無雙率減6點',
 '神將':'近三友將神速、強襲、齊射發動率相對提高25%，延長5秒（可破上限）',
 '鬥將':'遭兩名以上敵將近攻，無雙率+12點、無雙延長1秒',
 '矍鑠':'累計每接戰10秒，無雙率+1點、威力+3%，最多十層',
 '奸雄':'近三友將無雙首判1秒、之後每8秒判定，特殊技延長2秒（有上限）',
 '梟雄':'最近交戰敵將無雙縮短1秒，自身無雙延長1秒',
 '神機':'近兩敵將首次判定推遲2秒，特殊技縮短2秒，最短3秒',
 '黃天':'接戰每10秒為附近最傷友將含自身回2%，計入一般療額',
 '規律':'己方據點內就近友軍免疫混亂',
 '石兵':'守己方據點機率使敵軍短暫混亂',
 '膽力':'受圍每5秒回1%，每戰上限10%',
 '短慮':'受混亂時間+30%，任部將時主將受影響一半',
 '消火':'守己方據點時，駐軍受火計傷害−35%',
 '一身是膽':'體力低於40%每秒回0.2%，獨立上限15%',
}
def description(label,*,native_fire=False,role=None):
    if label=='優柔' and role==36:return '官渡208任主將時軍令、策略點回復為60%，轉敵24秒內下次特技少1秒'
    if label=='魏武之略':
        return f'本兵攻+{WEIWU_OWN}%無雙+10點，近兩隊將兵攻+3%無雙+2點'
    if label=='八陣圖':
        return '近三將特技率+30%，本隊及近兩隊免混亂、特技傷害減半'
    if label=='狼顧':return '自身特殊技延長3秒。總大將未接戰時壓制附近交戰敵將特技率'
    if label=='連環策':return '本隊近兵分擔權重+36%，士兵實扣體力。自身特殊技延長4秒'
    if label=='赤壁烽火':
        return '特技擊兵後30秒內，友將下次突襲失機轉為成功'
    if label=='王佐之才':
        return f'任主將時本隊士兵統取統、魅較高值。近兩隊友軍混亂縮短{ACTIONS[label].amount}秒'
    if label=='護衛':
        from damage_share import GUARD_DISCOUNT
        return f'替將承傷減{GUARD_DISCOUNT:.0%}。敵將蓄無雙時，最傷友將12秒內無雙減傷25%'
    if label=='仁德之主':
        from balance import RENDE_SOLO,RENDE_ALLY,escort_multiplier
        solo,ally=(escort_multiplier(14 if role is None else role,r) for r in (RENDE_SOLO,RENDE_ALLY))
        return f'近兵分擔權重最高×{solo:.2f}，友將在旁×{ally:.2f}。最近混亂友軍提早{ACTIONS[label].amount}秒恢復'
    if label in ORDER_TRAITS:return ORDER_TRAITS[label].text
    if label in INTRINSIC:return INTRINSIC[label]
    if label in PASSIVES:return f'自身特殊技延長{PASSIVES[label].seconds}秒'
    return ACTIONS[label].text()

MAX_TRAITS=6
MAX_TACTICS=6

@lru_cache(None)
def tactic_lines(role,native_fire=False):
    """One line per implemented tactical modifier, for either command panel."""
    from balance import ratings
    from specialties import effects
    return _tactics(role,ratings(role),effects(role))

def preview_tactics(role,stats,labels):
    """Render a draft with the same rules as combat without changing any registry."""
    from specialties import tactic_school
    return _tactics(role,stats,tactic_school(role,labels))

def _tactics(role,stats,rules):
    from combat_rules import has_formation
    from specialties import SINGLE_COMBAT,PARRY,might,exchange_cap
    from campaign_traits import RULES as ARMY
    lines=[]
    bravery=stats[1]
    command=max(stats[0],stats[2])
    if value:=might(bravery):
        lines.append(f'猛將　勇{bravery}，對將輕擊、重擊、無雙＋{100*value:g}%')
    if role in PARRY:
        power,limit=PARRY[role]
        lines.append(f'格擋　多一敵將，受將普攻除數＋{power*bravery/100:g}，最多{limit}次')
    if has_formation(role):
        from balance import formation_protection,FORMATION_MIN
        guard=100*formation_protection(role,command=command)
        lines.append(f'陣勢　附近友兵至少{FORMATION_MIN}人，自身普攻減傷{guard:g}%')
    if role in SINGLE_COMBAT:
        lines.append(f'互攻敵將　＋{100*SINGLE_COMBAT[role]:g}%×(1+勇差÷100)，合計≤{100*exchange_cap(role):g}%')
    if role in ARMY:
        _,engaged,_,effect=ARMY[role]
        lines.append('總大將'+('接戰' if engaged else '未接戰')+'時，附近'+effect)
    lines.extend(e.text(role,command=command) for e in rules)
    if len(lines)>MAX_TACTICS:raise ValueError((role,lines))
    return tuple(lines)

for _role,_tags in LABELS.items():
    if not 0<len(_tags)<=MAX_TRAITS or len(set(_tags))!=len(_tags) or set(_tags)-RULES.keys():
        raise ValueError((_role,_tags))

def register_profiles():
    from custom_generals import PROFILES
    from officer_edits import apply_labels
    for i,record in PROFILES.items():
        tags=tuple(record['labels'])
        if set(tags)-RULES.keys():raise ValueError('無法辨識自創武將個性')
        DATA[i]=dict(name=record['name'],source=record['name'],labels=list(tags),
                     raw=list(tags),selected=list(tags))
        LABELS[i]=tags
    apply_labels(DATA,LABELS)
    refresh_assault()
register_profiles()
