"""TC contact bank layout for the 300-character layout with a 1400-record renderer.
No process APIs: returns {address, expected bytes, replacement bytes} data only.
One initialized battle pair of render and projectile managers, exclusive 128KiB
region per pair. The original embedded contact slots are no longer authoritative.
"""
from struct import pack,unpack
B=bytes.fromhex
def w(x):return pack('<I',x&0xffffffff)
def h(x):return pack('<H',x)
DATA_SIZE,CODE_SIZE=0x20000,0x10000
SWINGS,PROJECTILES=1400,100
CONTACTS=(0,40)
CONTACT_BYTES=80
SWING_OFFSET,PROJECTILE_OFFSET=0x100,0x100+SWINGS*88
GUARD=B('bd5d35db')
# data + 0 / 4: first real swing / projectile. +8 / 12: rejected lookups.
# data + 0x20: bounded quarantine area for mismatched or stale pointers.
def resolve(first,data_base,record,projectile=False):
    """Strict mapping. Return None for a stale/unaligned/uninitialized record."""
    span,n,offset,stride=(0x9c,100,PROJECTILE_OFFSET,48) if projectile else (0x574,1400,SWING_OFFSET,88)
    i,rem=divmod(record-first,span)
    if not first or rem or not 0<=i<n:return None
    return data_base+offset+4+i*stride
def contact_address(read,data_base,record,projectile=False):
    """Use field.g.read and supply the unchanged swing address from actor+0x34.
    Only the mask goes here. Keep identity/reuse checks on the real record.
    """
    value=read(data_base+(4 if projectile else 0),4)
    if not value or len(value)!=4:return None
    return resolve(unpack('<I',value)[0],data_base,record,projectile)
def contact_byte(read,data_base,swing,hand,victim):
    if hand not in (0,1) or not 0<=victim<300:return None
    base=contact_address(read,data_base,swing)
    if base is None:return None
    return base+CONTACTS[hand]+victim//8,1<<(victim%8)
def edits(code_base,data_base):
    """Yield (address, expected bytes, replacement bytes). None denotes private RAM.
    Requires the coordinated actor, team, metadata and render pool relocations.
    """
    if min(code_base,data_base)<=0 or code_base+CODE_SIZE>1<<32 or data_base+DATA_SIZE>1<<32:
        raise ValueError('invalid reservation')
    if code_base<data_base+DATA_SIZE and data_base<code_base+CODE_SIZE:raise ValueError('overlap')
    code=bytearray()
    def branch(op,pc,dest):
        return bytes([op])+w(dest-(pc+5))
    def helper(site,hex_old,body,fn=None):
        old=B(hex_old)
        start=code_base+len(code)
        code.extend(body)
        if fn is not None:
            code.extend(branch(0xe8,code_base+len(code),fn))
            code.extend(B('c3'))
        assert len(old)>=5
        return site,old,branch(0xe8,site,start).ljust(len(old),b'\x90')
    def lookup(projectile,reg,finish):
        # Preserve x86 state. 0x574 and 0x9c are 4 times odd. Divide a
        # validated byte offset by four then multiply by the odd inverse.
        # Reject missing / misaligned / invalid records before a bank touch.
        span,n,base,stride,head=(0x9c,100,PROJECTILE_OFFSET,48,4) if projectile else (0x574,1400,SWING_OFFSET,88,0)
        return (B('9c60 '+reg+' 8b0d')+w(data_base+head)+
                B('85c9 7420 29c8 a803 751a c1e802 69c0')+w(pow(span//4,-1,1<<32))+
                B('3d')+w(n)+B('730a 6bc0')+bytes([stride])+B('05')+w(data_base+base+4)+
                B('eb0b ff05')+w(data_base+8+head)+B('b8')+w(data_base+0x20)+
                B(finish+' 619d'))
    # Register the first managed record before the first native constructor.
    # Renderer initialization chooses the EDI base; reuse its pointer and count.
    yield helper(0x504733,'57e8b7d1ffff',B('9c81fd')+w(SWINGS)+B('7506 893d')+w(data_base)+B('9d57'),0x5018f0)
    yield helper(0x4fb150,'e83bf6ffff',B('9c85d2 7505 a3')+w(data_base+4)+B('9d'),0x4fa790)
    for proj,site,old,reg,width in ((False,0x5019ec,'f30f118d20050000','89e8',80),
                                    (True,0x4fa81c,'f30f114068','',40)):
        yield helper(site,old,B(old)+lookup(proj,reg,'8bf8 33c0 b9'+w(width//4).hex()+' fc f3ab')+B('c3'))
    for a,old,new in (
        (0x51c1b3,'66817e3896000f8d88010000','66817e382c010f8388010000'),
        (0x4fbb47,'66817d3896000f8dd1030000','66817d382c010f83d1030000')):
        yield a,B(old),B(new)
    yield 0x4fa83d,h(150),h(450)
    for a,b in ((0x4fa8c5,0x4fa8c7),(0x4fbab4,0x4fbabe),(0x4fbe93,0x4fbe95),
                (0x4fc113,0x4fc115),(0x4fb3c9,0x4fb3cd),(0x51c479,0x51c47c)):
        yield a,h(150),h(300)
        signed=0x8d if a==0x51c479 else 0x7d
        yield b,bytes([signed]),bytes([signed-10])
    # Hand 0 / 1 probe, native 4FAF00 write, dual-contact mirror.
    yield helper(0x51c6c6,'0fbf4f388bc19983e21f03c28d1476c1f8058d04508b55108b3482',
        lookup(False,'8b4510','0fb74f38 89ca c1ea05 6bf60a 01f2 8b0490 89442404')+B('0fb74f38 c3'))
    yield helper(0x51d1d3,'8d147f8d14d0',lookup(False,'','6bff28 01f8 89442414')+B('c3'))
    yield helper(0x51d209,'8d04408d04c2',lookup(False,'89d0','6b54241c28 01d0 8944241c')+B('c3'))
    # Keep both native motion windows and reset only the inactive 40-byte bank.
    yield helper(0x52007a,'8bf18d642400',lookup(False,'89c8','89442404')+B('c3'))
    yield 0x52008b,B('660fefc0660fd606660fd64608896e10896e14'),B('660fefc0 0f1106 0f114610 660fd64620 909090')
    yield 0x5200a3,B('18'),B('28')
    for a,old,fn in ((0x4fbba8,'8d435050e88ff3ffff',0x4faf40),(0x4fbf10,'8d435050e8e7efffff',0x4faf00)):
        yield helper(a,old,lookup(True,'89d8','8944241c')+B('50'),fn)
    data=bytes(SWING_OFFSET)+(GUARD+bytes(80)+GUARD)*SWINGS+(GUARD+bytes(40)+GUARD)*PROJECTILES
    assert len(data)<=DATA_SIZE and len(code)<=CODE_SIZE
    yield data_base,None,data
    yield code_base,None,bytes(code)
