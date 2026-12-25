"""Deployment editor shared by the in-game F6 panel and launcher."""
from custom_generals import PROFILES as CUSTOM
from historical import OFFICERS,RECOMMENDED,recommended_side
from deployment import has_leader,SQUAD_CAPS
from deployment import (Plan,base,empty,load,store,side_title,free_rows,next_member,
                        soldier_total,soldiers,headcount,land,name,ROLES,SQUADS,TYPES,DIR,PRESETS,snapshot)
from war_game import MODES,mode_save,preference,panel_scope
from campaign import FIELD_SQUADS,regular_squad,HERE,read_record,unit_name,squad_type,EXTRA,DEPUTY_NAMES
from balance import deputy,STANDARD_HP,STANDARD_ATTACK
from deployment import saved_plans,body_pool,NATIVE_SLOTS,BODY_IDS,WALLS,OWN_LIMIT,last_space
from personality import SIGNATURES,LABELS,TIER,description
import adviser_ui
import player_options
import crowd_setting
from functools import lru_cache
from copy import deepcopy
from math import ceil
import time,json
DARK='#101f24';GOLD='#e7c686';TEXT='#faf3df';SOFT='#a3bab9';TEAL='#80d5bf';RED='#f78e73'
PANE='#20333a';LINE='#375057';SEL='#35534c'
WIDTH,HEIGHT=764,464
PLAYER_TARGETS={'normal':'原版鎖定','npc':'視同一般武將','ignore':'略過玩家'}
PLAYER_DAMAGE={True:'正常受傷',False:'免傷'}
# Presentation order only. Existing deployments use the original preset indices.
PICKER_ROWS=((0,13,5),(2,3,15),(1,12,4),(7,8,6,9))
PICKER_ORDER=tuple(k for section in PICKER_ROWS for k in section)
assert sorted(PICKER_ORDER)==list(FIELD_SQUADS)
# Sort the full ordinary library before paging. Ties retain native ID order.
ORDINARY_ORDER=tuple(sorted(range(41,326),key=lambda r:TIER.get(r,6)))
# The first free wall-walk square beside each Hulao gate, as in the siege test.
HULAO_POSTS=(('北牆',25,17),('南牆',25,32))
@lru_cache(None)
def ground(index):
    sc=base(index)
    runs=[]
    for z in range(1,96):
        start=None
        for x in range(1,97):
            if land(sc,x,z):
                if start is None:start=x
            elif start is not None:
                runs.append((start,x,z))
                start=None
    return runs

def short(s,n=7):return s if len(s)<=n else s[:n-1]+'…'

def army_totals(plan):
    """Count the edited squads once, before launch splits large formations."""
    totals=[[0,0,0] for _ in range(3)]
    for row in plan.rows[2:]:  # skip player placeholders
        team=row[1]
        if team not in (0,1,2) or not (row[12] in ROLES or squad_type(row)):continue
        counts=totals[team]
        counts[0]+=sum(role in ROLES for role in row[12::2])
        counts[1]+=soldier_total(row)
        counts[2]+=sum(role in DEPUTY_NAMES for role in row[12::2])
    # The player is selected later. Only count the actual additional retinue.
    for role,_,count in plan.player:
        totals[0][0]+=int(role in ROLES)
        totals[0][1]+=count
        totals[0][2]+=int(role in DEPUTY_NAMES)
    return tuple(map(tuple,totals))

class Editor:
    def __init__(self,host,index,exit_fn,launch=None):
        self.war_mode=preference(HERE,panel_scope(host))
        self.host=host
        self.exit=exit_fn
        self.launch=launch
        self.dialog=None
        self.note=''
        self.until=0
        self.confirm=None
        self.load_battle(index)
    def rotate_mode(self):
        mode=MODES[(MODES.index(self.war_mode)+1)%len(MODES)]
        try:mode_save(HERE,mode,panel_scope(self.host))
        except OSError:
            self.status('無法儲存對戰模式')
            return
        self.war_mode=mode
        self.status('下場模式 · '+mode+'   '+{'人機':'電腦指揮赤軍，F7 觀戰','雙人':'F6 青軍 / F7 赤軍，即時對戰','原軍令':'沿用原有軍令，停用新兵法'}[mode])
    def load_battle(self,index):
        self.index=index
        self.plan=Plan(index)
        self.saved=deepcopy(self.plan.doc)
        self.disk=read_record(index)[200:4808]
        # Read once per scenario, never on each repaint. The launcher's
        # active roster stays fixed even if the player restarts a battle.
        self.active_changes=None
        self.active_player=[]
        if not self.launch:
            try:
                changes=json.loads(snapshot(index).read_text('utf8'))['changes']
                if isinstance(changes,list):
                    self.active_player=next((v[2] for v in reversed(changes) if v[0]=='player'),[])
                    self.active_changes=changes
            except (OSError,ValueError,TypeError,KeyError,IndexError):pass
        self.side=0
        self.tab='士氣鬥志'
        self.chooser=''
        self.page=self.left_page=self.library=0
        self.kind=0
        self.qty=self.requested=SQUADS[0][3]
        self.custom_qty=False
        self._drag=None
        self.deputy=345
        self.group=0
        self.role=None
        self.point=None
        self.commander=self.listed()[0]
        self.undo=[]
        self.confirm=None
    @property
    def doc(self):return self.plan.doc
    @property
    def dirty(self):return self.doc!=self.saved
    @property
    def plan(self):return self._plan
    @plan.setter
    def plan(self,value):
        from advisers import assignments
        from player_company import playable_hosts
        plans=saved_plans(value)
        # Choosing one of these playable officers can replace the record
        # that loads the player's troops or another required attachment.
        avoid=playable_hosts(value)|{r for r,_,_ in value.player if 0<=r<41}
        self.player_avoid=[name(r) for r in sorted(avoid)]
        self._plan=value
        self.totals=army_totals(value)
        self.advisers=assignments(value.scene,value.rows)
        self.pool=body_pool(plans)
        self.body_space=sum(all(a not in p.occupied for p in plans.values()) for a in BODY_IDS)
        # What the launcher will stage. An officer with a body from another
        # script uses it here, so this can differ from the order alone.
        self.aliases=value.model_overflow(self.pool)
        self.extra_models=self.aliases.keys()&self.pool.keys()
    def appearance(self,role):
        if role in self.extra_models:return '擴充模型'
        return '開戰載入的本人模型' if role in self.aliases else '原生名額'
    def room(self):
        # Counted in the game at the last load of this script, if it was played.
        free=last_space(self.index)
        return '依本關空位' if free is None else f'上次尚餘 {free} 格'
    def marker(self,role):
        if role in CUSTOM:return ' 自'
        if role in OFFICERS:return ' 史'
        if role in self.extra_models:return ' ◆'
        return ' ◇' if role in self.aliases else ''
    @property
    def side_color(self):return TEAL if self.side==0 else RED
    def listed(self):
        return [i for i,r in enumerate(self.plan.rows) if r[1]==self.side and self.plan.selectable(i)]
    def status(self,text,seconds=4):
        self.note=text
        self.until=time.monotonic()+seconds
    def back(self):
        if self.dialog:
            self.dialog.close()
            return
        if self.chooser:
            self.chooser=''
        elif self.dirty:
            self.confirm=('放棄尚未儲存的變更並離開？',self.exit)
        else:self.exit()
    def save(self):
        store(self.index,self.doc)
        self.saved=deepcopy(self.doc)
        self.status('已儲存  ·  '+self.timing(),7)
    def save_label(self):
        if self.dirty:return '儲存 *'
        if self.launch:return '已儲存'
        if self.active_player!=self.plan.player:return '已存待重啟'
        if self.active_changes is not None:
            return '部署已載入' if self.active_changes==self.doc['changes'] else '已存待重啟'
        return '已儲存'
    def timing(self):
        warning=('主角請避開'+'、'.join(self.player_avoid)+'。') if self.player_avoid else ''
        if self.launch:return '按「啟動遊戲」後，請選擇相同劇本。'+warning
        if self.active_changes is not None:
            if self.active_changes!=self.doc['changes']:
                return '兵將與位置需退出遊戲，再用軍令啟動。'+warning
            return '部署已載入。士氣與鬥志下次開戰生效。'+warning
        if self.plan.player:return '請退出遊戲，再用軍令啟動以載入親兵。'+warning
        preview=self.plan
        if self.index in WALLS:
            preview=Plan(self.index,self.doc)
            preview.stage_walls()
            preview.models=self.aliases
        if self.disk!=preview.render()[200:4808] or self.plan.bindings or self.plan.counts:
            return '兵將與位置需退出遊戲，再用軍令啟動。士氣與鬥志下次開戰生效。'
        return '開戰時套用士氣與鬥志。選「劇本」可編輯其他戰役。'
    def start(self):
        if self.dirty:self.save()
        self.launch()
    def restore(self):
        self.remember()
        self.plan=Plan(self.index,empty())
        self.select_side(self.side)
        if self.tab=='玩家部隊':self.player_select(None)
        self.status('已回到原始部署，按「儲存」確認。')
    def remember(self):
        self.undo.append(deepcopy(self.doc))
        if len(self.undo)>100:self.undo.pop(0)
    def revert(self):
        selected=self.group
        self.plan=Plan(self.index,self.undo.pop())
        if self.tab=='玩家部隊':
            self.player_select(self.player_slot)
        if self.commander not in self.listed():self.select_side(self.side)
        else:
            self.pick(self.commander)
            if self.tab=='兵力兵種' and self.plan.rows[self.commander][12+2*selected]>=0:
                self.select_group(selected)
        self.point=None
        self.until=0
    def set_tab(self,key):
        if key==self.tab and not self.chooser and key in ('兵力兵種','獨立小隊','玩家部隊'):return
        if self.tab!=key and '起始位置' in (self.tab,key):self.point=None
        self.tab=key
        self.chooser=''
        self.group=0
        self._drag=None
        if key=='兵力兵種':self.select_group(0)
        if key=='玩家部隊':
            if self.side:self.select_side(0)
            self.player_settings=player_options.load()
            self.player_select(0)
        if key=='獨立小隊':
            self.qty=self.requested=SQUADS[self.kind][3]
            self.custom_qty=False
        self.until=0
        if key=='新增武將' and self.role in self.plan.occupied:self.role=None
    def select_side(self,side):
        self.side=side
        self.left_page=0
        self.pick(self.listed()[0])
        self.point=None
        if side and self.tab=='玩家部隊':self.set_tab('兵力兵種')
    def roster_side(self,side):
        self.select_side(side)
        if self.tab=='玩家部隊':self.set_tab('兵力兵種')
    def pick(self,idx):
        if self.tab=='起始位置':self.clear_point()
        self.commander=idx
        self.group=0
        self._drag=None
        if self.tab=='兵力兵種':self.select_group(0)
        self.left_page=self.listed().index(idx)//8
    def set_value(self,key,idx,val):
        self.remember()
        if key=='personal' and val is None:self.doc[key].pop(idx,None)
        else:self.doc[key][idx]=val
        self.until=0
    def change(self,cmd):
        new=self.plan.changed(cmd)
        if cmd[0] in ('detach','escort'):
            added,=new.created-self.plan.created
        self.remember()
        self.plan=new
        if cmd[0]=='move':
            _,i,x,z=cmd
            self.pick(i)
            self.status(f'{unit_name(i,new.rows[i])} 全隊起始位置已改為 {x}, {z}。按「儲存」保留。')
        if cmd[0]=='appearance':
            self.chooser=''
            self.status(f'{name(cmd[2])} 取得原生名額，{name(cmd[3])} 改用{self.appearance(cmd[3])}。儲存後重啟遊戲生效。',8)
        if cmd[0]=='escort':
            self.status(f'{unit_name(added,new.rows[added])} 已編入 {name(new.rows[cmd[1]][12])} 的隨軍隊，開戰後護衛主將。')
        if cmd[0]=='detach':
            self.pick(added)
            self.role=self.point=None
            x,z=new.rows[added][9:11]
            self.status(f'{unit_name(added,new.rows[added])}已分隊，位置 {x//10}, {z//10}。原兵種與人數保留。')
        if cmd[0] in ('general','independent','deputy'):
            self.pick(cmd[1])
            self.point=None
        if cmd[0]=='officer_lead':
            self.role=None
            self.set_tab('兵力兵種')
            self.select_group(cmd[3])
            self.status(name(cmd[2])+'已接掌第 '+str(cmd[3])+' 小隊。已保留編制，按「儲存」套用。')
        if cmd[0]=='deputy_lead':
            self.set_tab('兵力兵種')
            self.select_group(cmd[3])
            self.status(f'{DEPUTY_NAMES[cmd[2]]}已接掌第 {cmd[3]} 小隊。可在「兵力兵種」改編。')
        if cmd[0] in ('deputy','deputy_attach'):
            attached=cmd[0]=='deputy_attach'
            if attached:
                self.set_tab('兵力兵種')
                self.select_group((new.added[-1][1]-12)//2)
            where='編入'+name(new.rows[cmd[1]][12])+'麾下' if attached else '獨立成隊'
            self.status(DEPUTY_NAMES[cmd[2]]+'已'+where+'。可在「兵力兵種」更換隨行小隊。')
        if cmd[0]=='independent':
            self.status('已加入獨立'+SQUADS[cmd[2]][0]+'，再點空格可繼續放置。')
        if cmd[0]=='remove':
            if self.commander not in self.listed():self.select_side(self.side)
            else:self.pick(self.commander)
            self.role=self.point=None
            self.status('已刪除。可按「復原上步」撤銷，按「儲存」保留。')
        if cmd[0] in ('general','attach'):
            self.role=None
            self.set_tab('兵力兵種')
            if cmd[0]=='attach':self.select_group((new.added[-1][1]-12)//2)
            if cmd[2] in OFFICERS:
                self.status('已加入 '+name(cmd[2])+'。可改編兵力兵種，儲存後重啟遊戲生效。',7)
            elif cmd[2] in CUSTOM:
                self.status('已加入自創武將'+name(cmd[2])+'。可改編兵力兵種，按「儲存」保留部署。',7)
            elif cmd[2] in self.aliases:
                self.status(name(cmd[2])+'使用'+self.appearance(cmd[2])+'。儲存後退出遊戲，再用軍令啟動。',8)
            else:self.status('已加入'+name(cmd[2])+'，可繼續編輯編隊。')
        if cmd[0]=='squad':
            self.select_group((new.added[-1][1]-12)//2)
            self.status(f'已加入{SQUADS[cmd[2]][0]}小隊 {self.qty} 兵，按「儲存」保留。')
        if cmd[0]=='type':
            self.select_group(cmd[2])
            self.status(f'已改編所選小隊為 {self.qty} 兵。武將與其他小隊保留。')
        if cmd[0]=='disband':
            self.select_group(0)
            self.status('已遣散本隊士兵，保留主將和其他小隊。')
        if cmd[0] in ('type','squad','escort','independent','detach'):
            owner=added if cmd[0] in ('escort','detach') else cmd[1]
            followers=[k for k,v in new.linked.items() if v==owner]
            if followers:
                n=sum(soldier_total(new.field[k]) for k in followers)
                self.status(f'全隊 {soldier_total(new.rows[owner])} 兵，其中 {n} 兵隨行，占 {len(followers)} 個額外擴充位。按「儲存」保留。',6)
    def promote(self,j):
        i,role=self.commander,self.deputy
        r=self.plan.rows[i]
        label=name(r[12])
        count=headcount(r,j)-1
        text=f'{label}編制已滿。將第 {j} 小隊的 1 名士兵換成{DEPUTY_NAMES[role]}，保留 {count} 兵？'
        self.confirm=(text,lambda:self.change(['deputy_lead',i,role,j]))
    def delete(self):
        i,j=self.commander,self.group
        row=self.plan.rows[i]
        label=unit_name(i,row)
        if j:
            model=row[12+2*j]
            label+=' 的 '+(name(model)+'小隊' if model in ROLES else f'第 {j} 小隊')
        elif row[12] in ROLES or next_member(row)>14:label+=' 及所屬全部小隊'
        self.confirm=(f'刪除 {label}？',lambda:self.change(['remove',i,j]))
    def act(self,func):
        self.confirm=None
        try:func()
        except (ValueError,IndexError,TypeError,KeyError,OSError) as e:self.status('未完成  ·  '+str(e)[:44],6)
    def btn(self,x,y,w,h,label,fn,selected=False,accent=False,enabled=True,size=13):
        self.host.btn(x,y,w,h,label,lambda:self.act(fn),selected,accent,enabled,size)
    def select_battle(self,index):
        if self.index==index:self.chooser=''
        elif self.dirty:
            self.confirm=('切換劇本會放棄尚未儲存的變更。確定切換？',lambda:self.load_battle(index))
        else:self.load_battle(index)
    def draw_totals(self):
        h=self.host
        h.box(13,423,735,33,'#14272c',LINE)
        if 2 in self.advisers:
            for team,label,color in ((0,'青軍',TEAL),(1,'赤軍',RED),(2,'黃軍',GOLD)):
                x=135+245*team
                officers,men,deputies=self.totals[team]
                h.text(x,432,f'{label}　{officers} 將　{men:,} 兵　{deputies} 副將',12,color,True,'center')
                adviser_ui.legend(h,x-94,447,self.advisers[team],lambda i:name(self.plan.rows[i][12]),110)
            return
        for team,(x,label,color) in enumerate(((153,'我軍',TEAL),(608,'敵軍',RED))):
            officers,men,deputies=self.totals[team]
            h.text(x,432,f'{label}　武將 {officers}　士兵 {men:,}　副將 {deputies}',12,color,True,'center')
            adviser_ui.legend(h,x-90,447,self.advisers[team],lambda i:name(self.plan.rows[i][12]),113)
        # Story forces whose allegiance is still undecided have their own count.
        officers,men,deputies=self.totals[2]
        title=f'第三軍　{officers} 將　{men:,} 兵' if any(self.totals[2]) else '部署合計'
        h.text(381,432,title,12,GOLD,True,'center')
        h.text(381,447,'含增援 · 不含據點守軍',11,SOFT,False,'center')
    def draw(self):
        h=self.host
        h.handlers=[]
        h.cv.delete('all')
        h.box(0,0,WIDTH-1,HEIGHT-1,DARK,GOLD)
        self.draw_totals()
        h.text(16,23,'戰前編輯',19,GOLD,True)
        self.btn(112,8,246,30,'劇本  '+str(self.index)+' · '+side_title(self.plan.scene),
                 self.choose_scene,selected=self.chooser=='scene',size=13)
        if self.confirm:
            msg,fn=self.confirm
            h.handlers=[]
            h.box(92,128,580,154,PANE,LINE)
            h.text(382,174,msg,16,TEXT,True,'center')
            self.btn(213,213,158,37,'取消',lambda:None)
            self.btn(393,213,158,37,'確定',fn,accent=True)
            return
        if self.chooser:
            self.btn(652,8,96,30,'返回編輯',lambda:setattr(self,'chooser',''))
            if self.chooser=='scene':self.scenes()
            elif self.chooser=='appearance':self.appearances()
            elif self.chooser=='history':self.history()
            elif self.chooser=='player_options':self.player_options_panel()
            else:self.generals()
            return
        self.btn(369,8,78,30,'復原上步',self.revert,enabled=bool(self.undo))
        self.btn(453,8,72,30,'重設',lambda:setattr(self,'confirm',('將本劇本恢復到編輯前的部署？',self.restore)))
        self.btn(532,8,92,30,self.save_label(),self.save,accent=self.dirty,enabled=self.dirty)
        if self.launch:
            self.btn(630,8,82,30,'啟動遊戲',self.start,accent=True)
            self.btn(718,8,30,30,'×',self.back)
        else:self.btn(630,8,118,30,'返回軍令',self.back)
        self.btn(14,51,61,29,'我軍',lambda:self.roster_side(0),not self.side and self.tab!='玩家部隊')
        self.btn(80,51,61,29,'敵軍',lambda:self.roster_side(1),bool(self.side))
        for x,w,key in ((146,77,'玩家部隊'),(228,74,'士氣鬥志'),(307,81,'兵力兵種'),(393,101,'新增武將'),
                        (499,87,'獨立小隊'),(591,79,'新增副將'),(675,73,'起始位置')):
            self.btn(x,51,w,29,key,lambda v=key:self.set_tab(v),key==self.tab,size=14)
        if self.tab=='玩家部隊':self.player_troops()
        else:self.formation_tabs()
        self.footer()
    def formation_tabs(self):
        h=self.host
        h.box(13,89,166,289,'#14272c',LINE)
        roster=self.listed()
        start=8*self.left_page
        for k,i in enumerate(roster[start:start+8]):
            row=self.plan.rows[i]
            label=short(unit_name(i,row),8)+(self.marker(row[12]) or (' ＋' if i in self.plan.created and row[12] in ROLES else ' 伏' if row[6] else ''))
            if i in self.plan.escorts:label='隨 '+label
            self.btn(19,95+31*k,103,28,label,lambda v=i:self.pick(v),i==self.commander)
            h.text(171,109+31*k,str(soldier_total(row))+'兵',12,self.side_color,False,'e')
        self.pager('left_page',len(roster),8,20,345,152)
        if self.tab=='士氣鬥志':self.morale()
        elif self.tab=='兵力兵種':self.troops()
        else:self.place()
    def footer(self):
        h=self.host
        h.box(13,387,735,30,'#1a3034')
        if self.until>time.monotonic():msg=self.note
        elif self.tab=='玩家部隊':
            if self.dirty:msg='尚未儲存。儲存後請退出遊戲，再用軍令啟動。' if not self.launch else '尚未儲存。按「啟動遊戲」會先儲存部署。'
            elif self.launch:msg='按「啟動遊戲」載入。主角進入我軍據點可補兵，射擊台除外。'
            elif self.active_player!=self.plan.player:
                def summary(rows):return f'{sum(r!=-1 for r,_,_ in rows)} 將 {sum(n for _,_,n in rows)} 兵'
                msg=f'本次載入 {summary(self.active_player)}，已存 {summary(self.plan.player)}。請退出遊戲再用軍令啟動，重開戰役無效。'
            elif self.plan.player:msg='親兵已載入。進入我軍據點可補兵，射擊台除外。'
            else:msg='可多次新增小隊，為每隊選擇不同的副將和兵種。'
        elif self.tab=='兵力兵種' and self.count_preview:
            msg=('尚未儲存  ·  ' if self.dirty else '')+self.count_preview
        elif self.aliases.keys() & OFFICERS.keys() and self.tab in ('兵力兵種','新增武將'):
            n=len(self.aliases.keys() & OFFICERS.keys())
            m=len(self.aliases.keys() & CUSTOM.keys())
            msg=('尚未儲存  ·  ' if self.dirty else '')+f'三國志14 {n} 名'+(f'  ·  自創 {m} 名' if m else '')+'  ·  儲存後重啟套用外觀'
        elif self.aliases.keys() & CUSTOM.keys() and self.tab in ('兵力兵種','新增武將'):
            msg=('尚未儲存  ·  ' if self.dirty else '')+f'自創武將 {len(self.aliases.keys() & CUSTOM.keys())} 名　外觀依本關載入空間，儲存後重啟生效。'
        elif self.aliases and self.tab in ('兵力兵種','新增武將'):
            n=len(self.extra_models)
            msg=('尚未儲存  ·  ' if self.dirty else '')+f'◆ 擴充 {n} · ◇ 開戰載入 {len(self.aliases)-n} · 本人模型上限 {OWN_LIMIT} · '+self.room()
        elif self.dirty:msg='尚未儲存  ·  '+self.timing()
        else:msg=self.timing()
        col=GOLD if self.dirty else TEAL
        if len(msg)>31:
            h.text(22,395,msg[:33],11,col,True)
            h.text(22,409,short(msg[33:],33),11,col,True)
        else:h.text(22,402,msg,12,col,True)
        self.btn(402,389,106,26,'編輯武將',self.edit_officer,size=13,
                 enabled=self.tab!='玩家部隊' or self.player_role in ROLES)
        self.btn(514,389,113,26,'＋ 建立新武將',lambda:self.open_custom(new=True),accent=True,size=13)
        self.btn(633,389,111,26,'模式 · '+self.war_mode,self.rotate_mode,selected=True,size=12)
    def choose_scene(self):
        self.page=(self.index-200)//15
        self.chooser='scene'
    def pager(self,key,n,per,x,y,width):
        pages=max(1,ceil(n/per))
        now=min(getattr(self,key),pages-1)
        self.btn(x,y,37,27,'‹',lambda:setattr(self,key,now-1),enabled=now>0,size=17)
        roster=key=='left_page'
        self.host.text(x+width/2,y+(6 if roster else 13),f'{now+1} / {pages}',12,SOFT,True,'center')
        if roster:
            self.host.text(x+width/2,y+22,f'位{len(self.plan.vacant(self.side))} 隊{self.plan.remaining()}',11,SOFT,False,'center')
        self.btn(x+width-37,y,37,27,'›',lambda:setattr(self,key,now+1),enabled=now<pages-1,size=17)
    def scenes(self):
        self.host.text(16,65,'選擇劇本  ·  依我軍與敵軍主將區分同名戰役',14,SOFT)
        for k in range(15):
            idx=200+self.page*15+k
            sc=base(idx)
            label=str(idx)+'  '+side_title(sc)
            if (DIR/f'{idx}.json').is_file() and load(idx)!=empty():label+=' *'
            self.btn(15+k%3*246,88+k//3*54,240,47,label,lambda v=idx:self.select_battle(v),idx==self.index)
        self.pager('page',45,15,265,374,234)
    def morale(self):
        h=self.host
        h.box(195,89,553,289,'#15282d',LINE)
        for k,side in enumerate(('我軍','敵軍')):
            x=209+267*k
            h.text(x,113,side+'全軍',15,TEAL if not k else RED,True)
            self.stepper(x,136,'士氣','morale',k,300+100*k,1,1000,25)
            self.stepper(x,177,'鬥志','spirit',k,2,0,2,1)
        h.cv.create_line(209,223,733,223,fill=LINE)
        role=self.plan.rows[self.commander][12]
        if role in ROLES:
            h.text(209,248,name(role)+' 所屬部隊',15,self.side_color,True)
            self.stepper(476,234,'鬥志','personal',str(role),2,0,2,1)
        else:h.text(209,248,'獨立小隊沿用本方全軍鬥志',15,self.side_color,True)
        h.text(210,287,'個別鬥志優先。「原」取消指定，部隊將沿用全軍設定。',13,TEXT)
        h.text(210,314,'鬥志 2 為正常，0、1 為低落。開戰設定不會提高原有的低鬥志。',13,SOFT)
        h.text(210,344,'指定名將可有鬥志 3，其他最高 2。士氣每次調整 25。',13,SOFT)
    def stepper(self,x,y,label,key,idx,default,lo,hi,step):
        val=self.doc[key].get(idx) if key=='personal' else self.doc[key][idx]
        num=default if val is None else val
        self.host.text(x,y+15,label,13,TEXT)
        self.btn(x+40,y,38,30,'−',lambda:self.set_value(key,idx,max(lo,num-step)),enabled=num>lo,size=18)
        value=str(val) if val is not None else ('原 '+str(default) if key=='morale' else '沿用')
        self.btn(x+81,y,66,30,value,lambda:self.set_value(key,idx,num),val is not None)
        self.btn(x+150,y,38,30,'＋',lambda:self.set_value(key,idx,min(hi,num+step)),enabled=num<hi,size=15)
        self.btn(x+192,y,46,30,'原',lambda:self.set_value(key,idx,None),enabled=val is not None)
    def select_group(self,j):
        r=self.plan.rows[self.commander]
        self.group=j
        self.kind=regular_squad(PRESETS.get(r[13+2*j],0))
        self.qty=soldiers(r,j)
        # Scripted machines have no editable soldier count. Their picker
        # is only for adding new, soldier-only groups.
        if not self.qty and not has_leader(r[12+2*j]):self.qty=SQUADS[self.kind][3]
        self.requested=self.qty
        self.custom_qty=j in r.sizes
        self._drag=None
        self.until=0
    def choose_kind(self,k):
        # The native template size is a packing detail, not the player's
        # requested count. This includes exact template sizes and zero.
        self.kind=regular_squad(k)
        self._drag=None
        self.until=0
    def set_qty(self,n):
        self.qty=self.requested=n
        self.custom_qty=True
        self.until=0
    def apply_qty(self,cmd):
        officer=cmd[0]=='type' and has_leader(self.plan.rows[cmd[1]][12+2*cmd[2]])
        k=cmd[3] if cmd[0]=='type' else cmd[2]
        limit=self.plan.single_limit(cmd)
        if not int(not officer)<=self.qty<=limit:
            raise ValueError(f'此操作上限 {limit} 兵，無將小隊至少 1 兵')
        cap=SQUADS[k][3]
        if self.qty+int(officer)>cap:cmd=cmd+[{'soldiers':self.qty}]
        elif self.qty+int(officer)<cap:cmd=cmd+[self.qty]
        self.change(cmd)
    def begin_drag(self,x,left,right,lo,hi):
        self._drag=(left,right,lo,hi)
        self.drag(x)
    def drag(self,x,release=False):
        if self._drag is None:return
        left,right,lo,hi=self._drag
        if release:self._drag=None
        value=lo+round((hi-lo)*(max(left,min(x,right))-left)/(right-left))
        if value!=self.qty or value!=self.requested:
            self.set_qty(value)
            self.draw()
    def squad_picker(self,x,lo,limit,action):
        h=self.host
        # Clamp the preview only. Switching to a roomier type restores the
        # desired count until the player drags, steps or accepts a limit.
        ceiling=SQUAD_CAPS[self.kind]
        hi=ceiling if limit is None else limit
        active=hi>=lo and (hi>0 or self.tab=='玩家部隊')
        self.qty=min(hi,max(lo,self.requested)) if active else 0
        tight=hi<ceiling
        left,right=x+45,701
        if self._drag!=(left,right,lo,hi):self._drag=None
        h.text(x,103,'兵種與人數',14,GOLD,True)
        if limit is None:
            h.text(x+126,103,f'兵種上限 {hi}',12,SOFT,False,'center')
        elif active:
            self.btn(x+81,90,100,26,f'{action}上限 {hi}',lambda:self.set_qty(hi),size=12)
        else:
            h.text(x+130,103,'編制已滿',12,SOFT,False,'center')
        h.text(745,103,f'{self.qty} 兵' if active else '—',17,GOLD if tight else TEXT,True,'e')
        for j,section in enumerate(PICKER_ROWS):
            dx=(750-x)//len(section)
            for col,k in enumerate(section):
                self.btn(x+dx*col,120+28*j,dx-4,26,SQUADS[k][0],
                         lambda v=k:self.choose_kind(v),k==self.kind,size=12)
        self.btn(x,235,31,32,'−',lambda:self.set_qty(max(lo,self.qty-1)),enabled=active and self.qty>lo,size=19)
        self.btn(715,235,31,32,'＋',lambda:self.set_qty(min(hi,self.qty+1)),enabled=active and self.qty<hi,size=17)
        if not active:
            h.text((left+right)//2,251,'無可用編隊位置',12,SOFT,False,'center')
            return
        pos=left+round((right-left)*(self.qty-lo)/max(1,hi-lo))
        h.box(left,243,right-left,5,LINE)
        h.box(left,243,pos-left,5,TEAL)
        h.cv.create_oval(pos-6,239,pos+6,251,fill=GOLD,outline=DARK)
        h.text(left,260,str(lo),11,SOFT,False,'center')
        h.text(right,260,str(hi),11,SOFT,False,'center')
        note=f'空間受限 · 滿編 {ceiling}' if tight else '選位置後核算' if limit is None else '士兵數 · 不含將領'
        h.text((left+right)//2,260,note,11,GOLD if tight else SOFT,False,'center')
        if hi>lo:h.handlers.append((left-8,234,right+8,268,lambda a,b:self.begin_drag(a,left,right,lo,hi)))
    def player_select(self,j):
        rows=self.plan.player
        self.player_slot=min(j,len(rows)-1) if rows and j is not None else None
        role,kind,n=rows[self.player_slot] if self.player_slot is not None else (-1,0,SQUADS[0][3])
        self.kind=kind
        self.set_qty(n)
        self.player_lead(role)
    def player_lead(self,role):
        self.player_role=role
        self.chooser=''
        self._drag=None
        self.until=0
    def player_apply(self,remove=False):
        rows=self.plan.player.copy()
        j=self.player_slot
        if remove:
            if j is None:return
            rows.pop(j)
        else:
            row=[self.player_role,self.kind,self.qty]
            if j is None:
                j=len(rows)
                rows.append(row)
            else:rows[j]=row
        self.change(['player',0,rows])
        self.player_select(j)
        self.status('已更新玩家部隊。按「儲存」保留，'+('啟動遊戲後生效。' if self.launch else '請退出遊戲再用軍令啟動。'))
    def player_split(self):
        from player_company import split
        j=self.player_slot
        rows=split(self.plan,j)
        if rows is None:return
        self.change(['player',0,rows])
        self.player_select(j+1)
        self.status(f'已分成 {rows[j][2]} 兵及 {rows[j+1][2]} 兵。請為新隊選擇副將，再按「套用改編」。')
    def player_troops(self):
        from player_company import groups,split
        h=self.host
        rows=self.plan.player
        role,j=self.player_role,self.player_slot
        named=role in ROLES
        count=sum(n for _,_,n in rows)
        officers=sum(r!=-1 for r,_,_ in rows)
        h.box(13,89,230,289,'#14272c',LINE)
        h.text(23,106,'主角親兵',15,TEAL,True)
        h.text(233,106,f'{officers} 副將  ·  {count} 兵',13,TEXT,True,'e')
        for k,(r,preset,n) in enumerate(rows):
            lead=name(r) if r in ROLES else DEPUTY_NAMES.get(r,'士兵')
            typ=SQUADS[preset][0] if n else '無隨兵'
            self.btn(19,123+k*27,218,25,f'{lead}　{typ}　{n}兵',lambda i=k:self.player_select(i),k==j,size=12)
        if not rows:
            h.text(128,191,'尚未編入部隊',15,TEXT,True,'center')
            h.text(128,220,'先選副將或純士兵，再調整人數。',12,SOFT,False,'center')
            h.text(128,241,'按「加入玩家部隊」確認。',12,SOFT,False,'center')
        used=len(groups(rows))
        room=used<8 and self.plan.player_limit(-1,0)>0
        can_split=split(self.plan,j) is not None
        self.btn(19,343,118,29,'＋ 新增小隊' if room else '編隊空間已滿',
                 lambda:self.player_select(None),j is None,enabled=room)
        self.btn(142,343,95,29,'拆分小隊',self.player_split,accent=can_split and not room,enabled=can_split)
        h.box(251,89,195,289,'#15282d',LINE)
        h.text(262,106,'小隊領隊',14,GOLD,True)
        h.text(436,106,'新增' if j is None else f'第 {j+1} 隊',12,SOFT,False,'e')
        for k,(r,label) in enumerate(((-1,'純士兵'),*DEPUTY_NAMES.items())):
            self.btn(258+92*(k%2),123+30*(k//2),88,27,label,lambda v=r:self.player_lead(v),role==r,size=12)
        self.btn(258,220,180,32,(name(role)+'  ·  另選') if named else '選擇具名副將  ›',
                 lambda:setattr(self,'chooser','role'),selected=named,accent=not named)
        self.btn(258,258,89,28,'三國志14',self.open_history,size=12)
        self.btn(351,258,87,28,'自創武將',self.open_custom,size=12)
        if self.player_avoid:
            h.text(348,301,'開戰時請勿選為主角',13,GOLD,True,'center')
            names=self.player_avoid
            for line in range(3):
                if not names:break
                h.text(348,321+line*18,'、'.join(names[:4]),12,RED,True,'center')
                names=names[4:]
            if len(self.player_avoid)<=8:
                h.text(348,358,'以免親兵無法全數出場。',12,SOFT,False,'center')
        elif named:
            h.text(348,306,'統%d　勇%d　智%d　魅%d'%tuple(ROLES[role][2:]),12,TEAL,True,'center')
            h.text(348,332,'開戰選角時，請勿選擇',12,GOLD,False,'center')
            h.text(348,352,'已編入本隊的副將。',12,GOLD,False,'center')
        else:
            h.text(348,316,'可用具名武將擔任副將。',12,TEXT,False,'center')
            h.text(348,342,'副將可單獨出戰或帶兵。',12,SOFT,False,'center')
        limit=self.plan.player_limit(role,self.kind,j)
        lo=int(role==-1)
        self.squad_picker(458,lo,limit,'新增' if j is None else '改編')
        valid=lo<=self.qty<=limit
        changed=j is None or rows[j]!=[role,self.kind,self.qty]
        self.btn(458,279,165,34,'加入玩家部隊' if j is None else '套用改編',
                 self.player_apply,accent=True,enabled=valid and changed)
        self.btn(631,279,114,34,'移除小隊',lambda:setattr(self,'confirm',
                 (f'移除玩家第 {j+1} 小隊及其副將？',lambda:self.player_apply(True))),enabled=j is not None)
        if not valid:msg='本關編隊空間不足，請縮編或移除其他小隊。'
        elif changed:
            total=count+self.qty-(rows[j][2] if j is not None else 0)
            slots=used+len(groups([(role,self.kind,self.qty)]))
            if j is not None:slots-=len(groups([rows[j]]))
            msg=f'套用後共 {total} 兵　·　使用 {slots} / 8 格'
        else:
            escorts=sum(parent==0 for parent in self.plan.linked.values())
            if escorts<len(rows):detail=f'{len(rows)} 隊共用 {escorts} 個護衛編隊'
            elif can_split and not room:detail='可拆分後另選副將'
            else:detail=f'{escorts} 隊分別隨行' if escorts>1 else '自動隨行'
            msg=f'使用 {used} / 8 格　·　'+detail
        h.text(458,333,msg,12,TEAL if valid else GOLD,True)
        opt=self.player_settings
        self.btn(458,348,287,30,f'主角設定  ·  {PLAYER_TARGETS[opt.target]}  ·  {PLAYER_DAMAGE[opt.damage]}  ›',
                 self.open_player_options,size=13)
    def open_player_options(self):
        self.player_settings=player_options.load()
        self.screen_count=crowd_setting.selected(HERE)
        self.player_feedback=''
        self.chooser='player_options'
        self._drag=None
    def set_player_option(self,**values):
        # Only the clicked choice changes. Keep this independent of the
        # scenario's undo stack, reset, draft and save confirmation.
        options=player_options.load()._replace(**values)
        try:player_options.save(options)
        except OSError:
            self.player_feedback='未儲存。請檢查軍令資料夾的寫入權限。'
            return
        self.player_settings=options
        self.player_feedback='已儲存'
    def set_screen_count(self,count):
        try:crowd_setting.save(HERE,count)
        except OSError:
            self.player_feedback='未儲存。請檢查軍令資料夾的寫入權限。'
            return
        self.screen_count=count
        self.player_feedback='同屏上限已儲存，重新啟動遊戲後生效。'
    def player_options_panel(self):
        h=self.host
        opt=self.player_settings
        h.text(17,67,'主角設定',18,GOLD,True)
        h.text(120,67,'單人模式下，主角的體力、攻擊與防禦依所選武將的能力及個性計算。',14,SOFT)
        h.box(14,86,733,78,'#15282d',LINE)
        h.text(32,99,'敵軍選擇目標',15,TEAL,True)
        for j,(key,label) in enumerate(PLAYER_TARGETS.items()):
            self.btn(32+234*j,111,227,28,label,lambda k=key:self.set_player_option(target=k),
                     selected=key==opt.target,size=15)
        detail={'normal':'敵軍依照原版規則選擇目標，也可主動追擊玩家。',
                'npc':'敵軍選擇附近目標時，對玩家和其他武將採用相同的距離規則，不會優先鎖定或刻意避開玩家。',
                'ignore':'敵軍搜尋目標時略過玩家。波及玩家的攻擊仍依下方設定結算。'}
        h.text(32,152,detail[opt.target],13,TEXT)
        h.box(14,169,733,78,'#15282d',LINE)
        h.text(32,182,'主角受傷',15,TEAL,True)
        for j,(key,label) in enumerate(PLAYER_DAMAGE.items()):
            self.btn(32+351*j,194,344,28,label,lambda k=key:self.set_player_option(damage=k),
                     selected=key==opt.damage,size=15)
        h.text(32,235,'近戰、箭矢和範圍攻擊命中時正常扣血。' if opt.damage else '主角免受攻擊傷害。敵軍是否鎖定主角由上方設定決定。',13,TEXT)
        h.box(14,252,733,78,'#15282d',LINE)
        for x,field,title,labels in ((32,'speed','跑步與空中移動',('原版速度','加快移動')),
                                     (383,'jump','跳躍高度',('原版跳躍','提高跳躍'))):
            h.text(x,265,title,15,TEAL,True)
            for value,label in zip((False,True),labels):
                self.btn(x+175*value,277,169,28,label,
                         lambda k=field,v=value:self.set_player_option(**{k:v}),
                         selected=getattr(opt,field)==value,size=15)
        h.text(32,318,'戰鬥中按 F8 可暫停或恢復已啟用的移動與跳躍強化。',13,TEXT)
        h.box(14,335,733,45,'#15282d',LINE)
        h.text(32,357,'同屏人數上限',15,TEAL,True)
        for j,count in enumerate((150,300)):
            self.btn(145+j*89,343,82,29,str(count)+' 人',lambda n=count:self.set_screen_count(n),
                     selected=count==self.screen_count,size=14)
        h.text(336,357,'重啟遊戲後生效。300 人模式異常退出後回退至 150 人。',13,TEXT)
        saved=self.player_feedback
        h.text(17,395,'所有劇本共用。點選即儲存，下場戰鬥生效。',13,SOFT)
        if saved:h.text(746,395,saved,13,RED if saved.startswith('未') else TEAL,True,'e')
    def troops(self):
        h=self.host
        i=self.commander
        row=self.plan.rows[i]
        linked=[k for k,v in self.plan.escorts.items() if v==i]
        heading=f'{unit_name(i,row)} · {soldier_total(row)}兵'
        if linked:heading+=f' ＋ 隨軍 {len(linked)}隊'
        if i in self.plan.escorts:heading+=' · 護衛'+name(self.plan.rows[self.plan.escorts[i]][12])
        role=row[12+2*self.group]
        if role in OFFICERS:
            h.text(196,104,short(heading,11),13,self.side_color,True)
            self.btn(347,90,97,28,'三國志14資料',lambda r=role:self.open_history(r),size=12)
        elif role in CUSTOM:
            h.text(196,104,short(heading,16),13,self.side_color,True)
            self.btn(362,90,82,28,'自創資料',lambda r=role:self.open_custom(r),size=12)
        elif role in self.aliases:
            label='◆ '+name(role)+' 本人模型' if role in self.extra_models else '◇ '+name(role)+' 開戰載入'
            h.text(196,104,label,13,GOLD,True)
            holders=self.plan.appearance_holders()
            # His native slot went to an officer who had no body of his own.
            lent=role in holders
            self.btn(337,90,107,28,'他劇本共用' if lent else '換原生名額' if holders else '原生已占滿',
                     lambda:setattr(self,'chooser','appearance'),accent=True,enabled=bool(holders) and not lent,size=12)
        else:h.text(196,104,heading,13,self.side_color,True)
        h.box(195,122,249,256,'#15282d',LINE)
        for j,(role,kind) in enumerate(zip(row[12::2],row[13::2])):
            if role<0:continue
            label=name(role) if role in ROLES else DEPUTY_NAMES.get(role,'副將') if role<350 else '小隊 '+str(j) if j else '獨立隊'
            label+=self.marker(role)
            typ=TYPES[kind] if 0<=kind<len(TYPES) else '特殊'
            n=soldiers(row,j)
            self.btn(201,127+j*27,237,25,f'{label}    {typ}  {n}兵',
                     lambda v=j:self.select_group(v),j==self.group,size=12)
        editable=self.plan.can_reform(i,self.group) and -1 not in row[12:12+2*self.group:2]
        officer=has_leader(row[12+2*self.group])
        reform_cmd=['type',i,self.group,self.kind]
        add_cmd=['squad',i,self.kind]
        escort_cmd=['escort',i,self.kind]
        reform=self.plan.single_limit(reform_cmd) if editable else 0
        room=self.plan.single_limit(add_cmd) if next_member(row)<=(26 if i in EXTRA else 28) else 0
        free=self.plan.available_slots()
        escort=self.plan.single_limit(escort_cmd) if free and row[12] in ROLES and not row[6] else 0
        limit,action=(reform,'改編') if editable else (room,'新增') if room>=escort else (escort,'隨軍')
        self.squad_picker(458,0 if editable else 1,limit,action)
        current=soldier_total(row)
        hints=[]
        can_apply=editable and int(not officer)<=self.qty<=reform
        if self.plan.packed:hints.append(f'開戰合併節省 {self.plan.packed} 組')
        if editable and reform<SQUAD_CAPS[self.kind]:hints.append('編隊空間不足，未達滿編戰力')
        if editable and self.requested>reform:
            hints.append(f'原選 {self.requested} 兵，預覽 {self.qty} 兵')
        if can_apply:
            hints.append(f'改編後全隊 {current-soldiers(row,self.group)+self.qty} 兵')
        elif editable and not self.qty and not officer:hints.append('無將小隊至少 1 兵')
        if 0<self.qty<=room:hints.append(f'新增後全隊 {current+self.qty} 兵')
        if 0<self.qty<=escort:hints.append('隨軍隊另計')
        self.count_preview='  ·  '.join(hints) if self.plan.packed or self.custom_qty or limit<SQUAD_CAPS[self.kind] or self.requested>limit or self.kind!=regular_squad(PRESETS.get(row[13+2*self.group],0)) else ''
        label='改編所選小隊' if can_apply else '無將至少 1 兵' if not self.qty and not officer else '無法改編'
        self.btn(458,273,139,33,label if editable else '無法改編',
                 lambda:self.apply_qty(reform_cmd),enabled=can_apply)
        label=f'新增小隊 · 上限 {room} 兵' if room else '新增小隊 · 已滿'
        self.btn(606,273,139,33,label,lambda:self.apply_qty(add_cmd),accent=True,enabled=0<self.qty<=room,size=12)
        allowed=self.plan.can_remove(i,self.group)
        label='刪除所選小隊' if self.group or (squad_type(row) and next_member(row)==14) else '刪除整支部隊'
        self.btn(458,313,139,33,label if allowed else '劇情保留',self.delete,enabled=allowed)
        if not self.group and (row[12] in ROLES or row[12] in DEPUTY_NAMES):
            self.btn(606,313,139,33,'遣散本隊士兵',lambda:setattr(self,'confirm',
                     ('遣散'+unit_name(i,row)+'本隊士兵？主將及其他小隊會保留。',lambda:self.change(['disband',i]))),
                     enabled=row[13] in PRESETS)
        elif self.plan.can_detach(i,self.group):
            available=self.plan.available_slots()
            label=('部將' if row[12+2*self.group] in ROLES else '副將' if row[12+2*self.group] in DEPUTY_NAMES else '小隊')+'獨立成隊'
            self.btn(606,313,139,33,label if available else '擴充位置已滿',
                     lambda:self.change(['detach',i,self.group]),accent=True,enabled=bool(available))
        else:h.text(606,330,'選首列刪全隊' if row[12] in ROLES else '無武將 · 可單獨下令',12,SOFT)
        if row[12] in ROLES:
            label=f'新增隨軍隊 · 上限 {escort} 兵' if escort else '新增隨軍隊 · 已滿' if not row[6] else '劇情增援無法新增隨軍隊'
            self.btn(458,351,287,30,label,lambda:self.apply_qty(escort_cmd),enabled=0<self.qty<=escort)
    def appearances(self):
        role=self.plan.rows[self.commander][12+2*self.group]
        self.host.text(18,66,'為 '+name(role)+' 換取原生名額',17,GOLD,True)
        self.host.text(18,104,'選一名新增武將讓出名額。軍令會重新分配擴充模型，其餘改在開戰時載入本人模型。',14,TEXT)
        self.host.text(18,132,'只交換外觀名額，兵力、位置、能力和個性保持原樣。可按「復原上步」撤銷。',13,SOFT)
        for j,other in enumerate(self.plan.appearance_holders()):
            side=next(r[1] for r in self.plan.rows if other in r[12::2])
            title=('我軍  ' if side==0 else '敵軍  ')+name(other)+self.marker(other)
            self.btn(18+j%3*244,163+j//3*56,234,45,title,
                     lambda v=other:self.change(['appearance',self.commander,role,v]))
    def generals(self):
        h=self.host
        self.btn(369,8,138,30,'三國志14 武將',self.open_history,accent=True)
        self.btn(517,8,123,30,'自創武將',self.open_custom,accent=True)
        n=len(self.plan.occupied.intersection(range(41)))
        info=('一般武將  ·  依等級排列  ·  未分級武將列在最後' if self.library else
              f'無雙 {n} 人  ·  原生 {min(n,NATIVE_SLOTS)}/{NATIVE_SLOTS}  ·  本關擴充 {len(self.extra_models)}  ·  各關共用 {len(self.pool)}/{self.body_space}')
        h.text(16,66,info,13,SOFT)
        self.btn(501,50,115,30,'無雙武將',lambda:setattr(self,'library',0),self.library==0)
        self.btn(625,50,121,30,'一般武將',lambda:setattr(self,'library',1),self.library>0)
        roles=range(41) if not self.library else ORDINARY_ORDER[(self.library-1)*48:self.library*48]
        selected=self.player_role if self.tab=='玩家部隊' else self.role
        for j,role in enumerate(roles):
            prefix=(f'T{TIER[role]}  ' if self.library else '★ ') if role in TIER else ''
            self.btn(15+j%8*92,93+j//8*44,87,38,prefix+name(role),
                     lambda v=role:self.choose_role(v),role==selected,enabled=role not in self.plan.occupied)
        self.pager('library',1+ceil(len(ORDINARY_ORDER)/48),1,269,371,226)
    def history_ids(self):
        if self.hist_filter=='map':ids=self.hist_picks[:]
        else:
            ids=[r for r,d in OFFICERS.items() if self.hist_filter=='all' or (d['tier'] or 0)==self.hist_filter]
            ids.sort(key=lambda r:(OFFICERS[r]['tier'] or 6,r))
        if self.hist_sort>=0:ids.sort(key=lambda r:-ROLES[r][2+self.hist_sort])
        return ids
    def history_focus(self,role):
        self.hist_role=role
        self.hist_trait=0
    def history_filter(self,key,sort=-1,role=None):
        self.hist_filter,self.hist_sort=key,sort
        ids=self.history_ids()
        at=ids.index(role) if role in ids else 0
        self.hist_page=at//28
        self.history_focus(ids[at] if ids else None)
    def open_history(self,role=None):
        self.hist_picks=list(dict.fromkeys(r for r in RECOMMENDED.get(self.index,()) if r in OFFICERS))
        key='map' if self.hist_picks else 'all'
        if role in OFFICERS and role not in self.hist_picks:key=OFFICERS[role]['tier'] or 0
        self.history_filter(key,role=role)
        self.chooser='history'
    def history_select(self,role,side):
        if role in self.plan.occupied:raise ValueError('此武將已在劇本中')
        if side!=self.side:self.select_side(side)
        self.select_custom(role)
    def history_formation(self,i,j):
        if i==0:
            self.set_tab('玩家部隊')
            self.player_select(j)
            return
        self.select_side(self.plan.rows[i][1])
        self.pick(i)
        self.set_tab('兵力兵種')
        self.select_group(j)
    def history(self):
        h=self.host
        h.text(376,23,'三國志14 武將',16,GOLD,True)
        # Keep recommendations visible even when the officer is already on
        # the map. Use the working formation, including named subordinates.
        placed={r:(i,j) for i,row in enumerate(self.plan.rows)
                for j,r in enumerate(row[12::2]) if r in OFFICERS}
        placed.update({r:(0,j) for j,(r,_,_) in enumerate(self.plan.player) if r in OFFICERS})
        filters=(('map','本關推薦',13,82),('all','全部',99,57),
                 (2,'二級',160,43),(3,'三級',207,43),(4,'四級',254,43),
                 (5,'五級',301,43),(0,'一般',348,43))
        for key,title,x,w in filters:
            enabled=bool(self.hist_picks) if key=='map' else key=='all' or any((d['tier'] or 0)==key for d in OFFICERS.values())
            self.btn(x,49,w,30,title,lambda k=key:self.history_filter(k),self.hist_filter==key,enabled=enabled)
        ids=self.history_ids()
        h.text(16,99,f'{len(ids)} 名',13,SOFT,True)
        h.text(85,99,'排序',12,SOFT)
        for k,label in enumerate(('原序','統','勇','智','魅')):
            self.btn(121+55*k,86,50,26,label,lambda v=k-1:self.history_filter(self.hist_filter,v),self.hist_sort==k-1)
        start=28*self.hist_page
        page=ids[start:start+28]
        if self.hist_role not in page:self.history_focus(page[0] if page else None)
        for k,r in enumerate(page):
            x,y=13+(k%4)*95,120+(k//4)*36
            self.btn(x,y,92,31,OFFICERS[r]['name'],lambda v=r:self.history_focus(v),r==self.hist_role)
            if r in placed:
                side=self.plan.rows[placed[r][0]][1]
                h.text(x+11,y+15,'敵' if side else '我',11,RED if side else TEAL,True,'center')
            if level:=OFFICERS[r]['tier']:h.text(x+81,y+15,str(level),11,GOLD,True,'center')
        self.pager('hist_page',len(ids),28,13,381,175)
        h.text(389,395,'我 / 敵 已編入　數字為等級',12,SOFT,False,'e')
        h.box(404,49,344,363,'#15282d',LINE)
        r=self.hist_role
        if r is None:
            h.text(576,225,'此分類沒有武將',14,SOFT,False,'center')
            return
        d=OFFICERS[r]
        h.text(417,73,d['name'],19,GOLD,True)
        h.text(501,73,('第%d級'%d['tier']) if d['tier'] else '一般',13,TEXT,True)
        if r in placed:
            i,j=placed[r]
            row=self.plan.rows[i]
            side=row[1]
            status='我軍 · 玩家副將' if not i else ('敵軍' if side else '我軍')+(' · '+name(row[12])+'麾下' if j else ' · 主將')
            h.text(734,73,status,13,RED if side else TEAL,True,'e')
        else:
            side=recommended_side(self.index,r)
            suggestion='可編入雙方' if side is None else '建議 · '+name(self.plan.scene.rows[self.plan.scene.chiefs[side]][12])+'軍'
            h.text(734,73,suggestion,13,RED if side==1 else TEAL,True,'e')
        for k,(key,value) in enumerate(zip('統勇智魅',ROLES[r][2:])):
            x=417+81*k
            h.text(x,108,key,14,SOFT)
            h.text(x+25,108,str(value),16,TEXT,True)
        h.text(417,141,'特殊技',13,SOFT)
        h.text(473,141,d['skill'],14,TEAL,True)
        tags=LABELS.get(r,())
        if self.hist_trait>=len(tags):self.hist_trait=0
        h.text(632,141,'點個性看效果' if tags else '尚無個性',12,SOFT,False,'e')
        self.btn(644,127,91,28,'編輯武將',lambda:self.open_custom(r),size=13)
        for k,tag in enumerate(tags):
            self.btn(417+(k%3)*108,162+(k//3)*33,102,29,tag,
                     lambda v=k:setattr(self,'hist_trait',v),k==self.hist_trait,size=13)
        if tags:
            tag=tags[self.hist_trait]
            detail=description(tag,role=r)
            h.text(417,245,('專屬個性' if tag==d['signature'] else '個性')+'  ·  '+tag,13,GOLD,True)
            for k in range(0,len(detail),22):
                h.text(417,269+20*(k//22),detail[k:k+22],13,TEXT)
        if r in placed:
            h.text(417,338,'已編入玩家部隊。' if i==0 else '已編入本關。可在兵力兵種調整所屬小隊。',13,SOFT)
            self.btn(417,362,318,36,'查看編隊',lambda:self.history_formation(i,j),
                     accent=True,enabled=i==0 or self.plan.selectable(i))
        elif self.tab=='玩家部隊':
            h.text(417,338,'返回玩家部隊後可調整兵種與人數。',13,SOFT)
            self.btn(417,362,318,36,'選為玩家副將',lambda:self.choose_role(r),accent=True)
        else:
            h.text(417,338,'選陣營後，點地圖獨立放置或加入主將麾下。',13,SOFT)
            for side,label in enumerate(('我軍','敵軍')):
                self.btn(417+163*side,362,155,36,'選為'+label+'武將',
                         lambda v=side:self.history_select(r,v),accent=self.side==side)
    def edit_officer(self):
        if self.tab=='玩家部隊':
            if self.player_role in ROLES:self.open_custom(self.player_role)
            return
        role=self.role if self.tab=='新增武將' else None
        if role is None and self.commander is not None:
            row=self.plan.rows[self.commander]
            role=row[12+2*self.group] if self.tab=='兵力兵種' else row[12]
            if role not in ROLES:role=row[12]
        if role not in ROLES:
            role=next((self.plan.rows[i][12] for i in self.listed() if self.plan.rows[i][12] in ROLES),0)
        self.open_custom(role)
    def open_custom(self,role=None,*,new=False):
        if self.dialog:
            self.dialog.win.lift()
            return
        from create_panel import Creator
        selected=self.player_role if self.tab=='玩家部隊' else self.role
        if role is None and not new and selected in CUSTOM:role=selected
        self.dialog=Creator(self,role)
        if role is None and not new:self.dialog.category.set('自創武將')
        self.dialog.show()
    def select_custom(self,role):
        if self.tab=='玩家部隊':
            self.choose_role(role)
            return
        self.set_tab('新增武將')
        self.choose_role(role)
        self.status('已選 '+name(role)+'，請點地圖加入獨立武將，或加入選定主將麾下。',7)
    def choose_role(self,role):
        if self.tab=='玩家部隊':
            self.player_lead(role)
            return
        self.role=role
        self.chooser=''
        self.until=0
    def clear_point(self):
        self.point=None
        self.until=0
    def point_at(self,x,y):
        x,z=int((x-197)/3),int((y-89)/3)
        if self.tab=='起始位置':
            self.clear_point()
            i=self.plan.occupant(x,z)
            if i is not None:
                row=self.plan.rows[i]
                if self.plan.selectable(i):
                    self.side=row[1]
                    self.pick(i)
                else:self.status('玩家或劇情專用的位置不可移動。')
                return
            if not self.plan.can_move(self.commander):
                self.status('請先選擇開場已在場的主將或獨立隊。')
                return
        self.preview(x,z)
    def preview(self,x,z):
        try:self.plan.destination(x,z,moving=self.tab=='起始位置')
        except ValueError as e:
            self.status(str(e))
            return
        self.point=(x,z)
        self.until=0
    def position(self,side):
        h=self.host
        i=self.commander
        row=self.plan.rows[i]
        x,z=row[9]//10,row[10]//10
        h.text(501,104,side+'  ·  '+unit_name(i,row),15,self.side_color,True)
        h.text(745,104,f'{soldier_total(row)} 兵',13,TEXT,True,'e')
        h.box(500,123,246,59,PANE,LINE)
        for cx,label,pt in ((553,'目前位置',(x,z)),(693,'新位置',self.point)):
            h.text(cx,138,label,12,SOFT,False,'center')
            h.text(cx,163,('%d, %d'%pt) if pt else '—',17,GOLD if pt and cx==693 else TEXT,True,'center')
        h.text(623,154,'→',20,SOFT,False,'center')
        h.text(501,201,'點左側名單或地圖圓點選擇部隊。',13,TEXT)
        if not self.plan.can_move(i):
            if i in self.plan.escorts:
                parent=self.plan.escorts[i]
                h.text(501,233,'隨軍隊跟隨主將移動。',13,SOFT)
                self.btn(500,261,246,35,'選擇主將  ·  '+name(self.plan.rows[parent][12]),lambda:self.pick(parent))
            else:h.text(501,233,'劇情安排出場，無法調整起始位置。',13,GOLD)
            return
        h.text(501,225,'點空格選新位置，箭頭可微調一格。',13,TEXT)
        a,b=self.point or (x,z)
        for n,(label,dx,dz) in enumerate((('←',-1,0),('↑',0,-1),('↓',0,1),('→',1,0))):
            u,v=a+dx,b+dz
            origin=(u,v)==(x,z)
            valid=land(self.plan.scene,u,v) and self.plan.occupant(u,v) is None and not self.plan.reserved_post(u,v)
            self.btn(500+n*63,242,57,30,label,self.clear_point if origin else lambda q=(u,v):self.preview(*q),
                     enabled=origin or valid,size=17)
        if self.index in (201,202):
            for n,(label,u,v) in enumerate(HULAO_POSTS):
                self.btn(500+n*126,280,120,28,f'{label}  {u}, {v}',lambda q=(u,v):self.preview(*q),
                         selected=self.point==(u,v),enabled=self.plan.occupant(u,v) is None,size=12)
        else:h.text(501,295,'白圈為所選部隊，金色準星為新位置。',12,SOFT)
        count=list(self.plan.escorts.values()).count(i)
        h.text(501,325,f'隨軍 {count} 隊將一同移至附近空格。' if count else '保留將領、兵力、兵種與朝向。',12,SOFT)
        self.btn(500,341,92,36,'取消選點',self.clear_point,enabled=bool(self.point))
        self.btn(599,341,147,36,'移動全隊',lambda:self.change(['move',i,*self.point]),
                 enabled=bool(self.point),accent=True,size=14)
    def place(self):
        h=self.host
        h.box(196,88,290,290,'#11272b',LINE)
        for a,b,z in ground(self.index):h.box(197+3*a,89+3*z,3*(b-a),3,'#415a4e')
        for x,z in self.plan.scene.forts.values():h.box(195+x*3,87+z*3,6,6,DARK,GOLD)
        if self.tab=='起始位置':
            if self.index in (201,202):
                for _,x,z in HULAO_POSTS:h.box(197+3*x,89+3*z,3,3,GOLD)
            if self.point:
                row=self.plan.rows[self.commander]
                h.cv.create_line(197+.3*row[9],89+.3*row[10],198.5+3*self.point[0],90.5+3*self.point[1],
                                 fill=GOLD,dash=(3,3))
        # Keep the selection visible when several formations stand adjacent.
        visible={}
        for i in sorted(range(len(self.plan.rows)),key=lambda j:j==self.commander):
            row=self.plan.rows[i]
            if row[1]<0 or row[12]<0:continue
            x,z=197+.3*row[9],89+.3*row[10]
            visible[i]=(x,z)
            color=GOLD if i<2 else TEAL if not row[1] else RED
            radius=4 if i==self.commander else 2.5
            h.cv.create_oval(x-radius,z-radius,x+radius,z+radius,fill=color,outline=TEXT if i==self.commander else DARK)
        adviser_ui.badges(h.cv,self.advisers,visible,(197,89,484,376))
        if self.point:
            x,z=198.5+3*self.point[0],90.5+3*self.point[1]
            h.cv.create_oval(x-7,z-7,x+7,z+7,outline=GOLD,width=2)
            h.cv.create_line(x-10,z,x+10,z,fill=GOLD)
            h.cv.create_line(x,z-10,x,z+10,fill=GOLD)
        h.handlers.append((197,89,484,376,self.point_at))
        side='我軍' if not self.side else '敵軍'
        if self.tab=='起始位置':
            self.position(side)
            return
        free=self.plan.vacant(self.side)
        slots=len(self.plan.slots)
        used=slots-len(self.plan.available_slots())
        capacity=f'雙方共用擴充位 {used}/{slots} 已用'
        if not free and used<slots:capacity=f'擴充位 {used}/{slots} · 請到兵力兵種分隊'
        if self.tab=='新增副將':
            h.text(500,101,side+' · 獨立四項50，隸屬用主將統智魅',14,self.side_color,True)
            for k,(role,label) in enumerate(DEPUTY_NAMES.items()):
                base=deputy(role)
                self.btn(500,117+29*k,246,26,f'{label}   體力 {STANDARD_HP*base.hp:.0f}   攻擊 {STANDARD_ATTACK*base.attack:.0f}',
                         lambda r=role:setattr(self,'deputy',r),selected=self.deputy==role)
            h.text(501,275,('座標  %d, %d'%self.point) if self.point else '點地圖獨立放置，或選左側主將',13,SOFT)
            self.btn(500,290,246,35,'加入獨立副將' if free else '本劇本獨立位置已滿',
                     lambda:self.change(['deputy',free[0],self.deputy,self.side,*self.point]),
                     accent=True,enabled=bool(free and self.point))
            row=self.plan.rows[self.commander] if self.commander is not None else None
            named=row is not None and row[12] in ROLES
            # Extended formations are loaded through a host with eight member slots.
            room=named and next_member(row)<=(26 if self.commander in EXTRA else 28) and self.plan.remaining()>0
            replace=self.plan.deputy_slot(self.commander) if named and not room else None
            if replace:
                self.btn(500,333,246,35,f'編制已滿 · 改任第 {replace} 小隊副將',lambda:self.promote(replace))
                return
            label=('編入'+name(row[12])+'麾下' if room else '主將編隊或本關容量已滿') if named else '請先選左側武將'
            self.btn(500,333,246,35,label,lambda:self.change(['deputy_attach',self.commander,self.deputy]),enabled=room)
            return
        if self.tab=='獨立小隊':
            if self.plan.remaining()<=0:capacity=f'全場編隊位置已滿 · 上限 {self.plan.limit()} 組'
            cmd=['independent',free[0],self.kind,self.side,*self.point] if free and self.point else None
            room=self.plan.single_limit(cmd) if cmd else None if free else 0
            self.squad_picker(500,1,room,'新增')
            h.text(501,280,('座標  %d, %d'%self.point) if self.point else '在左側地圖選擇起始位置',13,SOFT)
            label=f'加入{side}獨立小隊 · {self.qty} 兵'
            if room==0:label='此處編隊空間不足' if free else '本關已無獨立編隊空間'
            self.btn(500,298,246,37,label,lambda:self.apply_qty(cmd),accent=True,
                     enabled=bool(cmd and 1<=self.qty<=room))
            h.text(501,357,capacity,12,SOFT)
            return
        h.text(501,105,side+'  ·  新增武將',14,self.side_color,True)
        self.btn(628,90,118,29,'三國志14 武將',self.open_history,accent=True)
        self.btn(500,124,134,36,(name(self.role)+'  ·  另選') if self.role is not None else '選擇武將  ›',
                 lambda:setattr(self,'chooser','role'),selected=self.role is not None)
        self.btn(640,124,106,36,'自創武將',self.open_custom,accent=True)
        if self.role is not None:
            h.text(502,178,'統%d   勇%d   智%d   魅%d'%tuple(ROLES[self.role][2:]),13,TEXT)
        h.text(502,202,('座標  %d, %d'%self.point) if self.point else '在左側地圖選擇起始位置',12,SOFT)
        ready=self.role is not None
        self.btn(500,219,246,36,'加入獨立武將' if free else '本劇本獨立位置已滿',
                 lambda:self.change(['general',free[0],self.role,self.side,*self.point]),accent=True,
                 enabled=bool(free and ready and self.point))
        row=self.plan.rows[self.commander]
        room=row[12] in ROLES and self.plan.remaining()>0 and next_member(row)<=(26 if self.commander in EXTRA else 28)
        if not room and self.role in OFFICERS:
            i,r=self.commander,self.role
            j=self.plan.deputy_slot(i) if not row[6] else None
            if j and row[13+2*j] not in PRESETS:j=None
            def lead():
                msg=f'由{name(r)}接掌{name(row[12])}第 {j} 小隊，替換一名普通士兵，保留 {headcount(row,j)-1} 兵？'
                self.confirm=(msg,lambda:self.change(['officer_lead',i,r,j]))
            self.btn(500,267,246,36,f'接掌第 {j} 小隊 · 替換一兵' if j else '請選有普通小隊的主將',lead,enabled=bool(j))
        else:
            self.btn(500,267,246,36,'加入'+name(row[12])+'麾下' if row[12] in ROLES else '請先選左側武將',lambda:self.change(['attach',self.commander,self.role]),
                     enabled=ready and room)
        if ready:
            label=('★ '+SIGNATURES[self.role]+'  ·  共 '+str(len(LABELS[self.role]))+' 項個性'
                   if self.role in SIGNATURES else '個性  ·  '+(LABELS[self.role] or ('無',))[0])
            if self.role in CUSTOM:
                e=CUSTOM[self.role]
                label=f"自創  ·  {e['skill']}  ·  {len(LABELS[self.role])} 項個性"
            elif self.role in OFFICERS:
                e=OFFICERS[self.role]
                label='三國志14  ·  '+e['skill']+'  ·  '+(e['signature'] or str(len(LABELS[self.role]))+' 項個性')
            h.text(501,323,label,12,GOLD)
        else:h.text(501,323,'擴充武將可設伏，無將小隊不可設伏。' if free and free[0] in EXTRA else '獨立武將可單獨下令，部將跟隨主將。',12,SOFT)
        h.text(501,345,capacity,12,SOFT)
        extra=self.role is not None and self.role<41 and len(self.plan.occupied.intersection(range(41)))>=NATIVE_SLOTS
        h.text(501,367,f'額滿後開戰時載入，本人模型至多 {OWN_LIMIT} 名。' if extra else '請避開本次玩家選用的角色。',12,GOLD)

def standalone():
    import tkinter as tk
    from tkinter import messagebox
    from battledata import user
    try:user.SetProcessDPIAware()
    except Exception:pass
    root=tk.Tk()
    root.title('SM5 軍令  ·  戰前編輯')
    root.configure(bg=DARK)
    root.resizable(False,False)
    class Host:
        def __init__(self):
            self.handlers=[]
            self.cv=tk.Canvas(root,width=WIDTH,height=HEIGHT,highlightthickness=0,bd=0,bg=DARK)
            self.cv.pack()
            self.cv.bind('<Button-1>',self.click)
            self.cv.bind('<B1-Motion>',lambda e:self.editor.drag(e.x))
            self.cv.bind('<ButtonRelease-1>',lambda e:self.editor.drag(e.x,True))
            self.cv.bind('<Motion>',self.hover)
            self.launch=False
            self.done=False
        def box(self,x,y,w,h,bg,outline=''):
            self.cv.create_rectangle(x,y,x+w,y+h,fill=bg,outline=outline)
        def text(self,x,y,s,size=14,col=TEXT,bold=False,anchor='w'):
            self.cv.create_text(x,y,text=s,font=('Microsoft YaHei UI',-size,'bold' if bold else 'normal'),fill=col,anchor=anchor)
        def btn(self,x,y,w,h,s,fn,active=False,accent=False,enabled=True,size=14):
            self.box(x,y,w,h,(GOLD if accent else SEL if active else PANE) if enabled else '#19272b',GOLD if active else LINE)
            self.text(x+w/2,y+h/2,s,size,(DARK if accent else GOLD if active else TEXT) if enabled else '#647879',active or accent,'center')
            if enabled:self.handlers.append((x,y,x+w,y+h,lambda a,b:fn()))
        def action(self,e):
            return next((fn for x,y,r,b,fn in reversed(self.handlers) if x<=e.x<=r and y<=e.y<=b),None)
        def hover(self,e):
            self.cv.config(cursor='hand2' if self.action(e) else 'arrow')
        def click(self,e):
            fn=self.action(e)
            if fn:fn(e.x,e.y)
            if not self.done:self.editor.draw()
        def close(self,start=False):
            self.done=True
            self.launch=start
            root.destroy()
    h=Host()
    h.editor=Editor(h,200,h.close,lambda:h.close(True))
    h.editor.draw()
    def back():
        h.editor.back()
        if not h.done:h.editor.draw()
    root.protocol('WM_DELETE_WINDOW',back)
    root.bind('<Escape>',lambda e:back())
    root.mainloop()
    return h.launch
