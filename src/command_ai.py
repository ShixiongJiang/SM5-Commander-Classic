"""F6 / F7 orders and automatic plans for native single-player formations."""
import actor_layout as slots_tc
from orders import *
import fancheng_defense
from factions import opponents_of, enemies_bases, cpu_side, rivals
from campaign import ROLES
import json
from confusion import FPS,send_signal
from command_points import Points,UNIT,order_cost,MASS_COST,guandu_income_side,commander_leadership,site_bonuses
from advisers import assignments as army_advisers
from strategy_points import StrategyPoints
from order_notices import OrderFeed,announce
import strategy_orders
import capture_recheck
import march_contact
import guard_routing
from vision import MELEE,clear_path,ranges,FORTS_OFFSET,FORT_SIZE,revealed_unit
from base_recovery import retreat_owners
from field_orders import IDLE_RADIUS,WAIT as GUARD_WAIT,PREPARE,assault_origin
from personality import order_trait,outdoor_assault

def combat_status(b):
    # Two updates can have the same timestamp and length. Compare the
    # actual bytes. Recheck battle identity and the clock on every poll.
    try:
        data=(HERE/'combat.json').read_bytes()
        if getattr(b,'_status_bytes',None)!=data:
            b._status_snapshot=json.loads(data)
            b._status_bytes=data
        state=b._status_snapshot
        if (state.get('enabled') and state['pid']==b.pid and state['scenario']==b.scene.index
              and state['battle']==b.roster-0x2b8 and -60<=b.frame-state['frame']<=180):
            return state
    except (OSError,KeyError,ValueError,TypeError):pass
    return {}

def withdrawal(i,base,point=None):
    # The last word selects a terrain layer, not retreat speed. All 520
    # fort centres are single-layer. Recovery steps use the primary grid too.
    return waypoint(i,*(point or FORTS[base]))

class Controller:
    def __init__(self,b):
        self.b=b
        self.states={}
        self.plans={}
        self.targets={}
        self.guard_acks={}
        self.guard_routes={}
        self.identities={i:b.roles[i] for i in b.units if native_side(i) is not None and i in b.roles}
        self.sides={i:native_side(i) for i in self.identities}
        self.start_collapsed=False
        self.jobs=deque()
        self.order_feed=OrderFeed()
        self.last=''
        self.inflight=None
        self.capture_checks={}
        self.marches={}
        self.assignments=dict(getattr(getattr(b,'scene',None),'escorts',{}))
        self.player_followers=tuple(i for i,parent in self.assignments.items() if parent==0)
        self.player_review=0
        self.hidden={}
        self.busy=set()
        self.stagger={}
        self.controls={}
        self.intercepts={}
        self.forced={}
        self.releasing={}
        self.refresh_after=0
        self.strategy_pending={}
        self.trap_requests={}
        self.strategy_notice=None
        self.news='軍令已連接　點選武將與目標'
        self.frame=getattr(b,'frame',0)
        self.status={}
        self.strategy_mode=None
        self.check_after=self.think_after=self.move_after=0
        self.deployment={}
        self.offensive=None
        self.yellow_offensive=None
        self.manual=set()
        self.story=None
        self.story_control=None
        if getattr(b,'channel',None) and hasattr(b,'start'):
            from story_ai import Story
            from story_control import StoryControl
            self.story_control=StoryControl(b)
            if b.scene.index==231:
                b.fan_defense=fancheng_defense.CastleDefense(b.scene)
            story=Story(b.scene)
            if story.launch or story.reserves:self.story=story
        self.storm_intent={}
        self.relief={}
        self.help_after={}
        self.unseen={}
        self.settling={}
        self.revealed={}
        self.script_contacts_seen=set()
        self.cover_checked={}
        self.sight=None
        self.last_check=None
        self.signals=[]
        self.used=set()
        self.retiring={}
        self.retreat_paths={}
        self.gate_wait={}
        self.failed_retreats={}
        self.retreat_launch={}
        self.assaults={}
        self.preparations={}
        self.halted=set()
        self.published_assaults=None
        self.detours={}
        self.token=combat_status(b).get('token') if hasattr(b,'session') and hasattr(b,'frame') else None
        self.advisers=army_advisers(getattr(b,'scene',None))
        limited=isinstance(b,Bridge) or getattr(b,'limit_orders',False)
        self.side_count=3 if three_way(b) else 2
        self.strategy_points=StrategyPoints(HERE/'strategy-points.json' if limited else None,
                                            getattr(b,'session',''),self.token if self.frame else None,
                                            sides=self.side_count,bridge=b)
        self.points=None
        self.site_income=None
        if limited:
            self.points=Points(HERE/'command-points.json',b.session,self.frame,self.token if self.frame else None,sides=self.side_count)
            self.update_points()
        self.restore_retreats()
        if self.frame:self.refresh_sight()
        # One-use state handoff from the previous menu during an in-battle update.
        handoff=HERE/'panel-state.json'
        if handoff.is_file():
            state=json.loads(handoff.read_text('utf8'))
            handoff.unlink()
            if state['session']==b.session and abs(time.time()-state['when'])<20:
                self.start_collapsed=state.get('collapsed',False)
                self.states.update({int(i):s for i,s in state['states'].items() if int(i) in b.units})
                for i,goal in state.get('targets',{}).items():
                    if int(i) in b.units:self.targets[int(i)]=tuple(goal)
                self.manual.update(self.states)
    def update_points(self):
        token=self.token if self.frame and self.status.get('token')==self.token else None
        self.strategy_points.tick(self.status.get('frame',self.frame),
                                  self.status.get('advisers') if token else None,token)
        if self.points:
            self.points.reconcile(self.jobs)
            self.points.slow_side=guandu_income_side(self.b)
            if self.site_income is None:self.site_income=site_bonuses(getattr(self.b,'scene',None))
            owned=tuple(bases_for(self.b,side) for side in range(self.side_count))
            bonuses=[sum(self.site_income.get(j,0) for j in bases) for bases in owned]
            self.points.tick(self.frame,commander_leadership(self.b),tuple(map(len,owned)),
                             self.token if self.frame else None,bonuses=bonuses)
    def story_block(self,i):
        if i in getattr(self,'player_followers',()):return '玩家部隊自動隨行作戰'
        guard=getattr(self,'story_control',None)
        return guard.reason(self.b,i) if guard else ''
    def sync_story_control(self):
        if self.story_control:self.story_control.sync(self)
        castle=getattr(self.b,'fan_defense',None)
        if castle:castle.update(self.b,self.b.start-slots_tc.STAGE,self.b.frame)
    def order_allowed(self,side,i=None,cost=1):
        if i in self.stagger or self.story_block(i):return False
        if self.points is None:return True
        self.points.reconcile(self.jobs)
        return self.points.can(side,i,cost)
    strategy_allowed=strategy_orders.allowed
    strategy_targets=strategy_orders.targets
    strategy_block=strategy_orders.block
    @staticmethod
    def mass_radius():
        return 6.0

    def mass_enabled(self,side):
        if side==0:return True
        if side!=1 or getattr(self,'panel_request',None)=='人機':return False
        mode=self.status.get('war',{}).get('mode') or self.strategy_mode
        return mode in ('雙人','原軍令')

    def mass_allowed(self,side=0):
        if not self.mass_enabled(side):return False
        if self.points is None:return True
        self.points.reconcile(self.jobs)
        return self.points.available(side)>=MASS_COST*UNIT

    def retreat_snapshot(self,side,status=None,*,handoff=False):
        # A missing sample postpones queued/active orders. A complete sample
        # with no safe forts really does mean the withdrawal must stop.
        state=self.status if status is None else status
        live=isinstance(self.b,Bridge) and self.frame
        if live and 'fighting_bases' not in state:return None
        safe=set(bases_for(self.b,side)).difference(state.get('fighting_bases',()))
        if 'retreat_owners' in state:
            owners=state['retreat_owners']
            if owners is None:return None
            safe={j for j in safe if owners.get(str(j),owners.get(j))==side}
        elif 'base_recovery' in state and side!=2:
            # Legacy reports omit native yellow sites. Never infer that a
            # yellow garrison is available to the red commander.
            report=state['base_recovery']
            safe={j for j in safe if (row:=report.get(str(j),report.get(j)))
                  and row.get('side')==side and row.get('counter',0)>0}
        if live and (handoff or 'retreat_owners' not in state):
            # The native queue may open between combat publications.
            buf=self.b.read(self.b.roster-0x2b8+FORTS_OFFSET,20*FORT_SIZE)
            owners=retreat_owners(self.b.scene,buf)
            if owners is None:return None
            safe={j for j in safe if owners.get(j)==side}
        return safe

    def retreat_sites(self,side,status=None):
        return self.retreat_snapshot(side,status) or set()

    def mass_preview(self,center,radius,side=0,base=None):
        if (not self.mass_enabled(side) or center is None or radius!=self.mass_radius()
                or not all(0<=v<96 for v in center)):return {}
        b=self.b
        if base is not None and base not in self.retreat_sites(side):return {}
        if hasattr(b,'read'):
            from story_ai import players
            human=players(b)
            if human is None:return {}
        else:human=set()
        linked=getattr(getattr(b,'scene',None),'linked',{})
        inactive=getattr(self.sight,'inactive',())
        withdrawing=getattr(self.sight,'withdrawing',())
        result={}
        for i in army(side):
            parent=linked.get(i)
            if (i<2 or i>=60 or i in human or i not in b.units
                    or parent in b.units or parent in self.hidden
                    or self.side(i)!=side or b.roles.get(i)!=self.identities.get(i)
                    or i in self.hidden or i in self.busy or i in self.stagger
                    or i in inactive or i in withdrawing or i in self.retiring
                    or self.story_block(i) or not self.can_retreat(i) or distance(b.units[i],center)>radius):continue
            if base is not None and not fancheng_defense.permits(b,i,'撤退',base):continue
            result[i]=base
        return result

    def mass_attack_targets(self,side=0):
        """Tag targets because squad and garrison numbers can coincide."""
        if not self.mass_enabled(side):return ()
        b=self.b
        troops=(('敵將',i) for i in hostile_army(b,side) if 2<=i<60 and i in b.units
                 and i not in self.hidden and b.roles.get(i) is not None
                and self.identities.get(i)==b.roles.get(i) and self.visible(i,side))
        posts=(('攻城',j) for j in FORTS if j in enemies_bases(b,side))
        return (*troops,*posts)

    def _cannot_attack(self,i,status):
        return (self.story_block(i) or i in self.retiring or i in self.stagger or i in self.hidden or i in self.controls
                or i in getattr(self.sight,'inactive',()) or i in getattr(self.sight,'withdrawing',())
                or i in status.get('retreat_speed',{}).get('owners',())
                or any(k in status.get('retreat_preparing',{}) for k in (i,str(i)))
                or strategy_orders.blocked(self,status,i))

    def mass_attack_preview(self,center,radius,side=0,target=None):
        if (not isinstance(center,(list,tuple)) or len(center)!=2 or
                not all(type(v) in (int,float) and 0<=v<96 for v in center)):return {}
        if target is not None and target not in self.mass_attack_targets(side):return {}
        # Use the same formation heads, player exclusions and radius as 大撤退.
        return {i:target for i in self.mass_preview(center,radius,side)
                if not self._cannot_attack(i,self.status)
                and (target is None or fancheng_defense.permits(self.b,i,*target))}

    def mass_attack(self,center,radius,side=0,target=None):
        require(self.mass_enabled(side),'觀戰模式不可下令')
        if isinstance(self.b,Bridge):
            self.b.refresh()
            self.refresh_sight()
        require(target in self.mass_attack_targets(side),'請選擇可見敵軍或敵方據點')
        self.sync_story_control()
        selected=self.mass_attack_preview(center,radius,side,target)
        if isinstance(self.b,Bridge):
            now=combat_status(self.b)
            require(side!=1 or now.get('war',{}).get('mode')!='人機','觀戰模式不可下令')
            selected={i:target for i in selected if not self._cannot_attack(i,now)}
        require(selected,'圈內無可進攻的部隊')
        require(self.mass_allowed(side),f'總攻需要 {MASS_COST} 軍令')
        kind,dest=target
        # Build ordinary attacks, preserving manual siege intent and all
        # per-unit cleanup. Only the first successful dispatch pays the group.
        jobs=[]
        for i in selected:
            self.order(i,kind,dest,side,automatic=True)
            self.manual.add(i)
            if kind=='攻城':self.storm_intent[i]=(kind,dest)
            jobs.append(self.jobs[-1])
        if self.points:self.points.reserve_mass(jobs,('總攻',target))
        label=BASES[dest] if kind=='攻城' else shortname(dest)
        self.news=f'總攻　{len(jobs)} 隊 → {label}'
        if isinstance(self.b,Bridge):
            self.trace_order(jobs[0][0],f'總攻 排隊 {kind}={dest} units={list(selected)}')
        return selected

    def _mass_job(self,i,base):
        # A closed exit provisionally produces a local hold. Keep the
        # destination until dispatch so a reopened gate or capture still
        # changes the outcome. Do this before reserving the job by identity.
        for index,job in enumerate(self.jobs):
            if job[0]!=i:continue
            if job[1][3]==5 and job[-1] is None:
                job=(*job[:-1],base)
                self.jobs[index]=job
            return job
        raise RuntimeError('Missing mass retreat job')

    def mass_retreat(self,center,radius,side=0,base=None):
        require(self.mass_enabled(side),'觀戰模式不可下令')
        require(base in FORTS and base in bases_for(self.b,side),'請選擇本方據點')
        require(base in self.retreat_sites(side),'目的地交戰中或已易手，請另選據點')
        self.sync_story_control()
        selected=self.mass_preview(center,radius,side,base)
        require(selected,'圈內無可撤退的部隊')
        require(self.mass_allowed(side),'大撤退需要 3 軍令')
        jobs=[]
        # Snapshot membership at confirmation. Ordinary cancellation, plan
        # cleanup and native acknowledgement still run for each formation.
        for i in selected:
            self.manual.add(i)
            self.order(i,'撤退',base,side,automatic=True)
            jobs.append(self._mass_job(i,base))
        if self.points:self.points.reserve_mass(jobs,('大撤退',base))
        blocked=sum(job[1][3]==5 for job in jobs)
        self.news=f'大撤退　待撤 {len(jobs)-blocked} 隊 → {BASES[base]}'
        gates=sum(job[1][3]==5 and '回防城門' in job[2] for job in jobs)
        if gates:self.news+=f'　{gates} 隊回防城門'
        if blocked>gates:self.news+=f'　無路 {blocked-gates} 隊原地防守'
        if isinstance(self.b,Bridge):
            self.trace_order(jobs[0][0],f'大撤退 排隊 base={base} units={list(selected)} blocked={blocked}')
        return len(jobs)

    def side(self,i):
        return self.sides.get(i,native_side(i))
    def posture(self,i):
        r=self.status.get('postures',{}).get(str(i),{})
        if (not r or not self.token or self.status.get('token')!=self.token
                or not -FPS<=self.b.frame-self.status['frame']<=FPS
                or (r.get('command_side',r['team']),r['role'])!=(self.side(i),self.b.roles.get(i))):return {}
        return r
    def origin_valid(self,i,r):
        # Read both the last field sample and the live leader. A unit can
        # cross the edge of a base within the usual stationary tolerance.
        if not r.get('origin_ok'):return False
        if self.sight:
            if i in self.sight.inactive:return False
            q=next((q for q in self.sight.units.get(i,()) if not q.sub and q.role==r['role']
                    and q.team==self.side(i)),None)
            if not q:return False
            x,z=q.x,q.z
        else:
            if hasattr(self.b,'sight') or i not in self.b.units:return False
            x,z=self.b.units[i]
        x,z=1000*x,1000*z
        if hypot(x-r['point'][0],z-r['point'][1])>IDLE_RADIUS:return False
        site=self.b.scene.base_at(x,z)
        if site!=r['site']:return False
        side=self.side(i)
        owner=side if site in bases_for(self.b,side) and site not in enemies_bases(self.b,side) else None
        return assault_origin(r['role'],side,site,owner)
    def prepare_block(self,i):
        r=self.posture(i)
        if not r:return '等待戰場同步後再準備突擊'
        if not r.get('general'):return '突擊準備須由具名武將率隊'
        if not r.get('healthy'):return '主將體力須高於60%才能準備突擊'
        if r['combat']:return '全隊須先脫戰，請檢查隨軍小隊與射擊台'
        if r['surge_end']>self.b.frame:return '突擊加成尚未結束'
        if not self.origin_valid(i,r):
            return '須在己方據點或野外準備突擊' if outdoor_assault(r['role']) else '須在己方據點內準備突擊'
        if i in self.preparations or i in self.assaults:return '已在準備或突擊中'
        if (not r.get('eligible') or i in self.stagger or i in self.retiring
                or i in self.hidden or self.hiding(i) or i in self.busy
                or (self.inflight and self.inflight[0]==i)
                or (self.sight and i in self.sight.inactive)):
            return '部隊暫時無法準備突擊'
        return ''
    def assault_ready(self,i):
        r=self.posture(i)
        if (r.get('phase')!='prepare' or tuple(r['order'])!=self.preparations.get(i)
            or not r.get('healthy') or not r.get('ready') or self.b.frame-r['since']<r['prepare'] or i in self.assaults or
            i in self.stagger or i in self.retiring or i in self.hidden or i in self.busy
            or (self.inflight and self.inflight[0]==i)):return False
        return r.get('eligible',False) and self.origin_valid(i,r)
    def assault_site(self,base,side):
        return base in FORTS and base in enemies_bases(self.b,side) and base not in bases_for(self.b,side)
    def sync_assaults(self):
        if not self.token:return
        orders={**self.preparations,**self.assaults}
        key=(self.token,tuple(sorted(orders.items())))
        if key==self.published_assaults:return
        try:
            tmp=HERE/'assault.tmp'
            tmp.write_text(json.dumps(dict(token=self.token,orders=orders)),'utf8')
            tmp.replace(HERE/'assault.json')
            self.published_assaults=key
        except OSError:self.news='突擊狀態未傳達，正在重試'
    def advance_preparation(self,i):
        order=self.preparations.get(i)
        if not order:return
        r=self.posture(i)
        if not r:return
        if tuple(r['order'])!=order:
            if self.frame-order[3]<=2*FPS:return
        elif r['phase']=='prepare':
            self.states[i]='突擊就緒' if r['ready'] else '突擊準備中'
            return
        self.preparations.pop(i,None)
        self.plans.pop(i,None)
        self.states[i]='突擊準備中斷'
        self.news=shortname(i)+' 突擊準備中斷　'+(self.prepare_block(i) or '請重新準備')
    def advance_assault(self,i,base):
        order=self.assaults.get(i)
        if not order:return
        r=self.posture(i)
        phase=r['phase'] if tuple(r.get('order',()))==order else ''
        routed=(self.sight and i in self.sight.inactive) or i in self.status.get('retreat_speed',{}).get('owners',())
        native=base<PREPARE
        scripted=self.story and i in self.story.marching
        if not routed and (native or base in FORTS and base not in bases_for(self.b,order[0])):
            # Ownership can be temporarily unavailable during a capture.
            if not native and base not in enemies_bases(self.b,order[0]) and phase not in ('hold','engage','cancel'):return
            # A missing report is not a stop command. The field still owns
            # the order and checks its identity, destination and contact.
            if not r or phase=='march' or not phase and self.frame-order[3]<=2*FPS:return
        waiting=phase=='engage' and not routed and base not in bases_for(self.b,order[0])
        halted=i in self.halted
        if not waiting:
            self.plans.pop(i,None)
            self.assaults.pop(i,None)
            self.halted.discard(i)
            if scripted:self.story.marching.discard(i)
        if routed:
            self.states[i]='撤離中，結束突擊'
            return
        if (self.story_block(i) or scripted and phase not in ('engage','hold')):
            # Invalid or interrupted authorisations cannot rewrite a story route.
            self.states[i]='劇情行軍'
            return
        if halted:
            if not waiting:self.states[i]='突擊接戰，原地防守' if phase=='hold' else '原地防守'
            return
        if waiting:self.halted.add(i)
        # First contact consumes the march. Do not resume after the fight.
        point=self.b.units[i]
        if self.sight:
            leader=next((q for q in self.sight.units.get(i,()) if not q.sub and q.role==order[1]),None)
            if leader:point=(leader.x,leader.z)
        if waiting:label='抵達敵據點，準備接戰' if r.get('encounter')=='據點' else '遇敵停步，準備接戰'
        else:label='突擊接戰，原地防守' if phase=='hold' else '突擊結束，原地防守'
        self.trace_order(i,label+' '+r.get('encounter',''))
        self.enqueue(i,hold(i,*validpoint(point)),label,front=True)
    def can_ambush(self,i):
        side=self.side(i)
        protected=getattr(self.b.scene,'bosses',()) if side else self.b.scene.protected
        return (i in army(side) and i not in protected and i not in self.stagger and
                (i<36 or i in self.b.scene.extra) and self.b.roles.get(i) in ROLES)
    def cover(self):
        # A short lease covers the actual formation; no removal or respawn.
        return {i:self.identities[i] for i in self.hidden if
                i in self.b.units and i in army(self.side(i)) and i in self.identities and self.identities[i]==self.b.roles.get(i)}
    def sync_cover(self):
        cover=self.cover()
        if not self.token or (not cover and not getattr(self,'published_cover',None)):return
        stamp=(self.token,self.frame,cover)
        if getattr(self,'published_cover',None)==stamp:return
        try:
            tmp=HERE/'concealed.tmp'
            tmp.write_text(json.dumps(dict(token=self.token,frame=self.frame,active=cover,
                                 teams={i:self.side(i) for i in cover})),'utf8')
            tmp.replace(HERE/'concealed.json')
            self.published_cover=stamp if cover else None
        except OSError:
            self.news='潛伏狀態未傳達'
    def refresh_sight(self):
        self.sight=self.b.sight() if hasattr(self.b,'sight') else None
        if self.sight:
            if three_way(self.b):
                self.sight.rivals=rivals(self.b)
                self.sight.relations=getattr(self.b,'relations',4)
            routed=set(self.retiring).union(getattr(self,'status',{}).get('retreat_speed',{}).get('owners',()))
            routed.update(int(k) for k,deadline in getattr(self,'status',{}).get('retreat_preparing',{}).items()
                          if deadline>self.frame)
            if routed:self.sight.exclude_retreats(self.b.scene,routed)
    def visible(self,i,side):
        if i==0:return side==0
        if i not in self.b.units:return False
        if i in army(side):return True
        if i not in hostile_army(self.b,side):return False
        if i in self.hidden:return False
        if revealed_unit(self,i,side):return True
        if not self.frame or not hasattr(self.b,'sight'):return True
        return bool(self.sight and (self.sight.observer(i,observer_side=side) if three_way(self.b) else self.sight.observer(i)))
    def map_position(self,i,side):
        if not self.visible(i,side):return None
        if i in hostile_army(self.b,side) and self.frame and self.sight:
            public=revealed_unit(self,i,side)
            if public:return public.x,public.z
            return self.sight.location(i,observer_side=side) if three_way(self.b) else self.sight.location(i)
        return self.b.units.get(i)
    def spotter(self,i,point=None,height=None,concealed=False):
        if self.sight is None:return '視野確認中'
        if point is None:
            if not any(q.team==self.side(i) and q.role==self.identities.get(i)
                       for q in self.sight.units.get(i,())):return '視野確認中'
            watch=self.sight.observer(i,concealed)
        else:
            watch=self.sight.spotted(self.side(i),point,height,concealed)
        if watch is None:return ''
        who=watch.owner
        if who>=60:return BASES.get(who-60,'敵方據點')+'守軍'
        return shortname(who) if self.visible(who,self.side(i)) else '對方小隊'
    def watch(self,i):
        return self.spotter(i,concealed=i in self.hidden)
    def hiding(self,i):
        return self.plans.get(i,(None,))[0]=='隱藏'
    def trace_order(self,i,reason):
        if not hasattr(self.b,'session'):return
        try:log(f'Order state {self.b.session} {shortname(i)} frame={self.frame} {reason}')
        except OSError:pass
    def cancel_hide(self,i):
        self.cover_checked.pop(i,None)
        if self.hiding(i):self.plans.pop(i)
        self.unseen.pop(i,None)
        self.settling.pop(i,None)
        self.revealed.pop(i,None)
        if self.hidden.pop(i,None) is not None:self.sync_cover()
    def vision_text(self,i):
        rule=order_trait(self.identities.get(i))
        if i in self.revealed:
            left=max(0,self.revealed[i]+rule.exposure*FPS-self.frame)
            return '已暴露　原地待敵　近戰出擊 %.1f秒'%(left/FPS)
        if i in self.hidden:
            if self.states.get(i)=='等待確認視野':return '隱藏中　等待確認視野'
            return '隱藏中　一般正面 2.5 格　留意眼力'
        if i in self.unseen:return '隱藏準備 %.1f秒'%((self.unseen[i]+rule.hide*FPS-self.frame)/FPS)
        if i not in self.b.units:return ''
        seen=self.watch(i)
        if seen=='視野確認中':return seen
        if seen:return '已被'+seen+'發現'
        return '未被發現'
    def restore_retreats(self):
        if not self.token:return
        try:
            state=json.loads((HERE/'retreat.json').read_text('utf8'))
            if state['token']!=self.token or state['frame']>self.frame:return
            self.used.update(state['used'])
            for i,role in self.identities.items():
                key=role_key(i,role)
                base=state['active'].get(str(key))
                if key in self.used and base in FORTS and state.get('teams',{}).get(str(key),0)==self.side(i):
                    self.track(i,base)
                    self.states[i]='撤往'+BASES[base]
        except (OSError,ValueError,KeyError,TypeError):pass
    def save_retreats(self):
        if not self.token:return
        active={role_key(i,self.identities[i]):base for i,(base,_,_) in self.retiring.items() if i in self.identities}
        teams={role_key(i,self.identities[i]):self.side(i) for i in self.retiring if i in self.identities}
        doc=dict(token=self.token,frame=self.frame,used=sorted(self.used),active=active,teams=teams)
        try:
            tmp=HERE/'retreat.tmp'
            tmp.write_text(json.dumps(doc),'utf8')
            tmp.replace(HERE/'retreat.json')
        except OSError:
            self.news='撤退記錄暫存失敗'
    def track(self,i,base,route=None):
        if route:self.detours[i]=route
        else:self.detours.pop(i,None)
        self.plans[i]=['撤退',base]
        self.retiring[i]=(base,self.frame,self.b.units.get(i))
    def stop_retreat(self,i):
        self.retreat_paths.pop(i,None)
        self.gate_wait.pop(i,None)
        self.detours.pop(i,None)
        self.retreat_launch.pop(i,None)
        if i in self.retiring:
            self.retiring.pop(i)
            self.save_retreats()
    def can_retreat(self,i):
        # A previous retreat never consumes eligibility. The history in
        # retreat.json remains readable by an already running combat helper.
        return (i in self.identities and i not in self.stagger and not any(j[0]==i and j[-1] is not None for j in self.jobs)
                and not (self.inflight and self.inflight[0]==i and self.inflight[-1] is not None))
    def can_redirect(self,i,base):
        return self.retiring.get(i,(None,))[0]!=base or bool(i in self.detours and self.detours[i].stopped)
    def retreat_wait(self,i):
        deadlines=self.status.get('retreat_preparing',{})
        return max(0,deadlines.get(str(i),deadlines.get(i,0))-self.frame)
    def withdraw(self,i,base,route=None):
        if route and route.stopped:
            from retreat_control import cancel_retreat
            return cancel_retreat(self,i,gate=route.gate_hold,base=base)
        role=self.identities[i]
        cmd=withdrawal(i,base,route.point if route else None)
        label='撤往'+BASES[base]
        if route and route.gate_hold:label+=' 城門待通'
        elif route and route.point!=FORTS[base]:label+=' 迂迴中'
        self.plans[i]=['撤退',base]
        def accepted():
            self.used.add(role_key(i,role))
            if self.plans.get(i)==['撤退',base] and self.identities.get(i)==role:
                self.track(i,base,route)
            self.save_retreats()
        self.enqueue(i,cmd,label,accepted,front=route is None,base=base)
    def advance_retreat(self,i,base):
        from retreat_control import advance_retreat
        return advance_retreat(self,i,base)
    def retryable(self):
        """Keep the same callbacks and hidden units while the game handles a scene event."""
        b=self.b
        if not b.current():return False
        frame=ints(b.read(0x768110,4) or pack(0))[0]
        if frame<self.frame:return False
        if b.channel and b.channel.word(0x75d550)!=b.channel.manager:return False
        return True
    def goal(self,cmd):
        if cmd[0]==220 and cmd[3] in (3,7) and cmd[4]==1:
            target=cmd[5]
            return (target,self.b.roles.get(target),cmd[3]==3)
    def valid_goal(self,goal,side=0,*,accepted=False):
        if goal is None:return True
        target,role,enemy=goal
        # Visibility is checked on selection and dispatch. An acknowledged
        # named attack follows the same live officer through a withdrawal.
        return (target in self.b.units and (not enemy or accepted or self.visible(target,side)) and self.b.roles.get(target)==role
                and target in (hostile_army(self.b,side) if enemy else army(side)))
    def guarding(self,i,side,*,ignore=None):
        """A 護衛 destination cannot itself be guarding another unit."""
        b=self.b
        roster=army(side)
        if i not in roster or i not in b.units or i in self.stagger:return False
        # Include both F6/F7 drafts already sent to the queue and commands
        # the game is currently consuming. An enemy attack has goal[2]=True.
        for job in (*self.jobs,self.inflight):
            if not job or job is ignore or job[0]!=i or job[8]!=side or b.roles.get(i)!=job[6]:continue
            goal=job[7]
            if goal and not goal[2] and self.valid_goal(goal,side):return True
        # Combat status supplies actual native orders, including story/CPU
        # escorts. combat_status already matched the battle and frame.
        live=self.status.get('guard_orders')
        if live is not None:
            j=live.get(str(i),live.get(i))
            if j in roster and j in b.units and j!=i:
                nearby=self.status.get('nearby',{})
                if all(str(k) not in nearby or nearby[str(k)][0]==b.roles.get(k)
                       for k in (i,j)):return True
        goal=self.targets.get(i)
        if not goal or goal[2] or self.identities.get(i)!=b.roles.get(i):return False
        if not self.valid_goal(goal,side):return False
        # Acknowledgement may beat the next native snapshot. Once it has
        # caught up, a scripted replacement takes priority over old UI text.
        return (live is None or i in self.stagger or goal[0] in self.stagger
                or i in self.guard_acks and self.status.get('frame',0)<=self.guard_acks[i]+FPS)
    def expire(self):
        b=self.b
        # Scenario reinforcements can reuse a departed officer's roster slot.
        for i,role in list(self.identities.items()):
            if i not in b.units or b.roles.get(i)!=role or i not in army(self.side(i)):
                from wall_assault import forget
                forget(self,i)
                self.cancel_hide(i)
                self.assaults.pop(i,None)
                self.preparations.pop(i,None)
                self.halted.discard(i)
                self.sides.pop(i,None)
                self.manual.discard(i)
                self.failed_retreats.pop(i,None)
                if self.story:self.story.cancel(i)
                self.relief.pop(i,None)
                self.stop_retreat(i)
                self.states.pop(i,None)
                self.targets.pop(i,None)
                self.plans.pop(i,None)
                self.identities.pop(i,None)
                self.marches.pop(i,None)
                self.unseen.pop(i,None)
        for i in b.units:
            if native_side(i) is not None and i not in self.hidden and i not in self.busy:
                self.identities[i]=b.roles.get(i)
                self.sides[i]=native_side(i)
        for i,goal in list(self.targets.items()):
            if self.valid_goal(goal,self.side(i),accepted=True):continue
            self.targets.pop(i,None)
            self.manual.discard(i)
            self.states[i]='目標已離場'
            if self.news=='已傳達　'+self.last and self.last.startswith(shortname(i)+' '):
                self.news=shortname(i)+' 的目標已離場'
    def enqueue(self,i,cmd,label,after=None,extras=None,wake=False,front=False,base=None):
        if i in self.stagger or self.story_block(i):return
        if self.intercepts.pop(i,None):self.forced.pop(i,None)
        name=shortname(i)
        self.capture_checks.pop(i,None)
        self.marches.pop(i,None)
        self.guard_routes.pop(i,None)
        data=(i,cmd,name+' '+label,after,extras,wake,self.identities.get(i),self.goal(cmd),self.side(i),base)
        self.targets.pop(i,None)
        self.guard_acks.pop(i,None)
        if front:self.jobs.appendleft(data)
        else:self.jobs.append(data)
        self.states[i]='待命令 · '+label
        self.news='待傳達　'+data[2]
    def order(self,i,kind,target,side=0,*,automatic=False,paid=False):
        b=self.b
        require(side in range(self.side_count) and (side!=2 or automatic)
                and self.side(i)==side and i in army(side) and i in b.units,'該部隊已退場')
        if not automatic or paid:self.sync_story_control()
        reason=self.story_block(i)
        require(not reason,reason)
        require(fancheng_defense.permits(b,i,kind,target),fancheng_defense.REASON)
        if kind in strategy_orders.KINDS:
            require(automatic==paid,'電腦施計必須支付策略點')
            if isinstance(b,Bridge):
                b.refresh()
                state=combat_status(b)
                require(self.token and state.get('token')==self.token and b.frame>=self.frame,
                        '等待戰場同步後再施計')
                self.frame,self.status=b.frame,state
                self.sync_story_control()
                self.refresh_sight()
                strategy_orders.sync(self)
                self.update_points()
            return strategy_orders.cast(self,HERE,i,kind,target,side,automatic=automatic)
        live=combat_status(b) if not automatic and isinstance(b,Bridge) else self.status
        require(not strategy_orders.blocked(self,live,i),
                '部隊受控中，暫時無法接受軍令')
        # AI decisions use their own faction wallet but must not mark units as
        # human-controlled. Script events and order upkeep stay automatic.
        if paid:
            require(automatic and cpu_side(side,self.status.get('war',{}).get('mode'))
                    and opponents_of(b,side)
                    and self.points is not None and i not in self.manual,'電腦指揮未啟用')
        billed=paid or not automatic
        counter=None
        if kind=='解除隱藏':
            require(self.hiding(i),'此隊未隱藏')
            if billed:require(self.order_allowed(side),'軍令不足')
            self.cancel_hide(i)
            if billed and self.points:
                self.points.spend_one(side)
                announce(self,side,i,kind)
            self.states[i]='解除隱藏'
            self.news=shortname(i)+' 解除隱藏'
            return
        if kind=='撤退':
            require(self.can_retreat(i),'正在傳達，請稍候')
            require(target in FORTS and target in bases_for(b,side),'請選擇本方據點')
            require(target in self.retreat_sites(side,live or self.status),'目的地交戰中或已易手，請另選據點')
            require(self.can_redirect(i,target),'已在撤往此據點')
        elif kind in ('敵將','護衛'):
            require(target in b.units and target!=i and target not in self.hidden,'請選擇在場的目標')
            if kind=='敵將' and target in army(side):
                require(not automatic,'目標無效')
                counter=strategy_orders.intercept(self,i,side,target,live)
                cmd=counter.command
                label='迎擊'+shortname(target)
            else:
                require(target in (hostile_army(b,side) if kind=='敵將' else army(side)),'目標無效')
                if kind=='敵將':require(self.visible(target,side),'目標不在視野內')
                else:require(not self.guarding(target,side),'目標正在護衛其他部隊，請另選友軍')
                cmd=attack(i,target) if kind=='敵將' else escort(i,target)
                label=('攻' if kind=='敵將' else '護')+shortname(target)
        elif kind=='突擊準備':
            reason=self.prepare_block(i)
            require(not reason,reason)
            cmd=hold(i,*validpoint(b.units[i]))
            label=kind
        elif kind=='突擊':
            require(isinstance(target,int) and self.assault_site(target,side),'突擊只能選一個敵方據點')
            require(self.assault_ready(i),'請先點突擊準備，等候就緒')
            cmd=capture(i,target)
            label='突擊'+BASES[target]
        elif kind in ('攻城','守城'):
            require(target in FORTS,'請選擇據點')
            if three_way(b):
                require(target in (enemies_bases(b,side) if kind=='攻城' else bases_for(b,side)),'據點陣營已變更')
            cmd=(capture if kind=='攻城' else guard)(i,target)
            label=kind[0]+BASES[target].replace('黃巾黨','敵').replace('討伐軍','我')
        elif kind in ('移動','守點','待機','隱藏'):
            if kind=='隱藏':
                require(self.can_ambush(i),'隱藏須由非劇情保護的武將率領')
                require(i not in self.revealed,'暴露期間無法重新隱藏')
            stay=kind=='待機' or (kind=='隱藏' and target is None)
            require(stay or target is not None,'請選擇位置')
            dest=validpoint(b.units[i] if stay else target)
            if kind in ('移動','守點'):target=dest
            label={'移動':'移往指定地點','守點':'駐守指定地點',
                   '待機':'原地待命','隱藏':'原地隱藏' if stay else '前往伏點'}[kind]
            if kind=='守點' and not automatic:
                from wall_targets import walks
                cmd=hold(i,*dest,upper=walks(b.scene).get(dest,0))
            else:
                cmd=(hold if stay or kind in ('守點','隱藏') else waypoint)(i,*dest)
        else:raise Offline('選擇一道軍令')
        if billed:require(self.order_allowed(side,i,order_cost(kind)),'軍令不足，請等待回復')
        # A new order supersedes a preparatory hold still awaiting acceptance.
        self.trap_requests.pop(i,None)
        from wall_assault import forget
        forget(self,i)
        if self.story:self.story.cancel(i)
        if not automatic:
            self.manual.add(i)
            if kind in ('移動','攻城'):
                self.storm_intent[i]=(kind,dest if kind=='移動' else target)
        self.relief.pop(i,None)
        self.assignments.pop(i,None)
        self.jobs=deque(z for z in self.jobs if z[0]!=i)
        if kind!='撤退':self.stop_retreat(i)
        self.cancel_hide(i)
        self.plans.pop(i,None)
        self.halted.discard(i)
        if kind!='突擊' and self.preparations.pop(i,None):self.sync_assaults()
        if self.assaults.pop(i,None):self.sync_assaults()
        if kind=='突擊準備':self.plans[i]=[kind,None]
        if kind=='突擊':self.plans[i]=['突擊',target]
        if kind=='隱藏':self.plans[i]=['隱藏',dest]
        if kind=='撤退':
            from retreat_control import begin_retreat
            begin_retreat(self,i,target)
        else:self.enqueue(i,cmd,label,after=counter)
        if self.points:
            self.points.reconcile(self.jobs)
            if billed:self.points.reserve(next(job for job in self.jobs if job[0]==i),(kind,target))
    def next_job(self):
        self.sync_story_control()
        strategy_orders.discard_blocked(self)
        if not self.jobs:return
        b=self.b
        from war_cpu import commander_for
        ready=self.jobs[0]
        cpu=commander_for(self,ready[0])
        i,cmd,text,after,extra,wake,owner,goal,side,base=ready
        counter=isinstance(after,strategy_orders.Intercept)
        provisional=base is not None and cmd[3]==5
        batch=self.points.holds.get(id(ready)) if self.points else None
        total_attack=bool(batch and batch[1] and batch[1][0]=='總攻')
        if (base is not None and cmd[3] in (5,14) and isinstance(b,Bridge)
                and getattr(self.sight,'gates',None) is None):return
        assault=cmd[3]==4 and self.plans.get(i)==['突擊',cmd[7]]
        prepare=self.plans.get(i)==['突擊準備',None]
        follow=self.plans.get(i,(None,))[0]=='伏後進攻'
        lost_route=deferred=unsafe_site=False
        def unsafe(state,*,handoff=False):
            nonlocal unsafe_site,deferred
            if base is None:return False
            safe=self.retreat_snapshot(side,state,handoff=handoff)
            if safe is None:
                deferred=True
                return True
            unsafe_site=base not in safe
            return unsafe_site
        def observer_order():
            return (side==1 and i in self.manual and self.points and id(ready) in self.points.holds
                    and self.status.get('war',{}).get('mode')=='人機')
        def blocked():return goal and not goal[2] and self.guarding(goal[0],side)
        def still_valid():
            nonlocal lost_route,deferred
            if self.story_block(i) or unsafe(self.status):return False
            if counter and not after.valid(self.status):return False
            if i in self.stagger or blocked() or observer_order():return False
            if not strategy_orders.hold_valid(self,ready):return False
            if total_attack and (self._cannot_attack(i,self.status) or
                    cmd[3]==4 and cmd[7] not in enemies_bases(b,side)):return False
            if self.points and id(ready) in self.points.holds:
                # Binding a restored session can change the available funds.
                if self.points.accounts[side]<self.points.cost(ready)*UNIT:return False
                if id(ready) in self.points.groups:
                    if not self.mass_enabled(side):return False
                    if hasattr(b,'read'):
                        from story_ai import players
                        human=players(b)
                        if human is None or i in human:return False
                if side in (1,2) and i not in self.manual:
                    if not cpu_side(side,self.status.get('war',{}).get('mode')) or not opponents_of(b,side):return False
                    if cpu and not cpu.valid(self,ready):return False
                    if hasattr(b,'read'):
                        from story_ai import players
                        human=players(b)
                        if human is None or i in human:return False
                    if cmd[3]==4 and not self.assault_site(cmd[7],side):return False
                    if cmd[3]==6 and cmd[7] not in bases_for(b,side):return False
            if (self.story and i not in self.manual
                    and (i in self.story.assigned or i in self.story.actors)
                    and not self.story.valid_job(self,i,cmd)):return False
            if prepare or assault or follow or goal and goal[2]:self.refresh_sight()
            if follow:
                if i not in self.manual and not self.script_attacker(i):return False
                target=goal[0] if goal else 60+cmd[7]
                if not self.ambush_target(i,only=target):return False
            if prepare and self.prepare_block(i):return False
            if assault and (not self.assault_site(cmd[7],side) or not self.assault_ready(i)):return False
            source_ok=i in b.units and b.roles.get(i)==owner
            if source_ok and base is not None and cmd[3] in (5,14) and base in bases_for(b,side):
                from retreat_control import queue_route_valid
                valid=queue_route_valid(self,i,base,cmd)
                if valid is None or isinstance(b,Bridge) and getattr(self.sight,'gates',None) is None:
                    deferred=True
                    return False
                if not valid:
                    lost_route=True
                    return False
            return (i in army(side) and source_ok and self.valid_goal(goal,side)
                    and (base is None or base in bases_for(b,side))
                    and not (cmd[3]==4 and (cmd[7] in bases_for(b,side)
                        or three_way(b) and cmd[7] not in enemies_bases(b,side)))
                    and not (three_way(b) and cmd[3]==6 and cmd[7] not in bases_for(b,side)))
        def dispatchable():
            if self.story_control and self.story_control.reason(b,i,force=True):return False
            current=self.status
            if isinstance(b,Bridge):
                current=combat_status(b)
                if unsafe(current,handoff=True):return False
                if strategy_orders.blocked(self,current,i):return False
                if total_attack and (self._cannot_attack(i,current)
                        or side==1 and current.get('war',{}).get('mode')=='人機'):return False
            if counter and not after.valid(current,handoff=True):return False
            return still_valid()
        if not still_valid() or b.issue(i,cmd,text,extra,wake,check=dispatchable) is False:
            if self.story_control and i in self.story_control.locks:
                self.sync_story_control()
                return
            if deferred:return
            self.jobs.popleft()
            # A rejected paid concealment job never armed. Do not leave a
            # free hide on the next tick if its scout report went stale.
            if batch and batch[1] and batch[1][0]=='隱藏' and i not in self.manual and self.hiding(i):
                self.cancel_hide(i)
            same_owner=i in b.units and b.roles.get(i)==owner and i in army(side)
            if lost_route and same_owner and base in bases_for(b,side):
                # Replan against the newly observed doors. A different open
                # exit is still the same paid order, including for a group.
                from retreat_control import begin_retreat
                begin_retreat(self,i,base,retry=True)
                if provisional or (self.points and id(ready) in self.points.groups):
                    replacement=self._mass_job(i,base)
                else:replacement=next(j for j in self.jobs if j[0]==i)
                if self.points:self.points.replace_route(ready,replacement)
                if cpu and cpu.pending and cpu.pending[0] is ready:
                    if replacement[-1] is None:
                        cpu.pending=None
                        if self.points:self.points.holds.pop(id(replacement),None)
                    else:cpu.pending=(replacement,*cpu.pending[1:])
                return
            for commander in (self.offensive,self.yellow_offensive):
                if commander and getattr(commander,'pending',None) and commander.pending[0] is ready:
                    commander.pending=None
            if observer_order() or total_attack or counter:
                self.manual.discard(i)
                self.storm_intent.pop(i,None)
            if self.points:self.points.reconcile(self.jobs)
            self.busy.discard(i)
            if follow and same_owner and i in self.manual:
                # A formation can disappear while the story queue is busy.
                # Look again for an ordinary target, never reroll the ambush.
                self.states[i]='進攻，搜尋敵軍'
                return
            if follow:self.plans.pop(i,None)
            if lost_route and same_owner:
                from retreat_control import cancel_retreat
                cancel_retreat(self,i)
                return
            if blocked():
                self.states[i]='護衛取消'
                self.news='目標正在護衛其他部隊，請另選友軍'
                return
            if prepare or assault:
                self.plans.pop(i,None)
                self.preparations.pop(i,None)
                self.sync_assaults()
                self.states[i]='突擊取消'
                self.news=self.prepare_block(i) or '突擊取消，請確認準備狀態與敵方據點'
                return
            if base is not None:
                if i in self.retiring:
                    # A requested redirect lost its base before dispatch.
                    # Keep the last accepted destination and reevaluate it.
                    self.plans[i]=['撤退',self.retiring[i][0]]
                else:
                    self.plans.pop(i,None)
                    self.retreat_paths.pop(i,None)
                if same_owner and unsafe_site:
                    self.states[i]='重新選擇撤退據點' if i in self.retiring else '撤退未發出'
                    self.news='目的地交戰中或已易手，請另選撤退據點'
                    return
            if i in self.hidden:
                self.states[i]='隱藏中'
            elif i in b.units and b.roles.get(i)==owner:
                self.states[i]='目標已離場'
            else:self.states.pop(i,None)
            self.news='據點已失守，取消軍令' if base is not None and base not in bases_for(b,side) else '取消軍令　部隊或目標已離場'
            return
        self.inflight=self.jobs.popleft()
        self.releasing.pop(i,None)
        if follow:self.plans.pop(i,None)
        if self.points:
            # A blocked member only defends. Its reservation is released,
            # leaving any unissued members responsible for the shared cost.
            intent=self.points.sent(self.inflight,local_hold=provisional)
            if intent:
                if intent[0]=='撤退' and base is None:intent=('原地防守',None)
                if intent[0]=='撤退' and provisional:intent=('回防城門',tuple(cmd[9:11]))
                if intent[0]=='大撤退' and isinstance(b,Bridge):
                    self.trace_order(i,f'大撤退 已下令 base={base} cost={MASS_COST}')
                announce(self,side,i,*intent)
        if cpu:cpu.sent(self,self.inflight)
        self.news='傳令中　'+text
        if prepare:
            self.preparations[i]=(side,owner,PREPARE,b.frame,b.frame)
            self.sync_assaults()
        if assault:
            self.preparations.pop(i,None)
            self.assaults[i]=(side,owner,cmd[7],b.frame,self.posture(i)['since'])
            self.sync_assaults()
        if batch and isinstance(b,Bridge):
            capture_recheck.watch(self,batch)
            march_contact.watch(self,batch)
            guard_routing.watch(self,batch)
    def deploy_escort(self):
        b=self.b
        for i,parent in list(self.assignments.items()):
            if parent==0:
                from player_company import player_target
                who=player_target(b,i)
                if who is None:continue
                def eligible(i=i,who=who):
                    return (i not in self.stagger and i not in self.controls and i not in self.busy
                            and i not in self.retiring and i in army(0) and player_target(b,i)==who)
                if not eligible():continue
                if b.issue(i,escort(i,who),shortname(i)+' 護衛主角',None,False,check=eligible) is not False:
                    self.assignments.pop(i)
                    self.states[i]='護衛主角'
                    self.player_review=self.frame+300
                break
            def valid(i=i,parent=parent):
                return (i not in self.stagger and not self.story_block(i) and parent not in self.hidden and
                        assigned_escort(b,i,parent))
            if not valid():continue
            label='護衛'+shortname(parent)
            if b.issue(i,escort(i,parent),shortname(i)+' '+label,None,False,check=valid) is not False:
                self.assignments.pop(i)
                self.states[i]=label
            break
    def tick(self):
        b=self.b
        b.refresh()
        now=time.monotonic()
        frame=getattr(b,'frame',0)
        if frame<self.frame:
            self.__init__(b)
        self.frame=frame
        self.status=combat_status(b) if hasattr(b,'frame') else {}
        if self.status and 'war' in self.status:
            self.strategy_mode=self.status['war'].get('mode','原軍令')
        token=self.status.get('token')
        if token and token!=self.token:
            if self.token:
                self.__init__(b)
                return
            self.token=token
            self.restore_retreats()
            if self.used:self.save_retreats()
        self.sync_story_control()
        self.update_points()
        self.refresh_sight()
        if getattr(b,'approaches',None):
            b.approaches.update(b,self.sight)
        gap=self.last_check is not None and self.frame-self.last_check>30
        self.last_check=self.frame
        for key,(role,end,kind) in self.status.get('exposed',{}).items():
            i=int(key)
            if end>frame and self.identities.get(i)==role and i not in self.plans:
                self.states[i]=kind+'暴露，普通進攻'
        strategy_orders.sync(self)
        if b.pending:
            ack=b.poll()
            if ack and self.inflight:
                i,cmd,text,after,extras,wake,owner,goal,side,base=self.inflight
                self.inflight=None
                if not any(j[0]==i for j in self.jobs):
                    self.states[i]=text.split(' ',1)[1]
                    if goal:
                        self.targets[i]=goal
                        if not goal[2]:self.guard_acks[i]=self.frame
                self.news='已傳達　'+text
                self.last=text
                if after:after()
            elif b.pending and now-b.pending[2]>3:
                self.news='等待戰鬥繼續　'+b.pending[1]
        self.expire()
        for i in tuple(self.guard_acks):
            live=self.status.get('guard_orders',{})
            if i not in self.targets or live.get(str(i),live.get(i))==self.targets[i][0]:
                del self.guard_acks[i]
        # Sample sight even when an unrelated order is waiting for the story queue.
        for i in list(self.plans):
            if self.hiding(i):self.advance_hide(i,gap)
        self.sync_cover()
        for signal in self.signals[:]:
            if not 0<=self.frame-signal[0]<=120:
                self.signals.remove(signal)
                continue
            if self.status.get('token'):
                try:send_signal(self.status['token'],*signal)
                except OSError:continue
                self.signals.remove(signal)
                log('Surprise '+str(signal))
        for i in list(self.plans):
            if i in self.preparations and self.plans[i][0]=='突擊準備':
                self.advance_preparation(i)
                continue
            if i in self.stagger:continue
            if i in self.busy or (self.inflight and self.inflight[0]==i) or any(v[0]==i for v in self.jobs):continue
            phase,p=self.plans[i]
            if phase=='撤退':self.advance_retreat(i,p)
            elif phase=='突擊':self.advance_assault(i,p)
            elif phase=='伏後進攻' and self.frame>=p:self.ambush_attack(i)
        if self.story and self.status.get('war') and self.token and frame>0:
            self.story.step(self)
        if self.status.get('script_contacts'):self.script_ambushes()
        self.sync_assaults()
        castle=getattr(b,'fan_defense',None)
        if castle:castle.recall(self)
        strategy_orders.drive(self,combat_status)
        from wall_defense import intercept
        intercept(self,combat_status)
        # Let a local 莽撞 pursuit retain its original route before either
        # computer commander considers buying a separate named attack.
        routed=bool(getattr(self.sight,'withdrawing',()))
        if routed and hasattr(b,'read'):
            march_contact.update(self,combat_status)
        if (self.status.get('war',{}).get('mode')=='人機' or
                three_way(b) and self.status.get('war',{}).get('mode')=='雙人'):
            from war_cpu import manage
            try:manage(self,HERE)
            except OSError:self.news='對戰模式待同步'
        elif self.status.get('war'):
            for chief in (self.offensive,self.yellow_offensive):
                if chief:chief.release(self)
            # Keep outstanding local aid until besiege can release its
            # native attack, even if mode changed while the foe withdrew.
            if self.status['war'].get('mode') in ('雙人','原軍令'):
                from war_cpu import besiege
                besiege(self)
        if not b.pending and self.jobs:
            # Hold pre-battle edits locally so the last click wins. The
            # standard deployment actions must run before the player's orders.
            if hasattr(b,'frame') and frame==0:
                self.news='開戰即傳達　'+self.jobs[0][2]
            else:self.next_job()
        if getattr(self,'player_followers',()):
            from player_company import resume
            resume(self)
        if self.assignments and frame>0 and not b.pending and not self.jobs and not self.inflight:
            self.deploy_escort()
        if self.capture_checks:capture_recheck.update(self,combat_status)
        if self.marches and not routed:march_contact.update(self,combat_status)
        if self.guard_routes:guard_routing.update(self,combat_status)
        self.sync_cover()
    def script_attacker(self,i):
        # A story arrival can already have a protected objective or be under
        # direct control. Recheck during the final refresh as well.
        if (self.story_block(i) or not self.can_ambush(i) or self.guarding(i,self.side(i)) or i in self.retiring
                or (self.story and (i in self.story.assigned or i in self.story.actors))):return False
        if hasattr(self.b,'read'):
            from story_ai import players
            human=players(self.b)
            if human is None or i in human:return False
        return True
    def script_ambushes(self):
        from story_ai import free
        for key,(at,role,side,j,target_role) in self.status['script_contacts'].items():
            i=int(key)
            if (i,at) in self.script_contacts_seen or at>self.frame:continue
            self.script_contacts_seen.add((i,at))
            if (self.frame-at>2*FPS or not free(self,i,self.side(i),role,())
                    or i in self.marches or not self.script_attacker(i)
                    or self.b.roles.get(j)!=target_role):continue
            d=self.ambush_target(i,only=j)
            if d:self.ambush_attack(i,d)
    def advance_hide(self,i,gap):
        b=self.b
        sight=self.sight
        rule=order_trait(self.identities.get(i))
        window=rule.exposure*FPS
        if (i in self.stagger or not self.can_ambush(i) or i not in b.units
                or (sight and i in sight.inactive)):
            self.trace_order(i,'取消設伏，混亂、撤退或部隊失效')
            self.cancel_hide(i)
            return
        if i not in self.revealed:
            # A distant destination is an ordinary, visible guard order.
            # Arm only after the order was accepted and the chief stopped.
            x,z=self.plans[i][1]
            point=b.units[i]
            if i in self.hidden and distance(point,self.hidden[i])>.45:
                self.cancel_hide(i)
                self.states[i]='離開伏點，解除隱藏'
                self.trace_order(i,self.states[i])
                return
            if i not in self.hidden:
                if ((self.inflight and self.inflight[0]==i) or any(job[0]==i for job in self.jobs)
                        or not sight or distance(point,(x+.5,z+.5))>1.25
                        or not sight.across(point,(x+.5,z+.5))):
                    self.unseen.pop(i,None)
                    self.settling.pop(i,None)
                    self.states[i]='前往伏點，尚未隱藏'
                    return
                if distance(point,self.settling.setdefault(i,point))>.18:
                    self.unseen.pop(i,None)
                    self.settling[i]=point
            seen=self.watch(i)
            # A single failed snapshot used to disband every ambush. Never
            # arm or strike on missing evidence, or extend an exposure timer.
            if i in self.hidden:
                if seen=='視野確認中' or (not seen and not self.status.get('token')):
                    if self.frame-self.cover_checked[i]>FPS//2:
                        self.cancel_hide(i)
                        self.states[i]='視野中斷，解除隱藏'
                        self.trace_order(i,self.states[i])
                    else:self.states[i]='等待確認視野'
                    return
                self.cover_checked[i]=self.frame
                self.states[i]='隱藏中'
            elif not self.frame or gap or seen=='視野確認中' or not self.status.get('token'):
                self.unseen.pop(i,None)
                self.states[i]='等待確認視野'
                return
            if i not in self.hidden:
                if seen:
                    self.unseen.pop(i,None)
                    self.states[i]='等待脫離敵方視野'
                    return
                if self.frame-self.unseen.setdefault(i,self.frame)<rule.hide*FPS:
                    self.states[i]=self.vision_text(i)
                    return
                self.hidden[i]=b.units[i]
                self.cover_checked[i]=self.frame
                self.states[i]='隱藏中'
                self.trace_order(i,f'隱藏完成 {x},{z}')
            if not seen:
                return
            self.hidden.pop(i)
            self.revealed[i]=self.frame
            self.trace_order(i,f'被{seen}發現，近戰期限 {self.frame+window}')
            self.news=shortname(i)+' 被'+seen+f'發現　近戰出擊 {rule.exposure} 秒'
        at=self.revealed[i]
        if self.frame-at>=window:
            self.cancel_hide(i)
            self.trace_order(i,'伏擊逾時，轉為普通進攻')
            self.ambush_attack(i)
            return
        self.states[i]='暴露　伏擊 %.1f秒'%((at+window-self.frame)/FPS)
        if sight is None or not self.status.get('token'):return
        d=self.ambush_target(i,melee=True)
        if not d:return
        j=d.owner
        role=d.role if j>=60 else b.roles[j]
        self.signals.append((self.frame,i,self.identities[i],j,role,'埋伏',self.unseen[i],at,d.slot))
        self.cancel_hide(i)
        # The field helper rolls 成功 / 失機 / 識破 independently. All three
        # continue the original paid order with the same native attack.
        self.ambush_attack(i,d)
    def ambush_target(self,i,*,melee=False,only=None):
        b,sight=self.b,self.sight
        if not sight or i in sight.inactive or i not in self.identities:return
        # The roster marker may trail the officer on a slope. Use the same
        # live squad centres, heights and wall crossings as the combat loop.
        src=next((q for q in sight.units.get(i,()) if not q.sub and
                  q.team==self.side(i) and q.role==self.identities[i]),None)
        if not src:return
        candidates=[]
        radius=ranges(src)[0]
        for d in (sight.units.get(only,()) if only is not None else (u for side in opponents_of(b,src.team) for u in sight.targets(side))):
            j=d.owner
            if d.team==src.team or j in self.hidden or j in sight.inactive or j in sight.withdrawing:continue
            if j>=60:
                if (j-60 not in FORTS or j-60 in bases_for(b,src.team)
                        or three_way(b) and j-60 not in enemies_bases(b,src.team)):continue
            elif j not in b.units or j not in hostile_army(b,src.team) or j not in b.roles:continue
            p,t=(src.x,src.z),(d.x,d.z)
            gap=distance(p,t)
            if melee:
                if not sight.contact(p,src.y,t,d.y):continue
            elif (gap>radius or abs(src.y-d.y)>1.4 or not sight.across(p,t)
                  or not clear_path(sight.grid,*p,*t,gap) or not (sight.observer(j,observer_side=src.team) if three_way(b) else sight.observer(j))):continue
            candidates.append((gap,d.slot,d))
        if candidates:return min(candidates,key=lambda row:row[:2])[2]
    def ambush_attack(self,i,d=None):
        # Keep the continuation until actual acceptance. New orders and slot
        # turnover clear it through the same plan lifecycle as concealment.
        self.plans[i]=['伏後進攻',self.frame+FPS//10]
        if d is None:d=self.ambush_target(i)
        if not d:
            self.states[i]='進攻，搜尋敵軍'
            return
        j=d.owner
        if j>=60:
            self.enqueue(i,capture(i,j-60),'進攻'+BASES[j-60],front=True)
        else:
            self.enqueue(i,attack(i,j),'進攻'+shortname(j),front=True)
