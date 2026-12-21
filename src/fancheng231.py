"""Native 樊城·蜀 water objective. The launcher stages and restores record 231."""
import scenario as sc

SIZE=26584
STOCK='27a73823123c32932b1bb5706c33fe6a2362fe996043803b5067736cf7c4f1c4'
LEGACY='f6418834b76da1434f51c450eeddba558d879b309ae9adb014d28ac220868153'
PATCHED='b2dbfd99eb6847383803beed78f28ade0d4ddcdd5e7b2858692bbf46fdb699af'
CUSTOM='1720c7062857712e4e63a2f04efad73516ed2a0e59b82e16b665cc1b86128dee'
HOLD_SECONDS=180
DEADLINE=12*60
BETRAY_AT=6*60
TIMER=6
# (29,13) is the original deployment of 全琮. The two approach areas
# flank this position on the same bank. These are not the northern fort.
CORE=(29,13)
NORTH=(CORE,(25,12),(32,14))
FLOOD_HAZARDS=((50,19),(60,19),(53,24),(59,24))

def area(grid,position):
    """Terrain node in the scenario grid, using map cells, not world units."""
    x,z=position
    if 0<=x<96 and 0<=z<96:return grid[int(z)*96+int(x)]

def controls(grid,forces):
    """The offline simulation shares the native event's three anchor cells."""
    zones={(side,area(grid,pos)) for side,pos in forces}
    return (0,area(grid,CORE)) in zones and not any((1,area(grid,p)) in zones for p in NORTH)

def _signature(raw):
    if isinstance(raw,(bytes,bytearray)) and len(raw)==SIZE:
        return sc.sha(raw[:200]+raw[4808:])

def _reserve(raw):
    row=sc.ints(raw[200+3*128:200+4*128])
    return row[1]==0 and row[6]==1 and row[12]==33

def is_patched(raw):
    key=_signature(raw)
    return key in (LEGACY,PATCHED) if key and _reserve(raw) else bool(key and key==CUSTOM)

def _condition(row,tests):
    # Preserve the existing selector and both original action streams.
    n=(row[3]-row[2])//4
    raw=sc.condition(*tests)
    for i in (3,5,7):row[i]+=4*(len(raw)-n)
    row[8:8+n]=raw

def _clock(t,op=3,timer=0):
    return [10,0,timer,t//60,t%60,op]

def _inside(side,pt,neg=0):
    return [160,neg,side,*pt,0,0]

def _recall(row):
    # Native event 58 still protects player-as-關平, already active or defeated
    # officers. Preserve the successful flood escort and the failure rescue.
    group,done,alive=sc.condition,sc.done,sc.alive
    success=group([90,0,2,40,1],done(44),done(28),alive(3),[100,0,2,3,80,3])
    failed=group(done(33),done(28,0),done(27,0),[80,0,3,1])
    _condition(row,[done(2,0),alive(2),group(success,failed,any_of=True)])

def _build(raw):
    parts=sc.split(bytes(raw))
    rows=[sc.ints(b) for b in sc.unlist(parts[5])]
    done,alive,group,event=sc.done,sc.alive,sc.condition,sc.event
    if len(rows)!=74 or sc.compile_events(rows)!=parts[5]:
        raise ValueError('Unknown Fan Castle event table')
    if _reserve(raw):_recall(rows[58])
    # Keep 關羽's opening voice but replace the outdated second instruction
    # and the six map pings with a native notice and the actual northern exit.
    rows[13]=event(2000,[alive(2)],[[30,2,0],[10,2,0],[290,*CORE],[0,0],[0,18]])
    # A surviving officer changes sides even if the other was defeated.
    # The shared two-speaker announcement must never play for a lone survivor.
    for event_id,slot in ((14,34),(15,35)):
        actions=[[250,slot,1],[260,slot,1,0],sc.attack(slot,2),[230,slot,3,1]]
        if slot==35:actions.append(sc.attack(19,2))
        rows[event_id]=event(6000,[done(27,0),alive(slot),_clock(BETRAY_AT)],actions)
    report=group(group(done(14),done(15)),group(done(28),done(14,0),done(15,0)),any_of=True)
    rows[30]=event(4000,[report],
                   [[30,34,0],[10,34,4],[30,35,0],[10,35,5],[30,34,0],[30,35,0],[0,3]],
                   ([done(15)],[[30,34,1],[30,35,1],[0,19]]))
    # e16 and e17 previously fed e30's two obsolete bookkeeping flags.
    # Use native area tests (242 e119/e125), and stop-clear-start timers
    # (213 e45/e46). Reset both the timer and the other event on loss.
    held=[_inside(0,CORE)]+[_inside(1,pt,1) for pt in NORTH]
    lost=group(_inside(0,CORE,1),*[_inside(1,pt) for pt in NORTH],any_of=True)
    pending=[done(27,0),done(33,0)]
    rows[16]=event(6000,[*pending,*held],[[100,TIMER],[110,TIMER],[90,TIMER],sc.reset(17)])
    rows[17]=event(6000,[*pending,done(16),lost],[[100,TIMER],[110,TIMER],sc.reset(16)])
    # At the exact deadline success has priority. 27 latches success even if
    # the player is still inside a flood exclusion area or speech is queued.
    ready=[alive(2),done(33,0),done(16),_clock(HOLD_SECONDS,3,TIMER),
           _clock(DEADLINE,1),*held]
    rows[27]=event(2003,ready,[[40,3,13],[10,2,2]],
                   ([done(2)],[[40,3,13],[10,2,2],sc.reveal(3),[30,3,0],[0,2]]))
    safe=[sc.at(x,y,neg=1) for x,y in FLOOD_HAZARDS]
    _condition(rows[28],[done(33,0),done(27),*safe])
    _condition(rows[33],[alive(2),done(27,0),done(28,0),_clock(DEADLINE,4)])
    messages=sc.unlist(parts[6])
    messages[0]=('00守住\x1bC4北口\x1bR３分鐘！').encode('cp950')+b'\0'
    block=sc.compile_events(rows)
    spare=len(parts[5])+len(parts[6])-len(block)-len(sc.enlist(messages))
    if spare<0:raise ValueError(f'Fancheng 231 overflow {-spare} bytes')
    messages[-1]+=bytes(spare)
    parts[5]=block
    parts[6]=sc.enlist(messages)
    # Update the original Traditional Chinese battlefield briefing in place.
    missions=sc.split(parts[10])
    desc=('奪取\x1bC4全琮\x1bR所在的北口。蜀軍須留守北口，並清除兩側通道的敵軍。'
          '連續守住３分鐘，水攻即成。敵軍進入或我軍離開，須重新計時。'
          '開戰１２分鐘仍未完成，水攻失敗。水攻前，糜芳、傅士仁將於第６分鐘倒戈。')
    info=desc.encode('cp950')+b'\0'
    if len(info)>len(missions[4])-8:raise ValueError('Briefing overflow')
    missions[4]=sc.enlist([info.ljust(len(missions[4])-8,b'\0')])
    parts[10]=sc.archive(missions)
    out=sc.archive(parts)
    if len(out)!=len(raw) or out[92:4808]!=raw[92:4808] or len(parts[10])!=1320:
        raise ValueError('Fancheng record boundaries changed')
    return out

def deploy_231(raw):
    if _signature(raw) in (PATCHED,CUSTOM) and is_patched(raw):return bytes(raw)
    if _signature(raw)!=STOCK:raise ValueError('Unrecognized Fancheng 231 record')
    out=_build(raw)
    if not is_patched(out):raise ValueError('Unexpected Fancheng 231 event changes')
    return out
