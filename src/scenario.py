"""Data-only custom scenario for the Traditional Chinese PC edition of SM5.
Derived from the installed game's scenario format. This program never edits the EXE,
starts a process or attaches to one. Only archive record 200 is changed.
Deployment fields cross-checked with https://www.bilibili.com/read/cv14419914/
"""
from pathlib import Path
import argparse, hashlib, os, struct

from mod_paths import MOD as HERE, GAME as ROOT
SOURCE = HERE / 'YellowTurbans.original'
LIVE = ROOT / 'LINKDATA_T.BIN'
OFFSET, SIZE = 157589504, 27768
SHA = 'b18e51a47124fcb32ad7c63707fea1a3fbdaf7a12a412839bf04fb5a5d7c2393'
def sha(b):
    return hashlib.sha256(b).hexdigest()
def pack(*words):
    return struct.pack('<%di'%len(words),*words)
def ints(b):
    return list(struct.unpack('<%di'%(len(b)//4),b))
def split(b):
    n, = struct.unpack_from('<I',b)
    return [b[x:x+y] for x,y in struct.iter_unpack('<II',b[4:4+n*8])]
def unlist(b):
    n, = struct.unpack_from('<I',b)
    offsets=ints(b[4:4+n*4])+[len(b)]
    return [b[i:j] for i,j in zip(offsets,offsets[1:])]
def enlist(items):
    pos = 4+4*len(items)
    header = [len(items)]
    for z in items:
        header.append(pos)
        pos+=len(z)
    return pack(*header)+b''.join(items)
def archive(parts):
    body = bytearray()
    h = [len(parts)]
    for part in parts:
        h.extend((4+len(parts)*8+len(body),len(part)))
        body.extend(part)
        body.extend(bytes(-len(body)%4))
    return pack(*h)+body
def condition(*tests,any_of=False):
    flat=sum(tests,[])
    return [99999 if any_of else 99998,0,len(tests),len(flat)]+flat
def at(x,y,unit=36,neg=0):
    return [130,neg,unit,x,y,0,0]
def flag(n,v):
    return [30,0,n,v]
def done(n,v=1):
    return [0,0,n,v]
def alive(n):
    return [80,0,n,0]
def fallen(n):
    return [80,0,n,2]
def setflag(n,v):
    return [140,n,v]
def reset(n):
    return [150,n]
def attack(n,enemy):
    return [220,n,9,3,1,enemy,0,0,0,0,0,0]
def capture(n,base):
    return [220,n,9,4,0,36,1,base,0,0,0,0]
def guard(n,base):
    return [220,n,9,6,0,36,1,base,0,0,0,0]
def escort(n,v):
    return [220,n,9,7,1,v,0,0,0,0,0,0]
def waypoint(n,x,y):
    return [220,n,4,14,0,36,0,0,1,x,y,0]
def hold(n,x,y,*,upper=False):
    # Native type-5 crossings share X/Z. The last field selects the top.
    return [220,n,9,5,0,36,0,0,1,x,y,int(upper)]
def reveal(n):
    return [200,n]
def event(mode,tests,actions,alternative=None):
    sec,other=alternative or ([],[])
    a=condition(*tests)
    b=condition(*sec)
    x=sum(actions,[])
    y=sum(other,[])
    return [0,mode,32,32+4*len(a),len(actions),32+4*(len(a)+len(b)),len(other),
            32+4*(len(a)+len(b)+len(x))]+a+b+x+y
def compile_events(rows):
    pos=4+4*len(rows)
    result=[]
    for i,source in enumerate(rows):
        row=list(source)
        row[0]=i
        delta=pos+32-row[2]
        for k in (2,3,5,7):
            row[k]+=delta
        result.append(pack(*row))
        pos+=len(row)*4
    return enlist(result)
def check(b):
    parts=split(b)
    assert len(parts)==11 and len(parts[1])==4608 and len(parts[7])==16
    base=parts[5]
    raw=unlist(base)
    assert compile_events([ints(row) for row in raw])==base
    for i,row in enumerate(raw):
        z=ints(row)
        start=struct.unpack_from('<I',base,4+i*4)[0]
        assert z[0]==i and z[2]==start+32 and z[2]<z[3]<z[5]<=z[7]<=start+len(row)
        assert z[2]+16+4*z[11]==z[3]
        assert z[3]+16+4*z[(z[3]-start)//4+3]==z[5]
    assert all(v.endswith(b'\0') for v in unlist(parts[6]))
    return len(raw)
def build(stock):
    parts=split(stock)
    rows=[ints(v) for v in unlist(parts[5])]
    assert compile_events(rows)==parts[5]
    troop=[list(t) for t in struct.iter_unpack('<32i',parts[1])]
    assert [troop[i][12] for i in (0,2,5,7,9,17)]==[465,82,4,9,14,37]
    assert not any(u[1]==2 for u in troop)
    troop[0][1]=2
    troop[0][9:12]=[315,515,4]
    # Replace the faction-wide victory check with a check on Zhang Jiao's own defeat.
    # Let the AI treat him as a standard officer. His name and faction stay the same.
    troop[17][5:9]=[3,0,1,0]
    rows[68]=event(6000,[fallen(17)],[[160,0]])
    rows[70]=event(6000,[fallen(2)],[[160,1]])
    messages=unlist(parts[6])
    def say(text,officer=2):
        i=len(messages)
        messages.append(('11'+text).encode('cp950')+b'\0')
        return [[30,officer,0],[0,i]]
    # Keep the opening orders of the central army and enemy garrisons.
    # Avoid scripted overrides of the player-controlled wings.
    for n in [19,21,24,25,26,27,28,29,33,39,41,42,43,44,45,46,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,69]:
        rows[n]=event(6000,[],[])
    rows[23]=event(6000,[],[])
    rows[20]=event(6000,[],[guard(2,6)]+[guard(i,6) for i in range(5,17)])
    rows[24]=event(4000,[alive(2)],say('軍師令　西攻　東守　北進　南援'))
    rows[25]=event(4000,[at(31,51)],say('軍令台　曹操、劉備、孫堅聽令'))
    rows[26]=event(4000,[at(26,48)],say('西路令　突擊程遠志！',5)+[attack(u,24) for u in (5,6)])
    rows[27]=event(4000,[at(37,48)],say('東路令　固守本陣！',7)+[guard(u,6) for u in (7,8)])
    rows[28]=event(4000,[at(31,44)],say('中路令　進攻中央陣地！',9)+[capture(u,3) for u in (9,10,11)])
    rows[29]=event(4000,[at(43,48)],say('總攻令　全軍討伐張角！')+[attack(u,17) for u in range(5,12)])
    parts[1]=b''.join(pack(*u) for u in troop)
    parts[5]=compile_events(rows)
    parts[6]=enlist(messages)
    parts[7]=((1<<len(messages))-1).to_bytes(16,'little')
    data=archive(parts)
    if len(data)>SIZE:
        raise ValueError(f'Scenario exceeds fixed slot by {len(data)-SIZE}')
    print('Events',check(data),'messages',len(messages),'space',SIZE-len(data))
    return data.ljust(SIZE,b'\0')

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['build','install','restore','check'])
    mode=parser.parse_args().mode
    stock=SOURCE.read_bytes()
    if len(stock)!=SIZE or sha(stock)!=SHA:
        raise ValueError('Backup mismatch')
    idx=(ROOT/'LINKDATA_T.IDX').read_bytes()
    assert len(idx)==23928 and struct.unpack_from('<3I',idx,2400)==(SIZE,0,0)
    assert sum(b or ((a+2047)//2048*2048) for a,b,c in struct.iter_unpack('<III',idx[:2400]))==OFFSET
    path=HERE/'YellowTurbans.command'
    known={SHA}
    for v in HERE.glob('*.command'):
        known.add(sha(v.read_bytes()))
    if mode in ('build','install'):
        patched=build(stock)
        if path.exists() and path.read_bytes()!=patched:
            old=path.read_bytes()
            (HERE/(sha(old)[:12]+'.command')).write_bytes(old)
        path.write_bytes(patched)
    else:
        patched=stock
    if mode=='build':return
    with LIVE.open('rb' if mode=='check' else 'r+b') as f:
        f.seek(OFFSET)
        current=f.read(SIZE)
        print('Current SHA-256',sha(current))
        if mode=='check':
            print('Battle events',check(current),'original',current==stock)
            return
        if sha(current) not in known:
            raise ValueError('Different game data in this slot. Nothing changed.')
        try:
            f.seek(OFFSET)
            assert f.write(patched)==SIZE
            f.flush()
            os.fsync(f.fileno())
            f.seek(OFFSET)
            if f.read(SIZE)!=patched:raise IOError('Verify failed')
        except BaseException:
            f.seek(OFFSET)
            f.write(current)
            f.flush()
            os.fsync(f.fileno())
            raise
        print('Verified',sha(patched))
if __name__=='__main__':
    main()
