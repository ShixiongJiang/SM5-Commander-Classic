"""Shared tactical evaluation for replays and per-faction paid field orders."""
from math import dist

from balance import ratings
from adviser_tactics import controller_zhi
from command_points import UNIT
from orders import Offline,army,bases_for
from stratagems import COSTS,KINDS,PREPARATIONS,FPS,RANGE,odds,reachable,valid_point
from strategy_orders import targets
from vision import officer_contact
from story_ai import reserved_adviser
from story_control import story_locked
from commander_rescue import scripted
from factions import cpu_side, opponents_of, hostile_army, enemies_bases, native_side


def diversion(scene,origin,danger,gates,held):
    """Draw a threat away from the fight. Prefer short clear routes, never a teleport."""
    dx,dz=origin[0]-danger[0],origin[1]-danger[1]
    points=[]
    for a,b in ((1,0),(0,1),(-1,0),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1)):
        for n in ((3,2) if a*b else (4,3)):
            p=int(origin[0])+a*n,int(origin[1])+b*n
            if not valid_point(p) or not 0<scene.grid[96*p[1]+p[0]]<128:continue
            centre=(p[0]+.5,p[1]+.5)
            if dist(centre,danger)-dist(origin,danger)<2.:continue
            points.append((dist(centre,danger),dx*a+dz*b,p))
    for _,_,p in sorted(points,reverse=True):
        if reachable(scene,origin,p,gates,held):return p


def forecast(kind, base, adviser_zhi=None, officers=(None,None)):
    """Expected control seconds using visible officers, without hidden auras."""
    from adviser_relief import personal_tactic, personal_immunity
    from adviser_tactics import adjusted
    from personality import LABELS
    src, dst = (LABELS.get(role, ()) for role in officers)
    probability, duration = base
    if personal_immunity(dst,kind):
        return 0.
    probability = personal_tactic(src,kind,probability)
    if adviser_zhi is not None:
        probability = adjusted(probability, *adviser_zhi, guaranteed='伏龍' in src)
    return probability*.01*duration


def visible_chiefs(c,human,side=1):
    seen={}
    for j in hostile_army(c.b,side):
        if j in human or j in c.stagger or j in c.sight.inactive or j in c.sight.withdrawing:continue
        point=officer_contact(c,j,side)
        if point is not None:seen[j]=point
    return seen


def approach(c,commander,seen):
    """Estimate approach from consecutive *visible* samples, scoped to one army."""
    last=getattr(commander,'strategy_scouts',{})
    commander.strategy_scouts={i:(c.token,c.frame,c.b.roles[i],p) for i,p in seen.items()}
    return {i:(pos,(c.frame-frame)/FPS) for i,(token,frame,role,pos) in last.items()
            if token==c.token and i in seen and c.b.roles.get(i)==role
            and 0<c.frame-frame<=5*FPS}


def safe_setup(c,point,site,kind,seen,tracks,stock,priority):
    """Prepare for a timely entry or cover a key base with spare points."""
    from strategy_traps import PREP_TIME,ROCK_REACH
    from battle_forecast import MARCH_SPEED
    # Approximate entry distance. A visible enemy already crossing the
    # boundary cannot be hit merely by arming the trap underneath him.
    radius=ROCK_REACH if kind=='落石準備' else 3.
    opportunity=False
    for j,p in seen.items():
        gap=dist(point,p)
        if gap>25.:continue
        if kind=='火計準備' and site is not None and c.b.scene.base_at(p[0]*1000,p[1]*1000)==site:
            return False
        if j in tracks:
            before,seconds=tracks[j]
            speed=(dist(before,point)-gap)/seconds
            if speed<.05:continue
        else:
            # One sighting is insufficient to assume a slow attacker.
            speed=MARCH_SPEED
        eta=(gap-radius)/speed
        if eta<=PREP_TIME/FPS:return False
        if eta<=90.:opportunity=True
    # Unobserved contact is possible. Cover a key base only with surplus.
    return opportunity or (priority and stock>=COSTS[kind]+1)


def prepare(c,commander,rows,stop,human,side,seen,available):
    """Lay one trap ahead of visible attackers or guard a threatened approach."""
    options=c.status.get('trap_eligibility')
    if not options or available<min(COSTS[k] for k in PREPARATIONS):return
    from skills import SKILL_TYPES
    tracks=approach(c,commander,seen)
    sc=c.b.scene
    armed=[row for row in c.status.get('trap_preparations',{}).values()
           if row.get('command_side',row['team'])==side]
    held=bases_for(c.b,side)
    enemy=enemies_bases(c.b,side)
    choices=[]
    for i,row in rows.items():
        if (i not in army(side) or i in stop or i in human or i in c.manual or story_locked(c,i)
                or i in c.targets or i in c.assignments
                or i in commander.blocked or i in commander.advancing or i in commander.preparing
                or i in commander.charges.team or i in sc.escorts or i in c.b.scene.linked
                or c.frame<commander.native.get(i,0)
                or i not in c.b.units or row['role']!=c.b.roles.get(i)
                or row['hp']<400 or row.get('fight') or not c.posture(i).get('general')
                or c.posture(i).get('combat') or i in c.relief or i in c.targets or i in c.marches
                or c.story and (i in c.story.actors or i in c.story.preparing or i in c.story.assigned)):
            continue
        state=options.get(str(i),{})
        point=state.get('point')
        if not point:continue
        site=state.get('site')
        owned=site is not None and site in held
        nearby=[p for p in seen.values() if dist(p,point)<=13.]
        # A charge at the doorstep is too late for a thirty-second preparation.
        if any(dist(p,point)<4.5 for p in nearby):continue
        rear=min((dist(point,sc.forts[j]) for j in enemy if j in sc.forts),default=96.)
        # Don't drain the wallet on speculative traps far from the front.
        if not nearby and available<min(COSTS[k] for k in PREPARATIONS)+1 and rear>18.:continue
        zhi=ratings(row['role'])[2]
        for kind in PREPARATIONS:
            if COSTS[kind]>available or state.get(kind)!='':continue
            if any(r['kind']==kind and (site is not None and r.get('site')==site
                     or r.get('point') and dist(point,r['point'])<4.) for r in armed):continue
            if kind=='落石準備':
                feet=state.get('feet') or ()
                # Prefer a sighted approach in the actual lower regions.
                relevant=[p for p in nearby if 0<=p[0]<96 and 0<=p[1]<96
                          and sc.grid[int(p[1])*96+int(p[0])] in feet]
                if not relevant and (available<COSTS[kind]+1 or rear>25.):continue
            else:
                relevant=nearby
                if not relevant and not owned and (available<COSTS[kind]+1 or rear>18.):continue
            key=owned and (site in commander.objectives or commander.sizes[site][1]>=180 or available>=4 and rear<=18.)
            if not safe_setup(c,point,site,kind,seen,tracks,available,key):continue
            if not c.strategy_allowed(side,i,kind,automatic=side!=0):continue
            score=6.+4.*(zhi/100.)**3+2.*min(3,len(relevant))
            if SKILL_TYPES.get(row['role'])==kind[:-2]:score+=1.
            if owned and (site in commander.objectives or commander.sizes[site][1]>=180):score+=1.
            if rear<=18.:score+=1.
            choices.append((score,i,kind,None))
    return max(choices,default=None)


def choose(c,commander,rows,stop,human,side=1):
    """Return a legal affordable opportunity. Side 0 evaluates F6 in replays only."""
    b=c.b
    scene=b.scene
    available=c.strategy_points.available(side)//UNIT
    if available<min(COSTS.values()):return
    seen=visible_chiefs(c,human,side)
    if not seen:return prepare(c,commander,rows,stop,human,side,seen,available)
    held=enemies_bases(b,side)
    ours=bases_for(b,side)-held
    gates=c.sight.gates
    if gates is None:return
    guards=[(q.team,(q.x,q.z)) for enemy in opponents_of(b,side) for q in c.sight.sides[enemy]
            if q.owner-60 in held and c.sight.spotted(enemy,(q.x,q.z),q.y,observer_side=side)]
    choices=[]
    staff={a:controller_zhi(c,a) for a in (side,*opponents_of(b,side))}
    adviser=reserved_adviser(c,side)
    leaders={k:b.units[k] for k in getattr(c,'advisers',{}).get(side,())
             if k in b.units and k in army(side)}
    for i,row in rows.items():
        if (i not in army(side) or i in stop or i in human or i in c.manual or story_locked(c,i)
                or i in commander.preparing or i in commander.blocked
                or i in c.assaults or i in c.strategy_pending or i in c.plans or i in c.assignments
                or i not in b.units or row['role']!=b.roles.get(i) or row['hp']<400
                or not c.posture(i).get('general') or c.story and i in c.story.preparing):continue
        if i in commander.charges.team or scripted(c,commander,i):continue
        origin=b.units[i]
        lead,brave,zhi,_=ratings(row['role'])
        for j in targets(c,side,i,automatic=side!=0):
            if j not in seen or story_locked(c,j):continue
            p=seen[j]
            gap=dist(origin,p)
            if gap>RANGE:continue
            intel=ratings(b.roles[j])[2]
            victim_side=native_side(j)
            base=odds(zhi,intel)
            pair=staff[side],staff.get(victim_side)
            values={kind:forecast(kind,base,pair,(row['role'],b.roles[j])) for kind in KINDS}
            if max(values.values())<4.:continue
            enemy=c.posture(j)
            threat=1.+min(100,enemy.get('soldiers',0))/200.
            if enemy.get('surge_end',0)>c.frame:threat+=.5
            site=scene.base_at(1000*p[0],1000*p[1])
            here=scene.base_at(1000*origin[0],1000*origin[1])
            defending=site in ours or here in ours and gap<=3.
            contact=gap<=1.6 or row.get('fight') or enemy.get('combat')
            friends=[point for k,point in seen.items() if k!=j and k in army(victim_side) and dist(point,p)<=2.65]
            nearby=friends+[point for team,point in guards if team==victim_side and dist(point,p)<=2.65]
            score=threat
            danger_to_staff=any(dist(p,pt)<=2.65 for pt in leaders.values())
            if danger_to_staff:score*=1.4
            if not (defending or contact or danger_to_staff or enemy.get('surge_end',0)>c.frame
                    or site in held or nearby or available>=3):continue
            if nearby and values['離間']>=4.:
                # A tight enemy formation can hurt itself immediately.
                closest=min(dist(p,q) for q in nearby)
                choices.append((values['離間']*score*(1.9-.18*closest),i,j,'離間',None))
            if values['偽報']>=4. and (defending or enemy.get('surge_end',0)>c.frame or row['hp']<550 and contact):
                # Pull an attacker off our position or away from an exposed officer.
                danger=origin
                if site in ours:
                    x,z=scene.forts[site]
                    danger=(x+.5,z+.5)
                choices.append((values['偽報']*score*(1.55 if defending else 1.35),i,j,'偽報',danger))
            if values['挑釁']>=4. and i!=adviser and row['hp']>=550 and gap>1.1 and not nearby:
                # A healthy frontline officer can draw an isolated opponent.
                support=sum(k!=i and k in army(side) and k in b.units and dist(b.units[k],origin)<2.65 for k in rows)
                strength=(brave+lead)/200.+.2*min(2,support)
                if i in leaders:continue
                if any(dist(origin,pt)<2.65 and dist(p,pt)>2.65 for pt in leaders.values()):continue
                if not support and (row['hp']<700 or
                        c.posture(i).get('soldiers',0)+20<enemy.get('soldiers',0)):continue
                if contact or site in held or strength>=.75:
                    choices.append((values['挑釁']*score*strength,i,j,'挑釁',None))
    # If the best target is worth saving for, keep the points. A comparable
    # affordable cast is useful immediately, particularly to repel an assault.
    # Reevaluate on every decision rather than reserving for a vanished target.
    saving=0.
    tries={k:0 for k in COSTS}
    for score,i,j,kind,danger in sorted(choices,reverse=True):
        if score<6.:break
        if saving and score<.8*saving:break
        if tries[kind]>=8 or (saving and COSTS[kind]>available):continue
        tries[kind]+=1
        goal=j
        if kind=='偽報':
            point=diversion(scene,seen[j],danger,gates,bases_for(b,native_side(j)))
            if point is None:continue
            goal=(j,point)
        if kind=='挑釁' and not reachable(scene,seen[j],b.units[i],gates,bases_for(b,native_side(j))):continue
        if COSTS[kind]>available:
            saving=score
            continue
        return score,i,kind,goal
    if not saving:return prepare(c,commander,rows,stop,human,side,seen,available)


def consider(c,commander,rows,stop,human):
    """Attempt one paid strategy. A preparatory hold uses no 軍令."""
    points=getattr(c,'strategy_points',None)
    side=commander.side
    if (human is None or not cpu_side(side,c.status.get('war',{}).get('mode'))
            or not opponents_of(c.b,side)
            or points is None or points.available(side)<min(COSTS.values())*UNIT or
            not c.sight or not c.token or c.token!=c.status.get('token') or
            abs(c.frame-c.status.get('frame',0))>FPS or commander.pending):return False
    # Each army owns its own strategy wallet and pending casts.
    if any(i in army(side) for i in c.strategy_pending):return False
    # A funded, ready coordinated launch should be revalidated this turn
    # before another discretionary cast consumes the decision window.
    team=commander.charges.team
    if (team and c.points and c.points.available(side)>=len(team)*UNIT
            and all(i in commander.preparing and c.assault_ready(i) for i in team)):return False
    plan=choose(c,commander,rows,stop,human,side=side)
    if not plan:return False
    _,i,kind,goal=plan
    if story_locked(c,i):return False
    try:
        c.order(i,kind,goal,side,automatic=True,paid=True)
    except Offline:return False
    return True
