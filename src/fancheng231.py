"""Native 樊城·蜀 water objective. The launcher stages and restores record 231."""
from functools import lru_cache
from typing import NamedTuple
import scenario as sc

SIZE=26584
STOCK='27a73823123c32932b1bb5706c33fe6a2362fe996043803b5067736cf7c4f1c4'
LEGACY='f6418834b76da1434f51c450eeddba558d879b309ae9adb014d28ac220868153'
OLD_PATCHED='b2dbfd99eb6847383803beed78f28ade0d4ddcdd5e7b2858692bbf46fdb699af'
OLD_CUSTOM='1720c7062857712e4e63a2f04efad73516ed2a0e59b82e16b665cc1b86128dee'
CUMULATIVE_PATCHED='4d38fef7d90471f81e463b856ce3fe8608c6021aee97f0e062d4a04b09c54af6'
CUMULATIVE_CUSTOM='e7a263af133fab849475e2dab457d8fd2c41c37938c1b47b89b6fdb7649f317f'
PATCHED='5718d44644f861e6c08e761e0fcc8813cdbebd6c0a18981b2b2e2a6fcd21fb18'
CUSTOM='48d4395ea87f7d96deeb7b579f2143df76deb885cac2a33c081d20867b06cfbf'
HOLD_SECONDS=180
DEADLINE=12*60
BETRAY_AT=6*60
TIMER=6
# (29,13) is the original deployment of 全琮. The two approach areas
# flank this position on the same bank. These are not the northern fort.
CORE=(29,13)
NORTH=(CORE,(25,12),(32,14))
FLOOD_HAZARDS=((50,19),(60,19),(53,24),(59,24))

class WaterRule(NamedTuple):
    core: tuple
    guards: tuple
    hold: int
    deadline: int
    betray: int

    def zones(self, grid):
        values=tuple(area(grid,p) for p in self.guards)
        if any(v is None or not 0<v<128 for v in values):
            raise ValueError('Flood objective is outside traversable terrain')
        return values

# Historical layout corresponding to PATCHED and CUSTOM. Never edit this
# when retuning the live rules at the top of the file.
ORIGINAL_RULE=WaterRule((29,13),((29,13),(25,12),(32,14)),180,720,360)

def water_rule():
    """Return the objective used by the native trigger and the field panel."""
    rule=WaterRule(CORE,(CORE,*NORTH[1:]),HOLD_SECONDS,DEADLINE,BETRAY_AT)
    if (any(type(t) is not int or not 1<=t<=90*60 for t in rule[2:]) or
            rule.hold>rule.deadline or len(rule.guards)!=3 or
            any(len(p)!=2 or any(type(k) is not int or not 0<k<96 for k in p)
                for p in rule.guards)):
        raise ValueError('Invalid Fan Castle north exit or battle clock')
    return rule

def area(grid,position):
    """Terrain node in the scenario grid, using map cells, not world units."""
    x,z=position
    if 0<=x<96 and 0<=z<96:return grid[int(z)*96+int(x)]

def controls(grid,forces):
    """The offline simulation shares the native event's three anchor cells."""
    checks=water_rule().zones(grid)
    zones={(side,area(grid,pos)) for side,pos in forces}
    return secured(checks,zones)

def secured(checks,zones):
    return (0,checks[0]) in zones and not any((1,v) in zones for v in checks)

def primary(scene,i):
    """Only independent field officers qualify, including editor additions."""
    from campaign import ROLES, squad_type
    row=scene.roster.get(i)
    return (2<=i<60 and row is not None and row[12] in ROLES and not squad_type(row)
            and i not in scene.escorts and i not in scene.linked)

def _signature(raw):
    if isinstance(raw,(bytes,bytearray)) and len(raw)==SIZE:
        return sc.sha(raw[:200]+raw[4808:])

def _reserve(raw):
    row=sc.ints(raw[200+3*128:200+4*128])
    return row[1]==0 and row[6]==1 and row[12]==33

@lru_cache(16)
def _approved(rule,reserve):
    """Derive one exact approved envelope, never from the live archive.

    The original signed-off hashes remain mandatory for the original rules.
    For changed rules, only a complete rebuild from verified stock qualifies.
    """
    if rule==ORIGINAL_RULE:
        return PATCHED if reserve else CUSTOM
    from deployment import original
    source=bytearray(original(231))
    if _signature(source)!=STOCK:raise ValueError('Unexpected original Fan Castle data')
    if not reserve:
        # The only roster dependency in the event stream is slot 3's reserve
        # identity. The roster itself is excluded from the envelope digest.
        offset=200+3*128+6*4
        source[offset:offset+4]=sc.pack(0)
    return _signature(_build(source,rule))

def is_patched(raw):
    key=_signature(raw)
    if not key or key==STOCK:return False
    reserve=_reserve(raw)
    if key in ((LEGACY,OLD_PATCHED,CUMULATIVE_PATCHED,PATCHED) if reserve else (OLD_CUSTOM,CUMULATIVE_CUSTOM,CUSTOM)):return True
    return key==_approved(water_rule(),reserve)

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

def water_gate(rule,lost=False):
    """Standalone area test, also usable with an explicit live leader census.

    The outer trigger always requires e33 unfinished. Inside this subgroup
    its duplicate is a neutral true for AND or false for OR. With a full
    formation snapshot the panel can make the subgroup true or false by
    changing one word. Neither the outer event tests nor actions are edited.
    """
    return sc.condition(sc.done(33,int(lost)),_inside(0,rule.core,int(lost)),
                        *[_inside(1,pt,int(not lost)) for pt in rule.guards],any_of=lost)

def _recall(row):
    # Native event 58 still protects player-as-關平, already active or defeated
    # officers. Preserve the successful flood escort and the failure rescue.
    group,done,alive=sc.condition,sc.done,sc.alive
    success=group([90,0,2,40,1],done(44),done(28),alive(3),[100,0,2,3,80,3])
    failed=group(done(33),done(28,0),done(27,0),[80,0,3,1])
    _condition(row,[done(2,0),alive(2),group(success,failed,any_of=True)])

def _duration(seconds):
    value,unit=(seconds,'秒') if seconds%60 else (seconds//60,'分鐘')
    return str(value).translate(str.maketrans('0123456789','０１２３４５６７８９'))+unit

def _build(raw,rule):
    parts=sc.split(bytes(raw))
    rows=[sc.ints(b) for b in sc.unlist(parts[5])]
    done,alive,group,event=sc.done,sc.alive,sc.condition,sc.event
    if len(rows)!=74 or sc.compile_events(rows)!=parts[5]:
        raise ValueError('Unknown Fan Castle event table')
    if _reserve(raw):_recall(rows[58])
    # Keep 關羽's opening voice but replace the outdated second instruction
    # and the six map pings with a native notice and the actual northern exit.
    rows[13]=event(2000,[alive(2)],[[30,2,0],[10,2,0],[290,*rule.core],[0,0],[0,18]])
    # A surviving officer changes sides even if the other was defeated.
    # The shared two-speaker announcement must never play for a lone survivor.
    for event_id,slot in ((14,34),(15,35)):
        actions=[[250,slot,1],[260,slot,1,0],sc.attack(slot,2),[230,slot,3,1]]
        if slot==35:actions.append(sc.attack(19,2))
        rows[event_id]=event(6000,[done(27,0),alive(slot),_clock(rule.betray)],actions)
    report=group(group(done(14),done(15)),group(done(28),done(14,0),done(15,0)),any_of=True)
    rows[30]=event(4000,[report],
                   [[30,34,0],[10,34,4],[30,35,0],[10,35,5],[30,34,0],[30,35,0],[0,3]],
                   ([done(15)],[[30,34,1],[30,35,1],[0,19]]))
    # e16 and e17 previously fed e30's two obsolete bookkeeping flags.
    # Use native area tests (242 e119/e125), and the timer controls
    # (213 e45/e46). Pause timer 6 on loss. Event reset enables the next transition.
    held=water_gate(rule)
    lost=water_gate(rule,True)
    pending=[done(27,0),done(33,0)]
    rows[16]=event(6000,[*pending,held],[[90,TIMER],sc.reset(17)])
    rows[17]=event(6000,[*pending,done(16),lost],[[100,TIMER],sc.reset(16)])
    # At the exact deadline success has priority. 27 latches success even if
    # the player is still inside a flood exclusion area or speech is queued.
    ready=[alive(2),done(33,0),done(16),_clock(rule.hold,3,TIMER),
           _clock(rule.deadline,1),held]
    rows[27]=event(2003,ready,[[40,3,13],[10,2,2]],
                   ([done(2)],[[40,3,13],[10,2,2],sc.reveal(3),[30,3,0],[0,2]]))
    safe=[sc.at(x,y,neg=1) for x,y in FLOOD_HAZARDS]
    _condition(rows[28],[done(33,0),done(27),*safe])
    _condition(rows[33],[alive(2),done(27,0),done(28,0),_clock(rule.deadline,4)])
    messages=sc.unlist(parts[6])
    hold,deadline,betray=map(_duration,rule[2:])
    place='北口' if rule.guards==ORIGINAL_RULE.guards else '目標'
    messages[0]=f'00累守\x1bC4{place}\x1bR{hold}！'.encode('cp950')+b'\0'
    block=sc.compile_events(rows)
    spare=len(parts[5])+len(parts[6])-len(block)-len(sc.enlist(messages))
    if spare<0:raise ValueError(f'Fancheng 231 overflow {-spare} bytes')
    messages[-1]+=bytes(spare)
    parts[5]=block
    parts[6]=sc.enlist(messages)
    # Update the original Traditional Chinese battlefield briefing in place.
    missions=sc.split(parts[10])
    desc=('奪取\x1bC4全琮\x1bR所在的北口。蜀將駐守北口並清除兩側敵將。'
          f'累計守住{hold}，水攻即成。敵將進入或我將全離開則暫停，奪回續計。'
          f'開戰{deadline}仍未完成，水攻失敗。水攻前，糜芳、傅士仁將於第{betray}倒戈。')
    info=desc.encode('cp950')+b'\0'
    if place!='北口' or len(info)>len(missions[4])-8:
        desc=(f'蜀軍須累計守住\x1bC4{place}\x1bR{hold}，並清除兩側敵將。'
              '敵將進入或我將全離開則暫停，奪回續計。'
              f'開戰{deadline}仍未完成，水攻失敗。水攻前，糜芳、傅士仁將於第{betray}倒戈。')
        info=desc.encode('cp950')+b'\0'
    if len(info)>len(missions[4])-8:raise ValueError('Briefing overflow')
    missions[4]=sc.enlist([info.ljust(len(missions[4])-8,b'\0')])
    parts[10]=sc.archive(missions)
    out=sc.archive(parts)
    if len(out)!=len(raw) or out[92:4808]!=raw[92:4808] or len(parts[10])!=1320:
        raise ValueError('Fancheng record boundaries changed')
    return out

def deploy_231(raw):
    rule=water_rule()
    key=_signature(raw)
    if not key:raise ValueError('Unrecognized Fancheng 231 record')
    expected=_approved(rule,_reserve(raw))
    if key==expected:return bytes(raw)
    if key!=STOCK:raise ValueError('Unrecognized Fancheng 231 record')
    out=_build(raw,rule)
    if _signature(out)!=expected:raise ValueError('Unexpected Fancheng 231 event changes')
    return out
