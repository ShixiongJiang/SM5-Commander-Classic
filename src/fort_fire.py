"""Per-ignition budgets for SM5's periodic base damage only."""
from dataclasses import dataclass,field
from math import floor
from struct import unpack_from
from personality import TIER
from skills import FIRE, SPECIAL, FPS, BASE_FIRE_CAP as CAP

@dataclass
class Burn:
    team:int
    role:int
    grade:int
    spent:dict=field(default_factory=dict)
    corrections:int=0
    caster:object=None

    @property
    def cap(self):return CAP[TIER.get(self.role,0)]

    def limit(self,key,maximum,before,after,squad=None,reserve=False,ward=0):
        # 火神 cancels a verified tick. No HP or burn budget is spent.
        if ward>=100:return before
        # Store fractions so a streamed character or a stat change cannot
        # refill a budget. The distant aggregate inherits the most exposed
        # soldier's usage. An officer never shares a soldier budget.
        used=self.spent.get(key,0.)
        if squad is not None:
            used=max(used,self.spent.get(('seen' if reserve else 'remote',squad),0.))
        # Count protected damage against the same per-ignition allowance.
        # Reducing only each tick would let a long fire consume the full cap.
        # fire_ward already chooses the strongest legal effect. 消火 can
        # exceed 八陣圖, but only on its selected formations.
        fraction=1.-max(0,ward)/100.
        room=max(0.,(self.cap/100-used)*maximum)*fraction
        room=min(room,(before-after)*fraction)
        if reserve:room=floor(room+1e-6)
        loss=min(before-after,room)
        self.spent[key]=used+loss/(maximum*fraction)
        if squad is not None and not reserve:
            self.spent['seen',squad]=max(self.spent.get(('seen',squad),0.),self.spent[key])
        return before-loss

    def actor(self,key,role,mx,old,hp,bar,squad,ward=0):
        if not 1<=hp<old<=mx+.001 or hp!=bar:return
        minimum=int(mx)*((70 if role<=325 else 30)-10*self.grade)//100
        expected=max(minimum,int(old+1e-5)-(20+10*self.grade))
        if int(old+1e-5)<=minimum or hp!=expected:return
        return self.limit(key,mx,old,hp,squad,ward=ward)

    def reserve(self,q,prev,squad,ward=0):
        if not prev or prev[1:3]!=(q.capacity,q.count) or not 0<q.reserve<prev[0]<=q.capacity:return
        minimum=q.capacity*(30-10*self.grade)//100
        if q.reserve!=max(minimum,prev[0]-q.capacity//100):return
        return self.limit(('remote',squad),q.capacity,prev[0],q.reserve,squad,True,ward)

class Bases:
    def __init__(self):
        self.pending={}
        self.previous={}
        self.active={}
        self.last=None
        self.due=set()
        self.report={}

    def confirm(self,scene,frame,q,x,z,flags):
        site=scene.base_at(x,z)
        if site is not None:
            self.pending[site,q.team]=(frame,q,2 if flags&4 else 1 if flags&2 else 0)

    def observe(self,scene,frame,forts):
        self.due.clear()
        self.report.clear()
        if not forts or len(forts)!=20*648:
            self.last=None
            return {}
        self.pending={k:v for k,v in self.pending.items() if 0<=frame-v[0]<=FPS}
        now={}
        for node,site in scene.cells.items():
            team,grade,left,total=unpack_from('<4I',forts,648*site+480)
            if team not in (0,1) or grade>2 or not 0<left<=total<=3600:continue
            now[site]=team,grade,left,total
            old=self.previous.get(site)
            fresh=not old or old[:2]!=(team,grade) or left>old[2] or total!=old[3]
            cast=self.pending.get((site,team))
            if fresh:self.active.pop(site,None)
            # Only attach a confirmed NPC cast to the start of a matching
            # native timer. A passing caster cannot claim a scenario fire.
            if cast and grade==cast[2] and left>=total-1 and (fresh or site not in self.active):
                self.active[site]=Burn(team,cast[1].role,grade,caster=cast[1])
                del self.pending[site,team]
            burn=self.active.get(site)
            if not burn:continue
            self.report[site]=dict(team=team,role=burn.role,cap=burn.cap,left=left)
            # A decrement is authoritative. Crossing the node's scheduled
            # second also covers the two reads straddling an engine update.
            if self.last is not None and 0<frame-self.last<=FPS and (
                (not fresh and left<old[2]) or (frame-node)//FPS>(self.last-node)//FPS):
                self.due.add(site)
        self.active={s:b for s,b in self.active.items() if s in now}
        self.previous=now
        self.last=frame
        return {s:v[0] for s,v in now.items()}

    def changes(self,field,ab,groups,rows,tactics=None):
        if not self.due:return
        scene=field.scene
        for site in self.due:self.report[site]['ward']=0
        wards={}
        def ward(site,q,officer=False):
            # The fort report shows the strongest ward. A soldier receives
            # only the ward that actually reaches his own squad.
            key=site,q.slot,officer
            if key not in wards:
                value=tactics.fire_ward(site,q.team,q) if tactics else 0
                # Match the remote cast's max, never multiply both wards.
                # The original caster may have moved or left the camera.
                caster=self.active[site].caster
                if officer and caster and tactics:
                    value=max(value,tactics.reduce_skill(SPECIAL,caster,q,skill=FIRE))
                wards[key]=value
                self.report[site]['ward']=max(value,self.report[site]['ward'])
            return wards[key]
        for slot,row,k,ident,_ in rows:
            pos=728*slot
            x,_,z=unpack_from('<3f',ab,pos+20)
            site=scene.base_at(x,z)
            if site not in self.due:continue
            q=groups[row.slot]
            burn=self.active[site]
            if q.team==burn.team or q.owner in field.concealed:continue
            officer=not k and q.observed is not None and q.actor==slot
            if officer:
                if q.slot in field.skills.shield:continue
                prev=field.combat.previous.get(q.key)
                if not prev or prev[0]!=(q.team,slot,True):continue
                squad=None
            else:
                prev=field.soldiers.previous.get(slot)
                if not prev or prev[0]!=(ident,q.team):continue
                squad=(q.team,q.key)
            mx,hp,bar=unpack_from('<3f',ab,pos+256)
            key=(q.team,field.member_key(q,k,ident[2]))
            old=prev[1]*mx/1000
            new=burn.actor(key,ident[2],mx,old,hp,bar,squad,ward(site,q,officer))
            if new is not None and hp+.0001<new<=mx+.001:
                # Only a paid hit can spend a first-hit ward. Do not consume
                # it on immunity, an exhausted ignition budget or a failed write.
                yield site,q,slot,ident,min(mx,new),officer,officer and new<old-.0001
        for q in groups.values():
            if q.active or q.owner in field.concealed:continue
            site=scene.base_at(q.x,q.z)
            if site not in self.due:continue
            burn=self.active[site]
            if q.team==burn.team:continue
            squad=(q.team,q.key)
            new=burn.reserve(q,field.reserves.previous.get(squad),squad,ward(site,q))
            if new is not None and q.reserve<new<=q.capacity:
                yield site,q,None,None,new,False,False
