"""Original TC battle overview for F6/F7. No archive, HUD or game writes.

Keep the in-game axes (x right, z down). The atlas includes other sprites
outside the actual map. The original game uses four texels per movement tile.
"""
from functools import lru_cache
from math import degrees,isfinite
from struct import unpack_from,iter_unpack,error as StructError
import ctypes as ct
import tkinter as tk

import campaign
import radar_icons

BACKGROUND='#101a23'
# TC edition's resource rectangle directory. First rectangle is the map.
# Weather/bridge variants precede the last N masks for its N native sites.
_DIRECTORY=(0x316070,0x316160,0x316230,0x3162f0,0x3163a0,0x316460,0x316550,
            0x3165f0,0x316790,0x3168e0,0x3169a0,0x316a90,0x316b60,0x316c00,
            0x316ce0,0x316d90,0x316e60,0x316f60,0x3170a0)

def check(ok):
    if not ok:raise ValueError('unsupported SM5 radar data')

def crop(raw,stride,x,y,w,h):
    return b''.join(raw[p:p+4*w] for p in range(4*(y*stride+x),4*((y+h)*stride+x),4*stride))

@lru_cache(3)
def atlas(area):
    check(0<=area<18)
    packed=campaign.read_record(154+area)
    size,n=unpack_from('<II',packed,8)
    check(packed[:4]==b'LZP2' and n+16==len(packed) and size in (524332,1048620))
    buf=radar_icons.unpack_tokens(packed[16:],0,size)
    check(len(buf)==size and buf[:8]==b'GT1G0500' and buf[37]==1)
    tw,th=1<<(buf[38]&15),1<<(buf[38]>>4)
    check(tw*th*4+44==size and max(tw,th)==512)
    a,b=_DIRECTORY[area:area+2]
    with (campaign.ROOT/'SM5_WIN.exe').open('rb') as f:
        f.seek(a)
        table=f.read(b-a)
    check(len(table)==b-a)
    rows=list(iter_unpack('<8H',table))
    for j,(page,idx,x,y,w,h,width,height) in enumerate(rows):
        check(not page and idx==j and (width,height)==(tw,th) and
              0<w<=tw-x and 0<h<=th-y)
    width,height=unpack_from('<HH',campaign.read_record(640+area))
    check(rows[0][2:6]==(0,0,width,height) and max(width,height)<=384)
    pixels=memoryview(buf)[44:]
    ground=crop(pixels,tw,0,0,width,height)
    alpha=ground[3::4]
    # Include every visible texel, even projecting walls outside the
    # movement grid in 樊城. Keep a thin margin for unit markers.
    def extent(lines):
        used=[i for i,row in enumerate(lines) if b'\xff' in row]
        check(bool(used))
        lo=max(0,(used[0]-6)//16*16)
        hi=min(len(lines),(used[-1]+22)//16*16)
        return lo,hi-lo
    left,w0=extent([alpha[x::width] for x in range(width)])
    top,h0=extent([alpha[y:y+width] for y in range(0,len(alpha),width)])
    # Outside the road network the HUD normally shows the scene underneath.
    # Use the dark panel instead. Interior BGRA pixels are fully opaque.
    ground=ground.replace(bytes(4),b'\x23\x1a\x10\xff')
    _,grid,sites,_=campaign.terrain(area)
    check(0<len(sites)<len(rows))
    masks={}
    for (j,node),row in zip(sites.items(),rows[-len(sites):]):
        sx,sy,w,h=row[2:6]
        cells=[k for k,v in enumerate(grid) if v==node]
        check(bool(cells))
        x=min(k%96 for k in cells)*4
        y=(cells[0]//96)*4
        check(x+w<=width and y+h<=height)
        stencil=crop(pixels,tw,sx,sy,w,h)[3::4]
        # Retain actual alpha holes, including irregular walls and passages.
        spans=[]
        for z in range(h):
            mask=stencil[z*w:(z+1)*w]
            k=0
            while k<w:
                start=mask.find(b'\xff',k)
                if start<0:break
                stop=mask.find(b'\0',start)
                k=stop if stop>=0 else w
                lo=4*((y+z)*width+x+start)
                spans.append((lo,lo+4*(k-start)))
        masks[j]=(x/4,y/4,w/4,h/4,spans)
    return width,height,ground,masks,(left,top,w0,h0)

def palette(color):
    return tuple(bytes((v*112+channel*143+127)//255 for v in range(256)) for channel in color[::-1])

TINT=(palette((42,74,182)),palette((182,40,40)),palette((208,159,24)))

def compose(ground,masks,owned):
    image=bytearray(ground)
    for site,team in owned:
        for start,end in masks[site][4]:
            for k,lut in enumerate(TINT[team]):
                image[start+k:end:4]=ground[start+k:end:4].translate(lut)
    return image

def resize(data,width,height,w,h):
    """GDI HALFTONE downsampling of a top-down BGRA map, to a Tk RGB image."""
    from struct import pack
    def header(x,y):
        return pack('<IiiHH6I',40,x,-y,1,32,0,x*y*4,0,0,0,0)+bytes(4)
    p=ct.c_void_p
    i=ct.c_int
    def api(name,result,*args):
        return ct.WINFUNCTYPE(result,*args)((name,ct.windll.gdi32))
    dc=api('CreateCompatibleDC',p,p)(None)
    if not dc:raise OSError('radar memory DC')
    bmp=old=None
    select=api('SelectObject',p,p,p)
    try:
        ptr=p()
        bmp=api('CreateDIBSection',p,p,p,i,p,p,i)(dc,header(w,h),0,ct.byref(ptr),None,0)
        if not bmp or not ptr:raise OSError('radar bitmap')
        old=select(dc,bmp)
        if not old:raise OSError('radar selection')
        api('SetStretchBltMode',i,p,i)(dc,4)
        api('SetBrushOrgEx',i,p,i,i,p)(dc,0,0,None)
        put=api('StretchDIBits',i,p,i,i,i,i,i,i,i,i,p,p,i,i)
        if put(dc,0,0,w,h,0,0,width,height,bytes(data),header(width,height),0,0xcc0020)<=0:
            raise OSError('radar scale')
        api('GdiFlush',i)()
        raw=ct.string_at(ptr,w*h*4)
    finally:
        if old:select(dc,old)
        if bmp:api('DeleteObject',i,p)(bmp)
        api('DeleteDC',i,p)(dc)
    rgb=bytearray(w*h*3)
    rgb[::3],rgb[1::3],rgb[2::3]=raw[2::4],raw[1::4],raw[::4]
    return ('P6\n%d %d\n255\n'%(w,h)).encode('ascii')+rgb

class Radar:
    def __init__(self,scene):
        self.width,self.height,self.ground,self.masks,self.rect=atlas(scene.area)
        # Crops are multiples of four tiles, so scaling by 1/4 steps
        # gives exact integer pixel dimensions with no aspect distortion.
        l,t,w,h=(n//4 for n in self.rect)
        self.scale=int(min(4.,244/w,236/h)*4)/4
        self.w,self.h=round(w*self.scale),round(h*self.scale)
        self.corner=264-self.w//2,191-self.h//2
        self.origin=self.corner[0]-l*self.scale,self.corner[1]-t*self.scale
        self.sites=tuple(scene.forts)
        self.state=self.photo=None

    def update(self,m):
        if getattr(m,'three_armies',False):
            owned=tuple((j,side) for j,side in m.site_owners().items() if j in self.masks)
        else:
            owned=tuple((j,0 if j in m.game.friendly_bases else 1) for j in self.sites
                        if j in m.game.friendly_bases or j in m.game.enemy_bases)
        if owned==self.state:return
        data=compose(self.ground,self.masks,owned)
        ppm=resize(crop(data,self.width,*self.rect),*self.rect[2:],self.w,self.h)
        self.photo=tk.PhotoImage(master=m.cv,data=ppm,format='PPM')
        self.state=owned

    def xy(self,p):
        return self.origin[0]+p[0]*self.scale,self.origin[1]+p[1]*self.scale

    def world(self,x,y):
        return (x-self.origin[0])/self.scale,(y-self.origin[1])/self.scale

    def center(self,j):
        x,y,w,h,_=self.masks[j]
        return (x+w/2,y+h/2)

    def contains(self,j,p):
        x,y,w,h,spans=self.masks[j]
        if not (x<=p[0]<x+w and y<=p[1]<y+h):return False
        index=4*(int(p[1]*4)*self.width+int(p[0]*4))
        return any(a<=index<b for a,b in spans)

    def soldiers(self,m,marches):
        from native_sight import seen_by
        sight=m.ai.sight
        marks=set()
        def dot(p,team):
            x,y=map(round,self.xy(p))
            key=x,y,team
            if key in marks or not (140<=x<=388 and 74<=y<=308):return
            marks.add(key)
            if not radar_icons.draw(m.cv,'soldier',x,y,team,size=7):
                m.cv.create_oval(x-2,y-2,x+2,y+2,fill=('#2a4ab6','#b62828','#d09f18')[team],outline='')
        if sight:
            # Check each hostile squad separately, including base garrisons.
            # A visible scout is not permission to show the rest of its army.
            for owner,group in sight.units.items():
                for q in group:
                    if q.team!=m.side and (owner in m.ai.hidden or not seen_by(sight,m.side,q)):
                        continue
                    dot((q.x,q.z),q.team)
        for _,_,p in marches:dot(p,m.side)

    def officer(self,m,i,x,y,team):
        if not i:
            yaw=getattr(m.game,'player_yaw',None)
            direction=180-degrees(yaw) if yaw is not None and isfinite(yaw) else 0
            return radar_icons.draw(m.cv,'player',x,y,heading=direction)
        # Standalone rank-and-file squads have no officer ring.
        from campaign import squad_type
        row=m.game.scene.roster.get(i)
        kind='soldier' if row and squad_type(row) else 'officer'
        return radar_icons.draw(m.cv,kind,x,y,team)

def prepare(m):
    """One current Tk texture, reused across panels and every unchanged frame."""
    if not hasattr(m.cv,'tk') or not hasattr(m.cv,'create_image'):return None
    key=(m.cv,m.game.scene)
    if getattr(m,'radar_failed',None)==key:return None
    try:
        if getattr(m,'radar_key',None)!=key or m.radar is None:
            m.radar=Radar(m.game.scene)
            m.radar_key=key
        m.radar.update(m)
        m.scale=m.radar.scale
        return m.radar
    except (OSError,ValueError,IndexError,KeyError,StructError,tk.TclError,AttributeError) as error:
        m.radar_failed=key
        m.radar=None
        m.scale=min(4.,232./(1+max(max(i%96,i//96) for i,v in enumerate(m.game.scene.grid) if 0<v<128)))
        from orders import log
        log('F6/F7 radar fallback: '+str(error))
        return None
