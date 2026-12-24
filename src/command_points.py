"""Battle-time 軍令. Integer millionths keep long pauses and fractional income exact."""
import json,math,os
from pathlib import Path
from confusion import FPS
from factions import three_way
from campaign import ROLES
UNIT=1_000_000
START=2
CAP=4
MASS_COST=3
LAUNCH_COST=.5

def order_cost(kind):
    """A ready charge is billed separately from the preparation order."""
    return LAUNCH_COST if kind=='突擊' else 1

def _units(cost):
    value=int(cost*UNIT)
    if value<0 or value!=cost*UNIT or value%(UNIT//2):raise ValueError('invalid order cost')
    return value

BASE_INCOME=36_000
TOWER=250
SMALL=1_000
MEDIUM=3_000
LARGE=12_000
LEADERSHIP_BONUS=16_000

class Reservation:
    """All members share a single debit at the first accepted order."""
    def __init__(self,cost):
        self.cost=cost

def site_bonuses(scene):
    """Static millionths per second, using the same footprints as base defence."""
    from field_orders import LIMITS,site_limits
    if not getattr(scene,'forts',None):return {}
    weights=dict(zip(LIMITS[1:],(SMALL,MEDIUM,LARGE)))
    return {j:TOWER if scene.bases.get(j,'').endswith(('射擊台','射擊臺')) else weights[size]
            for j,size in site_limits(scene).items()}

def income(tong,base_bonus):
    """Millionths of one order per second, before a commander's personal modifier."""
    lead=max(0,min(100,tong))
    bonus=(LEADERSHIP_BONUS*lead**3+UNIT//2)//UNIT
    return min(100_000,BASE_INCOME+max(0,base_bonus)+bonus)

def commander_role(bridge,side):
    scene=getattr(bridge,'scene',None)
    chief=getattr(scene,'chiefs',{}).get(side)
    if chief is None:return None
    # The bridge resolves live aliases. A scripted commander may not have
    # entered the battlefield yet, but the army already has its appointment.
    role=getattr(bridge,'roles',{}).get(chief)
    if role is not None:return role
    row=getattr(scene,'roster',{}).get(chief)
    if row and row[1]==side:return row[12]

def commander_leadership(bridge):
    def tong(role):
        return ROLES[role][2] if role in ROLES else 0
    sides = 3 if three_way(bridge) else 2
    return tuple(tong(commander_role(bridge,side)) for side in range(sides))

def guandu_growth(amount):
    """官渡 208 scenario handicap keeps 60% of either army resource after all contributions."""
    return (3*amount+2)//5

def guandu_income_side(bridge):
    """官渡 208 scenario handicap follows the actual commander, independent of F6/F7."""
    scene=getattr(bridge,'scene',None)
    if getattr(scene,'index',None)!=208:return None
    return next((side for side in (0,1) if commander_role(bridge,side)==36),None)

class Points:
    def __init__(self,path,session,frame,token=None,*,sides=2):
        if sides not in (2,3):raise ValueError('invalid army count')
        self.sides=range(sides)
        self.path=Path(path) if path else None
        self.session=session
        self.token=None
        self.accounts=[START*UNIT]*sides
        self.spend=[0]*sides
        self.holds={}
        self.groups={}
        self.last=frame//FPS
        self.leadership=[0]*sides
        self.bases=[0]*sides
        self.bonuses=[0]*sides
        self.slow_side=None
        self.rates=[income(0,0)]*sides
        self.saved=-1
        if token:self.bind(token,frame)
    def bind(self,token,frame):
        if not token or self.token==token:return
        if self.token:raise ValueError('new battle requires a fresh budget')
        self.token=token
        if not self.path:return
        try:
            a=json.loads(self.path.read_text('utf8'))
            if a['session']!=self.session or a['token']!=token:return
            if type(a['second'])!=int or not 0<=a['second']<=frame//FPS:return
            x,y=a['balances'],a['spent']
            if not isinstance(x,list) or not isinstance(y,list) or len(x)!=len(y):return
            if len(x)==2 and len(self.sides)==3:
                # A checkpoint from the two-wallet version has no yellow history.
                x.append(START*UNIT);y.append(0)
            if len(x)!=len(self.sides):return
            if not all(type(v)==int and 0<=v<=CAP*UNIT for v in x):return
            if not all((type(v)==int and v>=0) or
                       (type(v)==float and math.isfinite(v) and v>=0 and (2*v).is_integer()) for v in y):return
            # Queued but unsent orders do not survive reconnection.
            self.accounts=x;self.spend=y;self.last=a['second']
        except (OSError,ValueError,KeyError,TypeError):pass
    def save(self):
        if not self.token or not self.path:return
        doc=dict(session=self.session,token=self.token,second=self.last,
                 balances=self.accounts,spent=self.spend,leadership=self.leadership,
                 bases=self.bases,bonuses=self.bonuses,rates=self.rates)
        tmp=self.path.with_suffix('.'+str(os.getpid())+'.tmp')
        try:
            tmp.write_text(json.dumps(doc),'utf8')
            tmp.replace(self.path)
            self.saved=self.last
        except OSError:
            self.saved=-1
    def tick(self,frame,leadership,bases,token=None,*,bonuses=None):
        if token:self.bind(token,frame)
        self.leadership=list(leadership)
        self.bases=list(bases)
        if bonuses is None and any(self.bases):
            raise ValueError('Base counts alone cannot determine 軍令 income')
        self.bonuses=list(bonuses) if bonuses is not None else [0]*len(self.sides)
        if any(len(row)!=len(self.sides) for row in (self.leadership,self.bases,self.bonuses)):
            raise ValueError('one income record per army required')
        self.rates=[income(t,b) for t,b in zip(self.leadership,self.bonuses)]
        if self.slow_side is not None:
            # Round the discounted rate to the nearest millionth only once.
            i=self.slow_side
            self.rates[i]=guandu_growth(self.rates[i])
        now=frame//FPS
        if now>self.last:
            for side in self.sides:
                self.accounts[side]=min(CAP*UNIT,self.accounts[side]+self.rates[side]*(now-self.last))
            self.last=now
            if self.saved<0 or self.last-self.saved>=5:self.save()
    def reconcile(self,jobs):
        if self.holds:
            pending={id(j) for j in jobs}
            self.holds={key:j for key,j in self.holds.items() if key in pending}
            self.groups={key:g for key,g in self.groups.items() if key in self.holds}
    def reserve(self,job,intent=None):
        # A native waypoint may represent several different orders. Keep
        # the original intent with the reservation until actual dispatch.
        self.holds[id(job)]=(job,intent)
    def replace_route(self,old,new):
        """A changed gate can replace a waypoint before the first debit."""
        held=self.holds.pop(id(old),None)
        if held is None:return
        self.reserve(new,held[1])
        group=self.groups.pop(id(old),None)
        if group:self.groups[id(new)]=group
    def reserve_mass(self,jobs,intent=None):
        jobs=tuple(jobs)
        if len({job[8] for job in jobs})>1:raise ValueError('shared order crosses armies')
        batch=Reservation(MASS_COST)
        for job in jobs:
            self.reserve(job,intent)
            self.groups[id(job)]=batch
    def cost(self,job):
        group=self.groups.get(id(job))
        if group:return group.cost
        held=self.holds.get(id(job))
        return order_cost(held[1][0]) if held and held[1] else 1
    def available(self,side,replacing=None):
        if side not in self.sides:return 0
        singles=0
        batches=set()
        for key,(j,_) in self.holds.items():
            if j[8]!=side or j[0]==replacing:continue
            if key in self.groups:batches.add(self.groups[key])
            else:singles+=_units(self.cost(j))
        return self.accounts[side]-singles-sum(_units(g.cost) for g in batches)
    def can(self,side,replacing=None,cost=1):
        return self.available(side,replacing)>=_units(cost)
    def spend_one(self,side):
        self.debit(side,1)
    def debit(self,side,cost):
        price=_units(cost)
        if side not in self.sides or self.accounts[side]<price:raise RuntimeError('軍令不足')
        self.accounts[side]-=price
        self.spend[side]+=cost
        self.save()
    def sent(self,job,*,local_hold=False):
        held=self.holds.pop(id(job),None)
        if held is None:return
        group=self.groups.pop(id(job),None)
        if group is not None and local_hold:return
        if group is None:self.debit(job[8],order_cost(held[1][0]) if held[1] else 1)
        elif group.cost:
            self.debit(job[8],group.cost)
            group.cost=0
        else:return  # additional member of an already announced group
        return held[1]
    def label(self,side):
        available=max(0,self.available(side))
        return f'軍令 {available//UNIT}.{available//100000%10}/{CAP}'
    def wait(self,side,cost=1):
        return max(0,math.ceil((_units(cost)-self.available(side))/self.rates[side]))
