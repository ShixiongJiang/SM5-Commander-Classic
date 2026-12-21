"""Map markers for named officers and independent deputy formations, Chinese single-player edition.

The world minimap has a fixed pool of 36 officer sprites and refreshes the
entire pool every frame. Use its projection for a click-through marker layer.
On the pause map each army has 36 native rows. Battlefield Information
links its selectable owner IDs to map markers at the same row indices.
"""
import ctypes as ct
from math import ceil,hypot
from native_sight import NativeFog,supply_points
from struct import Struct,unpack_from
from independent import writable,live
from campaign import DEPUTY_NAMES,ROLES
from orders import writebytes,Z

HUD=0x75d5b8
PAUSE=0x75d64c
MARKERS=0xb9d4
ROW=Struct('<I4fIB')
STRIDE=28
LIMIT=36
IDS=0x94
U32=Struct('<I')
COUNTS=Struct('<3I')

def word(game,addr):
    data=game.read(addr,4)
    return unpack_from('<I',data)[0] if len(data)==4 else 0

def pause_open(b):
    root=word(b,PAUSE)
    # During loading this address can already belong to another view.
    return (root>=0x1000000 and word(b,root+0xb9d0)==root and
            word(b,root+12) in (0,2) and b.read(root+17,1)==b'\0')

def officers(b):
    # Bridge.refresh has already checked the model, owning side, number of
    # groups and auxiliary flags. Also check the displayed command identity.
    return [(i,b.scene.roster[i][1],b.units[i]) for i in sorted(b.scene.extra)
            if i in b.units and (b.scene.roster[i][12] in ROLES or b.scene.roster[i][12] in DEPUTY_NAMES)
            and b.roles.get(i)==b.scene.roster[i][12] and
            all(0<v<96 for v in b.units[i])]

def radar_header(b):
    root=word(b,HUD)
    if root<0x1000000 or word(b,root+4)!=1:return
    hud=word(b,root+16)
    if hud<0x1000000:return
    data=b.read(hud,0x10c)
    if len(data)!=0x10c or unpack_from('<2I',data)!=(root,0):return
    if word(b,hud+0x188)==0x721220 and word(b,root+16)==hud:return data

def projection(b):
    data=radar_header(b)
    if not data:return
    # Zoom draws its own detailed markers. Only add extra rings in overview.
    if unpack_from('<I',data,12)[0]:return
    scale,width,height,left,top=unpack_from('<5f',data,0x70)
    if (.0005<scale<.02 and 75<=width<=460 and 75<=height<=460
            and 0<=left<left+width<=1281 and 0<=top<top+height<=721):
        return scale,width,height,left,top

def project(proj,points,w,h):
    scale,width,height,left,top=proj
    for i,side,(x,z) in points:
        dx,dz=x*1000*scale,z*1000*scale
        if 0<=dx<=width and 0<=dz<=height:
            yield i,side,round((left+dx)*w/1280),round((top+dz)*h/720)

# Native squad dots are already on both in-game radar views. The F6/F7
# command maps are separate canvases, so they need the same friendly dot.
# SM5 stores the allied soldier colour as ABGR 0xe0b64a2a.
SOLDIER_BLUE='#2a4ab6'

def draw_supply(cv,pins,bounds):
    """One small soldier dot per occupied position. No labels or officer rings."""
    left,top,right,bottom=bounds
    seen=set()
    for _,_,x,y in pins:
        if not (left<=x<=right and top<=y<=bottom):continue
        point=round(x),round(y)
        if point in seen:continue
        seen.add(point)
        cv.create_oval(x-3,y-3,x+3,y+3,fill=SOLDIER_BLUE,outline='')

class PauseMarkers:
    def __init__(self):
        self.root=0
        self.owned={}
    def _append(self,b,points,root,sizes,counts,buf):
        """Extend the current menu only. Publish both lists after their map rows."""
        from pause_units import heading
        ids=b.read(root+IDS,3*LIMIT*4)
        if len(ids)!=3*LIMIT*4:return
        if not any(sizes[:2]):return
        seen=set()
        for side,n in enumerate(sizes):
            for slot in unpack_from('<%dI'%n,ids,side*LIMIT*4):
                if slot>=60 or slot in seen:return
                seen.add(slot)
        listed=seen.copy()
        edits=[]
        after=list(sizes)
        for slot,side,(x,z) in points:
            if (side not in (0,1) or not 2<=slot<60 or slot in listed
                    or slot in b.scene.linked or slot not in b.units
                    or after[side]>=LIMIT or not (0<x<96 and 0<z<96)):continue
            yaw=heading(b,slot,side)
            if yaw is None:continue
            data=b.read(b.roster+248*slot,248)
            if len(data)!=248 or U32.unpack_from(data,32)[0]!=slot:continue
            flags=U32.unpack_from(data,68)[0]
            if not flags or flags&7 or (slot>=36 and not live(b.scene,slot,data,0)):continue
            k=side*LIMIT+after[side]
            old=buf[k*STRIDE:k*STRIDE+ROW.size]
            if old[24] and k not in self.owned:continue
            edits.append((root+MARKERS+k*STRIDE,old,ROW.pack(side,yaw,1.,1000*x,1000*z,0,1)))
            edits.append((root+IDS+4*k,ids[4*k:4*k+4],U32.pack(slot)))
            after[side]+=1
            listed.add(slot)
        if edits:
            if not writable(b,root+0x88,12+len(ids)):return
            def same():
                return (word(b,PAUSE)==root and word(b,root+0x27e00)==root and
                        word(b,root+0x2d5ec)==root and pause_open(b) and
                        b.read(root+0x88,12)==counts)
            def put(a,old,new):
                if not same() or b.read(a,len(old))!=old:return False
                n=Z()
                return bool(writebytes(b.h,a,new,len(new),ct.byref(n)) and n.value==len(new))
            # Never move an existing selection or expose a half-built entry.
            done=[]
            for a,old,new in edits+[(root+0x88,counts,COUNTS.pack(*after))]:
                if (a==root+0x88 and not b.current()) or not put(a,old,new):
                    for addr,prev,value in reversed(done):put(addr,value,prev)
                    return
                done.append((a,old,new))
        return listed,tuple(after)
    def update(self,b,points):
        root=word(b,PAUSE)
        if root!=self.root:
            self.owned.clear()
            self.root=root
        if root<0x1000000 or not (points or self.owned):return
        # Each pause subview has a back-pointer to the same live UI.
        if (word(b,root+0xb9d0)!=root or word(b,root+0x4338)!=root or
                word(b,root+0x7c60)!=root or word(b,root+0x74)!=0 or
                word(b,root+0x78)!=80 or word(b,root+12)>2):return
        if word(b,root+12)==1 and b.frame>0:return
        counts=b.read(root+0x88,12)
        if len(counts)!=12:return
        sizes=unpack_from('<3I',counts)
        info=word(b,root+0x27e00)==root and word(b,root+0x2d5ec)==root
        if max(sizes)>LIMIT or (not info and sum(sizes)>LIMIT):return
        start=root+MARKERS
        size=3*LIMIT*STRIDE
        buf=b.read(start,size)
        if len(buf)!=size or not writable(b,start,size) or not b.current():return
        def change(k,old,new):
            addr=start+k*STRIDE
            if (word(b,PAUSE)!=root or word(b,root+0xb9d0)!=root or b.read(root+0x88,12)!=counts
                    or b.read(addr,ROW.size)!=old):return False
            n=Z()
            return bool(writebytes(b.h,addr,new,len(new),ct.byref(n)) and n.value==len(new))
        # Stop owning a marker when SM5 resets it or takes its row.
        for k,(old,new) in list(self.owned.items()):
            if k%LIMIT<sizes[k//LIMIT] or buf[k*STRIDE:k*STRIDE+ROW.size]!=new:
                self.owned.pop(k)
        listed=set()
        if info:
            if not pause_open(b):return
            result=self._append(b,points,root,sizes,counts,buf)
            if result is None:return
            listed,after=result
            if after!=sizes:
                sizes=after
                counts=COUNTS.pack(*sizes)
                for k in list(self.owned):
                    if k%LIMIT<sizes[k//LIMIT]:self.owned.pop(k)
        desired={}
        from pause_units import heading
        for i,side,(x,z) in points:
            if side not in (0,1) or i in listed:continue
            yaw=heading(b,i,side)
            if yaw is None:continue
            marker=ROW.pack(side,yaw,1.,1000*x,1000*z,0,1)
            # A panel reload can leave an identical unowned tail marker.
            if any(k not in self.owned and buf[k*STRIDE:k*STRIDE+ROW.size]==marker
                   for k in range(side*LIMIT+sizes[side],(side+1)*LIMIT)):continue
            k=next((k for k in range((side+1)*LIMIT-1,side*LIMIT+sizes[side]-1,-1)
                    if k not in desired and (k in self.owned or not buf[k*STRIDE+24])),None)
            if k is not None:desired[k]=marker
        for k in self.owned.keys() | desired.keys():
            current=buf[k*STRIDE:k*STRIDE+ROW.size]
            original=self.owned[k][0] if k in self.owned else current
            new=desired.get(k,original)
            if current!=new and change(k,current,new):
                if k in desired:self.owned[k]=(original,new)
                else:self.owned.pop(k,None)

# Full-map officers are a small light ring and a pinprick of light in
# the team's field color. Generate the markers once per client size.
# Distances are in the HUD's 1280 x 720 coordinate system.
KEY='#010203'
PALETTES=(((62,81,167),(183,192,247)),
          ((175,47,54),(255,177,169)),
          ((208,159,24),(255,238,143)))

def officer_pixels(team,w,h):
    base,light=PALETTES[team]
    sx,sy=w/1280,h/720
    rx,ry=ceil(5*sx),ceil(5*sy)
    def pixel(x,y):
        d=hypot(x/sx,y/sy)
        if d>5:return KEY
        # Soften the center and the narrow ring at small window sizes.
        a=max(0,1-d/1.65,1-abs(d-3.9)/1.28)
        return '#%02x%02x%02x'%tuple(round(v+(l-v)*a) for v,l in zip(base,light))
    return [[pixel(x,y) for x in range(-rx,rx+1)] for y in range(-ry,ry+1)]

def officer_icon(canvas,team,w,h):
    import tkinter as tk
    pixels=officer_pixels(team,w,h)
    icon=tk.PhotoImage(master=canvas,width=len(pixels[0]),height=len(pixels))
    icon.put(' '.join('{'+' '.join(row)+'}' for row in pixels))
    # Color-key in the window and transparency within the canvas so that
    # corners do not erase the next officer in a crowded formation.
    for y,row in enumerate(pixels):
        for x,color in enumerate(row):
            if color==KEY:icon.transparency_set(x,y,True)
    return icon

class PassiveLayer:
    def __init__(self,parent):
        import tkinter as tk
        self.window=tk.Toplevel(parent)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes('-topmost',True)
        self.window.attributes('-transparentcolor',KEY)
        self.cv=tk.Canvas(self.window,bg=KEY,highlightthickness=0,bd=0)
        self.cv.pack(fill='both',expand=True)
        self.bounds=None
    def place(self,bounds):
        if self.bounds==bounds:return
        from battledata import user
        x,y,width,height=bounds
        self.window.geometry('%dx%d%+d%+d'%(width,height,x,y))
        self.window.update_idletasks()
        hwnd=user.GetAncestor(self.window.winfo_id(),2)
        # A withdrawn or recreated window needs the click-through style again.
        style=user.GetWindowLongW(hwnd,-20)
        flags=0x080800a0
        if style&flags!=flags:user.SetWindowLongW(hwnd,-20,style|flags)
        if self.bounds is None:self.window.deiconify()
        user.SetWindowPos(hwnd,-1,x,y,width,height,0x50)
        self.bounds=bounds


class Minimap(PassiveLayer):
    rocks=None
    def __init__(self,parent):
        super().__init__(parent)
        self.fog=NativeFog()
        self.size=None
        self.last=None
        self.pins=[]
        self.fire_item=None
    def battle(self,rect,b,ctrl,side,fire=None):
        self.fog.update(b,ctrl,side)
        effects=getattr(ctrl,'status',{}).get('trap_effects',{})
        if any(row.get('rock_at') for row in effects.values()):
            from rockfall_view import Rockfall
            if not self.rocks:self.rocks=Rockfall(self.window.master)
            self.rocks.show(b,ctrl,rect)
        elif self.rocks:self.rocks.hide()
        # Native SM5 draws all bases and troops, including independent soldier
        # squads. Fill only missing extended officer rings in the overview.
        from factions import three_way,native_side
        three=three_way(b)
        points=[(i,t,p) for i,original,pos in officers(b)
                if (t:=(native_side(i) if three else original)) in (0,1,2) and i not in self.fog.covered
                and (p:=ctrl.map_position(i,side)) is not None and
                (t==side or (abs(pos[0]-p[0])<.1 and abs(pos[1]-p[1])<.1))]
        self.draw(rect,projection(b),points,fire)
    def hide(self):
        if self.rocks:self.rocks.hide()
        self.fog.release()
        self.clear_icons()
    def clear_icons(self):
        if self.last is not None:
            self.window.withdraw()
            self.last=None
            self.bounds=None
    def paint(self,markers,ring,left,top):
        if ring:
            fx,fy,a,b=ring
            box=(fx-a-left,fy-b-top,fx+a-left,fy+b-top)
            if self.fire_item is None:
                item=self.cv.create_oval(*box,outline='#ff6531',width=2)
                self.cv.tag_lower(item)
            else:
                item,old=self.fire_item
                if old!=box:self.cv.coords(item,*box)
            self.fire_item=item,box
        elif self.fire_item is not None:
            self.cv.delete(self.fire_item[0])
            self.fire_item=None
        # Allocate in display order so overlapping markers retain their z-order
        # even when the game compacts the list of visible officers.
        while len(self.pins)>len(markers):self.cv.delete(self.pins.pop()[0])
        rx,ry=self.half_icon
        for k,(_,team,u,v) in enumerate(markers):
            icon=self.icons[team]
            pos=(u-left-rx,v-top-ry)
            if k==len(self.pins):
                item=self.cv.create_image(*pos,anchor='nw',image=icon)
                self.pins.append((item,icon,pos))
            else:
                item,old_icon,old_pos=self.pins[k]
                if old_icon is not icon:self.cv.itemconfigure(item,image=icon)
                if old_pos!=pos:self.cv.coords(item,*pos)
                self.pins[k]=(item,icon,pos)
    def draw(self,rect,proj,points,fire=None):
        if not proj or not (points or fire):return self.clear_icons()
        x,y,w,h=rect
        # Native morale gauge spans the upper edge of the radar.
        safe_top=round(80*h/720)
        markers=tuple(m for m in project(proj,points,w,h) if m[3]-ceil(5*h/720)>=safe_top)
        ring=None
        if fire:
            for _,_,fx,fy in project(proj,[(0,0,fire[:2])],w,h):
                ring=(fx,fy,max(5,round(fire[2]*1000*proj[0]*w/1280)),max(5,round(fire[2]*1000*proj[0]*h/720)))
        if ring and ring[1]-ring[3]-2<safe_top:ring=None
        if not markers and not ring:return self.clear_icons()
        if (rect,proj,markers,ring)==self.last:return
        if self.size!=(w,h):
            self.icons=tuple(officer_icon(self.cv,team,w,h) for team in range(len(PALETTES)))
            self.half_icon=self.icons[0].width()//2,self.icons[0].height()//2
            self.size=w,h
        # Anchor the transparent window to the radar. Moving a unit now only
        # moves its canvas item. Pad the radar for icons and fire at its edges.
        _,mw,mh,mx,my=proj
        dx,dy=self.half_icon
        if ring:dx,dy=max(dx,ring[2]+2),max(dy,ring[3]+2)
        left=round(mx*w/1280)-dx
        top=max(safe_top,round(my*h/720)-dy)
        width=round((mx+mw)*w/1280)+dx+1-left
        height=round((my+mh)*h/720)+dy+1-top
        self.paint(markers,ring,left,top)
        self.place((x+left,y+top,width,height))
        self.last=(rect,proj,markers,ring)
