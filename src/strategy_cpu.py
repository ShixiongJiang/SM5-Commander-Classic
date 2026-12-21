"""Shared tactical evaluation for replays and per-faction paid field orders."""
from math import dist

from balance import ratings
from command_points import UNIT
from orders import Offline,army,bases_for
from stratagems import COSTS,PREPARATIONS,FPS,RANGE,odds,reachable,valid_point
from strategy_orders import targets
from story_ai import reserved_adviser
from story_control import story_locked
from factions import cpu_side, opponents_of, hostile_army, enemies_bases, native_side, three_way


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


def visible_chiefs(c,human,side=1):
    seen={}
    for j in hostile_army(c.b,side):
        enemy=native_side(j)
        if (j in human or j in c.stagger or j in c.hidden or j not in c.b.units
                or j in c.sight.inactive or j in c.sight.withdrawing or not c.visible(j,side)):continue
        # The panel may have spotted just a distant detachment. Do not
        # infer the location of an unseen commander from that contact.
        for q in c.sight.units.get(j,()):
            if (not q.sub and q.team==enemy and q.officer_alive and c.b.roles.get(j)==q.role and
                    c.sight.spotted(enemy,(q.x,q.z),q.y,observer_side=side)):
                seen[j]=(q.x,q.z)
                break
    return seen


def prepare(c,commander,rows,stop,human,side,seen,available):
    """Lay one trap ahead of visible attackers or guard a threatened approach."""
    options=c.status.get('trap_eligibility')
    if not options or available<min(COSTS[k] for k in PREPARATIONS):return
    from skills import SKILL_TYPES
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
        if not nearby and available<3 and rear>18.:continue
        zhi=ratings(row['role'])[2]
        for kind in PREPARATIONS:
            if state.get(kind)!='':continue
            if any(r['kind']==kind and (site is not None and r.get('site')==site
                     or r.get('point') and dist(point,r['point'])<4.) for r in armed):continue
            if kind=='落石準備':
                feet=state.get('feet') or ()
                # Prefer a sighted approach in the actual lower regions.
                relevant=[p for p in nearby if 0<=p[0]<96 and 0<=p[1]<96
                          and sc.grid[int(p[1])*96+int(p[0])] in feet]
                if not relevant and (available<3 or rear>25.):continue
            else:
                relevant=nearby
                if not relevant and not owned and (available<3 or rear>18.):continue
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
    adviser=reserved_adviser(c,side)
    for i,row in rows.items():
        if (i not in army(side) or i in stop or i in human or i in c.manual or story_locked(c,i)
                or i in commander.preparing or i in commander.blocked
                or i in c.assaults or i in c.strategy_pending or i in c.plans or i in c.assignments
                or i not in b.units or row['role']!=b.roles.get(i) or row['hp']<400
                or not c.posture(i).get('general') or c.story and i in c.story.preparing):continue
        origin=b.units[i]
        lead,brave,zhi,_=ratings(row['role'])
        for j in targets(c,side,i,automatic=side!=0):
            if j not in seen:continue
            p=seen[j]
            gap=dist(origin,p)
            if gap>RANGE:continue
            intel=ratings(b.roles[j])[2]
            chance,seconds=odds(zhi,intel)
            # Expected seconds of control, including a failed roll.
            value=chance*.01*seconds
            if value<4.:continue
            enemy=c.posture(j)
            threat=1.+min(100,enemy.get('soldiers',0))/200.
            if enemy.get('surge_end',0)>c.frame:threat+=.5
            site=scene.base_at(1000*p[0],1000*p[1])
            here=scene.base_at(1000*origin[0],1000*origin[1])
            defending=site in ours or here in ours and gap<=3.
            contact=gap<=1.6 or row.get('fight') or enemy.get('combat')
            victim_side=native_side(j)
            friends=[point for k,point in seen.items() if k!=j and k in army(victim_side) and dist(point,p)<=2.65]
            nearby=friends+[point for team,point in guards if team==victim_side and dist(point,p)<=2.65]
            score=value*threat
            if nearby:
                # A tight enemy formation can hurt itself immediately.
                closest=min(dist(p,q) for q in nearby)
                choices.append((score*(1.9-.18*closest),i,j,'離間',None))
            if defending or enemy.get('surge_end',0)>c.frame or row['hp']<550 and contact:
                # Pull an attacker off our position or away from an exposed officer.
                danger=origin
                if site in ours:
                    x,z=scene.forts[site]
                    danger=(x+.5,z+.5)
                choices.append((score*(1.55 if defending else 1.35),i,j,'偽報',danger))
            if i!=adviser and row['hp']>=550 and gap>1.1 and not nearby:
                # A healthy frontline officer can draw an isolated opponent.
                support=sum(k!=i and k in army(side) and k in b.units and dist(b.units[k],origin)<2.65 for k in rows)
                strength=(brave+lead)/200.+.2*min(2,support)
                if contact or site in held or strength>=.75:
                    choices.append((score*strength,i,j,'挑釁',None))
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
    if c.strategy_pending and (not three_way(c.b) or any(i in army(side) for i in c.strategy_pending)):return False
    plan=choose(c,commander,rows,stop,human,side=side)
    if not plan:return False
    _,i,kind,goal=plan
    if story_locked(c,i):return False
    try:
        c.order(i,kind,goal,side,automatic=True,paid=True)
    except Offline:return False
    return True
