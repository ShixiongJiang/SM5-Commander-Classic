"""Player targeting options. Do not change damage, native attack locks or orders."""
import actor_layout as slots_tc
import ctypes as ct
from typing import NamedTuple
from struct import unpack_from
from battledata import Region,query,Z,pack
from orders import writebytes
from combat import ptr

class PlayerTarget(NamedTuple):
    pair:tuple
    stamp:bytes
    position:tuple

class Observer:
    def __init__(self,field,target="ignore"):
        self.target=target
        self.field=field
        self.g=field.g
        self.base=field.ai-0x2d00
        self.owned=False
        self.binding=None
        self.active=False

    def npc_target(self):
        """Read P1 as an opponent only. Never insert slot zero in the NPC ledger."""
        if self.target!='npc':return
        return self.combat_target()

    def combat_target(self):
        """Validate an existing native lock in either playable targeting mode."""
        if self.target not in ('npc','normal'):return
        f=self.field
        pair=self.proxy()
        if pair is None:return
        owner,slot=pair
        # P1's physical body is separate from the NPC pool. The native
        # decision record at slot zero exists solely as a target handle.
        body=self.g.read(f.a-slots_tc.GAP,0x150)
        if (not body or len(body)!=0x150 or body[:4]!=pack(0x71fa64)
                or not body[8]&1 or body[0x38:0x3a]!=bytes(2) or body[0xe8]&0x20
                or body[0x14c:0x150]!=pack(0x7b5898+0x7c)):return
        maximum,hp=unpack_from('<ff',body,0x100)
        x,y,z=unpack_from('<3f',body,20)
        if not (0<hp<=maximum<=20000 and 0<x<96000 and 0<z<96000 and -20000<y<40000):return
        unit=f.p+0x2b8+248*owner
        team=self.g.read(unit+40,4)
        if team!=pack(0):return  # A neutral story proxy is not an enemy.
        flags=self.g.read(unit+68,1)
        state=self.g.read(self.base+144*owner+122,1)
        if not flags or flags[0]&15 or not state or state[0]&2:return
        group=f.p+0x5020+616*slot
        active=self.g.read(group+16,4)
        status=self.g.read(group+80,1)
        if not active or not active[0]&1 or not status or status[0]&7:return
        if not self.valid(pair):return
        return PlayerTarget(pair,body[4:8]+body[12:16],(x,y,z))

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
        if g.read(group+68,4)!=pack(owner) or g.read(p+slots_tc.META+20,12)!=pack(slot,0,465):return False
        if ptr(g,b+88)!=owner or g.read(ai+120,8)!=pack(slot,b):return False
        if g.read(self.base+slots_tc.AI+56,8)!=pack(0,ai):return False
        if g.read(f.a,4)!=pack(0x71f774) or not ptr(g,b+120)&1:return False
        region=Region()
        return bool(query(g.h,b+122,ct.byref(region),ct.sizeof(region)) and region.state==0x1000
                    and region.type==0x20000 and region.protect==4)

    def update(self,restore=False):
        # Only the explicit ignore mode may set the global search flag.
        if self.target!='ignore':restore=True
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
