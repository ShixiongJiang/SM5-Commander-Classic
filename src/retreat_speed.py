"""Formation movement. Leave AI routes, combat clocks and shared unit types alone."""
import actor_layout as slots_tc
from math import hypot
from struct import Struct
from functools import lru_cache
from scenario_power import actions
from supply import MAX_SPEED_BONUS

RATE=1.30  # Ordinary 突擊
RETREAT_RATE=1.50
HARE=1.80
FLYING=1.50
LONG=1.30
MARCH=1.30
MAX_SUPPLY_RATE=1.+MAX_SPEED_BONUS
LONG_DELAY=10
RATES=(RATE,RETREAT_RATE,HARE,FLYING,LONG,MARCH)
F=Struct('<f')
U=Struct('<I')
XYZ=Struct('<3f')

def preparation_frames(role):
    """Two to ten seconds from 統, plus the formation's fixed 功名 delay."""
    from balance import ratings,BASELINE,ROLES
    from field_orders import FPS
    from personality import LABELS
    lead=ratings(role)[0] if role in ROLES else BASELINE
    # Double the actual frame count, including the original frame rounding.
    base=2*round(FPS*(5.-4.*(max(0,min(100,lead))/100.)**3))
    return base+(3*FPS if '功名' in LABELS.get(role,()) else 0)

def multiplier(role,*,retreat=False,assault=False,elapsed=0):
    """One total multiplier per formation. Retreat always supersedes assault."""
    from personality import LABELS
    traits=LABELS.get(role,())
    if retreat:return HARE if '脫兔' in traits else RETREAT_RATE
    if assault:
        if '飛將' in traits:return FLYING
        return RATE
    return MARCH if '疾走' in traits else 1.

def word(buf,off):
    return U.unpack_from(buf,off)[0]

# Some story withdrawals are multi-leg waypoint orders, without a native
# rout. Identify the actual script, formation AND destination. Action 220's
# last word selects a terrain layer. It is not a retreat flag.
ROUTES={
    201:{145:{15}},                              # Lu Bu's exit
    208:{19:{3,5,8,9,10,11},24:{3,5},29:{8,9}}, # Guandu fallback, including hold at base
    213:{e:{12,27,28,29,30} for e in range(39,80)}, # Liu Bei and the civilians
    214:{e:{2,14,15,16,17} for e in range(8,76)},
    215:{101:{2},104:{2}},                        # Cao Cao's escape after the fire
}

@lru_cache(maxsize=45)
def routes(scene):
    table=ROUTES.get(scene.index,{})
    result={}
    if not table:return result
    for event,_,a in actions(scene,220):
        i=a[1]
        if i not in table.get(event,()) or not a[8]:continue
        if a[2:4]!=[4,14] and not (scene.index==208 and event==24 and a[2:4]==[9,5]):continue
        x,z=a[9:11]
        if 0<x<96 and 0<z<96:
            result.setdefault(i,{}).setdefault((x,z),set()).add(event)
    return result

@lru_cache(maxsize=45)
def retreat_releases(scene):
    """Pair a scripted fallback with its own explicit return to combat.

    In 官渡 the native waypoint remains a hold indefinitely after action
    260 clears disengagement. Only pair unambiguous, single-branch events.
    A later fallback by the same officer starts a separate interval.
    """
    legs=routes(scene)
    pending={}
    releases={}
    for event,branch,(_,i,mode,value) in actions(scene,260):
        if i not in legs or mode!=0:continue
        if branch!=1:
            pending.pop(i,None)
        elif value==1:
            pending.pop(i,None)
            if any(event in events for events in legs[i].values()):pending[i]=event
        elif value==0 and i in pending:
            releases[pending.pop(i),i]=event
    return releases

def point(buf,off):
    x,_,z=XYZ.unpack_from(buf,off)
    if 0<x<96000 and 0<z<96000:return int(x//1000),int(z//1000)

def script_owners(field,sg,tg,groups,panel,guard_targets=None,base_attacks=None,base_defenses=None,
                  objectives=None, march_orders=None):
    sc=field.scene
    # 240 sets bit 3, also used by routing survivors. Bit 1 alone means
    # a defeated chief. Bit 2 is set after the last squad has departed.
    owners={q.owner for q in groups.values() if q.owner<36 or q.owner in sc.extra}
    native={i for i in owners if sg[0x2b8+248*i+68]&8}
    active=native | (owners & panel.keys())
    table=routes(sc)
    root=field.ai-0x2d00
    g=field.g
    if not owners or g.read(0x75d498,4)!=U.pack(root):return active
    linked={q.owner for j,q in groups.items() if q.owner in owners and
            word(tg,j*176+124)==root+144*q.owner and tg[j*176+152]&1}
    if not linked:return active
    ai=g.read(root,60*144)
    if len(ai)!=60*144:return active
    def valid(i):
        return i in linked and word(ai,144*i+88)==i and ai[144*i+120]&1
    if objectives is not None:
        # +96 is the ordered officer, +116 a transient native target.
        for i in linked:
            if valid(i):
                objectives[i]=(word(ai,144*i+108),word(ai,144*i+96))
    if march_orders is not None:
        # Share this tick's validated formation snapshot with local steering.
        for i in linked:
            if valid(i):march_orders[i]=ai[i*144:(i+1)*144]
    # Use the same validated snapshot for both sides' capture orders. SM5
    # also uses order 4 for waypoints, with a non-base objective number.
    if base_attacks is not None or base_defenses is not None:
        for i in linked:
            r=144*i
            if not valid(i):continue
            order=word(ai,r+108)
            if order not in (4,6):continue
            site,node=ai[r+129],ai[r+133]
            if (getattr(sc,'cells',{}).get(node)==site and
                    point(ai,r+32)==sc.forts.get(site)):
                if order==4 and base_attacks is not None:base_attacks[i]=(site,node)
                if order==6 and base_defenses is not None:base_defenses[i]=site
    # A normal move to the same square before the story event must not qualify.
    if table:
        raw=g.read(0x75d550,4)
        m=word(raw,0) if raw else 0
        if m>0x100000 and g.read(m+0x1b00,4)==U.pack(field.p+slots_tc.STAGE+sc.s5):
            done=g.read(m+0x1984,(len(sc.events)+7)//8)
            releases=retreat_releases(sc)
            def fired(e):
                return e is not None and e//8<len(done) and done[e//8]&(1<<(e%8))
            for i in owners & table.keys():
                r=144*i
                if not valid(i) or word(ai,r+108)!=5:continue
                events=table[i].get(point(ai,r+32),())
                # Never reassert the disengage bit after the story removes
                # it. Independent native routs and panel orders above survive.
                if any(fired(e) and not fired(releases.get((e,i))) for e in events):
                    active.add(i)
    native=getattr(field,'affiliations',{})
    sides={q.owner:native.get(q.owner,q.team) for q in groups.values()}
    # An escort with independent orders must not inherit the parent's speed.
    active.update(i for i in linked if valid(i) and word(ai,144*i+108)==9)
    for i in linked-active:
        r=i*144
        if not valid(i) or word(ai,r+108)!=7:continue
        parent=word(ai,r+96)
        if parent in active and sides[i]==sides[parent]:active.add(i)
        # Reuse this tick’s verified owner table. The active escort order
        # is distinct from the squad’s current enemy and the base guard.
        if (guard_targets is not None and parent in linked and valid(parent)
                and i!=parent and sides[i]==sides[parent]):
            guard_targets[i]=parent
    return active

def valid_rate(rate,wave):
    return 1.<rate<=MAX_SUPPLY_RATE if wave else rate in RATES

def advance(grid,node,previous,current,goal,rate=RETREAT_RATE,*,wave=False):
    """Extend one measured AI ground step along its current segment only."""
    x,z=current
    dx,dz=x-previous[0],z-previous[1]
    tx,tz=goal[0]-x,goal[1]-z
    step,left=hypot(dx,dz),hypot(tx,tz)
    if not (valid_rate(rate,wave) and 0<node<128 and .1<=step<=1200.1 and left>.01
            and 0<goal[0]<96000 and 0<goal[1]<96000
            and dx*tx+dz*tz>=.9999*step*left):return
    k=min(1.,(rate-1)*step/left)
    X,Z=x+tx*k,z+tz*k
    # Never cross an area boundary, gate, invalid cell or diagonal corner.
    # Native navigation is solely responsible for entering another area.
    if wave and (abs(X//1000-x//1000)>1 or abs(Z//1000-z//1000)>1):return
    for x0 in (x,X):
        for z0 in (z,Z):
            if grid[int(z0//1000)*96+int(x0//1000)]!=node:return
    return X,Z

class RetreatSpeed:
    def __init__(self):
        self.actors={}
        self.members={}
        self.points={}
        self.wave_members={}
        self.wave_actors={}
        self.wave_points={}
        self.steps=0
        self.report={}
        self.guard_targets={}
        self.base_attacks={}
        self.base_defenses={}
        self.objectives={}
        self.march_orders={}
        self.departures={}
        self.held_walks={}
        self.pending=None

    def countdown(self,frame,leaders,withdrawals):
        """One deadline per continuous withdrawal, shared with following escorts."""
        # Keep completed deadlines until the order ends. A new destination,
        # another waypoint or a camera change cannot start a second wait.
        live={}
        for i in withdrawals:
            q=leaders.get(i)
            if not q or not q.count or not q.leader or q.hp<=0:continue
            old=self.departures.get(i)
            if old and old[:2]==(q.team,q.role):
                live[i]=old
            else:
                live[i]=(q.team,q.role,frame+preparation_frames(q.role))
        for i,parent in self.guard_targets.items():
            if i not in live or parent not in withdrawals:continue
            # A guard accompanying routed survivors has no commander to wait for.
            until=live[parent][2] if parent in live else frame
            live[i]=(*live[i][:2],until)
        self.departures=live
        return {i:end for i,(_,_,end) in live.items() if end>frame}

    def write(self,f,kind,slot,old,new,rate,wave=False):
        # Only the checked actor or squad can use this rate, for this write.
        self.pending=(kind,slot,rate,wave)
        try:return f.write(kind,slot,old,new)
        finally:self.pending=None

    def valid_run(self,slot,old,new):
        if not self.pending or self.pending[:2]!=('run',slot):return False
        rate,wave=self.pending[2:]
        prior=(self.wave_actors if wave else self.actors).get(slot)
        base=prior[1] if prior and prior[2]==old else old
        if rate==1.:return bool(prior and prior[1:]==(new,old))
        speed=F.unpack(base)[0]
        return (valid_rate(rate,wave) or rate==0 and not wave) and .25<=speed<=60 and F.pack(speed*rate)==new

    def stride_limit(self,slot):
        if self.pending and self.pending[:2]==('stride',slot) and valid_rate(*self.pending[2:]):
            return (1200*(self.pending[2]-1)+.1)**2
        return -1

    def near(self,f,sg,ab,groups,rates,*,wave=False):
        # Keep the exact unscaled float. Identity excludes maximum HP, which
        # Commander can resize while this very same actor is retreating.
        members=self.wave_members if wave else self.members
        if not rates and not members:
            if wave:self.wave_actors.clear()
            return
        keep={}
        if wave:self.wave_actors=keep
        else:self.actors=keep
        for slot,q,k,ident,_ in f.actor_rows(sg,ab,groups):
            key=ident[:-1]
            # SM5 may recreate the same member in a different render slot.
            # Only recognize an exact boosted value on that member again.
            member=key[:6]
            prior=members.get(member)
            rate=rates.get(q.slot if wave else q.owner,1.)
            if not prior and rate==1.:continue
            pos=slot*728+312
            now=ab[pos:pos+4]
            if prior and now==prior[1]:
                # Always rescale the original, including on an immediate
                # handoff between march, assault, withdrawal and recovery.
                base=prior[0]
                keep[slot]=(key,*prior)
            else:
                members.pop(member,None)
                if rate==1.:continue
                base=now
            value=F.unpack(base)[0]
            if not .25<=value<=60:continue
            fast=F.pack(value*rate)
            if fast==now:continue
            if wave:
                a=0x5020+616*q.slot
                if (f.g.read(f.p+a+16,16)!=sg[a+16:a+32] or
                        f.g.read(f.ai+176*q.slot+120,8)!=U.pack(q.slot)+U.pack(f.ai-0x2d00+144*q.owner)):
                    continue
            if (f.good() and f.actor_ok(slot,q,ident) and
                    f.g.read(f.p+0x5020+616*q.slot+68,4)==U.pack(q.owner)
                    and self.write(f,'run',slot,now,fast,rate,wave)):
                if rate==1.:
                    del keep[slot],members[member]
                else:
                    keep[slot]=(key,base,fast)
                    members[member]=(base,fast)

    def far(self,f,frame,sg,tg,groups,rates,*,wave=False):
        # Remote squads move in discrete bursts. Their type speed is global,
        # so use only the observed step of this squad, never elapsed wall time.
        points={}
        if wave:last,self.wave_points=self.wave_points,points
        else:last,self.points=self.points,points
        root=f.ai-0x2d00
        if not rates or f.g.read(0x75d498,4)!=U.pack(root):return
        for j,q in groups.items():
            key_id=j if wave else q.owner
            if key_id not in rates or q.active&1 or q.actor!=slots_tc.EMPTY or (wave and q.active):continue
            b=176*j
            a=0x5020+616*j
            flags=word(tg,b+152)
            if (flags&0x30009!=9 or word(tg,b+124)!=root+144*q.owner
                    or word(tg,b+128)!=999):continue
            key=(q.team,q.owner,q.sub,q.role,q.kind)
            if wave:key+=(word(sg,a+72),)
            points[j]=(key,frame,(q.x,q.z))
            prev=last.get(j)
            if not prev or prev[0]!=key or not 0<frame-prev[1]<=60:continue
            goal=XYZ.unpack_from(tg,b+32)[::2]
            rate=rates[key_id]
            move=advance(f.scene.grid,word(sg,a+72),prev[2],(q.x,q.z),goal,rate,wave=wave)
            if not move:continue
            g=f.g
            r=0x2b8+248*q.owner
            if (not f.good() or g.read(0x7b5898+0x98,8)!=bytes(8)
                    or g.read(root+144*q.owner+88,4)!=U.pack(q.owner)
                    or g.read(f.p+r+68,1)!=sg[r+68:r+69]
                    or g.read(f.ai+b+120,36)!=tg[b+120:b+156]
                    or g.read(f.ai+b+32,12)!=tg[b+32:b+44]
                    or g.read(f.p+a+16,65)!=sg[a+16:a+81]):continue
            new=XYZ.pack(move[0],q.y,move[1])
            if self.write(f,'stride',j,sg[a:a+12],new,rate,wave):
                if not wave:self.steps+=1
                points[j]=(key,frame,XYZ.unpack(new)[::2])

    def reinforcements(self,field,frame,sg,tg,ab,groups,slot_rates):
        """Only active reserve slots. A missing rate restores native running speed."""
        if not (groups or self.wave_members or self.wave_points):return
        root=field.ai-0x2d00
        active={}
        rates={}
        if groups and field.g.read(0x75d498,4)==U.pack(root):
            for j,q in groups.items():
                if not (j==q.slot and 1<=j<300 and 0<q.sub<10 and 2<=q.owner<60):continue
                b,a=176*j,0x5020+616*j
                if (word(sg,a+24)!=j or word(sg,a+28)!=q.sub or word(sg,a+68)!=q.owner or
                        sg[a+80]&7 not in (0,2) or not word(sg,a+16) or
                        word(tg,b+120)!=j or word(tg,b+124)!=root+144*q.owner or not tg[b+152]&1):continue
                active[j]=q
                rate=slot_rates.get(j,1.)
                if (valid_rate(rate,True) and not word(tg,b+136) and not tg[b+164]
                        and not word(tg,b+152)&0x30000):
                    rates[j]=rate
        # A recycled native actor is no longer ours. Forget the speed, never
        # follow a member from a reserve slot into its recipient's roster.
        for member in list(self.wave_members):
            j,k,_,owner,role,_=member
            q=active.get(j)
            if not q or q.owner!=owner or q.role!=role or not word(sg,0x5020+616*j+16)&(1<<k):
                self.wave_members.pop(member)
        self.near(field,sg,ab,active,rates,wave=True)
        self.far(field,frame,sg,tg,active,rates,wave=True)

    def prepare(self,f,sg,tg,groups,cmd,panel,restore=False):
        # Determine withdrawals before Postures validates a new assault.
        # Attack orders must never be reported as retreating or inhibit AI.
        # Include surviving members of defeated squads ONLY for movement.
        # They must stay out of damage, healing, tactics and target selection.
        remnants=any(sg[0x2b8+248*i+68]&15==10 for i in range(2,60))
        if remnants:groups=f.collect(sg,tg,march=True)
        self.guard_targets.clear()
        self.base_attacks.clear()
        self.base_defenses.clear()
        self.objectives.clear()
        self.march_orders.clear()
        active=set() if restore else script_owners(f,sg,tg,groups,panel,self.guard_targets,
                                                  self.base_attacks,self.base_defenses,self.objectives,self.march_orders)
        if not remnants and (active or self.members):groups=f.collect(sg,tg,march=True)
        if cmd is not None:active.difference_update(cmd.concealed,cmd.confusion)
        return groups,active

    def apply(self,f,frame,sg,tg,ab,groups,retreating,surge,cmd=None,restore=False):
        from field_orders import FPS
        assault=set(surge)-retreating
        rates=dict.fromkeys(assault,RATE)
        rates.update(dict.fromkeys(retreating,RETREAT_RATE))
        if cmd is not None and not restore:
            # Use the live command roster, never the wider movement roster
            # which also contains routed survivors and anonymous escorts.
            for i,q in cmd.officers.items():
                if i in cmd.concealed or i in cmd.confusion:continue
                post=f.postures.report.get(i,{})
                if i in retreating:rates[i]=multiplier(q.role,retreat=True)
                elif i in assault:
                    elapsed=post.get('surge',0)-(post.get('surge_end',frame)-frame)/FPS
                    rates[i]=multiplier(q.role,assault=True,elapsed=elapsed)
                elif (i not in cmd.withdrawing and not post.get('combat',True)
                      and post.get('phase')!='prepare' and post.get('surge_end',0)<=frame
                      and i not in f.confusion.struck):
                    rate=multiplier(q.role)
                    if rate==1.:continue
                    b=q.slot*176
                    if (word(tg,b+152)&0x30009==9 and word(tg,b+128)==999 and
                            word(tg,b+124)==f.ai-0x2d00+144*i):rates[i]=rate
        # Root immobilizes the general and rendered soldiers, preserving the
        # exact original speed for expiry, reassignment and clean shutdown.
        rooted=getattr(cmd,'rooted',()) if not restore else ()
        if rooted:
            for i in rooted:rates.pop(i,None)
            self.near(f,sg,ab,groups,{**rates,**dict.fromkeys(rooted,0.)})
        else:self.near(f,sg,ab,groups,rates)
        self.far(f,frame,sg,tg,groups,rates)
        self.report=dict(owners=sorted(retreating),assault=sorted(assault),
                         multipliers={str(i):v for i,v in rates.items()},
                         multiplier=RETREAT_RATE,actors=len(self.actors),
                         distant=len(self.points),steps=self.steps)

    def step(self,f,frame,sg,tg,ab,groups,cmd,panel,restore=False):
        # With no surviving leaders, routed soldiers can still withdraw.
        self.departures.clear()
        self.held_walks.clear()
        moving,retreating=self.prepare(f,sg,tg,groups,cmd,panel,restore)
        self.apply(f,frame,sg,tg,ab,moving,retreating,())
