"""Battlefield adaptations of the officers' recruitment and logistics traits.

Intentionally independent of personality and the field adapter. The live
caller supplies current labels, valid officers and friendly recruiting posts.
"""
from math import lcm
from supply import PERIOD_SECONDS, MAX_SPEED_BONUS, QUOTAS, recruits, speed_factor

RENDE_SECONDS=12
WANGZUO_SECONDS=18
DESCRIPTIONS={
    '仁德之主':'最近一座友方補兵據點每12秒派兵，原為20秒',
    '節約':'本隊每名援兵消耗的補兵配額減20%',
    '屯田':'2.65格內最近一支缺兵友隊每名援兵消耗配額減15%',
    '浪費':'本隊每名援兵消耗的補兵配額增25%',
    '調達':'駐守友方補兵據點，每波增2人配額',
    '運搬':'本隊來援兵行速加20個百分點，總倍率最高1.4倍',
    '王佐':'駐守友方補兵據點，該處每18秒派兵',
    '振興':'駐守友方補兵據點，補兵範圍增2格',
    '農政':'駐守友方補兵據點，該處每名援兵消耗配額減15%',
    '教化':'駐守友方補兵據點，每波增1人配額',
    '召募':'駐守友方補兵據點，每波增3人配額',
    '文化':'駐守友方補兵據點，補兵範圍增1格',
    '動員':'駐守友方補兵據點，敵將入內時每波增4人配額',
    '能吏':'駐守友方補兵據點，該處每名援兵消耗配額減10%',
    '工面':'駐守友方小型補兵據點，每波增2人配額',
    '寡欲':'本隊每名援兵消耗的補兵配額減10%',
    '強欲':'本隊每名援兵消耗的補兵配額增15%',
}

# Exact integer progress at all three rates. A change in the nearest post
# may change the rate, but never moves progress between posts.
WORK=lcm(PERIOD_SECONDS,RENDE_SECONDS,WANGZUO_SECONDS)*60
NORMAL=WORK//(PERIOD_SECONDS*60)


class DispatchClock:
    def __init__(self):
        self.last=None
        self.progress={}

    def advance(self,frame,held,intervals):
        first=self.last is None or frame<self.last
        if first:
            self.progress.clear()
            self.last=max(0,frame-1)
        dt=frame-self.last
        due=set()
        current={}
        for site,team in held.items():
            seconds=intervals.get(site,PERIOD_SECONDS)
            rate=WORK//(seconds*60)
            prior=self.progress.get(site)
            if first:
                work=(self.last*rate)%WORK+dt*rate
            elif prior is None:
                # Keep normal outposts on the original global beat. A new
                # accelerated post starts empty, never with a former bonus.
                work=(self.last*NORMAL)%WORK+dt*NORMAL if rate==NORMAL else 0
            elif prior[0]!=team:
                # A captured base cannot spend the previous owner's progress.
                work=0
            else:
                _,old_rate,work=prior
                # Never apply a newly gained acceleration retroactively
                # over a gap between samples.
                if dt:work+=min(old_rate,rate)*(dt-1)+rate
            if work>=WORK:due.add(site)
            current[site]=(team,rate,work%WORK)
        self.last=frame
        self.progress=current
        return due


def grant(table,key,value):
    table[key]=max(table.get(key,0),value)


class SupplyTraits:
    """One current snapshot. Locations and ranges are measured in map tiles."""
    def __init__(self):
        self.intervals={}
        self.extra={}
        self.reach={}
        self.saving={}
        self.discount={}
        self.waste={}
        self.transport=set()
        self.mobilize=set()
        self.farms=[]
        self.nearest={}

    def add(self,tags,owner,team,x,z,site,posts):
        if '仁德之主' in tags:
            for i,(side,size,cx,cz) in posts.items():
                if side!=team:continue
                key=((x-cx)**2+(z-cz)**2,i)
                if team not in self.nearest or key<self.nearest[team]:
                    self.nearest[team]=key
        if '屯田' in tags:self.farms.append((owner,team,x,z))
        if '節約' in tags:grant(self.discount,owner,20)
        if '寡欲' in tags:grant(self.discount,owner,10)
        if '浪費' in tags:grant(self.waste,owner,25)
        if '強欲' in tags:grant(self.waste,owner,15)
        if '運搬' in tags:self.transport.add(owner)
        if site not in posts or posts[site][0]!=team:return
        if '王佐' in tags:self.intervals[site]=WANGZUO_SECONDS
        if '振興' in tags:grant(self.reach,site,2)
        if '文化' in tags:grant(self.reach,site,1)
        if '調達' in tags:grant(self.extra,site,2)
        if '教化' in tags:grant(self.extra,site,1)
        if '召募' in tags:grant(self.extra,site,3)
        if '工面' in tags and posts[site][1]==1:grant(self.extra,site,2)
        if '動員' in tags:self.mobilize.add(site)
        if '農政' in tags:grant(self.saving,site,15)
        if '能吏' in tags:grant(self.saving,site,10)

    def finish(self):
        for _,site in self.nearest.values():self.intervals[site]=RENDE_SECONDS

    def support(self,recipients):
        for owner,team,x,z in self.farms:
            closest=min((((x-u)**2+(z-v)**2,i) for i,(side,u,v) in recipients.items()
                         if side==team and i!=owner),default=None)
            if closest and closest[0]<=2.65**2+1e-9:grant(self.discount,closest[1],15)

    def quota(self,post,contested=False):
        extra=self.extra.get(post.site,0)
        if contested and post.site in self.mobilize:extra=max(extra,4)
        return min(30,recruits(QUOTAS[post.size-1],post.zhi)+extra)

    def cost(self,site,owner):
        # Hundredths of a quota unit. Pay only for soldiers actually spawned.
        return 100+self.waste.get(owner,0)-max(self.discount.get(owner,0),self.saving.get(site,0))

    def speed(self,owner,charm):
        return min(1.+MAX_SPEED_BONUS,speed_factor(charm)+(.20 if owner in self.transport else 0.))
