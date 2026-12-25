"""Battle-scoped strategy requests and control effects. Positions are in map tiles."""
import json
import secrets
from math import dist, isfinite
from pathlib import Path
from types import SimpleNamespace
from retreat_route import cell, path
from rockfall import AUTO_ROOT_CHANCE, auto_root_roll, auto_root_seconds, root_seconds
from adviser_relief import StatusField
from adviser_tactics import adjusted, contest

COSTS={'挑釁':1,'偽報':2,'離間':2}
KINDS=tuple(COSTS)
PREPARATIONS=('火計準備','落石準備')
ORDER_KINDS=KINDS+PREPARATIONS
COSTS.update(dict.fromkeys(PREPARATIONS,1))
RANGE=6.
FPS=60

def odds(source_zhi,target_zhi):
    def power(value):return (max(1,min(value,100))/100.)**2
    attack,defense=power(source_zhi),power(target_zhi)
    neutral=power(60)
    gain=max(0.,attack-neutral)/(1.-neutral)
    shortfall=max(0.,neutral-attack)
    # At caster INT 60..100, interpolate the chance against INT 60
    # (55..85%) and INT 100 (8..40%). Keep the old curve below 60
    # against ordinary defenders, tapering the penalty against elites.
    vs60=55+30*gain-40*shortfall
    vs100=8+32*gain-20*shortfall
    if defense<=neutral:
        chance=min(95.,vs60+40*(neutral-defense))
    elif defense<1.:
        # The defender's final point is worth ten percentage points.
        progress=(defense-neutral)/(power(99)-neutral)
        chance=vs60+(vs100+10-vs60)*progress
    else:
        chance=vs100
    return round(chance,1),round(15+10*(attack-defense),1)

def valid_point(point):
    return (isinstance(point,(list,tuple)) and len(point)==2 and
            all(type(v) in (int,float) and 1<=v<96 and isfinite(v) for v in point))

def reachable(scene,start,dest,gates=None,held=()):
    if not valid_point(start) or not valid_point(dest):return False
    a,b=cell(start),cell(dest)
    if not 0<scene.grid[b[1]*96+b[0]]<128:return False
    if a==b:return True
    # Reuse directed edges and actual gate permissions without changing scene.forts.
    view=SimpleNamespace(grid=scene.grid,area=scene.area,cells=scene.cells,forts={-1:b})
    # A siege-only view may contain blocked edges but no ordinary gates.
    return bool(path(view,{} if gates is None else gates,set(held)|{-1},a,-1))

def send_order(here,token,frame,kind,source,source_role,target,target_role,point=None,*,command_side=None,target_side=None):
    if (kind not in ORDER_KINDS or not token or
            (source==target)!=(kind in PREPARATIONS) or
            (kind in PREPARATIONS and (source_role!=target_role or point is not None)) or
            (kind=='偽報' and not valid_point(point))):raise ValueError('invalid stratagem')
    file=Path(here)/'stratagems.json'
    try:
        data=json.loads(file.read_text('utf8'))
        prior=data.get('orders',[]) if data.get('token')==token else []
    except (OSError,ValueError,AttributeError):prior=[]
    uid=secrets.token_hex(10)
    req=dict(id=uid,frame=frame,kind=kind,source=source,source_role=source_role,
             target=target,target_role=target_role,point=point if kind=='偽報' else None)
    if command_side is not None:req.update(command_side=command_side,target_side=target_side)
    tmp=file.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(token=token,orders=(prior[-31:] if isinstance(prior,list) else [])+[req])),encoding='utf8')
    tmp.replace(file)
    return uid

def location(q):
    return (q.x/1000,q.z/1000)

def followers(scene):
    # Editor-attached troops and overflow groups belong to their parent.
    # A separate general on an ordinary 護衛 order remains independent.
    return {**getattr(scene,'linked',{}),**getattr(scene,'escorts',{})}

def control(kind,frame,duration,src,dst,point=None):
    chase=kind=='挑釁'
    return dict(kind=kind,start=frame,end=frame+round(FPS*duration),team=dst.team,role=dst.role,
                source=src.owner,source_role=src.role,target=src.owner if chase else -1,
                target_role=src.role if chase else -1,point=point)

def ally_in_reach(scene,groups,leaders,who,gates,ownership,exclude=(),*,affiliations=None):
    """Look for the closest reachable allied unit or occupied garrison."""
    sides=affiliations or {}
    team=sides.get(who.owner,who.team)
    held={b for b,t in ownership.items() if sides.get(60+b,t)==team}
    attached=followers(scene)
    rows=[]
    for q in groups.values():
        if (q.team!=who.team or sides.get(q.owner,q.team)!=team or not q.count or q.owner==who.owner or q.owner in exclude or
                q.owner in attached):continue
        if q.owner<60:
            chief=leaders.get(q.owner)
            if (not chief or chief.team!=who.team or not chief.count
                    or chief.observed is not None and chief.observed<=0):continue
        elif q.owner-60 not in held:continue
        gap=dist(location(who),location(q))
        if gap<=RANGE:rows.append((gap,q.slot,q))
    tried=set()
    for gap,j,q in sorted(rows):
        tile=cell(location(q))
        if tile in tried:continue
        tried.add(tile)
        if reachable(scene,location(who),location(q),gates,held):return q

def aim(row,who,victim):
    row.update(target=victim.owner,target_role=victim.role,
               point=None if abs(who.y-victim.y)<=1400 and dist(location(who),location(victim))<=min(.75,who.reach/1000)
               else location(victim))

class Stratagems:
    def __init__(self):
        self.active={}
        self.notice=None
        self.notices=[]
        self.stamp=None
        self.seen=set()
        self.rocks_seen={}
        self.scan={}

    def incoming(self,here,token,frame):
        file=Path(here)/'stratagems.json'
        try:
            stat=file.stat()
            stamp=(stat.st_ino,stat.st_mtime_ns,stat.st_size)
            if stamp==self.stamp:return ()
            data=json.loads(file.read_text('utf8'))
            if not isinstance(data,dict) or data.get('token')!=token:
                self.stamp=stamp
                return ()
            rows=data.get('orders')
            if not isinstance(rows,list):return ()
        except (OSError,ValueError):return ()
        self.stamp=stamp
        pending=[]
        for row in rows[-32:]:
            if not isinstance(row,dict):continue
            uid=row.get('id')
            if not isinstance(uid,str) or uid in self.seen:continue
            if (row.get('kind') not in ORDER_KINDS or
                any(type(row.get(k))!=int for k in ('source','target','source_role','target_role','frame'))):continue
            if row['frame']>frame:
                self.stamp=None
                continue
            self.seen.add(uid)
            if frame-row['frame']<=2*FPS:pending.append(row)
        return pending

    def step(self,frame,scene,groups,leaders,orders,confused,gates,ownership,paused=(),players=(),
             concealed=(),withdrawals=(),draw=None,*,affiliations=None,rivals=False,adviser_zhi=None):
        sides=affiliations or {}
        def hostile(a,d):
            # SM5's combat bucket 1 contains both red and yellow. They can
            # cast on each other only during the script's rival phase.
            return a.team!=d.team or (rivals and {sides.get(a.owner),sides.get(d.owner)}=={1,2})
        from balance import ratings,is_general
        from campaign import name
        from vision import Vision
        # The panel may poll after both armies have cast. Keep every result
        # for the same five seconds as the single most recent panel message.
        if self.notices and self.notices[0]['frame']+5*FPS<=frame:
            self.notices=[r for r in self.notices if r['frame']+5*FPS>frame]
        if self.notice and self.notice['frame']+5*FPS<=frame:self.notice=None
        if self.rocks_seen:self.rocks_seen={k:t for k,t in self.rocks_seen.items() if t>frame}
        def eligible(q):
            return (q and q.count and q.team in (0,1) and is_general(q) and not q.sub and
                    q.owner not in players and q.owner not in getattr(scene,'linked',{}))
        for i,r in list(self.active.items()):
            d=leaders.get(i)
            if r['kind']=='止步' and i>=60:
                d=next((q for q in groups.values() if q.owner==i and q.count and q.team==r['team']),None)
            if (not d or i in confused or i in players or not r['start']<=frame<r['end']
                    or (r.get('rival_cast') and not rivals) or
                    r.get('command_side',sides.get(i,d.team))!=sides.get(i,d.team) or
                    d.team!=r['team'] or i<60 and d.role!=r['role']):
                self.active.pop(i)
                self.scan.pop(i,None)
                continue
            if r['kind']=='挑釁':
                a=leaders.get(r['source'])
                if not eligible(a) or a.role!=r['source_role'] or not hostile(a,d):self.active.pop(i)
            elif r['kind']=='離間':
                # Keep a close victim stable. If it moves away, recheck the
                # route and nearer allies. Lost contacts retarget at once.
                t=r['target']
                v=min((q for q in groups.values() if q.owner==t and q.count and q.team==d.team
                       and t not in players and t not in concealed and t!=i
                       and sides.get(t,q.team)==sides.get(i,d.team)
                       and (t in leaders if t<60 else ownership.get(t-60)==d.team)),
                      key=lambda q:dist(location(q),location(d)),default=None)
                if v and t<60 and (leaders[t].role!=r['target_role'] or not leaders[t].count
                        or leaders[t].observed is not None and leaders[t].observed<=0):v=None
                if (not v and t>=0 or self.scan.get(i,0)<=frame):
                    v=ally_in_reach(scene,groups,leaders,d,gates,ownership,
                                   set(players).union(concealed),affiliations=sides)
                    self.scan[i]=frame+FPS//4
                if v:
                    aim(r,d,v)
                    if v.owner in leaders:r['target_role']=leaders[v.owner].role
                else:r.update(target=-1,target_role=-1,point=None)
        sight=status=None
        for req in orders:
            if req['kind'] in PREPARATIONS:continue
            i,j=req['source'],req['target']
            a,d=leaders.get(i),leaders.get(j)
            kind=req['kind']
            point=req.get('point') if kind=='偽報' else None
            # The caster or target may have left the battle since payment.
            # Retain the accepted identities in the notice even in that case.
            title=f"{name(req['source_role'])}對{name(req['target_role'])}施展{kind}"
            self.notice=dict(id=req['id'],frame=frame,kind=kind,target=j,source=i,
                             target_role=req['target_role'],point=point,
                             text=title+'，條件已變，未生效',success=False)
            if i in sides:self.notice['command_side']=sides[i]
            self.notices.append(self.notice)
            if (not eligible(a) or not eligible(d) or not hostile(a,d) or
                    (a.role,d.role)!=(req['source_role'],req['target_role'])):continue
            self.notice['side']=a.team
            if (i in paused or i in confused or j in confused or i in self.active or j in self.active
                    or j in concealed or gates is None or dist(location(a),location(d))>RANGE):continue
            if sight is None:
                forts={b:sides.get(60+b,t) for b,t in ownership.items()}
                sight=Vision.from_groups(scene,groups.values(),gates,withdrawals,affiliations=sides).add_bases(scene,forts)
                sight.rivals=rivals
            if not (sight.observer(j,observer_side=sides.get(i,a.team)) if sides else sight.observer(j)):continue
            held={b for b,t in ownership.items() if sides.get(60+b,t)==sides.get(j,d.team)}
            if kind=='離間':
                v=ally_in_reach(scene,groups,leaders,d,gates,ownership,
                               set(players).union(concealed),affiliations=sides)
                if not v:
                    self.notice['text']=title+'，附近無可攻擊的友軍或據點'
                    continue
            elif not reachable(scene,location(d),location(a) if kind=='挑釁' else point,gates,held):continue
            chance,seconds=odds(ratings(a.role)[2],ratings(d.role)[2])
            if status is None:
                status=StatusField(scene,groups,set(paused).union(confused,withdrawals,concealed,players),
                                   ownership=ownership,affiliations=sides,rivals=rivals)
            factor=status.factor(d,kind,a)
            if not factor:
                self.notice.update(chance=0.,seconds=0.,text=title+'，對方免疫')
                continue
            base=status.strategy_chance(a,kind,chance)
            source_zhi,target_zhi=contest(scene,a,d,sides,adviser_zhi)
            chance=adjusted(base,source_zhi,target_zhi,guaranteed=status.guaranteed(a))
            seconds=round(FPS*seconds*factor)/FPS
            roll=secrets.randbelow(100000)/1000 if draw is None else draw()
            self.notice.update(chance=chance,seconds=seconds,adviser_pp=round(chance-base,3),
                               source_zhi=source_zhi,target_zhi=target_zhi)
            if roll>=chance:
                self.notice['text']=title+'，被識破'
                continue
            row=control(kind,frame,seconds,a,d,point)
            if kind=='離間':
                aim(row,d,v)
                if v.owner in leaders:row['target_role']=leaders[v.owner].role
                self.scan.pop(j,None)
            if j in sides:row['command_side']=sides[j]
            if a.team==d.team:row['rival_cast']=True
            self.active[j]=row
            display=f'{seconds:.2f}'.rstrip('0').rstrip('.')
            self.notice.update(text=title+f'成功，持續{display}秒',success=True)
        return self.active

    def rocks(self,frame,hits,scene,groups,leaders,confused,players=(),*,origins=None,token=None,
              paused=(),affiliations=None,ownership=None):
        from balance import ratings
        # A cast may hit both the officer and several soldiers, repeatedly.
        # Only its first paid hit on a formation can start the stop timer.
        attached=followers(scene)
        # A paid trap hit keeps its original caster even if the game has
        # recycled the source slot. Normal specials still use live groups.
        origins=origins or {}
        status=None
        for source,slot,started in sorted(hits):
            a=origins.get((source,slot,started),groups.get(source))
            v=groups.get(slot)
            if not a or not v or v.team==a.team:continue
            i=attached.get(v.owner,v.owner)
            d=leaders.get(i) if i<60 else v
            if not d or d.team!=v.team or i in players or i<2:continue
            prepared=(source,slot,started) in origins
            # One draw per independent formation, even if a soldier is hit
            # first or the native slot changes when the camera moves.
            key=(a.key if prepared else (a.team,a.owner,a.role),started,i,d.team,prepared)
            if key in self.rocks_seen:continue
            self.rocks_seen[key]=frame+30*FPS
            if i not in confused and i not in self.active:
                # A soldier, attached officer or escort uses its independent
                # formation leader's resistance, even if hit before the leader.
                if status is None:
                    status=StatusField(scene,groups,set(paused).union(confused,players),
                                       ownership=ownership,affiliations=affiliations)
                factor=status.factor(d,'止步',a)
                if not factor:continue
                chance=(1. if prepared else AUTO_ROOT_CHANCE)*status.chance(a)
                if chance<1 and auto_root_roll(token,a.team,a.owner,started,i)>=chance:
                    continue
                seconds=root_seconds if prepared else auto_root_seconds
                duration=seconds(ratings(a.role)[2],ratings(d.role)[2])*factor
                self.active[i]=control('止步',frame,duration,a,d)

    def expand(self,scene,groups,confused):
        if not self.active:return {}
        expanded=dict(self.active)
        for i,parent in followers(scene).items():
            if parent not in self.active or i in confused:continue
            row=self.active[parent]
            if any(q.owner==i and q.team==row['team'] for q in groups.values()):expanded[i]=row
        return expanded

    def report(self):
        return {str(i):dict(row) for i,row in self.active.items()}
