"""Read the 45 battle records and their 96 x 96 movement regions from local SM5."""
from mod_paths import ASSETS
from scenario import HERE,ROOT,LIVE,split,unlist,ints,pack,sha,struct
from functools import lru_cache
import json
TITLES='黃巾之亂 虎牢關 下邳 吳郡 官渡 許都 長坂 赤壁 成都 荊州 合淝 定軍山 樊城 夷陵 漢中 石亭 合淝新城 五丈原'.split()
AREAS=[i for i,n in enumerate([1,2,3,2,2,3,2,3,1,3,4,3,4,2,3,3,2,2])for _ in range(n)]
INDEX=list(struct.iter_unpack('<III',(ROOT/'LINKDATA_T.IDX').read_bytes()))
START=[0]
for size,pad,_ in INDEX:START.append(START[-1]+(pad or (size+2047)//2048*2048))
def read_record(i):
    with LIVE.open('rb') as f:
        f.seek(START[i])
        return f.read(INDEX[i][0])
ROLES={int(i):r for i,r in json.loads((ASSETS/'ratings.json').read_text('utf8')).items()}
from custom_generals import PROFILES as CUSTOM,register
register(ROLES)
def name(role):return ROLES.get(role,['部隊'+str(role)])[0]
# A direct deployment uses the soldier model as the first member. These
# exact pairs never occur as leaders of the stock siege and story units.
SQUADS=(('步兵',350,4,20),('盾兵',353,2,20),('弓兵',358,9,19),
        ('投石兵',360,11,5),('弓盾混編',351,3,20),('長槍隊',354,5,20),
        ('步弓混編',350,6,20),('騎兵',357,10,11),
        ('騎步混編',350,7,25),('步弓大隊',351,8,25),
        ('輕盾隊',353,17,8),('輕步隊',350,18,9),
        ('重盾隊',353,19,22),('步兵大隊',350,20,22),
        ('輕弓隊',358,15,5),('弓投混編',358,16,10))
# Never renumber serialized presets. A historical light formation still
# replays with its own fragment width. The next reform uses its regular type.
RETIRED_SQUADS={10:1,11:0,14:2}
FIELD_SQUADS=tuple(k for k in range(len(SQUADS)) if k not in RETIRED_SQUADS)
def regular_squad(k):return RETIRED_SQUADS.get(k,k)
def squad_label(k):return SQUADS[regular_squad(k)][0]

# Keep the four original IDs first so existing deployments retain their
# identities. Claim further slots from the tail of the support pool.
EXTRA=(56,57,58,59,*range(55,39,-1))
def gate_count(sc):
    return sum(side>=0 for side in ints(sc.parts[2])[22:25])
def extension_slots(sc):
    # Each siege gate needs five IDs from the front of the 24-slot queue.
    # Even with no gates keep four spare for native support.
    return EXTRA[:24-5*gate_count(sc)]
DEPUTY_NAMES={345:'均衡副將',346:'武勇副將',347:'猛攻副將',348:'守備副將',349:'堅守副將'}
def squad_type(row):
    if row[12] in DEPUTY_NAMES:return DEPUTY_NAMES[row[12]]
    return next((squad_label(j) for j,(_,m,k,n) in enumerate(SQUADS) if (m,k)==(row[12],row[13])),None)
def unit_name(i,row):
    label=squad_type(row)
    return f'{label} {i}' if label else name(row[12])
def role_key(i,role):
    # Keep identical soldier models distinct for retreat and order tracking.
    return 1000+i if 345<=role<=360 else role
@lru_cache(None)
def terrain(area):
    data=split(read_record(177+area))
    nodes=[(x,y)for _,x,y,*_ in struct.iter_unpack('<7B',data[0])]
    grid=data[2][1::5]
    assert len(grid)==9216 and len(nodes)==128
    sites={i:n for i,(kind,n,_) in enumerate(struct.iter_unpack('<3B',data[3])) if n<128}
    routes=[]
    for ix,(dest,way,ret) in enumerate(struct.iter_unpack('<3B',data[1])):
        if dest>=128 or way!=2 or ret!=0:continue
        a,b=nodes[ix//8],nodes[dest]
        if a!=b and all(0<x<96 and 0<y<96 and 0<grid[y*96+x]<128 for x,y in (a,b)):
            routes.append((a,b))
    return nodes,grid,sites,routes
class Scene:
    def __init__(self,index,raw=None):
        self.index=index
        self.raw=read_record(index) if raw is None else raw
        self.parts=split(self.raw)
        self.rows=list(struct.iter_unpack('<32i',self.parts[1]))
        self.events=unlist(self.parts[5])
        self.s5=ints(self.raw[:92])[11]
        self.offsets=ints(self.parts[5][4:4+len(self.events)*4])
        assert len(self.rows)==36 and self.parts[1]==self.raw[200:4808]
        self.modes=[ints(e[:8])[1] for e in self.events]
        self.area=AREAS[index-200]
        self.title=TITLES[self.area]
        nodes,self.grid,sites,self.routes=terrain(self.area)
        sides=ints(self.parts[2])[2:22]
        labels=self.parts[3].rstrip(b'\0').split(b'\0')
        self.bases={i:b.decode('cp950','replace')for i,b in zip((i for i,v in enumerate(sides)if v>=0),labels) if i in sites}
        self.forts={i:nodes[sites[i]] for i in self.bases}
        self.cells={sites[i]:i for i in self.bases}
        self.roster={i:r for i,r in enumerate(self.rows) if i>=2 and r[1] in (0,1,2)
                     and (r[12] in ROLES or squad_type(r))}
        self.extra={}
        self.wall={}
        self.escorts={}
        self.counts={}
        self.linked={}
        # Only explicitly mapped, otherwise unused generic models may be
        # resolved to an editor officer. Native IDs still guard all writes.
        self.aliases={}
        self.models={}
        self.custom={}
        self.commanders={i for i,r in self.roster.items() if r[5]==4}
        obj=ints(split(self.parts[10])[2])[:30]
        self.objectives={i for tag,i in zip(obj[::5],obj[1::5]) if tag==0 and i in self.roster}
        self.bosses={i for i,r in self.roster.items() if r[1]>0 and (i in self.commanders or i in self.objectives or r[8]==1)}
        self.protected={i for i,r in self.roster.items() if not r[1] and (i in self.commanders or i in self.objectives or r[8]==1 or i==2)}
        self.chiefs={r[1]:i for i,r in reversed(list(self.roster.items())) if i in self.commanders}
        # Some scripts mark their top officer only through deployment order.
        # An added officer in an earlier spare row cannot inherit that role.
        for side,i in {200:{1:17},214:{1:18}}.get(index,{}).items():
            if i in self.roster and self.roster[i][1]==side:self.chiefs.setdefault(side,i)
        for i,r in self.roster.items():self.chiefs.setdefault(r[1],i)
        self.bosses.update(i for side,i in self.chiefs.items() if side>0)
        self.commanders.update(self.chiefs.values())
        self.parents={}
        clans={}
        for i,r in self.roster.items():
            root=self.chiefs.get(r[1])
            if r[2]>=0:
                first=clans.setdefault((r[1],r[2]),i)
                if i!=first:root=first
            if root is not None and i!=root and i not in self.commanders:self.parents[i]=root
    def base_at(self,x,z):
        if not 0<=x<96000 or not 0<=z<96000:return None
        return self.cells.get(self.grid[int(z//1000)*96+int(x//1000)])
@lru_cache(None)
def scenes():
    data={sc.raw[:92]:sc for sc in map(Scene,range(200,245))}
    assert len(data)==45
    from deployment import extend
    for sc in data.values():extend(sc)
    return data
def identify(g,start):
    sc=scenes().get(g.read(start,92))
    if sc is None or g.read(start,200)!=sc.raw[:200] or g.read(start+200,4608)!=sc.parts[1]:return
    if g.read(start+sc.s5,8)!=pack(len(sc.events),start+sc.s5+sc.offsets[0]):return
    return sc
