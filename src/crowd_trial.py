"""One fresh, user-launched SM5 TC session. Never attach to a running stage.

No save or executable files are patched. The ticket is consumed before
installation. Failure or exit leaves the following launch on the original
layout. A live stage must never have its manager sizes switched in place.
"""
from struct import unpack, error as StructError
import json
import os
import time

from battledata import HERE, Game, findgame, pack, k, function, w, P, ct
from actor_layout import SESSION_TAG, SESSION_OFFSET
from more_models import kit_idle, parent_room, replace_idle_routine, protect, flush
from player_guard import private_data, put
from crowd_tc import edits
from crowd_tc_draw import PREVIOUS, POOL, COUNT as DRAW_COUNT
import crowd_tc_collision as collision

TICKET = HERE / 'crowd-300.once'
STATE = HERE / 'crowd-trial.json'
BLOCK = 0x20000
BASE = 0x400000
END = 0x6e3976
STAMP = SESSION_TAG
LAYOUT = STAMP.rstrip(b'\0').decode('ascii')
LOCK = SESSION_OFFSET
# These managers must all be absent throughout the installation.
OFFSETS = (0x490,0x498,0x51c,0x528,0x530,0x544,0x5d4,0x5d8)
GRID = 0x3ba00
SUBMANAGER = 0x19e44
# Include the officer query on the first game tick. It reads the same
# 256 cells via the AI submanager instead of the AI allocation itself.
GRID_REFS = (
    (GRID,(0x457d80,0x45eadc,0x45ebe0,0x45fd63,0x475c72,0x47851b,0x59a01e)),
    (GRID+4,(0x475c6b,)),
    (GRID-SUBMANAGER,(0x41ebc1,0x4465d0,0x45f110,0x45f6e0,0x46a681,
                      0x46a7ef,0x46a83e,0x46a850,0x46fa64,0x46fabc,0x46fb48)),
    (300*12+8,(0x474a2c,0x474aed,0x474c59,0x474e19)),
    (GRID-SUBMANAGER+300*12+8,(0x47af2a,)),
)


def status(payload):
    try:
        path = STATE.with_suffix('.%s.tmp'%os.getpid())
        path.write_text(json.dumps(payload,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        path.replace(STATE)
    except OSError:
        pass


def idle(g):
    data=g.read(0x75d490,0x150)
    return (len(data)==0x150 and all(data[x-0x490:x-0x48c]==bytes(4) for x in OFFSETS)
            and g.read(0x75d450,4)==pack(0x776018) and kit_idle(g))


def plan(address, image):
    """Require exact operands throughout. Group small neighboring edits by page."""
    if not 0x1000000 <= address <= 0x7fe00000 or address%0x1000:
        raise ValueError('unsupported TC arena address')
    if len(image)!=END-BASE:raise ValueError('incomplete TC text')
    area=bytearray(2*BLOCK)
    operands={a:pack(value) for value,sites in GRID_REFS for a in sites}
    physics={a:c for a,_,c in collision.edits(address+0x5000)}
    # The field table ends at 300 but an unassigned attacker is 450.
    # Require the expanded comparison and the unsigned skip together.
    credit={0x53b45c:pack(300),0x53b482:b'\x73\x10'}
    ranges=[]
    prev=0
    for pos,before,after in sorted(edits(address,address+BLOCK)):
        if pos in physics and after!=physics.pop(pos):
            raise ValueError('inconsistent collision layout at %06X'%pos)
        if pos in credit and after!=credit.pop(pos):
            raise ValueError('inconsistent defeat accounting at %06X'%pos)
        if pos<prev or not after:raise ValueError('overlapping layout')
        prev=pos+len(after)
        if before is None:
            if not (address<=pos<prev<=address+BLOCK or
                    address+BLOCK<=pos<prev<=address+BLOCK+LOCK):
                raise ValueError('private range mismatch')
            area[pos-address:prev-address]=after
            continue
        if (len(before)!=len(after) or not BASE+4096<=pos<prev<=END
                or pos>>12!=(prev-1)>>12 or image[pos-BASE:prev-BASE]!=before):
            raise ValueError('TC layout mismatch at %06X'%pos)
        if pos in operands and after!=operands.pop(pos):
            raise ValueError('inconsistent spatial grid at %06X'%pos)
        if ranges and pos>>12==ranges[-1][0]>>12 and pos-ranges[-1][1]<=24:
            start,stop,new=ranges.pop()
            ranges.append((start,prev,new+image[stop-BASE:pos-BASE]+after))
        else:
            ranges.append((pos,prev,after))
    if operands:raise ValueError('incomplete spatial grid at %06X'%min(operands))
    if physics:raise ValueError('incomplete collision layout at %06X'%min(physics))
    if credit:raise ValueError('incomplete defeat accounting at %06X'%min(credit))
    area[BLOCK+LOCK:]=STAMP
    # Include the original menu-to-stage failure in startup validation.
    # A stale renderer component must never run with the new session tag.
    site=0x504c39
    row=next((item for item in ranges if item[0]<=site and site+5<=item[1]),None)
    if row is None:raise ValueError('missing renderer reset')
    off=site-row[0]
    head=row[2][off:off+5]
    entry=site+5+int.from_bytes(head[1:],'little',signed=True)-address
    expected=b'\x8d\xb7'+pack(POOL)+b'\xbd'+pack(DRAW_COUNT)
    if (head[0]!=0xe9 or not 0<=entry<=BLOCK-16 or
            area[entry:entry+11]!=expected or area[entry+11]!=0xe9 or
            address+entry+16+int.from_bytes(area[entry+12:entry+16],'little',signed=True)!=site+8):
        raise ValueError('incompatible renderer reset')
    return [(a,image[a-BASE:b-BASE],new) for a,b,new in ranges],bytes(area)


class PartialInstall(RuntimeError):
    pass


def commit(g,ranges,change=replace_idle_routine,ready=idle):
    """A full preflight, read-back and reverse-order restoration on failure."""
    if not ready(g) or any(g.read(a,len(old))!=old for a,old,_ in ranges):
        raise ValueError('TC preflight changed')
    done=[]
    try:
        for at,old,new in ranges:
            done.append((at,old,new))
            if not change(g,at,old,new,ready):
                raise RuntimeError('could not apply TC layout at %06X'%at)
        if not ready(g) or any(g.read(a,len(new))!=new for a,_,new in ranges):
            raise RuntimeError('TC read-back failed')
    except BaseException as exc:
        incomplete=[]
        for a,old,new in reversed(done):
            try:
                current=g.read(a,len(old))
                if current==old:continue
                if (current==new or any(current==new[:i]+old[i:] for i in range(1,len(new)))):
                    change(g,a,current,old,ready)
                if g.read(a,len(old))==old:continue
            except Exception:
                pass
            incomplete.append(a)
        if incomplete:
            raise PartialInstall('請結束遊戲並重新啟動。畫面人物配置未能完整還原。') from exc
        raise


def creation_time(g):
    times=[ct.c_ulonglong() for _ in range(4)]
    gettime=function(k,'GetProcessTimes',w.BOOL,P,P,P,P,P)
    if not gettime(g.h,*(ct.byref(x) for x in times)):
        return 0
    return times[0].value


def prepare(g,created):
    """The only caller is the new-game path of this installation's launcher."""
    if not created or creation_time(g)<created:
        raise ValueError('not a newly launched SM5')
    for i in range(100):
        if idle(g) and parent_room(g):
            time.sleep(.06)
            if idle(g) and parent_room(g):break
        time.sleep(.05)
    else:raise ValueError('no idle menu with sufficient contiguous memory')
    image=g.read(BASE,END-BASE)
    # Check the entire patch set before reserving memory for the session.
    plan(0x29000000,image)
    # Try the checked TC fixture addresses first. Windows can otherwise
    # choose a low address below the actor dispatcher's supported range.
    address=None
    for preferred in (0x29000000,0x6a000000,0x2000000,None):
        address=private_data(g,2*BLOCK,preferred)
        if address:break
    if not address:raise RuntimeError('no private TC workspace')
    ranges,data=plan(address,image)
    if not idle(g) or not put(g,address,data):
        raise RuntimeError('private TC workspace not ready')
    prev=w.DWORD()
    if (not protect(g.h,address,BLOCK,0x20,ct.byref(prev)) or prev.value!=4
            or not flush(g.h,address,BLOCK) or g.read(address,len(data))!=data):
        raise RuntimeError('could not verify TC routines')
    if not parent_room(g):raise RuntimeError('TC arena changed')
    commit(g,ranges)
    return address+BLOCK


def ticket(source=None):
    """Consume once, before any stage or helper process can rely on it."""
    path=TICKET if source is None else source
    try:
        if path.read_text(encoding='ascii').strip()!=LAYOUT:return False
        path.unlink()
        return True
    except (OSError,UnicodeError):return False


def activate(start_ns, report, *, source=None):
    """Set the layout only in worker processes for this verified PID."""
    os.environ.pop('SM5_ACTOR_SESSION',None)
    run=os.environ.get('SM5_COMMAND_RUN','')
    if len(run)!=24 or not ticket(source):return None
    data=dict(mode='preflight',next_launch=150,layout=LAYOUT)
    status(data)
    g=None
    try:
        for i in range(200):
            if findgame():break
            time.sleep(.1)
        else:raise RuntimeError('SM5 window unavailable')
        g=Game(writable=True)
        data['pid']=g.pid
        address=prepare(g,116444736000000000 + start_ns//100 - 200000)
        os.environ['SM5_ACTOR_SESSION']=f'{run}/{g.pid}/{address:x}'
    except PartialInstall as exc:
        status(dict(data,mode='restart required',reason=str(exc)))
        raise
    except Exception as exc:
        status(dict(data,mode='original',reason=str(exc)))
        report('300 character trial skipped. Original 150 active. '+str(exc))
        return None
    finally:
        if g:g.release()
    status(dict(data,mode='armed in menu',capacity=300))
    report('300 character trial installed for this SM5 session only, PID '+str(g.pid)+' '+LAYOUT)
    return g.pid


class Observer:
    """Low-rate diagnostic. Counts are sampled and can lag a frame."""
    def __init__(self,pid,base):
        self.base=base
        self.next=0
        self.stats=dict(mode='armed in menu',pid=pid,capacity=300,next_launch=150,layout=LAYOUT,
                        renew_on_clean_exit=os.environ.get('SM5_CROWD_RENEW')=='1',
                        peak_loaded=0,peak_render_count=0,peak_equipped=0,peak_id=0)
    def sample(self,g,now):
        if now<self.next or g.pid!=self.stats['pid']:return
        self.next=now+1
        try:
            self._sample(g)
        except (ValueError,OSError,IndexError,StructError):
            return

    def _sample(self,g):
        from actor_layout import BEFORE,SIM,QUEUES,BODY,COUNT
        def num(a):
            b=g.read(a,4)
            if len(b)!=4:raise ValueError
            return int.from_bytes(b,'little')
        p=num(0x75d490)
        world=num(0x75d51c)
        if min(p,world)<0x1000000:return
        frame=num(0x768110)
        sim=num(0x75d544)
        ai=num(0x75d498)
        if sim!=p+SIM or ai!=p-BEFORE or num(p+0x35190)!=COUNT:
            if frame<2:return
            status(dict(self.stats,mode='unexpected stage layout'))
            return
        if (num(world+8)!=world+0x90 or
                any(g.read(sim+0x54f60+i*16,8)!=pack(sim+QUEUES+1200*i,COUNT)
                    for i in range(4))):
            if frame<2:return
            status(dict(self.stats,mode='unexpected queues or manager'))
            return
        free=num(p+0x35194)
        render=num(world+12)
        if render<0x1000000 or free>COUNT:return
        counters=unpack('<6I',g.read(render+PREVIOUS[0]-4,24) or bytes(24))
        bodies=g.read(world+0x90+BODY,728*COUNT)
        if len(bodies)!=728*COUNT:return
        ids=[i for i in range(COUNT) if bodies[728*i+58] and
             bodies[728*i+56:728*i+58]==i.to_bytes(2,'little')]
        equipped=sum(any(bodies[i*728+0x264:i*728+0x26c]) for i in ids)
        nodes=g.read(ai+GRID,12*(COUNT+256))
        if len(nodes)!=12*(COUNT+256):return
        links=unpack('<%dI'%(3*(COUNT+256)),nodes)
        linked=sum(a==ai+0x31000+144*i for i,a in enumerate(links[:3*COUNT:3]))
        heads=links[3*COUNT+2::3]
        invalid=sum(1 for a in heads if a and
                    (not ai+GRID<=a<ai+GRID+COUNT*12 or (a-ai-GRID)%12))
        # Sample the two native counters together. Reading the entire tree
        # would cost an extra 588 KiB per sample and catch mid-frame writes.
        count=refs=0
        if frame>=2:
            contact=num(world+0x18)
            if 0x1000000<=contact<0x7fff0000:
                tree=num(contact)
                if 0x1000000<=tree<0x7ff00000:
                    sample=g.read(tree+collision.COUNTERS,4)
                    if len(sample)==4:count,refs=unpack('<HH',sample)
        if num(0x75d490)!=p or num(0x75d51c)!=world or num(0x75d498)!=ai:return
        s=self.stats
        s.update(mode='battle' if frame>=2 else 'initializing battle',frame=frame,loaded=COUNT-free,
                 grid_links=linked,occupied_cells=sum(map(bool,heads)),invalid_cells=invalid,
                 collision_nodes=count,collision_refs=refs,
                 peak_nodes=max(count,s.get('peak_nodes',0)),
                 peak_refs=max(refs,s.get('peak_refs',0)),
                 collision_limit_reached=s.get('collision_limit_reached',False) or
                     count+4>collision.NODE_LIMIT or refs>=collision.REF_LIMIT,
                 render_counters=counters,invalid_swings=num(self.base+8),
                 invalid_projectiles=num(self.base+12),
                 peak_loaded=max(s['peak_loaded'],COUNT-free),
                 peak_equipped=max(s['peak_equipped'],equipped),
                 peak_render_count=max(s['peak_render_count'],counters[1]),
                 peak_id=max(s['peak_id'],max(ids,default=0)))
        status(s)
