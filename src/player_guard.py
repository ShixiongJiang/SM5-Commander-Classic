"""Single-player SM5 attack protection for the actual human actor only.

The motion flags in the stock bank may also be used by a second officer.
Give the player a private data view of those flags. All animation assets,
attack definitions and timings remain the original ones. No code changes.
"""
import actor_layout as slots_tc
import ctypes as ct
from struct import Struct
from battledata import P,Z,k,w,function
from charge_guard import BLOCK,HEADER,WORD,valid
from independent import writable
from orders import writebytes

COUNT=512
STRIDE=64
MOTIONS=COUNT*STRIDE
LIFE=Struct('<ff')
CURRENT=Struct('<f')
GUARD=2

def source(g,desc):
    if not valid(desc):return
    raw=g.read(desc,HEADER.size)
    if not raw or len(raw)!=HEADER.size:return
    vt,count,_,base,active,moves,attacks,_,_=HEADER.unpack(raw)
    # In later battles the upper three bytes next to the loaded byte
    # can be left over from a previous use of the resource slot.
    if (vt!=0x71ffbc or count!=COUNT or active&255!=1 or not valid(base)
            or moves!=base+0x1820 or attacks!=moves+0x8020 or not valid(attacks)):return
    return raw,moves

def private_data(g,size,preferred=None):
    # Like the private officer name storage, these are non-executable
    # game data. The engine can retain references across a screen change.
    reserve=function(k,'VirtualAllocEx',P,P,P,Z,w.DWORD,w.DWORD)
    return reserve(g.h,preferred,size,0x3000,4)

def put(g,at,data):
    done=Z()
    return bool(writable(g,at,len(data)) and
                writebytes(g.h,at,data,len(data),ct.byref(done)) and
                done.value==len(data) and g.read(at,len(data))==data)

def shielded(raw,bank,at):
    # Preserve the native header, except for the pointer to the local
    # motion records. Only set the same contact flag used by 無雙.
    view=bytearray(raw.ljust(STRIDE,b'\0')+bank)
    WORD.pack_into(view,20,at+STRIDE)
    for start in range(STRIDE,len(view),STRIDE):
        view[start+2]|=BLOCK
    return bytes(view)

class PlayerGuard:
    def __init__(self,player):
        self.player=player
        self.g=player.g
        self.actor=player.actor
        self.flag=player.p+slots_tc.META+40
        self.owner=None
        self.saved=None
        self.owned_flag=False
        self.life=None
        self.buffers={}
        self.recovered=0

    def read_life(self):
        data=self.g.read(self.actor+0x100,8)
        if not data or len(data)!=8:return
        maximum,hp=LIFE.unpack(data)
        if 0<hp<=maximum<=20000:return maximum,hp

    def live(self):
        return (self.owner and self.player.identity()==self.owner
                and self.read_life() is not None)

    def intact(self):
        # A read-only shortcut. A write always has to recheck the actor.
        if not self.saved or not self.life:return False
        data=self.g.read(self.actor+0x100,0x60)
        flag=self.g.read(self.flag,1)
        return bool(data and len(data)==0x60 and LIFE.unpack_from(data)==self.life
                    and data[-4:]==self.saved[2] and flag and flag[0]&GUARD)

    def install(self):
        g=self.g
        loc=self.actor+0x15c
        old=g.read(loc,4)
        if not old or len(old)!=4:return False
        if self.saved and old==self.saved[2]:return True
        info=source(g,WORD.unpack(old)[0])
        if not info:return False
        header,moves=info
        bank=g.read(moves,MOTIONS)
        if not bank or len(bank)!=MOTIONS:return False
        if not self.live() or g.read(loc,4)!=old:return False
        key=(old,header)
        if key not in self.buffers:
            if len(self.buffers)>=16:return False
            at=private_data(g,STRIDE+MOTIONS)
            if not at or not valid(at) or at%4096:return False
            self.buffers[key]=at
        at=self.buffers[key]
        data=shielded(header,bank,at)
        contents=g.read(at,len(data))
        if contents!=data:
            if contents!=bytes(len(data)) or not put(g,at,data):return False
        # Publish only a complete, verified data table. Recheck both the
        # character identity and the engine-owned source immediately before.
        if (not self.live() or g.read(WORD.unpack(old)[0],len(header))!=header
                or g.read(loc,4)!=old):return False
        new=WORD.pack(at)
        if not put(g,loc,new):return False
        self.saved=(old,header,new)
        return True

    def set_floor(self,restore=False):
        # SM5's native nonlethal flag belongs to the player proxy at
        # index zero. It covers impacts outside the melee contact pass.
        if restore and not self.owned_flag:return
        old=self.g.read(self.flag,1)
        if not old or len(old)!=1 or bool(old[0]&GUARD)!=restore:return
        if not self.live() or self.g.read(self.flag,1)!=old:return
        if put(self.g,self.flag,bytes([old[0]^GUARD])):self.owned_flag=not restore

    def update(self):
        owner=self.player.identity()
        if owner is None:return False
        life=self.read_life()
        if not life:return False
        if owner!=self.owner:
            self.owner=owner
            self.life=None
            self.owned_flag=False
        self.set_floor()
        on=self.install()
        # Backstop for projectile, fire, and other HP loss outside native
        # contact checks. Preserve prior injuries and accept genuine healing.
        # Never alter max HP, restore a dead actor or transfer HP to a new one.
        maximum,hp=life
        if self.life and maximum==self.life[0] and hp<self.life[1]:
            if self.live() and self.read_life()==life:
                if put(self.g,self.actor+0x104,CURRENT.pack(self.life[1])):
                    self.recovered+=1
        else:self.life=life
        return on

    def restore(self):
        if not self.live():return
        if self.saved:
            old,header,mine=self.saved
            loc=self.actor+0x15c
            if (self.g.read(WORD.unpack(old)[0],len(header))==header and
                    self.live() and self.g.read(loc,4)==mine and put(self.g,loc,old)):
                self.saved=None
        self.set_floor(restore=True)
