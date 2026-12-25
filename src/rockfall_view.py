"""Display prepared and remote 落石 with the installed TC game's own emitter.

The menu installs one consumer on the game's projectile update thread.
The producer supplies a location, never a skill request or an active actor.
Only the tagged environmental effects skip character collision. The combat
system already applies their damage and 止步. See tests/native_rock.asm.
"""
import actor_layout as slots_tc
from hashlib import sha256
from math import isfinite
from struct import pack, pack_into

from charge_guard import valid
from more_models import replace_idle_routine
from musou_damage import menu
from player_guard import private_data, put
from skills import SPECIAL, TECHNIQUES
from strategy_traps import rock_position

START, STOP = 0x4fb1a4, 0x4fb250
STOCK = 'b47467c90d147a4d572db2f40e3543e2321ce200cfaa915ad5ff6f5ad4138c70'
HELPERS = ((0x4f6750,0x4f6915),(0x4e7c20,0x4e7ca6),(0x4fb250,0x4fb49f),
         (0x4fc390,0x4fc626),(0x4fbf80,0x4fc381),(0x4e3cc0,0x4e3cfa),
         (0x4fa890,0x4faecd),(0x4f6390,0x4f63bb),(0x4fb4a0,0x4fb6b6),
         (0x4fd530,0x4fd8a9),(0x71f964,0x71f968),(0x4e93e1,0x4e93fb))
SIGNATURE = '7bac77658cb5255ef71a389274e1d83ef623d6ccd32f7942ce05faf17c75d0bb'
if slots_tc.EXPANDED:
    SIGNATURE = '80b131f236a14792852514ee9c279bd58dc9afd3af76514fd79754c2a4a83302'
ROCK_TABLE = 'dc9b087b1b673933345b35036c4fd13330387050bf8f110d7c8b86ad84db9caf'
CODE = bytes.fromhex(
    'e817280000eb1d61c9c20c005589e583e4f8608b5d088db3883e00006a0a5f803e00'
    '75dc83c6304f75f5b900003412395924751889cfbee0bb7500ff368d412850e866b5'
    'ffff8f06836724008dbbf43c00008b3785f674af56e88ef6ffff84c0740b6a005653'
    'e891020000ebe58b4670f64040107530f6404101750b5653e8590d000084c075cb80'
    '7e74f5720866817e77bf967411ff7510ff750c5653e8da05000084c075ac83c704eba7cc')
# Expanded mode has valid actor 194 (same low owner byte as 450).
# Match both owner bytes and the zero byte at +0x7A initialized by SM5.
# Assembled from tests/native_rock_expanded.asm; same 172-byte footprint.
EXPANDED_CODE = bytes.fromhex(
    'e817280000eb1d61c9c20c005589e583e4f8608b5d088db3883e00006a0a5f803e00'
    '75dc83c6304f75f5b900003412395924751889cfbee0bb7500ff368d412850e866b5'
    'ffff8f06836724008dbbf43c00008b3785f674af56e88ef6ffff84c0740b6a005653'
    'e891020000ebe58b4670f64040107531f6404101750b5653e8590d000084c075cb80'
    '7e74f57209817e77bfc201007411ff7510ff750c5653e8d905000084c075ab83c704'
    'eba6')
if slots_tc.EXPANDED:
    CODE = EXPANDED_CODE
PLACEHOLDER = pack('<I',0x12340000)
SIZE, READY, PERIOD = 104, 36, 15


def supported(g):
    return sha256(b''.join(g.read(a,b-a) or b'' for a,b in HELPERS)).hexdigest()==SIGNATURE


def pointer(g,addr):
    raw=g.read(addr,4)
    return int.from_bytes(raw,'little') if raw and len(raw)==4 else 0


def request(point, role, batch):
    x,y,z=point
    if not (all(map(isfinite,point)) and 0<x<96000 and 0<z<96000 and -20000<y<40000):
        return
    tree=TECHNIQUES.get(role)
    nodes=tree.nodes if tree else ()
    # Stock 巨岩 and 轉岩 ranks. These affect the emitter alone.
    variant=2 if 55 in nodes else int(54 in nodes)
    radius=1500 if 57 in nodes else 1000 if 56 in nodes else 500
    buf=bytearray(SIZE)
    pack_into('<fHHBB',buf,20,radius,1,slots_tc.EMPTY,0x80|variant,batch%256)
    # Native emitter reads the position, environment ID and status query.
    # No actor is moved, attached or given an action.
    pack_into('<I',buf,40,0x71f8a4)
    pack_into('<4f',buf,60,x,y,z,1)
    pack_into('<HBB',buf,96,slots_tc.EMPTY,1,0xbf)
    return bytes(buf)


def sources(field,frame,ab):
    for i,row in field.traps.effects.report.items():
        if row.get('skill')=='落石' and row['started']<=frame<row['end'] and row.get('rock_at'):
            yield ('trap',i,row['started']),row['role'],row['rock_at']
    # Visible normal casts already have native permission. A remote cast
    # never gets permission, even if it later comes into view.
    for slot,row in field.skills.report.items():
        if row.get('skill')!='落石' or row.get('phase')!=SPECIAL or row.get('owner') in (0,1):
            continue
        cast=field.skills.casts.get((row['team'],row['role']))
        if cast and cast.remote and cast.impact and cast.started<=frame<cast.end:
            point=rock_position(ab,cast.impact)
            if point:yield ('remote',slot,cast.started),row['role'],point


class NativeRocks:
    def __init__(self):
        self.mail=None
        self.enabled=None
        self.stock=self.code=None
        self.next_check=0.
        self.idle=self.warning=False
        self.scene=None
        self.last={}

    def poll(self,g,enabled,now):
        if enabled==self.enabled or now<self.next_check:return
        self.next_check=now+.1
        try:
            prior,self.idle=self.idle,menu(g)
            if not prior or not self.idle:return
            current=g.read(START,STOP-START)
            if current and sha256(current).hexdigest()==STOCK:
                self.stock=current
                if not enabled:
                    self.enabled=False
                    return
                if supported(g):
                    self.mail=self.mail or private_data(g,SIZE)
                    if self.mail and not self.mail%4096 and 0<self.mail<0x7fff0000 and put(g,self.mail,bytes(SIZE)):
                        self.code=CODE.replace(PLACEHOLDER,pack('<I',self.mail))
                        if replace_idle_routine(g,START,current,self.code,menu):
                            self.enabled=True
                            self.warning=False
                            return 'Native rockfall visuals ready'
            elif not enabled and self.code and current==self.code and self.stock:
                if replace_idle_routine(g,START,current,self.stock,menu):
                    self.enabled=False
                    self.warning=False
                    return 'Original projectile update restored'
        except (OSError,ValueError,OverflowError):
            self.idle=False
        self.next_check=now+1.
        if not self.warning:
            self.warning=True
            return 'Native rockfall visual unavailable. No alternate overlay will be drawn.'

    def emit(self,field,frame,buf):
        g=field.g
        base=field.a-slots_tc.FIRST
        if not valid(base) or not field.good() or g.read(self.mail+READY,4)!=bytes(4):return False
        pool=pointer(g,base+16)
        defs=pointer(g,base+4)
        # The TC build keeps the resource directory in static game data.
        if not valid(pool) or defs!=0x768688 or not valid(pointer(g,0x75d528)):return False
        table=pointer(g,defs+0xa0)
        if not valid(table) or sha256(g.read(table+245*96,288) or b'').hexdigest()!=ROCK_TABLE:return False
        # Leave ample room in the shared 100-entry pool for normal attacks.
        if g.read(pool+0x3cf4+80*4,4)!=bytes(4) or g.read(START,STOP-START)!=self.code:return False
        if (not put(g,self.mail,buf) or not field.good() or pointer(g,base+16)!=pool
                or not 0<=pointer(g,0x768110)-frame<=6):return False
        # Publish last. The game thread may already have consumed and
        # cleared this word by the time put performs its readback.
        return put(g,self.mail+READY,pack('<I',pool)) or g.read(self.mail+READY,4)==bytes(4)

    def step(self,field,frame,ab):
        if not self.enabled:return
        try:
            scene=(field.p,field.a,field.scene.index)
            if self.scene!=scene or frame<getattr(self,'frame',0):
                self.scene=scene
                self.last.clear()
            self.frame=frame
            active=dict((k,(role,point)) for k,role,point in sources(field,frame,ab))
            self.last={k:f for k,f in self.last.items() if k in active}
            for key in sorted(active,key=lambda k:self.last.get(k,-PERIOD)):
                if frame-self.last.get(key,-PERIOD)<PERIOD:break
                role,point=active[key]
                buf=request(point,role,(frame-key[2])//PERIOD)
                if buf and self.emit(field,frame,buf):
                    self.last[key]=frame
                    break
        except (OSError,ValueError,OverflowError,TypeError,KeyError):
            # A changing scene must never interrupt combat calculations.
            return
