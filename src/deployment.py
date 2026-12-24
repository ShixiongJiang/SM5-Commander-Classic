"""Per-scenario plans for the local Traditional Chinese edition.
The launcher stages formation rows and up to four unused body references.
The combat worker applies opening preferences and reserves level 3
for selected historical openings and peak scenario events.
"""
from campaign import (HERE,LIVE,START,INDEX,ROLES,Scene,pack,sha,ints,name,split,
                      SQUADS,EXTRA,DEPUTY_NAMES,extension_slots,gate_count,squad_type,unit_name)
from functools import lru_cache
from itertools import combinations
from math import comb
from pathlib import Path
import os,json,copy,struct
from custom_generals import VIRTUAL as CUSTOM,bind as bind_custom
from historical import OFFICERS
from campaign import read_record,FIELD_SQUADS,squad_label
BACKUP=HERE/'Backups'/'before-battle-editor'/'scenarios'
MANIFEST='daf81ac68a8d5c6ffc31545d550a454aad6758906123630ae2262cab49337da8'
DIR=HERE/'Deployments'
PRESETS={t:i for i,(_,_,t,_) in enumerate(SQUADS)}
SIZES=(1,1)+tuple(SQUADS[PRESETS[t]][3] if t in PRESETS else 0 for t in range(2,max(PRESETS)+1))
TYPES=tuple(squad_label(PRESETS[t]) if t in PRESETS else '單人' if t<2 else '特殊' for t in range(len(SIZES)))
EDITABLE={0,1,*PRESETS}
SQUAD_LIMIT=100   # soldiers, excluding an officer or deputy
# Soldier ceilings for NEW editor actions, keyed by native template ID.
# verify_squad_balance fits these against the local 修羅 soldier models.
# SIZES remains the native fragment capacity, including its first member.
# Saved commands may predate balancing. Replay them at their exact sizes.
FIELD_LIMITS={
    4:50, 2:50, 9:40, 11:10, 3:46, 5:50, 6:48, 10:30,
    7:44, 8:44, 17:50, 18:50, 19:50, 20:50, 15:40, 16:27,
}
SQUAD_CAPS=tuple(FIELD_LIMITS[t] for _,_,t,_ in SQUADS)
# One guard squad for each gate. Kind 28 is in no stock deployment. Before a
# stage loads, siege.py makes it two captains and sixteen soldiers, spaced
# like a ballista crew so the squad fits on the wall walk. Every ballista
# crew is given a captain and five soldiers of its own as well.
WALL_KIND,WALL_SIZE,WALL_CAPTAINS=28,18,2
SIZES+=(0,)*(WALL_KIND-len(SIZES))+(WALL_SIZE,)
TYPES+=('特殊',)*(WALL_KIND-len(TYPES))+('守備隊',)
NATIVE_SLOTS=10
# Exterior approach cells (x,z) and outward facing in eighth-turns.
# Only these scripts start with player-owned walls. Gate order is part of
# the scenario, independent of the officer selected for the player.
WALLS={202:((28,16,2),(28,31,2)),
       208:((42,73,4),(53,73,4)),
       229:((37,23,6),(57,42,0)),
       241:((14,26,0),(30,50,0),(61,54,0))}
# Measured initial owner-list sizes, including their native terminal slots.
# Do not discount shooting towers. Each siege gate can simultaneously own
# five engines/builders, a ram, four attackers and four defending ballistas.
# Both 合淝新城 scripts use terrain record 193. Its seven type-6
# barracks need three records each. Reserve full-size headquarters,
# and allow the two extra gate records observed on this map.
HEFEI_FORTS=(7,3,3,3,7,3,7,3,7,7,7,7,3,7,3)
FORT_GROUPS={202:(9,5)+(7,)*9+(5,),208:(7,)*9+(3,5),241:HEFEI_FORTS,242:HEFEI_FORTS}
GATE_GROUPS={202:(5,1,4,4),208:(5,1,4,4),241:(5,1,4,4,2),242:(5,1,4,4,2)}
SUPPORT_GROUPS=4
GUARD=369
# Hulao siege crews are spawned outside the editable roster. Keep automatically
# relocated escorts clear of their posts on both versions of this map.
HULAO_CREWS={(25,14),(25,15),(25,18),(27,20),(29,21),
             (29,26),(27,27),(25,29),(25,30),(25,33)}
# Only these four named IDs are absent from every original deployment.
# The loader indexes bodies separately from the ten Musou variant pairs.
BODY_IDS=(323,273,194,182)
# Officers with their own body in one battle: the native slots, the shared
# bodies, and stand-ins whose body own_models.py sets while a stage loads.
OWN_LIMIT=20
BODY_ORIGINAL={323:43,273:44,194:43,182:45}
BODY_HASH='0e03cc85e80bc999f85217a7af6d9abfc36a0d73566078d1afcf8a6b5f71be32'
def check(test,msg):
    if not test:raise ValueError(msg)
def number(value,lo,hi):
    check(type(value)==int and lo<=value<=hi,'數值超出範圍')
    return value
def original(index):
    number(index,200,244)
    raw=(BACKUP/'sha256.json').read_bytes()
    check(sha(raw)==MANIFEST,'原始部署索引有變動')
    data=(BACKUP/f'{index}.bin').read_bytes()
    check(sha(data)==json.loads(raw)[str(index)] and len(data)==INDEX[index][0],'部署備份不符')
    return data
@lru_cache(None)
def base(index):return Scene(index,original(index))
def empty():
    return dict(morale=[None,None],spirit=[None,None],personal={},changes=[])
def settings(d):
    check(isinstance(d,dict) and d.keys()==empty().keys(),'無法辨識編輯設定')
    for key,lo,hi in (('morale',1,1000),('spirit',0,4)):
        check(isinstance(d[key],list) and len(d[key])==2,'陣營設定不完整')
        for n in d[key]:
            if n is not None:number(n,lo,hi)
    check(isinstance(d['personal'],dict) and isinstance(d['changes'],list),'部署設定不完整')
    for role,n in d['personal'].items():
        check(str(int(role))==role and int(role) in ROLES,'武將代號錯誤')
        number(n,0,4)
    # Older saved plans may contain positive overrides. Ignore only those
    # choices in memory, retaining penalties, troops, models and army morale.
    return {**d,'spirit':[v if v is None or v<=2 else None for v in d['spirit']],
            'personal':{role:v for role,v in d['personal'].items() if v<=2}}
def load(index):
    path=DIR/f'{number(index,200,244)}.json'
    if not path.exists():return empty()
    return settings(json.loads(path.read_text('utf8')))
def atomic(path,buf):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with tmp.open('wb') as f:
        f.write(buf)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)
def store(index,d):
    plan=Plan(index,d)
    plan.check_guard_space()
    atomic(DIR/f'{index}.json',json.dumps(d,ensure_ascii=False,indent=2).encode('utf8'))
class Row(list):
    """The 32 roster words and exact member totals, including slot zero."""
    def __init__(self,words):
        super().__init__(words)
        self.sizes={}
    def __deepcopy__(self,memo):
        row=Row(self)
        row.sizes=self.sizes.copy()
        return row

def headcount(row,j):
    kind=row[13+2*j]
    if kind not in EDITABLE or row[12+2*j]<0:return 0
    return getattr(row,'sizes',{}).get(j,SIZES[kind])
def has_leader(role):
    return role in ROLES or role in DEPUTY_NAMES
def soldiers(row,j):
    return max(0,headcount(row,j)-int(has_leader(row[12+2*j])))
def soldier_total(row):
    return sum(soldiers(row,j) for j in range(10))
def overflow(row):
    # Additional native groups needed for a single editable squad.
    return sum((n-1)//SIZES[row[13+2*j]] for j,n in row.sizes.items())
def side_title(s):
    return s.title+'  '+name(s.rows[s.chiefs[0]][12])+' 對 '+name(s.rows[s.chiefs[1]][12])
def free_rows(rows):
    return [i for i,row in enumerate(rows[:36]) if i>=2 and row[1]==-1 and max(row[12:])==-1]
def next_member(row):
    # Never overwrite a hole before a scripted officer or the terminal pair.
    return max(i for i in range(12,32,2) if row[i:i+2]!=[-1,-1])+2
def land(sc,x,z):
    return 0<x<96 and 0<z<96 and 0<sc.grid[x+96*z]<128
@lru_cache(None)
def protected(index):
    sc=base(index)
    locked=sc.commanders|sc.protected|sc.bosses|{0,1,2}
    # All five sets of mission tests, including optional targets.
    obj=ints(split(sc.parts[10])[2])
    locked.update(i for tag,i in zip(obj[::5],obj[1::5]) if tag==0)
    for j,r in sc.roster.items():
        if r[6] or r[1]==2 or r[8]:locked.add(j)
    for ev in sc.events:
        w=ints(ev)
        # Include nested conditions on presence, defeat and location.
        for pos in (2,3):
            tests=w[8+(w[pos]-w[2])//4:8+(w[3 if pos==2 else 5]-w[2])//4]
            for n in range(4,len(tests)-2):
                if tests[n] in (80,90,100,110,120,130,140) and tests[n+1] in (0,1):
                    locked.add(tests[n+2])
    return frozenset(locked)

class Plan:
    def __init__(self,index,d=None,*,legacy_layout=False,split_player=True):
        self.split_player=split_player and not legacy_layout
        self.legacy_layout=legacy_layout
        self.scene=base(index)
        self.slots=extension_slots(self.scene)
        self.doc=copy.deepcopy(settings(d if d is not None else load(index)))
        self.rows=[Row(row) for row in self.scene.rows]+[Row([-1]*32) for _ in range(24)]
        self.player=[]
        self.created=set()
        self.escorts={}
        self.linked={}
        self.removed=set()
        self.added=[]
        self.occupied={role for row in self.rows for role in row[12::2] if role in ROLES}
        self.original_roles=self.occupied.copy()
        self.appearance_order=[]
        self.guandu=False
        for item in self.doc['changes']:self.apply(item)
        self.materialize()
        self.wall={}
        self.models=self.model_overflow()
        self._space={}
    def appearance_holders(self):
        # Keep every remaining scripted appearance, including reinforcements.
        slots=NATIVE_SLOTS-len(self.original_roles & self.occupied & set(range(41)))
        return [r for r in self.appearance_order if r in self.occupied][:slots]
    def model_overflow(self,bodies=None,share=True):
        # The native loader has ten entries for unique Musou officer
        # appearances (IDs 0..40). Only added officers can exchange slots.
        # A unique generic ID lets the mod retain each overflow officer's
        # command identity, abilities and attributes without reusing a model
        # belonging to any officer in this script or its reinforcements.
        special={r for r in self.occupied if r<41}
        if len(special)<=NATIVE_SLOTS and not self.occupied.intersection(CUSTOM):return {}
        holders=self.appearance_holders()
        overflow=[r for r in self.appearance_order if r in special-set(holders)]
        bodies=bodies or {}
        if share:
            # An extended body is one descriptor for the whole process. An
            # officer who has one through another script uses it here too
            # and leaves the native slot to one who would look generic.
            spare=[r for r in reversed(holders) if r in bodies]
            for n,r in enumerate(overflow):
                if spare and r not in bodies:overflow[n]=spare.pop(0)
        used=self.original_roles|self.occupied
        reserved=set(bodies.values())
        check(len(reserved)==len(bodies) and reserved<=set(BODY_IDS) and not reserved&used
              and all(type(k)==int and 0<=k<=40 and type(v)==int for k,v in bodies.items()),
              '擴充模型與部署衝突')
        free=[i for i in reversed(range(41,326)) if i not in used|reserved]
        check(len(overflow)==max(0,len(special)-NATIVE_SLOTS) and len(free)>=len(overflow),'無法分配武將外觀')
        models={r:bodies[r] if r in bodies else free.pop(0) for r in overflow}
        return bind_custom(models,used,BODY_IDS,read_record(8)) if self.occupied.intersection(CUSTOM) else models
    def changed(self,item):
        d=copy.deepcopy(self.doc)
        d['changes'].append(item)
        updated=Plan(self.scene.index,d)
        updated.check_guard_space()
        return updated
    def remaining(self):
        total=sum(sum(role>=0 for role in row[12::2])+overflow(row) for row in self.rows)
        # While replaying the editor log only the zero boundary matters.
        if not hasattr(self,'_space') and total<self.native_limit():return self.native_limit()-total
        if hasattr(self,'_space') and self.player:
            from player_company import groups
            total+=len(groups(self.player))
        return self.limit()-total
    def limit(self):
        if self.legacy_layout:return self.native_limit()
        from squad_packing import savings
        # 202 needs the two spare same-kind spaces in named units too.
        # Named officers can receive soldiers but never move or donate.
        named=self.scene.index==202
        if not hasattr(self,'_space'):return self.native_limit()+savings(self.rows,named=named)
        if 'savings' not in self._space:self._space['savings']=savings(self.rows,named=named)
        return self.native_limit()+self._space['savings']
    def native_limit(self):
        idx=self.scene.index
        if not self.legacy_layout and idx in FORT_GROUPS:
            # A saved 202 edit log adds units before resizing them. Replay
            # intermediate steps at the old cap, then pack and enforce the
            # real budget in materialize() before staging any launch data.
            if idx==202 and not hasattr(self,'field'):return 160
            # Set aside the remaining native support owners and one supply
            # slot in addition to the 35 native reserves minus skipped P2.
            n=300-34-sum(FORT_GROUPS[idx])-sum(GATE_GROUPS[idx])*gate_count(self.scene)
            # At least three roaming support slots. Use actual free space
            # at launch, after skipping missing rows and the player's row.
            if idx==202:
                # A player escort can use two of three contingent patrol slots.
                # Keep one slot for its physical replacements. Opening owners,
                # both gate waves and every garrison still fit.
                if self.split_player and len(self.player)>1:
                    # An empty native row (e.g. 18) has no terminal slot.
                    # Recalculate if the player fills it later.
                    from player_company import reserve_capacity
                    return reserve_capacity(self)-1
                return n-len(WALLS[idx])-(1 if self.player else 3)
            return n-len(WALLS.get(idx,()))-SUPPORT_GROUPS-1
        # Single player skips P2 and its reserve, so 35 reserves minus
        # the counted P2 group. Budget separately for forts and gate crews.
        # Keep at least one mixed guard squad per player-owned siege gate.
        return min(168,300-34-7*len(self.scene.forts)-10*gate_count(self.scene))-len(WALLS.get(self.scene.index,()))
    def available_slots(self):
        return [i for i in self.slots if i not in self.created and i not in self.linked]
    def squad_room(self,i,side):
        # Number of additional complete or partial squads that fit. Account
        # for the actual loading hosts, including re-packing on a full map.
        key=i,side
        if key in self._space:return self._space[key]
        new=self.rows[i][1]<0
        at=12 if new else next_member(self.rows[i])
        if not new and -1 in self.rows[i][12:at:2]:return 0
        limit=min(self.remaining(),((28 if i in EXTRA else 30)-at)//2)
        for n in range(limit,0,-1):
            probe=copy.copy(self)
            probe.rows=self.rows.copy()
            row=probe.rows[i]=copy.deepcopy(self.rows[i])
            if new:
                probe.created=self.created|{i}
                row[1],row[6]=side,0
            row[at:at+2*n]=[350,4]*n
            try:
                probe.materialize()
                probe.check_guard_space()
            except ValueError:continue
            self._space[key]=n
            return n
        self._space[key]=0
        return 0
    def player_limit(self,role,preset,j=None):
        from player_company import limit
        return limit(self,role,preset,j)
    def single_limit(self,cmd):
        """The editor cannot offer more than either combat or layout allows."""
        k=cmd[3] if cmd[0]=='type' else cmd[2]
        return self.packing_limit(cmd,SQUAD_CAPS[k]) if k in FIELD_SQUADS else 0
    def packing_limit(self,cmd,upper=SQUAD_LIMIT):
        # A partial group can fit into spare places in another group.
        # Try the desired size first, then search in individual soldiers.
        key=tuple(cmd),upper
        if key in self._space:return self._space[key]
        lo,hi=0,upper
        while lo<hi:
            n=upper if hi==upper else (lo+hi+1)//2
            try:self.changed(cmd+[{'soldiers':n}])
            except ValueError:hi=n-1
            else:lo=n
        self._space[key]=lo
        return lo
    def loading_space(self,side):
        return sum((30-next_member(r))//2 for i,r in enumerate(self.staged) if self.host(i,r,side))
    def check_guard_space(self):
        if self.player and self.split_player:
            from player_company import check_reserves
            check_reserves(self)
        gates=len(WALLS.get(self.scene.index,()))
        if gates:
            check(self.loading_space(0)>=gates,'每道城門需預留一個開場友軍小隊位置')
    def vacant(self,side):
        normal=[i for i in free_rows(self.rows) if i not in self.removed]
        space=max(0,self.remaining())
        available=self.available_slots()
        # Need a same-side initial unit for loading the additional models.
        room=self.loading_space(side)
        if not side:room=max(0,room-len(WALLS.get(self.scene.index,())))
        room+=8*len(normal[:space])
        return (normal+available[:room])[:space]
    def host(self,i,r,side):
        return (2<=i<36 and r[1]==side and r[6]==0 and
                (r[12] in ROLES or (i in self.created and squad_type(r))) and
                next_member(r)<=28 and -1 not in r[12:next_member(r):2])
    def stage(self,source,*,keep_host=None):
        # Load added models through the native squad loader. No new fixed
        # records, and never change the order of a host's own members.
        rows=copy.deepcopy(source[:36])
        bindings={}
        for j in sorted(self.created.intersection(EXTRA),key=lambda j:(-next_member(source[j]),j)):
            r=source[j]
            block=r[12:next_member(r)]
            candidates=[i for i,h in enumerate(rows) if i!=keep_host and
                        self.host(i,h,r[1]) and next_member(h)+len(block)<=30]
            check(candidates,'已無同陣營的編隊空間，請先移除一支小隊')
            i=min(candidates,key=lambda i:(rows[i][12] not in ROLES,rows[i][12]<41,
                                          i in self.scene.commanders,next_member(rows[i]),i))
            at=next_member(rows[i])
            rows[i][at:at+len(block)]=block
            bindings[j]=(i,(at-12)//2,len(block)//2)
        return rows,bindings
    def materialize(self,repack=False):
        # Keep one editable pair per squad. Only the launch layout expands.
        # All original officers keep their sub-indices. No shared templates,
        # 32-bit actor masks or native member arrays are enlarged.
        self.linked={}
        self.field=copy.deepcopy(self.rows)
        pending={}
        for i,r in enumerate(self.field):
            for j,n in sorted(r.sizes.items()):
                t=r[13+2*j]
                cap=SIZES[t]
                if n<cap:continue
                del r.sizes[j]
                if n==cap:continue
                check(-1 not in r[12:next_member(r):2],'劇情空位後無法增編小隊')
                model=SQUADS[PRESETS[t]][1]
                while n>cap:
                    n-=cap
                    pending.setdefault(i,[]).append((model,t,min(n,cap)))
        from player_company import groups,install,packing_budget
        own=groups(self.player)
        check(len(own)<=8,'玩家部隊最多可用八個實體小隊，請減少人數')
        self.packed=0
        if not self.legacy_layout:
            from squad_packing import compact
            self.packed=compact(self.field,pending,packing_budget(self,len(own),pending),
                                named=self.scene.index==202,need_slot=bool(own) or repack)
        elif pending:check(self.remaining()>=0,'本關編隊空間不足，請減少人數')
        self.staged,self.bindings=self.stage(self.field)
        def fill(row,groups):
            at=next_member(row) if row[12]>=0 else 12
            for model,t,n in groups:
                row[at:at+2]=[model,t]
                if n<SIZES[t]:row.sizes[(at-12)//2]=n
                at+=2
        # Prioritize scripted reinforcements. Their soldiers must stay
        # dormant together and cannot use separate support units.
        for i in sorted(pending,key=lambda i:(not self.rows[i][6],i)):
            groups=pending[i]
            r=self.field[i]
            room=((28 if i in EXTRA else 30)-next_member(r))//2
            for n in range(min(len(groups),room),0,-1):
                candidate=copy.deepcopy(r)
                fill(candidate,groups[:n])
                self.field[i]=candidate
                try:staged,bindings=self.stage(self.field)
                except ValueError:
                    self.field[i]=r
                    continue
                self.staged,self.bindings=staged,bindings
                del groups[:n]
                break
            check(not groups or not r[6],'劇情增援不能提前派出隨行士兵，請減少人數')
        # Large or compact-type squads may exceed even a whole owner list.
        # Load the rest via same-side support slots following the same order
        # source. Reserve from the tail so saved user-facing IDs never move.
        used=set()
        for i,groups in pending.items():
            if not groups:continue
            r=self.rows[i]
            spots=[q for q in self.neighbors(r[9]//10,r[10]//10) if not self.reserved_post(*q)]
            while groups:
                slots=self.available_slots()
                if not slots and not (own or repack or self.legacy_layout):
                    # A full deployment can run out of owners before group
                    # records. Retry once using the same total merge budget
                    # but release support slots first, as for a player party.
                    return self.materialize(repack=True)
                check(slots,'本關擴充位置不足，請減少人數')
                child=slots[-1]
                hosts=[h for h,a in enumerate(self.staged) if self.host(h,a,r[1])]
                check(hosts,'同陣營編隊空間不足，請減少人數')
                h=min(hosts,key=lambda k:(next_member(self.staged[k]),self.staged[k][12]<41,
                                          k in self.scene.commanders,k))
                host=self.staged[h]
                at=next_member(host)
                n=min((30-at)//2,len(groups))
                spot=next((q for q in spots if q not in used),None)
                check(spot is not None,'附近無法容納整個小隊，請移動部隊或減少人數')
                used.add(spot)
                x,z=spot
                dest=self.field[child]=Row([-1,r[1],-1,-1,-1,3,0,1,0,10*x+5,10*z+5,r[11]]+[-1]*20)
                fill(dest,groups[:n])
                host[at:at+2*n]=dest[12:12+2*n]
                self.bindings[child]=(h,(at-12)//2,n)
                self.linked[child]=i
                del groups[:n]
        install(self,own)
        self.counts={(i,j):n for i,r in enumerate(self.field) for j,n in r.sizes.items()}
    def stage_walls(self):
        # Borrow opening squad loaders, never editor IDs. The worker splits
        # these suffixes into the gate's own reserved captain formation.
        gates=WALLS.get(self.scene.index,())
        if not gates or self.wall:return
        sides=ints(self.scene.parts[2])[22:25]
        check([i for i,v in enumerate(sides) if v>=0]==list(range(len(gates)))
              and not any(sides[:len(gates)]),'城門守方不符')
        space=self.native_limit()-sum(m>=0 for r in self.staged for m in r[12::2])+len(gates)
        taken={(r[9]//10,r[10]//10) for r in self.field if r[1]>=0}
        # One squad for each gate. A unit of several squads keeps formation
        # around its leader, which would put the others off the wall.
        for kinds in ((WALL_KIND,),):
            if space<len(kinds)*len(gates):continue
            staged=copy.deepcopy(self.staged)
            wall={}
            block=[v for kind in kinds for v in (GUARD,kind)]
            for gate,(x,z,facing) in enumerate(gates):
                check(land(self.scene,x,z),'城門守軍部署地形不符')
                # If an edited unit occupies the approach, shift sideways
                # or farther out on the same walkable exterior region.
                if (x,z) in taken:
                    dx,dz={0:(0,1),2:(1,0),4:(0,-1),6:(-1,0)}[facing]
                    options=[(a,b) for a in range(x-3,x+4) for b in range(z-3,z+4)
                             if (a,b) not in taken and (a-x)*dx+(b-z)*dz>=0
                             and self.scene.grid[a+96*b]==self.scene.grid[x+96*z]]
                    if options:
                        x,z=min(options,key=lambda q:((q[0]-x)**2+(q[1]-z)**2,
                                                      (q[0]-x)*dx+(q[1]-z)*dz))
                hosts=[i for i,r in enumerate(staged) if self.host(i,r,0) and next_member(r)+len(block)<=30]
                if not hosts:break
                h=min(hosts,key=lambda i:(staged[i][12] not in ROLES,i in self.scene.commanders,
                                         staged[i][12]<41,next_member(staged[i]),i))
                at=next_member(staged[h])
                staged[h][at:at+len(block)]=block
                row=[-1,0,-1,-1,-1,3,0,1,0,x*10+5,z*10+5,facing]+block+[-1]*(20-len(block))
                wall[gate]=(h,(at-12)//2,len(kinds),tuple(row))
            if len(wall)==len(gates):
                self.staged,self.wall=staged,wall
                return
        raise ValueError(self.scene.title+' 開場友軍小隊位置不足，請為每道城門各留一個小隊位置')
    def can_remove(self,i,j):
        r=self.rows[i]
        if r[1] not in (0,1) or not (r[12] in ROLES or squad_type(r)):return False
        if j==0:return i in self.created or i not in protected(self.scene.index)
        at=12+2*j
        if not 1<=j<=8 or r[at]<0:return False
        if i in self.created or (i,at) in self.added:return True
        return (345<=r[at]<=360 or 41<=r[at]<=325 and not r[6]) and r[at+1] in EDITABLE
    def deputy_slot(self,i):
        # Preserve all officers and special squads. At capacity, the editor
        # can offer to promote one ordinary soldier in the last eligible squad.
        r=self.rows[i]
        if r[1] not in (0,1) or r[12] not in ROLES:return None
        return next((j for j in range(8,0,-1) if 350<=r[12+j*2]<=360
                     and r[13+j*2] in EDITABLE and self.can_remove(i,j)),None)
    def can_detach(self,i,j):
        if not 1<=j<=8 or not self.can_remove(i,j):return False
        row=self.rows[i]
        role,kind=row[12+2*j:14+2*j]
        return not row[6] and ((role in ROLES and kind in EDITABLE
                and sum(r[12::2].count(role) for r in self.rows)==1)
                or (role in DEPUTY_NAMES and kind in EDITABLE)
                or (350<=role<=360 and kind in PRESETS))
    def detach(self,i,j):
        # Transfer a named officer or a regular squad as one operation.
        # No extra group record is required, even on a full battlefield.
        check(self.can_detach(i,j),'請選擇可分隊的部將或小隊')
        free=self.available_slots()
        check(free,'雙方共用的擴充位置已滿')
        row=self.rows[i]
        role,kind=row[12+2*j:14+2*j]
        a,b=self.nearby(row)
        size=row.sizes.get(j)
        self.remove(i,j)
        if role in ROLES or role in DEPUTY_NAMES:
            self.apply(['deputy' if role in DEPUTY_NAMES else 'general',free[0],role,row[1],a,b])
            self.rows[free[0]][13]=kind
        else:self.apply(['independent',free[0],PRESETS[kind],row[1],a,b])
        if size is not None:self.rows[free[0]].sizes[0]=size
    def neighbors(self,x,z,leaving=()):
        taken={(r[9]//10,r[10]//10) for i,r in enumerate(self.rows) if r[1]>=0 and i not in leaving}
        taken.add((x,z))
        options=[(a,b) for a in range(x-3,x+4) for b in range(z-3,z+4)
                 if (a,b) not in taken and land(self.scene,a,b)
                 and self.scene.grid[a+96*b]==self.scene.grid[x+96*z]]
        return sorted(options,key=lambda pos:(pos[0]-x)**2+(pos[1]-z)**2)
    def nearby(self,row):
        options=self.neighbors(row[9]//10,row[10]//10)
        check(options,'主將附近同一區域沒有空格')
        return options[0]
    def selectable(self,i):
        r=self.rows[i]
        return i>=2 and r[1] in (0,1) and (r[12] in ROLES or bool(squad_type(r)))
    def can_move(self,i):
        return self.selectable(i) and not self.rows[i][6] and i not in self.escorts
    def occupant(self,x,z):
        return next((i for i,r in enumerate(self.rows)
                     if r[1]>=0 and r[9]//10==x and r[10]//10==z),None)
    def reserved_post(self,x,z):
        return self.scene.index in (201,202) and (x,z) in HULAO_CREWS
    def destination(self,x,z,*,moving=False):
        number(x,1,95)
        number(z,1,95)
        check(land(self.scene,x,z),'請點選可通行的地面')
        check(self.occupant(x,z) is None,'此處已有部隊，請改選鄰格')
        if moving:check(not self.reserved_post(x,z),'此格已預留給城牆守軍，請改選鄰格')
    def move(self,i,x,z):
        check(self.can_move(i),'請選擇開場已在場的主將或獨立隊')
        self.destination(x,z,moving=True)
        # Members share the leader's row. Linked escort rows need their own
        # nearby cells. Reserve all of them before changing any coordinates.
        escorts=[k for k,parent in self.escorts.items() if parent==i]
        if escorts:
            spots=[q for q in self.neighbors(x,z,{i,*escorts}) if not self.reserved_post(*q)]
            check(len(spots)>=len(escorts),'目標附近同一區域沒有足夠空格容納隨軍隊')
            for k,(a,b) in zip(escorts,spots):
                self.rows[k][9:11]=[10*a+5,10*b+5]
        self.rows[i][9:11]=[10*x+5,10*z+5]
    def remove(self,i,j):
        check(self.can_remove(i,j),'劇情、增援或任務需要此武將，無法刪除')
        r=self.rows[i]
        at=12+2*j
        if j:
            r[at:]=r[at+2:]+[-1,-1]
            r.sizes={k-int(k>j):v for k,v in r.sizes.items() if k!=j}
        else:
            r.sizes.clear()
            for squad,parent in list(self.escorts.items()):
                if parent==i:self.remove(squad,0)
            self.escorts.pop(i,None)
            if i in self.created:
                self.created.remove(i)
                r[:]=list(self.scene.rows[i]) if i<36 else [-1]*32
            else:
                # Do not recycle a stock identity in a later scripted order.
                self.removed.add(i)
                r[:]=[-1,-1,-1,-1,-1,3,0,0,0,0,0,0]+[-1]*20
        self.added=[(k,n-2 if k==i and n>at else n) for k,n in self.added if k!=i or (j and n!=at)]
        self.occupied={m for row in self.rows for m in row[12::2] if m in ROLES}
        self.occupied.update(role for role,_,_ in self.player if role in ROLES)
    def can_reform(self,i,j):
        row=self.rows[i]
        role,kind=row[12+2*j:14+2*j]
        return (row[1] in (0,1) and (row[12] in ROLES or i in self.created and squad_type(row))
                and (role in ROLES or 345<=role<=360) and kind in EDITABLE)
    def compose(self,cmd,n):
        # Old commands are full templates. An optional last integer is the
        # requested number of soldiers, excluding named officers and deputies.
        # Replay a single edit so overflow, validation and undo stay atomic.
        # Tagged sizes denote one editable squad. Plain integers in older
        # plans can have later commands referring to the individual pieces.
        single=isinstance(n,dict)
        if single:
            check(n.keys()=={'soldiers'},'小隊人數資料不符')
            n=number(n['soldiers'],0,SQUAD_LIMIT)
        else:number(n,0,225)
        op,i=cmd[:2]
        self.apply(cmd)
        if op=='escort':i=next(reversed(self.escorts))
        row=self.rows[i]
        j=cmd[2] if op=='type' else (self.added[-1][1]-12)//2 if op=='squad' else 0
        check(-1 not in row[12:12+2*j:2],'劇情空位後的小隊無法指定人數')
        officer=has_leader(row[12+2*j])
        if not n:
            check(officer and op=='type','無將小隊至少需要一名士兵')
            row[13+2*j]=1
            return
        _,model,kind,capacity=SQUADS[PRESETS[row[13+2*j]]]
        total=n+int(officer)
        if single:
            if total!=capacity:row.sizes[j]=total
            return
        while total>capacity:
            total-=capacity
            check(self.remaining()>0,'本關小隊容量已滿')
            check(-1 not in row[12:next_member(row):2],'劇情空位後無法增編小隊')
            j=(next_member(row)-12)//2
            self.append(i,model,kind)
        if total<capacity:row.sizes[j]=total
    def apply(self,cmd):
        check(isinstance(cmd,list) and len(cmd)>=2,'編隊操作不完整')
        op=cmd[0]
        if op=='player':
            from player_company import change
            return change(self,cmd)
        i=number(cmd[1],2,59)
        check(i<36 or i in self.slots,'無效的部隊位置')
        row=self.rows[i]
        if op in ('type','squad','escort','independent') and len(cmd)=={'type':5,'squad':4,'escort':4,'independent':7}[op]:
            return self.compose(cmd[:-1],cmd[-1])
        if op=='guandu208':
            from roster208 import VERSIONS,replace_campaign
            check(len(cmd)==3 and i==2 and type(cmd[2])==int and cmd[2] in VERSIONS
                  and self.scene.index==208 and not self.guandu,'官渡史實部署不符')
            replace_campaign(self,ROLES,DEPUTY_NAMES,cmd[2])
        elif op=='appearance':
            check(len(cmd)==4,'外觀設定不完整')
            take,give=number(cmd[2],0,40),number(cmd[3],0,40)
            holders=self.appearance_holders()
            check(take in row[12::2] and take in self.appearance_order and take not in holders
                  and give in holders,'只能與有專屬外觀的新增武將交換')
            a,b=self.appearance_order.index(take),self.appearance_order.index(give)
            self.appearance_order[a],self.appearance_order[b]=give,take
        elif op=='move':
            check(len(cmd)==4,'起始位置資料不符')
            self.move(i,cmd[2],cmd[3])
        elif op=='detach':
            check(len(cmd)==3,'分隊資料不符')
            self.detach(i,number(cmd[2],1,8))
        elif op=='remove':
            check(len(cmd)==3,'刪除資料不符')
            self.remove(i,number(cmd[2],0,8))
        elif op=='officer_lead':
            check(len(cmd)==4 and not row[6] and number(cmd[3],1,8)==self.deputy_slot(i),
                  '請先選擇開場有普通士兵小隊的主將')
            role,j=cmd[2:]
            check(type(role)==int and role in OFFICERS and role not in self.occupied,'請選尚未部署的三國志14武將')
            at=12+2*j
            check(row[at+1] in PRESETS,'特殊小隊無法接掌')
            row[at]=role
            self.occupied.add(role)
            self.added.append((i,at))
            if headcount(row,j)==1:
                row[at+1]=1
                row.sizes.pop(j,None)
        elif op=='deputy_lead':
            check(len(cmd)==4 and number(cmd[3],1,8)==self.deputy_slot(i),'小隊不可改任副將')
            at=12+cmd[3]*2
            row[at]=number(cmd[2],345,349)
            # Native single-model soldiers use template 0, lone officers use 1.
            if headcount(row,cmd[3])==1:
                row[at+1]=1
                row.sizes.pop(cmd[3],None)
        elif op=='disband':
            check(len(cmd)==2 and row[1] in (0,1) and (row[12] in ROLES or row[12] in DEPUTY_NAMES) and
                  row[13] in PRESETS,'主將本隊沒有可遣散的士兵')
            row[13]=1    # Native single-officer group. Preserve all other pairs.
            row.sizes.pop(0,None)
        elif op in ('general','attach','independent','deputy','deputy_attach'):
            check(len(cmd)==(3 if op in ('attach','deputy_attach') else 6),'編隊資料不符')
            if op in ('deputy','deputy_attach'):
                role=number(cmd[2],345,349)
                kind=4
            elif op=='independent':
                _,role,kind,_=SQUADS[number(cmd[2],0,len(SQUADS)-1)]
            else:
                role=cmd[2]
                check(type(role)==int and role in ROLES,'無效的武將或缺少自創武將名冊')
                kind=4
                check(role not in self.occupied,'此武將已在劇本中')
            if op not in ('attach','deputy_attach'):
                check(len(cmd)==6 and ((i in free_rows(self.rows) and i not in self.removed) or
                      (i in EXTRA and i not in self.created)),'無可用的獨立位置')
                side=number(cmd[3],0,1)
                x,z=cmd[4:6]
                self.destination(x,z)
                row[:]=[-1,side,-1,-1,-1,3,0,1,0,x*10+5,z*10+5,4 if not side else 0,role,kind]+[-1]*18
                self.created.add(i)
                check(self.remaining()>=0,'本關小隊容量已滿')
            else:
                check(len(cmd)==3 and self.remaining()>0,'部將位置已滿')
                self.append(i,role,kind)
            if role in ROLES:self.occupied.add(role)
            if role<41 and role not in self.original_roles and role not in self.appearance_order:
                self.appearance_order.append(role)
        elif op=='squad':
            # A last partial squad may fit an existing group. Materialize
            # checks the actual size once compose has attached the count.
            check(len(cmd)==3 and (not self.legacy_layout or self.remaining()>0),'本關小隊容量已滿')
            _,role,kind,_=SQUADS[number(cmd[2],0,len(SQUADS)-1)]
            self.append(i,role,kind)
        elif op=='escort':
            check(len(cmd)==3 and row[1] in (0,1) and row[12] in ROLES and not row[6],
                  '請選擇開場已在場的武將')
            free=self.available_slots()
            check(free,'雙方共用的擴充位置已滿')
            self.apply(['independent',free[0],cmd[2],row[1],*self.nearby(row)])
            self.escorts[free[0]]=i
        elif op=='type':
            check(len(cmd)==4,'兵種資料不符')
            at=number(cmd[2],0,8)*2+12
            _,role,kind,_=SQUADS[number(cmd[3],0,len(SQUADS)-1)]
            old=row[at]
            check(self.can_reform(i,cmd[2]),'特殊小隊不可修改')
            row.sizes.pop(cmd[2],None)
            # Keep the identity of named officers and anonymous deputies.
            if not has_leader(old):row[at]=role
            row[at+1]=kind
        else:raise ValueError('無效的部署操作')
    def append(self,i,role,kind):
        r=self.rows[i]
        check(r[1] in (0,1) and (r[12] in ROLES or
              (i in self.created and squad_type(r) and 350<=role<=360)),'請先選擇友軍或敵軍武將')
        at=next_member(r)
        check(at<=(26 if i in EXTRA else 28),'本隊已滿，請減少人數或選擇其他部隊')
        r[at:at+2]=[role,kind]
        self.added.append((i,at))
    def render(self,*,campaign_events=False):
        source=self.scene.raw
        def native(row):
            if not self.models:return row
            row=row.copy()
            row[12::2]=[self.models.get(r,r) for r in row[12::2]]
            return row
        rows=b''.join(pack(*native(row)) for row in self.staged)
        check(len(rows)==4608,'編隊資料長度錯誤')
        if self.guandu:
            from guandu208 import neutral_208
            source=neutral_208(source)
        raw=source[:200]+rows+source[4808:]
        if campaign_events and self.scene.index==231:
            from fancheng231 import deploy_231
            return deploy_231(raw)
        return raw
def model_space():return DIR/'model-space.json'
def last_space(index):
    # Body entries left over at the last load of this script, counted in the game.
    try:return int(json.loads(model_space().read_text('utf8'))[str(index)]['free'])
    except (OSError,ValueError,KeyError,TypeError):return None

def body_pool(plans):
    # The descriptor table is shared for the whole process. Allocate each
    # requested role once across scripts and never borrow an actual officer.
    busy=set().union(*(p.occupied for p in plans.values())) if plans else set()
    free=[v for v in BODY_IDS if v not in busy]
    need=[(p.appearance_holders(),[r for r in p.model_overflow() if r<41]) for _,p in sorted(plans.items())]
    need=[(hold,over) for hold,over in need if over]
    roles=list(dict.fromkeys(r for _,over in need for r in over))
    def cost(chosen):
        # Officers left with a generic look, then native slots given up.
        generic=surrendered=0
        for hold,over in need:
            direct=len(chosen.intersection(over))
            lent=min(len(over)-direct,len(chosen.intersection(hold)))
            generic+=len(over)-direct-lent
            surrendered+=lent
        return generic,surrendered
    pick=roles[:len(free)]
    every=list(dict.fromkeys(roles+[r for hold,_ in need for r in hold]))
    size=min(len(free),len(every))
    if size and cost(set(pick))[0] and comb(len(every),size)<=20000:
        # Not everyone fits in first-come order. A body can serve the same
        # officer in several scripts, so search for the set that leaves the
        # fewest generic looks, then stays closest to first-come order.
        first=set(pick)
        pick=min(combinations(every,size),
                 key=lambda c:(*cost(set(c)),-len(first.intersection(c)),[every.index(r) for r in c]))
    pool=dict(zip(pick,free))
    live=set().union(*(p.model_overflow(pool) for p in plans.values())) if plans else set()
    return {r:a for r,a in pool.items() if r in live}

def saved_plans(preview=None):
    plans={i:Plan(i) for i in range(200,245) if (DIR/f'{i}.json').is_file()
           and (preview is None or i!=preview.scene.index)}
    if preview is not None:plans[preview.scene.index]=preview
    return plans

def snapshot(index):return DIR/f'active-{index}.json'
def extend(sc):
    # The active plan is frozen at launch. Edits saved while playing belong
    # to the next launch, even if only a point on the map was changed.
    path=snapshot(sc.index)
    if not path.exists():return
    try:
        doc=json.loads(path.read_text('utf8'))
        bodies={int(k):v for k,v in doc.pop('_bodies',{}).items()}
        guards=doc.pop('_wall',False)
        # Snapshots from before shared bodies carry no mark. Read them the
        # way they were staged, so a helper started mid-session still binds.
        share=doc.pop('_share',False)
        compact_layout=doc.pop('_compact',False)
        split_player=doc.pop('_player_squads',False)
        # An older battle may be running during an upgrade. Reconstruct
        # its exact layout before interpreting any per-slot counts.
        for legacy in ((False,) if compact_layout else (True,False)):
            try:
                plan=Plan(sc.index,doc,legacy_layout=legacy,split_player=split_player)
                if guards:plan.stage_walls()
                plan.models=plan.model_overflow(bodies,share)
                # The current or previous launcher may still own this session.
                # Match the frozen rows and a recognized event envelope, then
                # require the exact journal contents before binding extra units.
                expected=plan.render()
                if sc.raw==expected:break
                if sc.index==231 and sc.raw[200:4808]==expected[200:4808]:
                    from fancheng231 import is_patched
                    if is_patched(sc.raw):break
            except ValueError:continue
        else:return
        if not (plan.bindings or plan.models or plan.wall or plan.counts or plan.packed) or sc.raw!=journal(sc.index).read_bytes():return
        sc.counts=plan.counts.copy()
        sc.wall=plan.wall.copy()
        sc.models=plan.models.copy()
        sc.aliases={v:k for k,v in sc.models.items()}
        sc.custom={r:copy.deepcopy(CUSTOM[r]) for r in sc.models if r in CUSTOM}
        for i,r in list(sc.roster.items()):
            if any(m in sc.aliases for m in r[12::2]) or plan.linked or plan.packed:sc.roster[i]=tuple(plan.field[i])
        for i,binding in plan.bindings.items():
            row=tuple(plan.field[i])
            sc.extra[i]=binding
            sc.roster[i]=row
            sc.parents[i]=sc.chiefs[row[1]]
        sc.escorts=plan.escorts.copy()
        sc.linked=plan.linked.copy()
        sc.escorts.update({child:plan.escorts.get(i,i) for child,i in plan.linked.items()})
        sc.parents.update(sc.escorts)
    except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError):return
def runtime_settings(index):
    try:return load(index)
    except (OSError,TypeError,ValueError,IndexError,KeyError):return empty()

# The archive is locked by SM5 while open. Apply queued rows only before
# launching, with a per-record journal to restore originals on exit/recovery.
def journal(index):return DIR/f'active-{index}.bin'
def body_log():return DIR/'active-bodies.json'
def body_offset(alias):return alias*72+12

# A shared body descriptor can only get its native weapon and animations
# when every use was checked for the smaller motion and attachment lists.
# Journal flags must survive crashes and older body-only deployments.
KITS={18:(208,'guandu18'),11:(201,'hulao11')}

def fits_kit(rows,stock,bodies,role):
    alias=bodies.get(role)
    if alias is None:return False
    participants={r for row in rows for r in row[12::2] if r>=0 and r not in (465,466)}
    # 201 also calls up siege crews and alternate troop variants.
    stop=423 if role==11 else 375
    if alias not in participants or any(i>=stop for i in participants):return False
    participants.update(range(345,stop))
    participants.update((332,333,334,336,337,339))
    participants.add(role)
    for off,capacity in ((16,30),(20,27)):
        keys={struct.unpack_from('<i',stock,i*72+off)[0] for i in participants}
        if len(keys-{-1})+2>capacity:return False
    return True

def guandu_kit(rows,stock,bodies):
    return fits_kit(rows,stock,bodies,18)

def model_cells(bodies,kit):
    # Keep the legacy True/False calling convention for archive checks.
    kits=({18} if kit else set()) if isinstance(kit,bool) else kit
    for role,alias in bodies.items():
        yield body_offset(alias),BODY_ORIGINAL[alias],role
        if role in kits:
            for off in (16,20):yield alias*72+off,41 if alias==182 else BODY_ORIGINAL[alias],role

def body_block(f):
    check(INDEX[8][0]==467*72 and START[8]==77357056,'武將模型表版本不符')
    f.seek(START[8])
    data=f.read(467*72)
    check(len(data)==467*72,'武將模型表不完整')
    return data

def stage_bodies(archive,bodies,restore=False):
    # No files containing model assets are written. The tiny recovery journal
    # records the intended IDs, so even an interrupted multi-row edit can be
    # restored after checking all other bytes against the known stock hash.
    path=body_log()
    kits=set()
    if restore:
        if not path.exists():return
        doc=json.loads(path.read_text('utf8'))
        for role,(_,flag) in KITS.items():
            if flag in doc:
                check(doc.pop(flag) is True and str(role) in doc,'武將外觀記錄錯誤')
                kits.add(role)
        bodies={int(k):v for k,v in doc.items()}
    elif not bodies:return
    check(len(set(bodies.values()))==len(bodies) and all(type(r)==int and 0<=r<41 and
          type(a)==int and a in BODY_IDS for r,a in bodies.items()),'模型索引錯誤')
    with archive.open('r+b') as f:
        raw=body_block(f)
        stock=bytearray(raw)
        for pos,original,role in model_cells(bodies,kits):
            before=pack(original)
            check(raw[pos:pos+4]==before or restore and raw[pos:pos+4]==pack(role),'武將模型已變更，未覆寫')
            stock[pos:pos+4]=before
        check(sha(stock)==BODY_HASH,'武將模型表已變更，未覆寫')
        target=stock.copy()
        if not restore:
            check(not path.exists(),'尚未還原上次擴充模型')
            shared=set()
            for i in range(200,245):
                f.seek(START[i])
                data=f.read(INDEX[i][0])
                verify_current(i,data)
                present=[v for row in struct.iter_unpack('<32i',data[200:4808]) for v in row[12::2]]
                for role,alias in bodies.items():
                    if alias not in present:continue
                    sc=Scene(i,data)
                    extend(sc)
                    check(present.count(alias)==1 and sc.aliases.get(alias)==role and
                          role not in present,'擴充模型占用劇本武將')
                    if role in KITS:
                        if i!=KITS[role][0]:shared.add(role)
                        elif fits_kit(sc.rows,stock,bodies,role):kits.add(role)
            kits.difference_update(shared)
            for role,alias in bodies.items():
                src=body_offset(role)
                check(stock[src:src+4]==pack(role) and INDEX[933+role][0]>0 and
                      all(INDEX[1005+role*2+k][0]>0 for k in (0,1)),'缺少無雙模型')
            for pos,original,role in model_cells(bodies,kits):
                src=role*72+pos%72
                check(stock[src:src+4]==pack(role) and stock[pos:pos+4]==pack(original),'外觀資源不符')
                target[pos:pos+4]=stock[src:src+4]
            doc=dict(bodies)
            for role in sorted(kits):doc[KITS[role][1]]=True
            atomic(path,json.dumps(doc).encode('utf8'))
        for pos,_,_ in model_cells(bodies,kits):
            if target[pos:pos+4]==raw[pos:pos+4]:continue
            f.seek(START[8]+pos)
            check(f.read(4)==raw[pos:pos+4],'武將模型剛被修改')
            f.seek(START[8]+pos)
            if f.write(target[pos:pos+4])!=4:raise OSError('擴充模型寫入不完整')
        f.flush()
        os.fsync(f.fileno())
        check(body_block(f)==target,'武將模型寫入驗證失敗')
    if restore:path.unlink()

def launch_sync(restore=False,archive=None,*,walls=False):
    archive=LIVE if archive is None else Path(archive)
    if restore:
        stage_bodies(archive,{},True)
        return sync(True,archive)
    plans=saved_plans()
    if archive==LIVE and 231 not in plans:plans[231]=Plan(231)
    if walls:
        for i in WALLS:
            if i not in plans:plans[i]=Plan(i)
            plans[i].stage_walls()
    bodies=body_pool(plans)
    if not bodies:return sync(archive=archive,plans=plans,campaign_events=True)
    check(not body_log().exists(),'尚未還原上次擴充模型')
    try:
        changed=sync(archive=archive,plans=plans,bodies=bodies,campaign_events=True)
        check(bool(changed),'找不到擴充模型對應的部署')
        stage_bodies(archive,bodies)
        return changed
    except Exception:
        launch_sync(True,archive)
        raise

def valid_envelope(index,raw,stock):
    if len(raw)!=len(stock):return False
    if raw[:200]==stock[:200] and raw[4808:]==stock[4808:]:return True
    if index==231:
        from fancheng231 import is_patched
        return is_patched(raw)
    if index!=208:return False
    from guandu208 import is_neutral
    return is_neutral(raw)
def verify_current(index,raw):
    stock=original(index)
    if raw==stock:return
    path=journal(index)
    check(path.is_file() and raw==path.read_bytes() and valid_envelope(index,raw,stock),
          f'劇本 {index} 已被其他工具修改，未覆寫')
def write_rows(f,index,before,after):
    if index in (208,231) and (before[:200]!=after[:200] or before[4808:]!=after[4808:]):
        # Both endpoints must be fingerprinted, same-size versions of
        # the corresponding approved reinforcement event edit.
        stock=original(index)
        title='官渡' if index==208 else '樊城'
        check(valid_envelope(index,before,stock) and valid_envelope(index,after,stock),
              title+'增援劇情版本不符')
        f.seek(START[index])
        check(f.read(len(before))==before,title+'劇本剛被其他程式修改')
        f.seek(START[index])
        if f.write(after)!=len(after):raise OSError(title+'部署寫入不完整')
        f.flush()
        os.fsync(f.fileno())
        f.seek(START[index])
        if f.read(len(after))!=after:raise OSError(title+'部署寫入驗證失敗')
        return
    pos=START[index]+200
    check(before[:200]==after[:200] and before[4808:]==after[4808:] and
          len(before)==len(after)==INDEX[index][0],'劇本範圍錯誤')
    f.seek(pos)
    check(f.read(4608)==before[200:4808],'部署剛被其他程式修改')
    f.seek(pos)
    if f.write(after[200:4808])!=4608:raise OSError('部署寫入不完整')
    f.flush()
    os.fsync(f.fileno())
    f.seek(START[index])
    if f.read(len(after))!=after:raise OSError('部署寫入驗證失敗')
def sync(restore=False,archive=None,plans=None,bodies=None,*,campaign_events=False):
    archive=LIVE if archive is None else Path(archive)
    changes=[]
    unchanged=[]
    for index in range(200,245):
        saved=DIR/f'{index}.json'
        if not journal(index).exists() and (restore or (index not in plans if plans is not None else not saved.exists())):continue
        plan=None if restore else plans.get(index) if plans is not None else Plan(index)
        if plan and bodies:plan.models=plan.model_overflow(bodies)
        desired=original(index) if restore else plan.render(campaign_events=campaign_events)
        with archive.open('rb') as f:
            f.seek(START[index])
            current=f.read(INDEX[index][0])
        verify_current(index,current)
        if plan and (plan.bindings or plan.models or plan.wall or plan.counts or plan.packed):
            doc=dict(plan.doc)
            if not plan.legacy_layout:doc['_compact']=True
            if plan.split_player and plan.player:doc['_player_squads']=True
            if bodies:doc.update(_bodies=bodies,_share=True)
            if plan.wall:doc['_wall']=True
            atomic(snapshot(index),json.dumps(doc).encode('utf8'))
        else:snapshot(index).unlink(missing_ok=True)
        if current==desired==original(index):
            # A count-only edit or a detached last member can leave the
            # rows identical. Retain the runtime snapshot until game exit.
            if plan and (plan.bindings or plan.counts):
                if not journal(index).exists() or journal(index).read_bytes()!=desired:
                    atomic(journal(index),desired)
                    unchanged.append(index)
            else:journal(index).unlink(missing_ok=True)
        if current!=desired:changes.append((index,current,desired))
    if not changes:return unchanged
    # Open once and validate every affected record before the first write.
    with archive.open('r+b') as f:
        for index,current,_ in changes:
            f.seek(START[index])
            check(f.read(len(current))==current,'部署已變動，請再試一次')
        done=[]
        try:
            for index,current,desired in changes:
                if desired!=original(index) or snapshot(index).exists():atomic(journal(index),desired)
                done.append((index,current,desired))
                write_rows(f,index,current,desired)
        except Exception:
            for index,old,new in reversed(done):
                f.seek(START[index])
                now=f.read(len(old))
                if now!=old:write_rows(f,index,now,old)
                if old!=original(index):atomic(journal(index),old)
            raise
    for index,_,desired in changes:
        if desired==original(index) and not snapshot(index).exists():journal(index).unlink(missing_ok=True)
    return sorted(unchanged+[i for i,_,_ in changes])
