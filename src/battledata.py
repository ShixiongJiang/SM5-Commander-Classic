"""Local offline SM5 Traditional Chinese Yellow Turbans scenario adapter.
Only accesses the user's matching game and the exact scenario records created by scenario.py.
No injected code, drivers or changes to executable memory or system settings.
"""
import ctypes as ct
from ctypes import wintypes as w
import struct, os, time, hashlib
from pathlib import Path
from scenario import HERE,ROOT,split,unlist,ints,pack,sha
k=ct.WinDLL('kernel32',use_last_error=True)
user=ct.WinDLL('user32',use_last_error=True)
P=ct.c_void_p
Z=ct.c_size_t
def function(dll,name,ret,*args):
    f=getattr(dll,name)
    f.restype=ret
    f.argtypes=list(args)
    return f
class Region(ct.Structure):
    _fields_=[('base',P),('allocation',P),('initial',w.DWORD),('partition',w.WORD),('length',Z),('state',w.DWORD),('protect',w.DWORD),('type',w.DWORD)]
query=function(k,'VirtualQueryEx',Z,P,P,ct.POINTER(Region),Z)
opengame=function(k,'OpenProcess',P,w.DWORD,w.BOOL,w.DWORD)
close=function(k,'CloseHandle',w.BOOL,P)
getname=function(k,'QueryFullProcessImageNameW',w.BOOL,P,w.DWORD,w.LPWSTR,ct.POINTER(w.DWORD))
readbytes=function(k,'ReadProcessMemory',w.BOOL,P,P,P,Z,ct.POINTER(Z))
getpid=function(user,'GetWindowThreadProcessId',w.DWORD,P,ct.POINTER(w.DWORD))
getrect=function(user,'GetClientRect',w.BOOL,P,ct.POINTER(w.RECT))
getpoint=function(user,'ClientToScreen',w.BOOL,P,ct.POINTER(w.POINT))
visible=function(user,'IsWindowVisible',w.BOOL,P)
isiconic=function(user,'IsIconic',w.BOOL,P)
iswindow=function(user,'IsWindow',w.BOOL,P)
foreground=function(user,'GetForegroundWindow',P)
callback=ct.WINFUNCTYPE(w.BOOL,P,P)
enumwin=function(user,'EnumWindows',w.BOOL,callback,P)
EXPECTED='e4a2e2a1fdef3b6ea7244512c623691e671bc7f74a38b3f1d8bb327715eb6c74'
def findgame():
    wins=[]
    def visit(hwnd,other):
        if not visible(hwnd):return True
        pid=w.DWORD()
        getpid(hwnd,ct.byref(pid))
        h=opengame(0x1000,False,pid.value)
        if not h:return True
        try:
            size=w.DWORD(1024)
            name=ct.create_unicode_buffer(1024)
            if getname(h,0,name,ct.byref(size)) and name.value.lower().endswith('\\sm5_win.exe'):
                try:
                    if os.path.samefile(name.value,ROOT/'SM5_WIN.exe'):
                        r=w.RECT()
                        # A minimized battlefield can report a zero-size client
                        # area when the commander helpers reconnect.
                        if getrect(hwnd,ct.byref(r)) and (r.right>=600 or isiconic(hwnd)):
                            wins.append((hwnd,pid.value))
                except OSError:pass
        finally:close(h)
        return True
    enumwin(callback(visit),None)
    return wins[0] if len(wins)==1 else None
class Game:
    def __init__(self,writable=False):
        if sha((ROOT/'SM5_WIN.exe').read_bytes())!=EXPECTED:raise ValueError('SM5 edition mismatch')
        found=findgame()
        if not found:raise RuntimeError('Waiting for SM5')
        self.win,self.pid=found
        import actor_layout
        if actor_layout.EXPANDED and self.pid!=actor_layout.SESSION_PID:
            raise RuntimeError('Different SM5 session')
        self.h=opengame(0x410|(0x28 if writable else 0),False,self.pid)
        if not self.h:raise OSError('SM5 is not accessible')
        # A separately started helper must not apply original offsets to
        # the trial, even if launched again through a second shortcut.
        expanded=(self.read(0x43de0c,4)==pack(0x31000) and
                  self.read(0x43e1f8,4)==pack(0x31000))
        if (actor_layout.EXPANDED!=expanded or
                (expanded and self.read(actor_layout.CONTACT_DATA+actor_layout.SESSION_OFFSET,32)!=actor_layout.SESSION_TAG)):
            self.release()
            raise RuntimeError('Character layout no longer present')
        self.mod=(HERE/'YellowTurbans.command').read_bytes()
        self.parts=split(self.mod)
        self.events=unlist(self.parts[5])
    def rect(self):
        r=w.RECT()
        p=w.POINT()
        if getrect(self.win,ct.byref(r)) and getpoint(self.win,ct.byref(p)):return p.x,p.y,r.right,r.bottom
    def release(self):
        if self.h:close(self.h)
        self.h=None
    def __del__(self):
        if getattr(self,'h',None):self.release()
    def read(self,address,count):
        buf=ct.create_string_buffer(count)
        done=Z()
        if readbytes(self.h,address,buf,count,ct.byref(done)) and done.value==count:
            return buf.raw
        return b''
    def regions(self):
        start=0x10000
        reg=Region()
        while start<0x80000000 and query(self.h,start,ct.byref(reg),ct.sizeof(reg)):
            if reg.state==0x1000 and reg.protect==4 and reg.type==0x20000:
                yield reg.base,reg.length
            start=(reg.base or 0)+reg.length
    def locate(self,patterns):
        block=2**22
        overlap=max(map(len,patterns.values()))
        for base,size in self.regions():
            for n in range(0,size,block):
                b=self.read(base+n,min(block+overlap,size-n))
                for key,pat in patterns.items():
                    x=b.find(pat)
                    while 0<=x<block:
                        yield key,base+n+x,base,size
                        x=b.find(pat,x+1)
if __name__=='__main__':
    game=Game()
    print('SM5',game.win,game.pid,game.rect())
    results=list(game.locate({'archive':game.mod[:84],'eventTable':game.parts[5][:44],
       'intro':game.events[24][32:],'prompt':('軍令台').encode('cp950'),
       'attack':pack(220,5,9,3,1,24,0,0,0,0,0,0),'initial':game.parts[1][:56],
       'central':pack(220,9,9,4,0,36,1,3,0,0,0,0),
       'text':game.parts[6][:60]}))
    for key,addr,reg,n in results[:25]:print(key,hex(addr),hex(reg),n)
