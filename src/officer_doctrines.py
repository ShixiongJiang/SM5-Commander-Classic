"""Tier 1–5 tactical rules and their design sources, excluding the four separate command arts.

The notes describe the theme of each rule. Troop assignments and bonuses are game design.
"""

TACTICS = {
    0: 'hurt self evade 18,pressed foot attack 13',  # 夏侯惇
    1: 'critical self stand 60 10,always weak guard',  # 典韋
    2: 'wounded_contact self guard,trap self scheme 22',  # 司馬懿
    3: 'few self evade 19,early horse tempo 14',  # 張遼
    4: 'always deputy attack 6,always near attack 3,late friends resolve 16',  # 曹操
    5: 'chorus near tempo 4,volley ranged tempo 14,plan self scheme 17,lure infantry rhythm 1',  # 周瑜
    6: 'flank army tempo 13,river archers attack 12,trap self scheme 20',  # 陸遜
    7: 'steady bow tempo 13,range bow attack 14',  # 孫尚香
    8: 'flank vanguard attack 16,early foot tempo 12',  # 甘寧
    9: 'full foot hp 9,clash friends guard,river foot tempo 9',  # 孫堅
    10: 'ring self evade 23,few weak guard',  # 趙雲
    11: 'duel near tempo 7,always friends guard',  # 關羽
    12: 'critical self stand 59 8',  # 張飛
    13: 'pressed self prepare 1,plan friends scheme 18,dispatch guard rotation 60',  # 諸葛亮
    15: 'smart friends ward 19,duel self evade 20',  # 貂蟬
    16: 'steady riders attack 15,ring self guard',  # 呂布
    17: 'critical self stand 60 9,clash escort ward 28',  # 許褚
    18: 'early ranged tempo 14,field horse attack 14',  # 夏侯淵
    19: 'siege shield attack 13,flank foot tempo 12',  # 徐晃
    20: 'flank ranged tempo 13,pursue army attack 10',  # 張郃
    21: 'fort guard tempo 12,fort self guard',  # 曹仁
    22: 'crowd friends ward 18,steady deputy attack 10',  # 曹丕
    23: 'always bow attack 13,duel horse tempo 13',  # 太史慈
    25: 'hurt self ward 24,hurt near tempo 10',  # 黃蓋
    26: 'critical self stand 63 10,hurt weak ward 22',  # 周泰
    27: 'few weak guard,pressed foot tempo 13',  # 凌統
    28: 'early vanguard tempo 13,duel self guard',  # 孫策
    30: 'always horse attack 14,steady horse hp 11',  # 馬超
    31: 'always bow attack 13,range bow tempo 14',  # 黃忠
    32: 'raid self scheme 18,flank vanguard attack 16',  # 魏延
    33: 'flank friends guard,flank shield tempo 14,late weak resolve 15',  # 關平
    34: 'plan friends scheme 15,siege army attack 20,chain army command 9',  # 龐統
    35: 'advantage horse attack 16,rallied vanguard tempo 11',  # 董卓
    36: 'always army hp 7,crowd reserves attack 14',  # 袁紹
    37: 'low near hp 9,low friends resolve 26',  # 張角
    38: 'always weak ward 21,low weak resolve 14',  # 甄宓
    39: 'crowd friends focus 1,ally weak ward 14',  # 小喬
    40: 'always rock tempo 13,siege rock attack 16,fort gunners tempo 11',  # 月英
    44: 'steady army tempo 9,always deputy guard',  # 于禁
    57: 'hurt vanguard attack 14,pursue vanguard tempo 8',  # 王雙
    58: 'fort guard hp 11,above line tempo 11',  # 王平
    62: 'fort guard tempo 9,pressed shield attack 9',  # 賈逵
    65: 'smart self focus 2,trap self scheme 21',  # 賈詡
    69: 'fort guard tempo 10,fort gunners attack 14,fort self ward 16',  # 郝昭
    70: 'siege army tempo 13,siege self evade 20',  # 樂進
    73: 'above ranged attack 12,fort deputy guard',  # 郭淮
    78: 'raid self scheme 15,early vanguard attack 9',  # 夏侯尚
    80: 'early horse attack 13,pursue horse tempo 9',  # 夏侯霸
    83: 'duel self evade 16,full vanguard attack 12',  # 華雄
    85: 'full bow attack 11,ally bow tempo 8',  # 關興
    87: 'few foot attack 11,above foot tempo 9',  # 關索
    90: 'river bow tempo 13,steady foot attack 8',  # 韓當
    93: 'weaker self evade 14,early horse attack 12',  # 顏良
    101: 'hurt deputy attack 13,pressed self ward 12',  # 紀靈
    103: 'late self guard,above bow attack 14',  # 嚴顏
    107: 'fort gunners tempo 11,above friends resolve 14',  # 吳懿
    109: 'siege vanguard attack 16,clash shield tempo 13',  # 高順
    116: 'field riders hp 11,early horse tempo 13',  # 公孫瓚
    119: 'crowd infantry tempo 9,siege vanguard attack 13',  # 皇甫嵩
    128: 'steady friends resolve 20,always reserves guard',  # 司馬師
    129: 'early friends focus 1,smart army attack 12',  # 司馬昭
    134: 'fort guard attack 11,few shield tempo 9',  # 朱桓
    136: 'siege ranged attack 12,full foot tempo 7',  # 朱儁
    137: 'fort guard attack 11,fort gunners tempo 12',  # 朱然
    140: 'fort gunners tempo 13,full army attack 24',  # 荀彧
    143: 'clash friends focus 1,raid self scheme 19',  # 荀攸
    144: 'late reserves attack 10,steady friends resolve 14',  # 蔣琬
    145: 'flank foot tempo 12,smart ranged attack 14',  # 鍾會
    147: 'river ranged attack 13,flank bow tempo 10',  # 蔣欽
    151: 'pursue horse tempo 14,field vanguard attack 8',  # 徐榮
    152: 'smart friends ward 18,early self prepare 1',  # 諸葛恪
    153: 'steady weak ward 22,ally friends resolve 15',  # 諸葛瑾
    155: 'few friends resolve 25,trap self scheme 16',  # 徐庶
    157: 'fort guard tempo 11,fort friends ward 18',  # 徐盛
    160: 'fort guard attack 12,fort self evade 18',  # 審配
    168: 'fort reserves guard,fort ranged tempo 10',  # 曹叡
    169: 'early horse tempo 12,range bow attack 9',  # 曹休
    171: 'always weak guard,hurt self guard,hurt horse tempo 10',  # 曹洪
    172: 'always horse hp 11,clash horse tempo 13',  # 曹純
    173: 'duel horse attack 15,rallied self evade 14',  # 曹彰
    175: 'full deputy guard,steady line tempo 10',  # 曹真
    177: 'above foot attack 14,field shield tempo 8',  # 臧霸
    179: 'late reserves guard,late near tempo 9',  # 沮授
    181: 'fort foot attack 11,few self ward 15',  # 孫桓
    193: 'above army tempo 12,early vanguard tempo 8',  # 張燕
    202: 'low friends ward 23,low friends resolve 16',  # 張昭
    203: 'fort gunners attack 13,above bow tempo 13',  # 張任
    206: 'low near tempo 9,low self focus 1',  # 張寶
    207: 'hurt foot tempo 12,duel self evade 10',  # 張苞
    214: 'rallied friends prepare 1,trap self scheme 19',  # 陳宮
    220: 'fort gunners attack 13,flank ranged tempo 8',  # 陳登
    221: 'full shield tempo 12,always deputy attack 9',  # 陳到
    222: 'early foot attack 11,river vanguard tempo 8',  # 陳武
    224: 'stronger self guard,smart friends resolve 22',  # 程昱
    226: 'river reserves guard,ally infantry tempo 8',  # 程普
    227: 'few vanguard tempo 14,pressed self evade 18',  # 丁奉
    228: 'few friends ward 24,few friends resolve 18',  # 田豐
    230: 'few riders tempo 11,field horse attack 12',  # 田豫
    231: 'above army tempo 13,flank foot attack 15',  # 鄧艾
    245: 'flank horse attack 13,pursue horse attack 9',  # 馬岱
    248: 'pursue foot tempo 12,river foot attack 9',  # 潘璋
    251: 'always weak evade 14,ally friends ward 13',  # 費禕
    257: 'hurt horse attack 16,weaker self guard',  # 文醜
    258: 'fort guard tempo 9,river shield attack 11',  # 文聘
    261: 'full self focus 1,plan self scheme 20',  # 法正
    262: 'fort guard attack 11,fort guard tempo 10',  # 滿寵
    274: 'field deputy guard,steady shield tempo 10',  # 李嚴
    275: 'hurt self focus 1,smart ranged tempo 9',  # 李儒
    277: 'crowd friends resolve 18,flank near tempo 9',  # 李典
    293: 'siege rock attack 16,always rock tempo 12',  # 劉曄
    306: 'ally infantry attack 11,river friends ward 20',  # 魯肅
    307: 'fort line tempo 10,late friends resolve 14',  # 黃權
    308: 'field infantry tempo 7,few weak ward 16',  # 張嶷
    313: 'fort guard attack 12,pressed self evade 17',  # 霍峻
    315: 'field horse attack 11,above riders tempo 8',  # 韓遂
    4000: 'field ranged tempo 13,trap self scheme 18,pressed self evade 14',  # 姜維
    4001: 'siege foot tempo 10,ally friends ward 16',  # 盧植
    4002: 'early foot tempo 7,ally foot attack 6',  # 鄒靖
    4003: 'hurt foot attack 9,clash self evade 7',  # 吳匡
    4005: 'few self evade 13,pressed weak ward 12',  # 祖茂
    4010: 'duel self evade 9,duel vanguard attack 8',  # 潘鳳
    4011: 'early horse tempo 8,duel horse attack 8',  # 方悅
    4012: 'siege foot attack 9,duel self ward 12',  # 武安國
    4014: 'few friends ward 15,early infantry tempo 8',  # 鮑信
    4015: 'field horse tempo 11,early riders attack 10',  # 馬騰
    4017: 'ally shield tempo 8,ally weak resolve 11',  # 張楊
    4018: 'raid self scheme 15,early horse tempo 10',  # 張繡
    4026: 'pressed foot tempo 11,siege shield attack 10',  # 李通
    4031: 'above foot attack 10,above self evade 9',  # 孫觀
    4039: 'ally friends ward 15,late friends focus 1',  # 張紘
    4040: 'sub self ward 14,clash weak evade 9',  # 宋謙
    4041: 'fort guard tempo 8,steady reserves attack 7',  # 孫邵
    4046: 'fort guard tempo 9,fort line attack 8',  # 鍾繇
    4047: 'pressed shield tempo 9,few friends resolve 12',  # 趙儼
    4049: 'few shield attack 8,low weak ward 12',  # 蔣義渠
    4056: 'above bow attack 12,river army tempo 9',  # 賀齊
    4059: 'field army tempo 8,plan self scheme 13',  # 陳泰
    4060: 'fort shield tempo 9,river ranged attack 8',  # 司馬望
    4061: 'siege foot tempo 9,flank vanguard tempo 8',  # 胡遵
    4062: 'fort guard tempo 11,fort gunners attack 12',  # 諸葛誕
    4064: 'fort bow tempo 10,early line attack 8',  # 王凌
    4069: 'river ranged tempo 10,river self evade 8',  # 張允
    4071: 'above ranged tempo 7,above friends ward 10',  # 王粲
    4073: 'field foot tempo 8,river vanguard attack 7',  # 劉磐
    4078: 'few foot tempo 10,field shield attack 9',  # 李恢
    4079: 'siege ranged tempo 9,smart friends resolve 14',  # 張松
    4080: 'fort guard attack 8,above shield tempo 7',  # 鄧方
    4082: 'fort guard tempo 7,late shield attack 9',  # 鄭度
    4085: 'smart self focus 1,smart friends ward 12',  # 秦宓
    4088: 'field shield tempo 7,late deputy attack 8',  # 趙累
    4090: 'fort guard attack 8,steady friends resolve 12',  # 潘濬
    4093: 'fort gunners tempo 8,early friends resolve 11',  # 溫恢
    4095: 'fort guard tempo 9,late infantry attack 8',  # 梁習
    4096: 'field riders tempo 8,ally weak evade 10',  # 張既
    4097: 'field vanguard attack 8,early horse attack 7',  # 韓德
    4099: 'duel self evade 15,hurt foot attack 14',  # 龐德
    4103: 'early foot tempo 9,full vanguard tempo 6',  # 馮習
    4104: 'hurt foot attack 9,low self ward 12',  # 張南
    4105: 'ally friends ward 10,river friends resolve 12',  # 宗預
    4106: 'above shield attack 8,ally shield tempo 7',  # 費耀
    4107: 'siege vanguard attack 10,early foot tempo 10',  # 王基
    4108: 'field horse tempo 8,steady friends ward 14',  # 朱據
    4112: 'fort guard attack 10,late self ward 18',  # 張特
    4113: 'river vanguard attack 9,flank foot tempo 7',  # 朱異
    4115: 'early foot attack 8,clash friends resolve 11',  # 陳表
    4117: 'above foot tempo 10,fort infantry attack 8',  # 句扶
    4118: 'fort friends ward 15,low friends resolve 16',  # 董允
}

HISTORY = {
    0: '取獨眼猛將負傷不退之意，受壓時領步卒反攻',  # 夏侯惇
    1: '典韋護主死戰，掩護負傷同袍',  # 典韋
    2: '狼顧善忍，受創固守以待伏機',  # 司馬懿
    3: '逍遙津少兵出擊，貴在搶先破陣',  # 張遼
    4: '魏武善用諸將，持久戰中以軍令穩眾',  # 曹操
    5: '赤壁用火，取樂奏調和步射與伏擊之意',  # 周瑜
    6: '夷陵破連營，待敵受牽再合攻',  # 陸遜
    7: '演義弓腰姬形象，整隊遠射制敵',  # 孫尚香
    8: '錦帆突襲，先搶營再擊側翼',  # 甘寧
    9: '江東猛虎先登，接戰掩護同袍',  # 孫堅
    10: '長坂救主，身陷重圍仍護傷將',  # 趙雲
    11: '威震華夏，以主將交鋒振作援兵',  # 關羽
    12: '長坂據水斷後，瀕危時獨當一面',  # 張飛
    13: '取八陣圖之意，守勢整陣以制奇變',  # 諸葛亮
    15: '演義連環計，借智護友並牽制一將',  # 貂蟬
    16: '飛將以騎射聞名，乘士氣領騎破圍',  # 呂布
    17: '虎癡宿衛，短兵相接時護隨行部將',  # 許褚
    18: '神速奔襲，弓騎搶佔野戰先機',  # 夏侯淵
    19: '長驅直入解樊城之圍，直搗敵壘',  # 徐晃
    20: '巧變應敵，移射側翼後乘隙進兵',  # 張郃
    21: '鐵壁守將，親臨城下督兵固守',  # 曹仁
    22: '建安才略，借使役之長調度副將',  # 曹丕
    23: '弓馬無雙，對陣時催騎爭鋒',  # 太史慈
    25: '演義苦肉計，負傷後引眾突進',  # 黃蓋
    26: '護主身受重創，以傷身掩護傷將',  # 周泰
    27: '突圍救主，催步卒接應劣勢友軍',  # 凌統
    28: '小霸王奮勇開道，先鋒疾進迫敵迎戰',  # 孫策
    30: '西涼騎將威震關中，穩住鬥志方能久戰',  # 馬超
    31: '演義百步穿楊，拉開距離連射',  # 黃忠
    32: '奇兵破陣，突擊敵軍側背',  # 魏延
    33: '隨關羽征戰，以盾隊解圍並安定傷將',  # 關平
    34: '獻策取蜀，率眾攻雒城，協同步射破敵',  # 龐統
    35: '西涼強兵恃眾壓陣，氣盛時催前軍',  # 董卓
    36: '河北雄主兵多將廣，聚將方能調動諸部',  # 袁紹
    37: '太平道聚眾，低潮時以信念穩軍',  # 張角
    38: '取洛神文學意象，安撫困頓傷將',  # 甄宓
    39: '借春風和絃的樂奏意象，應援集結友軍',  # 小喬
    40: '取月英機巧傳說，攻城用石、守城督射',  # 月英
    44: '于禁治軍嚴整，軍心安定則進退有序',  # 于禁
    57: '演義流星錘猛擊，傷戰中乘隙追敵',  # 王雙
    58: '鎮守險要，據高督盾兵列陣',  # 王平
    62: '臨危築壘，敵眾時以盾卒拒戰',  # 賈逵
    65: '算無遺策，察敵智短再設伏',  # 賈詡
    69: '陳倉死守，以守城遠射拒敵',  # 郝昭
    70: '樂進先登，冒矢石率眾攻壘',  # 樂進
    73: '西陲屏障，守城護將並據險遠擊',  # 郭淮
    78: '奇襲破營，趁敵未備先遣突擊',  # 夏侯尚
    80: '驍騎長驅，起手破敵再催騎追擊',  # 夏侯霸
    83: '演義關前猛將，率足額前鋒邀戰',  # 華雄
    85: '演義承父志出征，取遠矢助戰之意',  # 關興
    87: '花關索屬民間傳說，取少兵據險之意',  # 關索
    90: '江東宿將，弓手臨江、步卒穩陣',  # 韓當
    93: '河北驍將仗威迎戰，率騎搶攻',  # 顏良
    101: '演義淮南驍將，負傷仍督副將斷後',  # 紀靈
    103: '老將臨危不屈，依山張弓久守',  # 嚴顏
    107: '漢中宿衛，依險督射並安撫同袍',  # 吳懿
    109: '陷陣營破壘，突擊兵先入、盾兵接戰',  # 高順
    116: '白馬義從馳騁北地，騎陣先發',  # 公孫瓚
    119: '統軍平亂，聚步卒破敵營壘',  # 皇甫嵩
    128: '沉毅治軍，穩定前軍並護衛諸部',  # 司馬師
    129: '謀定後動，先助將再取智短之敵',  # 司馬昭
    134: '濡須以寡拒眾，城兵與盾卒相應',  # 朱桓
    136: '討逆攻堅，遠程壓陣掩護步卒攻城',  # 朱儁
    137: '江陵固守，督眾還擊以待援軍',  # 朱然
    140: '王佐守後方，以兵員充實支援前線',  # 荀彧
    143: '十二奇策，臨陣助將並以奇襲擾敵',  # 荀攸
    144: '留府長史持重，久戰仍能調度後軍',  # 蔣琬
    145: '機略制敵，步卒迂迴、遠兵擇弱',  # 鍾會
    147: '江上奇兵，乘側翼之隙合射',  # 蔣欽
    151: '追擊破敵，野戰出鋒再以騎兵追奔',  # 徐榮
    152: '機辯過人，先作布置以智助眾',  # 諸葛恪
    153: '和衷調解，穩軍護傷將',  # 諸葛瑾
    155: '演義破陣解圍，援少兵並以伏計反制',  # 徐庶
    157: '疑城以虛示實，掩護同守友軍',  # 徐盛
    160: '鄴城死守，親冒矢石督兵還擊',  # 審配
    168: '明斷守備，調動遠兵策應城防',  # 曹叡
    169: '千里駒馳援，兼取遠矢之長',  # 曹休
    171: '捨馬救主，負傷仍催騎接應',  # 曹洪
    172: '虎豹騎精銳，接敵後連續衝擊',  # 曹純
    173: '黃鬚兒勇於搏戰，率騎迎敵',  # 曹彰
    175: '統軍重在整肅前列，保全部將',  # 曹真
    177: '泰山雄兵據高，野外以盾步相應',  # 臧霸
    179: '持久之策，留力待後援齊進',  # 沮授
    181: '夷陵堅守，兵少時親率步卒拒戰',  # 孫桓
    193: '黑山飛燕輕捷，先發搶高地',  # 張燕
    202: '託孤重臣，軍心動搖時安定同僚',  # 張昭
    203: '演義蜀中伏將，據險列弓拒敵',  # 張任
    206: '演義地公將軍施術，危時鼓眾',  # 張寶
    207: '演義虎子承勇，受傷後驅步卒反擊',  # 張苞
    214: '奇謀待機，軍勢整備時助友先發',  # 陳宮
    220: '廣陵守略，牽制來敵再反擊',  # 陳登
    221: '白毦精兵重調練，盾列齊進保中軍',  # 陳到
    222: '江東先鋒，水戰調突擊兵前出',  # 陳武
    224: '臨危決斷，面對勇敵自守、智勝則穩眾',  # 程昱
    226: '江東元老，水上護將、陸上協同步卒',  # 程普
    227: '雪中奮擊，少兵冒險搶先接敵',  # 丁奉
    228: '直諫持重，兵少時戒躁防亂',  # 田豐
    230: '北疆統御，野戰以騎兵周旋強敵',  # 田豫
    231: '陰平奇兵越險，取道敵側突進',  # 鄧艾
    245: '演義伏擊追襲，騎兵由側翼截敵',  # 馬岱
    248: '水陸截擊，乘負傷之敵未退合圍',  # 潘璋
    251: '以調和見長，護持傷將與近友',  # 費禕
    257: '河北猛將逞勇，負傷率騎反撲',  # 文醜
    258: '江夏屏障，以盾兵控扼水陸',  # 文聘
    261: '奇謀制勝，整軍後尋隙用計',  # 法正
    262: '新城之守，以城兵密集還擊',  # 滿寵
    274: '鎮軍護運，野外備盾護副將',  # 李嚴
    275: '演義毒謀形象，借智差催遠兵進擊',  # 李儒
    277: '合肥協力破敵，合兵側擊而不亂',  # 李典
    293: '機變善用器械，以投石攻堅',  # 劉曄
    306: '聯軍之策，步卒相應、水域互援',  # 魯肅
    307: '持重守備，城前穩盾、後段安軍',  # 黃權
    308: '平南善撫眾，以步兵斷後掩護傷將',  # 張嶷
    313: '孤城不拔，少兵臨敵時督城兵反擊',  # 霍峻
    315: '涼州騎將，馳野爭高以應群騎',  # 韓遂
    4000: '承諸葛兵法，野外布伏並領遠兵退敵',  # 姜維
    4001: '盧門授業，取督軍攻壘與提攜後進之意',  # 盧植
    4002: '幽州募士，初集步卒與友軍並進',  # 鄒靖
    4003: '取宮門奮怒之意，短兵負傷而奮擊',  # 吳匡
    4005: '赤幘引敵，以身涉險掩護傷將',  # 祖茂
    4010: '演義開山大斧，臨陣迎敵率前鋒',  # 潘鳳
    4011: '演義河內迎鋒，催馬搶先交戰',  # 方悅
    4012: '演義北海重錘，以重兵器迎敵破壘',  # 武安國
    4014: '濟北援軍，急行接應勢弱友將',  # 鮑信
    4015: '西涼義騎，集眾馳突於野',  # 馬騰
    4017: '河內接濟，以盾兵支援弱旅',  # 張楊
    4018: '宛城突襲，趁敵未整催騎出營',  # 張繡
    4026: '破圍拔柵，率步盾開通援路',  # 李通
    4031: '泰山險徑，步卒據高設防',  # 孫觀
    4039: '江東遠略，聚友謀劃以利久戰',  # 張紘
    4040: '帳下護衛，隨軍近戰為傷將擋鋒',  # 宋謙
    4041: '江東相業，整飭守軍並督諸部',  # 孫邵
    4046: '關中鎮撫，整頓城防與盾列',  # 鍾繇
    4047: '樊城解危，催盾兵援進並安定諸將',  # 趙儼
    4049: '黎陽收兵，整隊接應失勢傷將',  # 蔣義渠
    4056: '平越精兵，山道據高、江上疾行',  # 賀齊
    4059: '料敵先機，預布奇兵而後進',  # 陳泰
    4060: '臨川列陣，盾列守隘、遠兵控水',  # 司馬望
    4061: '遼東破圍，攻壘時遣突擊兵繞側',  # 胡遵
    4062: '淮南堅壁，徵眾守城並督遠兵',  # 諸葛誕
    4064: '合淝援防，先遣盾兵再布城弓',  # 王凌
    4069: '演義荊襄水師，水域接敵遠射自保',  # 張允
    4071: '借登樓賦意象，登高遠望聲援友軍',  # 王粲
    4073: '長沙驍兵，野外步戰兼備水路突擊',  # 劉磐
    4078: '南中綏靖，敵眾時以盾步協力',  # 李恢
    4079: '演義西蜀圖籍，識途攻關安定軍心',  # 張松
    4080: '南疆戍守，據高列盾以護營壘',  # 鄧方
    4082: '堅壁清野之議，憑城待敵疲敝',  # 鄭度
    4085: '演義天論折辯，以智護友',  # 秦宓
    4088: '取督糧隨軍之意，盾卒護運接續後軍',  # 趙累
    4090: '武陵治軍，軍紀嚴明則眾心不亂',  # 潘濬
    4093: '預警江淮，及早整備守軍',  # 溫恢
    4095: '并州屯田，蓄糧持久以援步卒',  # 梁習
    4096: '雍涼安撫，聯絡騎隊接應弱旅',  # 張既
    4097: '演義西涼開路，催騎爭先',  # 韓德
    4099: '演義抬棺死戰，負傷仍率眾力戰',  # 龐德
    4103: '夷陵前督，兵勢正盛時先行開道',  # 馮習
    4104: '死戰不退，軍心低落仍率步卒反攻',  # 張南
    4105: '吳蜀通使，聯結江上友軍',  # 宗預
    4106: '祁山應援，接友軍後據高布盾',  # 費耀
    4107: '淮南疾進，搶先迫近敵營',  # 王基
    4108: '文武並用，馳騎野戰亦能扶助同袍',  # 朱據
    4112: '緩兵修城，以守待變',  # 張特
    4113: '水寨穿插，先遣銳兵再擊敵側',  # 朱異
    4115: '以身先士，親臨交鋒安定部眾',  # 陳表
    4117: '漢中勁卒，登高守險接應步軍',  # 句扶
    4118: '正色匡主，守備遇挫時出言安眾',  # 董允
}
