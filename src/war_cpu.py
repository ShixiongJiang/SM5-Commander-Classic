"""Independent field commanders. Uses the panel order queue and the same movement rules."""
from math import dist
from orders import army,bases_for,land,ROUTES,attack,capture,guard,hold,waypoint,validpoint,shortname
from vision import clear_path,officer_contact
from war_game import CPU,DUAL,FPS
from factions import cpu_side, native_side, three_way, hostile_army, opponents_of, enemies_bases
from wall_assault import storm,garrison,next_guide
from field_commander import Offensive,RETREAT_HP
import last_pursuit
from story_ai import reserved_adviser
from story_control import story_locked
from march_contact import chief, nearby, siege_contacts
from order_notices import announce

def commander_for(c,i):
    """Use the actor's current chain of command, including queued orders."""
    side=native_side(i)
    if side==2:return getattr(c,'yellow_offensive',None)
    if side==1:return c.offensive

def wallet(c,side):
    if cpu_side(side,c.status.get('war',{}).get('mode')):
        return getattr(c,'points',None)

def local_attack(c,side,i,cmd,label,check,*,support=None):
    """A fresh target costs one. Returning to the original route is free."""
    def authorized():
        return i in army(side) and cmd[1]==i and not story_locked(c,i) and cmd[5] in hostile_army(c.b,side)
    if not authorized():return False
    points=wallet(c,side)
    commander=commander_for(c,i)
    if points and (not points.can(side) or commander and commander.save_launch(c)):return False
    if c.b.issue(i,cmd,shortname(i)+' '+label,None,False,check=lambda:authorized() and check()) is False:return False
    if points:
        points.spend_one(side)
        if support is not None:announce(c,side,i,'支援',support)
        else:announce(c,side,i,label[:2],cmd[5])
    return True

def on_capture_march(c,i,role,side):
    # This is the currently executing SM5 order, not the CPU's historical
    # deployment timer. Local help must not replace it with an officer hunt.
    if i in getattr(c,'marches',()):return True
    state=getattr(c,'status',{})
    posts=state.get('postures',{})
    row=posts.get(str(i),posts.get(i,{}))
    return (row.get('capture_site') is not None and row.get('role')==role
            and row.get('command_side',row.get('team'))==side
            and abs(c.frame-state.get('frame',-2*FPS))<=FPS
            and row['capture_site'] in enemies_bases(c.b,side))

def assigned(c,i,role,side):
    # A newer command also takes precedence over an old helper's return
    # waypoint. Do not cancel a named attack, guard or script assignment.
    guards=c.status.get('guard_orders',{})
    story=getattr(c,'story',None)
    return (i in c.manual or i in c.assignments or i in c.targets or story_locked(c,i)
            or i in guards or str(i) in guards or on_capture_march(c,i,role,side)
            or any(i in getattr(story,key,()) for key in ('armed','marching','preparing'))
            or c.frame<getattr(story,'assigned',{}).get(i,(None,0))[1])

def chase_free(c,i,role,stop,human,side=1):
    """Only an uncommitted officer may receive a new field order."""
    b=c.b
    if i==reserved_adviser(c,side) or assigned(c,i,role,side):return False
    if (human is None or i in human or i in stop or i not in b.units or i not in army(side)
            or b.roles.get(i)!=role or c.identities.get(i)!=role or i in c.sight.inactive
            or i in c.relief
            or i in c.hidden or i in c.plans or i in c.retiring or i in c.stagger
            or i in b.scene.escorts or i in b.scene.bosses or i in b.scene.protected):return False
    return not any(i in getattr(c,key,()) for key in ('storming','storm_capture','garrisons','assaults'))

def pursuit_orders(c,side,candidates,actions):
    """Offer one paid named attack per visible retreating column.

    The distance and standing-opponent checks are for selection only.
    Once accepted, this is the same enemy order that a player issues.
    """
    sight=c.sight
    claimed={g[0] for i,g in c.targets.items() if g[2] and i in army(side)}
    fleeing=(sight.withdrawing & set(hostile_army(c.b,side)))-claimed
    if not fleeing:return
    for i in candidates:
        if story_locked(c,i):continue
        src=chief(c,i)
        if not src:continue
        # Standing troops (including a garrison) have local priority until
        # the commander actually commits a point to chase a named officer.
        if any(d.owner not in c.hidden and nearby(sight,a,d,1.6)
               and sight.spotted(d.team,(d.x,d.z),d.y,observer_side=side)
               for enemy in opponents_of(c.b,side) for d in sight.sides[enemy]
               for a in sight.units.get(i,())):continue
        for j in fleeing:
            if officer_contact(c,j,side) is None:continue
            d=chief(c,j)
            if d and nearby(sight,src,d,2.65):
                actions.append((110-dist((src.x,src.z),(d.x,d.z)),i,'敵將',j))

def counter(c,available,own,actions,side=1):
    # Use an exposed enemy and one engaged ally to plot the opposite
    # approach. The commander never targets a hidden or unseen officer.
    if not c.sight or not available:return
    b=c.b
    seen=[point for j in hostile_army(b,side)
          if j not in c.sight.inactive and j not in c.sight.withdrawing
          and (point:=officer_contact(c,j,side)) is not None]
    if not seen and not c.sight.withdrawing:return
    from story_ai import players
    human=players(b) if hasattr(b,'read') else set()
    candidates=[i for i,u in available.items() if not u['fight'] and u['hp']>=500
                and c.frame>=c.deployment.get(i,(None,0))[1]
                and chase_free(c,i,b.roles.get(i),(),human,side)]
    if c.sight.withdrawing:pursuit_orders(c,side,candidates,actions)
    for pos in seen:
        anchor=next((z for z in own if own[z]['fight'] and .45<=dist(b.units[z],pos)<=2.),None)
        for i in candidates:
            start=b.units[i]
            if dist(start,pos)>8:continue
            if c.can_ambush(i) and not c.watch(i):
                for summit,base in ROUTES:
                    if dist(summit,start)<2.2 and dist(base,pos)<2.8:
                        actions.append((89-dist(start,summit),i,'移動',base))
                        break
            if not anchor:continue
            x,z=pos
            a,d=b.units[anchor]
            length=dist(pos,(a,d))
            for span in (1.6,1.1,2.1):
                dest=(int(x+span*(x-a)/length),int(z+span*(z-d)/length))
                if land(*dest) and c.sight.across(pos,dest) and c.sight.across(start,dest):
                    actions.append((80-dist(start,dest),i,'移動',dest))
                    break

def can_help(c,row,stop,starting=True):
    rank,side,k,kr,i,ir,j,jr,site=row
    b=c.b
    sc=b.scene
    sight=c.sight
    if not sight or assigned(c,k,kr,side):return False
    if hasattr(b,'read'):
        from story_ai import players
        human=players(b)
        if human is None or k in human:return False
    if side not in (0,1,2) or j not in hostile_army(b,side):return False
    if k==reserved_adviser(c,side):
        # Local aid is already limited to officers under sustained attack.
        # Risk the 軍師 only for the commander or a badly hurt defender.
        chief=c.advisers[side][0]
        if i!=chief and (site not in bases_for(b,side) or rank[0]>=4):return False
    if k in sc.bosses or k in sc.protected or k in sc.escorts:return False
    if starting and (k in c.relief or any(c.frame<c.help_after.get((side,z),0) for z in (k,i,j))
                     or c.frame<c.deployment.get(k,(None,0))[1]):return False
    loc=[]
    for who,role,team in ((k,kr,side),(i,ir,side),(j,jr,native_side(j))):
        # A retreating officer remains visible for explicit attack orders,
        # but can no longer attract a helper or keep one in pursuit.
        if (who in stop or who in sight.inactive or who in sight.withdrawing
                or who in c.hidden or who not in b.units
                or who not in army(team) or b.roles.get(who)!=role):return False
        q=next((q for q in sight.units.get(who,()) if not q.sub and q.role==role and q.team==team),None)
        if not q or sc.base_at(q.x*1000,q.z*1000)!=site:return False
        loc.append(q)
    a,d,e=loc
    if not sight.spotted(e.team,(e.x,e.z),e.y,observer_side=side) or not c.visible(j,side):return False
    for left,right,limit in ((a,d,2.65),(a,e,1.6 if starting else 2.65),(d,e,2.65)):
        p,t=(left.x,left.z),(right.x,right.z)
        gap=dist(p,t)
        if (gap>limit or abs(left.y-right.y)>1.4 or not sight.across(p,t)
                or not clear_path(sc.grid,*p,*t,gap)):return False
    return True

def respond(c,stop,side_filter=(0,1,2),due=None):
    """One short native counterattack. Keep human assignments and story units intact."""
    b=c.b
    f=c.frame
    if not c.sight or abs(f-c.status.get('frame',0))>60:return False
    def valid(row):
        c.refresh_sight()
        return can_help(c,row,stop)
    for k,(row,until,anchor) in list(c.relief.items()):
        _,side,_,kr,i,ir,j,jr,site=row
        if side not in side_filter:continue
        if (k not in b.units or b.roles.get(k)!=kr or k not in army(side)
                or assigned(c,k,kr,side) or k in c.retiring or k in c.plans or k in c.sight.inactive):
            c.relief.pop(k)
            continue
        if k in stop:continue
        if f<until and can_help(c,row,stop,False):
            if site is not None or dist(b.units[k],(anchor[0]+.5,anchor[1]+.5))<=3.:continue
        # End a pursuit even if the target went out of sight. Rejoin the
        # local objective rather than following a fleeing officer across the map.
        def resume():
            c.refresh_sight()
            return (k in b.units and b.roles.get(k)==kr and k in army(side)
                    and c.sight and k not in c.sight.inactive and not assigned(c,k,kr,side) and k not in stop
                    and (cmd[3]!=6 or site in bases_for(b,side))
                    and (cmd[3]!=4 or site in enemies_bases(b,side)))
        if site in bases_for(b,side):
            cmd=guard(k,site)
        elif site in enemies_bases(b,side):
            # A rescue must not turn into an assault if the fort fell.
            cmd=hold(k,*validpoint(b.units[k])) if k==reserved_adviser(c,side) else capture(k,site)
        else:cmd=waypoint(k,*anchor)
        if b.issue(k,cmd,shortname(k)+' 返回戰線',None,False,check=resume) is not False:
            c.states[k]='返回戰線'
            c.relief.pop(k)
            return True
    if due is None:due=f>=c.think_after
    if not due:return False
    # Preserve existing urgency order within each group of helpers.
    aid=c.status.get('local_aid',())
    for row in sorted(aid,key=lambda r:r[2]==reserved_adviser(c,r[1])):
        _,side,k,_,i,_,j,_,site=row
        if side not in side_filter:continue
        if not can_help(c,row,stop):continue
        if any(r[1]==side and (r[4]==i or r[6]==j) for r,_,_ in c.relief.values()):continue
        anchor=validpoint(b.units[k])
        if not local_attack(c,side,k,attack(k,j),'就近支援',lambda:valid(row),support=i):continue
        c.states[k]='支援'+shortname(i)
        c.relief[k]=(row,f+8*FPS,anchor)
        for key in (k,i,j):c.help_after[side,key]=f+20*FPS
        return True
    return False

def recovering_here(c,ai,i,site,row):
    """Do not buy a second retreat to an uncontested guard post at our feet."""
    prior=getattr(ai,'recovery_posts',{}).get(i)
    if (prior!=(c.token,c.b.roles.get(i),site) or site not in c.b.scene.forts
            or row.get('fight') or c.posture(i).get('combat')):return False
    return dist(c.b.units[i],c.b.scene.forts[site])<=2.5


def committed_orders(c,ai,rows):
    """Shield a paid charge pair and recovering guards from voluntary diversions.

    Follow the actual destination, including a free reroute after a capture.
    Rescue checks still run first. No sight of an enemy is needed here.
    """
    if not ai:return set()
    side=ai.side
    recovery=getattr(ai,'recovery_posts',{})
    protected={i for i,role in ai.charges.team.items()
               if i in army(side) and c.b.roles.get(i)==role and i not in c.manual}
    held=bases_for(c.b,side)-enemies_bases(c.b,side)
    for i,(dest,*_) in c.retiring.items():
        # Withdrawing officers are deliberately absent from war.units.
        # The acknowledged retreat and bridge identity survive that gap.
        if i in army(side) and i in c.b.units and dest in held:
            recovery[i]=(c.token,c.b.roles.get(i),dest)
    for i,(token,role,dest) in tuple(recovery.items()):
        row=rows.get(i,{})
        if (token!=c.token or i not in c.b.units or role!=c.b.roles.get(i)
                or i not in army(side) or dest not in held or i in c.manual
                or i in c.assignments or i in c.targets or story_locked(c,i)
                or row.get('hp',0)>=RETREAT_HP or (i not in c.retiring and
                   row.get('site')!=dest and dist(c.b.units[i],c.b.scene.forts[dest])>2.5)):
            del recovery[i]
        else:protected.add(i)
    ai.recovery_posts=recovery
    return protected


def siege_tick(c,frame):
    # A combat report can span several movement ticks. Keep the local
    # ladder waypoint current while orders are active, using battle time.
    now=getattr(c,'frame',frame)
    if (getattr(c,'storming',None) or getattr(c,'native_ladders',False)) and 0<=now-frame<=FPS:return now
    return frame

def besiege(c):
    """Dual and classic retain siege guidance without strategic orders."""
    state=c.status
    f=state.get('frame',0)
    tick=siege_tick(c,f)
    if f<5*FPS or tick<c.check_after:return
    b=c.b
    if b.pending or c.inflight or any(job[0] not in c.stagger for job in c.jobs):return
    stop=set(c.stagger)|set(c.retiring)|set(c.plans)|set(c.busy)
    stop.update(job[0] for job in c.jobs)
    stop.update(int(i) for i in state.get('retreat_speed',{}).get('owners',()))
    stop.update(int(i) for i in state.get('retreat_preparing',{}))
    c.check_after=next_guide(c,tick)
    # An existing support order can outlive a change of command mode.
    if c.relief and respond(c,stop,due=False):return
    stop.update(siege_contacts(c))
    storm(c,stop) or garrison(c,stop)

def _field_turn(c,side,clock,rows,stop,rear,f):
    """Each CPU uses its own clock and budget. The native queue is shared."""
    sc=c.b.scene
    committed=set(getattr(c,'storming',{}))
    due=f>=clock.think_after
    # Preserve local blue assistance in single-player. Never volunteer the
    # other commander's officers, even when both share a combat index.
    helpers=(0,1) if side==1 else (2,)
    if (due or c.relief) and respond(c,stop|committed,helpers,due):
        if due:clock.think_after=f+2*FPS
        return True
    if not due:return False
    clock.think_after=f+2*FPS
    if f<clock.move_after or c.points is None:return False
    clock.move_after=f+2*FPS
    stop=stop|set(getattr(c,'marches',()))|set(c.relief)|set(c.manual)|set(c.targets)
    own={i:u for i,u in rows.items() if i not in stop and i in c.b.units
         and i in army(side) and u['role']==c.b.roles.get(i)}
    available={i:u for i,u in own.items() if i not in sc.bosses and i not in sc.protected
               and i not in sc.escorts and i not in committed and i not in rear}
    actions=[]
    counter(c,available,own,actions,side)
    if side==1 and c.offensive is None:c.offensive=Offensive(sc)
    commander=c.offensive if side==1 else c.yellow_offensive
    commander.decide(c,rows,stop|committed,actions)
    # Strategy requests have their own transport. Only serialize native orders.
    return bool(c.b.pending or c.inflight or any(job[0] not in c.stagger for job in c.jobs))

def field_rows(war,side):
    """Ignore snapshots predating a side change, even if the officer is unchanged."""
    roster=army(side)
    return {int(i):u for i,u in war.get('units',{}).items()
            if int(i) in roster and u.get('command_side',side)==side}

def manage(c,folder):
    state=c.status
    w=state.get('war',{})
    mode=w.get('mode')
    b=c.b
    sc=b.scene
    third=three_way(b)
    if mode!=CPU and not (third and mode==DUAL):return
    if mode==DUAL and c.offensive:c.offensive.release(c)
    sides=[side for side in ((1,2) if third else (1,)) if cpu_side(side,mode) and opponents_of(b,side)]
    if third:
        if 2 not in sides and getattr(c,'yellow_offensive',None):c.yellow_offensive.release(c)
        if 2 not in sides:
            for i,(row,_,_) in list(c.relief.items()):
                if row[1]==2:c.relief.pop(i)
        # Rotate priority each time a faction uses the native order queue.
        if getattr(c,'next_cpu',1)==2:sides.reverse()
    f=state.get('frame',0)
    tick=siege_tick(c,f)
    if f<5*FPS or tick<c.check_after:return
    if b.pending or c.inflight or any(job[0] not in c.stagger for job in c.jobs):return
    stop=set(c.stagger)|set(c.retiring)|set(c.plans)|set(c.busy)
    stop.update(job[0] for job in c.jobs)
    stop.update(int(i) for i in state.get('retreat_speed',{}).get('owners',()))
    stop.update(int(i) for i in state.get('retreat_preparing',{}))
    c.check_after=next_guide(c,tick)
    if mode==DUAL and c.relief and respond(c,stop,(0,1),due=False):return
    if 2 in sides and not getattr(c,'yellow_offensive',None):
        c.yellow_offensive=Offensive(sc,2)
    turns=[]
    for side in sides:
        rows=field_rows(w,side)
        clock=c if side==1 else c.yellow_offensive
        turns.append((side,clock,rows))
        if c.points is not None and c.token:
            if side==1 and c.offensive is None:c.offensive=Offensive(sc)
            commander=c.offensive if side==1 else c.yellow_offensive
            stop.update(committed_orders(c,commander,rows))
            if f<getattr(clock,'rescue_after',0):continue
            clock.rescue_after=f+12
            if last_pursuit.pursue(c,commander,rows,stop) or commander.retreat(c,rows):
                if third:c.next_cpu=3-side
                return
    rear={i for side in (0,*sides) if (i:=reserved_adviser(c,side)) is not None}
    siege_stop=stop|rear|siege_contacts(c)
    if storm(c,siege_stop) or garrison(c,siege_stop):return
    if tick>f and f<getattr(c,'last_field_check',0):return
    c.last_field_check=f+12
    for side,clock,rows in turns:
        if _field_turn(c,side,clock,rows,stop,rear,f):
            if third:c.next_cpu=3-side
            return
