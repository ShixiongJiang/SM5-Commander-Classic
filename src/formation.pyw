"""SM5 Commander. Run only within the matching traditional-Chinese game."""
import actor_layout as slots_tc
from combat import *
import battle_cpu
from base_capture import CaptureLimits
from musou_damage import MusouDamage
from native_ranking import NativeRanking
from native_discord import NativeDiscord
from rockfall_view import NativeRocks
from rest import LONGDAN_LIMIT
from observer import Observer
import player_options
from independent import Installer
from siege import Siege
from own_models import OwnModels
from more_models import MoreModels
import officer_edits
from war_game import Battle,preference,CLASSIC,live_scope
from pathlib import Path
import os
class BattleTiming:
    """Report stalls of the native 60 Hz battle clock using existing samples."""
    def __init__(self):
        self.prev=None
        self.gaps=0
        self.longest=0
        self.work=0.
        self.report=0.
    def sample(self,frame,now,work,front):
        # Duplicate samples occur while SM5 is stopped. Wait for the next
        # advance before measuring lag. Ignore loading, long pauses and focus
        # transitions. Never feed this wall clock into the combat engine.
        if not frame or not front:
            self.prev=None
            return
        if self.prev:
            f,started=self.prev
            if f==frame:return
            elapsed=now-started
            if f<frame and elapsed<1.5:
                lag=round((elapsed-(frame-f)/60)*1000)
                if lag>=100:
                    self.gaps+=1
                    self.longest=max(self.longest,lag)
        self.prev=frame,now
        self.work=max(self.work,work)
        if now>=self.report:
            self.report=now+12.
            msg=None
            if self.gaps or self.work>=.1:
                msg=('Timing frame %d, foreground clock gaps >=100ms %d, max %dms, '
                     'max helper work %.1fms'%(frame,self.gaps,self.longest,self.work*1000))
            self.gaps=self.longest=0
            self.work=0.
            return msg

def publish(state):
    tmp=HERE/'combat.tmp'
    try:
        tmp.write_text(json.dumps(state,ensure_ascii=False),encoding='utf8')
        os.replace(tmp,HERE/'combat.json')
    except OSError:pass

def combat_tick(field,observer,now):
    observer.update()
    if now<getattr(field,'retry_after',0.):return None
    try:
        state=field.tick(True)
    except Exception:
        if now>=getattr(field,'error_report',0.):
            log('Combat update paused. '+traceback.format_exc())
            field.error_report=now+15.
        field.retry_after=now+1.
        return None
    return state

def resume_battle(field,prior):
    """One-time handoff on a controlled helper restart during a battle."""
    if not prior:return
    frame=ptr(field.g,field.clock)
    if (prior.get('pid')!=field.g.pid or prior.get('battle')!=field.p or
        prior.get('scenario')!=field.scene.index or not 0<=frame-prior['frame']<=300
        or not 0<=time.time()-prior['time']<=8 or prior.get('confusion') or prior.get('retreat')):return
    field.recovery.restore({key:round(row['used']*10.,2) for key,row in prior['recovery'].items()})
    field.recovery.relief={key:min(LONGDAN_LIMIT,round(row['relief']*10.,2))
                           for key,row in prior['recovery'].items() if row.get('longdan') and row.get('relief')}
    field.confusion.token=prior['token']
    field.adviser_clock.restore(prior.get('advisers',{}),prior['frame'])
    # A handoff reuses the token. Do not roll a paid attempt a second time.
    field.strategies.incoming(HERE,field.confusion.token,prior['frame'])
    for key,row in prior.get('stratagems',{}).items():
        if row['start']<=frame<row['end']:field.strategies.active[int(key)]=row
    field.combat.stands.spent.update(prior.get('stands',{}))
    field.opening_checked=True
    field.removed_spirit=prior.get('random_spirit_removed',{})
    log('Restored battle token and previous recovery allowances')

def main():
    single=function(k,'CreateMutexW',P,P,w.BOOL,w.LPCWSTR)
    lock=single(None,False,'Local\\SM5CommanderCombat_v1')
    if not lock or ct.get_last_error()==183:return
    g=None
    for _ in range(90):
        try:g=Game(True);break
        except RuntimeError:time.sleep(1)
    if not g or sha(g.mod)!=LEGACY:return
    routing=battle_cpu.BattleRouting(g,HERE/'cpu-routing.off',log)
    field=None
    previous=None
    handoff=None
    if '--resume-battle' in sys.argv:
        try:handoff=json.loads((HERE/'combat-handoff.json').read_text('utf8'))
        except (OSError,ValueError):pass
    log('Recovery ready for '+str(g.pid)+' (80% HP cap, slow after 80% cumulative healing, friendly bases x3, 醫術 +30% or 再起 +25%)')
    log('Commander traits loaded for 326 officers, temporary Musou protection enabled')
    log('Crowd limits loaded, shared formation damage and skill cooldowns active')
    from personality import RULES,SIGNATURES
    log(f'{len(RULES)} trait rules loaded including {len(SIGNATURES)} signature traits')
    log('Commander 0/30/40 balance active, soldier cadence, brace and low-bravery HP enabled')
    log('Spirit ceiling 2 for both sides. Selected openings and peak events may reach 3.')
    last_send=0.
    last_report=0.
    previous_effects=None
    observer=None
    deploy=Installer()
    walls=Siege()
    models=OwnModels()
    more=MoreModels()
    capture_limits=CaptureLimits()
    musou_damage=MusouDamage()
    ranking=NativeRanking()
    discord=NativeDiscord()
    native_rocks=NativeRocks()
    crowd_log=None
    if slots_tc.EXPANDED:
        from crowd_trial import Observer as CrowdObserver
        crowd_log=CrowdObserver(g.pid,slots_tc.CONTACT_DATA)
    records=None
    try:
        from battle_accounts import Reports
        records=Reports(HERE,log)
    except Exception:log('Battle report unavailable '+traceback.format_exc())
    next_profile_check=0.
    try:
        while iswindow(g.win):
            now=time.monotonic()
            if crowd_log:crowd_log.sample(g,now)
            # Set the native base budget in the menu, before stage initialization.
            enabled=not (HERE/'combat.off').exists()
            notice=capture_limits.poll(g,enabled,now)
            if notice:log(notice)
            notice=musou_damage.poll(g,enabled,now)
            if notice:log(notice)
            notice=ranking.poll(g,enabled,now,discord)
            if notice:log(notice)
            notice=discord.poll(g,enabled,now)
            if notice:log(notice)
            notice=native_rocks.poll(g,enabled,now)
            if notice:log(notice)
            # Pre-battle edits are made in the separate menu process.
            # Read only between battles, before the stage chooses its models.
            if field is None and previous is None and handoff is None and now>=next_profile_check:
                next_profile_check=now+.1
                try:
                    if officer_edits.refresh():log('Updated officer profiles before stage load')
                except (OSError,ValueError) as exc:
                    next_profile_check=now+15.
                    log('Kept previous officer profiles. '+str(exc))
            # First, while a stage is still listing its units.
            more.poll(g)
            models.poll(g)
            if deploy.enabled and enabled:deploy.poll(g)
            if enabled:walls.poll(g)
            link=battle(g)
            if not enabled:link=None
            if records and link is None:records.poll(g,now,disconnected=True)
            if field and (link!=(field.p,field.a) or g.scene is not field.scene):
                routing.stop()
                observer.update(restore=True)
                observer=None
                prior_frame=field.last
                field.revert()
                previous=(field.p,field.scene,prior_frame,field.recovery.used,field.confusion,
                          field.opening_checked,field.removed_spirit,field.skills,field.recovery.relief,
                          field.combat.stands,field.war,field.postures,field.supply,field.base_recovery,
                          field.strategies,field.betrayal,field.adviser_clock,field.manual)
                field=None
                publish({'active':False,'pid':g.pid})
            if link is None:
                if previous and (ptr(g,0x75d490)!=previous[0] or ptr(g,0x768110)<(previous[2] or 0)):
                    previous=None
                # The stage can finish the animation pool just before it
                # begins listing bodies. Only poll quickly during that gap.
                time.sleep(.012 if models.kit_waiting else .12 if deploy.enabled or models.enabled else .45)
                continue
            if not field:
                field=Field(g,link)
                field.native_discord=discord
                field.rock_view=native_rocks
                field.records=records
                session=f'{g.pid}-{hex(link[0]+slots_tc.STAGE)}-{g.scene.index}'
                scope=live_scope(g.pid,session)
                field.war=Battle(g.scene,preference(HERE,scope),HERE,single_default=True,scope=scope)
                if handoff:
                    try:resume_battle(field,handoff)
                    except (ValueError,KeyError,TypeError,AttributeError):log('Invalid battle handoff')
                    handoff=None
                if previous:
                    (p,scene,last,used,confusion,checked,removed,skills,relief,stands,war,postures,supply,
                     base_recovery,strategies,betrayal,adviser_clock,manual)=previous
                    now_frame=ptr(g,field.clock)
                    if p==field.p and scene is field.scene and last and now_frame>=last:
                        field.war=war
                        field.postures=postures
                        field.base_recovery=base_recovery
                        field.supply=supply
                        field.supply.last=now_frame
                        field.recovery.restore(used)
                        field.recovery.relief=relief
                        field.combat.stands=stands
                        field.skills=skills
                        # A pause may detach the bridge. Retain the earned
                        # use only for the same battle and verified player key.
                        field.manual=manual
                        manual.hero=field.player_combat
                        manual.reset_contact()
                        field.confusion=confusion
                        field.strategies=strategies
                        field.adviser_clock=adviser_clock
                        field.betrayal=betrayal
                        field.opening_checked=checked
                        field.removed_spirit=removed
                    previous=None
                timing=BattleTiming()
                observer=Observer(field,player_options.load().target)
                field.combat_observer=observer
                if observer.target=='npc':field.target_priority=observer
                log('Combat enabled for '+str(g.pid)+' at '+hex(link[0]))
            sampled=time.monotonic()
            state=combat_tick(field,observer,now)
            if records:records.poll(g,now)
            front=foreground()==g.win
            routing.update(field.last,sampled,front)
            note=timing.sample(field.last,sampled,time.monotonic()-now,front)
            if note:
                try:log(note)
                except OSError:pass
            if state:
                if state['edited_start'] and not getattr(field,'reported_editor',False):
                    field.reported_editor=True
                    log('Opening values '+str(state['edited_start']))
                if state['random_spirit_removed'] and not getattr(field,'reported_spirit',False):
                    field.reported_spirit=True
                    log('Removed opening spirit rolls '+str(state['random_spirit_removed']))
                state['observer']=observer.active
                state['player_target']=observer.target
                state['npc_distance_selector']=ranking.active
                state['native_discord']=discord.enabled
                state['balance_version']='native-musou'
                state['spirit_ceiling']=NEUTRAL_SPIRIT
                state['scenario_spirit']=SCRIPT_SPIRIT
                state['vision_enabled']=True
                state['attack_weight']=ATTACK_WEIGHT
                state['defense_weight']=DEFENSE_WEIGHT
                war=state.get('war',{})
                change=war.get('mode')
                if change and change!=getattr(field,'strategy_change',None):
                    log('對戰模式 '+change+' · '+g.scene.title+f' #{g.scene.index} frame={state["frame"]}')
                changed=previous_effects!=state['confusion'] or change!=getattr(field,'strategy_change',None)
                field.strategy_change=change
                if changed:
                    previous_effects=state['confusion']
                    log('Confusion frame %d %s'%(state['frame'],previous_effects))
                if state.get('surprise')!=getattr(field,'last_surprise',None):
                    field.last_surprise=state.get('surprise')
                    changed=True
                    if field.last_surprise:log('突襲判定 %s'%field.last_surprise)
                advisers=tuple((r['owner'],r['weight'],r['reason']) for r in state['advisers'].values())
                if advisers!=getattr(field,'reported_advisers',None):
                    field.reported_advisers=advisers
                    changed=True
                # Notify the dispatch loop as soon as control begins, changes
                # target or ends. Continuous movement uses the regular cadence.
                controls=tuple((i,r['kind'],r['start'],r['end'],r['target'],bool(r['point']))
                               for i,r in state['stratagems'].items())
                notice=state['stratagem_notice']
                report=controls,notice and notice['id']
                if report!=getattr(field,'reported_control',((),None)):
                    field.reported_control=report
                    changed=True
                    log('計略 frame %d %s %s'%(state['frame'],controls,notice['text'] if notice else ''))
                if state['betrayal']:
                    log('離間命中 frame %d %s'%(state['frame'],state['betrayal']))
                active={j:(r['team'],r['role'],r['skill'],r['uses'][1],r['special_hits'],
                            r['troop_hits'],r['last_special'],r['soldier_damage'],r.get('fires'),r.get('remote_fires'))
                        for j,r in state['skills'].items() if r['uses'][1]}
                diffs=[v for j,v in active.items() if getattr(field,'skill_report',{}).get(j)!=v]
                field.skill_report=active
                if diffs:
                    changed=True
                    log('特殊技 frame %d (team, role, skill, rolls, officer hits, squad hits, last officer, soldier per mille, native fire casts, remote fire casts) %s'%(state['frame'],diffs))
                trace={}
                for slot,row in state['skills'].items():
                    if row['role'] not in (12,13,18,52,50) or row['sub']:continue
                    i=row['owner']
                    trace[i]=(row['role'],state['officers'].get(i),state['nearby'].get(i),
                              row['uses'],row.get('stand_end'),row['bonuses'].get('guard',0),
                              state['indirect_hits'].get(row['role']),row.get('native_open'))
                if trace and (state['frame']//120!=getattr(field,'trace_interval',-1)
                              or trace.keys()!=getattr(field,'trace_owners',set())):
                    field.trace_interval=state['frame']//120
                    field.trace_owners=set(trace)
                    log('Officer sample frame %d (role, health data, nearby, skills, stand end, guard, indirect hit, native permission) %s'%(state['frame'],trace))
                # Publish charge transitions immediately, including a native
                # release or interruption between regular panel refreshes.
                shields={(r['team'],r['role'],bool(r.get('native_charge')))
                         for j,r in state['skills'].items() if j in field.skills.shield}
                if shields!=getattr(field,'reported_shields',set()):
                    field.reported_shields=shields
                    changed=True
                phases=tuple((i,r['phase'],r['ready'],r['healthy'],r['surge_end']>state['frame'],bool(r['guard_end']))
                             for i,r in state.get('postures',{}).items())
                if phases!=getattr(field,'reported_postures',None):
                    field.reported_postures=phases
                    changed=True
                if changed or now-last_send>(.16 if field.skills.shield else .45):
                    publish({**state,'pid':g.pid,'battle':field.p,'time':time.time(),'enabled':True})
                    last_send=now
                if now-last_report>=12:
                    log('Combat frame %d morale %s  active %s  updates %s skills %s'%(state['frame'],state['morale'],state['active'],state['writes'],state['skill_totals']))
                    if 'combat_ai' in state or state.get('crowd_radius',{}).get('expansions'):
                        log('Local decisions frame %d %s crowd %s'%(state['frame'],state.get('combat_ai',{}),state.get('crowd_radius',{})))
                    last_report=now
            # Check every battle frame while charging. Avoid sleeping through
            # a late hit followed by a release, including on a duplicate sample.
            charging=field.skills.shield or field.charge_guard.active
            if state:
                # Poll for camera arrivals in the existing sleep budget. The
                # normal combat cadence and all command timers stay unchanged.
                deadline=time.monotonic()+(.008 if charging else .033)
                if not charging:time.sleep(.015)
                try:field.refresh_streamed_officers()
                except (OSError,struct.error):pass
                time.sleep(max(0.,deadline-time.monotonic()))
            else:time.sleep(.005 if charging else .065)
    finally:
        routing.stop()
        if iswindow(g.win):capture_limits.close(g)
        if field and iswindow(g.win):
            if observer:observer.update(restore=True)
            field.revert()
        publish({'active':False,'pid':g.pid})
        g.release()
if __name__=='__main__':
    try:main()
    except Exception:log(traceback.format_exc())
