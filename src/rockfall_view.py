"""Visuals for prepared 落石. No attack requests, hit tests or combat writes."""
from math import cos, sin, tau, sqrt, isfinite
from struct import unpack_from
from map_markers import PassiveLayer, pause_open, word


def camera(game):
    """Read the TC renderer's current world-to-clip transform, including follow view."""
    root=word(game,0x75d5f4)
    if root<0x1000000:return
    scene=word(game,root+4)
    if scene<0x1000000 or word(game,scene)!=0x6e6764:return
    view=game.read(scene+0x1f0,0x144)
    if len(view)!=0x144 or unpack_from('<I',view)[0]!=0x6e6f50:return
    m=unpack_from('<16f',view,0xf4)
    near,far,fov,aspect=unpack_from('<4f',view,0x134)
    if (not 1<=near<far<=100000 or not .2<fov<2.5 or not 1<=aspect<=3
            or not all(map(isfinite,m)) or abs(sum(a*a for a in m[3:12:4])-1)>.01
            or word(game,root+4)!=scene or word(game,0x75d5f4)!=root):return
    return m


def project(m,w,h,x,y,z):
    depth=m[3]*x+m[7]*y+m[11]*z+m[15]
    if depth<185:return
    clip=m[2]*x+m[6]*y+m[10]*z+m[14]
    if 0<=clip<=depth:
        u=(m[0]*x+m[4]*y+m[8]*z+m[12])/depth
        v=(m[1]*x+m[5]*y+m[9]*z+m[13])/depth
        if abs(u)<4 and abs(v)<4:return (1+u)*w*.5,(1-v)*h*.5,depth


# Two staggered rings and split caps. Rotate the irregular hull in world
# space so the lighting and silhouette change naturally as the rock falls.
SHAPE=[(0.,1.03,.09),(-.17,-.86,-.07)]
FACES=[]
for i in range(5):
    a=tau*i/5
    SHAPE.extend(((.88*cos(a),.46+.16*sin(a*2),.9*sin(a)),
                  (1.03*cos(a+.59),-.38+.14*cos(2*a),.99*sin(a+.59))))
    j,k=2+2*i,2+2*((i+1)%5)
    FACES.extend(((0,k,j),(j,k,j+1),(j+1,k,k+1),(1,j+1,k+1)))


def hull(m,w,h,x,y,z,r,spin,angle):
    ca,sa,cb,sb=cos(spin),sin(spin),cos(angle),sin(angle)
    vertices=[]
    for u,v,t in SHAPE:
        a,b=u*ca-v*sa,u*sa+v*ca
        vertices.append((x+r*(a*cb+t*sb),y+r*b,z+r*(t*cb-a*sb)))
    screen=[project(m,w,h,*p) for p in vertices]
    if None in screen:return
    for i,j,k in FACES:
        (u,v,s),(U,V,S),(l,t,T)=screen[i],screen[j],screen[k]
        if (U-u)*(t-v)-(V-v)*(l-u)>=0:continue
        if min(u,U,l)>w or max(u,U,l)<0 or min(v,V,t)>h or max(v,V,t)<0:continue
        p=vertices[i]
        ax,ay,az=(a-b for a,b in zip(vertices[j],p))
        bx,by,bz=(a-b for a,b in zip(vertices[k],p))
        nx,ny,nz=ay*bz-az*by,az*bx-ax*bz,ax*by-ay*bx
        light=(.35*nx+.82*ny-.44*nz)/sqrt(nx*nx+ny*ny+nz*nz)
        c=round(76+34*light+45*max(0.,light))+i%4*4
        yield (s+S+T)/3,'#%02x%02x%02x'%(c+9,c+1,c-10),(u,v,U,V,l,t)


def debris(m,w,h,x,y,z,r,t,seed):
    # Fragments leave the contact point and fall back under gravity.
    for j in range(12):
        a=seed+j*2.4
        dx=(.6+t*(2.3+j%4))*r
        dy=r*((3.2+j%3)*t-10*t*t)
        if dy<0:continue
        p=project(m,w,h,x+cos(a)*dx,y+dy,z+sin(a)*dx)
        if not p:continue
        u,v,d=p
        if not (0<=u<w and 0<=v<h):continue
        size=min(h*.024,h*r/d*(.2+.045*(j%4))*(1-1.7*t))
        if size<1:continue
        color=('#a18b73','#554a3d','#dfc697','#c6ae8d')[j%4]
        yield d,color,(u-size,v,u,v-size,u+size,v-size*.25,u+.2*size,v+.7*size)


def polygons(m,w,h,row,frame):
    """One stream of falling boulders per actual trap, tied to its battle clock."""
    start,end=row['started'],row['end']
    if not start<=frame<end or not row.get('rock_at'):return
    x,y,z=row['rock_at']
    seed=row['owner']*7+start
    radius=row['radius']
    # The first strike is already airborne when the trap is revealed.
    for i in range(0,end-start,18):
        t=(frame-start-i-14)/60
        if t<-.78:break
        if t>.55:continue
        a=(seed+i)*2.39996
        spread=0 if not i else radius*(.24+.41*abs(sin(1.27*a)))
        u,v=x+cos(a)*spread,z+sin(a)*spread
        r=102+28*sin(a*.43)
        if t<0:
            height=1780*(.78**2-(.78+t)**2)
            yield from hull(m,w,h,u+t*135*sin(a),y+r+height,v+t*135*cos(a),
                            r,a+4.1*t,a*.7+t)
        else:
            yield from debris(m,w,h,u,y+r*.32,v,r,t,a)
            if t<.22:
                yield from hull(m,w,h,u+80*t,y+r*(1-t/.22),v+120*t,r,a+t,a*.7)


class Rockfall(PassiveLayer):
    """Same click-through, color-keyed layer as the battle radar and OBS relay."""
    timer=None
    last=None

    def clear(self):
        if self.bounds is not None:
            self.window.withdraw()
            self.bounds=None
            self.cv.delete('all')

    def hide(self):
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.timer=None
        self.last=None
        self.clear()

    def show(self,game,ctrl,rect):
        self.context=game,ctrl,rect
        if self.timer is None:self.animate()

    def animate(self):
        self.timer=None
        game,ctrl,rect=self.context
        state=ctrl.status
        frame=word(game,0x768110)
        if (not frame or not ctrl.token or state.get('token')!=ctrl.token
                or abs(frame-state.get('frame',0))>60 or pause_open(game)):
            return self.hide()
        rows=[r for r in state.get('trap_effects',{}).values()
              if r.get('rock_at') and r['started']<=frame<r['end']]
        if not rows:return self.hide()
        stamp=(ctrl.token,frame,rect)
        if stamp!=self.last:
            self.last=stamp
            left,top,w,h=rect
            m=camera(game)
            pieces=sorted((p for r in rows for p in polygons(m,w,h,r,frame)),
                          reverse=True) if m else []
            if not pieces:self.clear()
            else:
                # Leave the native gauges and battle text clear. A fixed canvas
                # avoids geometry changes and input focus shifts per boulder.
                margin=round(h*.105)
                self.cv.delete('all')
                for _,color,points in pieces:
                    coords=tuple(round(x)-(margin if i%2 else 0) for i,x in enumerate(points))
                    self.cv.create_polygon(*coords,fill=color,outline='')
                self.place((left,top+margin,w,h-2*margin))
        self.timer=self.window.after(24,self.animate)
