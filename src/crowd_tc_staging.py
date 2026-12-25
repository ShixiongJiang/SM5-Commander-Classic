"""Optional TC staging exhaustion guards, independent of mesh count.

Use guards at a free scratch address such as render_base+0x1800, after the
two render_edits.py blocks. No allocator or engine lifetime changes.
"""
from struct import pack

def _w(x):return pack('<I',x&0xffffffff)

def edits(code_base):
    if not 0<code_base<0xffffffff-0x800:raise ValueError('scratch address')
    buf=bytearray()
    def here():return code_base+len(buf)
    def emit(h):buf.extend(bytes.fromhex(h))
    def branch(h,dest):
        emit(h)
        buf.extend(_w(dest-here()-4))
    def target(address,expected):
        expected=bytes.fromhex(expected)
        assert len(expected)>=5
        return address,expected,b'\xe9'+_w(here()-address-5)+b'\x90'*(len(expected)-5)
    # The TC extended-bone allocator originally left a small nonzero
    # integer (the requested size) in the auxiliary matrix field on failure.
    yield 0x501440,bytes.fromhex('33d203fa85d2'),bytes.fromhex('33d233ff85d2')
    # Native banks rotate at frame start. Zero only invalid capacities.
    yield target(0x505aae,'c7450400000000')
    emit('c7450400000000 837d0000 7409 817d0800004800 7607 c7450800000000')
    branch('e9',0x505ab5)
    # Check the post-allocation primary matrix. On failure, spend no more
    # of this frame's bank. Late dependent attachments must not be queued.
    # Both native view fades return to visible on the next successful prep.
    yield target(0x505ae2,'57568d4b28')
    emit('837e4000')
    good=here()+6+3+3+10+10+5
    branch('0f85',good)
    emit('8b4508 894504 c7864005000000000000 c7864405000000000000')
    branch('e9',0x505aec)
    assert here()==good
    emit('57568d4b28')
    branch('e9',0x505ae7)
    # Static objects use +0x90 primary and +0xa8 secondary matrices.
    yield target(0x505b14,'8b54241881e203000080')
    emit('83bf9000000000')
    branch('0f85',here()+6+3+3+5)
    emit('8b4508 894504')
    branch('e9',0x505b65)
    emit('8b54241881e203000080')
    branch('e9',0x505b1e)
    # Later worker phases rely on matrices being available. Never skip the
    # loop's next-item step, even if the current node could not be staged.
    yield target(0x505bb0,'56e84ac0ffff')
    emit('837e4000')
    branch('0f84',0x505bbe)
    emit('56')
    branch('e8',0x501c00)
    branch('e9',0x505bb6)
    yield target(0x505bd1,'e8eadfffff')
    emit('83be9000000000')
    branch('0f84',0x505bef)
    branch('e8',0x503bc0)
    branch('e9',0x505bd6)
    yield target(0x505c35,'80be6c05000001')
    emit('85f6')
    branch('0f84',0x505c8b)
    emit('837e4000')
    branch('0f84',0x505c80)
    emit('80be6c05000001')
    branch('e9',0x505c3c)
    # Static scene objects have no character fade fields.
    yield target(0x506301,'80bdb600000000')
    emit('83bd9000000000')
    branch('0f84',0x5063e1)
    emit('80bdb600000000')
    branch('e9',0x506308)
    assert len(buf)<=0x800
    yield code_base,None,bytes(buf)
