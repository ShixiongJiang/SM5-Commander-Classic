"""SM5 Traditional Chinese. Let an active NPC use its equipped 火計.

The only output is a request for the NPC's native special action. SM5 owns the
animation, effect pool, upgrades, duration, base ignition and direct hits.
Record native base ticks separately for Commander's per-ignition limit.
"""
import actor_layout as slots_tc
from math import hypot,isfinite
from struct import unpack_from
from skills import FIRE,SPECIAL,SKILL_TYPES,FPS,formation
from woodland import forest_id
from balance import is_officer
from fort_fire import Bases,CAP

def word(buf,n):return unpack_from('<I',buf,n)[0]
def real(buf,n):return unpack_from('<f',buf,n)[0]

SPECIAL_ACTION=36
def fire_timer(field,sg,ab,slot):
    """Validate the stock actor and read the actual remaining fire frames."""
    rec=slots_tc.META+slot*44
    body=slot*728
    if (not 1<=slot<slots_tc.COUNT or sg[rec+40]&9 or word(sg,rec+32)!=3
        or word(ab,body+0x150)!=3 or word(ab,body+0x158)>6
        or word(ab,body+0x14c)!=field.p+rec or word(ab,body+0xe8)&3
        or unpack_from('<H',ab,body+0x38)[0]!=slot):return None
    return real(ab,body+0xe0)

def active_specials(field,frame,groups,rows,sg,ab):
    """Read before the stone check. A pending native action gives no bonus."""
    skills=field.skills
    if skills.last is None or not 0<=frame-skills.last<=120:return set()
    rendered={q.slot:slot for slot,q,k,_,_ in rows if not k and slot==q.actor}
    active=set()
    for key,c in skills.casts.items():
        if not c.impact:continue
        source=c.impact[-1]
        q=groups.get(source[1])
        if not q or q.key!=source or (q.team,q.role)!=key:continue
        if c.remote or SKILL_TYPES.get(q.role)!=FIRE:
            if c.phase==SPECIAL and frame<c.end:active.add(key)
            continue
        if c.fire_request<0:continue
        slot=rendered.get(q.slot)
        if slot is not None and q.active&1 and q.observed:
            left=fire_timer(field,sg,ab,slot)
            c.fire_end=frame+round(left) if left is not None and 0<left<=900 else 0
        # Streaming out keeps only the last confirmed deadline. Never
        # infer an ignition from a roll, an action request or a new actor.
        if frame<c.fire_end:active.add(key)
    return active

def available(ai,now):
    # Only an uncommitted NPC in an ordinary combat/approach state. The
    # engine checks animation readiness again and cancels interrupted casts.
    # Its special preparation will time out at 300 AI frames from entry.
    flags=word(ai,128)
    return (flags&1 and not flags&((1<<27)|0x3818) and word(ai,64) in (0,45,46,47,48,49,50,51,52)
            and word(ai,68)==145 and not word(ai,112) and 2<=word(ai,116)<=24
            and not word(ai,32) and not word(ai,36) and 0<=now-word(ai,104)<=240)

class Fire:
    def __init__(self):
        self.traces={}
        self.paid={}
        self.bases=Bases()
        self.members=set()
        self.pillars={}
        self.reserves=set()
        self.totals={'requested':0,'confirmed':0}

    def update(self,field,frame,sg,ab,groups,cmd,rows,press):
        self.members=set()
        self.pillars={}
        self.reserves=set()
        self.traces={key:event for key,event in self.traces.items() if event[0]>=frame}
        skills=field.skills
        read=field.g.read
        root=field.ai-0x2d00
        casters={}
        rendered={q.slot:(slot,ident) for slot,q,k,ident,_ in rows if not k and slot==q.actor}
        for j,row in skills.report.items():
            if row['skill']!=FIRE:continue
            if row.get('remote_fire'):continue
            row['base_cap']=CAP[row['tier']]
            q=groups[j]
            cast=skills.casts[q.team,q.role]
            if j not in rendered or not q.active&1 or not q.observed:continue
            slot,ident=rendered[j]
            rec=slots_tc.META+slot*44
            body=slot*728
            # Only an actual NPC with its own fire loadout. Model aliases
            # with a different skill must never activate that other skill.
            remaining=fire_timer(field,sg,ab,slot)
            if remaining is None:continue
            if 0<remaining<=900:
                # A positive timer is the game's own acknowledgement. Only
                # count the rising edge once, even if the camera moves.
                if cast.fire_request>=0 and cast.fire_confirmed<cast.special:
                    cast.fire_confirmed=cast.special
                    cast.fires+=1
                    self.totals['confirmed']+=1
                    x,z=real(ab,body+20),real(ab,body+28)
                    self.bases.confirm(field.scene,frame,q,x,z,sg[rec+5])
                    # Only a confirmed native action can ignite woodland.
                    # The caster may have moved since the initial AI request.
                    cast.fire_forest=forest_id(field.scene,x,z)
                    if cast.fire_forest is not None:
                        cast.fire_site=None
                        duration=max(FPS,cast.end-cast.started)
                        cast.forest_clock=(frame,frame+duration)
                # A previous successful cast by this officer is insufficient.
                # Bind pillars to the current acknowledged action and actor.
                if (cast.fire_request>=0 and cast.fire_confirmed==cast.special
                        and cast.impact and cast.impact[-1]==q.key):
                    casters[slot]=q
                flags=sg[rec+5]
                radius=1.5 if flags&16 else 1. if flags&8 else .5
                x,z=real(ab,body+20)/1000,real(ab,body+28)/1000
                row.update(fires=cast.fires,fire_pending=False,fire_end=frame+round(remaining),
                           fire=[x,z,radius],fire_actor=slot)
                continue
            if (remaining!=0 or not row['fire_pending'] or cast.phase!=SPECIAL or not cast.engaged
                or not cast.impact or cast.impact[-1]!=q.key or cast.fire_confirmed>=cast.special
                or cmd.locked(q) or q.owner in field.withdrawals or q.owner in getattr(cmd,'withdrawing',()) or not field.officer_ok(q)
                or frame-cast.fire_request<36 and cast.fire_request>=0):continue
            addr=root+slots_tc.AI+144*slot
            ai=read(addr,144)
            if not ai or len(ai)!=144:continue
            clock=read(root+0x30c24,4)
            if (not clock or len(clock)!=4 or not available(ai,word(clock,0))
                or word(ai,56)!=slot or word(ai,60)!=field.ai+176*j
                or word(ab,body+0x98)&128 or word(ab,body+0xe8)&0x880020
                or not field.actor_ok(slot,q,ident)):continue
            # SM5 clears the input buffer before delivering the next AI
            # frame. Its action state persists and emits the button itself.
            if press(addr,ai,slot,rec,body):
                cast.fire_request=frame
                self.totals['requested']+=1
        self.observe(field,frame,sg,ab,groups,rows,casters)
        if self.totals['confirmed']:self.woods(field,frame,ab,groups,cmd,rows)

    def woods(self,field,frame,ab,groups,cmd,rows):
        # Preserve actual native pillar hits. One formation must not pay a
        # second time for the same second of the same officer/soldier pulse.
        self.paid={key:end for key,end in self.paid.items() if frame<end}
        if self.pillars:
            for slot,old,k,ident,_ in rows:
                if slot not in self.pillars:continue
                q=groups[old.slot]
                soldier=bool(k or not is_officer(q))
                if soldier:
                    prev=field.soldiers.previous.get(slot)
                    key=(ident,q.team)
                    hp=1000.*real(ab,slot*728+260)/ident[-1] if ident[-1]>0 else None
                else:
                    prev=field.combat.previous.get(q.key)
                    key=(q.team,slot,True)
                    hp=q.observed
                if prev and prev[0]==key and hp is not None and hp<prev[1]-.001:
                    self.paid[formation(q),soldier]=frame+FPS
        skills=field.skills
        for j,row in skills.report.items():
            if row['skill']!=FIRE:continue
            q=groups[j]
            c=skills.casts[q.team,q.role]
            if (c.remote or not c.forest_clock or not c.forest_clock[0]<=frame<c.forest_clock[1]
                    or not c.impact or c.impact[-1]!=q.key or not q.count):continue
            skills.late_area(q,c,groups,cmd,cmd.tactics,None,row,self.paid)

    def observe(self,field,frame,sg,ab,groups,rows,casters):
        # Native area damage is already resolved by SM5. Prevent the normal
        # melee limiter from refunding it. No HP writes in this adapter.
        read=field.g.read
        base=field.a-slots_tc.FIRST
        if not any(r.get('fire') for r in field.skills.report.values()) and not self.traces and not self.totals['confirmed']:
            return
        ptr=read(base+16,4)
        pool=word(ptr,0) if ptr and len(ptr)==4 else 0
        if 0x1000000<=pool<0x7fff0000:
            shots=read(pool,15600)
            if shots and len(shots)==15600:
                for off in range(0,15600,156):
                    if not shots[off+146]:continue
                    kind,_,owner=unpack_from('<HHH',shots,off+116)
                    if kind not in (242,243,244) or not 1<=owner<slots_tc.COUNT:continue
                    r=slots_tc.META+44*owner
                    if word(sg,r+12)!=owner or word(sg,r+32)!=3:continue
                    team=word(sg,r+16)
                    x,y,z=unpack_from('<3f',shots,off)
                    if team not in (0,1) or not all(map(isfinite,(x,y,z))):continue
                    caster=casters.get(owner)
                    if caster and caster.team!=team:caster=None
                    self.traces[off,owner]=(frame+5,team,x,y,z,caster)
        forts=read(field.p+0x65508,20*648)
        burning=self.bases.observe(field.scene,frame,forts)
        if not self.traces and not burning:return
        for q in groups.values():
            if q.active:continue
            if burning.get(field.scene.base_at(q.x,q.z))==1-q.team:
                self.reserves.add(q.slot)
        for slot,old,k,ident,_ in rows:
            q=groups[old.slot]
            b=slot*728
            x,y,z=unpack_from('<3f',ab,b+20)
            # Base fire updates both the HP value and the following bar.
            # Flame pillars use SM5's local collision records instead.
            fort=(burning and real(ab,b+260)==real(ab,b+264) and
                  burning.get(field.scene.base_at(x,z))==1-q.team)
            # A burning site suppresses the ordinary-hit limiter, but only a
            # local enemy flame trace can justify a direct fire correction.
            for end,team,px,py,pz,caster in self.traces.values():
                if team!=q.team and abs(y-py)<=500 and hypot(x-px,z-pz)<=500:
                    self.pillars[slot]=caster
                    if caster:break
            if fort or slot in self.pillars:
                self.members.add(slot)
                if not k:field.skills.native_losses.add(q.slot)
