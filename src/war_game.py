"""Battle-local strategy rules for the existing F6/F7 Commander simulation."""
from math import hypot
import json,os
from factions import three_way
from unit_matchups import MOUNTS
from balance import troop_type,RANGED,is_general
from war_ground import Ground,open_line,ranks
from collections import defaultdict,deque

FPS=60
CPU,DUAL,CLASSIC='人機','雙人','原軍令'
MODES=(CPU,DUAL,CLASSIC)

def live_scope(pid,session=None,token=None):
    """Identify one launch, one deployment and (when running) one battle."""
    run=os.environ.get('SM5_COMMAND_RUN') or ('game-'+str(pid) if pid else None)
    return (run,session or None,token or None) if run else None

def panel_scope(m):
    game=getattr(m,'game',None)
    if game is None:return live_scope(None)
    # Only an attached Bridge has a live deployment session.
    if not hasattr(game,'active'):return None
    session=game.session if game.active and getattr(m,'ai',None) else None
    token=getattr(m.ai,'token',None) if session and game.frame else None
    return live_scope(game.pid,session,token)

def read_mode(path,scope=None):
    try:
        text=path.read_text('utf8').strip()
        if scope is None:
            return text if text in MODES else CPU
        # Old unscoped requests, abandoned previews and previous launches
        # cannot give a player's red slot to a different battle.
        doc=json.loads(text)
        if not isinstance(doc,dict) or doc.get('mode') not in MODES:return CPU
        run,session,token=scope
        if not run or doc.get('run')!=run:return CPU
        if doc.get('session') not in (None,session):return CPU
        if doc.get('token') not in (None,token):return CPU
        return doc['mode']
    except (OSError,ValueError):return CPU

def preference(folder,scope=None):
    return read_mode(folder/'war-mode.txt',scope)

def atomic(path,body):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(body,'utf8')
    tmp.replace(path)

def mode_save(folder,mode,scope=None):
    if mode not in MODES:return
    if scope is not None:
        run,session,token=scope
        mode=json.dumps(dict(mode=mode,run=run,session=session,token=token),ensure_ascii=False)
    atomic(folder/'war-mode.txt',mode)

class Battle:
    """Keep control mode, terrain and a per-target front line."""
    def __init__(self,sc,mode=CPU,folder=None,*,single_default=False,scope=None):
        self.scope=scope
        self.scene=sc
        self.mode=mode
        self.folder=folder
        self.single_default=single_default
        self.last=None
        self.ground=None
        self.pressure={}
        self.aid=[]
        self.report={'mode':mode,'units':{}}

    def fresh(self):
        mode=CPU if self.single_default else self.mode
        if self.folder:mode=preference(self.folder,self.scope)
        return Battle(self.scene,mode,self.folder,single_default=self.single_default,scope=self.scope)

    def select_mode(self,frame,token=None):
        # In the live game a selection applies to just this battle. The
        # editor can choose before deployment and F6 can switch in combat.
        # Claim each request atomically so a second click is never erased.
        if not self.folder:return
        request=self.folder/'war-mode.txt'
        if not request.is_file():return
        if self.single_default and frame>0:
            try:request=request.replace(self.folder/'war-mode.used')
            except OSError:return
        scope=(*self.scope[:2],token) if self.scope else None
        self.mode=read_mode(request,scope)

    def update(self,frame,cmd,leaders,gates,conf,blocked):
        publish=(self.last is None or frame-self.last>=12 or frame<self.last
                 or self.single_default and self.last==0 and frame>0)
        if publish:
            if self.last is not None and (frame<self.last or frame-self.last>60):
                self.pressure.clear()
            self.aid=[]
            self.last=frame
            self.select_mode(frame,getattr(conf,"token",None))
            self.report={'mode':self.mode,'units':{}}
        has_cpu=self.mode==CPU or self.mode==DUAL and three_way(self.scene)
        if not has_cpu or frame<=0 or gates is None:
            self.pressure.clear()
            self.aid=[]
        if frame<=0 or gates is None:return
        if self.mode!=CLASSIC:
            if self.ground is None or gates!=self.ground.gates:self.ground=Ground(self.scene,gates)
            cmd.war=self
            cmd.line=ranks(cmd,self.ground)
            from combat_rules import frontage
            frontage(cmd.groups,cmd)
        # Keep the battle report available during withdrawals in classic.
        if not publish or (not has_cpu and not cmd.withdrawing):return
        fight=set()
        incoming=defaultdict(list)
        contact=defaultdict(set)
        for a in cmd.groups.values():
            d=cmd.groups.get(a.target)
            if (d and a.team!=d.team and not cmd.locked(a) and d.owner not in cmd.concealed
                and abs(a.y-d.y)<=1400 and hypot(a.x-d.x,a.z-d.z)<=a.reach
                and open_line(self.scene,gates,a,d)):
                # A fleeing opponent alone is not a standing fight.
                if a.owner not in cmd.withdrawing and d.owner not in cmd.withdrawing:
                    fight.update((a.owner,d.owner))
                if not has_cpu:continue
                if (a.owner in blocked or d.owner in blocked or a.owner in cmd.withdrawing
                        or d.owner in cmd.withdrawing):continue
                row=cmd.line.get(a.slot)
                if not row or not (row[0] or row[1] and cmd.ranged_fraction(a)):continue
                contact[a.owner].add(d.slot)
                if not d.sub and is_general(d) and a.owner in leaders:
                    incoming[d.owner].append(a.owner)
        if has_cpu:self.local_aid(frame,cmd,leaders,gates,blocked,incoming,contact)
        sides=getattr(cmd,'affiliations',{})
        self.report['units']={i:dict(role=q.role,fight=i in fight,site=self.scene.base_at(q.x,q.z),
                                   hp=round(q.observed if q.observed is not None else q.hp))
                    for i,q in leaders.items() if q.team==1 and is_general(q)
                    and i not in blocked and not cmd.locked(q)}
        if sides:
            for i,u in self.report['units'].items():u['command_side']=sides.get(i,leaders[i].team)

    def local_aid(self,frame,cmd,leaders,gates,blocked,incoming,contact):
        """Only published, in-range attack links establish pressure. No extra hits."""
        sc=self.scene
        def life(q):return q.observed if q.observed is not None else q.hp
        def near(a,b,span):
            return hypot(a.x-b.x,a.z-b.z)<=span and open_line(sc,gates,a,b)
        field={i:q for i,q in leaders.items() if i not in blocked and is_general(q)
               and not cmd.locked(q) and life(q)>10}
        locations={i:sc.base_at(q.x,q.z) for i,q in field.items()}
        active={}
        for i,ids in incoming.items():
            if i not in field:continue
            hurt=field[i]
            attackers={(j,field[j].key) for j in ids if j in field and field[j].team!=hurt.team
                       and locations[j]==locations[i] and near(field[j],hurt,2650)}
            if not attackers:continue
            sides=getattr(cmd,'affiliations',{})
            side=sides.get(i,hurt.team)
            if self.mode==DUAL and side!=2:continue
            key=(side,hurt.key)
            history=active[key]=self.pressure.get(key,deque())
            history.append((frame,life(hurt),attackers))
            while history and history[0][0]<frame-5*FPS:history.popleft()
            if (history[0][0]>frame-2*FPS or life(hurt)>850 or
                max(h for _,h,_ in history)-life(hurt)<5):continue
            # The current threat must have been attacking this officer before.
            sustained=set().union(*(v for f,_,v in history if f<=frame-2*FPS))
            for j,_ in attackers & sustained:
                foe=field[j]
                contact_hits={k for k in contact if k!=i and foe.slot in contact[k]}
                if len(contact_hits)>=2:continue
                for k,helper in field.items():
                    if (helper.team!=hurt.team or sides.get(k,helper.team)!=side or k==i or life(helper)<450 or
                        k in sc.bosses or k in sc.protected or k in sc.escorts or
                        locations[k]!=locations[i] or k in contact_hits):continue
                    if not near(helper,hurt,2650) or not near(helper,foe,1600):continue
                    targets=[cmd.groups[slot] for slot in contact.get(k,())]
                    if any(not t.sub and is_general(t) for t in targets):continue
                    if targets and not any(t.owner==j or t.owner>=60 for t in targets):continue
                    gap=hypot(helper.x-foe.x,helper.z-foe.z)
                    rank=(int(life(hurt)//100),-ids.count(j),int(not targets),int(gap))
                    self.aid.append((rank,side,k,helper.role,i,hurt.role,j,foe.role,locations[i]))
        self.aid.sort()
        self.pressure=active

    def modifier(self,cmd,q,defending,officer,role=None):
        if defending or q.owner in cmd.concealed or cmd.locked(q):return 1.
        melee,fire=cmd.line.get(q.slot,(1.,1.))[:2]
        if not officer and role is not None and q.slot in cmd.mount_terrain:
            melee,extra=cmd.mount_terrain[q.slot]
            if troop_type(role) in MOUNTS:melee*=1.+extra
        pct=0 if officer else cmd.ranged_fraction(q) if role is None else float(troop_type(role) in RANGED)
        return (1.-pct)*melee+pct*fire
