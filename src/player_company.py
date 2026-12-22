"""Translate the player's editor list into ordinary, independently targetable troops.

Never enlarge player record 465 or borrow its actor. The native order we use
for each follower is the same escort order as 虎牢關 event 55.
"""
from campaign import ROLES, SQUADS, FIELD_SQUADS, DEPUTY_NAMES


def change(plan, cmd):
    from deployment import check, SQUAD_CAPS
    check(len(cmd)==3 and type(cmd[1]) is int and cmd[1]==0 and type(cmd[2]) is list,
          '玩家部隊設定錯誤')
    old={r for r,_,_ in plan.player if r in ROLES}
    names=set()
    for item in cmd[2]:
        check(type(item) is list and len(item)==3 and all(type(i) is int for i in item),
              '玩家部隊資料不符')
        role,k,n=item
        check(role==-1 or role in ROLES or role in DEPUTY_NAMES,'沒有這位副將')
        check(k in FIELD_SQUADS and int(role==-1)<=n<=SQUAD_CAPS[k],'玩家部隊兵種或人數超出上限')
        if role in ROLES:
            check(role not in names and (role not in plan.occupied or role in old),'此武將已在劇本中')
            names.add(role)
    plan.occupied.difference_update(old)
    plan.occupied.update(names)
    plan.appearance_order[:]=[i for i in plan.appearance_order if i not in old-names]
    for r,_,_ in cmd[2]:
        if r in names and r<41 and r not in plan.original_roles and r not in plan.appearance_order:
            plan.appearance_order.append(r)
    plan.player=[list(row) for row in cmd[2]]


def groups(rows):
    """Named or anonymous deputies lead, including when the first edit was soldiers."""
    parts=[]
    for role,kind,count in rows:
        _,soldier,typ,cap=SQUADS[kind]
        if role!=-1:
            if count==0:
                parts.append((role,1,1))
                continue
            take=min(count,cap-1)
            parts.append((role,typ,take+1))
            count-=take
        while count>0:
            parts.append((soldier,typ,min(count,cap)))
            count-=cap
    return sorted(parts,key=lambda x:x[0] not in ROLES and x[0] not in DEPUTY_NAMES)


def limit(plan,role,preset,j=None):
    from deployment import SQUAD_CAPS
    if (type(preset) is not int or preset not in FIELD_SQUADS or type(role) is not int or
            j is not None and (type(j) is not int or not 0<=j<len(plan.player))):
        return -1
    key=('player',role,preset,j)
    if key not in plan._space:
        rows=list(plan.player)
        if j is None:
            j=len(rows)
            rows.append(None)
        # A new physical group starts only at a template boundary.
        cap=SQUADS[preset][3]
        upper=SQUAD_CAPS[preset]
        while upper>=int(role==-1):
            rows[j]=[role,preset,upper]
            try:
                plan.changed(['player',0,rows])
                break
            except ValueError:
                upper=((upper+int(role!=-1)-1)//cap)*cap-int(role!=-1)
        plan._space[key]=upper if upper>=int(role==-1) else -1
    return plan._space[key]


def install(plan, parts):
    """Use the existing stage-load split. Runtime children never take an editor row."""
    from deployment import Row, SIZES, WALLS, check, next_member
    if not parts:return
    check(len(parts)<=8,'玩家部隊最多可用八個實體小隊，請減少人數')
    x,z=(n//10 for n in plan.rows[0][9:11])
    used={(row[9]//10,row[10]//10) for row in plan.field if row[1]>=0}
    spots=[p for p in plan.neighbors(x,z) if p not in used and not plan.reserved_post(*p)]
    # SM5 can replace an entire native row when the player selects its hero.
    # Split over ordinary loaders before borrowing a playable one, subject
    # to real support slots and the space needed for the gate defenders.
    slots=plan.available_slots()
    limit=min(len(slots),len(spots),1 if plan.scene.index==202 else len(parts))
    gates=len(WALLS.get(plan.scene.index,()))
    hosts=[i for i,r in enumerate(plan.staged) if plan.host(i,r,0)]
    room={i:(30-next_member(plan.staged[i]))//2 for i in hosts}
    safe=[i for i in hosts if plan.staged[i][12]>=41]
    def fits(options):
        return sum(sorted((room[i] for i in options),reverse=True)[:limit])>=len(parts)
    if fits(safe) and sum(room[i] for i in safe)>=len(parts)+gates:
        hosts=safe
    check(slots,'本關隨軍位置已滿，請先釋放一個擴充位置')
    check(spots,'玩家起點附近沒有空位')
    check(fits(hosts) and sum(room.values())>=len(parts)+gates,
          '友軍編隊空間不足，請減少玩家部隊人數')
    while parts:
        def rank(i):
            r=plan.staged[i]
            return room[i]<len(parts), r[12]<41, i in plan.scene.commanders, -room[i], i
        # A smaller loader may strand the tail on a map with one slot left.
        other_space=sum(sorted((room[i] for i in hosts),reverse=True)[:limit-1])
        h=min((i for i in hosts if room[i]+other_space>=len(parts)),key=rank)
        hosts.remove(h)
        limit-=1
        host=plan.staged[h]
        start=next_member(host)
        n=min(room[h],len(parts))
        a,b=spots.pop(0)
        escort=slots.pop()
        r=Row([-1,0,-1,-1,-1,3,0,1,0,a*10+5,b*10+5,plan.rows[0][11]]+[-1]*20)
        for j,(role,kind,count) in enumerate(parts[:n]):
            r[12+2*j:14+2*j]=[role,kind]
            if count<SIZES[kind]:r.sizes[j]=count
        host[start:start+2*n]=r[12:12+2*n]
        plan.field[escort]=r
        plan.bindings[escort]=(h,(start-12)//2,n)
        plan.linked[escort]=0
        parts=parts[n:]


def playable_hosts(plan):
    """Heroes whose selection as P1 could replace a required loading row."""
    if not plan.player:return set()
    from copy import copy
    from deployment import WALLS
    if plan.scene.index in WALLS and not plan.wall:
        # stage_walls replaces the staged table on its owner. Leave the
        # editor plan pristine so that saving a preview cannot add guards.
        plan=copy(plan)
        plan.stage_walls()
    hosts={binding[0] for binding in (*plan.bindings.values(),*plan.wall.values())}
    return {plan.staged[h][12] for h in hosts
            if plan.staged[h][1]==0 and 0<=plan.staged[h][12]<41}


def active_owner(b):
    """SM5 can use a native officer slot instead of zero for the human."""
    from struct import unpack
    sc=b.scene
    if b.read(0x7b5898+0x1f0,4)!=b'\1\0\0\0':return
    pair=b.read(0x7b5898+0x98,8)
    if not pair or len(pair)!=8:return
    owner,slot=unpack('<II',pair)
    if owner>=36 or slot>=300:return
    record=b.read(b.roster+owner*248+32,40)
    group=b.read(b.roster-0x2b8+0x5020+616*slot+24,48)
    if not record or len(record)!=40 or not group or len(group)!=48:return
    identity,_,side,_,role,_,_,_,_,flags=unpack('<10I',record)
    unit=unpack('<12I',group)
    if (identity==owner and role==465 and flags and not flags&7 and
            (not side or sc.index==200 and side==2) and
            (unit[0],unit[6],unit[11])==(slot,465,owner) and
            b.read(0x7b5898+0x98,8)==pair):
        return owner


def player_target(b,i):
    """Validate the original owner, current faction and player for every order."""
    sc=b.scene
    if (getattr(sc,'linked',{}).get(i)!=0 or getattr(sc,'escorts',{}).get(i)!=0 or
            i not in sc.extra or i not in b.units or b.roles.get(i)!=sc.roster[i][12] or
            sc.roster[i][1]!=0):return
    return active_owner(b)


def resume(c):
    """Rejoin after forced movement or a native script replaces the escort order."""
    from struct import unpack
    b=c.b
    children=getattr(c,'player_followers',())
    if not children or c.frame<getattr(c,'player_review',0) or not c.frame:return
    c.player_review=c.frame+120
    base=b.roster-0x2b8-0x34fa0
    if b.read(0x75d498,4)!=base.to_bytes(4,'little'):return
    for i in children:
        if i in c.assignments or i in c.stagger or i in c.controls or i in c.busy or i in c.retiring:continue
        who=player_target(b,i)
        if who is None:continue
        state=b.read(base+144*i+88,36)
        if not state or len(state)!=36:continue
        row=unpack('<9I',state)
        if row[0]!=i or not row[8]&1 or (row[5]==7 and row[2]==who):continue
        # Do not interrupt combat for a repeated order at close quarters.
        xy=b.units.get(0) or b.units.get(who)
        if xy and sum((a-z)**2 for a,z in zip(xy,b.units[i]))<=2.5**2:continue
        c.assignments[i]=0
