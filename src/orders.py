"""Single-player command bridge for the locally installed Chinese SM5 scripts."""
import actor_layout as slots_tc
from campaign import identify,scenes,name as role_name,unit_name,squad_type,EXTRA,role_key
from battledata import *
from scenario import attack,guard,capture,waypoint,hold,escort
from math import hypot, isfinite
from collections import deque
from dataclasses import dataclass
from factions import native_side, tactical_side, hostile_army, own_bases, three_way, rivalry
YELLOW={}
ALLIES={}
ENEMIES={}
NAMES={0:'主角'}
BASES={}
FORTS={}
ROUTES=[]
GRID=bytearray(96*96)
def configure(scene):
    for lookup in (ALLIES,ENEMIES,YELLOW,NAMES,BASES,FORTS):lookup.clear()
    NAMES[0]='主角'
    for i,t in scene.roster.items():
        NAMES[i]=unit_name(i,t)
        if t[1] in (0,1,2):(ALLIES,ENEMIES,YELLOW)[t[1]][i]=NAMES[i]
    BASES.update(scene.bases)
    FORTS.update(scene.forts)
    ROUTES[:]=scene.routes
    GRID[:]=scene.grid
configure(next(iter(scenes().values())))
def distance(a,b):return hypot(a[0]-b[0],a[1]-b[1])
def army(side):
    return (ALLIES,ENEMIES,YELLOW)[side] if side in (0,1,2) else {}
def bases_for(b,side):
    return own_bases(b,side)
def friendly_forts(scene,guards,side=0,hostile=False):
    # Slots 60..79 are the live garrisons. A capture changes their team.
    if not guards or len(guards)!=20*248:return set()
    result=set()
    for j in scene.forts:
        idx,_,team=struct.unpack_from('<3I',guards,j*248+32)
        flags=struct.unpack_from('<I',guards,j*248+68)[0]
        if idx==60+j and team==side and flags and not flags&3:result.add(j)
    return result
def position(p):return tuple(int(i) for i in p)
def log(text):
    with (HERE/'last-session.log').open('a',encoding='utf8') as f:
        f.write(time.strftime('%H:%M:%S ')+str(text)+'\n')
def land(x,y):return 0<x<96 and 0<y<96 and 0<GRID[x+96*y]<128
def validpoint(p):
    x,y=position(p)
    if land(x,y):return (x,y)
    return min(((i,j) for i in range(1,96) for j in range(1,96) if land(i,j)),key=lambda q:distance(p,q))
def shortname(n):return NAMES.get(n,'部隊').replace('儁','俊')
def assigned_escort(b,i,parent):
    if parent is None or getattr(b.scene,'escorts',{}).get(i)!=parent:return False
    if parent==0:
        from player_company import player_target
        return i in army(0) and player_target(b,i) is not None
    row=b.scene.roster[i]
    troops=army(row[1])
    return (i in b.scene.extra and squad_type(row) and i in troops and parent in troops
            and i in b.units and parent in b.units and b.roles.get(i)==row[12]
            and b.roles.get(parent)==b.scene.roster[parent][12])
writebytes=function(k,'WriteProcessMemory',w.BOOL,P,P,P,Z,ct.POINTER(Z))
LEGACY='25afd9ab98426e61a4d4dd4a185c133bf0d20d59919def88d80c367b84e1d393'
class Offline(RuntimeError):pass
def require(test,text='請進入戰役'):
    if not test:raise Offline(text)
class Bridge(Game):
    approaches = None
    def restore_approaches(self):
        if self.approaches is not None:
            try:self.approaches.close(self)
            except (Offline, OSError):pass
    def sight(self):
        from vision import read_scouts
        return read_scouts(self)
    def __init__(self):
        super().__init__(True)
        self.start=0
        self.head=0
        self.active=False
        self.session=''
        self.units={}
        self.names={}
        self.pending=None
        self.last=0
        self.s5=ints(self.mod[:92])[11]
        self.s6=ints(self.mod[:92])[13]
        self.offsets=ints(self.parts[5][4:4+len(self.events)*4])
        self.messages=unlist(self.parts[6])
        self.offset6=ints(self.parts[6][4:4+4*len(self.messages)])
        self.version=sha(self.mod)
        require(self.version==LEGACY,'戰役資料版本不符')
    def ev(self,n):return self.start+self.s5+self.offsets[n]
    def msg(self,n):return self.start+self.s6+self.offset6[n]
    def locate_battle(self):
        self.restore_approaches()
        self.approaches=None
        self.pending=None
        self.active=False
        self.head=0
        self.channel=None
        self.fan_defense=None
        self.start=0
        p=ints(self.read(0x75d490,4) or pack(0))[0]
        if p<0x1000000 or self.read(0x75d544,4)!=pack(p+slots_tc.SIM):return False
        if self.read(p+0x35190,4)!=pack(slots_tc.COUNT):return False
        start=p+slots_tc.STAGE
        sc=identify(self,start)
        if sc is None:return False
        self.start=start
        self.scene=sc
        self.mod,self.parts,self.events=sc.raw,sc.parts,sc.events
        self.s5=sc.s5
        self.s6=ints(sc.raw[:92])[13]
        self.offsets=sc.offsets
        self.roster=p+0x2b8
        if not self.roster_ok():return False
        manager=ints(self.read(0x75d550,4) or pack(0))[0]
        self.head=ints(self.read(manager+0x820,4) or pack(0))[0] if manager>0x100000 else 0
        if not self.queue():self.head=start-0xcb574
        if not self.queue():
            data=self.read(p-0x12000,0x12000)
            for i,mode in enumerate(sc.modes):
                if mode!=5000:continue
                pat=pack(self.ev(i))
                off=data.find(pat)
                while off!=-1:
                    self.head=p-0x12000+off
                    if self.queue():break
                    off=data.find(pat,off+1)
                if off!=-1:break
            if not self.queue():return False
        configure(sc)
        self.active=True
        self.session=str(self.pid)+'-'+hex(start)+'-'+str(sc.index)
        self.refresh()
        # The deployment editor may change only the fixed 36-unit table.
        # Keep the custom event pair tied to the exact original event data.
        if sc.index==200 and sha(sc.raw[:200]+(HERE/'YellowTurbans.command').read_bytes()[200:4808]+sc.raw[4808:])==LEGACY:
            for j,t in ((24,'軍令　按 F6 或點左上軍令'),(25,'選將、選目標、點下令')):
                if j in self.queue() and self.read(self.msg(j-6),len(self.messages[j-6]))==self.messages[j-6]:
                    self.note(j,t)
            for j in (26,27,28,29):
                if self.read(self.ev(j)+44,8)==pack(7,130):
                    self.put(j,48,pack(0,0,24,0,0,0,0))
                    self.put(j,44,pack(4))
        self.channel=Channel(self)
        from story_approach import Approaches
        try:
            rules=Approaches(self)
            if rules.events:self.approaches=rules
        except ValueError as exc:
            log('Original story conditions retained '+self.session+' '+str(exc))
        log('Connected '+self.session+' '+sc.title+' '+str(self.queue()))
        return True
    def roster_ok(self):
        return (self.roster>0 and all(self.read(self.roster+i*248+32,4)==pack(i)
                for i in list(self.scene.roster)[:2]))
    def queue(self):
        if not self.head:return []
        addr=self.head
        out=[]
        for j in range(len(self.events)+1):
            if abs(addr-self.head)>16384:return []
            raw=self.read(addr,12)
            if not raw:return []
            record,back,addr=ints(raw)
            if record==0:break
            off=record-self.start-self.s5
            if off not in self.offsets:return []
            idx=self.offsets.index(off)
            if idx in out:return []
            out.append(idx)
            if self.scene.modes[idx]==0:break
        return out if out and self.scene.modes[out[0]]==5000 and self.scene.modes[out[-1]]==0 else []
    def current(self):
        return (iswindow(self.win) and self.start and self.read(self.start,92)==self.mod[:92]
               and self.read(0x75d490,4)==pack(self.roster-0x2b8)
               and self.read(self.start+self.s5,8)==pack(len(self.events),self.ev(0))
               and any(self.read(self.head,4)==pack(self.ev(j)) for j,v in enumerate(self.scene.modes) if v==5000)
               and self.roster_ok())
    def refresh(self):
        require(self.current())
        self.frame=ints(self.read(0x768110,4) or pack(0))[0]
        size=248*(60 if self.scene.extra else 36)
        buf=self.read(self.roster,size)
        require(len(buf)==size)
        units={}
        self.heights={}
        # Orientation for the original player arrow, from the same pose as x,z.
        self.player_yaw=struct.unpack_from('<f',buf,36)[0]
        self.relations=ints(self.read(self.roster-0x2b8+24,4) or pack(0))[0]
        self.rivals=rivalry(self.scene,getattr(getattr(self,'channel',None),'completed',None))
        # A playable officer can replace a native row. Only treat a verified
        # human as the marker at zero, never as a second commandable general.
        human=0
        flags0=struct.unpack_from('<I',buf,68)[0]
        if 0 in getattr(self.scene,'linked',{}).values() or not flags0 or flags0&7:
            from player_company import active_owner
            human=active_owner(self) or 0
            if human:self.player_yaw=struct.unpack_from('<f',buf,248*human+36)[0]
        for i in [0,*self.scene.roster]:
            if human and i==0:continue
            offset=248*i
            x,height,y=struct.unpack_from('<3f',buf,offset)
            idx,angle,team,role,initial=struct.unpack_from('<5i',buf,offset+32)
            flags=struct.unpack_from('<I',buf,offset+68)[0]
            if idx!=i or not isfinite(x+y) or not (0<x<96000 and 0<y<96000):continue
            if not flags or flags&7:continue
            if human and i==human:
                if initial!=465:continue
                i=0
            if i:
                row=self.scene.roster[i]
                if i in EXTRA:
                    from independent import live
                    if not live(self.scene,i,buf,offset):continue
                if squad_type(row):
                    if initial!=row[12] or team!=row[1]:continue
                    NAMES[i]=unit_name(i,row)
                else:
                    if not 0<=role<326:continue
                    NAMES[i]=role_name(self.scene.aliases.get(role,role))
                for table in (ALLIES,ENEMIES,YELLOW):table.pop(i,None)
                if team not in (0,1,2):continue
                army(team)[i]=NAMES[i]
            units[i]=(x/1000,y/1000)
            self.heights[i]=height/1000
        self.units=units
        guards=self.read(self.roster+60*248,20*248)
        self.friendly_bases=friendly_forts(self.scene,guards)
        self.enemy_bases=friendly_forts(self.scene,guards,1)
        self.yellow_bases=friendly_forts(self.scene,guards,2)
        self.names=dict(NAMES)
        self.roles={}
        for i,t in self.scene.roster.items():
            raw=struct.unpack_from('<I',buf,248*i+44)[0] if i in units and not squad_type(t) else t[12]
            self.roles[i]=self.scene.aliases.get(raw,raw)
        self.unplaced=[i for i in self.scene.extra if i not in units] if not self.frame else []
        require(0 in units and len(units)>1,'等待開戰或戰役已結束')
    def put(self,j,off,b):
        require(j in (26,27,28,29) and self.current())
        p=self.ev(j)
        require(self.read(p,8)==pack(j,4000))
        require(self.read(p+20,4)==pack(p+92))
        require((off>=44 and off+len(b)<=76) or (off==92 and off+len(b)<=len(self.events[j])))
        self._write(p+off,b)
    def note(self,j,text):
        i=j-6
        require(18<=i<=23 and self.current())
        buf=('11'+text).encode('cp950','replace')
        limit=len(self.messages[i])
        while len(buf)>=limit:
            text=text[:-1]
            buf=('11'+text).encode('cp950','replace')
        require(self.read(self.start+self.s6+4+i*4,4)==pack(self.msg(i)))
        self._write(self.msg(i),buf.ljust(limit,b'\0'))
    def _write(self,addr,buf):
        r=Region()
        require(query(self.h,addr,ct.byref(r),ct.sizeof(r)) and r.state==0x1000 and r.protect==4 and r.type==0x20000)
        require(self.start<addr<addr+len(buf)<=self.start+self.s6+len(self.parts[6]))
        n=Z()
        require(writebytes(self.h,addr,buf,len(buf),ct.byref(n)) and n.value==len(buf),'遊戲未接受軍令')
    def issue(self,unit,order,text,extra=None,unhide=False,check=None,wall=False):
        # Recheck both ends at the moment of submission.
        require(self.pending is None,'上一道軍令尚未處理')
        issuer=native_side(unit)
        self.refresh()
        if issuer is None or issuer!=native_side(unit):return False
        castle=getattr(self,'fan_defense',None)
        if castle:castle.update(self,self.start-slots_tc.STAGE,self.frame)
        if check is not None and not check():return False
        require(len(order)==12 and order[0:2]==[220,unit])
        from march_contact import PlayerEncounterCheck
        if isinstance(check,PlayerEncounterCheck):
            # P1 stays outside manual target menus. This exception is only
            # for an incidental meeting on the original, paid march.
            if (issuer not in (1,2) or unit not in self.units or wall or extra is not None or unhide
                    or not check.accepts(self,unit,issuer,order)):return False
        elif unit in ALLIES or (issuer in (1,2) and check is not None):
            # Enemy player orders must be revalidated by the controller after refresh.
            if order[3] in (3,7) and order[4]==1:
                side=issuer
                if order[3]==7 and getattr(self.scene,'linked',{}).get(unit)==0:
                    from player_company import player_target
                    require(issuer==0 and not wall and check is not None and not extra and not unhide and
                            order==escort(unit,order[5]) and player_target(self,unit)==order[5],'主角已離開戰場')
                elif wall:
                    # Gate crews and guard captains are outside the 36 rows.
                    from wall_assault import standing
                    require(order[3]==3 and check is not None and extra is None
                            and standing(self,order[5],1-tactical_side(side)) is not None,'目標無效')
                else:
                    require(order[5]!=unit and order[5] in self.units and
                            order[5] in (hostile_army(self,side) if order[3]==3 else army(side)),'目標無效')
            require(unit in self.units or (unhide and extra and extra[0][:2]==[210,unit]),'該部隊已退場')
        else:
            # The only automatic enemy order is the saved escort assignment.
            require(extra is None and not unhide and order==escort(unit,order[5])
                    and assigned_escort(self,unit,order[5]),'無效的護衛編隊')
        require(not extra or all(z[0] not in (210,220,410) or z[1]==unit for z in extra),'無效的軍令對象')
        require(not extra or all(z[0] not in (210,410) or z[1]<36 for z in extra),'擴充隊無法使用埋伏')
        require(self.channel is not None,'等待戰場連線')
        if castle and any(not castle.accepts(self,v) for v in (order,*(extra or ()))):return False
        self.channel.issue(unit,order,text,extra)
        if castle:castle.record(order)
    def poll(self):
        if self.pending:return self.channel.poll()

class Channel:
    """Reuse a completed opening deployment through the game's reset queue.
    The script manager owns the linked lists, event completion and execution.
    Never replace a live event or write queue links or completion flags.
    """
    def __init__(self,b):
        self.b=b
        self.sequence=deque()
        self.waiting=None
        self.written=None
        self.last_frame=None
        self.manager=self.word(0x75d550)
        self.candidates=sorted([i for i,e in enumerate(b.events)
            if b.scene.modes[i]==7000 and len(e)>=136 and ints(e)[8:14]==[99998,0,1,2,40,0]],
            key=lambda i:len(b.events[i]),reverse=True)
    def word(self,addr):
        raw=self.b.read(addr,4)
        require(len(raw)==4)
        return struct.unpack('<I',raw)[0]
    def stock(self,j):
        b=self.b
        words=ints(b.events[j])
        for i in (2,3,5,7):
            if words[i]:words[i]+=b.start+b.s5
        return pack(*words)
    def read(self,j):
        return self.b.read(self.b.ev(j),len(self.b.events[j]))
    def completed(self,j):
        return bool(self.word(self.manager+0x1984+4*(j//32)) & (1<<(j%32)))
    def check(self):
        b=self.b
        h=self.manager
        require(b.current() and h>0x100000 and self.word(0x75d550)==h and self.word(h+0x1b00)==b.start+b.s5)
        ring,capacity,count,front=ints(b.read(h+0x1a24,16))
        require(ring==h+0x19a4 and capacity==32 and 0<=front<32 and 0<=count<=32,'戰役事件列不符')
        return ring,count,front
    def battlefield(self):
        # The battle-action list is distinct from the dialogue list. Read a
        # consistent snapshot, including the sentinel, before reusing a row.
        base=self.manager+0x850
        sentinel=base+0x800
        header=self.b.read(sentinel,24)
        require(len(header)==24)
        _,tail,node,pool,limit,count=ints(header)
        require(pool==base and limit==128 and 0<=count<=limit,'戰場指令列不符')
        data=self.b.read(base,12*limit)
        require(len(data)==12*limit)
        rows=set()
        previous=sentinel
        for _ in range(count):
            pos=node-base
            require(0<=pos<len(data) and pos%12==0,'等待戰場指令列')
            addr,back,nxt=struct.unpack_from('<III',data,pos)
            require(back==previous and addr not in rows,'等待戰場指令列')
            rows.add(addr)
            previous,node=node,nxt
        require(node==sentinel and previous==tail and self.b.read(sentinel,24)==header,'等待戰場指令列')
        return rows
    def encode(self,j,actions):
        # SM5 runs 6000 on the battlefield update, including during speech.
        # Match its unconditional, action-only rows (no speaker or message).
        p=self.b.ev(j)
        body=sum(actions,[])
        data=pack(j,6000,p+32,p+48,len(actions),p+64,0,p+64+4*len(body),
                  99998,0,0,0,99998,0,0,0,*body)
        require(len(data)<=len(self.b.events[j]),'軍令過長')
        return data.ljust(len(self.b.events[j]),b'\0')
    def put(self,j,old,new):
        b=self.b
        require(j in self.candidates and b.current() and self.read(j)==old)
        require(self.word(b.start+b.s5+4+4*j)==b.ev(j))
        require(len(new)==len(old) and new[:4]==pack(j))
        b._write(b.ev(j),new)
        require(self.read(j)==new)
    def post(self,ring,front,j):
        # Match the field layout of SM5's reset action, only when its 32-entry
        # queue is empty. The engine drains it on its own next update.
        h=self.manager
        b=self.b
        require(j in self.candidates and self.completed(j))
        require(self.check()==(ring,0,front),'等待戰鬥繼續')
        def commit(addr,data):
            require(addr in (h+0x1a2c,h+0x19a4+front*4))
            r=Region()
            require(query(b.h,addr,ct.byref(r),ct.sizeof(r)) and r.state==0x1000 and r.protect==4 and r.type==0x20000)
            n=Z()
            require(writebytes(b.h,addr,data,4,ct.byref(n)) and n.value==4)
        commit(ring+4*front,pack(j))
        require(self.check()==(ring,0,front) and self.word(ring+4*front)==j)
        commit(h+0x1a2c,pack(1))
    def issue(self,unit,order,text,extra):
        b=self.b
        require(not getattr(b,'pending',None) and self.waiting is None,'上一道軍令尚未處理')
        actions=[z for z in (extra or [order]) if z[0] in (210,220,410)]
        require(actions and all(len(a)=={210:4,220:12,410:2}[a[0]] and a[1] in b.scene.roster for a in actions))
        self.sequence=deque(actions)
        self.send()
        b.pending=(self.waiting,text,time.monotonic(),unit)
        log('Order '+b.session+' '+text+' '+str(actions)+' frame='+str(self.last_frame))
    def send(self):
        b=self.b
        ring,count,front=self.check()
        require(count==0,'等待戰場事件處理')
        require(self.word(0x768110)>0,'等待戰鬥開始')
        active=self.battlefield()
        require(len(active)<128,'等待戰場指令列')
        j=next((i for i in self.candidates if self.completed(i) and b.ev(i) not in active
                and self.read(i)==self.stock(i)),None)
        require(j is not None,'等待開場部署完成')
        room=len(b.events[j])-64
        chunk=[]
        for action in self.sequence:
            if len(action)*4>room:break
            chunk.append(action)
            room-=4*len(action)
        require(chunk)
        self.written=self.encode(j,chunk)
        self.put(j,self.stock(j),self.written)
        self.last_frame=self.word(0x768110)
        try:self.post(ring,front,j)
        except Exception:
            self.put(j,self.written,self.stock(j))
            raise
        for _ in chunk:self.sequence.popleft()
        self.waiting=j
    def poll(self):
        b=self.b
        if self.waiting is None and self.sequence:
            self.send()
            return
        j=self.waiting
        ring,count,front=self.check()
        frame=self.word(0x768110)
        # SM5 sets the completion bit just before executing the actions.
        # Its removal of this exact event is the acknowledgement. Waiting
        # for a fixed number of frames adds latency without proving that.
        if count or frame<=self.last_frame or not self.completed(j):return
        if b.ev(j) in self.battlefield() or not self.completed(j):return
        self.put(j,self.written,self.stock(j))
        self.waiting=None
        if self.sequence:
            self.send()
            return
        _,text,sent,unit=b.pending
        b.pending=None
        log('Consumed '+b.session+' '+text+' frames=%d elapsed=%.0fms'%(
            frame-self.last_frame,1000*(time.monotonic()-sent)))
        return text
