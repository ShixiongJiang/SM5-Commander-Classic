"""Mirror only SM5's command canvases, in game coordinates, to one OBS input.

Runs independently of combat and Tk. No desktop capture, input handling, game
memory access, files per frame or second consumer of the order queue.
"""
import ctypes as c
from ctypes import wintypes as w
import sys
import time
from battledata import (user, function, P, getpid, getpoint, getrect, isiconic,
                        visible, iswindow, callback, enumwin, findgame)

TITLE='SM5 Commander - HUD and Orders'
PANEL='SM5 軍令 · 全戰役'
MAGENTA=0xFF00FF
TK_KEY=0x030201  # RGB #010203 in COLORREF byte order
PASSIVE=0x080800a0
gd=c.WinDLL('gdi32',use_last_error=True)
blend=c.WinDLL('msimg32',use_last_error=True)
I=c.c_int
D=w.DWORD
B=w.BOOL
by=c.byref
make=function(user,'CreateWindowExW',P,D,w.LPCWSTR,w.LPCWSTR,D,I,I,I,I,P,P,P,P)
layer=function(user,'SetLayeredWindowAttributes',B,P,D,w.BYTE,D)
read_layer=function(user,'GetLayeredWindowAttributes',B,P,c.POINTER(D),c.POINTER(w.BYTE),c.POINTER(D))
move=function(user,'SetWindowPos',B,P,P,I,I,I,I,w.UINT)
kill_window=function(user,'DestroyWindow',B,P)
style=function(user,'GetWindowLongW',w.LONG,P,I)
thread_windows=function(user,'EnumThreadWindows',B,D,callback,P)
getclass=function(user,'GetClassNameW',I,P,w.LPWSTR,I)
gettext=function(user,'GetWindowTextW',I,P,w.LPWSTR,I)
getdc=function(user,'GetDC',P,P)
release=function(user,'ReleaseDC',I,P,P)
memdc=function(gd,'CreateCompatibleDC',P,P)
bitmap=function(gd,'CreateCompatibleBitmap',P,P,I,I)
select=function(gd,'SelectObject',P,P,P)
free=function(gd,'DeleteObject',B,P)
freedc=function(gd,'DeleteDC',B,P)
brush=function(gd,'CreateSolidBrush',P,D)
fill=function(user,'FillRect',I,P,c.POINTER(w.RECT),P)
copy=function(gd,'BitBlt',B,P,I,I,I,I,P,I,I,D)
keycopy=function(blend,'TransparentBlt',B,P,I,I,I,I,P,I,I,I,I,D)
peek=function(user,'PeekMessageW',B,c.POINTER(w.MSG),P,w.UINT,w.UINT,w.UINT)
dispatch=function(user,'DispatchMessageW',c.c_ssize_t,c.POINTER(w.MSG))

def textof(fn,hwnd):
    buf=c.create_unicode_buffer(128)
    return buf.value if fn(hwnd,buf,len(buf)) else ''

def obs_running():
    found=False
    def check(h,_):
        nonlocal found
        if textof(getclass,h).startswith('Qt') and textof(gettext,h).startswith('OBS '):
            found=True
            return False
        return True
    enumwin(callback(check),None)
    return found

def rect(h):
    p=w.POINT()
    r=w.RECT()
    if getrect(h,by(r)) and getpoint(h,by(p)) and r.right>0 and r.bottom>0:
        return p.x,p.y,r.right,r.bottom

def offset(width,height,client_h):
    # menu.pyw keeps the panel behind SM5 when another app has focus.
    # In that case the parked desktop position isn't its gameplay position.
    return 10,11 if height==38 else max(6,(client_h-height)//2)

def overlays(panel,area):
    """Order and radar are click-through, color-keyed Tk siblings of F6."""
    left,top,sw,sh=area
    windows=[]
    def visit(h,_):
        if not visible(h) or isiconic(h):return True
        bounds=rect(h)
        if not bounds:return True
        x,y,width,height=bounds
        if h==panel:
            x,y=offset(width,height,sh)
            windows.append((h,x,y,width,height,False))
        elif (style(h,-20)&PASSIVE==PASSIVE and textof(getclass,h)=='TkTopLevel'
              and textof(gettext,h)==PANEL):
            key,alpha,flags=D(),w.BYTE(),D()
            if (read_layer(h,by(key),by(alpha),by(flags)) and flags.value&1
                    and key.value==TK_KEY and 0<=x-left<sw and 0<=y-top<sh):
                windows.append((h,x-left,y-top,width,height,True))
        return True
    thread_windows(getpid(panel,None),callback(visit),None)
    # Keep the native-style battle line in its game-relative position.
    # Only the command panel itself can be parked offscreen.
    return sorted(reversed(windows),key=lambda item:item[5])

class Surface:
    """A click-through, zero-opacity GDI client behind the game.

    Window Capture (BitBlt) sees its backing pixels before desktop alpha.
    The OBS Color Key filter removes just the unused magenta pixels.
    """
    def __init__(self,area):
        self.area=None
        self.dc=self.bm=self.old=self.bg=None
        self.h=make(0x08080020,'Static',TITLE,0x80000004,0,0,1,1,None,None,None,None)
        if not self.h:raise c.WinError()
        try:
            if not layer(self.h,0,0,2):raise c.WinError()
            self.bg=brush(MAGENTA)
            self.resize(area)
        except Exception:
            self.close()
            raise
    def release_bitmap(self):
        if self.dc and self.old:select(self.dc,self.old)
        if self.bm:free(self.bm)
        if self.dc:freedc(self.dc)
        self.dc=self.old=self.bm=None
    def close(self):
        self.release_bitmap()
        if self.bg:free(self.bg)
        if self.h:kill_window(self.h)
        self.bg=self.h=None
    def resize(self,area):
        if self.area==area:return
        x,y,width,height=area
        if not move(self.h,1,x,y,width,height,0x50):raise c.WinError()
        if not self.area or self.area[2:]!=area[2:]:
            self.release_bitmap()
            dest=getdc(self.h)
            if not dest:raise c.WinError()
            try:
                self.dc=memdc(dest)
                self.bm=bitmap(dest,width,height)
                if not self.dc or not self.bm or not self.bg:raise c.WinError()
                self.old=select(self.dc,self.bm)
                if not self.old:raise c.WinError()
                self.bounds=w.RECT(0,0,width,height)
            finally:release(self.h,dest)
        self.area=area
    def paint(self,windows):
        fill(self.dc,by(self.bounds),self.bg)
        for h,x,y,width,height,keyed in windows:
            if not h or not visible(h):continue
            src=getdc(h)
            if not src:continue
            try:
                if keyed:keycopy(self.dc,x,y,width,height,src,0,0,width,height,TK_KEY)
                else:copy(self.dc,x,y,width,height,src,0,0,0xcc0020)
            finally:release(h,src)
        dest=getdc(self.h)
        if dest:
            try:copy(dest,0,0,*self.area[2:],self.dc,0,0,0xcc0020)
            finally:release(self.h,dest)

def pump():
    msg=w.MSG()
    while peek(by(msg),None,0,0,1):
        if msg.message==0x12:return False
        dispatch(by(msg))
    return True

def run(panel):
    user.SetProcessDPIAware()
    if textof(getclass,panel)!='TkTopLevel' or textof(gettext,panel)!=PANEL:return
    owner=getpid(panel,None)
    game=out=None
    due=0
    active=False
    try:
        while iswindow(panel) and getpid(panel,None)==owner and pump():
            if time.monotonic()>=due:
                active=obs_running()
                if active and not iswindow(game):
                    game=(findgame() or (None,))[0]
                due=time.monotonic()+(3 if game and active else 1)
            area=rect(game) if active and game and visible(game) and not isiconic(game) else None
            if not area:
                if out:out.close();out=None
                time.sleep(.5)
                continue
            if not out:out=Surface(area)
            if not iswindow(out.h):break
            out.resize(area)
            items=overlays(panel,area)
            out.paint(items)
            # SM5 updates the battle overlay at most every 85 ms.
            time.sleep(.055 if len(items)>1 or any(i[4]>38 for i in items) else .09)
    finally:
        if out:out.close()

if __name__=='__main__':
    run(int(sys.argv[1]))
