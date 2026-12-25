"""TC resource preparation. Only returns validated byte triples.

Each manager keeps the original offsets and its original lifetime. Static geometry remains separate.
"""
from struct import pack
OLD_SIZE = 0xfa920
COUNT = 1400
STRIDE = 0x574
POOL = OLD_SIZE + 0x20
SIZE = POOL + COUNT*STRIDE + 0x20  # arena header and alignment
CURRENTS = (OLD_SIZE,OLD_SIZE+8,OLD_SIZE+16)
PREVIOUS = tuple(i+4 for i in CURRENTS)
def w(x):return pack('<I',x)
def jump(a,b):return b'\xe9'+w((b-a-5)&0xffffffff)

def pool_edits(code_base):
    """(address, expected, replacement), code_base denotes private layout storage."""
    if not 0<code_base<0xffffffff-0x2000:raise ValueError('scratch address')
    code=bytearray()
    def thunk(a,src,body,returns=False):
        old=bytes.fromhex(src)
        addr=code_base+len(code)
        code.extend(body)
        if not returns:code.extend(jump(code_base+len(code),a+len(old)))
        return a,old,jump(a,addr)+bytes([0x90])*(len(old)-5)

    # Regular allocation uses the engine's existing checked 16-byte arena.
    yield 0x4e8374,b'\xbe'+w(OLD_SIZE),b'\xbe'+w(SIZE)
    # Initial count, destructor, cleanup-on-exception, both free-node scans.
    for at in (0x504274,0x50466e,0x6cd9b6,0x6cdaf6,0x5079a7,0x507e15):
        yield at,w(700),w(COUNT)
    # CRT object construction and destruction.
    yield thunk(0x50428e,'8d4648 50 895e1c',b'\x8d\x86'+w(POOL)+bytes.fromhex('50 895e1c'))
    yield thunk(0x504672,'6874050000 83c648',b'\x68'+w(STRIDE)+b'\x81\xc6'+w(POOL))
    for at in (0x6cd9bf,0x6cdaff):
        yield thunk(at,'8b4504 83c048',bytes.fromhex('8b4504 05')+w(POOL))
    # Initialize and walk the same array in both renderer modes and release.
    for at,old,reg in ((0x50472b,'8d7e48',0xbd),
                       (0x504c39,'8d7748',0xbd),
                       (0x505327,'8d7548',0xbf),
                       (0x5078e8,'8d7348',0xbf)):
        # Widen disp8 to disp32 while preserving both register fields.
        # During menu teardown EDI owns the renderer and ESI is the world.
        op,fields,disp=bytes.fromhex(old)
        assert op==0x8d and fields>>6==1 and disp==0x48
        new=bytes((op,(fields&0x3f)|0x80))
        yield thunk(at,old+('%02xbc020000'%reg),new+w(POOL)+bytes([reg])+w(COUNT))
    # Active bit and node address for direct, mounted and equipment paths.
    for at in (0x507994,0x507e02):yield at,w(0x5ac),w(POOL+0x564)
    yield thunk(0x5079b6,'8d441048 c3',bytes.fromhex('8d8410')+w(POOL)+b'\xc3',True)
    yield thunk(0x507e2b,'8d7c1048 85ff',bytes.fromhex('8dbc10')+w(POOL)+b'\x85\xff')

    # Width matters: 256 visible characters used to turn the next frame's
    # crowd level down to zero. Move current and prior counts to dword fields.
    for k,(old,previous) in enumerate(((0xf7f84,0xf81d0),(0xf81d1,0xf81d2),(0xf81d3,0xf81d4))):
        cur,prev=CURRENTS[k],PREVIOUS[k]
        for j,(a,b) in enumerate(((old,cur),(previous,prev))):
            yield 0x5046c9+12*k+6*j,b'\x88\x9e'+w(a),b'\x89\x9e'+w(b)
        for site in ((0x506d36,0x507209),(0x506d47,0x507210),(0x506d7f,0x507226))[k]:
            yield site,b'\x80\x86'+w(old)+b'\x01',b'\x83\x86'+w(cur)+b'\x01'
        for src,dst,reset,modrm in (((0x4e9b24,0x4e9b2a,0x4e9b30,0x88),
                                    (0x500bb5,0x500bbb,0x500bc1,0x88)),
                                   ((0x4e7fa0,0x4e7fa9,0x4e7faf,0x81),),
                                   ((0x4e9b42,0x4e9b48,0x4e9b4e,0x90),))[k]:
            r=bytes([modrm])
            yield src,b'\x8a'+r+w(old),b'\x8b'+r+w(cur)
            yield dst,b'\x88'+r+w(previous),b'\x89'+r+w(prev)
            b=modrm&7
            yield reset,bytes([0xc6,0x80+b])+w(old)+b'\0',bytes([0x83,0xa0+b])+w(cur)+b'\0'
        for addr,reg in ((),((0x50730b,0x8a),(0x50749c,0x8a),(0x508792,0x8f),
                             (0x5089d0,0x80),(0x508aa8,0x87)),
                           ((0x4d9efe,0x81),(0x507312,0x92),(0x5074a3,0xb2),(0x508799,0x97)))[k]:
            yield addr,bytes([0x0f,0xb6,reg])+w(previous),bytes([0x8b,reg])+w(prev)+b'\x90'
    assert len(code)<=0x2000
    yield code_base,None,bytes(code)


def scratch_words(n):
    # An actor or attachment can also be in the auxiliary-view pass. A
    # 44-byte job may be followed by a 116-byte palette-on-first-use block.
    # World geometry uses two separate lists (200,20) in the same arena.
    return 4+40*(2*n+220)+4

def reject_if(parts,cleanup):
    """Emit PUSHAD, conditions, POPAD. Failure restores registers and returns."""
    code=bytearray(b'\x60')
    fixes=[]
    for src,op in parts:
        code+=bytes.fromhex(src)
        if op:
            code+=bytes((15,op))+w(0)
            fixes.append(len(code))
    code+=bytes.fromhex('61 eb05 61 c2')+pack('<H',cleanup)+b'\x90'
    for f in fixes: code[f-4:f]=w(len(code)-5-f)
    return bytes(code)

def submission_edits(code_base, capacity):
    if capacity not in (700,1400):raise ValueError('unknown pool size')
    if not 0<code_base<0xffffffff-0x1000:raise ValueError('scratch address')
    code=bytearray()
    def detour(a,src,body):
        old=bytes.fromhex(src)
        target=code_base+len(code)
        code.extend(body)
        code.extend(jump(code_base+len(code),a+len(old)))
        return a,old,jump(a,target)+bytes([0x90])*(len(old)-5)

    # Replicate profile zero (no nearest-only cut) in the geometry passes,
    # preserving the actual game's setting, frustum, material and LOD tests.
    # The two original 36-entry arrays stay intact and never grow.
    yield 0x504000,bytes.fromhex('53 8b5c2408'),bytes.fromhex('c20800 9090')
    for a,disp in ((0x505dfe,0x2b),(0x505ffd,0x3b),(0x5061e7,0x77)):
        yield a,bytes([0x74,disp]),bytes([0xeb,disp])

    # Each camera has four queues. Grow their own constructors instead of
    # redirecting pointers: the existing allocator owns every allocation.
    for a,old in ((0x504dd3,400),(0x504e00,700),(0x504e2f,300)):
        if old!=capacity: yield a,b'\x68'+w(old),b'\x68'+w(capacity)
        yield a+12,b'\xbf'+w(2*old),b'\xbf'+w(8*capacity)
    yield detour(0x504e62,'6a7d 50 81c690f6ffff',b'\x68'+w(capacity)+bytes.fromhex('50 81c690f6ffff'))
    yield 0x504e6b,b'\xbf'+w(250),b'\xbf'+w(8*capacity)
    words=scratch_words(capacity)
    yield 0x504f02,b'\x68'+w(0xb044),b'\x68'+w(4*words)
    yield 0x504f25,bytes.fromhex('c74624')+w(0x2c11),bytes.fromhex('c74624')+w(words)
    if capacity>700:
        yield 0x50505b,(b'\x68'+w(700))*2,(b'\x68'+w(capacity))*2

    if capacity==700:
        # Two views of the same actor or a large mounted force can exceed
        # an 8-bit LOD count. Saturate the existing counters in fallback.
        for field,pair in ((0xf7f84,(0x506d36,0x507209)),
                           (0xf81d1,(0x506d47,0x507210)),
                           (0xf81d3,(0x506d7f,0x507226))):
            for a in pair:
                inc=bytes.fromhex('8086')+w(field)+b'\x01'
                yield detour(a,inc.hex(),inc+bytes.fromhex('809e')+w(field)+b'\x00')
    # A bad view number indexes per-view arrays. A missing or exhausted
    # arena cannot hold the native prologue's three-word temporary header.
    prologue=bytes.fromhex('83ec1c33c0')
    guard=reject_if((
        ('837c2428 01',0x87),        # unsigned seat > 1
        ('8b5c2424 85db',0x84),
        ('837b1c 00',0x84),
        ('8b4320 85c0',0x88),        # negative draw cursor
        ('8b4b24 85c9',0x88),
        ('83c004 3bc1',0x87)),8)
    yield detour(0x505ce0,prologue.hex(),guard+prologue)

    # Preflight each add before the native unchecked scratch and bucket
    # writes. 48e5e0 counts the two material sets selected by the mesh.
    # This helper has only the five callers in the character draw phase.
    start=bytes.fromhex('538b5c2408')
    check=reject_if((
        ('8b5c2424 837b08 00',0x84),
        ('8b4310 3b832c020000',0x83), # -1 also rejected by unsigned JAE
        ('8b8344020000 85c0',0x84),
        ('833800',0x84),
        ('8b4804 85c9',0x88),
        ('8b5008 85d2',0x88),
        ('83c129 3bca',0x87),         # 40 words and a new end marker
        ('8b442428 0fb65004 8b400c 8b4030 8b400c 8b0490',0),
        ('8b4808 03480c',0x82),
        ('038b14020000',0x82),
        ('038b18020000',0x82),
        ('3b8b1c020000',0x87)),0x1c)
    yield detour(0x502f50,start.hex(),check+start)
    assert len(code)<=0x1000
    yield code_base,None,bytes(code)

def fallback_edits(code_base):
    yield from submission_edits(code_base,700)

def edits(code_base):
    yield from pool_edits(code_base)
    yield from submission_edits(code_base+0x1000,1400)
