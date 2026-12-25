"""Build the roster reference from exactly the labels used by F6 and F7."""
from pathlib import Path
from historical import OFFICERS
import csv
from personality import assault_note,ASSAULT_TRAITS,assault_duration,DATA,LABELS,tactic_lines,description,SIGNATURES,TIER,ORDER_TRAITS,OFFICER_ORDERS,GOLD
from retreat_speed import RATE,RETREAT_RATE,HARE,FLYING,LONG,LONG_DELAY,MARCH
from skills import SKILL_TYPES,SPECIAL_MINUTES,BASE_FIRE_CAP
from duel_rules import special_rate
from balance import (ESCORT_SCALE,GENERAL_HP,GENERAL_ATTACK,officer,ratings,
                     brace_chance,BRACE_CHANCE,BRACE_RECOVERY,AVOIDANCE_LIMIT)
from specialties import WEIWU_OWN,WEIWU_MUSOU,PARRY,UNRIVALLED,UNRIVALLED_STEP,UNRIVALLED_GUARD_STEP,UNRIVALLED_BLOCK,UNRIVALLED_BLOCK_STEP,UNRIVALLED_BREAK,officer_base,effects,GUARD_MEN,GUARD_CAP

from mod_paths import DOCS as HERE

def category(tag):
    if tag in GOLD:return '金色'
    if tag in SIGNATURES.values():return '模組專屬'
    return '一般'

def gold_index():
    rows=[(i,t) for i,tags in LABELS.items() for t in tags if t in GOLD]
    rows.sort(key=lambda p:(TIER.get(p[0],6),p[0]))
    return [f'## 《三國志14》金色個性（{len(GOLD)} 項）','',
            '以下列出本模組的實際效果。「點」指機率的百分點，加 12 點會使 12% 變為 24%。','',
            '| 個性 | 武將 | 生效條件與效果 |','| --- | --- | --- |',
            *[f"| {tag} | {DATA[i]['name']} | {description(tag,role=i)} |" for i,tag in rows],'',
            '### 個性結算','',
            '- 範圍個性按主將位置選最近的部隊，每一來源最多三隊。第一級三隊、第二級兩隊、其餘一隊，個性另有較小上限時依說明。副將與士兵不另占名額。同一項友方加成或敵方減益只取最強值，攻防分開取值。','',
            '- 曹操的奸雄提高其他友隊攻防，關羽的神將提高其他友隊的野戰攻擊與防禦。兩人同時在場只取較強值。兩者不改技能時鐘。','',
            '- 劉備的仁德之主使最近一座可補兵的己方據點每 12 秒派兵。普通據點為 20 秒，王佐為 18 秒。取最快間隔，不額外增兵。若無路可走仍不派兵。','',
            '- 郭嘉的十勝之策保護本隊與最近兩隊。混亂、挑釁、止步、偽報、離間在命中時算一次。神眼、明鏡等同類減時不疊加。免疫優先。','',
            '- 眼力把一般正面視距提高到 9 格，全向警戒 2.25 格，隱藏目標正面距離 3.75 格。伏龍不額外揭露隱藏敵軍。','',
            '- 黃天每十秒援助附近其他隊，每隊一名傷勢最重的武將，消耗正常治療額度。醫術、再起取較快回血速度，正常上限仍為 80%。','',
            '- 火神免疫本隊及駐點守軍所受敵軍火計。原生火柱與普通攻擊同時命中時，遊戲未必能分開兩筆傷害。','',
            '### 戰場轉換','',
            '- 攻城以攻擊守軍判定，破城以攻擊守軍或進入敵據點判定。進入據點不直接改變其耐久。山地看對手高差，森林採用遊戲樹林區域，水戰採用水域劇本。','',
            '- 士氣個性用部隊鬥志、附近潰滅及限時攻防表示，不改全軍起始士氣。斷糧指己方據點外無友隊支援。沒有俘虜、內政與異民族事件的項目，分別以追擊、補給或守軍表示。','',
            '- 設計參照 [光榮特庫摩](https://www.gamecity.com.tw/sangokushi14/chara-personality.html) 及 [三國志14 PK 個性表](https://sangokushishin.attoile.com/14pk-game/kosei/)。表中數字均為本模組設定。','']

def guard_index():
    # Group identical rules while keeping both of Cao Hong's recipients.
    by_effect={}
    officers=set()
    for role in sorted(DATA):
        for effect in effects(role):
            if effect.what=='guard':
                by_effect.setdefault(effect.text(role),[]).append(DATA[role]['name'])
                officers.add(role)
    count=sum(map(len,by_effect.values()))
    return ['## 普攻減傷戰法一覽','',
            f'共 {len(officers)} 名武將、{count} 項戰法，全部使用同一公式。相同條件和效果合列一行。表列上限取決於提供戰法者的統、智較高值。兵數則取受保護的武將或副將身邊的友兵數，最多計 {GUARD_MEN} 人。自身戰法與最強友軍支援合計，普通戰法減傷仍以 {GUARD_CAP}% 為限。','',
            f'**普攻減傷率 ＝ {GUARD_CAP}% ×（提供者的統、智較高值 ÷ 100）×（受保護者身邊友兵數 ÷ {GUARD_MEN}）**','',
            '司馬懿須體力不高於 65%，且有射程內的攻擊目標，目標的智力不影響減傷率。曹操與諸葛亮都沒有這類普攻減傷戰法。詳見[不同兵數下的減傷率](軍令說明.md#友兵與普攻減傷)。陣勢、死守、限時應變個性與技能減傷另依各自規則。','',
            '| 武將 | 發動條件、受保護者與減傷上限 |','| --- | --- |',
            *[f"| {'、'.join(names)} | {effect} |" for effect,names in by_effect.items()],'']

def write():
    attack,defense,limit=UNRIVALLED[16]
    parry,extra=PARRY[12]
    relief=next(e.peak(33) for e in effects(33) if e.when=='flank' and e.what=='guard')
    panel=officer(16).attack
    against_general=panel*officer_base(16)
    brace_timing=(f'勇抵擋成功後冷卻 {BRACE_RECOVERY/60:g} 秒。' if BRACE_RECOVERY else
                  '勇抵擋沒有冷卻時間，成功後下一次符合條件的受擊仍可判定。')
    text=['# 武將個性與戰法','',
          '在 F6 或 F7 選武將，點「個性」查看最多六項特性。點「戰法」查看最多五條加成。「換將」可查編隊內的其他具名武將。按 Ctrl+F 可在本頁搜尋姓名。','',
          '面板以金色標示《三國志14》的金色個性，紫色標示模組專屬個性，青色標示一般個性。事件成功發動後冷卻 30 秒，持續時間按個性所列。常駐個性及石兵依各自條件生效。總大將的支援也受範圍和人數限制。','',
          '## 普通攻防與分擔','','普通攻防先按武將能力或兵種計算基準，再合併個性、戰法、友軍、地形、據點、鬥志與士氣等效果。攻擊加成前 70% 全額生效，再逐漸趨近基準的 2.2 倍。防禦加成前 30% 全額生效，再逐漸趨近基準的 1.6 倍。混編部隊逐兵種計算，出手頻率、無雙、特殊技及命中後的減傷另計。','','普通攻擊確認造成傷害時，減傷後給受擊武將本人保留至少 1 點損失，近兵、副將及護衛最多分擔其餘損失。遠景血條只能按整格記帳。未命中、完整格擋或免疫不補扣血，也不放大原版不足 1 點的損失。','','## 友軍支援如何計算','',
          '每個受益者依兵種、效果與來源分開計算。主將給本隊的效果及具名部將給自己小隊的效果視為自身加成。不同的自身加成保留，友軍對同一項效果只取當下符合條件的最高一項。士兵攻擊、體力和出手頻率各自選擇支援者。範圍、對象數、事件時限和最終上限仍然有效。','',
          '例如本隊攻擊自加 13%，另有友隊攻擊支援 20% 和 30%，合計為 43%。統勇智魅依原公式另算。','',
          *gold_index(),
          '## 行軍與撤退','',
          '「莽撞」在接觸撤軍時主動追擊，與另一支敵隊接戰時轉為迎敵。主將有「功名」時，本隊撤退準備在統率計算後加 3 秒。「一心」使本隊每項降防幅度減輕 40%，撤退和混亂期間仍有效。','',
          '「智囊」額外提供一名同智普通參謀的策略點收入。智 80 以下或等於 80 時沒有額外收入。持有者若是軍師，軍師本職收入不翻倍。','',
          f'「疾走」讓本隊正常行軍時移速 +{MARCH-1:.0%}，接戰時停止，不與突擊或撤退疊加。撤退時仍可被追擊，移速 +{RETREAT_RATE-1:.0%}，主將有「脫兔」時改為 +{HARE-1:.0%}。除撤退專用效果外，一般能力、個性及戰法加成暫停，抵達或中止後恢復。','',
          '護衛友軍時，護衛在受護主將 2.65 格內且敵人可接近，會引開敵軍。多人護衛時先攻擊離進攻方最近的一隊。挑釁優先，其次是「長驅」對指定敵隊的鎖定。','',
          '「殿軍」使本隊撤退移動時的防禦乘 1.3。「血路」保護附近撤退友隊，防禦乘 1.2。「惰弱」使本隊撤退防禦乘 0.85。','',
          '## 軍令專長','',
          '突擊、埋伏和奇襲依發令部隊的主將判定。姜維也可作為部將協助識破。守備支援只限同一己方據點，同類的友軍支援取最高值。準備與持續時間都按戰鬥秒計算，詳見[軍令說明](軍令說明.md#突擊)。','',
          '| 軍令 | 武將 | 個性 | 效果 |','| --- | --- | --- | --- |',
          *[f"| {kind} | {DATA[i]['name']} | {SIGNATURES[i]} | {OFFICER_ORDERS[i].text} |"
            for kind,roles in [('突擊',(3,18,8)),('埋伏',(203,245,6)),('埋伏與識破',(4000,)),('奇襲',(231,32,78)),('守備',(21,62,69))]
            for i in roles],'',
          '另有突擊專長附於原有個性。全名單、秒數及史料見[突擊專長](突擊專長.md)。一般只能在己方據點準備。出發立即鬥志 +1，基本期為 30 ＋ 90 ×（勇 ÷ 100）² 秒，四捨五入。張遼獨有野外準備及延長 30 秒兩項。','',
          f'突擊出發時全隊移速 +{RATE-1:.0%}。主將有「飛將」時從出發起改為 +{FLYING-1:.0%}。各項列出的都是總加成。','',
          '成功率加成只由失機機率轉入，保留識破和免疫。守備專長仍須先靜止 20 秒，受攻擊後不再累積。','',
          '## 戰法','',
          f'- 勇 100 時，武將的基準體力增加 {100*GENERAL_HP:g}%，面板攻擊增加 {100*GENERAL_ATTACK:g}%。勇 60 以下（含）的體力與攻擊維持原值。',
          f'- 勇 100 時，抵擋士兵普攻的機率為 {100*BRACE_CHANCE:g}%，抵擋敵將輕擊的機率依勇差為 {100*brace_chance(16,16):g}～{100*brace_chance(16,13):g}%。先判定個性閃避，兩者合計機率上限為 {100*AVOIDANCE_LIMIT:g}%。{brace_timing}',
          '- 一般勇抵擋每次體力變動只判定一次。多人同時命中時，按各自造成的傷害占比計算抵擋機率。勇抵擋成功時，只免除一個小隊的士兵普攻或一名敵將、副將的輕擊。兩隊士兵各造成一半傷害時，成功也只能擋下一半。',
          '- 本隊近兵替將領分擔普攻時會實際扣血。水平半徑＝0.4＋0.003 ×（統＋智）格，高低差最多 0.5 格。可用的士兵按人平均分擔，每人保留最後 1 點體力。無兵可付、無法確認扣款或超出範圍時，對應傷害仍由武將承受。',
          '- 猛將依本人勇提高對具名敵將的輕擊、重擊及無雙傷害。勇 75 以下（含）為零，其後按 25% × ((勇 − 75) ÷ 25)² 計算，最高 25%。具名部將適用，無名副將與士兵不適用。特殊技傷害不變。無雙先按原有威力和防護結算，再乘一次猛將倍率。遠景成功命中時保留小數餘額。',
          f'- 具名武將對具名敵將普攻時，先按本人勇調整面板攻擊。以勇 {ratings(16)[1]} 的呂布為例，面板攻擊為基準的 {panel:g} 倍，乘以 {officer_base(16):g} 後，對將基礎攻擊為 {against_general:g} 倍（+{100*(against_general-1):g}%）。詳見[勇與體力](軍令說明.md#勇與體力)。',
          '- 輕擊與重擊先將猛將和互攻敵將相加，再乘入對將基礎攻擊。合計上限一般為 45%，張飛為 48%。張飛與同勇敵將互攻時，合計為 21.16% ＋ 25% ＝ 46.16%。無雙只取猛將的 21.16%。混亂時停用這兩項。呂布的天下無雙另計。',
          '- 第一至第四級名將有「陣勢」。以武將為中心，半徑 2.65 格內、高低差不超過 1.4 格的友軍小隊合計至少 20 名士兵時，武將本人受到的普通攻擊傷害減少 1% 至 5%。基礎減傷 1%，只取本人統、智較高值，超過 60 後每點再加 0.1 個百分點，至多增加 4 個百分點。降至 19 人即失效。陣勢不增加士兵攻擊。',
          f'- 天下無雙使呂布個人普攻增加 {attack:.0%}，受到的普攻傷害減少 {defense:.0%}。半徑 2.65 格、高低差 1.4 格內的第二及第三名可作戰具名敵將，各讓呂布的普攻加成再增加 {100*UNRIVALLED_STEP:g} 個百分點、普攻減傷再增加 {100*UNRIVALLED_GUARD_STEP:g} 個百分點，最多計 {limit} 名。具名部將也算，無名副將不算。雙方兵數與敵方近兵分擔比例均不改變減傷。士兵、副將不加攻，無雙及特殊技另計。',
          f'- 天下無雙使敵將近兵攔截呂布本人普攻所需人數增加 {UNRIVALLED_BREAK:.0%}。只影響這一擊的近兵分擔。敵將無近兵時不增加傷害，其他將兵的攻擊照常結算。',
          f'- 天下無雙另使呂布抵擋具名敵將輕擊的機率在勇的基礎上增加 {100*UNRIVALLED_BLOCK:g} 個百分點。第二及第三名附近敵將各再加 {100*UNRIVALLED_BLOCK_STEP:g} 個百分點，近景先辨識輕擊。合併受擊時，按天下無雙減傷後該將本人的估算傷害判定，最高為最大體力的 1%。最多分別判定傷害最高的 {limit} 名具名敵將。格擋率不乘以傷害占比，擋下時只免除該將的一份。無名副將與士兵仍用一般勇規則。',
          f'- 張飛的格擋只計算能作戰且直接攻擊他的具名敵將。第一名以外每多一名，受到的敵將普攻除數在 1 的基礎上增加 {parry:g} × 本人勇 ÷ 100，最多增加 {extra} 次。士兵及副將造成的傷害不受影響。',
          '- 附近支援按來源武將的等級限制對象。第一級最多 3 名或隊，第二級最多 2 名或隊，第三級以下及未分級最多 1 名或隊。武將效果逐人選，兵種效果按編隊選，同隊小隊合用一個名額。一般半徑 2.65 格，高低差至多 1.4 格，先取最近的合資格對象，同距離依遊戲欄位排序。同一項外來加成取最高。常駐支援逐次更新，事件按發動時的對象與時限生效。基本能力、據點兵沿用的統智及特殊技本身的攻擊範圍另計。',
          f'- 曹操的「魏武之略」使本隊士兵攻擊 +{WEIWU_OWN}%，曹操的無雙發動率加 {WEIWU_MUSOU} 個百分點。最近兩支友軍的主將及士兵攻擊 +3%，主將無雙率加 2 個百分點。由主將判定無雙，士兵不獨立施放。取消舊有本隊士兵體力加成，保留本隊副將攻擊 +6% 的戰法。特技後 25 秒內本隊副將休息準備縮短 5 秒。',
          '- 諸葛亮的「八陣圖」提高最近三名其他友將的特殊技發動率，依各人的基礎機率相對增加 40%。例如原本 4.167% 提高至 5.833%。本隊及最近兩支友軍免受新混亂，受到敵方特殊技傷害減半。包含埋伏、奇襲與石兵。普攻與無雙不減半。守己方據點接戰 2 秒後石兵必成，時長另加 2 秒。',
          '- 荀彧任主將時，「王佐之才」讓本隊士兵以統、魅較高值計算統。統 54、魅 94 時按 94 結算士兵體力、攻擊與近戰出手頻率。武將本人、副將本人、其他友軍與據點守軍不受此加成。分擔仍實扣近兵體力，分擔距離仍按原統、智計算。撤退、混亂或暫停行動時停用。原有的解亂事件仍能使附近最多兩隊友軍混亂縮短 6 秒，事件冷卻不影響士兵的統。',
          '- 龐統的連環策使本隊近兵分擔權重增加 50%。每次分擔都實扣士兵體力。司馬懿、周瑜、諸葛亮、曹操沒有額外近兵分擔倍率。',
          '- 普攻按當前目標小隊分開計算。前三名武將（含副將）及前六名近戰兵維持全效，超過後同類全員一起降低效率，總傷害仍會上升。遠程兵不占名額，也不受影響。詳見[三路攻點](三路攻點.md)。',
          '- 本隊副將、具名部將及正在護衛的友將可以代主將承受 30% 傷害。若有多人符合條件，只選受擊前體力百分比最高的一人。護衛者須在 2.65 格內、高低差不超過 1.4 格，體力比例高於主將且超過 30%。代受傷害最多扣至自身 30%，不足的部分由原受擊者承受。持有「護衛」個性的武將代受傷害減少 10%，不影響原受擊者的減傷量。下達護衛軍令不會取得該個性。執行護衛的主將不能再由別人代受傷害，連自己的副將也不行。',
          f'- 關平（第{TIER[33]}級）攻擊的敵軍若正攻擊關平附近另一位友將，且兩次攻擊都在各自射程內，只有該名友將按自己身邊的友兵數獲得最高 {relief:g}% 的普攻減傷。關平附近的本隊盾兵同時提高 14% 出手頻率。',
          f'- 敵將鎖定關平本人開始無雙蓄力時，「{SIGNATURES[33]}」保護附近體力最低的一名友將。該友將在 15 秒內第一次受到的無雙傷害減少 35%。此個性成功發動後冷卻 30 秒，不影響關平接戰解圍或勇抵擋。',
          '- 兵力比例以小隊現存人數除以滿編人數。兵力優勢比例為雙方附近兵數之差除以較多一方兵數，僅優勢一方為正。智優勢用己智減敵智。比例介於 0 和 1。',
          '- 被包圍指至少三名敵將直接鎖定本人，或附近敵兵至少 20 人且達己方兩倍。死守每戰一次。同類友軍支援只取最高值。','',
          *guard_index(),
          '## 特殊技','',
          '以智 60 為準，一般及第五級平均接戰 30 分鐘判中一次，第四級 20 分鐘，第三級 8 分鐘，第二級 6 分鐘，第一級 4 分鐘。智越高，特殊技機率增幅越大，智 100 為兩倍。名冊已計入智力，未計個性及敵軍干擾。玩家的特殊技仍由本人釋放，智力影響蓄積速度。據點火計按等級限制每次總傷害。無雙基礎機率 12%。','',
          '## 近身交戰','',
          '敵我武將都會在出招前觀察對手。勇高時更常主動出擊，敵方防禦時偏向重擊。對手起手攻擊時可防禦或翻滾，止步或退路不安全時不翻滾。統高的主將更常指揮身邊 2 至 4 名步兵合擊。這些士兵須已鎖定同一人並在射程內，命中仍由遊戲判定。','',
          '## 名冊','',
          f'共 {len(TIER)} 位名將。第一至第四級合計 {sum(t<=4 for t in TIER.values())} 人，第五級 {sum(t==5 for t in TIER.values())} 人。','']
    rows=[]
    roster=set(range(326))|OFFICERS.keys()
    for role in sorted(roster,key=lambda i:(TIER.get(i,6),i)):
        tags=LABELS[role]
        rules=[('【'+category(t)+'】' if category(t)!='一般' else '')+f'{t}　{description(t,role=role)}' for t in tags]
        if assault_note(role):
            j=tags.index(ASSAULT_TRAITS[role])
            rules[j]+=f'。{assault_note(role).split("　")[-1]}，出發持續{assault_duration(role)}秒'
        lines=list(tactic_lines(role))
        name=DATA[role]['name']
        k=TIER.get(role,0)
        rank=f'第{k}級' if k else '一般'
        skill=SKILL_TYPES[role]
        cap=f'，據點總傷害上限 {BASE_FIRE_CAP[k]}%' if skill=='火計' else ''
        minutes=round(SPECIAL_MINUTES[k]/special_rate(ratings(role)[2]),2)
        text.extend([f'### {name}　{rank}','',f'{skill}　平均接戰 {minutes:g} 分鐘判中一次{cap}。','',
                     '**個性**','',*['- '+s for s in rules],'','**戰法**','',*['- '+s for s in lines],''])
        rows.append([role,name,rank,skill,*rules,*['']*(6-len(tags)),*lines])
    (HERE/'個性說明.md').write_text('\n'.join(text),encoding='utf-8')
    with (HERE/'戰法調整明細.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        width=max(15,max(map(len,rows)))
        for row in rows:row.extend(['']*(width-len(row)))
        w.writerow(['編號','姓名','等級','特殊技']+[f'個性{i+1}' for i in range(6)]+[f'戰法{i+1}' for i in range(width-10)])
        w.writerows(rows)
    assert len(rows)==326+len(OFFICERS) and all(len(r)==width for r in rows)
    from personality import PASSIVES
    from collections import defaultdict
    officers=defaultdict(list)
    for i,tags in LABELS.items():
        if i not in roster:continue
        for tag in tags:officers[tag].append(DATA[i]['name'])
    with (HERE/'個性觸發對照.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['個性','類型','生效規則','人數','武將','顯示分類'])
        for tag,names in officers.items():
            kind=('被動及事件' if tag=='王佐之才'
                  else '軍令' if tag in ORDER_TRAITS else '被動' if tag in PASSIVES else '事件')
            w.writerow([tag,kind,description(tag),len(names),'、'.join(names),category(tag)])
if __name__=='__main__':write()
