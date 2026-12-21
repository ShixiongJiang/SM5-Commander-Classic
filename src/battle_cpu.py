"""Let the verified SM5 window thread run on available performance cores.

Only Windows scheduling for this process lifetime is changed. Leave any
existing custom CPU selection alone. No game data or system settings.
"""
import ctypes as ct
from ctypes import wintypes as w
import struct
from battledata import k,user,P,Z,function,getpid,opengame,close


class Affinity(ct.Structure):
    _fields_=[('mask',Z),('group',w.WORD),('reserved',w.WORD*3)]


def candidates(rows,group,allowed):
    # EfficiencyClass is ordered from efficient to high performance.
    usable={index:rank for g,index,rank,flags in rows
            if g==group and allowed&(1<<index)
            and not (flags&2 and not flags&4)}
    if len(set(usable.values()))<2:return 0
    best=max(usable.values())
    mask=sum(1<<i for i,rank in usable.items() if i and rank==best)
    return mask if mask.bit_count()>=2 else 0


def topology(h):
    info=function(k,'GetSystemCpuSetInformation',w.BOOL,P,w.DWORD,ct.POINTER(w.DWORD),P,w.DWORD)
    count=w.DWORD()
    info(None,0,ct.byref(count),h,0)
    if not 0<count.value<=1024*1024:return []
    raw=ct.create_string_buffer(count.value)
    if not info(raw,len(raw),ct.byref(count),h,0):return []
    result=[]
    offset=0
    while offset<count.value:
        if offset+20>count.value:return []
        size,kind,_,group,index,_,_,_,rank,flags=struct.unpack_from('<IIIH6B',raw,offset)
        if size<20 or offset+size>count.value:return []
        if kind==0:result.append((group,index,rank,flags))
        offset+=size
    return result


def schedule(hwnd_thread,process,allowed,desired,read_thread,read_process,bind,restrict):
    """SM5 re-pins the main thread to bit 0 every frame unless excluded.

    Touch no other process. Verify both masks after applying the change, and
    undo partial changes if the driver or OS rejects either mask.
    """
    new=allowed & ~1
    if (not allowed&1 or new.bit_count()<3 or desired.bit_count()<2
            or desired&~new or read_process()!=allowed or read_thread()!=1):
        return False
    if not restrict(process,new):return False
    done=False
    try:
        if not bind(hwnd_thread,desired):return False
        done=read_process()==new and read_thread()==desired
        return done
    finally:
        if not done and restrict(process,allowed):
            bind(hwnd_thread,1)


class Applied:
    """Retain the same two handles until this battle leaves the foreground."""
    def __init__(self,thread,process,tid,original,desired,read_thread,read_process,bind,restrict):
        self.thread,self.process=thread,process
        self.original,self.desired=original,desired
        self.read_thread,self.read_process=read_thread,read_process
        self.bind,self.restrict=bind,restrict
        self.notice=f'SM5 scheduling thread {tid} mask {desired:#x}, game mask {original & ~1:#x}'

    def restore(self):
        if self.process is None:return
        try:
            # Respect changes made separately by the player during combat.
            if self.read_process()!=(self.original & ~1):return 'SM5 scheduling no longer managed'
            current=self.read_thread()
            if not self.restrict(self.process,self.original):return 'SM5 scheduling restore failed'
            target=1 if current==self.desired else current
            if target and not self.bind(self.thread,target):return 'SM5 scheduling thread restore failed'
            if self.read_process()!=self.original:return 'SM5 scheduling restore could not be verified'
            return 'SM5 scheduling restored'
        finally:
            close(self.process)
            close(self.thread)
            self.process=self.thread=None


class BattleRouting:
    """Only run while the foreground simulation clock is advancing."""
    def __init__(self,g,disabled,report):
        self.g,self.disabled,self.report=g,disabled,report
        self.active=None
        self.start=self.last=None
        self.advanced=self.next_check=0.
        self.attempted=False

    def note(self,notice):
        if notice:
            try:self.report(notice)
            except OSError:pass

    def stop(self):
        if self.active:
            self.note(self.active.restore())
            self.active=None
        self.start=self.last=None
        self.attempted=False
        self.next_check=0.

    def update(self,frame,now,front):
        if not front or not frame or (self.last and frame<self.last):
            self.stop()
            return
        if self.last is not None and now-self.advanced>=1.5:
            self.stop()
        if frame==self.last:return
        self.last,self.advanced=frame,now
        if self.start is None:self.start=now
        if frame<120 or now-self.start<2 or now<self.next_check:return
        self.next_check=now+2.
        if self.disabled.exists():
            self.stop()
        elif not self.attempted:
            self.attempted=True
            self.active=route(self.g)
            if self.active:self.note(self.active.notice)


def route(g):
    """Use only the game instance already validated by the Commander helper."""
    try:
        pid=w.DWORD()
        tid=getpid(g.win,ct.byref(pid))
        if not tid or pid.value!=g.pid:return
        cls=ct.create_unicode_buffer(80)
        getclass=function(user,'GetClassNameW',ct.c_int,P,w.LPWSTR,ct.c_int)
        if not getclass(g.win,cls,len(cls)) or cls.value!='SangokuMusou5PC':return
        if function(k,'GetActiveProcessorGroupCount',w.WORD)()!=1:return
        processmask=function(k,'GetProcessAffinityMask',w.BOOL,P,ct.POINTER(Z),ct.POINTER(Z))
        restrict=function(k,'SetProcessAffinityMask',w.BOOL,P,Z)
        open_thread=function(k,'OpenThread',P,w.DWORD,w.BOOL,w.DWORD)
        owner=function(k,'GetProcessIdOfThread',w.DWORD,P)
        get=function(k,'GetThreadGroupAffinity',w.BOOL,P,ct.POINTER(Affinity))
        bind=function(k,'SetThreadAffinityMask',Z,P,Z)
        selected=function(k,'GetThreadSelectedCpuSets',w.BOOL,P,P,w.DWORD,ct.POINTER(w.DWORD))
        default=function(k,'GetProcessDefaultCpuSets',w.BOOL,P,P,w.DWORD,ct.POINTER(w.DWORD))
        h=open_thread(0x60,False,tid)  # query and set scheduling information
        if not h:return
        process=None
        retained=False
        try:
            a=Affinity()
            cpu,n=w.DWORD(),w.DWORD()
            if owner(h)!=g.pid or not get(h,ct.byref(a)) or a.mask!=1:return
            if not selected(h,ct.byref(cpu),1,ct.byref(n)) or n.value:return
            if not default(g.h,ct.byref(cpu),1,ct.byref(n)) or n.value:return
            allowed,system=Z(),Z()
            def read_process():
                if processmask(g.h,ct.byref(allowed),ct.byref(system)):
                    return allowed.value
            def read_thread():
                if get(h,ct.byref(a)):return a.mask
            # A user-set process affinity takes precedence.
            original=read_process()
            if not original or original!=system.value:return
            new=candidates(topology(g.h),a.group,original)
            if not new or getpid(g.win,ct.byref(pid))!=tid or pid.value!=g.pid:return
            process=opengame(0x1200,False,g.pid)
            if not process:return
            params=(original,new,read_thread,read_process,bind,restrict)
            if schedule(h,process,*params):
                result=Applied(h,process,tid,*params)
                retained=True
                return result
        finally:
            if not retained:
                if process:close(process)
                close(h)
    except (AttributeError,OSError):
        # Older builds may lack CPU-set APIs. Leave the stock policy in place.
        return None
