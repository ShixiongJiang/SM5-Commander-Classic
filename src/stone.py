"""Stone sentries. Battle clocks, no animation or map data changes."""
from math import hypot
from balance import ratings,NEUTRAL
from personality import profile,SIGNATURES
from gold_status import duration_factor,success_factor
from adviser_relief import field as status_field
from skills import bound,roll,FPS

CHECK=8*FPS
RECOVER=20*FPS
ARM=2*FPS

def stone_stats(intelligence,enemy_intelligence,enemy_leadership):
    diff=intelligence-enemy_intelligence
    control=60-enemy_leadership
    chance=bound(9+.14*diff+.06*control,3.,16.)
    seconds=bound(3+.02*diff+.01*control,2.,4.5)
    return chance,seconds

def array_stats(q,d,tactics):
    """Both formations must be inside the caster's friendly base."""
    site=tactics.station.get(q.slot)
    if site is None or tactics.sites.get(d.slot)!=site:return 0.,0.
    lead,_,enemy,_=NEUTRAL if d.owner in tactics.withdrawing else ratings(d.role)
    chance,seconds=stone_stats(ratings(q.role)[2],enemy,lead)
    array=SIGNATURES.get(q.role)=='八陣圖'
    if array:
        seconds+=2+tactics.battle.array.get(q.slot,0)/100.
    if d.owner not in tactics.withdrawing:chance*=1-profile(d.role).forewarn/100
    seconds*=tactics.confusion(q,d,'石兵')
    if not seconds:return 0.,0.
    enhancement=tactics.battle.array.get(q.slot,0)/100.
    # The multiplier is already in seconds. Move the ordinary caps by the
    # same ratio so a short Stone still receives the full 神眼 reduction.
    local=duration_factor(tactics,d,q)
    return (100. if array or status_field(tactics).guaranteed(q) else bound(chance,3.,16.)*success_factor(tactics,q),
            bound(seconds,2.*local,((6.5+enhancement) if array else 4.5)*local))

class Stones:
    def __init__(self):
        self.cooldown={}
        self.resist={}
        self.contact={}
        self.report={}
        self.last=None
    def step(self,frame,tactics,leaders,active,token,retreat=()):
        if self.last is not None and (frame<self.last or frame-self.last>120):
            self.contact.clear()
        self.last=frame
        self.report={}
        entries={}
        # A base and defender team share one check. A single enemy
        # formation is selected even when multiple squads enter at once.
        for q in getattr(tactics,'passive_generals',tactics.generals):
            site=tactics.station.get(q.slot)
            if (site is None or not profile(q.role).stone or q.owner in active or q.owner in tactics.inactive
                or q.owner in retreat):continue
            key=(site,q.team)
            for d in leaders.values():
                if (d.team==q.team or d.owner in active or tactics.sites.get(d.slot)!=site
                    or not tactics.confusion(q,d,'石兵')):continue
                distance=hypot(q.x-d.x,q.z-d.z)
                if distance>4000 or abs(q.y-d.y)>1400:continue
                if not self.engaged(q,d,tactics,active,site):continue
                rank=(-ratings(q.role)[2],SIGNATURES.get(q.role)!='八陣圖',distance,q.slot,d.slot)
                if key not in entries or rank<entries[key][0]:entries[key]=rank,q,d
        sustained={}
        for key,(_,q,d) in entries.items():
            pair=(key,q.role,d.role,d.team,d.owner)
            since=self.contact.get(pair,frame)
            sustained[pair]=since
            chance,seconds=array_stats(q,d,tactics)
            caster=('caster',q.team,q.role)
            wait=max(self.cooldown.get(key,0),self.cooldown.get(caster,0),
                     self.resist.get((d.team,d.role),0),since+ARM)
            row=dict(target=d.owner,chance=round(chance,2),duration=round(seconds,2),next=wait)
            self.report[q.slot]=row
            if frame<wait or d.owner in active:continue
            self.cooldown[key]=self.cooldown[caster]=row['next']=frame+CHECK
            if chance<100 and roll(token+'/stone',q.team,key[0],frame)>=chance:
                continue
            if chance<100 and (tactics.reaction(d,'screen',True) or tactics.reaction(d,'rally',True)):
                continue
            if tactics.reaction(d,'stabilize',True):seconds/=2
            end=frame+round(seconds*FPS)
            self.resist[d.team,d.role]=end+RECOVER
            self.cooldown[key]=self.cooldown[caster]=row['next']=end+RECOVER
            yield q,d,end
        self.contact=sustained
    @staticmethod
    def engaged(q,d,tactics,active,site):
        # Require a real in-range hostile AI engagement between these
        # formations. A passive visitor or a unit behind a cliff cannot proc.
        groups=getattr(tactics,'passive_groups',tactics.groups)
        company=getattr(q,'company',())
        for a in groups.values():
            if (a.owner not in (q.owner,d.owner) and a.owner not in company
                    or a.owner in active or a.owner in tactics.withdrawing):continue
            b=groups.get(a.target)
            if not b:continue
            if a.owner==d.owner:
                if b.owner!=q.owner and b.owner not in company:continue
            elif b.owner!=d.owner:continue
            if tactics.sites.get(a.slot)!=site or tactics.sites.get(b.slot)!=site:continue
            if (a.team!=b.team and abs(a.y-b.y)<=1400 and
                    hypot(a.x-b.x,a.z-b.z)<=a.reach and a.count and b.count):return True
        return False
