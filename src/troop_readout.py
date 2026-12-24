"""Read the panel's frozen deployment or its current field sample. No extra polling."""
from campaign import ROLES,DEPUTY_NAMES,SQUADS,squad_label,name as officer_name

def borrowed_slots(scene,i):
    # The loader borrows empty suffixes for other owners and gate guards.
    borrowed=set()
    for bindings in (getattr(scene,"extra",{}),getattr(scene,'wall',{})):
        for owner,start,length,*_ in bindings.values():
            if owner==i:borrowed.update(range(start,start+length))
    return borrowed

def opening_row(scene,i):
    from deployment import Row
    source=scene.roster.get(i)
    if not source or len(source)!=32:return None
    row=Row(source)
    counts=getattr(scene,'counts',{})
    row.sizes={k:counts[i,k] for k in range(10) if (i,k) in counts}
    return row

def opening(scene,i):
    from deployment import soldiers
    row=opening_row(scene,i)
    if row is None:return None
    borrowed=borrowed_slots(scene,i)
    return sum(soldiers(row,k) for k in range(10) if k not in borrowed)

def read(panel,i):
    b,c=panel.game,panel.ai
    if i is None or (i not in b.units and i not in c.hidden):return None,None
    role=b.roles.get(i)
    post=c.posture(i)
    hp=post.get('officer_hp')
    if hp is None and panel.side and b.frame:
        status=c.status
        if (c.token and status.get('token')==c.token and
                abs(b.frame-status.get('frame',-1000))<=60):
            units=status.get('war',{}).get('units',{})
            unit=units.get(str(i),units.get(i,{}))
            if unit.get('role')==role and unit.get('command_side',panel.side)==panel.side:hp=unit.get('hp')
    if (role not in ROLES and role not in DEPUTY_NAMES or
            not isinstance(hp,(float,int)) or not 0<=hp<=1000):hp=None
    def count(j):
        if not b.frame:return opening(b.scene,j)
        return (post if j==i else c.posture(j)).get('soldiers')
    total=count(i)
    # Packed overflow belongs to the same command. Independent escorts
    # have their own buttons, even when they share a destination.
    for child,parent in getattr(b.scene,'linked',{}).items():
        if parent!=i or total is None or child not in b.units:continue
        if c.side(child)!=c.side(i):continue
        n=count(child)
        total=None if n is None else total+n
    return hp,total

def percentage(hp):
    return '—' if hp is None else f'{hp/10:.1f}%'

def health_colour(hp):
    return '#72dfc5' if hp is None or hp>600 else '#f2c66b' if hp>300 else '#ff867a'

def paint(m,x,y,w,h,label,name,values,badge,active,colour):
    hp,count=values
    mid=y+(h-2)/2
    end=x+w-4
    left=x+(17 if badge is not None else 4)
    tint=health_colour(hp)
    right=end-35
    note=''
    if hp is not None:
        m.box(x+2,y+h-3,w-4,2,'#152429')
        if hp:m.box(x+2,y+h-3,max(1,round((w-4)*hp/1000)),2,tint)
        note='<1%' if 0<hp<10 else f'{int(hp/10)}%'
    if label!=name:
        note=label[len(name):].strip().replace('秒','').replace('撤備','撤')
        tint='#dcbaff'
        if len(note)>3 and len(name)>2:note=note[:1]+''.join(c for c in note if c.isdigit())
    room=right-left
    if note:room-=max(25,len(note)*10) if '%' not in note else 29
    if room<11*len(name) and '%' in note:note='';room=right-left
    size=max(10,min(13,room//max(1,len(name))))
    if len(name)*size>room:name=name[:max(1,room//size-1)]+'…'
    m.text(left,mid,name,size,colour,active)
    if note:m.text(right,mid,note,10 if len(note)>3 else 11,tint,True,'e')
    m.text(end,mid,'—' if count is None else f'{count}兵',11,'#e3eee9',False,'e')


def field_sample(panel):
    b,c=panel.game,panel.ai
    scene=b.scene
    if not b.frame:return {}
    current=getattr(c,"status",{}) or {}
    fresh=(getattr(c,"token",None) and c.token==current.get('token') and
           abs(b.frame-current.get('frame',-1000))<=60 and
           current.get('scenario',getattr(scene,'index',None))==getattr(scene,'index',None))
    return current if fresh else {}

def match_team(panel,row):
    # Skill packets can still use the two combat teams. Resolve membership
    # by the actual command owner before accepting shared-team data.
    if getattr(panel,'three_armies',False):
        from factions import tactical_side,native_side
        return (native_side(row.get('owner'))==panel.side==row.get('command_side',panel.side)
                and row.get('team') in (panel.side,tactical_side(panel.side)))
    return row.get('team')==panel.side

def player_owners(panel):
    """Use the loaded scene, never the editable deployment or player marker."""
    if panel.side!=0:return ()
    sc=panel.game.scene
    return tuple(i for i,parent in getattr(sc,'linked',{}).items()
                 if parent==0 and i in sc.extra and i in sc.roster and sc.roster[i][1]==0)

def player_groups(panel,owners):
    """Opening physical squads, grouped by the owner of each live soldier total."""
    from deployment import soldiers
    b,c=panel.game,panel.ai
    sample=field_sample(panel)
    attached=deputies(panel,owners) if sample else {}
    recovery=sample.get('recovery',{})
    kinds={kind:squad_label(j) for j,(_,_,kind,_) in enumerate(SQUADS)}
    result=[]
    for i in owners:
        row=opening_row(b.scene,i)
        if row is None:continue
        head=row[12]
        present=i in b.units and b.roles.get(i)==head and c.side(i)==0
        # A recycled slot or an old skill report cannot donate HP or soldiers.
        hp,count=read(panel,i) if present and sample else (None,None)
        members=dict(attached.get(i,())) if present else {}
        squads=[]
        for sub,role in enumerate(row[12::2]):
            if role<0:continue
            health=members.get(role) if sub else hp
            if sub and present and role in DEPUTY_NAMES:
                # Anonymous deputies have no skill packet. Recovery identifies
                # each by team, owner, named chief (or -1), subslot and type.
                chief=head if head in ROLES else -1
                v=recovery.get(f'D/0/{i}/{chief}/{sub}/{role}',{}).get('hp')
                if type(v) in (int,float) and 0<=v<=100:health=round(v*10,2)
            label=officer_name(role) if role in ROLES else DEPUTY_NAMES.get(role,'—')
            squads.append((label,health,kinds.get(row[13+2*sub],'—'),soldiers(row,sub)))
        if squads:result.append((squads,count,present))
    return result

def paint_player(m,owners):
    """At most eight physical squads. The live sample counts by formation."""
    groups=player_groups(m,owners)
    opening_total=sum(n for squads,_,_ in groups for _,_,_,n in squads)
    total=sum(n or 0 for _,n,_ in groups)
    ready=all(n is not None or not present for _,n,present in groups)
    live=bool(m.game.frame)
    status=f'現有 {total} 兵　' if live and ready else ''
    m.text(382,21,status+f'開戰 {opening_total} 兵',13,'#faf3df',True,'e')
    m.box(11,43,499,29,'#20333a')
    for x,label in ((36,'隊'),(102,'副將'),(192,'體力'),(274,'兵種'),(360,'開戰兵力'),(451,'本隊現有')):
        m.text(x,57,label,12,'#a3bab9',True,'center')
    y=75
    for idx,(squads,count,present) in enumerate(groups,1):
        height=36*len(squads)
        m.box(11,y,499,height-3,'#172b31' if idx%2 else '#1e3637')
        m.box(11,y,3,height-3,'#80d5bf' if idx%2 else '#e7c686')
        m.text(36,y+(height-3)/2,str(idx),13,'#a3bab9',True,'center')
        amount='—' if not live else '未在場' if not present else '同步中' if count is None else f'{count} 兵'
        m.text(451,y+(height-3)/2,amount,13,'#80d5bf' if present else '#a3bab9',True,'center')
        for name,hp,kind,start in squads:
            m.text(102,y+16,name,13,'#faf3df',True,'center')
            m.text(192,y+16,percentage(hp),12,health_colour(hp) if hp is not None else '#a3bab9',True,'center')
            m.text(274,y+16,kind,13,'#faf3df',False,'center')
            m.text(360,y+16,f'{start} 兵',13,'#faf3df',False,'center')
            y+=36
    m.text(17,383,'每列顯示一個小隊。現有兵力按隊合計，不含副將。',13,'#a3bab9')
    m.text(17,405,'副將體力以戰場回報為準。「—」表示暫無資料。',12,'#a3bab9')

def deputies(panel,owners):
    """Return named attached officers in formation order. Health uses tenths of a percent."""
    b,c=panel.game,panel.ai
    scene=b.scene
    if not b.frame:
        # The stage may pack an unrelated formation into the unused tail.
        result={}
        aliases=getattr(scene,'aliases',{})
        for i in owners:
            row=scene.roster.get(i)
            if not row or aliases.get(row[12],row[12])!=b.roles.get(i):continue
            used=borrowed_slots(scene,i)
            children=[(aliases.get(r,r),None) for k,r in enumerate(row[14::2],1)
                      if k not in used and aliases.get(r,r) in ROLES]
            if children:result[i]=children
        return result

    # Never use scene.parents (command chain), escorts or the chief's HP
    # to infer membership. Defections, newly arrived units and losses are live.
    current=field_sample(panel)
    rows=current.get('skills',{})
    recovery=current.get('recovery',{})
    officers=current.get('officers',{})
    members={}
    heads=set()
    for slot,r in rows.items():
        i=r.get('owner')
        if i not in owners or not match_team(panel,r):continue
        role=r.get('role')
        if not r.get('sub'):
            if role==b.roles.get(i):heads.add(i)
        elif role in ROLES:
            members.setdefault(i,{})[r['sub']]=(role,str(slot))
    scouts=getattr(getattr(c,'sight',None),'units',{})
    result={}
    for i in owners:
        if i not in b.units and i not in c.hidden:continue
        squad=scouts.get(i,())
        if i in heads:
            attached=members.get(i,{})
        elif any(not q.sub and q.team==panel.side and q.role==b.roles.get(i)
                 and q.officer_alive for q in squad):
            attached={q.sub:(q.role,str(q.slot)) for q in squad if q.sub and q.team==panel.side
                      and q.officer_alive and q.role in ROLES}
        else:continue
        for sub,(role,slot) in sorted(attached.items()):
            # Recovery is settled HP after damage, healing and redirection,
            # in percent. A stale or reused slot must not donate its HP.
            h=recovery.get(f'G/{role}',{})
            hp=None
            if str(h.get('slot'))==slot:
                v=h.get('hp')
                if type(v) in (int,float) and 0<=v<=100:hp=round(v*10,2)
            elif not h:
                raw=officers.get(f'{i}/{slot}')
                # Use the field mirror only for an off-camera officer, and
                # only if the current skill report owns this exact slot.
                if (raw and len(raw)>=4 and not raw[3] and i in heads
                        and type(raw[1]) in (int,float) and 0<=raw[1]<=1000):hp=raw[1]
            result.setdefault(i,[]).append((role,hp))
    return result

def columns(owners,members,rows=14):
    """Paginate whole formations. A native formation contains at most ten rows."""
    pages=[[]]
    used=0
    for i in owners:
        size=1+len(members.get(i,()))
        if used and used+size>rows:
            pages.append([])
            used=0
        pages[-1].append((i,used))
        used+=size
    return pages

def page_of(pages,i):
    return next((k for k,page in enumerate(pages) if any(j==i for j,_ in page)),0)

def paint_deputies(m,x,y,w,step,owner,members,active):
    """Inspect an officer while keeping the formation as the only order recipient."""
    enabled=owner in m.game.units or owner in m.ai.hidden
    for k,(role,hp) in enumerate(members,1):
        top=y+k*step
        mid=top+(step-3)/2
        bottom=top+step-1
        end=x+w-5
        hover=x<=m.mpos[0]<=x+w and top<=m.mpos[1]<=bottom
        viewed=m.deputy==(owner,m.game.roles.get(owner),role)
        bg='#324948' if viewed else '#274246' if hover and enabled else '#1e3637' if active else '#172b31'
        m.box(x+15,top,w-15,step-1,bg,'#83d9c7' if viewed else '')
        line='#d1ae68' if active else '#587c80'
        m.box(x+8,top-1,1,step if k<len(members) else mid-top+2,line)
        m.box(x+8,mid,6,1,line)
        tint=health_colour(hp) if hp is not None else '#90a8ad'
        label=officer_name(role)
        m.text(x+21,mid,label,min(12,48//max(1,len(label))),
               ('#aff5de' if viewed else '#c5dfdf') if enabled else '#829797',viewed)
        value='<0.1%' if hp is not None and 0<hp<1 else percentage(hp)
        m.text(end,mid,value,11,tint,False,'e')
        if hp is not None:
            m.box(x+20,bottom-3,w-25,2,'#102024')
            if hp:m.box(x+20,bottom-3,max(1,round((w-25)*hp/1000)),2,tint)
        bounds=(x,top,x+w,bottom)
        if enabled:
            m.handlers.append((*bounds,lambda a,b,i=owner,r=role:m.inspect_deputy(i,r)))
        else:m.disabled_buttons.append(bounds)

