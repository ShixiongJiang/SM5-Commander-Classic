"""TC physical collision tree, separate from the AI spatial index.

The original frame buffer has 600 20-byte references immediately before
the root. Bodies can occupy multiple cells and a split makes more copies.
Keep the root, the two u16 counters and the allocation size in place.
Partition the node storage so references can never run into the tree.
"""
from struct import pack

ROOT = 0x2ee0
NODE_LIMIT = 0x2800
REFERENCES = ROOT + 32 * NODE_LIMIT
REF_LIMIT = 12800
COUNTERS = 0x92ee0
assert REFERENCES + REF_LIMIT * 20 <= COUNTERS and REF_LIMIT < 32768

def word(n):
    return pack('<I', n & 0xffffffff)

def jump(pc, dest):
    return b'\xe9' + word(dest-pc-5)

def edits(base):
    # These two area sizes used to be independent assumptions. The engine
    # already checks the four-child allocation at each subdivision.
    yield 0x4d9b7e, b'\x81\xfe'+word(0x4800), b'\x81\xfe'+word(NODE_LIMIT)
    helpers=bytearray()
    def extend(site,old,code):
        start=base+len(helpers)
        helpers.extend(code)
        helpers.extend(jump(base+len(helpers),site+len(old)))
        return site,old,jump(site,start).ljust(len(old),b'\x90')

    # Reread the real per-frame reference count at each reservation. When
    # full, take the native no-entry exit before incrementing or linking.
    # The split path restores EBX from the parent's stack on that exit.
    load=bytes.fromhex('0fb793e22e0900')
    for site,tail,form,skip in (
            (0x4d9ad8,'0fbfca 8d0c89 8d0c8b','8d0c92 8d8c8b',0x4d9aca),
            (0x4d9dab,'0fbfc2 8d0480 8d0483','8d0492 8d8483',0x4d9e51)):
        start=base+len(helpers)
        body=load+b'\x81\xfa'+word(REF_LIMIT)+b'\x0f\x83'
        body+=word(skip-(start+len(body)+4))
        body+=bytes.fromhex(form)+word(REFERENCES)
        yield extend(site,load+bytes.fromhex(tail),body)

    # A leaf's byte is a threshold hint. Traversal uses the linked list.
    # A full leaf must not masquerade as an empty one on its 256th entry.
    for site,old,amount,reg in (
            (0x4d9b49,'00481c 88481d',3,0x78),
            (0x4d9b60,'00481c 88481d',3,0x78),
            (0x4d9ccd,'80401c01 897004',4,0x78),
            (0x4d9e39,'80421c01 894cec24',4,0x7a)):
        raw=bytes.fromhex(old)
        yield extend(site,raw,bytes((0x80,reg,0x1c,0xff,0x74,amount))+raw)
    assert len(helpers)<0x1000
    yield base,None,bytes(helpers)
