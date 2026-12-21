"""Chinese SM5 battle reports. Compose native records, never write to SM5.

The game owns both arrays and plays their opening, text and closing phases.
A regular report uses at most 25 of 40 text slots. Dialogue uses the same
slots and a separate backdrop, so prepare only against an idle display.
"""
from functools import lru_cache
from hashlib import sha256
from struct import pack, unpack, unpack_from

from order_notices import ARMY, SITE, TEXT
import officer_font

MESSAGE = 0x75d5e4
FONT_CTX = 0x75d59c
FONT = 0x714938
WIDTHS = 0x717418
COLOURS = 0x754ab8
SIZE = 0x958
LIMIT = 25
FONT_HASH = '64abe174cfdb20cfb416b6a05f1e4c461e9e44e9f801c9d4b5ed8e9eeee7e0d4'
WIDTH_HASH = '74dc2734d5780a701b8b47601d0028557a8f2152fb23afbbd860f941d5fe3dad'
# Game colour control codes 0, 1, 2, 4. The native channel order is ABGR.
COLOUR = {TEXT:0, ARMY[0]:1, ARMY[1]:2, SITE:4}
PALETTE = (0xff181818,0xffc03800,0xff201cba,0xff0058d0,
           0xff007490,0xff008000,0xff6c6c6c,0xffebebeb)
# SM5 has two private name codes in this edition.
PRIVATE = {'儁':0xfa40,'璝':0xfa41}


def word(b,addr):
    raw=b.read(addr,4)
    return unpack('<I',raw)[0] if len(raw)==4 else 0


def pointer(v):
    return 0x1000000<=v<0x7ffef000 and v%4==0


@lru_cache(maxsize=1)
def tables(raw,widths):
    if sha256(raw).hexdigest()!=FONT_HASH or sha256(widths).hexdigest()!=WIDTH_HASH:
        return None
    return ({code:i for i,code in enumerate(unpack('<2916H',raw))},
            unpack('<96f',widths))


def cells(ch,indices,widths):
    if ' '<=ch<='~':
        # The half-width ASCII strip is the bottom 32 pixels of the sheet.
        i=ord(ch)-32
        return i/128,63/64,(i+1)/128,1.,16,widths[i]
    if ch in officer_font.GLYPHS and officer_font.enabled():
        i=officer_font.GLYPHS[ch]
    else:
        code=PRIVATE.get(ch)
        if code is None:
            try:code=int.from_bytes(ch.encode('cp950'),'big')
            except UnicodeError:code=None
        i=indices.get(code)
        if i is None:
            # Never forward unknown glyph indices to the native renderer.
            i=indices[int.from_bytes('？'.encode('cp950'),'big')]
    y,x=divmod(i,64)
    return x/64,y/64,(x+1)/64,(y+1)/64,32,32


def runs(spans):
    """Keep the caster, target, type, outcome and time for long tactics."""
    if sum(len(text) for text,_ in spans)>LIMIT:
        spans=[(text.replace('，持續','').replace('　成功','成功'),ink)
               for text,ink in spans]
    if sum(len(text) for text,_ in spans)>LIMIT:
        spans=[(text,ink) for text,ink in spans if text!='施展']
    row=[(ch,COLOUR.get(ink,0)) for text,ink in spans for ch in text]
    if len(row)>LIMIT:
        # Exceptionally long user labels must not overrun the report slots.
        row=row[:12]+[('…',0)]+row[-12:]
    return row


def ribbon(theme):
    # 2048 x 1024 native HUD atlas. Three quads share the same UVs.
    left=(2018+8*theme)/2048
    right=left+4/2048
    return pack('<8f',left,0.,right,0.,left,56/1024,right,56/1024)


def compose(raw,font_texture,atlas,chars,notice):
    """Build (relative offset, original bytes, new bytes), phase last."""
    if len(raw)!=SIZE or raw[0] not in (0,1) or raw[12] not in (0,1):return []
    phase,count=unpack_from('<2I',raw,4)
    if phase or count>40 or not notice.spans or not chars:return []
    if not pointer(font_texture) or not pointer(atlas) or font_texture==atlas:return []
    row=runs(notice.spans)
    if not row:return []
    theme=3 if notice.spans[0][1]==ARMY[1] else 1
    edits=[]
    def put(offset,new):
        old=raw[offset:offset+len(new)]
        if old!=new:edits.append((offset,old,new))
    # SM5 holds the edge fade in the native quads. Only their UVs change.
    for i in range(3):
        at=0x834+i*96
        if unpack_from('<III',raw,at)!=(0x72122c,0x300001,atlas):return []
        put(at+12,ribbon(theme))
    put(0x954,pack('<I',theme))
    glyphs=[(cells(ch,*chars),ink) for ch,ink in row]
    x=640.-sum(cell[-1] for cell,_ in glyphs)*.5
    y=344. if raw[0] else 508.
    for i,((l,t,r,b,width,advance),ink) in enumerate(glyphs):
        at=0x14+i*52
        tag,style,tex=unpack_from('<III',raw,at)
        if tag!=0x721220 or style!=0x300000 or tex not in (0,font_texture):return []
        # Preserve the sprite header and use only the live font texture.
        # Never publish an address sourced from mod text or a previous session.
        if not tex:put(at+8,pack('<I',font_texture))
        put(at+12,pack('<4fI4fI',l,t,r,b,PALETTE[ink],x,y,x+width,y+32.,0))
        x+=advance
    put(8,pack('<I',len(row))+b'\0')
    put(0x10,bytes(4))
    put(4,pack('<I',1))
    return edits


def prepare(b,msg,notice):
    """Return non-overlapping absolute edits. Caller must recheck before publishing."""
    if not pointer(msg) or word(b,MESSAGE)!=msg:return []
    raw=b.read(msg,SIZE)
    if len(raw)!=SIZE or raw[4:8]!=bytes(4):return []
    context=word(b,FONT_CTX)
    resources=word(b,0x75d5e8)
    if not pointer(context) or not pointer(resources):return []
    font_texture=word(b,context+4)
    header=word(b,resources)
    if not pointer(header):return []
    textures=word(b,header+16)
    if not pointer(textures):return []
    atlas=word(b,textures+0x68)
    if b.read(COLOURS,32)!=pack('<8I',*PALETTE):return []
    chars=tables(b.read(FONT,5832),b.read(WIDTHS,384))
    edits=compose(raw,font_texture,atlas,chars,notice)
    if not edits or word(b,MESSAGE)!=msg or b.read(msg+4,4)!=bytes(4):return []
    return [(msg+off,old,new) for off,old,new in edits]
