"""Player targeting options. Do not change damage, native attack locks or orders."""
import ctypes as ct
from math import hypot
from struct import unpack_from
from battledata import Region,query,Z,pack
from orders import writebytes
from combat import ptr
from balance import SUPPORT_HEIGHT,is_officer,soldier_count
from charge_guard import CONTACTS,WINDUP,valid,word
from vision import clear_path,gate_limit

ALLY_RADIUS=2500  # 2.5 map squares
REPLY_FRAMES=180  # three battle seconds

def supported(grid,gates,position,groups,unavailable):
    """A reachable ally must be present. Ignore dormant units, crews and convoys."""
    x,y,z=position
    if (gates is None or not grid or not 0<x<96000 or not 0<z<96000
            or not -20000<y<40000):return False
    start=x/1000,z/1000
    for q in groups.values():
        if (q.team or q.owner<2 or q.owner in unavailable or not q.count
                or q.kind in (21,22,23,24) or q.count==1 and q.leader and not q.hp
                or abs(q.y-y)>SUPPORT_HEIGHT or abs(q.x-x)>ALLY_RADIUS or abs(q.z-z)>ALLY_RADIUS
                or not (is_officer(q) or soldier_count(q))):continue
        distance=hypot(q.x-x,q.z-z)
        if distance>ALLY_RADIUS:continue
        end=q.x/1000,q.z/1000
        if gate_limit(grid,gates,start,end)==1. and clear_path(grid,*start,*end,distance/1000):
            return True
    return False

def player_contacts(field,rows):
    """Read the player's two per-swing contact masks. A miss grants no retaliation."""
    read=field.g.read
    actor=field.a-0x5e0
    body=read(actor,0x150)
    if (not body or len(body)!=0x150 or word(body,0)!=0x71fa64 or not body[8]&1
            or word(body,0x38)&0xffff or body[0xe8]&0x20 or word(body,0x14c)!=0x7b5898+0x7c):
        return
    motion,swing=word(body,0x58),word(body,0x34)
    if not (320<=motion<512 and motion!=WINDUP and valid(swing)):return
    record=read(swing,0x74)
    if (not record or len(record)!=0x74 or word(record,0x70)!=actor
            or read(actor+0x34,4)!=body[0x34:0x38]):return
    mask=0
    for off in CONTACTS:
        mask|=int.from_bytes(record[off:off+19],'little')
    hit=0
    for slot,q,_,_,_ in rows:
        if q.team==1 and slot and mask&(1<<slot):
            hit|=1<<slot
    return (swing,motion,body[4:8]),hit

class Observer:
    def __init__(self,field,target="ignore"):
        self.target=target
        self.field=field
        self.g=field.g
        self.base=field.ai-0x2d00
        self.owned=False
        self.binding=None
        self.active=False
        self.frame=-1
        self.reply_until=0
        self.contact=None
        self.prefer_allies=False

    def sample(self,frame,sg,groups,rows,gates,unavailable):
        # SM5 has one search flag for the player's formation. During retaliation
        # all nearby enemies can choose the player. No enemy is forced to do so.
        if frame<self.frame:
            self.reply_until=0
            self.contact=None
        self.frame=frame
        self.prefer_allies=False
        pair=self.proxy()
        if pair is None:return
        owner,slot=pair
        group=0x5020+616*slot
        side=word(sg,0x2b8+248*owner+40)
        if ((side and not (self.field.scene.index==200 and side==2))
                or sg[group+80]&7 or not word(sg,group+16)&1):
            self.contact=None
            return
        contact=player_contacts(self.field,rows)
        if contact:
            key,hit=contact
            previous=self.contact[1] if self.contact and self.contact[0]==key else 0
            if hit&~previous:self.reply_until=frame+REPLY_FRAMES
        self.contact=contact
        if frame>=self.reply_until:
            self.prefer_allies=supported(self.field.scene.grid,gates,unpack_from('<3f',sg,group),
                                         groups,unavailable|{owner})

    def proxy(self):
        data=self.g.read(0x7b5898+0x98,8)
        if not data or len(data)!=8:return
        owner,slot=unpack_from('<II',data)
        if owner<36 and owner!=1 and slot<300:return owner,slot

    def valid(self,expected=None):
        f=self.field
        g=self.g
        p=f.p
        if not f.good() or ptr(g,0x75d498)!=self.base or ptr(g,0x75d494)!=0x7b5898:return False
        pair=self.proxy()
        if pair is None or expected is not None and pair!=expected:return False
        owner,slot=pair
        # A selected native officer may replace a scripted formation. The
        # human body remains actor zero. Require every back-reference.
        b=self.base+144*owner
        ai=f.ai+176*slot
        unit=p+0x2b8+248*owner
        group=p+0x5020+616*slot
        if g.read(unit+32,4)!=pack(owner) or g.read(unit+48,4)!=pack(465):return False
        if g.read(group+24,8)!=pack(slot,0) or g.read(group+48,8)!=pack(465,0):return False
        if g.read(group+68,4)!=pack(owner) or g.read(p+0x32200+20,12)!=pack(slot,0,465):return False
        if ptr(g,b+88)!=owner or g.read(ai+120,8)!=pack(slot,b):return False
        if g.read(self.base+0xfb40+56,8)!=pack(0,ai):return False
        if g.read(f.a,4)!=pack(0x71f774) or not ptr(g,b+120)&1:return False
        region=Region()
        return bool(query(g.h,b+122,ct.byref(region),ct.sizeof(region)) and region.state==0x1000
                    and region.type==0x20000 and region.protect==4)

    def update(self,restore=False):
        if not restore:
            restore=(self.target=='normal' or
                     self.target=='allies' and (not self.prefer_allies or self.frame!=self.field.last))
        if restore and not self.owned:
            self.active=False
            return False
        pair=self.proxy()
        if pair is None or self.owned and self.binding!=pair:
            self.active=False
            return False
        addr=self.base+144*pair[0]+122
        value=self.g.read(addr,1)
        if not value:
            self.active=False
            return False
        # Bit 17 excludes a formation from searches by officers, groups and actors.
        if bool(value[0]&2)!=restore:
            if not restore:self.active=self.valid(pair)
            if restore:self.active=self.owned=False
            return False
        self.active=False
        if not self.valid(pair) or self.g.read(addr,1)!=value:return False
        n=Z()
        result=writebytes(self.g.h,addr,bytes([value[0]^2]),1,ct.byref(n))
        if not result or n.value!=1:return False
        self.binding=pair if not restore else None
        self.owned=not restore
        self.active=self.owned and self.g.read(addr,1)==bytes([value[0]|2])
        if self.owned and not self.active:return False
        return True
