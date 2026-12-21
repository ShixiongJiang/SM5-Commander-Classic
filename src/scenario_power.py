"""Read the two action lists of each SM5 event. Never rewrite the scenario."""
from functools import lru_cache
from scenario import ints

# Widths in 32-bit words, including the opcode. An event's conditions and
# arguments (which may also contain 270) are not actions.
WIDTH={
    0:2,10:3,20:6,30:3,40:3,50:2,60:2,70:2,90:2,100:2,110:2,120:3,
    130:3,140:3,150:2,160:2,170:2,190:2,200:2,210:4,220:12,230:4,
    240:2,250:3,260:4,270:3,280:3,290:3,300:5,310:4,320:9,330:3,
    340:4,350:3,390:4,400:3,410:2,420:2,430:5,440:3,450:3,460:3,
    470:3,480:3,490:3,500:3,510:3,530:2,550:2,560:3,570:2,590:3,600:3,
}

# Script, original formation and true officer ID. The two named battles
# also retain their explicit level-3 opening outside the strongest draws.
# No replacement officer, editor copy or different map inherits the bonus.
OPENING={
    201:{15:16},202:{2:16,7:4},  # 虎牢關 呂布、曹操
    211:{16:0},                 # 許都 夏侯惇
    213:{13:10,15:12},214:{18:4}, # 長坂 趙雲、張飛、曹操
    218:{13:30},                # 成都 馬超
    222:{16:8},223:{12:3},224:{17:3}, # 合淝 甘寧、張遼
    229:{16:12},230:{16:2},     # 樊城 張飛、司馬懿
    244:{14:4},                 # 五丈原 曹操
}
# These pairings already start at level 3. The rest must have a fixed 4.
NAMED_OPENINGS={(202,2),(213,15)}
# Only the strongest temporary power actions in the installed scripts.
PEAK={201:{15:16},213:{15:12},214:{5:12},243:{17:32}}

def qualifies(scene,owner,role,table):
    row=scene.roster.get(owner)
    return (row is not None and row[12]==role
            and table.get(scene.index,{}).get(owner)==role)

def actions(scene,opcode,strict=False):
    """Yield actions from complete branches only. Skip dialogue and conditions."""
    for offset,event in zip(scene.offsets,scene.events):
        w=ints(event)
        if (len(w)<8 or w[2]!=offset+32 or not w[2]<=w[5]<=w[7]<=offset+len(event)
                or (w[5]-offset)%4 or (w[7]-offset)%4):
            if strict:raise ValueError((scene.index,offset,'event header'))
            continue
        a,b=(w[5]-offset)//4,(w[7]-offset)//4
        for branch,n,data in ((1,w[4],w[a:b]),(2,w[6],w[b:])):
            if not strict and opcode not in data:continue
            # Red Cliffs counts each of these pairs as two commands. None
            # contains a power action. Do not infer widths for unknown codes.
            if (scene.index in (215,216,217) and n in (2,4) and len(data)==2*n
                    and all(data[i:i+2]==[580,10] and 0<=data[i+2]<10 and 0<=data[i+3]<10
                            for i in range(0,len(data),4))):continue
            pos=0
            found=[]
            for _ in range(n):
                size=WIDTH.get(data[pos]) if pos<len(data) else None
                if not size or pos+size>len(data):break
                if data[pos]==opcode:
                    action=data[pos:pos+size]
                    if opcode==270 and not (2<=action[1]<36 and 0<=action[2]<=3):break
                    found.append((w[0],branch,action))
                pos+=size
            else:
                if pos==len(data):
                    yield from found
                    continue
            if strict:raise ValueError((scene.index,w[0],branch,pos,data[pos:pos+4]))

def power_events(scene,strict=False):
    for event,branch,(_,owner,rank) in actions(scene,270,strict):
        yield event,branch,owner,rank

@lru_cache(maxsize=45)
def power_slots(scene):
    # Native action 270 keeps one persistent bit on the formation. Replaying
    # an action or loading a model again must never multiply the reward.
    result={}
    for _,_,owner,rank in power_events(scene):
        if rank and owner in scene.roster:
            result.setdefault(owner,{})[0x200<<rank]=rank
    return result
