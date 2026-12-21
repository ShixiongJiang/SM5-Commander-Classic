"""Keep the local first player's formation out of SM5 target acquisition.
One transient targeting bit only, on matching single-player campaign maps.
"""
import ctypes as ct
from battledata import Region,query,Z,pack
from orders import writebytes
from combat import ptr

class Observer:
    def __init__(self,field):
        self.field=field
        self.g=field.g
        self.base=field.ai-0x2d00
        self.owned=False
        self.active=False

    def valid(self):
        f=self.field
        g=self.g
        p=f.p
        b=self.base
        if not f.good() or ptr(g,0x75d498)!=b or ptr(g,0x75d494)!=0x7b5898:return False
        if g.read(0x7b5898+0x98,8)!=pack(0,0):return False
        if g.read(p+0x2b8+32,4)!=pack(0) or g.read(p+0x2b8+48,4)!=pack(465):return False
        if g.read(p+0x5020+24,8)!=pack(0,0) or g.read(p+0x5020+48,8)!=pack(465,0):return False
        if g.read(p+0x5020+68,4)!=pack(0) or g.read(p+0x32200+20,12)!=pack(0,0,465):return False
        if ptr(g,b+88)!=0 or g.read(f.ai+120,8)!=pack(0,b):return False
        if g.read(b+0xfb40+56,8)!=pack(0,f.ai):return False
        if g.read(f.a,4)!=pack(0x71f774) or not ptr(g,b+120)&1:return False
        region=Region()
        return bool(query(g.h,b+122,ct.byref(region),ct.sizeof(region)) and region.state==0x1000
                    and region.type==0x20000 and region.protect==4)

    def update(self,restore=False):
        if restore and not self.owned:return False
        addr=self.base+122
        value=self.g.read(addr,1)
        if not value:
            self.active=False
            return False
        # Bit 17 excludes a formation from searches by officers, groups and actors.
        if bool(value[0]&2)!=restore:
            if not restore:self.active=self.valid()
            if restore:self.active=self.owned=False
            return False
        self.active=False
        if not self.valid() or self.g.read(addr,1)!=value:return False
        n=Z()
        result=writebytes(self.g.h,addr,bytes([value[0]^2]),1,ct.byref(n))
        if not result or n.value!=1:return False
        self.owned=not restore
        self.active=self.owned and self.g.read(addr,1)==bytes([value[0]|2])
        if self.owned and not self.active:return False
        return True
