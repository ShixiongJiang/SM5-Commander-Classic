"""Prepared fire uses SM5's own fort scenery. Never start a second damage timer.

The stock fort ignition turns on the central building, the two lists of
gate/defence objects and the matching type-10 scenery. Track only 0 -> 1
transitions made here, independent of the combat record's ignition fields.
"""
from struct import Struct
from vision import FORTS_OFFSET,FORT_SIZE

U=Struct('<I')
PAIR=Struct('<II')
TABLE=Struct('<18I')
STRIDE=640
TAG=228
LIGHT=364
OFF,ON=U.pack(0),U.pack(1)

def number(read,a):
    data=read(a,4)
    return U.unpack(data)[0] if data and len(data)==4 else 0

def valid(p,size=4):
    return 0x1000000<=p<0x80000000-size and not p%4

def layout(read):
    buildings=number(read,0x75d4fc)
    objects=number(read,0x75d4c8)
    if not valid(buildings,12) or not valid(objects,0x27f8c):return None
    table=number(read,buildings+8)
    count=number(read,objects+0x27f88)
    pool=number(read,objects+0x164e8)
    if (not 0<count<=16384 or not valid(table,20*TABLE.size)
            or not valid(pool,count*STRIDE)):return None
    return table,pool,count

def targets(read,layout,site):
    table,pool,count=layout
    data=read(table+TABLE.size*site,TABLE.size)
    if not data or len(data)!=TABLE.size:return
    r=TABLE.unpack(data)
    if not data[44] or r[1]>4 or r[6]>4:return
    objects={}
    main=([(r[0],(5,))] if r[0] else [])
    main.extend((p,range(1,5)) for p in r[2:2+r[1]])
    main.extend((p,range(6,10)) for p in r[7:7+r[6]])
    for p,kinds in main:
        if not pool<=p<pool+count*STRIDE or (p-pool)%STRIDE:return
        tag=read(p+TAG,8)
        if not tag or len(tag)!=8:return
        owner,kind=PAIR.unpack(tag)
        if site!=owner or kind not in kinds:return
        objects[p]=kind
    # Scan only on a new ignition, never once per combat tick.
    block=read(pool,count*STRIDE)
    if not block or len(block)!=count*STRIDE:return
    for off in range(0,len(block),STRIDE):
        if PAIR.unpack_from(block,off+TAG)==(site,10):
            objects[pool+off]=10
    return objects

def native(field,site):
    # Never take ownership from an existing fire or clear a later engine fire.
    if site not in field.scene.forts or not 0<=site<20:return None
    addr=field.p+FORTS_OFFSET+site*FORT_SIZE
    row=field.g.read(addr+192,304)
    if not row or len(row)!=304:return None
    if U.unpack_from(row)[0]!=site or field.scene.cells.get(U.unpack_from(row,8)[0])!=site:
        return None
    team=U.unpack_from(row,288)[0]
    left=U.unpack_from(row,296)[0]
    return team<3 or left>0

class FortFlames:
    def __init__(self):
        self.active={}
        self.pending=None
        self.report={}

    def address(self,field,p,old,new):
        if not self.pending or self.pending[:3]!=(p,old,new) or (old,new) not in ((ON,OFF),(OFF,ON)):
            raise ValueError('unverified fort scenery change')
        _,_,_,site,kind,identity=self.pending
        read=field.g.read
        _,pool,count=identity
        if (not pool<=p<pool+count*STRIDE or (p-pool)%STRIDE or not 1<=kind<=10
                or not field.good() or layout(read)!=identity or native(field,site) is not False
                or read(p+TAG,8)!=PAIR.pack(site,kind)):return None
        return p+LIGHT

    def toggle(self,field,p,site,kind,identity,on):
        before,after=(OFF,ON) if on else (ON,OFF)
        self.pending=(p,before,after,site,kind,identity)
        try:return field.write('fort_flame',p,before,after)
        finally:self.pending=None

    def step(self,field,effects):
        wanted={r['site'] for r in effects.values()
                if r['kind']=='火計準備' and r.get('site') is not None}
        if not self.active and not wanted:return
        read=field.g.read
        for site in self.active.keys()-wanted:
            identity,owned=self.active.pop(site)
            self.report.pop(site,None)
            if not owned or native(field,site) is not False or layout(read)!=identity:continue
            for p,kind in owned.items():
                self.toggle(field,p,site,kind,identity,False)
        for site in wanted-self.active.keys():
            identity=layout(read)
            owned={}
            self.active[site]=identity,owned
            self.report[site]=0
            if not identity or native(field,site) is not False:continue
            objects=targets(read,identity,site)
            if not objects:continue
            for p,kind in objects.items():
                if self.toggle(field,p,site,kind,identity,True):owned[p]=kind
            self.report[site]=len(owned)
