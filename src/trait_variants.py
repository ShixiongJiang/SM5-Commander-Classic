"""Squad recipients and trigger labels for battlefield events."""
# A type bonus is stored on the actual squad, not its parent. Mixed squads
# only apply it to models of the listed type and use normal battlefield caps.
TROOP_PULSES={
 'lance':('horse','attack','騎兵攻擊'),
 'fletch':('bow','attack','弓兵攻擊'),
 'sling':('rock','attack','投石兵攻擊'),
 'push':('shield','attack','盾兵攻擊'),
 'spear':('vanguard','attack','前鋒兵攻擊'),
 'steel':('foot','attack','步兵攻擊'),
 'salvo':('ranged','attack','遠程兵攻擊'),
 'train':('all','attack','士兵攻擊'),
 'march':('foot','tempo','步兵攻頻'),
 'rapid':('bow','tempo','弓兵攻頻'),
 'fling':('rock','tempo','投石兵攻頻'),
 'rush':('vanguard','tempo','前鋒兵攻頻'),
 'wheel':('horse','tempo','騎兵攻頻'),
 'bash':('shield','tempo','盾兵攻頻')}
SQUAD_WINDOWS=set(TROOP_PULSES)|{'weizhen','edge','wall','weaken','expose','canopy'}
NEW_OUTCOMES={k:v[2]+'+%d%%' for k,v in TROOP_PULSES.items()}
NEW_OUTCOMES.update({
 'edge':'普攻+%d%%','wall':'普防+%d%%','weaken':'普攻−%d%%','expose':'普防−%d%%',
 'canopy':'士兵受非灼燒特技減傷%d%%','scorch':'非灼燒特技對兵傷害+%d%%',
 'firewall':'駐守據點時火計減傷%d%%',
 'encircle':'下次埋伏波及範圍+0.%d格','dive':'下次奇襲波及範圍+0.%d格'})
NEW_TARGETS={
 'own':'本隊各部','near':'周圍友軍各部','fort':'同據點守軍','base':'本據點駐兵',
 'wings':'附近他隊','focusfoe':'當前敵部','hunters':'正攻擊自身的敵軍','front':'交戰友軍各部',
 'aidline':'交戰友將','patient':'半血以下友將',
 'enemyline':'附近交戰敵部','comrade':'合攻友將','senior':'本隊其他將副',
 'partner':'最近他隊主將','best':'附近智最高友將'}
NEW_CONDITIONS={'intact':'ready','spirited':'rallied','demoralized':'lowfoe','valor':'weaker',
                'prestige':'other','reckon':'fire'}
NEW_TRIGGERS={'intact':'兵力八成以上接戰','spirited':'鬥志足且兵力八成接戰','demoralized':'敵軍低鬥志',
              'valor':'以勇勝敵接戰','prestige':'以魅勝敵接戰','reckon':'迎擊火計武將',
              'mixed':'本隊步騎並戰','crossbow':'本隊步射並戰','revenge':'遭兩將同攻',
              'exposed':'敵將無兵護衛','pursued':'自身被敵將鎖定','duress2':'友將正受圍',
              'outwit':'敵智高於自身','repel':'敵軍轉攻他隊','fresh':'接手友軍對手',
              'guarding':'附近副將受攻',
              'overrun':'駐守據點敵眾我寡','standoff':'敵我兵力相當','brokenline':'敵隊折兵過半'}
