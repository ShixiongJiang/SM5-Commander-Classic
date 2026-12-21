"""Shared canvas symbols for the commander and adviser, independent of fonts."""
COLOURS=('#f8cc72','#95ceff')
TITLES=('主將','軍師')
INK='#101f24'


def symbol(canvas,x,y,role):
    """A standard and a folding fan, both 11 pixels high."""
    colour=COLOURS[role]
    if role==0:
        canvas.create_line(x-4,y+5,x-4,y-5,fill=colour,width=2)
        canvas.create_line(x-3,y-3,x+5,y-3,fill=colour,width=4)
        canvas.create_line(x-3,y,x+2,y,fill=colour,width=2)
    else:
        for dx,dy in ((-5,-2),(-3,-4),(0,-5),(3,-4),(5,-2)):
            canvas.create_line(x,y+4,x+dx,y+dy,fill=colour,width=2)
        canvas.create_line(x-2,y+2,x+2,y+2,fill=INK)


def legend(host,x,y,pair,lookup,gap):
    for role,slot in enumerate(pair):
        left=x+role*gap
        symbol(host.cv,left,y,role)
        label=lookup(slot) if slot is not None else '無'
        if len(label)>4:label=label[:3]+'…'
        host.text(left+10,y,TITLES[role]+' '+label,11,COLOURS[role],True)


def badges(canvas,roles,visible,bounds):
    """Only annotate already drawn positions. Never request hidden positions."""
    left,top,right,bottom=bounds
    placed=[]
    for pair in roles.values():
        for role,slot in enumerate(pair):
            if slot is None or slot not in visible:continue
            x,y=visible[slot]
            # Prefer directly above the dot. In a crowd try the other sides
            # first so two officers in the same tile keep distinct symbols.
            options=[]
            for dx,dy in ((0,-13),(0,13),(13,0),(-13,0),(12,-12),(-12,-12),(12,12),(-12,12)):
                a,b=round(x+dx),round(y+dy)
                if not (left+6<=a<=right-6 and top+6<=b<=bottom-6):continue
                overlaps=sum(abs(u-a)<14 and abs(v-b)<14 for u,v in placed)
                dots=sum(abs(u-a)<10 and abs(v-b)<10 for u,v in visible.values())
                options.append(((overlaps,dots),(a,b)))
                if not overlaps and not dots:break
            if not options:continue
            a,b=min(options,key=lambda p:p[0])[1]
            placed.append((a,b))
            canvas.create_line((a+x)/2,(b+y)/2,a,b,fill=COLOURS[role])
            canvas.create_rectangle(a-6,b-6,a+6,b+6,fill=INK,outline='')
            symbol(canvas,a,b,role)
