"""SM5 Commander traits. Each tactical translation is explicit and inspectable."""
from mod_paths import ASSETS
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import json
from specialties import WEIWU_OWN,WEIWU_MUSOU,BOOK,BASIC,UNRIVALLED,UNRIVALLED_STEP,UNRIVALLED_GUARD_STEP,UNRIVALLED_BLOCK,UNRIVALLED_BLOCK_STEP,UNRIVALLED_BREAK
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
    '兵法傳承':OrderTrait('識破+24點，伏擊率最多+20點、波及半徑+0.5格',ambush=20,recognition=24,spread=500),
    '威震逍遙津':OrderTrait('本隊突擊可野外準備12秒，出發加成延長30秒',prepare=12),
    '神速奔襲':OrderTrait('本隊突擊可野外準備，準備縮短至14秒',prepare=14),
    '錦帆突襲':OrderTrait('本隊可野外準備突擊，準備只需22秒',prepare=22),
    '白衣渡江':OrderTrait('埋伏隱蔽只需1秒，暴露後8秒內仍可近戰伏擊',hide=1,exposure=8),
    '蜀中伏將':OrderTrait('隱藏準備1秒，埋伏成功率最多加16個百分點',hide=1,ambush=16),
    '伏擊追襲':OrderTrait('設伏暴露後，近戰伏擊時限延至7秒',exposure=7),
    '連營之計':OrderTrait('埋伏成功，目標周圍波及半徑多1.5格',spread=1500),
    '陰平奇兵':OrderTrait('下坡被發現後，近戰奇襲時限延至10秒',downhill=10),
    '奇兵破陣':OrderTrait('奇襲成功率最多加18個百分點，識破率不變',raid=18),
    '奇襲破營':OrderTrait('奇襲敵據點守軍，混亂攻防降幅多7個百分點，最高40%',breach=7),
    '鐵壁':OrderTrait('同據點友軍駐防時間累積加快100%，上限不變',store=100),
    '臨危築壘':OrderTrait('同據點友軍駐防開始累積後10秒達到最高防禦',ramp=10),
    '陳倉死守':OrderTrait('駐守己方據點，據點兵駐防上限多4個百分點',guards=4),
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
SHENJIANG_SECONDS=0
SOLDIER_EXPOSE=6
SOLDIER_WEAKEN=6
from san14 import DESCRIPTIONS as SAN14, AREA_NAMES, area_text
from adviser_relief import STATUS_AURAS, status_text
PASSIVES={
    **dict.fromkeys(SAN14,Rule()),
    **dict.fromkeys(ORDER_TRAITS,Rule()),
    '一身是膽':Rule(longdan=True), '洞察':Rule(unshaken=True), '石兵':Rule(stone=True),
    '天下無雙':Rule(), '八陣圖':Rule(), '連環策':Rule(seconds=4), '狼顧':Rule(seconds=4),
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
    'flank':'敵將正在攻擊他隊','range':'距離達射程六成','river':'水中、岸邊1格內或船上',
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
 '天下無雙':(f'普攻+{UNRIVALLED[16][0]:.0%}減{UNRIVALLED[16][1]:.0%}擋+{UNRIVALLED_BLOCK:.0%}。'
           f'2、3將各+{100*UNRIVALLED_STEP:g}/{100*UNRIVALLED_GUARD_STEP:g}/{100*UNRIVALLED_BLOCK_STEP:g}%，攔截需兵+{UNRIVALLED_BREAK:.0%}'),
 '一身是膽':'體力低於40%每秒回0.2%，獨立上限20%',
}
def description(label,*,native_fire=False,role=None):
    if label in AREA_NAMES:return area_text(label,role)
    if label in STATUS_AURAS:return status_text(label,role)
    if label in ('黃天','血路','鐵壁','臨危築壘'):
        from trait_range import tier_limit
        cap=tier_limit(role) if role is not None else None
        if label=='黃天':return f'每10秒治療最近{cap or "1–3"}支其他友隊最傷武將各2%，計一般療額'
        if label=='血路':return f'最近{cap or "1–3"}支其他撤退友隊行軍時防禦×1.2'
        scope=f'同據點本隊及最近{min(2,cap) if cap else "1–2"}支友隊（含守軍）'
        return scope+ORDER_TRAITS[label].text.removeprefix('同據點友軍')
    if label in SAN14:return SAN14[label]
    if label=='魏武之略':
        return f'兵攻/無雙+{WEIWU_OWN}%/{WEIWU_MUSOU}點，近兩隊+3%/2點，施技25秒副將早休5秒'
    if label=='八陣圖':
        return '近三將特技率+40%，本隊及近兩隊免混亂、特技傷害減半'
    if label=='狼顧':return '自身特殊技延長4秒。總大將未接戰時壓制附近交戰敵將特技率'
    if label=='連環策':return '本隊近兵分擔權重+50%，士兵實扣體力。自身特殊技延長4秒'
    if label=='赤壁烽火':
        return '特技擊兵後45秒內，友將下次突襲失機轉為成功'
    if label=='王佐之才':
        return f'任主將時本隊士兵統取統、魅較高值。近兩隊友軍混亂縮短{ACTIONS[label].amount}秒'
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
