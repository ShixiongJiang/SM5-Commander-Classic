"""Visibility for the Chinese SM5 battle HUD. Leave the native map and morale gauge intact.

Both views use the same 300 soldier dots and 36 officer rings. SM5 rewrites their
colour, position and active count each frame, but keeps each sprite's texture
coordinates. Select its transparent corner for an unseen contact, restore the
original rectangle when that slot changes sides, becomes visible or goes idle.
"""
import ctypes as ct
from math import isfinite
from struct import Struct,pack,unpack_from
from independent import writable
from orders import writebytes,Z
from vision import last_commander, public_commander

FIRST=0x188
SPRITE=Struct('<III16sI4fI')
COUNTS=FIRST+336*SPRITE.size
SIZE=COUNTS+12
UV=(pack('<4f',126/128,33/256,127/128,37/256),
    pack('<4f',127/128,33/256,1.,37/256))
# Centre of the first transparent texel of the round soldier dot.
CORNER=pack('<4f',*((1008.5/1024,66.5/512)*2))
DOTS=0x721220
HUD=0x75d5b8

def word(b,p):
    v=b.read(p,4)
    return unpack_from('<I',v)[0] if len(v)==4 else 0

def view(data):
    """Convert one sprite centre in the game's 1280x720 HUD into map squares."""
    zoom=unpack_from('<I',data,12)[0]
    if zoom not in (0,1):return
    scale,w,h,left,top=unpack_from('<5f',data,0x70)
    if not (.0005<scale<.02 and 75<=w<=460 and 75<=h<=460 and
            0<=left<left+w<=1281 and 0<=top<top+h<=721):return
    if not zoom:
        return lambda x,z:((x-left)/(1000*scale),(z-top)/(1000*scale))
    # Use the three terrain texture corners and screen corners. This accounts
    # for heading, not just distance from the player, when the radar rotates.
    u,v,r,s,t,q=unpack_from('<6f',data,0xc4)
    l,y,end,_,_,bottom=unpack_from('<6f',data,0xf4)
    u0,v0,u1,v1=unpack_from('<4f',data,0x44)
    if not (0<=l<end<=1281 and 0<=y<bottom<=721 and 0<=u0<u1<=1 and 0<=v0<v1<=1
            and .000001<abs((r-u)*(q-v)-(s-v)*(t-u))<.25):return
    sx,sz=w/(1000*scale*(u1-u0)),h/(1000*scale*(v1-v0))
    def world(x,z):
        a,b=(x-l)/(end-l),(z-y)/(bottom-y)
        return ((u-u0+a*(r-u)+b*(t-u))*sx,(v-v0+a*(s-v)+b*(q-v))*sz)
    return world

def zoom_point(data,point):
    """Project a map point into the rotating radar and return its HUD bounds."""
    if not (isinstance(point,(list,tuple)) and len(point)==2 and
            all(type(v) in (int,float) and 0<=v<=96 for v in point)):return
    try:
        header=memoryview(data).cast('B')
    except (TypeError,ValueError):return
    if len(header)<0x10c or unpack_from('<I',header,12)[0]!=1:return
    world=view(header)
    if world is None:return
    left,top,right,_,_,bottom=unpack_from('<6f',header,0xf4)
    # Invert the same two terrain axes used to identify native contacts.
    x,z=world(left,top)
    rx,rz=world(right,top)
    bx,bz=world(left,bottom)
    ux,uz=rx-x,rz-z
    vx,vz=bx-x,bz-z
    det=ux*vz-uz*vx
    if not det or not isfinite(det):return
    dx,dz=point[0]-x,point[1]-z
    a,b=(dx*vz-dz*vx)/det,(ux*dz-uz*dx)/det
    # Single-precision terrain corners can put an edge slightly beyond 1.
    if not (-1e-6<=a<=1+1e-6 and -1e-6<=b<=1+1e-6):return
    px=left+min(1,max(0,a))*(right-left)
    py=top+min(1,max(0,b))*(bottom-top)
    return px,py,left,top,right,bottom

def closest(rows,point):
    x,z=point
    return min(rows,key=lambda q:(q.x-x)**2+(q.z-z)**2,default=None)

def roster(sight):
    # Unambiguous contacts determine colours for this frame. Yellow Turbans
    # and Guandu do not assign the same colours to teams 0 and 1.
    buckets={}
    if sight:
        for group in sight.units.values():
            for q in group:
                buckets.setdefault((int(q.x),int(q.z)),[]).append(q)
    return buckets

def contacts(buckets,p,zoom):
    x,z=p
    r=1 if not zoom else 2
    return [q for a in range(int(x)-r,int(x)+r+1) for c in range(int(z)-r,int(z)+r+1)
            for q in buckets.get((a,c),()) if (q.x-x)**2+(q.z-z)**2<=(2.25 if zoom else .25)]

def supply_points(ctrl,side):
    """Only show the selected team's latest departures, never the opposing routes."""
    # Controller.tick already validates the process, battlefield and scenario.
    state=getattr(ctrl,'status',{})
    frame=getattr(ctrl,'frame',0)
    supply=state.get('supply') or {}
    if (not frame or not supply.get('physical') or not supply.get('marches') or not state.get('enabled',True)
            or any(not stamp or abs(frame-stamp)>60 for stamp in
                   (state.get('frame'),supply.get('frame',frame)))
            or getattr(ctrl,'token',None)!=state.get('token')):return ()
    from factions import three_way,native_side
    three=three_way(getattr(ctrl,'b',None))
    return tuple((m['count'],m['owner'],(m['x'],m['z'])) for m in supply['marches']
                 if (native_side(m['owner']) if three else m['team'])==side
                 and m['count']>0 and 0<m['x']<96 and 0<m['z']<96)

def seen_by(sight,side,q,ctrl=None,*,owner=None):
    """The selected army must see a scout itself, even in a three-way fight."""
    if owner is None:owner=getattr(q,'owner',None)
    if last_commander(sight,owner,side) is q and (
            ctrl is None or public_commander(ctrl,owner,side) is q):
        return q
    if ctrl is not None and owner in ctrl.hidden:return None
    point=(q.x,q.z)
    if len(getattr(sight,'sides',()))>2:
        return sight.spotted(q.team,point,q.y,observer_side=side)
    return sight.spotted(q.team,point,q.y)

def decisions(data,ctrl,side,world):
    a,b,n=unpack_from('<3I',data,COUNTS)
    if a+b>300 or n>36:return
    zoom=unpack_from('<I',data,12)[0]
    buckets=roster(ctrl.sight)
    # Leaderless reserves have a native soldier sprite, but are not scouts.
    # Let an isolated allied sprite keep its own texture even when no other
    # squad of this colour is on the radar. Never create sight or hide a foe.
    reserves=supply_points(ctrl,side)
    rows=[]
    votes={}
    for i in (*range(a+b),*range(300,300+n)):
        k=FIRST+i*SPRITE.size
        kind,style,texture,uv,color,l,t,r,bottom,_=SPRITE.unpack_from(data,k)
        if kind!=DOTS or style!=0x300000 or not texture or uv not in (UV[i>=300],CORNER):continue
        if not (0<r-l<=64 and 0<bottom-t<=64 and 0<l<1280 and 0<t<720):continue
        p=world((l+r)*.5,(t+bottom)*.5)
        if not all(isfinite(v) and -2<v<98 for v in p):continue
        group=contacts(buckets,p,zoom)
        color&=0xffffff # radar edge fades change alpha continuously
        near=closest(group,p)
        if near and all(q.team==near.team for q in group):
            tally=votes.setdefault(color,{})
            tally[near.team]=tally.get(near.team,0)+1
        rows.append((i,p,color,group))
    teams={}
    for colour,tally in votes.items():
        winner=max(tally,key=tally.get)
        if sum(v==tally[winner] for v in tally.values())==1:teams[colour]=winner
    hidden=set()
    covered=set()
    seen={}
    for i,p,color,group in rows:
        team=teams.get(color)
        q=closest([q for q in group if q.team==team],p) if team is not None else closest(group,p)
        if q is not None:team=q.team
        if team==side:
            visible=True
        elif team is None and i<300 and reserves:
            visible=any((x-p[0])**2+(z-p[1])**2<=(2.25 if zoom else .25)
                        for _,_,(x,z) in reserves)
        elif not q:
            visible=False
        else:
            # A single visible scout does not expose the officer or other
            # squads across a wall. Include retreating targets and garrisons.
            if q.slot not in seen:
                seen[q.slot]=bool(seen_by(ctrl.sight,side,q,ctrl))
            visible=seen[q.slot]
        if not visible:hidden.add(i)
        elif i>=300 and q and not q.sub:covered.add(q.owner)
    return hidden,covered

class NativeFog:
    def __init__(self):
        self.bound=None
        self.owned=set()
        self.covered=set()
    def release(self):
        if self.bound and self.owned:
            game,root,hud=self.bound
            if getattr(game,'h',None):self.apply(game,root,hud,None)
        self.covered.clear()
    def update(self,game,ctrl,side):
        root=word(game,HUD)
        hud=word(game,root+16) if root>=0x1000000 else 0
        if self.bound!=(game,root,hud):
            self.owned.clear()
            self.covered.clear()
            self.bound=(game,root,hud)
        if hud<0x1000000 or word(game,root+4)!=1:return
        self.apply(game,root,hud,(ctrl,side))
    def apply(self,game,root,hud,args):
        if word(game,HUD)!=root or word(game,root+16)!=hud:return
        data=game.read(hud,SIZE)
        if (len(data)!=SIZE or unpack_from('<II',data)!=(root,0)
                or unpack_from('<I',data,FIRST)[0]!=DOTS
                or unpack_from('<I',data,FIRST+300*52)[0]!=DOTS):return
        world=view(data)
        result=decisions(data,*args,world) if args and world else None
        hide,self.covered=result if result is not None else (set(),set())
        # Reconstruct ownership after a menu restart, but only for the exact
        # replacement used here. Never restore anything over a changed UV.
        self.owned={i for i in range(336) if data.startswith(CORNER,FIRST+i*52+12)}
        changes=self.owned^hide
        if not changes or not writable(game,hud+FIRST,COUNTS-FIRST) or not game.current():return
        for i in sorted(changes):
            off=FIRST+i*52
            normal=UV[i>=300]
            old,new=(normal,CORNER) if i in hide else (CORNER,normal)
            addr=hud+off
            prefix=data[off:off+12]
            if (unpack_from('<II',prefix)!=(DOTS,0x300000) or not data.startswith(old,off+12)
                    or word(game,HUD)!=root or word(game,root+16)!=hud
                    or game.read(hud,16)!=data[:16]):return
            if game.read(addr,28)!=prefix+old:continue
            size=Z()
            if writebytes(game.h,addr+12,new,len(new),ct.byref(size)) and size.value==len(new):
                if i in hide:self.owned.add(i)
                else:self.owned.discard(i)
