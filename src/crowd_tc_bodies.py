"""TC body layout and ID checks. No I/O. The installer supplies a fresh 4KiB code range.
Expected bytes None occurs only inside that range.
"""
from struct import pack

REGULAR = 0x47000
MOUNTS = 0x30D00
EXTRA = 0x1BEA0
# (start, end, special-id subtraction, special and regular array displacements,
#  manager register, ID register, output register, overwritten instruction).
# Register codes in standard x86 order EAX, ECX, EDX, EBX, ESP, EBP, ESI, EDI.
LOOKUPS = (
    (0x4316BD, 0x431719, 0x4316FA, 0x43170C, 0x431715, 1, 0, 1, "0fbf91486e0400"),
    (0x468E15, 0x468E71, 0x468E52, 0x468E64, 0x468E6D, 1, 0, 1, "0fbf91486e0400"),
    (0x478F31, 0x478F95, 0x478F6E, 0x478F82, 0x478F91, 1, 0, 1, "0fbf91486e0400"),
    (0x4DADB0, 0x4DAE09, 0x4DADEB, 0x4DADFD, 0x4DAE05, 1, 0, 0, "0fbf91486e0400"),
    (0x4F6299, 0x4F62ED, 0x4F62D6, 0x4F62E0, 0x4F62E9, 0, 5, 6, "0fbf88486e0400"),
    (0x4F6ECA, 0x4F6F26, 0x4F6F07, 0x4F6F19, 0x4F6F22, 1, 0, 0, "0fbf91486e0400"),
    (0x523436, 0x52349C, 0x523473, 0x523487, 0x523498, 0, 3, 1, "0fbf88486e0400"),
    (0x523760, 0x5237BC, 0x52379D, 0x5237AF, 0x5237B8, 1, 0, 1, "0fbf91486e0400"),
    (0x523834, 0x523890, 0x523871, 0x523883, 0x52388C, 1, 0, 1, "0fbf91486e0400"),
    (0x5275C8, 0x527624, 0x527605, 0x527617, 0x527620, 1, 0, 1, "0fbf91486e0400"),
    (0x52AA01, 0x52AA5D, 0x52AA3E, 0x52AA50, 0x52AA59, 1, 0, 1, "0fbf91486e0400"),
    (0x52ABCB, 0x52AC29, 0x52AC08, 0x52AC18, 0x52AC25, 0, 3, 2, "0fbf88486e0400"),
    (0x52B469, 0x52B4CF, 0x52B4A6, 0x52B4BA, 0x52B4CB, 0, 7, 1, "0fbf88486e0400"),
    (0x52B943, 0x52B99D, 0x52B980, 0x52B990, 0x52B999, 1, 0, 5, "0fbfb1486e0400"),
    (0x52EE9C, 0x52EEF8, 0x52EED9, 0x52EEEB, 0x52EEF4, 1, 0, 0, "0fbf91486e0400"),
    (0x52F1E0, 0x52F23C, 0x52F21D, 0x52F22F, 0x52F238, 1, 0, 1, "0fbf91486e0400"),
    (0x53962D, 0x539689, 0x53966A, 0x53967C, 0x539685, 1, 0, 0, "0fbfa9486e0400"),
    (0x53A854, 0x53A8B0, 0x53A891, 0x53A8A3, 0x53A8AC, 1, 0, 1, "0fbf91486e0400"),
    (0x53F542, 0x53F5A6, 0x53F57F, 0x53F593, 0x53F5A2, 1, 6, 3, "0fbf91486e0400"),
    (0x53F618, 0x53F672, 0x53F655, 0x53F665, 0x53F66E, 0, 6, 2, "0fbf90486e0400"),
)

# Native skip targets if the formation is invalid, inactive or out of range.
# Avoid feeding a null body or a fabricated actor to a virtual/animation call.
SKIP = {
    0x4316BD: 0x43179F, 0x468E15: 0x468EF3, 0x478F31: 0x478FEB,
    0x4F6299: 0x4F6301, 0x4F6ECA: 0x4F6F95, 0x523436: 0x52354B,
    0x523760: 0x52393F, 0x523834: 0x52393F, 0x5275C8: 0x5276E2,
    0x52AA01: 0x52ACE4, 0x52ABCB: 0x52ACE4, 0x52B469: 0x52B5C8,
    0x52B943: 0x52BA6D, 0x52EE9C: 0x52EF8E, 0x52F1E0: 0x52F2D5,
    0x53962D: 0x539696, 0x53A854: 0x53A8E8, 0x53F542: 0x53F702,
    0x53F618: 0x53F702,
}
LOCATIONS = (
    # Native ctor, dtor, init, release, exception cleanup, preview
    0x4E48D5, 0x4E4A7A, 0x4E4BAE, 0x4E4D0C, 0x6CDC90, 0x4FE096,
    # Ordinary body allocator
    0x4E4E44, 0x4E4E65, 0x4E4E86, 0x4E4EA7, 0x4E4EC8,
    0x4E4EE5, 0x4E4F02, 0x4E4F1F, 0x4E4F41,
)
def _u(x):
    return pack('<I', x & 0xffffffff)
def _jmp(at, target):
    return b'\xe9' + _u(target-at-5)
def _jcc(at, condition, target):
    return bytes((0x0f,condition)) + _u(target-at-6)


def body_edits(code_base):
    """Return TC (address, expected, replacement) entries. Code page is caller-owned.
    Registry key 600 remains unbound for a seat. Empty battlefield IDs 450+
    bypass inline consumers. The standalone resolver returns a null pointer.
    Excludes heap sizing, equipment, collision, snapshot and field metadata.
    """
    if code_base < 0x802000 or code_base % 16 or code_base > 0xfffff000:
        raise ValueError('Supply a fresh aligned 4096-byte code area')
    edits=[]
    def immediate(p, old, new):
        edits.append((p,_u(old),_u(new)))
    def redirect(p, old, dest, code):
        if len(code)>128 or len(old)<5:
            raise ValueError('Invalid actor dispatcher')
        edits.append((dest, None, bytes(code)))
        edits.append((p, old, _jmp(p,dest)+b'\x90'*(len(old)-5)))
    for p in LOCATIONS:
        immediate(p,0x1410,REGULAR)
    for p in (0x4E4E1E,0x4FE089):
        immediate(p,0x144A,REGULAR+0x3A)
    for p in (0x4E48CA,0x4E4A6F,0x4E4BB3,0x4E4D11,0x6CDC83):
        immediate(p,150,300)
    immediate(0x4E4FA2,250,400)
    for p in (0x4E5043,0x4E508A,0x4FFCAC,0x4FFD4C):
        immediate(p,150,300)
    edits.append((0x4FE890,pack('<H',150),pack('<H',300)))
    for k,(p,end,key,special,normal,manager,idx,dest,stock) in enumerate(LOOKUPS):
        immediate(key,-250,-400)
        immediate(special,-0x10850,EXTRA-400*728)
        immediate(normal,0x1410,REGULAR)
        old=bytes.fromhex(stock)
        at=code_base+128*k
        op=bytearray()
        def cmp_id(value):
            op.extend(bytes((0x81,0xf8+idx))+_u(value))
        cmp_id(450)
        if p==0x4DADB0:
            op.extend(b'\x72\x03\x31\xc0\xc3')  # jb valid, else xor eax,eax / ret
        else:
            op.extend(_jcc(at+len(op),0x83,SKIP[p]))
        cmp_id(400)
        op.extend(b'\x73\x00')
        special_branch=len(op)-1
        cmp_id(300)
        op.extend(b'\x72\x00')
        actor_branch=len(op)-1
        temp=next(i for i in range(4) if i not in (manager,idx,dest))
        op.extend(bytes((0x50+temp,0x69,0xc0+8*temp+idx))+_u(792))
        op.extend(bytes((0x8d,0x84+8*dest,8*temp+manager))+_u(MOUNTS-300*792))
        op.append(0x58+temp)
        op.extend(_jmp(at+len(op),end))
        for branch in (special_branch,actor_branch):
            op[branch]=len(op)-branch-1
        op.extend(old)
        op.extend(_jmp(at+len(op),p+len(old)))
        redirect(p,old,at,op)
    # Ordinary constructor rejects invalid keys before testing occupancy.
    at=code_base+0xC00
    p=0x4E4E10
    old=bytes.fromhex('8b54240469c0d8020000')
    op=b'\x3d'+_u(300)+_jcc(at+5,0x83,0x4E4E25)+old+_jmp(at+21,p+10)
    redirect(p,old,at,op)
    # The player dispatcher also takes ordinary/special calls (EDX=2).
    # Protect the two player key words from invalid seat numbers and IDs.
    at=code_base+0xC80
    p=0x4FE3BA
    old=bytes.fromhex('8b7c240c7448')
    op=old[:4]+_jcc(at+4,0x84,0x4FE408)+_jcc(at+10,0x87,0x4FE429)
    op+=b'\x81\xff'+_u(300)+_jcc(at+22,0x83,0x4FE429)+_jmp(at+28,0x4FE3C0)
    redirect(p,old,at,op)
    # Class-specific removal. EAX was zero-extended from the owner word.
    # Horses are owned by their own release code, never a field actor row.
    at=code_base+0xD00
    p=0x4E969B
    old=bytes.fromhex('663dfa007c1a663d2b017f14')
    op=b'\x3d'+_u(300)+_jcc(at+5,0x82,0x4E96BB)
    op+=b'\x3d'+_u(400)+_jcc(at+16,0x82,0x4E96CF)
    op+=b'\x3d'+_u(450)+_jcc(at+27,0x82,0x4E96A7)+_jmp(at+33,0x4E96CF)
    redirect(p,old,at,op)
    return tuple(sorted(edits))
