"""SM5/TC battle radar sprites for the command maps. No game writes."""
from functools import lru_cache
from hashlib import sha256
from math import cos, floor, radians, sin
from campaign import LIVE, START
from struct import pack
from zlib import compress, crc32

ARCHIVE = LIVE
_SIZES = {'officer': 10, 'soldier': 8, 'player': 14}
# Same field colours as native_sight. The white officer ring is drawn
# over the soldier dot, using the highlights from the SM5 overview.
_TEAMS = (((42, 74, 182), (183, 192, 247)), ((182, 40, 40), (255, 177, 169)),
          ((208, 159, 24), (255, 238, 143)))
_RECORD = START[5]  # LINKDATA_T.IDX entry 5
# LZP2 token boundaries and the first required byte in the decoded window.
# Just 34,087 bytes total. Check each compressed slice before decoding it.
_ARROW = (250239, 269797, 2048, 'f8992760783b1f2727d26c4bab1519ea42787015f19f38b463e298d5c85f7805')
_DOTS = (1737537, 1752066, 18495, '7d1c86a3ef753fb8634f19b96c927de3c6d2742d310820597007e1675f4ecca6')


def _window(f, spec, stride, width, count):
    start, end, offset, digest = spec
    f.seek(_RECORD + start)
    data = f.read(end - start)
    if sha256(data).hexdigest() != digest:
        return None
    # These particular texels have no references before the checked slice.
    buf = unpack_tokens(data, 2048, 1 << 20)
    return b''.join(buf[q:q+width] for q in range(offset, offset+count*stride, stride))


def unpack_tokens(data, prefix, limit):
    """Decode one complete SM5 LZP2 payload or an authenticated HUD window."""
    buf = bytearray(prefix)
    p = 0
    while p < len(data) and len(buf)<limit:
        b = data[p]
        p += 1
        if b < 64:
            if not b or p+b>len(data):raise ValueError("invalid literal")
            buf.extend(data[p:p+b])
            p += b
        elif b < 128:
            if p+2>len(data):raise ValueError("missing run")
            n = 4 + ((b & 63) << 8) + data[p]
            buf.extend(data[p+1:p+2] * n)
            p += 2
        else:
            back = 1 + ((b & 7) << 8) + data[p]
            n = 3 + ((b - 128) >> 3)
            p += 1
            if back>len(buf):raise ValueError("invalid reference")
            if n <= back:
                buf.extend(buf[len(buf)-back:len(buf)-back+n])
            else:
                buf.extend((buf[-back:] * ((n+back-1)//back))[:n])
        if len(buf)>limit:raise ValueError("overlong texture")
    return buf


def _mask(blocks, col):
    """Alpha plane of one of the two white 16×16 BC3 sprites."""
    out = bytearray(256)
    for y in range(4):
        for x in range(4):
            p = (8*y + 4*col + x)*16
            a, b = blocks[p:p+2]
            n = 7 if a > b else 5
            values = [a, b] + [((n-j)*a + j*b)//n for j in range(1, n)] + [0, 255]
            bits = int.from_bytes(blocks[p+2:p+8], 'little')
            for k in range(16):
                out[(4*y+k//4)*16+4*x+k%4] = values[bits & 7]
                bits >>= 3
    return bytes(out)


@lru_cache(maxsize=1)
def _sprites(archive):
    try:
        with open(archive, 'rb') as f:
            # GT1G 25, BGRA8, 1024×1024, (1000,64)..(1016,80).
            arrow = _window(f, _ARROW, 4096, 64, 16)
            # GT1G 26, BC3, 2048×1024, (2016,132)..(2048,148).
            # These UVs match both troop slots in native_sight.UV.
            dots = _window(f, _DOTS, 8192, 128, 4)
    except OSError:
        return {}
    out = {}
    if arrow:
        out['player', 0] = [(r,g,b,a) for b,g,r,a in zip(*[arrow[j::4] for j in range(4)])]
    if dots:
        dot, ring = _mask(dots, 0), _mask(dots, 1)
        for team, (base, light) in enumerate(_TEAMS):
            out['soldier', team] = [(*base, a*224//255) for a in dot]
            out['officer', team] = [
                (*((u*(255-m) + v*m + 127)//255 for u,v in zip(base, light)), a)
                for a,m in zip(dot, ring)]
    return out


def _pixels(src, n, angle):
    """Rotate clockwise from north, filtering in premultiplied alpha."""
    dx, dy = cos(radians(angle))*16/n, sin(radians(angle))*16/n
    out = bytearray()
    for row in range(n):
        y = row + .5 - n*.5
        for col in range(n):
            x = col + .5 - n*.5
            u, v = x*dx + y*dy + 7.5, y*dx - x*dy + 7.5
            i, j = floor(u), floor(v)
            fx, fy = u-i, v-j
            red = green = blue = alpha = 0.
            for bx, by, w in ((i,j,(1-fx)*(1-fy)), (i+1,j,fx*(1-fy)),
                              (i,j+1,(1-fx)*fy), (i+1,j+1,fx*fy)):
                if w and 0 <= bx < 16 and 0 <= by < 16:
                    r,g,b,a = src[16*by + bx]
                    w *= a
                    red += r*w
                    green += g*w
                    blue += b*w
                    alpha += w
            if alpha:
                out.extend((round(red/alpha), round(green/alpha), round(blue/alpha), round(alpha)))
            else:
                out.extend(bytes(4))
    return bytes(out)


def _png(n, rgba):
    def chunk(tag, data):
        return pack('>I',len(data)) + tag + data + pack('>I',crc32(tag+data))
    raw = b''.join(b'\0'+rgba[i:i+n*4] for i in range(0,len(rgba),n*4))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR',pack('>2I5B',n,n,8,6,0,0,0))
            + chunk(b'IDAT',compress(raw,1)) + chunk(b'IEND',b''))


def photo(canvas, kind, side=0, size=None, heading=0):
    """Cached Tk image, or None on headless panels and unsupported archives."""
    if not hasattr(canvas, 'tk') or kind not in _SIZES:
        return None
    n = max(4,min(48,round(size or _SIZES[kind])))
    angle = round(heading/7.5)%48*7.5 if kind == 'player' else 0
    if kind == 'player':
        side = 0
    cache = getattr(canvas, '_sm5_radar_icons', None)
    if cache is None:
        cache = canvas._sm5_radar_icons = {}
    key = ARCHIVE,kind,side,n,angle
    if key not in cache:
        src = _sprites(ARCHIVE).get((kind,side))
        if not src:
            return None
        import tkinter as tk
        try:
            cache[key] = tk.PhotoImage(master=canvas, data=_png(n, _pixels(src,n,angle)), format='png')
        except tk.TclError:
            return None
    return cache[key]


def draw(canvas, kind, x, y, side=0, size=None, heading=0):
    icon = photo(canvas, kind, side, size, heading)
    if icon is None:
        return False
    canvas.create_image(round(x),round(y),anchor='center',image=icon)
    return True
