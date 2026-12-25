"""Keep combat on foot and let AI Guan Yu retry native mounting on the march."""
import actor_layout as slots_tc
from struct import Struct
from balance import is_general

U=Struct('<I')
H=Struct('<H')
LINK=Struct('<II')
POSITION=Struct('<3f')
ACTORS=slots_tc.AI
HORSES=0x14fa0
STRIDE=112
FLAGS=0x64
CALL=0x100
FOLLOW=2
FINISHED=0x20
STEER=0x18
GAVE_UP=0x400
GUAN_YU=11
QUIET=2*60
RETRY=10*60

def end_request(mode,flags):
    # Mode 2 keeps steering until its completion bit is set, even when
    # CALL clears. Leave idle wandering, dismount/escape and player calls
    # to the game. No actor input, link, position or movement timer changes.
    if mode not in (0,1,FOLLOW) or not flags&CALL or flags&~(CALL|STEER|FINISHED|GAVE_UP):
        return None
    if mode==FOLLOW:return FINISHED|(flags&GAVE_UP)
    return flags&~CALL

def retry_request(mode,flags):
    # SM5 checks this bit independently of CALL. It can persist after a
    # dismount or a timed-out rendezvous. Keep the native steering request.
    if mode in (0,1,FOLLOW) and flags&GAVE_UP and not flags&~(GAVE_UP|CALL|STEER|FINISHED):
        return flags&~GAVE_UP

def marching(field,q,npc):
    return (q.role==GUAN_YU and not q.sub and
            field.postures.report.get(q.owner,{}).get('combat') is False and
            q.owner not in field.strategies.active and q.slot not in field.skills.shield and
            U.unpack_from(npc,64)[0] in (8,28) and U.unpack_from(npc,68)[0]==145 and
            U.unpack_from(npc,128)[0] in (1,5,0x201,0x205) and
            not any(npc[32:40]) and not any(npc[72:80]))

def close_enough(npc,horse):
    # Do not make him stop and wait for a horse stranded beyond a cliff.
    if not horse or len(horse)!=12:return False
    x,y,z=POSITION.unpack_from(npc)
    a,b,c=POSITION.unpack(horse)
    return (x-a)**2+(y-b)**2+(z-c)**2<=2000**2

def npc_link(data,slot,group):
    return (data and len(data)==144 and data[139]<100
            and data[56:64]==LINK.pack(slot,group)
            and data[128]&1 and not data[131]&8)

def fighting(field,groups,q,npc):
    if field.postures.report.get(q.owner,{}).get('combat'):return True
    # In close view a soldier can be at the officer's feet while the two
    # formation centres remain outside contact range. Require an actual
    # hostile actor lock in melee range rather than mere enemy proximity.
    pool=field.ai-0x2d00+ACTORS
    for address in set(LINK.unpack_from(npc,72)):
        index,remainder=divmod(address-pool,144)
        if remainder or not 0<=index<slots_tc.COUNT:continue
        other=field.g.read(address,144)
        if not other or len(other)!=144 or not other[128]&1:continue
        actor,ptr=LINK.unpack_from(other,56)
        group,offset=divmod(ptr-field.ai,176)
        enemy=groups.get(group)
        if (actor!=index or offset or not enemy or not enemy.active
                or enemy.team==q.team or not enemy.count):continue
        x,y,z=POSITION.unpack_from(npc)
        a,b,c=POSITION.unpack_from(other)
        if (x-a)**2+(y-b)**2+(z-c)**2<=min(1000,q.reach)**2:return True
    return False

def update(field,actors,groups,slot,q,ident,frame,cmd,prior,ab):
    if not (is_general(q) and q.actor==slot and 1<=slot<slots_tc.COUNT):return False
    npc=actors[144*slot:144*slot+144]
    if not npc_link(npc,slot,field.ai+176*q.slot):return False
    index=npc[139]
    horse=field.ai-0x2d00+HORSES+STRIDE*index
    data=field.g.read(horse+72,32)
    if not data or len(data)!=32 or data[:8]!=LINK.pack(index,slot):return False
    # A follow request is not proof of a ride. Record the last frame with
    # reciprocal body links so the next replay can distinguish the two.
    if q.role==GUAN_YU and ab and len(ab)>=728*(slot+1):
        body=field.a-slots_tc.BODY+0x30d00+index*0x318
        if U.unpack_from(ab,728*slot+0x26c)[0]==body:
            last=field.tempo_totals.get('guanyu_mounted_frame',-60)
            if frame-last>=60 and field.g.read(body+0x2f8,4)==U.pack(field.a+728*slot):
                field.tempo_totals['guanyu_mounted_frame']=frame
            return
    mode,flags=U.unpack_from(data,12)[0],U.unpack_from(data,28)[0]
    key=(index,slot,q,ident,groups)
    if (q.role==GUAN_YU and ident[2]==GUAN_YU and marching(field,q,npc)
            and q.owner not in cmd.withdrawing and not cmd.locked(q)):
        link=(index,slot,ident)
        start,last,retry=prior.get(link,(frame,frame,frame))
        if not 0<=frame-last<=30:start=frame
        field.horse_travel[link]=(start,frame,retry)
        new=retry_request(mode,flags)
        if new is None or frame-start<QUIET or frame<retry:return
        if field.write('horse_retry',key,data[28:32],U.pack(new)):
            field.horse_travel[link]=(start,frame,frame+RETRY)
            return 'horse_retries'
        return
    new=end_request(mode,flags)
    if new is None or field.g.read(field.a+728*slot+0x26c,4)!=bytes(4):return
    if field.write('horse_call',key,data[28:32],U.pack(new)):return 'horse_calls_stopped'

def address(field,key,old,new,retry=False):
    """Revalidate both ends of the rider/horse link just before a flag write."""
    index,slot,q,ident,groups=key
    root=field.ai-0x2d00
    read=field.g.read
    secondary=read(0x7b5898+0x190,4)
    if not (0<=index<100 and 1<=slot<slots_tc.COUNT and q.actor==slot and is_general(q)
            and ident[:2]==(q.slot,0) and q.active&1
            and secondary and len(secondary)==4 and secondary!=U.pack(q.owner)
            and field.good() and read(0x75d498,4)==U.pack(root)
            and read(0x7b5898+0x98,8)==bytes(8)
            and field.actor_ok(slot,q,ident) and field.officer_ok(q)):return None
    npc=read(root+ACTORS+144*slot,144)
    if not npc_link(npc,slot,field.ai+176*q.slot) or npc[139]!=index:return None
    horse=root+HORSES+STRIDE*index
    if retry:
        if (ident[2]!=GUAN_YU or not marching(field,q,npc)
                or not close_enough(npc,read(horse,12))):return None
    elif not fighting(field,groups,q,npc):return None
    body=field.a-slots_tc.BODY+0x30d00+index*0x318
    if (read(field.a+728*slot+0x26c,4)!=bytes(4) or
            read(body+0x38,2)!=H.pack(slots_tc.COUNT+index) or
            read(body+0x308,2)!=H.pack(ident[2]) or
            read(body+0x2f8,4)!=bytes(4)):return None
    state=read(horse+72,32)
    if not state or len(state)!=32 or state[:8]!=LINK.pack(index,slot) or state[28:]!=old:return None
    resolve=retry_request if retry else end_request
    safe=resolve(U.unpack_from(state,12)[0],U.unpack_from(state,28)[0])
    if safe is not None and new==U.pack(safe):return horse+FLAGS
