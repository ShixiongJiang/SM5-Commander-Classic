"""On-foot traversal and attack immunity for the local SM5 Commander player."""
import struct,time,ctypes as ct,traceback
from battledata import Game,HERE,k,w,P,Z,user,function,foreground,iswindow,sha
from combat import battle,ptr
from orders import log,LEGACY,writebytes
from observer import Observer
from charge_player import _Exact
import player_options
from player_guard import PlayerGuard

# The human has a separate table before the 150 regular actor slots.
# The run, airborne steering and jump launch values form a single triple.
SPEED=struct.Struct('<3f')
PLAYER=0x7b5898
ENABLE_KEY=0x77  # F8
RUN_FACTOR=3.5
AIR_FACTOR=2.6
JUMP=70.0

def target(base):
    run,air,jump=SPEED.unpack(base)
    if not (6<=run<=23 and 4<=air<=17 and 7<=jump<=24):return None
    return SPEED.pack(min(52.,run*RUN_FACTOR),min(27.,air*AIR_FACTOR),JUMP)

class Player:
    def __init__(self,g,link):
        self.g=g
        self.p,self.a=link
        self.scene=g.scene
        self.ai=self.p-0x34fa0+0x2d00
        self.observer=Observer(self)
        # Check the formation proxy as strictly as the Musou guard does.
        # An empty read cannot stand in for officer 0, team 0 or slot 0.
        if hasattr(g,'h') and not isinstance(g,_Exact):self.observer.g=_Exact(g)
        self.actor=self.a-0x5e0
        self.owner=None
        self.report=None
    def good(self):
        g=self.g
        return (ptr(g,0x75d490)==self.p and ptr(g,0x75d51c)==self.a-0x14a0 and
                g.read(self.p+0xc7320,92)==self.scene.raw[:92] and ptr(g,PLAYER+0x1f0)==1)
    def identity(self):
        try:return self._identity()
        except (OSError,struct.error):return None
    def _identity(self):
        g=self.observer.g
        a=self.actor
        if not self.observer.valid() or ptr(g,self.a-0x14a0+0x94)!=a:return None
        who=ptr(g,PLAYER+0x8c)
        if not 0<=who<41 or ptr(g,0x76bc88+465*72)!=who:return None
        # Only the low byte holds the motion key. For example, Zhao Yun
        # can carry 0xa4a4000a in the second battle of a session. Retain
        # the entire packed value in the owner stamp for stale-actor checks.
        key=ptr(g,0x76bc88+465*72+16)
        if ptr(g,a)!=0x71fa64 or ptr(g,a+0x14c)!=PLAYER+0x7c:return None
        if g.read(a+0x38,2)!=b'\0\0':return None
        ident=g.read(a+4,12)
        if len(ident)!=12 or not any(ident[:4]) or not ident[4]&1:return None
        motion=ident[8]
        if motion!=who and not (41<=key<256 and motion==key):return None
        return ident[:4]+ident[8:]
    def unchanged(self):
        # Read-only shortcut between full polls. Never authorizes an edit.
        try:
            if not self.owner or not self.good():return False
        except (OSError,struct.error):return False
        raw=self.g.read(self.actor+4,12)
        return (raw is not None and len(raw)==12 and raw[:4]+raw[8:]==self.owner[0] and
                self.g.read(self.actor+312,12)==self.owner[2])
    def update(self,enabled):
        identity=self.identity()
        if identity is None:return False
        addr=self.actor+312
        cur=self.g.read(addr,12)
        if cur is None or len(cur)!=12:return False
        if self.owner and (self.owner[0]!=identity or self.owner[2]!=cur):self.owner=None
        if enabled:
            if self.owner:return False
            new=target(cur)
            if not new:return False
        else:
            if not self.owner:return False
            new=self.owner[1]
        if self.identity()!=identity or self.g.read(addr,12)!=cur:return False
        n=Z()
        if not writebytes(self.g.h,addr,new,12,ct.byref(n)) or n.value!=12:return False
        if self.g.read(addr,12)!=new:return False
        self.owner=(identity,cur,new) if enabled else None
        self.report=tuple(round(v,2) for v in SPEED.unpack(new))
        return True

def guard_for(player):
    return None if player_options.load().damage else PlayerGuard(player)

def run():
    singleton=function(k,'CreateMutexW',P,P,w.BOOL,w.LPCWSTR)
    mutex=singleton(None,False,'Local\\SM5CommanderPlayerMobility_v1')
    if not mutex or ct.get_last_error()==183:return
    key_state=function(user,'GetAsyncKeyState',ct.c_short,ct.c_int)
    g=None
    for _ in range(90):
        try:g=Game(True);break
        except RuntimeError:time.sleep(1)
    if not g or sha(g.mod)!=LEGACY:return
    player=guard=None
    enabled=True
    pressed=False
    recheck=0.
    try:
        while iswindow(g.win):
            off=(HERE/'combat.off').is_file()
            down=bool(key_state(ENABLE_KEY)&0x8000) and foreground()==g.win
            # Keep F8 and movement sampling at 40 ms. Do not walk the whole
            # game allocation on every idle poll of an unchanged speed triple.
            now=time.monotonic()
            if (player and not off and now<recheck and down==pressed and
                    (not enabled or player.unchanged()) and (guard is None or guard.intact())):
                time.sleep(.04)
                continue
            recheck=now+.4
            link=None if off else battle(g)
            if player and (link!=(player.p,player.a) or g.scene is not player.scene):
                if guard is not None:guard.restore()
                player.update(False)
                player=guard=None
            if link:
                if not player:
                    player=Player(g,link)
                    guard=guard_for(player)
                    reported=False
                    enabled=True
                    pressed=down
                if down and not pressed:enabled=not enabled
                pressed=down
                if player.update(enabled):
                    log('Player movement '+('fast' if enabled else 'normal')+' '+str(player.report))
                if guard is not None and guard.update() and not reported:
                    log('Player attack protection active in '+str(g.scene.index))
                    reported=True
            time.sleep(.04 if player else .4)
    finally:
        if player and iswindow(g.win):
            if guard is not None:guard.restore()
            player.update(False)
        g.release()

if __name__=='__main__':
    try:run()
    except Exception:log(traceback.format_exc())
