"""SM5 Commander for the Chinese PC release. Start this file with pythonw."""
from command_ai import *
from command_points import order_cost
from map_markers import Minimap,PauseMarkers,officers,projection,pause_open
from balance import ratings
import tkinter as tk
import sys,traceback,threading,queue,json
try:user.SetProcessDPIAware()
except Exception:pass
parent=function(user,'GetAncestor',P,P,w.UINT)
styleget=function(user,'GetWindowLongW',w.LONG,P,ct.c_int)
styleset=function(user,'SetWindowLongW',w.LONG,P,ct.c_int,w.LONG)
setpos=function(user,'SetWindowPos',w.BOOL,P,P,ct.c_int,ct.c_int,ct.c_int,ct.c_int,w.UINT)
screen_metric=function(user,'GetSystemMetrics',ct.c_int,ct.c_int)
hot=function(user,'RegisterHotKey',w.BOOL,P,ct.c_int,w.UINT,w.UINT)
unhot=function(user,'UnregisterHotKey',w.BOOL,P,ct.c_int)
peek=function(user,'PeekMessageW',w.BOOL,ct.POINTER(w.MSG),P,w.UINT,w.UINT,w.UINT)
key_state=function(user,'GetAsyncKeyState',ct.c_short,ct.c_int)
cursor_pos=function(user,'GetCursorPos',w.BOOL,ct.POINTER(w.POINT))
mutex=function(k,'CreateMutexW',P,P,w.BOOL,w.LPCWSTR)
request=HERE/'show.request'
lock=mutex(None,False,'Local\\SM5CommanderYellowTurbans_v3')
if ct.get_last_error()==183:
    if '--edit' in sys.argv:(HERE/'edit.request').touch()
    request.touch()
    sys.exit(0)
DARK='#101f24';GOLD='#e7c686';TEXT='#faf3df';SOFT='#a3bab9';TEAL='#80d5bf';RED='#f78e73'
PANE='#20333a';LINE='#375057';SEL='#35534c';PURPLE='#e5b7ff'
FLAME='#ff7951'
from personality import DATA,LABELS,description,SIGNATURES,TIER,tactic_lines,GOLD as GOLD_TRAITS
import retreat_speed as speed_rules
from campaign_traits import RULES as ARMY_RULES
from specialties import effects,exchange_cap
from confusion import surprise_chances
from map_markers import supply_points,draw_supply
from native_sight import seen_by
from order_banner import BattleBanner
from supply import PERIOD_SECONDS
from editor import Editor,WIDTH,HEIGHT
import war_panel as strategy
import stratagems as schemes
import adviser_ui
import troop_readout
import follow_view
import panel_radar
import wall_targets
import strategy_points as planning
from rockfall import ROCK_LIMIT,ROOT_LIMIT,AUTO_ROOT_CHANCE,AUTO_ROOT_LIMIT
import command_points as military
import factions

ARMY_LABELS=('青軍','赤軍','黃軍')
ARMY_COLOURS=(TEAL,RED,'#ffda55')
PANEL_KEYS=('F6','F7','F9')
PANEL_VKS=(0x75,0x76,0x78)  # F8 stays bound to player movement.

SCHEME_LABELS={kind:f'{kind}{cost}' for kind,cost in schemes.COSTS.items()}
SCHEME_PRICES='、'.join(SCHEME_LABELS[k] for k in schemes.KINDS)

def speed_note(role,*,retreat=False,elapsed=None,live=None):
    """Use the selected officer for previews and the field's rate during a march."""
    def bonus(rate):return f'{100*(rate-1):+.0f}%'
    rate=speed_rules.multiplier(role,retreat=retreat,assault=not retreat,elapsed=elapsed or 0)
    text='移速 '+bonus(live if live is not None else rate)
    if not retreat and elapsed is None:
        later=speed_rules.multiplier(role,assault=True,elapsed=speed_rules.LONG_DELAY)
        if later!=rate:text+=f'，{speed_rules.LONG_DELAY}秒後 '+bonus(later)
    return text

def support_text(game,owner):
    """Read the combat helper's count for this battle and this officer only."""
    if owner not in game.units:return ''
    try:
        state=json.loads((HERE/'combat.json').read_text('utf8'))
        if (not state.get('enabled') or state['pid']!=game.pid or state['scenario']!=game.scene.index
                or state['battle']!=game.roster-0x2b8):return ''
        role,friends,foes,_=state['nearby'][str(owner)]
        if role!=game.roles.get(owner):return ''
        return f'附近兵力  本方 {friends}  對方 {foes}'
    except (OSError,KeyError,TypeError,ValueError):return ''

class Menu:
    side=0
    mass_orders=('大撤退','總攻')
    mass_center=None
    attack_role=None
    attack_pointer=None
    feint_point=None
    roster_orders=('待機','解除隱藏','突擊準備','軍情','觀戰',*schemes.PREPARATIONS)
    unit_commands=('敵將','護衛',*schemes.KINDS)
    order_view='地圖'
    # Only sel is a command recipient. A deputy is identified by formation,
    # primary officer and actual role, never by visual row or formation slot alone.
    deputy=None
    radar=None
    # The camera follows one officer across all panels, independent of orders.
    follow=None
    panel_fields=('sel','deputy','kind','target','view','order_view','help','ally_page','target_page','trait_index','trait_page','mass_center','feint_point','attack_role','attack_pointer')
    @property
    def three_armies(self):
        return factions.three_way(getattr(getattr(self,'game',None),'scene',None))
    @property
    def panel_sides(self):
        return (0,1,2) if self.three_armies else (0,1)
    def army_label(self,side):
        return (ARMY_LABELS if self.three_armies else ('我軍','敵軍'))[side]
    def event_label(self,event):
        team=event.get('team',0)
        if self.three_armies:
            owner=event.get('owner')
            if event.get('outcome')=='識破':
                # A successful detection is announced by the defender.
                owner=next((i for i,r in self.game.roles.items() if r==event.get('reader')
                            and i in self.game.units),event.get('target'))
            side=event.get('command_side',factions.native_side(owner))
            if side in self.panel_sides:team=side
        return self.army_label(team)
    @property
    def troops(self):
        units=army(self.side)
        b=getattr(self,'game',None)
        linked=getattr(getattr(b,'scene',None),'linked',{})
        if not linked:return units
        # A large squad has one friendly command entry. Surviving soldiers
        # may still be ordered if the original command has left the battle.
        # The player's escorts are never eligible, even before marker 0 arrives.
        hidden=getattr(getattr(self,'ai',None),'hidden',{})
        return {i:label for i,label in units.items() if i not in linked or
                (linked[i]!=0 and linked[i] not in b.units and linked[i] not in hidden)}
    @property
    def opponents(self):
        units=factions.hostile_army(self.game,self.side)
        if getattr(self,'kind',None)=='敵將' and getattr(self.ai,'controls',None):
            # Keep faction colours, sight and direct strategy targets intact.
            return {**units,**{i:name for i,name in self.troops.items()
                              if strategy_orders.traitor(self.ai,self.side,i)}}
        return units
    @property
    def bases(self):return bases_for(self.game,self.side)
    @property
    def retreat_bases(self):
        sites=getattr(self.ai,'retreat_sites',None)
        return sites(self.side) if sites is not None else self.bases
    def retreat_block(self,j):
        state=self.ai.status
        if 'retreat_owners' in state:
            owners=state['retreat_owners']
            if owners is None:return '未確認'
            if owners.get(str(j),owners.get(j))!=self.side:return '易手中'
        elif 'base_recovery' in state and self.side!=2:
            report=state['base_recovery']
            row=report.get(str(j),report.get(j))
            if not row or row.get('side')!=self.side or row.get('counter',0)<=0:return '易手中'
        return '交戰中' if j in state.get('fighting_bases',()) else '未確認'
    def no_retreat_site(self):
        reasons={self.retreat_block(j) for j in self.bases}
        return '本方據點均在交戰' if reasons=={'交戰中'} else '暫無可撤往的據點'
    def check_retreat_target(self,choices=None):
        if self.target is None:return False
        if self.target in (self.retreat_bases if choices is None else choices):return True
        self.notify(f'據點{self.retreat_block(self.target)}，請重選撤退據點'
                    if self.target in self.bases else '只能撤往未交戰的本方據點')
        self.target=None
        return False
    def site_owners(self):
        return {j:side for side in self.panel_sides for j in factions.own_bases(self.game,side)}
    def site_choices(self):
        if not self.three_armies:return BASES
        if self.kind=='攻城':return factions.enemies_bases(self.game,self.side)
        if self.kind=='守城':return self.bases
        return BASES
    @property
    def assault_bases(self):
        return {j for j in FORTS if self.ai.assault_site(j,self.side)}
    def sync_view(self):
        # Throw away stale targets and callbacks when the controller changes.
        # The blue panel's draft and all in-flight CPU orders stay intact.
        watch=strategy.observer(self)
        if watch!=(getattr(self,'kind',None)=='觀戰'):
            self.handlers=[]
            self.choose('觀戰' if watch else '移動')
        elif watch or getattr(self,'kind',None)=='軍情':
            # A stale officer or base ID is never a coordinate in a status view.
            self.target=None
        return watch
    def switch_panel(self,side):
        if side not in self.panel_sides:return
        if side==self.side:
            self.toggle()
            return
        # Each side owns a separate draft. The shared game queue keeps running.
        self.handlers=[]
        if not hasattr(self,'panel_states'):self.panel_states={}
        g=self.game
        self.panel_states[self.side]=({k:getattr(self,k,0) for k in self.panel_fields},
                                      g.roles.get(self.sel),g.roles.get(self.target))
        self.side=side
        self.rejected_guard=None
        self.opened=True
        self.last_geometry=None
        self.tip_until=0
        self.help=False
        self.ally_page=self.target_page=0
        saved=self.panel_states.get(side)
        if saved:
            fields,role,target_role=saved
            i=fields['sel']
            if fields['kind'] in self.mass_orders or i is None or (i in self.troops and (i in g.units or i in self.ai.hidden) and g.roles.get(i)==role):
                for k,v in fields.items():setattr(self,k,v)
                if self.sync_view():return
                if self.kind in self.unit_commands and not self.ai.valid_goal((self.target,target_role,self.kind!='護衛'),side):
                    self.target=self.feint_point=None
                if self.kind=='護衛' and self.ai.guarding(self.target,side):self.settarget(self.target)
                if self.kind in ('撤退','大撤退'):self.check_retreat_target()
                if self.kind=='突擊' and self.target not in self.assault_bases:self.target=None
                if self.kind=='總攻':self.check_attack_target()
                return
        self.view=self.order_view='地圖'
        self.choose('移動')
        self.pick(None)
    def __init__(self):
        self.root=tk.Tk()
        self.root.withdraw()
        self.root.title('SM5 軍令 · 全戰役')
        self.root.overrideredirect(True)
        self.root.attributes('-topmost',True)
        self.root.configure(bg=DARK)
        self.cv=tk.Canvas(self.root,bg=DARK,highlightthickness=0,bd=0,cursor='arrow')
        self.cv.pack(fill='both',expand=True)
        self.root.update_idletasks()
        self.handle=parent(self.root.winfo_id(),2)
        self.minimap=Minimap(self.root)
        self.banner=None
        self.banner_error=None
        self.pause_markers=PauseMarkers()
        self.map_error=None
        self.setstyle()
        self.opened=True
        self.show_stamp=request.stat().st_mtime_ns if request.exists() else 0
        self.visible=False
        self.parked=None
        self.game=None
        self.ai=None
        self.editor=None
        self.want_editor='--edit' in sys.argv
        if self.want_editor:(HERE/'edit.request').unlink(missing_ok=True)
        self.last_script=200
        self.search=0.
        self.sel=None
        self.kind='移動'
        self.view='地圖'
        self.target=None
        self.help=False
        self.handlers=[]
        self.mpos=(-1,-1)
        self.status='正在連接 SM5'
        self.keys=False
        self.last_geometry=None
        self.tip=''
        self.tip_until=0
        self.exists_since=time.monotonic()
        self.hotkey_id=0x5305
        self.key_events=queue.SimpleQueue()
        self.want_keys=False
        self.exit_now=False
        threading.Thread(target=self.hotkey_thread,daemon=True).start()
        self.cv.bind('<Button-1>',self.click)
        self.cv.bind('<B1-Motion>',lambda e:self.editor.drag(e.x) if self.editor else self.mouse(e))
        self.cv.bind('<ButtonRelease-1>',lambda e:self.editor and self.editor.drag(e.x,True))
        self.cv.bind('<Button-3>',lambda e:self.toggle())
        self.cv.bind('<Motion>',self.mouse)
        self.cv.bind('<Leave>',lambda e:setattr(self,'mpos',(-1,-1)))
        self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.paint_due=0.
        self.tick_id=self.root.after(40,self.tick)
    def setstyle(self):
        # OBS ignores WS_EX_TOOLWINDOW. Keep NOACTIVATE so F6 never takes
        # keyboard focus or adds a taskbar button. Other overlays stay tools.
        styleset(self.handle,-20,(styleget(self.handle,-20)|0x08000000)&~0x80)
    def park_for_capture(self,rect):
        # A withdrawn Tk window disappears from the OBS picker. Keep the
        # canvas covered by the SM5 client instead. Never leave a floating
        # control over other apps, the desktop, or a minimized game.
        area=None
        if rect and not isiconic(self.game.win) and not self.editor:
            x,y,wid,hei=rect
            fw,fh=(522,424) if self.ai and self.opened else (176 if self.ai else 279,38)
            if fw<=wid and fh<=hei:
                area=(x+(wid-fw)//2,y+(hei-fh)//2,fw,fh)
        self.visible=False
        self.last_geometry=None
        if area is None:
            if self.root.winfo_ismapped():self.root.withdraw()
            self.parked=None
            return
        if self.parked==area:return
        x,y,fw,fh=area
        if not self.root.winfo_ismapped():
            # Map outside the desktop first so it can't flash over OBS.
            off=screen_metric(76)+screen_metric(78)+64
            self.root.geometry('%dx%d+%d+0'%(fw,fh,off))
            self.root.update_idletasks()
            self.setstyle()
            self.root.deiconify()
            self.root.update_idletasks()
        self.setstyle()
        if setpos(self.handle,1,x,y,fw,fh,0x50): # HWND_BOTTOM, NOACTIVATE | SHOWWINDOW
            self.parked=area
            self.draw()
        else:
            self.root.withdraw()
            self.parked=None
    def mouse(self,e):
        self.mpos=(e.x,e.y)
        self.cv.configure(cursor='hand2' if any(x<=e.x<=r and y<=e.y<=b for x,y,r,b,fn in self.handlers) else 'arrow')
    def click(self,e):
        for x,y,r,b,func in reversed(self.handlers):
            if x<=e.x<=r and y<=e.y<=b:
                try:func(e.x,e.y)
                except Exception as ex:
                    log(traceback.format_exc())
                    self.notify(str(ex)[:32])
                return
        if any(x<=e.x<=r and y<=e.y<=b for x,y,r,b in getattr(self,'disabled_buttons',())):return
        self.clear_selection()
    def clear_selection(self):
        # Clear only the current panel's draft. Already dispatched orders,
        # the other side's draft and the group retreat are independent.
        if (not self.ai or not self.opened or getattr(self,'editor',None) or self.help
                or self.kind in self.mass_orders or self.sel is None):return
        self.choose('移動')
        self.pick(None)
        self.handlers=[]
        self.tip_until=0
        self.paint_due=0.
    def outside_click(self,x,y):
        # Observe a fresh press in the game without capturing or replaying it.
        rect=self.last_geometry
        if not (rect and self.visible and self.opened and self.ai and self.sel is not None
                and not self.editor and not self.help and self.kind not in self.mass_orders):return
        left,top,width,height=rect
        if not (left<=x<left+width and top<=y<top+height):
            self.key_events.put((self.side,self.sel,self.kind,self.target))
    def notify(self,t):
        self.tip=t
        self.tip_until=time.monotonic()+3.8
    def end_follow(self,notice=''):
        active=self.follow
        if active is None:return True
        first=not active.closing
        try:active.close()
        except Exception:
            # Keep the owner so a temporary failed read cannot strand a focus.
            if first:
                log('Camera close '+traceback.format_exc())
                self.notify('正在重試還原鏡頭，請稍候')
            return False
        self.follow=None
        log(f'Camera released {active.session} {active.name}')
        self.paint_due=0.
        if notice:self.notify(notice)
        elif not first:self.notify('已還原鏡頭')
        return True
    def follow_error(self,ex):
        self.end_follow()
        if isinstance(ex,ValueError):
            log('Camera unavailable '+str(ex))
            self.notify(str(ex)[:26] or '暫時無法跟隨')
        else:
            log('Camera follow '+traceback.format_exc())
            self.notify('鏡頭暫時無法使用')
    def start_follow(self,key):
        # A click may arrive after the next field sample or a change of deputy.
        q=follow_view.selected(self)
        if q is None or follow_view.identity(q)!=key:
            self.notify('請重新選擇在場武將')
            return
        if not self.end_follow():return
        try:self.follow=follow_view.Follow(self,q)
        except Exception as ex:
            self.follow_error(ex)
            return
        self.notify('已選 '+self.follow.name+'　等候鏡頭切換')
        self.paint_due=0.
    def update_follow(self):
        if self.follow is None:return
        if self.follow.closing:
            self.end_follow()
            return
        try:
            if pause_open(self.game):return
            active=self.follow
            if not active.update(self):
                self.end_follow('武將已離場，停止跟隨')
                return
            state=(active.applied,active.reason)
            if state!=active.reported:
                text=active.status()
                log(f'Camera {self.game.session} frame={self.game.frame} {text}')
                self.notify(text+('　按「停止」返回' if active.applied else ''))
                active.reported=state
        except Exception as ex:self.follow_error(ex)
    def follow_buttons(self):
        q=follow_view.selected(self)
        key=follow_view.identity(q) if q else None
        start=lambda:self.start_follow(key)
        if self.follow is None:
            self.btn(202,41,62,24,'跟隨',start,enabled=q is not None,size=12)
        elif key is not None and key!=self.follow.key:
            self.btn(202,41,30,24,'改跟',start,size=12)
            self.btn(234,41,30,24,'停止',self.end_follow,active=True,size=12)
        else:self.btn(202,41,62,24,'停止',self.end_follow,active=True,size=12)
    def toggle(self):
        if self.editor:
            self.editor.back()
            return
        self.opened=not self.opened
        self.help=False
        self.last_geometry=None
        log('Menu expanded' if self.opened else 'Menu collapsed')
    def open_editor(self):
        if self.editor or self.ai and strategy.observer(self):return
        if self.ai and self.game.frame:
            self.notify('請在戰前編輯')
            return
        index=self.game.scene.index if self.ai else self.last_script
        self.editor=Editor(self,index,self.close_editor)
        if self.ai and self.side:self.editor.select_side(self.side)
        self.opened=True
        self.last_geometry=None
        log('Battle editor opened '+str(index))
    def close_editor(self):
        if getattr(self.editor,'dialog',None):self.editor.dialog.close(battle_started=True)
        self.last_script=self.editor.index
        self.editor=None
        self.last_geometry=None
        self.help=False
        self.opened=bool(self.ai)
    def hotkey_thread(self):
        # Register F9 only for an attached three-army battle.
        m=w.MSG()
        last=[0.]*len(PANEL_VKS)
        prev=[False]*len(PANEL_VKS)
        registered=set()
        active=False
        left=False
        retry=0
        while not self.exit_now:
            now=time.monotonic()
            sides=self.panel_sides if self.want_keys and self.ai and not self.editor else (0,1)
            if 2 in registered and 2 not in sides:
                unhot(None,self.hotkey_id+2)
                registered.remove(2)
                prev[2]=False
            if self.want_keys and now>=retry:
                for side in sides:
                    if side not in registered and hot(None,self.hotkey_id+side,0x4000,PANEL_VKS[side]):
                        registered.add(side)
                retry=now+1
            elif not self.want_keys:
                for side in registered:unhot(None,self.hotkey_id+side)
                registered.clear()
                retry=0
            self.keys=bool(registered)
            events=set()
            while peek(ct.byref(m),None,0x0312,0x0312,1):
                events.add(m.wParam-self.hotkey_id)
            if self.want_keys:
                down=self.visible and self.opened and not self.editor and bool(key_state(1)&0x8000)
                if active and down and not left and foreground()==getattr(self.game,'win',None):
                    pos=w.POINT()
                    if cursor_pos(ct.byref(pos)):self.outside_click(pos.x,pos.y)
                left=down
                for side in sides:
                    state=key_state(PANEL_VKS[side])
                    down=bool(state&0x8000)
                    pressed=active and not prev[side] and (down or state&1)
                    if (side in events or pressed) and now-last[side]>.24:
                        self.key_events.put(side)
                        last[side]=now
                    prev[side]=down
                active=True
            else:active=False
            time.sleep(.01 if self.want_keys else .06)
        for side in registered:unhot(None,self.hotkey_id+side)
    def hotkeys(self,on):
        self.want_keys=on
        while not self.key_events.empty():
            side=self.key_events.get()
            if not on:continue
            if isinstance(side,tuple):
                if side==(self.side,self.sel,self.kind,self.target):self.clear_selection()
                continue
            if side==2 and (self.editor or not self.ai or not self.three_armies):continue
            log(PANEL_KEYS[side]+' panel')
            if self.editor:self.toggle()
            elif self.ai:self.switch_panel(side)
            else:
                if side and strategy.current(self)==strategy.CPU:continue
                self.open_editor()
                if self.editor and side:self.editor.select_side(side)
    def close(self):
        self.end_follow()
        if self.ai:
            for i in list(self.ai.plans):self.ai.cancel_hide(i)
        if self.ai and self.pause_markers.owned:
            self.pause_markers.update(self.game,[])
        self.minimap.hide()
        self.hotkeys(False)
        self.exit_now=True
        self.root.destroy()
    def tick(self):
        self.tick_id=None
        try:self.update()
        except Exception as ex:
            self.end_follow()
            if self.banner:self.banner.hide()
            self.minimap.hide()
            log(traceback.format_exc())
            self.status='連接中斷　等待戰役'
            self.ai=None
            self.search=time.monotonic()+2
        if not self.exit_now:
            # Poll only outstanding commands at battle-frame cadence. Keep
            # full map repaints and idle checks independent of that cadence.
            busy=self.ai and (self.game.pending or self.ai.jobs or self.ai.assignments)
            delay=(16 if self.ai.frame else 40) if busy else 60 if self.ai and self.ai.plans else 120
            if self.ai and self.ai.frame and self.visible:delay=min(delay,32)
            if self.follow is not None:delay=min(delay,24)
            self.tick_id=self.root.after(delay,self.tick)
    def dispatch_now(self):
        # Use a single Tk timer. A second loop could submit an order twice.
        if self.tick_id is not None:self.root.after_cancel(self.tick_id)
        self.paint_due=0.
        self.tick_id=self.root.after(0,self.tick)
    def seen(self,i):
        return self.ai.visible(i,self.side)
    def show_orders(self,on,rect):
        # Order text is independent of the selected army and the minimap.
        feed=self.ai.order_feed if self.ai else None
        try:
            if (on and feed and feed.pending and self.game.frame
                    and not self.editor and not pause_open(self.game)):
                if not self.banner:self.banner=BattleBanner()
                self.banner.display(self.ai,self.side)
            elif self.banner:self.banner.hide()
            self.banner_error=None
        except Exception as ex:
            if str(ex)!=self.banner_error:log('Order announcement '+traceback.format_exc())
            self.banner_error=str(ex)
    def markers(self,on,rect):
        g=self.game
        fire=self.fire_event()
        if not self.ai:
            self.minimap.hide()
            return
        paused=pause_open(g)
        if paused:
            from pause_units import points
            self.pause_markers.update(g,points(g,self.ai,self.side))
        if not on or not g.frame or self.editor or paused:
            self.minimap.hide()
            return
        self.minimap.battle(rect,g,self.ai,self.side,fire['fire'] if fire else None)
    def update(self):
        now=time.monotonic()
        if self.game and not iswindow(self.game.win):
            self.minimap.hide()
            self.end_follow()
            self.game.release()
            self.game=None
            self.ai=None
            self.close()
            return
        if not self.game and now>=self.search:
            self.search=now+1
            try:self.game=Bridge()
            except RuntimeError:
                if now-self.exists_since>90:self.close()
                return
        if not self.game:return
        g=self.game
        if request.exists():
            stamp=request.stat().st_mtime_ns
            if stamp!=self.show_stamp:
                self.show_stamp=stamp
                if not self.ai:self.search=0
                self.opened=True
                self.help=False
                self.last_geometry=None
                self.want_editor=(HERE/'edit.request').is_file()
                (HERE/'edit.request').unlink(missing_ok=True)
                log('Launcher requested open')
        if self.ai:
            try:
                old_role=g.roles.get(self.sel)
                old_target=g.roles.get(self.target)
                old_frame=self.ai.frame
                old_token=self.ai.token
                self.ai.tick()
                if self.ai.frame<old_frame or (old_token and self.ai.token!=old_token):
                    self.end_follow()
                    self.ai.panel_request=None
                    self.panel_states={}
                    self.side=0
                    self.help=False
                    self.choose('移動')
                    self.pick(None)
                self.update_follow()
                self.sync_view()
                if self.kind=='突擊' and self.target is not None and self.target not in self.assault_bases:
                    self.target=None
                    self.notify('據點已易手，請重選敵方據點')
                if self.kind=='護衛' and self.target is not None and self.ai.guarding(self.target,self.side):
                    self.settarget(self.target)
                if self.kind in ('撤退','大撤退'):self.check_retreat_target()
                if self.sel is not None and (self.sel not in self.troops or
                        (self.sel not in self.ai.hidden and (self.sel not in g.units or g.roles.get(self.sel)!=old_role))):
                    if self.kind not in self.mass_orders:self.choose('移動')
                    self.pick(None)
                    self.handlers=[]
                    self.paint_due=0.
                if self.kind in self.unit_commands and self.target is not None:
                    if not self.ai.valid_goal((self.target,old_target,self.kind!='護衛'),self.side):
                        self.target=self.feint_point=None
                        self.notify('目標已離場或離開視野')
            except Offline as e:
                # A busy script queue is temporary. Dropping this controller
                # would discard active waypoints and sight timers.
                if self.ai.retryable():
                    if self.follow:
                        if self.follow.closing:self.end_follow()
                        else:
                            try:self.follow.wait_for_data()
                            except Exception as ex:self.follow_error(ex)
                    self.ai.news=str(e) or '等待戰場事件處理'
                else:
                    self.end_follow()
                    self.ai=None
                    self.status=str(e)
                    self.search=now+1
                    self.opened=False
        elif now>=self.search:
            self.end_follow()
            self.search=now+3
            self.status='等待戰役 · F6 重連'
            try:
                if g.locate_battle():
                    self.ai=Controller(g)
                    self.panel_states={}
                    self.side=0
                    self.help=False
                    self.last_script=g.scene.index
                    self.opened=not self.ai.start_collapsed
                    self.sel=self.deputy=None
                    self.trait_index=self.trait_page=0
                    self.ally_page=self.target_page=0
                    span=max([max(n%96,n//96)for n,v in enumerate(GRID) if 0<v<128]+[1])
                    self.scale=min(4.,232./(span+1))
                    self.target=None
                    self.kind='移動'
                    self.view=self.order_view='地圖'
                else:self.opened=False
            except Offline as e:self.status=str(e)
        if self.want_editor:
            self.want_editor=False
            self.open_editor()
        if self.editor and self.ai and g.frame>0:
            dialog=getattr(self.editor,'dialog',None)
            unsaved=self.editor.dirty or dialog and (dialog.changed() or dialog.current is None and dialog.person.get())
            self.close_editor()
            if unsaved:self.notify('戰鬥開始，未儲存編輯未套用')
        if getattr(self.editor,'dialog',None):
            # This regular Tk window accepts Chinese IME input. The overlay
            # normally refuses activation and hides when it loses focus.
            self.hotkeys(False)
            if self.banner:self.banner.hide()
            return
        # SM5 compacts the native marker pools on movement and casualties.
        # Keep sight masks fresh without redrawing the command panel each tick.
        if now<self.paint_due and not self.exit_now:
            if self.ai and g.frame and not self.editor and self.visible and not pause_open(g):
                self.minimap.fog.update(g,self.ai,self.side)
            return
        self.paint_due=now+.085
        rect=g.rect()
        on=rect and not isiconic(g.win) and foreground() in (g.win,self.handle)
        self.hotkeys(bool(on))
        self.show_orders(on,rect)
        try:
            self.markers(on,rect)
            self.map_error=None
        except Exception as ex:
            self.minimap.hide()
            if str(ex)!=self.map_error:log('Officer map '+traceback.format_exc())
            self.map_error=str(ex)
        if not on:
            self.park_for_capture(rect)
            return
        self.parked=None
        x,y,wid,hei=rect
        fw,fh=(522,424) if self.opened else (176,38)
        if not self.ai:fw,fh=(279,38)
        if self.editor:fw,fh=WIDTH,HEIGHT
        geom=(x+10,y+max(6,(hei-fh)//2) if self.editor or self.opened and self.ai else y+11,fw,fh)
        if self.last_geometry!=geom or not self.visible:
            x1,y1,fw,fh=geom
            self.root.geometry('%dx%d+%d+%d'%(fw,fh,max(0,x1),max(0,y1)))
            self.root.update_idletasks()
            self.setstyle()
            if not self.root.winfo_ismapped():self.root.deiconify()
            self.root.update_idletasks()
            self.setstyle()
            setpos(self.handle,-1,x1,y1,fw,fh,0x50)
            self.last_geometry=geom
            self.visible=True
        self.draw()
    def box(self,x,y,w,h,bg,outline=''):
        self.cv.create_rectangle(x,y,x+w,y+h,fill=bg,outline=outline,width=1)
    def text(self,x,y,s,size=14,col=TEXT,bold=False,anchor='w'):
        self.cv.create_text(x,y,text=s,font=('Microsoft YaHei UI',-size,'bold' if bold else 'normal'),fill=col,anchor=anchor)
    def btn(self,x,y,w,h,t,fn,active=False,accent=False,enabled=True,size=14,badge=None,vitals=None):
        hover=x<=self.mpos[0]<=x+w and y<=self.mpos[1]<=y+h
        self.box(x,y,w,h,(GOLD if accent else SEL if active else '#32454a' if hover and enabled else PANE) if enabled else '#19272b',GOLD if active else LINE)
        center=x+w/2
        if badge is not None:
            adviser_ui.symbol(self.cv,x+9,y+8,badge)
            # Keep short names aligned with the other rows. Reserve the icon
            # column on longer labels, such as a retreat or confusion timer.
            if len(t)*size>w-38:center+=8
            if len(t)*size>w-10:size-=1
        ink=(DARK if accent else GOLD if active else TEXT) if enabled else '#647879'
        if vitals is not None:
            troop_readout.paint(self,x,y,w,h,t,*vitals,badge,active,ink)
        else:self.text(center,y+h/2,t,size,ink,active or accent,'center')
        if enabled:self.handlers.append((x,y,x+w,y+h,lambda a,b:fn()))
        elif hasattr(self,'disabled_buttons'):self.disabled_buttons.append((x,y,x+w,y+h))
    def pick(self,i):
        if self.three_armies and i is not None and i not in self.troops:return
        self.deputy=None
        self.sel=i
        self.feint_point=None
        if getattr(self,'kind',None) not in self.mass_orders:self.target=None
        self.rejected_guard=None
        self.trait_index=self.trait_page=0
        if getattr(self,'kind',None) in ('突擊','突擊準備') and not self.ai.assault_ready(i):
            self.choose('突擊準備')
        if i in self.troops:
            slots=self.officer_order(self.troops,self.battle_roles(self.side))
            children=troop_readout.deputies(self,slots)
            self.ally_page=troop_readout.page_of(troop_readout.columns(slots,children),i)
            if getattr(self,'kind',None) in self.roster_orders and children:
                live=[j for j in slots if j in self.game.units or j in self.ai.hidden]
                self.target_page=troop_readout.page_of(troop_readout.columns(live,children,11),i)//2
        if getattr(self,'kind',None)=='隱藏' and not self.ai.can_ambush(i):self.choose('移動')
    def inspect(self,i):
        # Explicit target selection (especially 護衛) keeps its normal meaning.
        if i==self.sel:return self.clear_selection()
        if self.kind in ('移動','軍情') and not strategy.observer(self):
            self.choose('軍情')
        self.pick(i)
    def inspect_deputy(self,i,role):
        if i not in self.troops or (i not in self.game.units and i not in self.ai.hidden):return
        if not any(r==role for r,_ in troop_readout.deputies(self,(i,)).get(i,())):return
        # Keep a draft (including a feint destination) when switching siblings.
        # A different formation needs its own target. Preserve map/list mode.
        if self.sel!=i:
            old_view=self.view
            self.pick(i)
            self.view=old_view
        self.deputy=(i,self.game.roles.get(i),role)
        self.trait_index=self.trait_page=0
    def reviewed_member(self,children):
        if self.deputy is None:return
        i=self.sel
        if self.deputy[:2]==(i,self.game.roles.get(i)):
            for k,(role,hp) in enumerate(children.get(i,()),1):
                if role==self.deputy[2]:
                    self.trait_index=k
                    return role,hp
        # A fallen or transferred deputy must not select the next sibling.
        self.deputy=None
        self.trait_index=self.trait_page=0
    def select_order_unit(self,i):
        if i==self.sel and self.deputy is not None:
            self.deputy=None
            self.trait_index=self.trait_page=0
            return
        if i==self.sel:return self.clear_selection()
        if self.kind=='軍情':self.choose('移動')
        self.pick(i)
    def choose(self,k):
        if strategy.observer(self):k='觀戰'
        self.kind=k;self.target=None
        self.mass_center=None
        self.attack_role=self.attack_pointer=None
        self.feint_point=None
        self.rejected_guard=None
        self.trait_index=self.trait_page=0
        self.target_page=0
        # Changing a command resets its draft, never the chosen targeting view.
        current=getattr(self,'view',None)
        if current in ('地圖','列表'):self.order_view=current
        self.view=self.order_view
    def story_lock(self):
        # Selecting a named deputy changes the readout, never the issuing slot.
        check=getattr(self.ai,'story_block',None)
        return check(self.sel) if check and self.sel is not None else ''
    def assault_button(self):
        if strategy.observer(self) or self.sel in self.ai.stagger:return
        if reason:=self.story_lock():return self.notify(reason)
        if self.ai.assault_ready(self.sel):
            self.choose('突擊')
        elif self.sel in self.ai.preparations or self.ai.plans.get(self.sel)==['突擊準備',None]:
            self.choose('突擊準備')
            self.notify('準備期間全隊暫停回血，改下其他軍令可取消')
        else:
            reason=self.ai.prepare_block(self.sel)
            if reason:
                self.notify(reason)
                return
            self.choose('突擊準備')
            self.send()
    def walks(self):
        return wall_targets.walks(self.game.scene)
    def choose_map(self,v):
        if v=='列表' and self.view=='地圖' and self.kind in self.unit_commands and self.target is not None:
            slots,_=self.officer_targets()
            if self.target in slots:self.target_page=slots.index(self.target)//20
        if self.kind=='總攻':
            self.attack_pointer=None
            if v=='列表' and self.target is not None:
                slots=self.attack_items()
                if self.target in slots:self.target_page=slots.index(self.target)//20
        if v in ('地圖','列表'):self.order_view=v
        self.view=v
        self.trait_index=self.trait_page=0
    def scheme_targets(self):
        return self.ai.strategy_targets(self.side,self.sel) if self.sel is not None else ()
    def trap_row(self,i):
        # A fresh row belongs to the selected side and the same officer.
        # An army's preparations never double as enemy spotting data.
        if i is None or i not in self.game.units:return
        status=self.ai.status
        row=status.get('trap_preparations',{}).get(str(i))
        if (not row or strategy.observer(self) or (self.side and strategy.current(self)!=strategy.DUAL)
                or row.get('kind') not in schemes.PREPARATIONS
                or row.get('command_side',row.get('team'))!=self.side or row.get('role')!=self.game.roles.get(i)
                or not self.ai.token or status.get('token')!=self.ai.token
                or abs(self.ai.frame-status.get('frame',-FPS))>FPS):return
        if row.get('end') and row['end']<=self.ai.frame:return
        return row
    def trap_text(self,i,short=False):
        row=self.trap_row(i)
        if not row:return ''
        name=row['kind'][:2]
        wait=(row['ready']-self.ai.frame+FPS-1)//FPS
        if short:
            icon='火' if name=='火計' else '石'
            return icon+(str(wait) if wait>0 else '待發')
        return f'{name}準備 {wait}秒' if wait>0 else name+'就緒'
    def scheme_order(self):
        if self.kind in schemes.PREPARATIONS:return None
        # Keep an officer ID as the draft target. Only the dispatch payload
        # pairs that ID with a destination, and only for a false report.
        return (self.target,self.feint_point) if self.kind=='偽報' else self.target
    def scheme_block(self,preview=False):
        if self.kind in schemes.PREPARATIONS:
            return self.ai.strategy_block(self.sel,self.kind,None,self.side)
        if self.target is None:return f'選擇 {schemes.RANGE:g} 格內可見的敵將'
        if self.kind=='偽報' and self.feint_point is None:return '點選地圖，指定敵軍前往的位置'
        args=(self.sel,self.kind,self.scheme_order(),self.side)
        if not preview or self.kind=='離間':return self.ai.strategy_block(*args)
        # Route search can span the map. Share previews within a quarter
        # second, never the result used for a real order.
        now=time.monotonic()
        key=(self.ai.token,args,self.ai.strategy_points.available(self.side)>=schemes.COSTS[self.kind]*UNIT)
        cached=getattr(self,'scheme_cache',None)
        if not cached or cached[0]!=key or now>=cached[1]:
            self.scheme_cache=(key,now+.25,self.ai.strategy_block(*args))
        return self.scheme_cache[2]
    def scheme_preview(self,source,target):
        if self.kind in schemes.PREPARATIONS:
            return f'智 {ratings(source)[2]}　準備30秒，移動或交戰中斷且不退點'
        from adviser_tactics import adjusted,controller_zhi
        from adviser_relief import personal_tactic,personal_immunity
        a,b=ratings(source)[2],ratings(target)[2]
        if personal_immunity(LABELS.get(target,()),self.kind):
            return f'智{a}對{b}　對方免疫{self.kind}'
        chance,seconds=schemes.odds(a,b)
        # Use the selected target's actual army (F7 and F9 can be rivals).
        # Local immunity, aura and duration effects settle on contact.
        ours=controller_zhi(self.ai,self.side)
        theirs=controller_zhi(self.ai,self.ai.side(self.target))
        tags=LABELS.get(source,())
        chance=personal_tactic(tags,self.kind,chance)
        estimate=adjusted(chance,ours,theirs,guaranteed='伏龍' in tags)
        change=round(estimate-chance,2)
        staff=f'  軍師{change:+g}點' if change else ''
        return f'智{a}對{b}  成功約{round(estimate,2):g}%  {seconds:g}秒{staff}'
    def debuff(self,i):
        entry=self.ai.stagger[i]
        kind=entry[2] if len(entry)>2 else ''
        return kind if kind in schemes.KINDS or kind=='止步' else '混亂'
    def countdown(self,i):
        return f'{self.debuff(i)}{(self.ai.stagger[i][0]+FPS-1)//FPS}秒'
    def settarget(self,t):
        if self.kind in ('軍情','觀戰') or strategy.observer(self):return
        if self.kind in schemes.KINDS:
            self.feint_point=None
            if t not in self.scheme_targets():t=None
        if self.kind=='大撤退' and self.mass_center is None:return
        if self.kind=='總攻':
            if self.mass_center is None or t not in self.ai.mass_attack_targets(self.side):return
            self.attack_role=self.game.roles.get(t[1]) if t[0]=='敵將' else None
            self.attack_pointer=None
        self.rejected_guard=None
        if self.kind=='護衛' and self.ai.guarding(t,self.side):
            self.rejected_guard=t
            self.notify('目標正在護衛其他部隊，請另選友軍')
            t=None
        self.target=t
        if self.kind in ('撤退','大撤退'):self.check_retreat_target()
        self.trait_index=self.trait_page=0
    def selected_text(self):
        t=self.target
        if self.kind in ('觀戰','軍情'):
            return self.ai.states.get(self.sel,'自由行動')[:12] if self.sel is not None else '待命'
        if self.kind=='待機':return '原地待機'
        if self.kind in schemes.PREPARATIONS:return self.kind+'　原地設伏'
        if self.kind in schemes.KINDS:
            name=self.game.names.get(t,'選擇敵將')
            dest=' → %d,%d'%self.feint_point if self.feint_point is not None else ''
            return f'{self.kind}  {name}{dest}'
        if self.kind=='突擊準備':
            if self.ai.assault_ready(self.sel):return '點「突擊 就緒」選敵方據點'
            if self.sel in self.ai.preparations:return '原地準備，改令可取消'
            return '主將體力須高於60%'
        if self.kind=='突擊':
            if t is not None:return '突擊'+BASES[t]
            return '選一個敵方據點' if self.assault_bases else '暫無敵方據點'
        if self.kind=='撤退':
            if self.sel is None:return '暫無部隊'
            if not self.ai.can_retreat(self.sel):return '軍令傳達中'
            if not self.bases:return '目前無本方據點'
            if not self.retreat_choices:return self.no_retreat_site()
            return '選擇未交戰的本方據點' if t is None else '撤往'+BASES[t]
        if t is None:
            if self.kind=='隱藏':return '原地隱藏或選定伏點'
            if self.kind=='解除隱藏':return '取消隱藏，維持守點'
            return '請選擇目標'
        if self.kind in ('敵將','護衛'):return self.game.names[t]
        if self.kind in ('攻城','守城'):return BASES[t]
        if self.kind=='守點' and tuple(t) in self.walks():return '城牆上  '+str(t[0])+' , '+str(t[1])
        return '座標  '+str(t[0])+' , '+str(t[1])
    def guard_text(self,r):
        if not r:return ''
        now=self.ai.frame
        if r['guard_end']>now:
            return f"駐防 +{r['guard_pct']:.1f}%　餘 {(r['guard_end']-now)/FPS:.1f}秒"
        if r['guard_since'] is None:return '駐防暫停'
        high,seconds=r['limits']
        if r['guard']>=seconds*FPS:return f'駐防已滿 +{high}%　可守 {seconds}秒'
        elapsed=max(0,now-r['guard_since'])
        if elapsed<GUARD_WAIT:return f'駐防準備 {elapsed//FPS}/20秒　上限 +{high}% · {seconds}秒'
        return f"駐防 +{r['guard_pct']:.1f}/{high}%　已蓄 {r['guard']//FPS}/{seconds}秒"
    def send(self):
        if self.kind in ('觀戰','軍情') or strategy.observer(self):return
        # A story event may have started since the button was drawn. Group
        # orders instead check each participant in the controller's preview.
        if self.kind not in self.mass_orders and (reason:=self.story_lock()):
            return self.notify(reason)
        if self.three_armies:
            if self.kind not in self.mass_orders and self.sel not in self.troops:return
            if self.kind in ('守城','攻城') and self.target not in self.site_choices():return
            if self.kind=='敵將' and self.target not in self.opponents:return
            if self.kind=='護衛' and self.target not in self.troops:return
        if self.kind not in self.mass_orders and (self.sel is None or self.sel in self.ai.stagger):return
        if self.kind in ('撤退','大撤退') and not self.check_retreat_target():return
        if self.kind in self.mass_orders:
            if self.mass_center is None or not self.ai.mass_allowed(self.side):return
            if self.kind=='總攻':
                if not self.check_attack_target():return
                dispatch=self.ai.mass_attack
            else:
                dispatch=self.ai.mass_retreat
            try:
                dispatch(self.mass_center,self.ai.mass_radius(),self.side,self.target)
            except Offline as e:
                self.notify(str(e))
                return
            self.notify(self.ai.news)
            self.choose(self.kind)
        elif self.kind in schemes.ORDER_KINDS:
            reason=self.scheme_block()
            if reason:return self.notify(reason)
            try:self.ai.order(self.sel,self.kind,self.scheme_order(),self.side)
            except Offline as e:return self.notify(str(e))
            self.tip_until=0
            self.choose('移動' if self.kind in schemes.PREPARATIONS else self.kind)
        else:
            try:self.ai.order(self.sel,self.kind,self.target,self.side)
            except Offline as e:return self.notify(str(e))
            self.tip_until=0
            self.target=None
        if hasattr(self,'tick_id'):self.dispatch_now()
    def watch_status(self,post,ready,preparing,prep,required,member=None):
        """Use the same field sample as the controller, including actor HP."""
        i=self.sel
        pos=self.game.units.get(i)
        site=self.game.scene.base_at(pos[0]*1000,pos[1]*1000) if pos else None
        units=strategy.status(self).get('units',{})
        row=units.get(str(i),units.get(i,{})) if self.side else {}
        if (not pos or row.get('role')!=self.game.roles.get(i)
                or row.get('command_side',self.side)!=self.side):row={}
        hp,soldiers=troop_readout.read(self,i)
        spirit=post.get('spirit')
        activity=(self.countdown(i) if i in self.ai.stagger else '撤退準備' if self.ai.retreat_wait(i)
                  else '撤退中' if i in self.ai.retiring or i in self.ai.status.get('retreat_speed',{}).get('owners',())
                  else trap if (trap:=self.trap_text(i))
                  else '隱藏中' if i in self.ai.hidden
                  else '進攻中' if '進攻' in self.ai.states.get(i,'') and i not in self.ai.revealed
                  else '突擊就緒' if ready else f'準備 {prep}/{required}秒' if preparing
                  else '突擊中' if i in self.ai.assaults else '交戰中' if row.get('fight') or post.get('combat')
                  else '未交戰' if row or post else '等待戰報')
        def total(key):
            values=self.ai.status.get(key)
            if isinstance(values,(list,tuple)) and len(values)>self.side and values[self.side] is not None:
                return values[self.side]
            return '—'
        def stat(y,title,value):
            self.text(412,y,title,12,SOFT)
            self.text(502,y,str(value),13,TEXT,True,'e')
        self.box(403,69,107,157,PANE,LINE)
        label=self.game.names.get(i,'請選擇部隊')[:8]
        if member:
            label='副將 '+DATA[member[0]]['name']
            hp=member[1]
        self.text(456,86,label,13,GOLD,True,'center')
        self.text(456,109,activity,12,TEAL,True,'center')
        stat(135,'體力',troop_readout.percentage(hp))
        stat(158,'主將鬥志' if member else '鬥志','—' if spirit is None else spirit)
        self.text(456,183,BASES.get(site,'野外' if pos else '—')[:8],12,TEXT,False,'center')
        stat(207,'本隊兵','—' if soldiers is None else soldiers)
        self.box(403,232,107,104,PANE,LINE)
        label=ARMY_LABELS[self.side] if self.three_armies else ('赤軍' if self.side else '我軍')
        self.text(456,249,label+'全軍',12,ARMY_COLOURS[self.side],True,'center')
        stat(273,'士氣',total('command_morale' if self.three_armies else 'morale'))
        stat(296,'野戰兵',total('command_soldiers' if self.three_armies else 'field_soldiers'))
        stat(319,'據點',len(self.bases))
    def battle_roles(self,side):
        # A slot can be reused by another officer, or change allegiance.
        pair=getattr(self.ai,'advisers',{}).get(side,(None,None))
        roster=self.game.scene.roster
        # An unspawned adviser is still assigned. After a confirmed defeat
        # the bridge may expose his original role on an empty roster slot.
        state=getattr(self.ai,'status',{}) or {}
        report=(state.get('advisers') or {}).get(str(side),{})
        if (self.game.frame and report.get('defeated') and report.get('owner')==pair[1]
                and pair[1] in roster and report.get('role')==roster[pair[1]][12]):
            pair=pair[0],None
        return tuple(i if i in army(side) and i in roster and roster[i][1]==side
                     and self.game.roles.get(i)==roster[i][12] else None for i in pair)
    def enemy_roles(self):
        # Keep both slots even when one officer has fallen. Each pair's
        # even entry is its commander and its odd entry is its adviser.
        return tuple(i for side in factions.opponents_of(self.game,self.side)
                     for i in self.battle_roles(side))
    def officer_order(self,slots,pair):
        # Rank the actual officer, including custom roles using stand-in models.
        # Slot order breaks exact ties and keeps separate squads distinguishable.
        def rank(i):
            if i in pair:return (pair.index(i)%2,0,0,i)
            role=self.game.roles.get(i)
            if role in ROLES:return (2,TIER.get(role,6),-sum(ratings(role)),i)
            return (3 if role in range(345,350) else 4,0,0,i)
        return sorted(slots,key=rank)
    def officer_targets(self):
        if self.kind=='護衛':slots=self.troops
        elif self.kind=='敵將':slots=(i for i in self.opponents if self.seen(i))
        else:slots=self.scheme_targets()
        pair=self.battle_roles(self.side) if self.kind=='護衛' else self.enemy_roles()
        return self.officer_order(slots,pair),pair
    def adviser_header(self):
        pair=self.battle_roles(self.side)
        name=lambda i:self.game.names.get(i,'—')
        gap=44+11*min(4,len(name(pair[0])))
        adviser_ui.legend(self,19,29,pair,name,gap)
        pool=getattr(self.ai,'strategy_points',None)
        if pool is None:return
        side=self.side
        report=(self.ai.status.get('advisers') or {}).get(str(side),{})
        zhi=report.get('zhi') if report.get('owner')==pair[1] else None
        # Leave room for long custom names and for the pre-battle button.
        x=190
        if zhi and self.game.frame and sum(len(name(i)) for i in pair)<=6:
            self.text(199,29,f'智{zhi}',11,SOFT,False,'e')
            x=205
        rate=pool.rates[side]
        reason=pool.reasons[side]
        if not rate:state=reason[:4]
        elif pool.available(side)>=planning.CAP*UNIT:state='已滿'
        else:state=f'+{report.get("rate",rate/UNIT):.3f}/秒'
        if rate and self.game.frame:
            # Keep the actual recovery rate visible even during combat.
            count=len(report.get('others',()))
            note=f'{count}將助策' if reason=='待命' else reason[:4]
            self.text(330,10,note,11,SOFT if reason=='待命' else RED,False,'e')
        self.text(x,29,pool.label(side),11,adviser_ui.COLOURS[1],True)
        self.text(x+71,29,state,11,TEAL if rate else RED,True)
    def action_row(self,x,y,w,h,title,fn,active,enabled,*,price=None,scheme=False,tip=''):
        """Right rail. Keep the full row clickable, including its price."""
        hover=x<=self.mpos[0]<=x+w and y<=self.mpos[1]<=y+h
        tint=PURPLE if scheme else GOLD if price else TEAL
        fill=('#423650' if scheme else '#53472f' if price else SEL) if active else (
              '#344d53' if enabled and hover else '#292b39' if scheme else '#34342c' if price else PANE)
        outline=tint if active or hover and enabled else '#524861' if scheme else '#69593d' if price else LINE
        self.box(x,y,w,h,fill if enabled else '#1a2a30',outline if enabled else '#32444a')
        ink=(tint if active else TEXT) if enabled else '#8ca0a4'
        if active:self.box(x,y,2,h,tint)
        if price is None:
            self.text(x+w/2,y+h/2,title,12 if len(title)>=4 else 13,ink,active,'center')
        else:
            if scheme:
                self.text(x+9,y+h/2,title,13,ink,True)
                self.box(x+w-24,y+2,21,h-4,'#443653' if enabled else '#27343b')
                self.text(x+w-13,y+h/2,str(price),12,tint if enabled else '#92a1a9',True,'center')
            else:
                self.text(x+4,y+h/2,title,12,ink,True)
                self.text(x+w-4,y+h/2,str(price),11,tint,True,'e')
        if hover and tip:self.action_hint=tip
        if enabled:self.handlers.append((x,y,x+w,y+h,lambda a,b:fn()))
        else:self.disabled_buttons.append((x,y,x+w,y+h))

    def command_choices(self,post,ready,preparing,prep,required,available,locked,story=''):
        # Ten single-formation actions, one row for group orders, then
        # five full-width strategy buttons. Keep map/list selection intact.
        i=self.sel
        ai=self.ai
        role=self.game.roles.get(i)
        hide='解除隱藏' if ai.hiding(i) else '隱藏'
        retreat='改撤退點' if i in ai.retiring else '撤退' if available or story else '傳達中'
        active=post.get('surge_end',0)>ai.frame
        left=(post.get('surge_end',0)-ai.frame+FPS-1)//FPS
        charge=('突擊就緒' if ready else f'突{left}秒' if active else
                '突擊行軍' if i in ai.assaults else f'備{max(0,required-prep)}秒' if preparing else '突擊準備')
        charge_hint=('已就緒，選敵方據點，出發耗 0.5 軍令' if ready else f'突擊剩餘 {left} 秒' if active else
                     f'突擊準備 {prep}/{required} 秒' if preparing else
                     ai.prepare_block(i) or '準備耗 1 軍令，出發再耗 0.5') if i is not None else '請先選擇部隊'
        entries=(('移動','移動路標'),('待機','原地待機'),
                 ('敵將','進攻我軍' if self.side else '進攻敵將'),('攻城','攻佔據點'),
                 ('守點','防守地點'),('守城','防守據點'),
                 ('護衛','護衛同袍' if self.side else '護衛友軍'),(hide,hide),
                 ('突擊',charge),('撤退',retreat))
        for k,(kind,title) in enumerate(entries):
            allowed=i is not None and not locked
            selected=kind==self.kind or (kind=='突擊' and self.kind=='突擊準備')
            if kind=='突擊':
                allowed=(allowed and i in self.game.units and role in DATA and i not in ai.assaults
                         and (ready or preparing or not ai.points or ai.order_allowed(self.side,i)))
            elif kind=='護衛' and selected:
                candidate=self.target if self.target is not None else getattr(self,'rejected_guard',None)
                allowed=allowed and not ai.guarding(candidate,self.side)
            elif kind=='隱藏':allowed=allowed and ai.can_ambush(i) and i not in ai.revealed
            elif kind=='撤退':allowed=allowed and available
            fn=self.assault_button if kind=='突擊' else lambda z=kind:self.choose(z)
            hint=charge_hint if kind=='突擊' else ''
            if kind=='護衛':hint='距友軍2.65格內引敵，挑釁與長驅優先'
            if kind=='敵將' and '長驅' in LABELS.get(role,()):
                hint='長驅鎖定5格內可達敵隊，目標撤退時解除'
            self.action_row(403+55*(k%2),69+22*(k//2),52,20,title,fn,selected,allowed,
                            tip=story or hint)
        for k,key in enumerate(('總攻','大撤退')):
            hint='進攻敵軍或據點' if k==0 else '撤往未交戰的本方據點'
            self.action_row(403+55*k,182,52,23,key,lambda z=key:self.choose(z),
                            key==self.kind,True,price=MASS_COST,
                            tip=f'圈選部隊{hint}，共耗 {MASS_COST} 軍令')
        pool=ai.strategy_points
        points=pool.available(self.side) if pool else 0
        self.text(404,216,'計策',13,PURPLE,True)
        self.text(509,216,f'策略點 {max(0,points)//(UNIT//10)/10:.1f}',11,PURPLE,False,'e')
        can_cast=not locked and i in self.game.units and role in DATA and ai.strategy_allowed(self.side,i)
        for k,key in enumerate(schemes.ORDER_KINDS):
            price=schemes.COSTS[key]
            selected=key==self.kind
            enabled=(can_cast and points>=price*UNIT) or (not locked and selected)
            tip=''
            if self.mpos[0]>=403:
                if i is None:tip='請先選擇武將'
                elif locked:tip=story or '受制期間無法施計'
                elif points<price*UNIT:tip=f'{key}需要 {price} 策略點'
                elif key=='離間':tip='使敵軍反攻友軍，友軍也能迎擊該隊'
                elif key in schemes.PREPARATIONS:
                    tip=ai.status.get('trap_eligibility',{}).get(str(i),{}).get(key) or '原地準備 30 秒，受攻擊或離開即中斷'
            self.action_row(403,226+22*k+(2 if k>=3 else 0),107,20,key,
                    lambda z=key:self.choose('移動' if self.kind==z else z),
                    selected,enabled,price=price,scheme=True,tip=tip)

    def army_tabs(self):
        if not self.three_armies:
            self.btn(390,7,84,28,'我軍  F6' if self.side else '敵軍  F7',lambda:self.switch_panel(1-self.side),size=13)
            return
        # Three direct switches share the same space as the dual-army switch.
        for side in self.panel_sides:
            x=389+30*side
            colour=ARMY_COLOURS[side]
            active=side==self.side
            hover=x<=self.mpos[0]<=x+26 and 7<=self.mpos[1]<=35
            self.box(x,7,26,28,colour if active else '#32454a' if hover else PANE,colour)
            self.text(x+13,21,PANEL_KEYS[side],12,DARK if active else colour,True,'center')
            self.handlers.append((x,7,x+26,35,lambda a,b,s=side:self.switch_panel(s)))
    def draw(self):
        c=self.cv
        self.disabled_buttons=[]
        watch=bool(self.ai and self.sync_view())
        funds=getattr(self.ai,'points',None)
        fee=order_cost(getattr(self,'kind',None))
        affordable=not funds or (funds.can(self.side,cost=fee) if watch else self.ai.order_allowed(self.side,None if self.kind=='解除隱藏' else self.sel,fee))
        if getattr(self,'editor',None):
            self._compact=None
            self.editor.draw()
            return
        if (self.ai and getattr(self,'kind',None)=='敵將' and self.target is not None
                and (self.target not in self.opponents or not self.seen(self.target))):self.target=None
        if self.ai and not self.opened:
            # Keep timers and visibility current, without tearing down the Tk
            # canvas each time the same two labels are requested.
            lines=[]
            def line(*args):lines.append(args)
            # Keep both wallets in a fixed lower row, including while a
            # message, control timer, or pending dispatch is shown above.
            pool=getattr(self.ai,'strategy_points',None)
            if funds:line(8,27,funds.label(self.side),12,GOLD,True)
            if pool:line(168,27,pool.label(self.side),12,adviser_ui.COLOURS[1],True,'e')
            line(8,10,self.army_label(self.side),12,ARMY_COLOURS[self.side],True)
            fire=self.fire_event()
            notice=self.scheme_notice(compact=True) or self.surprise_notice(compact=True)
            colour=TEAL
            if not notice and fire:
                side=self.event_label(fire)[0]
                notice=side+' '+DATA[fire['role']]['name']+' '+self.phase(fire)
                colour=FLAME
            elif not notice and (known:=[i for i in getattr(self.ai,'stagger',{}) if self.seen(i)]):
                # Linked squads and assigned escorts mirror the formation's lock.
                # Count visible formations without looking up a hidden leader's status.
                attached=schemes.followers(getattr(self.game,'scene',None))
                count=len({attached.get(i,i) for i in known})
                j=max(known,key=lambda j:self.ai.stagger[j][0])
                left=self.ai.stagger[j][0]
                kinds={self.debuff(i) for i in known}
                label=self.debuff(j) if len(kinds)==1 else '受制'
                notice='%s%d隊 %d秒'%(label,count,(left+FPS-1)//FPS)
                colour=PURPLE
            elif not notice:
                notice=('待傳達' if self.ai.jobs or self.game.pending else
                        self.follow.status(compact=True) if self.follow else
                        '觀戰' if watch else '')
                colour=GOLD if not watch else SOFT
            if len(notice)<=9:line(41,10,PANEL_KEYS[self.side],11,TEXT)
            if notice:line(168,10,notice if len(notice)<=11 else notice[:10]+'…',11,colour,True,'e')
            if lines==getattr(self,'_compact',None) and self.handlers:return
            self._compact=None
            c.delete('all')
            self.box(0,0,175,37,DARK,GOLD)
            for args in lines:self.text(*args)
            self.handlers=[(0,0,176,38,lambda x,y:self.toggle())]
            self._compact=lines
            return
        self._compact=None
        self.handlers=[]
        c.delete('all')
        if not self.ai:
            self.box(0,0,278,37,DARK,GOLD)
            self.text(11,19,'軍令',15,GOLD,True)
            self.btn(55,5,145,27,'戰前編輯   F6',self.open_editor,accent=True,size=13)
            self.btn(207,5,64,27,'重連',lambda:setattr(self,'search',0),size=12)
            return
        self.box(0,0,521,423,DARK,ARMY_COLOURS[self.side] if self.side else GOLD)
        party=troop_readout.player_owners(self)
        if self.help=='親兵':
            if party:
                self.text(14,21,'主角親兵',17,GOLD,True)
                self.text(100,21,'自動隨行作戰',13,TEAL,True)
                self.btn(396,7,82,28,'返回軍令',lambda:setattr(self,'help',False),size=13)
                self.btn(481,7,29,28,'×',self.toggle)
                troop_readout.paint_player(self,party)
                return
            self.help=False
        if self.view=='地圖' and not self.help:
            self.radar=panel_radar.prepare(self)
        mass=self.kind in self.mass_orders
        scheme=self.kind in schemes.ORDER_KINDS
        story='' if watch else self.story_lock()
        orders_ready=funds.can(self.side,cost=fee) if story and funds else affordable
        if scheme:
            cost=schemes.COSTS[self.kind]
            affordable=self.ai.strategy_points.available(self.side)>=cost*UNIT
            if self.kind in schemes.KINDS and self.target is not None and self.target not in self.scheme_targets():
                self.target=self.feint_point=None
                if not story and affordable and self.sel not in self.ai.stagger:
                    self.notify('敵將已不在施計範圍內或已受制')
            blocked=story or (self.scheme_block(preview=True) if affordable else f'施計需要 {cost} 策略點')
            if not story and not affordable and (wait:=self.ai.strategy_points.wait(self.side,cost)):
                blocked+=f'　尚需 {wait} 秒'
        if self.kind in ('撤退','大撤退'):
            self.retreat_choices=self.retreat_bases
            self.check_retreat_target(self.retreat_choices)
        if mass:
            affordable=orders_ready=self.ai.mass_allowed(self.side)
            if self.kind=='總攻':
                self.attack_choices=self.ai.mass_attack_targets(self.side)
                self.check_attack_target(self.attack_choices)
                preview=self.ai.mass_attack_preview
            else:
                preview=self.ai.mass_preview
            self.mass_point=self.mass_center or self.circle_point(*self.mpos)
            self.mass_group=({} if self.mass_point is None else
                preview(self.mass_point,self.ai.mass_radius(),self.side,self.target))
        army_name=self.army_label(self.side)
        self.text(14,10,army_name,15,ARMY_COLOURS[self.side],True)
        self.text(59,10,self.game.scene.title,14,TEXT,True)
        self.adviser_header()
        selected_role=self.game.roles.get(self.sel)
        pair=self.battle_roles(self.side)
        troops=self.officer_order(self.troops,pair)
        children=troop_readout.deputies(self,troops)
        member=self.reviewed_member(children)
        inspecting=self.kind=='軍情' and not member
        values=ratings(member[0] if member else selected_role)
        parent=getattr(self.game.scene,'escorts',{}).get(self.sel)
        if mass:summary=f'{self.kind}　半徑 {self.ai.mass_radius():g} 格'
        elif member:summary='統%d  勇%d  智%d  魅%d'%values
        elif parent is not None:summary='隨軍隊 · '+shortname(parent)+'麾下'
        elif self.side==2 and not any(i in self.game.units or i in self.ai.hidden for i in troops):summary='黃軍暫無在場部隊'
        elif self.side==2 and self.sel is None and not self.opponents:summary='黃軍尚未參戰'
        elif self.sel is None:
            manual=troop_readout.field_sample(self).get('player_manual') if self.side==0 else None
            summary='請選擇部隊'
            if manual:
                status='施放中' if manual['until']>self.game.frame else '可用' if manual['ready'] else f"{int(manual['progress'])}%"
                summary=f"主角 {manual['skill']} {status} · F5"
        elif selected_role is None:summary='等待部隊資料'
        elif 345<=selected_role<=349:summary='獨立副將'
        elif selected_role not in DATA:summary='獨立小隊 · 無武將'
        else:summary='統%d  勇%d  智%d  魅%d'%values
        if len(summary)>20:summary=summary.replace('  ',' ')
        self.text(138,11,summary,12,TEAL,True)
        if not getattr(self.game,'frame',1) and not watch:
            self.btn(314,7,69,28,'戰前編輯',self.open_editor,accent=True,size=13)
        else:self.btn(336,7,47,28,'說明',lambda:setattr(self,'help',not self.help),self.help,size=13)
        self.army_tabs()
        self.btn(481,7,29,28,'×',self.toggle)
        if self.help:
            # Two pages leave room for full-height Chinese glyphs.
            first=self.help!=2
            lines=[
                'F6 青軍、F7 赤軍、F9 黃軍。雙人時 F7 可指揮赤軍，黃軍僅供觀戰。' if self.three_armies else
                '人機時電腦也會施計，F7 只可觀戰。用 F6 切換雙人後，F7 可指揮赤軍。',
                '點友軍看戰況，再點同一部隊或空白處取消。下令請點左側武將、軍令、目標及「下令」。',
                '起始 2 道軍令，上限 4。一般耗 1，突擊準備耗 1，出發耗 0.5。',
                f'總攻或大撤退耗 {MASS_COST} 道軍令，半徑 {self.ai.mass_radius():g} 格。總攻選敵軍或敵據點，撤退只限未交戰的本方據點。',
                f'軍令每秒 {military.BASE_INCOME/UNIT:g}＋{military.LEADERSHIP_BONUS/UNIT:g}×（主將統÷100）³＋據點總和。上限 0.10，官渡袁紹減四成。',
                f'每座據點每秒貢獻　射擊台 {military.TOWER/UNIT:g}　小 {military.SMALL/UNIT:g}　中 {military.MEDIUM/UNIT:g}　大 {military.LARGE/UNIT:g}。',
                f'策略點起始 {planning.opening_points(self.game,self.side)}、上限 {planning.CAP}。每分回 {planning.BASE_WEIGHT/(UNIT*planning.WEIGHTS_PER_MINUTE):g}，軍師智越高另加至多 {planning.ADVISER_FACTOR/planning.WEIGHTS_PER_MINUTE:g}，交戰時加成剩 25%。',
                '其他在場武將智超過 80 均可助策，超出部分按平方計算。受控或撤退者暫不貢獻。',
                f'{SCHEME_PRICES} 策略點，不耗軍令。選 {schemes.RANGE:g} 格內可見敵將，雙方智決定成敗與時長。',
                '挑釁使敵將追擊施計者，離間令其與友軍互攻，偽報須再點地圖指定去處。',
                f"火計準備限據點或森林，落石準備限高地或崖頂。各耗 {schemes.COSTS['火計準備']} 策略點，威力與時長看智和個性。",
                '原地準備 30 秒，移動、接戰或遭射擊台攻擊即中斷且不退點。就緒後可離開，敵入即發。',
                f'落石最長 {ROCK_LIMIT} 秒。準備落石止步最長 {ROOT_LIMIT} 秒，特殊技 {AUTO_ROOT_CHANCE:.0%}、最長 {AUTO_ROOT_LIMIT} 秒。受控時不受令。',
                '暫停不回復。劇情命令免費，執行時不受令。傳達前失效退還軍令，識破仍耗策略點。',
                f'撤退準備 2～10 秒只守不攻。移速 +{speed_rules.RETREAT_RATE-1:.0%}，脫兔 +{speed_rules.HARE-1:.0%}。統越高，準備越快、減防越少。',
                '主將體力 >60%，脫戰後在己方據點點「突擊準備」。部分武將可在野外準備。',
                f'突擊出發即鬥志 +1、移速 +{speed_rules.RATE-1:.0%}。飛將 +{speed_rules.FLYING-1:.0%}。長驅點名鎖定5格內敵隊。',
                '青、赤、黃三軍分色標示。金箭頭下坡，虛線據點視野。F8 切換跑速與跳躍。' if self.three_armies else
                '青我紅敵，金點主角。金箭頭下坡，虛線據點視野。F8 切換跑速與跳躍。',
            ] if first else [
                '開戰時將領與據點守軍駐防已滿。移動即清空，靜止脫戰 20 秒後重新累積。',
                '接戰後駐防逐漸減至零。野外 20 秒，己方據點 30 至 60 秒。遇伏、奇襲或混亂即清空。',
                '隱藏可選伏點或留空原地待敵。隱藏後不能移動，另下軍令即解除。',
                '通常停穩未被發現 2 秒後隱藏。普通敵軍前方視距降至 2.5 格，全向 1.5 格。',
                '暴露後通常有 4 秒等近戰伏擊。成功、失機、識破或逾時都轉進攻。',
                '下坡進入未交戰敵據點，落地即判奇襲。守軍弓兵先射，本隊仍有 8 秒落地。',
                '近戰限 1 格，高差最多 1.4 格。不可隔牆或隔著未破城門出擊。',
                '埋伏看智、奇襲看勇。據點奇襲由駐將中勇或智最高者識破。',
                '伏龍免疫異常，眼力視距×1.5。王佐駐點18秒派兵，仁德之主最近據點12秒。',
                '混亂停步、停攻、降攻防。遇伏、奇襲或混亂即結束突擊。智定時長，勇定降幅。',
                '埋伏最高100秒、60%，奇襲90秒、40%。合攻同一目標逾3將、6近兵各自遞減。',
                '統100 時士兵體力 +70.3%、攻擊 +60%、近戰出手頻率 +10%。',
                '勇100 體力+100%、攻擊+168%、減傷6%、無雙率+10點。猛將對將輕重擊及無雙+25%。',
                '勇100 擋士兵普攻50%、敵將輕擊20～28%。含閃避上限50%，抵擋無冷卻。',
                '智100 時士兵減傷 38.5%，盾兵 40.5%。弓、投石傷害 +35%、頻率 +40%。',
                '魅滿分時其他友將、副將攻擊 +20%，士兵減傷 3%。魅只取最高。',
                '統智越高，近兵掩護越強。據點兵分取駐將最高統、智。兵多無額外加攻。',
                '主角無雙加快蓄積。接戰累積額外特殊技，存滿一次按 F5 施放，不消耗傳書。'
            ]
            for i,line in enumerate(lines):
                self.text(13,51+i*19,line,12,GOLD if i in (0,2,3,8) else TEXT,i==0)
            self.btn(13,386,237,27,'軍令與計策',lambda:setattr(self,'help',1),first,size=13)
            self.btn(261,386,247,27,'埋伏、奇襲與能力',lambda:setattr(self,'help',2),not first,size=13)
            return
        columns=troop_readout.columns(troops,children)
        pages=len(columns)
        page=min(pages-1,getattr(self,'ally_page',0))
        if party:
            # Open a read-only roster without selecting a command recipient.
            self.btn(11,40,43 if pages>1 else 115,24,'親兵',lambda:setattr(self,'help','親兵'),size=13)
            if pages>1:
                self.btn(57,40,19,24,'‹',lambda:setattr(self,'ally_page',(page-1)%pages))
                self.text(91,52,f'{page+1}/{pages}',11,SOFT,True,'center')
                self.btn(106,40,20,24,'›',lambda:setattr(self,'ally_page',(page+1)%pages))
        elif pages>1:
            self.btn(11,40,28,24,'‹',lambda:setattr(self,'ally_page',(page-1)%pages))
            self.text(68,52,f'{army_name}{page+1}/{pages}',12,ARMY_COLOURS[self.side] if self.three_armies else SOFT,True,'center')
            self.btn(98,40,28,24,'›',lambda:setattr(self,'ally_page',(page+1)%pages))
        else:self.text(13,52,army_name,13,ARMY_COLOURS[self.side],True)
        if watch:self.text(167,53,PANEL_KEYS[self.side]+'  觀戰',12,ARMY_COLOURS[self.side],True,'center')
        else:self.btn(136,41,62,24,strategy.current(self)+(' ⇄' if not self.side else ''),lambda:strategy.toggle(self),active=True,enabled=not self.side,size=12)
        self.follow_buttons()
        self.btn(269,41,38,24,'個性',lambda:self.choose_map('個性'),self.view=='個性',size=12)
        self.btn(311,41,38,24,'地圖',lambda:self.choose_map('地圖'),self.view=='地圖',size=12)
        self.btn(353,41,39,24,'列表',lambda:self.choose_map('列表'),self.view=='列表',size=12)
        if funds:
            self.text(456,45,funds.label(self.side),13,GOLD if orders_ready else RED,True,'center')
            rate=funds.rates[self.side]/UNIT
            wait=funds.wait(self.side,fee)
            if mass:
                missing=max(0,MASS_COST*UNIT-funds.available(self.side))
                wait=(missing+funds.rates[self.side]-1)//funds.rates[self.side]
            # Keep a single shooting tower's 0.00025/s contribution visible.
            self.text(456,60,f'+{rate:.5f}/秒' if orders_ready or not wait else f'回復尚需 {wait} 秒',11,SOFT,False,'center')
        else:self.text(409,52,'戰況' if watch else '選擇軍令',13,SOFT,True)
        u=self.game.units
        step=21 if children else min(23,304//max(1,min(14,len(troops))))
        for i,k in columns[page]:
            t=self.game.names[i]
            if i in self.ai.hidden:t+=' 隱'
            elif i in self.ai.revealed:t+=' 襲'
            wait=self.ai.retreat_wait(i)
            if wait:t+=f' 撤備{(wait+FPS-1)//FPS}'
            elif i in self.ai.retiring:t+=' 撤'
            elif note:=self.trap_text(i,short=True):t=self.game.names[i]+' '+note
            if i in self.ai.stagger:t=self.game.names[i][:4]+' '+self.countdown(i)
            chosen=i in self.mass_group if mass else i==self.sel
            values=troop_readout.read(self,i)
            self.btn(11,69+k*step,115,step-1,t,lambda z=i:self.select_order_unit(z),chosen,
                     enabled=i in u or i in self.ai.hidden,size=min(step-3,11 if i in self.ai.stagger else 13),
                     badge=pair.index(i) if i in pair else None,
                     vitals=(self.game.names[i],values) if values!=(None,None) or i in children else None)
            if i in children:troop_readout.paint_deputies(self,11,69+k*step,115,step,i,children[i],chosen)
        if self.sel is not None and not mass:
            health,remaining=troop_readout.read(self,self.sel)
            if member:health=member[1]
            self.text(12,372,('副將 ' if member else '體力 ')+troop_readout.percentage(health),11,TEAL,True)
            self.text(126,372,'兵 '+('—' if remaining is None else str(remaining)),11,TEXT,True,'e')
        else:
            self.text(12,372,'武將體力',11,TEAL)
            self.text(126,372,'本隊兵',11,SOFT,False,'e')
        available=self.ai.can_retreat(self.sel)
        post=self.ai.posture(self.sel)
        ready=self.ai.assault_ready(self.sel)
        rule=order_trait(selected_role)
        required=rule.prepare
        active=post.get('surge_end',0)>self.ai.frame
        preparing=self.sel in self.ai.preparations or self.ai.plans.get(self.sel)==['突擊準備',None]
        prep=min(required,max(0,(self.ai.frame-post['since'])//FPS)) if post.get('phase')=='prepare' else 0
        if watch or inspecting:self.watch_status(post,ready,preparing,prep,required,member)
        locked=bool(story) or self.sel in self.ai.stagger
        self.action_hint=''
        if not watch and not inspecting:
            self.command_choices(post,ready,preparing,prep,required,available,locked,story)
        focus=self.target if self.kind in self.unit_commands and self.target is not None else self.sel
        role=self.game.roles.get(focus)
        # The officer being read is independent of the order source and target.
        # Keep role for scheme_preview and selected_role for all command checks.
        owner=self.sel if member else focus
        chief=self.game.roles.get(owner)
        if owner==self.sel and owner in children:
            rows=troop_readout.field_sample(self).get('skills',{}).values()
            live={r['role']:r for r in rows if r.get('owner')==owner and troop_readout.match_team(self,r)}
            roster=[dict(live.get(r,{}),role=r,sub=k,owner=owner)
                    for k,(r,_) in enumerate(children[owner],1)]
            leader=live.get(chief,{})
        else:
            roster=[v for v in self.ai.status.get('skills',{}).values() if v['owner']==owner]
            leader=next((r for r in roster if not r['sub'] and r['role']==chief),{})
        if self.view=='列表':self.listing(children)
        elif self.view=='個性':self.personalities(chief,leader,roster)
        else:self.map()
        shown=member[0] if member else chief
        if member:
            leader=next((r for r in roster if r['role']==shown),{})
        if shown in DATA and not mass:
            tags=LABELS[shown]
            head=('副將 ' if member else '')+DATA[shown]['name']+'　'+'  '.join(tags[:3])
            if len(tags)>3:head+=f' +{len(tags)-3}'
            if 'musou' in leader:head+=f"   {leader.get('skill','特殊技')} 約{leader.get('minutes','–')}分   無雙 {leader['musou']}%"
            self.text(12,391,head,12,TEXT,True)
            self.text(508,391,self.phase(leader),12,GOLD,True,'e')
        if mass:
            self.mass_bar(affordable)
            return
        selection=(self.game.names.get(self.sel,'無部隊')+'  ·  '+self.selected_text() if self.sel is not None
                   else '點選部隊查看戰況' if watch else '點左側部隊下令，點地圖部隊看戰況')
        if member:
            unit=self.game.names.get(self.sel,'')
            selection=f'{unit}隊  ·  '+self.selected_text()
        self.text(141,354,selection,13,GOLD,True)
        detail=support_text(self.game,self.sel)
        supply_info=False
        if self.kind in ('守城','攻城') and self.target is not None:
            scores=[ratings(self.game.roles.get(i)) for i,p in u.items()
                    if i in self.troops and i not in self.ai.retiring and self.game.scene.base_at(p[0]*1000,p[1]*1000)==self.target]
            if scores:detail='本方駐將最高  統%d  智%d'%(max(r[0] for r in scores),max(r[2]for r in scores))
            station=self.ai.status.get('supply',{}).get('stations',{}).get(str(self.target))
            if station and station['team']==self.side and (not self.three_armies or self.target in self.bases):
                supply_info=True
                reach=('全圖可達處' if station['zhi']>=100 else
                       '界外 3 格' if not station['zhi'] else f"延伸 {station['extension']:g}%")
                lead=f"統{max(r[0] for r in scores)} " if scores else ''
                detail=(f"{lead}智{station['zhi']} 魅{station['mei']}　補兵{station['quota']}/{PERIOD_SECONDS}秒　"
                        f"{reach}　×{station['speed']:g}速")
        focus=self.target if not locked and self.kind in self.unit_commands and self.target in self.ai.stagger else self.sel
        if self.kind=='隱藏' or self.ai.hiding(self.sel):
            detail=self.ai.vision_text(self.sel)
        movement=self.ai.status.get('retreat_speed',{})
        live_rate=movement.get('multipliers',{}).get(str(self.sel))
        if self.kind in ('突擊','突擊準備'):
            detail=('遇敵停步　等待接戰' if self.sel in self.ai.halted else
                    '突擊中　略過遊擊，遇敵軍或敵據點停步' if self.sel in self.ai.assaults else
                    f"出發{speed_note(selected_role)}　鬥志 +1　{post['surge']}秒" if ready else
                    f'突擊準備 {prep}/{required}秒　全隊暫停回血' if preparing else
                    self.ai.prepare_block(self.sel) or '點突擊準備，原地脫戰後可突擊')
        if self.kind in ('守點','守城','待機') and not supply_info:detail=self.guard_text(post) or detail
        if active:
            left=(post['surge_end']-self.ai.frame)/FPS
            speed=speed_note(selected_role,elapsed=post.get('surge',0)-left,live=live_rate)
            state=f"{speed}、鬥志 +1（{post['spirit']}級）" if post.get('surge_active') else '加成暫停'
            detail=f"突擊　{state}　餘 {left:.1f}秒"
        wait=self.ai.retreat_wait(self.sel)
        if wait:
            detail=f'撤退準備　餘 {(wait*10+FPS-1)//FPS/10:.1f}秒　原地只守不攻　尚未減防'
        elif self.kind=='撤退' or self.sel in self.ai.retiring or self.sel in movement.get('owners',()):
            from balance import retreat_loss
            selected=self.game.roles.get(self.sel)
            lead=ratings(selected)[0] if selected in DATA else 60
            live=self.ai.status.get('retreat_defense_loss',{}).get(str(self.sel))
            tags=LABELS.get(selected,())
            defense=(1.-retreat_loss(lead))*(1.3 if '殿軍' in tags else .85 if '惰弱' in tags else 1.)
            loss=live if live is not None else (1-defense)*100
            note=f'統 {lead}　防禦 {-loss:+.2f}%'
            speed=speed_note(selected,retreat=True,live=live_rate if self.sel in movement.get('owners',()) else None)
            moving=self.sel in movement.get('owners',())
            phase='撤退中' if moving else f'準備 {speed_rules.preparation_frames(selected)/FPS:.2f}秒'
            detail=f'{phase}　{speed}　{note}'
        if self.sel is None and not detail and getattr(self.ai,'strategy_points',None):
            pool=self.ai.strategy_points
            detail=SCHEME_PRICES+'　'+'、'.join(f'{k[:2]}{schemes.COSTS[k]}' for k in schemes.PREPARATIONS)
            for key in schemes.KINDS:
                price=schemes.COSTS[key]
                if wait:=pool.wait(self.side,price):
                    detail+=f'　{key}尚需{wait}秒'
                    break
        trap=self.trap_text(self.sel)
        if trap and self.kind in ('軍情','移動'):
            detail='可離開，敵方主將進入時自動發動' if '就緒' in trap else '請留在原地，移動或接戰中斷且不退點'
        if scheme:
            detail=blocked or self.scheme_preview(selected_role,role)
        if focus in self.ai.stagger:
            left,reduction,kind=self.ai.stagger[focus]
            effect=self.debuff(focus)
            if effect=='混亂' and kind!='混亂':effect=kind+effect
            detail=f'{shortname(focus)} {effect} {left/FPS:.1f}秒'
            if reduction:detail+=f' 攻防 −{reduction:g}%'
            elif effect=='止步':detail+='　原地攻防'
            else:
                row=self.ai.status.get('stratagems',{}).get(str(focus),{})
                if effect=='偽報' and row.get('point'):detail+='　前往指定地點'
                if effect=='挑釁' and row.get('source') in u and self.seen(row['source']):
                    detail+='　追擊'+shortname(row['source'])
                if effect=='離間':
                    i=row.get('target',-1)
                    if i in u and self.seen(i):detail+='　攻擊'+shortname(i)
                    elif i>=60 and i-60 in BASES:detail+='　攻擊'+BASES[i-60][:6]
                    else:detail+='　反攻友軍'
            self.text(141,371,detail,11,PURPLE,True)
        elif story:self.text(141,371,story[:23],11,GOLD,True)
        elif detail:self.text(141,371,detail,11,RED if '發現' in detail and not detail.startswith('未') or '失效' in detail else TEAL)
        enabled=(self.kind in ('待機','隱藏','解除隱藏',*schemes.PREPARATIONS) or self.target is not None) and (self.sel in u or self.sel in self.ai.hidden)
        if self.three_armies and self.kind in ('攻城','守城') and self.target not in self.site_choices():enabled=False
        if self.kind=='隱藏':enabled=enabled and self.ai.can_ambush(self.sel) and self.sel not in self.ai.revealed
        if self.kind=='解除隱藏':enabled=enabled and self.ai.hiding(self.sel)
        if self.kind=='突擊':enabled=enabled and ready and self.target in self.assault_bases
        if self.kind=='突擊準備':enabled=False
        if self.kind=='護衛' and enabled:enabled=not self.ai.guarding(self.target,self.side)
        if self.kind=='撤退':
            enabled=(enabled and available and self.target in self.retreat_choices and
                     self.ai.can_redirect(self.sel,self.target))
        label='僅供觀戰' if self.side==2 else '電腦指揮' if watch else '軍令不足' if not affordable else f'下令  −{fee:g}' if funds else '下 令'
        if scheme:
            enabled=enabled and not blocked
            label=f'施計 −{cost} 策略點' if affordable else f'需 {cost} 策略點'
        if member and self.kind=='軍情':
            label='請選軍令'
            enabled=False
        if locked and not watch:label='劇情中' if story else '受制中'
        if inspecting:self.btn(403,344,107,31,'返回軍令',lambda:self.choose('移動'),accent=True,size=15)
        else:self.btn(403,344,107,31,label,self.send,accent=True,enabled=enabled and affordable and not watch and not locked,size=13 if scheme else 15)
        c.create_line(11,380,510,380,fill=LINE)
        status=self.tip if self.tip_until>time.monotonic() else self.ai.news
        fire=self.fire_event()
        notice=self.scheme_notice() or self.surprise_notice()
        if notice and self.tip_until<=time.monotonic():
            status=notice
            fire=None
        elif fire and self.tip_until<=time.monotonic():
            side=self.event_label(fire)
            status=f"{side}{DATA[fire['role']]['name']}  {self.phase(fire)}  ·  原版發動"
        elif self.action_hint and self.tip_until<=time.monotonic():status=self.action_hint
        elif self.follow and self.tip_until<=time.monotonic():
            status=self.follow.status()
        if getattr(self.game,'unplaced',[]):status='擴充隊尚未就緒 · 請停留於出陣準備'
        self.text(12,411,status[:26],12,FLAME if fire else TEAL)
        state='F6 返回我軍' if watch else '' if self.sel is None else self.ai.states.get(self.sel,'自由行動')[:14]
        if post and post['guard_pct'] and self.kind not in ('守點','守城','待機') and '進攻' not in state:
            left=max(0,post['guard_end']-self.ai.frame) or post['guard']
            state=f"駐防 +{post['guard_pct']:g}% {left/FPS:.0f}秒"
        if post and post.get('support') and self.kind in ('守點','守城','待機'):
            store,ramp,guards=post['support']
            state=' '.join(t for t,ok in [('鐵壁',store),('築壘',ramp<20),('死守',guards)] if ok)+' 生效'
        if story:state=story[:14] if focus in self.ai.stagger else '劇情中，暫不受令'
        elif locked and not watch:state='受制中，無法下令'
        elif self.kind in schemes.PREPARATIONS:state='在據點或森林設火' if self.kind=='火計準備' else '在高處布置落石'
        elif scheme:state={'挑釁':'追擊施計者','偽報':'前往指定地點','離間':'反攻友軍或據點'}[self.kind]
        elif trap and not watch:state=trap
        self.text(508,411,state,12,SOFT,False,'e')
    def scheme_notice(self,compact=False):
        event=getattr(self.ai,'status',{}).get('stratagem_notice')
        if not event or not 0<=self.ai.frame-event['frame']<4*FPS:return ''
        if compact and event.get('kind') in schemes.KINDS and event.get('target') in self.game.names:
            result='成功' if event.get('success') else '被識破' if '被識破' in event['text'] else '未生效'
            return self.game.names[event['target']][:4]+' '+event['kind']+result
        return event['text'][:10 if compact else 26]
    def surprise_notice(self,compact=False):
        event=getattr(self.ai,'status',{}).get('surprise')
        if not event or not event['frame']<=self.ai.frame<event['end']:return ''
        side=self.event_label(event)[0]
        info=DATA.get(event['role'])
        name=info['name'] if info else '小隊'
        if event.get('downhill'):name+='下坡'
        if event['outcome']=='識破':
            text=name+'識破'+event['kind']
            detail=f"保護 {len(event['protected'])} 隊"
        elif event['outcome']=='失機':
            text=name+event['kind']+'失機'
            detail='普通進攻'
        else:
            text=name+event['kind']+'成功'
            detail=f"混亂 {len(event['confused'])} 隊" if event['confused'] else '未造成混亂'
        if compact:return side+' '+text
        if event.get('trait_gain') and event['outcome']!='識破':
            detail+=f"　成功率 +{event['trait_gain']:g}點"
        if event.get('read_gain') and event['outcome']=='識破':
            detail+=f"　識破率 +{event['read_gain']:g}點"
        return f"{side}軍 {text} · {detail}"
    def fire_event(self):
        if not self.ai:return
        events=[v for v in getattr(self.ai,'status',{}).get('skills',{}).values()
                if 'fire' in v and self.phase(v) and self.seen(v.get('owner'))]
        return min(events,key=lambda v:(v['role']!=13,v['team'],-v.get('fire_end',v['end'])),default=None)
    def phase(self,row):
        if row and row.get('native_charge'):return '無雙蓄力（原版）'
        if row and row.get('fire_end',0)>self.ai.frame:
            return f"火計 {(row['fire_end']-self.ai.frame)/FPS:.1f}秒"
        if not row or not row.get('phase') or row.get('end',0)<=self.ai.frame:return ''
        if row.get('fire_pending'):return '火計待發'
        if row.get('remote_fire'):return f"遠距火計 {(row['end']-self.ai.frame)/FPS:.1f}秒"
        if row.get('skill')=='火計' and row['phase']=='特殊技':return ''
        label=row.get('skill','特殊技') if row['phase']=='特殊技' else row['phase']
        return f"{label} {(row['end']-self.ai.frame)/FPS:.1f}秒"
    def next_member_traits(self,index,chief,members):
        self.trait_index=index%len(members)
        self.trait_page=0
        # The enemy target's 換將 never changes the current issuing formation.
        if getattr(self,'sel',None) is None or self.game.roles.get(self.sel)!=chief:return
        role=members[self.trait_index][0]
        self.deputy=(self.sel,chief,role) if self.trait_index else None
    def personalities(self,role,leader,roster):
        self.box(136,69,256,267,'#172b2f',LINE)
        members=[(role,leader)]+[(r['role'],r) for r in sorted(roster,key=lambda v:v['sub']) if r['sub']]
        i=getattr(self,'trait_index',0)%len(members)
        role,row=members[i]
        if role not in DATA:
            self.text(264,190,'獨立小隊沒有武將個性' if role and role>=326 else '請選擇武將',13,SOFT,False,'center')
            return
        row=row or {}
        tactics=bool(getattr(self,'trait_page',0))
        tags=LABELS[role]
        lines=tactic_lines(role)
        title='戰法' if tactics else '個性'
        self.text(145,87,f"{DATA[role]['name']}  ·  {title} {len(lines if tactics else tags)}",12,GOLD,True)
        if len(members)>1:
            self.btn(258,75,61,23,f'換將 {i+1}/{len(members)}',lambda:self.next_member_traits(i+1,members[0][0],members),size=11)
        self.btn(326,75,56,23,'‹ 個性' if tactics else '戰法 ›',
                 lambda:setattr(self,'trait_page',int(not tactics)),active=tactics,size=11)
        if tactics:
            for n,line in enumerate(lines):
                y=115+n*(32 if len(lines)>5 else 38)
                j=n-len(lines)+len(effects(role))
                lit=j>=0 and j in row.get('eligible',())
                plan=row.get('plan')
                if plan and j==plan[0]:lit=plan[1]>self.ai.frame
                if line.startswith('總大將'):lit=bool(row.get('army_active'))
                if line.startswith('陣勢'):lit=bool(row.get('formation_guard'))
                self.text(146,y,'◆',10,GOLD if lit else SOFT)
                first,sep,rest=line.partition('　')
                if not sep and len(line)>20:
                    first,sep,rest=line.partition('，')
                    if not sep:
                        # Keep the parenthesized condition together on the next line.
                        cut=line.rfind('（',1,21)
                        if cut<0:cut=20
                        first,rest=line[:cut],line[cut:]
                if first.startswith('陣勢') and 'formation_guard' in row:
                    self.text(381,y,f"生效中 −{row['formation_guard']:g}%",10,GOLD,False,'e')
                if first=='互攻敵將' and 'pair_bonus' in row:
                    self.text(381,y,f"目前 +{row['pair_bonus']:g}%",10,GOLD,False,'e')
                self.text(162,y,first,11,TEAL if rest else TEXT,True if rest else False)
                if rest:self.text(162,y+15,rest,10,TEXT)
            from trait_range import tier_limit
            note=f'附近支援至多 {tier_limit(role)} 隊或將　同類取最高'
            if role in ARMY_RULES:
                note='近援戰法限總大將'
                if row.get('army_chief'):
                    note=f"近援生效　影響 {row['army_targets']} 將" if row.get('army_active') else '總大將　未達近援條件'
            if row.get('pair_bonus'):note=f'猛將與互攻合計最多＋{100*exchange_cap(role):g}%'
        else:
            if not tags:self.text(145,115,'未設定個性',12,SOFT)
            for n,tag in enumerate(tags):
                y=113+32*n
                active=tag in row.get('triggered',())
                ready=row.get('trait_ready',{}).get(tag,0)
                color=GOLD if tag in GOLD_TRAITS else PURPLE if tag==SIGNATURES.get(role) else TEAL
                self.text(145,y,tag,11,color,True)
                if active:self.text(145,y+13,'發動',10,GOLD)
                elif ready>self.ai.frame:self.text(145,y+13,f'冷卻{(ready-self.ai.frame+FPS-1)//FPS}秒',10,SOFT)
                desc=description(tag,role=role)
                width=15 if len(tag)==5 else 16
                x=205 if width==15 else 200
                self.text(x,y,desc[:width],11,TEXT)
                if desc[width:]:self.text(x,y+13,desc[width:],11,TEXT)
            # Keep the key visible even when live notices replace the footer.
            self.text(146,303,'金色　三國志14',10,GOLD,True)
            self.text(235,303,'紫色　模組專屬',10,PURPLE,True)
            self.text(326,303,'青色　一般',10,TEAL,True)
            note='事件個性發動後冷卻30秒'
            if row.get('minutes') and 'musou' in row and 'skill' in row:
                note=f"{row['skill']} 約{row['minutes']:g}分／次　無雙 {row['musou']:g}%"
            if order_trait(role).text:
                note='軍令專長　須率領本隊' if row.get('sub') else '軍令專長　符合條件自動生效'
                if row.get('sub') and order_trait(role).recognition:
                    note='部將可協助識破，須親率本隊發動埋伏'
            from personality import assault_note
            if assault_note(role):
                note='突擊專長　須率領本隊' if row.get('sub') else assault_note(role)
            if not row.get('sub') and str(row.get('owner')) in getattr(self.ai,'status',{}).get('scenario_power',{}):
                note='劇本鬥志 3　'+row.get('skill','')+'　無雙 '+str(row.get('musou',12))+'%'
            if 'challengers' in row:
                note=f"計{row['challengers']}將"
                if 'unrivalled_attack' in row:
                    note+=f"　普攻+{row['unrivalled_attack']:g}%　減傷{row['unrivalled_guard']:g}%"
                    if 'unrivalled_block' in row:note+=f"　擋將輕擊+{row['unrivalled_block']:g}%"
            until,bonus=row.get('weizhen',(0,0))
            if until>self.ai.frame:note=f'威震華夏　攻防 +{bonus}%　剩 {(until-self.ai.frame)/FPS:.1f}秒'
        self.text(146,319,note,11,SOFT)
    def map_world(self,x,y):
        if self.radar:return self.radar.world(x,y)
        return (x-141)/self.scale,(y-74)/self.scale
    def base_point(self,j):
        if self.radar and j in self.radar.masks:return self.radar.center(j)
        return FORTS.get(j)
    def site_distance(self,j,p):
        if self.radar and j in self.radar.masks and self.radar.contains(j,p):return 0
        return distance(self.base_point(j),p)*self.scale
    def circle_point(self,x,y):
        if not (136<=x<=392 and 69<=y<=315):return
        p=self.map_world(x,y)
        if all(0<=v<96 for v in p):return p
    def circle(self,xy):
        if self.mass_point is None:return
        x,y=xy(self.mass_point)
        r=self.ai.mass_radius()*self.scale
        color=GOLD if self.mass_center else TEXT
        c=self.cv
        # The circle keeps its true radius even on the very edge of the map.
        if x-r>=137 and x+r<=391 and y-r>=70 and y+r<=312:
            c.create_oval(x-r,y-r,x+r,y+r,outline=color,width=2)
        else:
            from math import sin,cos,pi
            arc=[]
            for k in range(73):
                angle=k*pi/36
                u,v=x+r*cos(angle),y+r*sin(angle)
                if 137<=u<=391 and 70<=v<=312:arc.extend((u,v))
                else:
                    if len(arc)>=4:c.create_line(*arc,fill=color,width=2)
                    arc=[]
            if len(arc)>=4:c.create_line(*arc,fill=color,width=2)
        c.create_line(x-3,y,x+3,y,fill=color)
        c.create_line(x,y-3,x,y+3,fill=color)
    def check_attack_target(self,choices=None):
        # Reject a recycled officer slot even if the replacement is visible.
        if self.target is None:return False
        if choices is None:choices=self.ai.mass_attack_targets(self.side)
        if self.target in choices:
            kind,i=self.target
            if kind=='攻城' or self.game.roles.get(i)==self.attack_role:return True
        self.target=self.attack_role=self.attack_pointer=None
        self.notify('總攻目標已失效，請重選敵軍或敵方據點')
        return False
    def attack_items(self):
        choices=self.ai.mass_attack_targets(self.side)
        pair=self.enemy_roles()
        units=self.officer_order((i for kind,i in choices if kind=='敵將'),pair)
        bases=sorted(i for kind,i in choices if kind=='攻城')
        return [('敵將',i) for i in units]+[('攻城',i) for i in bases]
    def attack_label(self,target):
        if not target:return '未選目標'
        kind,i=target
        return ('部隊·'+shortname(i) if kind=='敵將' else '據點·'+BASES[i])
    def attack_position(self,target):
        kind,i=target
        return self.ai.map_position(i,self.side) if kind=='敵將' else self.base_point(i)
    def pick_attack_target(self,p):
        # When troops occupy a base, each click on the same stack cycles
        # through the visible troops and the underlying hostile base.
        hits=[]
        for target in self.ai.mass_attack_targets(self.side):
            pos=self.attack_position(target)
            if pos is None:continue
            unit=target[0]=='敵將'
            d=distance(pos,p)*self.scale if unit else self.site_distance(target[1],p)
            # A visible officer covers the base tint. Prefer a direct hit on
            # the ring, then cycle the officer and fort on repeated clicks.
            if self.radar and unit and d<=4:d=0
            if d<=(10 if unit else 13):hits.append((d,not unit,target))
        if not hits:
            self.target=self.attack_role=self.attack_pointer=None
            self.notify('請點選可見敵軍或敵方據點，亦可從列表選擇')
            return
        hits.sort()
        stack=[item for d,_,item in hits if d<=hits[0][0]+5]
        repeat=self.attack_pointer and distance(self.attack_pointer,p)*self.scale<=3
        index=(stack.index(self.target)+1)%len(stack) if repeat and self.target in stack else 0
        self.settarget(stack[index])
        self.attack_pointer=p
        if len(stack)>1:self.notify(f'目標 {index+1}/{len(stack)}　再點原處切換，亦可從列表選擇')
    def mass_bar(self,affordable):
        n=len(self.mass_group)
        if self.kind=='總攻':
            dest=self.attack_label(self.target)
            hint=('點地圖決定圓心' if self.mass_center is None else
                  '暫無可進攻的敵軍或據點' if not self.attack_choices else
                  '圈內沒有可進攻的部隊' if not n else
                  '點選敵軍或敵方據點，亦可從列表選擇' if self.target is None else
                  '確認時圈內可進攻的部隊一起出擊')
            note=f'總攻共耗 {MASS_COST} 道軍令　目標重疊時再點原處切換'
        else:
            dest=BASES.get(self.target,'未選據點')
            hint=('暫無本方據點' if not self.bases else
                  self.no_retreat_site() if not self.retreat_choices else
                  '點地圖決定圓心' if self.mass_center is None else
                  '圈內沒有可撤退的部隊' if not n else
                  '從地圖或列表選擇未交戰的本方據點' if self.target is None else
                  '確認時圈內可撤退的部隊一起撤往此處')
            note=f'可撤部隊共耗 {MASS_COST} 道軍令　無路則原地防守'
        self.text(141,354,f'{self.kind}　{n} 隊 → {dest}',13,GOLD,True)
        self.text(141,371,hint,11,TEAL)
        enabled=bool(affordable and self.mass_center and self.target is not None and n)
        label=f'下令  −{MASS_COST}' if affordable else f'需 {MASS_COST} 軍令'
        self.btn(403,344,107,31,label,self.send,accent=True,enabled=enabled,size=15)
        self.cv.create_line(11,380,510,380,fill=LINE)
        names='、'.join(shortname(i) for i in self.mass_group)
        self.text(12,391,('圈選　'+(names if len(names)<=35 else names[:34]+'…'))
                  if names else '圈選後可在此確認部隊',12,TEXT,True)
        status=self.tip if self.tip_until>time.monotonic() else self.scheme_notice() or self.action_hint or note
        self.text(12,411,status[:39],12,TEAL)
    def formation_list(self,items,pair,children):
        # The centre roster is for browsing. Command targets remain separate.
        columns=troop_readout.columns(items,children,11)
        pages=(len(columns)+1)//2
        page=min(getattr(self,'target_page',0),pages-1)
        if pages>1:
            self.btn(138,307,70,25,'上一頁',lambda:setattr(self,'target_page',(page-1)%pages),size=12)
            self.text(264,320,f'{page+1} / {pages}',12,SOFT,True,'center')
            self.btn(320,307,70,25,'下一頁',lambda:setattr(self,'target_page',(page+1)%pages),size=12)
        else:
            hint='點副將後選「個性」查看本人的戰法' if self.kind=='觀戰' else '點副將查看本人資料，軍令由主將執行'
            self.text(264,320,hint,11,SOFT,False,'center')
        for col,groups in enumerate(columns[2*page:2*page+2]):
            x=137+129*col
            for i,row in groups:
                y=71+21*row
                label=self.game.names[i]
                self.btn(x,y,124,20,label,lambda z=i:self.select_order_unit(z),i==self.sel,
                         badge=pair.index(i) if i in pair else None,
                         vitals=(label,troop_readout.read(self,i)))
                troop_readout.paint_deputies(self,x,y,124,21,i,children.get(i,()),i==self.sel)
    def listing(self,children=None):
        b=self.game
        if self.kind in self.mass_orders and self.mass_center is None:
            order='進攻' if self.kind=='總攻' else '撤退'
            self.text(264,166,f'先在地圖圈選要{order}的部隊',14,TEXT,True,'center')
            self.btn(195,192,138,30,'到地圖圈選',lambda:self.choose_map('地圖'),size=13)
            return
        if self.kind in self.roster_orders:
            # No target required. Show the current side's field roster.
            slots,pair=self.troops,self.battle_roles(self.side)
            items=self.officer_order([i for i in slots if i in b.units or i in self.ai.hidden],pair)
            if not items:self.text(264,196,'暫無在場部隊',14,SOFT,False,'center')
            if children is None:children=troop_readout.deputies(self,items)
            if any(i in children for i in items) or len(items)>36:
                return self.formation_list(items,pair,children)
            for row,i in enumerate(items):
                col,r=divmod(row,12)
                self.btn(137+86*col,71+22*r,83,20,b.names[i],lambda z=i:self.select_order_unit(z),
                         i==self.sel,size=11,badge=pair.index(i) if i in pair else None)
            return
        point_order=self.kind in ('移動','守點','隱藏')
        unit=self.kind in self.unit_commands
        if self.kind=='總攻':
            items=self.attack_items()
            if not items:self.text(264,196,'暫無可進攻的目標',14,SOFT,False,'center')
        elif unit:
            items,pair=self.officer_targets()
            if not items and self.kind in schemes.KINDS:
                label=(f'{schemes.RANGE:g} 格內無可施計的敵將' if self.ai.strategy_allowed(self.side,self.sel,self.kind)
                       else '本隊暫時無法施計')
                self.text(264,196,label,14,SOFT,False,'center')
            elif not items and self.kind=='敵將':self.text(264,196,'視野內沒有敵軍',14,SOFT,False,'center')
        else:
            pair=()
            if self.kind=='突擊':
                items=sorted(self.assault_bases)
                if not items:self.text(264,196,'目前無敵方據點',14,SOFT,False,'center')
            elif self.kind in ('撤退','大撤退'):
                items=sorted(self.bases)
                if not items:self.text(264,196,'目前無本方據點',14,SOFT,False,'center')
            elif point_order:items=sorted(FORTS)
            else:items=sorted(self.site_choices())
        pages=max(1,(len(items)+19)//20)
        page=min(getattr(self,'target_page',0),pages-1)
        if pages>1:
            self.btn(138,307,70,25,'上一頁',lambda:setattr(self,'target_page',(page-1)%pages),size=12)
            self.text(264,320,f'{page+1} / {pages}',12,SOFT,True,'center')
            self.btn(320,307,70,25,'下一頁',lambda:setattr(self,'target_page',(page+1)%pages),size=12)
        step=23 if pages>1 else min(37,260//max(1,(len(items)+1)//2))
        if self.kind in schemes.KINDS and pages==1:
            step=min(step,232//max(1,(len(items)+1)//2))
            if self.kind=='偽報' and self.target is not None:
                self.btn(184,307,160,25,'到地圖指定誘敵位置',lambda:self.choose_map('地圖'),size=12)
            else:self.text(264,320,f'再點「{self.kind}」取消施計',12,SOFT,False,'center')
        owners=self.site_owners() if self.three_armies else {}
        for n,i in enumerate(items[20*page:20*(page+1)]):
            if self.three_armies:
                kind,slot=i if self.kind=='總攻' else ('敵將' if unit else '攻城',i)
                side=factions.native_side(slot) if kind=='敵將' else owners.get(slot)
                if side is not None:
                    self.box(134+129*(n%2),73+step*(n//2),2,step-4,ARMY_COLOURS[side])
            if self.kind=='總攻':
                name=self.attack_label(i)
                self.btn(137+129*(n%2),72+step*(n//2),124,step-2,name if len(name)<=10 else name[:9]+'…',
                         lambda z=i:self.settarget(z),i==self.target,size=12)
                continue
            enabled=not unit or (i in b.units and i!=self.sel and i not in self.ai.hidden)
            name=b.names[i] if unit else BASES[i]
            if self.kind in ('撤退','大撤退') and i not in self.retreat_choices:
                self.btn(137+129*(n%2),72+step*(n//2),124,step-2,name[:6]+' '+self.retreat_block(i),None,enabled=False,size=12)
                continue
            guarding=enabled and self.kind=='護衛' and self.ai.guarding(i,self.side)
            if guarding:
                enabled=False
                name=name[:6]+' 護衛中'
            elif unit and i in self.ai.stagger:name=name[:4]+' '+self.countdown(i)
            elif self.kind in schemes.KINDS:name=name[:5]+' 智'+str(ratings(b.roles.get(i))[2])
            value=position(FORTS[i]) if point_order else i
            if point_order:enabled=self.sel is not None and land(*value)
            self.btn(137+129*(n%2),72+step*(n//2),124,step-2,name,lambda z=value:self.settarget(z),value==self.target,
                     enabled=enabled,size=12 if guarding or unit and i in self.ai.stagger or self.kind in schemes.KINDS else 14,
                     badge=pair.index(i)%2 if i in pair else None)
    def map(self):
        c=self.cv
        scale=self.scale
        radar=self.radar
        if radar:
            xy=radar.xy
            self.box(136,69,256,267,panel_radar.BACKGROUND,LINE)
            c.create_image(*radar.corner,image=radar.photo,anchor='nw')
        else:
            # Headless tests and unsupported resource versions retain the grid.
            def xy(p):return (141+p[0]*scale,74+p[1]*scale)
            self.box(136,69,256,267,'#1c3130',LINE)
            for y in range(96):
                a=0
                for x in range(97):
                    if land(x,y) and not a:a=x
                    elif a and not land(x,y):
                        self.box(*xy((a,y)),(x-a)*scale,scale+.45,'#52675a' if y%8 else '#53695b')
                        a=0
        if self.kind in ('隱藏','移動','攻城','突擊'):
            here=self.game.units.get(self.sel)
            aim=FORTS.get(self.target) if self.kind in ('攻城','突擊') else self.target
            for a,b in ROUTES:
                if (here and distance(a,here)<9) or (isinstance(aim,tuple) and distance(b,aim)<5):
                    c.create_line(*xy(a),*xy(b),fill=GOLD,width=2,arrow='last')
        if self.kind not in self.mass_orders and (self.kind=='隱藏' or self.ai.hiding(self.sel)) and self.ai.sight and self.sel in self.game.units:
            from math import radians,isfinite
            from vision import BASE_RANGE,ranges
            concealed=self.sel in self.ai.hidden
            # Limit the overlay to threats near the selected unit or the
            # chosen destination. The highlighted line is checked against terrain.
            points=[self.game.units[self.sel]]
            if isinstance(self.target,tuple):points.append(self.target)
            v=self.ai.sight
            for side in self.panel_sides:
                for base in v.bases[side].values():
                    if all(distance(p,(base.x,base.z))>12 for p in points):continue
                    perimeter=[xy(v.ray(base,radians(a),BASE_RANGE)) for a in range(0,361,10)]
                    colour=ARMY_COLOURS[side] if self.three_armies else TEAL if side==self.side else RED
                    c.create_line(*perimeter,fill=colour,dash=(2,3))
            def known(q):
                return q.slot<0 or (q.owner not in self.ai.hidden and
                        seen_by(v,self.side,q,self.ai) is not None)
            for enemy in (q for side in factions.opponents_of(self.game,self.side) for q in v.sides[side]):
                reach,close=ranges(enemy,concealed)
                if not isfinite(enemy.yaw) or all(distance(p,(enemy.x,enemy.z))>max(9,reach+3) for p in points) or not known(enemy):continue
                x,z=xy((enemy.x,enemy.z))
                radius=reach*scale
                if x-radius<136 or x+radius>392 or z-radius<69 or z+radius>336:continue
                fan=[x,z]
                for a in range(-60,61,10):
                    yaw=enemy.yaw+radians(a)
                    fan.extend(xy(self.ai.sight.ray(enemy,yaw,reach)))
                c.create_line(*fan,x,z,fill='#ae7471',width=1)
                ring=[xy(self.ai.sight.ray(enemy,radians(a),close)) for a in range(0,361,20)]
                c.create_line(*ring,fill='#ae7471',width=1)
            watch=self.ai.sight.observer(self.sel,concealed)
            if watch and known(watch):
                start=xy(self.game.units[self.sel])
                x,z=xy((watch.x,watch.z))
                c.create_line(*start,x,z,fill=RED,width=2,arrow='last')
                c.create_oval(x-6,z-6,x+6,z+6,outline=RED,width=2)
        mass=self.kind in self.mass_orders
        if mass:self.circle(xy)
        candidates=self.scheme_targets() if self.kind in schemes.KINDS else ()
        if self.kind in schemes.KINDS and self.sel in self.game.units:
            x,y=xy(self.game.units[self.sel])
            r=schemes.RANGE*scale
            c.create_oval(x-r,y-r,x+r,y+r,outline=TEAL,dash=(3,2))
        owners=self.site_owners() if self.three_armies and not radar else {}
        for j,p in FORTS.items():
            if radar:
                selected=(self.kind in ('守城','攻城','突擊','撤退','大撤退') and self.target==j
                          or self.kind=='總攻' and self.target==('攻城',j))
                if selected or (self.kind in ('撤退','大撤退') and j in self.retreat_choices):
                    a,b,w,h,_=radar.masks[j]
                    c.create_rectangle(*xy((a,b)),*xy((a+w,b+h)),
                                       outline=GOLD if selected else ARMY_COLOURS[self.side],width=2 if selected else 1)
                continue
            x,y=xy(p)
            outline='#e1d9bf'
            w=strategy.status(self)
            if w:outline=TEAL if j in self.game.friendly_bases else RED if j in getattr(self.game,'enemy_bases',()) else SOFT
            if self.kind=='突擊':outline=(TEAL if self.side else RED) if j in self.assault_bases else LINE
            if self.kind=='總攻':
                outline=(TEAL if self.side else RED) if ('攻城',j) in self.attack_choices else LINE
            if self.kind in ('撤退','大撤退'):outline=ARMY_COLOURS[self.side] if j in self.retreat_choices else LINE
            if self.three_armies and outline!=LINE:
                outline=ARMY_COLOURS[owners[j]] if j in owners else SOFT
            self.box(x-5,y-5,10,10,'#0e2529',GOLD if self.kind in ('守城','攻城','突擊','撤退','大撤退') and self.target==j else outline)
            if '本陣' in BASES[j]:self.text(x,y-11,BASES[j][:2],11,TEXT,True,'center')
        if self.kind=='守點':
            # Above fort textures, below soldiers and officer markers.
            for q in self.walks():self.box(*xy(q),scale,scale,GOLD)
        fire=self.fire_event()
        if fire:
            fx,fz,radius=fire['fire']
            x,y=xy((fx,fz))
            r=max(6,radius*scale)
            c.create_oval(x-r,y-r,x+r,y+r,outline=FLAME,width=2)
            self.text(max(155,min(x,370)),max(80,y-r-9),'火計',11,FLAME,True,'center')
        marches=supply_points(self.ai,self.side)
        if radar:radar.soldiers(self,marches)
        elif marches:
            draw_supply(c,((n,i,*xy(p)) for n,i,p in marches),(140,73,388,310))
        phases={v['owner']:('無雙蓄力' if v.get('native_charge') else v['phase'])
                for v in self.ai.status.get('skills',{}).values()
                if not v['sub'] and self.phase(v) and v['role']==self.game.roles.get(v['owner'])}
        markers={**self.ai.hidden,**self.game.units}
        if radar:
            # Keep the selected formation and player on top of a crowded stack.
            for k in (self.sel,0):
                if k in markers:markers[k]=markers.pop(k)
        for i in markers:
            p=self.ai.map_position(i,self.side)
            if p is None:continue
            x,y=xy(p)
            team=factions.native_side(i) if i and self.three_armies else (0 if i in ALLIES else 1)
            if team is None:continue
            color=GOLD if not i else ARMY_COLOURS[team]
            if i in self.ai.stagger:
                color=PURPLE
                c.create_oval(x-6,y-6,x+6,y+6,outline=PURPLE,width=2)
            elif i in phases:
                ring={'特殊技':'#72bdff','無雙蓄力':GOLD,'無雙':'#ff914c'}.get(phases[i],TEXT)
                c.create_oval(x-6,y-6,x+6,y+6,outline=ring,width=2)
            if i in self.ai.hidden:
                r=MELEE*scale
                c.create_oval(x-r,y-r,x+r,y+r,outline=TEAL,dash=(3,2))
            r=4 if not i or i in self.game.scene.commanders else 3
            blocked=self.kind=='護衛' and i!=self.sel and self.ai.guarding(i,self.side)
            if not radar or not radar.officer(self,i,x,y,team):
                c.create_oval(x-r,y-r,x+r,y+r,fill='#647879' if blocked else color,outline=DARK)
            if blocked:c.create_line(x-4,y+4,x+4,y-4,fill=SOFT,width=1)
            if i in candidates:c.create_oval(x-5,y-5,x+5,y+5,outline=RED,width=2)
            if mass:
                if i in self.mass_group:c.create_oval(x-5,y-5,x+5,y+5,outline=GOLD,width=2)
            elif i==self.sel:c.create_oval(x-8,y-8,x+8,y+8,outline=GOLD,width=2)
        if self.target is not None:
            t=self.target
            if self.kind=='總攻':t=self.attack_position(t)
            if self.kind in self.unit_commands:t=self.ai.map_position(t,self.side)
            if self.kind in ('攻城','守城','突擊','撤退','大撤退'):t=self.base_point(t)
            if t is not None:
                if self.kind=='守點':t=(t[0]+.5,t[1]+.5)
                x,y=xy(t)
                if self.kind=='隱藏':
                    r=MELEE*scale
                    c.create_oval(x-r,y-r,x+r,y+r,outline=GOLD,dash=(3,2))
                start=self.mass_center if mass else self.game.units.get(self.sel)
                if start and start!=t:c.create_line(*xy(start),x,y,dash=(4,4),fill=GOLD,arrow='last')
                c.create_oval(x-6,y-6,x+6,y+6,outline='#fff8c4',width=2)
                if self.kind=='偽報' and self.feint_point is not None:
                    a,b=xy(self.feint_point)
                    c.create_line(x,y,a,b,dash=(3,2),fill=PURPLE,width=2,arrow='last')
                    c.create_oval(a-5,b-5,a+5,b+5,outline=PURPLE,width=2)
        # A completed preparation stays on the original tile even after
        # the caster moves. Only mark the selected officer's own location.
        trap=self.trap_row(self.sel) if not mass else None
        if trap and schemes.valid_point(trap.get('point')):
            x,y=xy(trap['point'])
            name=trap['kind'][:2]
            color=FLAME if name=='火計' else GOLD
            if 145<=x<=383 and 78<=y<=305:
                c.create_oval(x-9,y-9,x+9,y+9,outline=color,dash=(2,2))
            self.text(max(155,min(x,370)),y-17 if y>=95 else y+17,name,11,color,True,'center')
        self.handlers.append((136,69,392,315,self.mapclick))
        if mass:
            if self.mass_center is not None:
                if self.kind=='總攻':hint='點選敵軍或敵據點' if self.target is None else '重疊時再點原處切換'
                else:hint='點選未交戰的本方據點' if self.target is None else '可改選未交戰的本方據點'
                self.text(225,323,hint,12,TEXT,False,'center')
                self.btn(317,313,72,21,'重選範圍',lambda:self.choose(self.kind),size=12)
            else:self.text(264,323,'點選圓心，圈選我軍部隊',12,TEXT,False,'center')
            return
        if self.kind in schemes.PREPARATIONS:
            hint='敵方主將進入據點或同一片森林時起火' if self.kind=='火計準備' else '敵方主將進入下方落石範圍時發動'
            self.text(264,323,hint,12,TEXT,False,'center')
            return
        if self.kind in schemes.KINDS:
            hint=('點選紅圈內敵將' if self.target is None else
                  '點地圖指定誘敵地點' if self.kind=='偽報' else '選好敵將後按施計')
            self.text(224,323,hint,12,TEXT,False,'center')
            self.btn(317,313,72,21,'重選敵將',lambda:self.choose(self.kind),size=12)
            return
        preview=strategy.preview(self)
        if preview:self.text(264,323,preview,12,GOLD,True,'center')
        elif known:=[i for i in self.ai.stagger if self.seen(i)]:
            j=max(known,key=lambda k:self.ai.stagger[k][0])
            left,reduction,kind=self.ai.stagger[j]
            text=f'{shortname(j)} {self.debuff(j)} {left/FPS:.1f}秒'
            if reduction:text+=f'　攻防 −{reduction:g}%'
            elif kind=='詐謀':text+='　詐謀'
            if len(known)>1:text+=f'　共{len(known)}隊'
            self.text(264,323,text,12,PURPLE,True,'center')
        elif self.kind in ('觀戰','軍情') or self.sel is None:
            label=ARMY_LABELS[self.side] if self.side else '我軍'
            self.text(264,323,'再點部隊或空白處取消選取' if self.sel is not None else '點選'+label+'部隊查看戰況',12,TEXT,False,'center')
        elif self.kind=='移動':self.text(264,323,'點部隊看戰況，點空地移動',12,TEXT,False,'center')
        elif self.kind=='突擊':self.text(264,323,'點選敵方據點突擊',12,TEAL if self.side else RED,True,'center')
        elif self.kind=='撤退':self.text(264,323,'點選未交戰的本方據點' if self.retreat_choices else '暫無可撤往的據點',12,ARMY_COLOURS[self.side],True,'center')
        elif self.kind=='守點' and self.walks():self.text(264,323,'點擊地圖選擇位置　點金色城牆可登城',12,TEXT,False,'center')
        else:self.text(264,323,'點選部隊或據點' if self.kind in ('護衛','敵將','攻城','守城') else '點擊地圖選擇位置',12,TEXT,False,'center')
    def mapclick(self,x,y):
        p=self.map_world(x,y)
        watch=strategy.observer(self)
        if watch or self.kind in ('軍情','移動',*schemes.PREPARATIONS):
            # Select only friendly markers actually drawn on this map.
            dots=[(distance(pos,p),i) for i in self.troops
                  if (pos:=self.ai.map_position(i,self.side)) is not None]
            if dots and min(dots)[0]*self.scale<=(12 if watch or self.kind=='軍情' else 6):
                self.inspect(min(dots)[1])
                return
            if watch or self.kind in ('軍情',*schemes.PREPARATIONS):return self.clear_selection()
            if self.sel is None:return
        if self.kind=='撤退' or (self.kind=='大撤退' and self.mass_center is not None):
            j=min(FORTS,key=lambda i:self.site_distance(i,p),default=None)
            if j is not None and self.site_distance(j,p)<=13:self.settarget(j)
            else:
                self.target=None
                self.notify('請點選未交戰的本方據點')
            return
        if self.kind in self.mass_orders:
            if self.mass_center is None:
                self.mass_center=self.circle_point(x,y)
                self.target=None
            else:self.pick_attack_target(p)
            return
        if self.kind in schemes.KINDS:
            if self.kind=='偽報' and self.target is not None:
                self.feint_point=position(p)
                if not land(*self.feint_point):
                    self.feint_point=None
                    self.notify('請點選可通行的地面')
                return
            dots=[(distance(pos,p),i) for i in self.scheme_targets()
                  if (pos:=self.ai.map_position(i,self.side)) is not None]
            if dots and min(dots)[0]*self.scale<=10:return self.settarget(min(dots)[1])
            pos=self.ai.map_position(self.sel,self.side)
            if pos is not None and distance(pos,p)*self.scale<=6:return self.clear_selection()
            self.settarget(None)
            return
        if self.kind in ('待機','解除隱藏','突擊準備'):return self.clear_selection()
        if self.kind in ('敵將','護衛'):
            ids=[i for i in (self.opponents if self.kind=='敵將' else self.troops) if self.seen(i) and i!=self.sel and i not in self.ai.hidden]
            self.target=min(ids,key=lambda i:distance(self.ai.map_position(i,self.side),p),default=None)
            if self.target is not None and distance(self.ai.map_position(self.target,self.side),p)*self.scale>15:self.target=None
            if self.target is None:
                pos=self.ai.map_position(self.sel,self.side)
                if pos is not None and distance(pos,p)*self.scale<=6:return self.clear_selection()
            if self.kind=='護衛':self.settarget(self.target)
        elif self.kind=='突擊':
            j=min(FORTS,key=lambda i:self.site_distance(i,p),default=None)
            self.target=j if j in self.assault_bases and self.site_distance(j,p)<=13 else None
            if self.target is None:self.notify('突擊只能選敵方據點')
        elif self.kind in ('攻城','守城'):
            self.target=min(FORTS,key=lambda i:self.site_distance(i,p))
            if self.three_armies and self.target not in self.site_choices():
                self.notify('攻城只能選敵方據點' if self.kind=='攻城' else '守城只能選本方據點')
        elif self.kind not in ('待機','解除隱藏','突擊準備'):
            self.target=validpoint(p)
            if self.kind=='守點':
                self.target=wall_targets.pick(self.walks(),p,self.target)
if __name__=='__main__':
    try:
        menu=Menu()
        # The recording mirror only reads this menu's canvases. A capture
        # problem must never interrupt hotkeys or the command loop.
        try:
            import subprocess
            subprocess.Popen([sys.executable,'-B',str(HERE/'src'/'obs_hud.py'),str(menu.handle)],
                             cwd=str(HERE),creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW)
        except OSError as exc:
            log('OBS mirror unavailable: '+str(exc))
        try:menu.root.mainloop()
        finally:
            menu.end_follow()
            if menu.game:menu.game.restore_approaches()
    except Exception:log(traceback.format_exc())
