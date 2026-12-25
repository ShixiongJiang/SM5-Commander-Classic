"""Match battle name references and HUD glyphs to verified deployment aliases.

Created names use immutable, private text storage. The stock strings, executable
code, deployment rows, saved game and model resources are left untouched.
"""
import actor_layout as slots_tc
import time,struct,hashlib
from independent import writable
from overhead import Overhead
from player_gauge import PlayerGauge
import ctypes as ct
from battledata import Game,Region,query,pack,ints,Z,iswindow,k,function,P,w,HERE
from campaign import name,INDEX,identify
from combat import battle,ptr
from map_markers import pause_open
from orders import log,writebytes
import officer_font

TABLE=0x7503d0
LARGER={0x768688:(72,)}        # the body table when more_models.py has enlarged it
COUNT=326
FIRST=0x71e5c4
def standard(i):return FIRST-8*i

FONT=0x714938
FONT_HASH='64abe174cfdb20cfb416b6a05f1e4c461e9e44e9f801c9d4b5ed8e9eeee7e0d4'
# Two stock labels contain private font codes in this edition. They are
# valid restoration targets, never extra input characters for user names.
PRIVATE_NAMES={136:('朱儁',bytes.fromhex('a6b6fa40')),281:('劉璝',bytes.fromhex('bc42fa41'))}
def original_bytes(i):
    label=name(i)
    if i in PRIVATE_NAMES and label==PRIVATE_NAMES[i][0]:return PRIVATE_NAMES[i][1]
    try:return label.encode('cp950')
    except UnicodeEncodeError:return b''

def glyph_codes(text):
    if not isinstance(text,str) or not 1<=len(text)<=3:return
    if not all('\u4e00'<=c<='\u9fff' for c in text):return
    try:return tuple(int.from_bytes(c.encode('cp950'),'big') for c in text)
    except UnicodeEncodeError:return

def custom_bindings(scene,font):
    """A physical alias must occur exactly once, including hosted extra squads."""
    profiles=getattr(scene,'custom',None)
    if not isinstance(profiles,dict) or not profiles or not font:return {}
    aliases=getattr(scene,'aliases',{})
    models=getattr(scene,'models',{})
    native=[r for row in scene.rows for r in row[12::2]]
    out={}
    for role,profile in profiles.items():
        if type(role)!=int or role<4000 or not isinstance(profile,dict):continue
        alias=models.get(role)
        look=profile.get('look')
        if (type(alias)!=int or not 41<=alias<COUNT or aliases.get(alias)!=role
                or type(look)!=int or not 0<=look<COUNT or native.count(alias)!=1
                or list(models.values()).count(alias)!=1 or list(aliases.values()).count(role)!=1):continue
        text=profile.get('name')
        codes=glyph_codes(text)
        if codes and all(code in font for code in codes):out[alias]=(role,text)
    return out

def private_text_page(g):
    # A single page of non-executable, read/write character data. It lives
    # until SM5 exits because screen transitions may retain string pointers.
    reserve=function(k,'VirtualAllocEx',P,P,P,Z,w.DWORD,w.DWORD)
    return reserve(g.h,None,4096,0x3000,4)

class NameText:
    """Publish an eight-byte, NUL-terminated CP950 string only after readback."""
    def __init__(self,g):
        self.g=g
        self.page=None
        self.used=0
        self.addresses={}
        self.native=None
    def encoded(self,text):
        # SM5 rebuilds the list and the selected officer's detail every
        # frame. Give both the same native text run and ordinary glyph width.
        if any(c in officer_font.GLYPHS for c in text):
            if self.native is None:self.native=officer_font.native_menu()
            if self.native:text=text.translate(officer_font.MENU_KEYS)
        return text.encode('cp950').ljust(8,b'\0')
    def store(self,text,valid):
        if not glyph_codes(text) or not valid():return
        raw=self.encoded(text)
        if raw in self.addresses:
            at=self.addresses[raw]
            return at if self.g.read(at,8)==raw else None
        if self.page is None:self.page=private_text_page(self.g) or 0
        if (not 0x10000<=self.page<=0x7ffef000 or self.page%4096 or self.used>=4096
                or not writable(self.g,self.page,4096)):return
        at=self.page+self.used
        if self.g.read(at,8)!=bytes(8) or not valid():return
        self.used+=8
        done=Z()
        if (writebytes(self.g.h,at,raw,8,ct.byref(done)) and done.value==8
                and self.g.read(at,8)==raw):
            self.addresses[raw]=at
            return at

def writable_table(g):
    page=Region()
    return bool(query(g.h,TABLE,ct.byref(page),ct.sizeof(page)) and
                page.base<=TABLE and TABLE+4*COUNT<=page.base+page.length and
                page.state==0x1000 and page.protect==4 and page.type==0x1000000)

def mappings(scene):
    # Use only aliases bound by deployment.extend to the active, verified
    # journal. The fixed roster contains each stand-in exactly once.
    if not scene or not scene.models:return {}
    real=[r for row in scene.rows for r in row[12::2] if 0<=r<COUNT]
    return {model:role for role,model in scene.models.items()
            if 0<=role<41<=model<COUNT and scene.aliases.get(model)==role
            and real.count(model)==1 and role not in real}

def loaded_resources(g,base,tag,capacity,start,count):
    raw=g.read(base,16)
    if len(raw)!=16:return
    marker,cap,n,address=ints(raw)
    if marker!=tag or cap not in (capacity,)+LARGER.get(base,()) or not 0<n<=cap or not 0x1000000<=address<0x7fff0000:return
    rows=g.read(address,12*cap)
    if len(rows)!=12*cap or g.read(base,16)!=raw:return
    a=ints(rows)
    return {key for data,key,size in zip(a[::3],a[1::3],a[2::3])
            if data and 0<=key<count and size&0x7fffffff==INDEX[start+key][0]}

def model_report(g,scene,p):
    # Observe only. A descriptor alone cannot prove both assets made it into
    # the native cache. Check actual mesh and costume entries independently.
    if ptr(g,0x75d528)!=p:return
    root=ptr(g,0x75d51c)
    if not 0x1000000<=root<0x7fff0000 or ptr(g,root+4)!=0x768688:return
    bodies=loaded_resources(g,0x768688,0x71fee0,41,933,72)
    skins=loaded_resources(g,0x76869c,0x71ffe8,108,1005,185)
    if bodies is None or skins is None:return
    roles={r:r for row in scene.rows for r in row[12::2] if 0<=r<41}
    roles.update({role:alias for alias,role in mappings(scene).items()})
    missing=[]
    for role,key in roles.items():
        if (g.read(0x76bc88+key*72+12,4)!=pack(role) or role not in bodies
            or not {2*role,2*role+1}&skins):missing.append(name(role))
    if ptr(g,0x75d490)!=p or ptr(g,0x75d51c)!=root:return
    return (f'Musou resources {scene.index} verified {len(roles)-len(missing)}/{len(roles)}'
            +(' missing '+', '.join(missing) if missing else ''))

class NameGlyphs:
    # The HUD builds its own padded glyph arrays before the first battle.
    # Never trust the destination just because the text pointer is correct.
    def __init__(self,g):
        self.g=g
        self.base=0
        self.owned={}
        self.font=None
    def row(self,i):
        a=self.base+0x56+8*i
        return self.g.read(a,8),self.g.read(self.base+0xca6+i,1)
    def matches(self,i,row):
        data,n=row
        raw=original_bytes(i)
        if len(data)!=8 or len(raw) not in (2,4,6,8) or n!=bytes([len(raw)//2]):return False
        keys=struct.unpack('<4H',data)
        codes=struct.unpack('>'+str(len(raw)//2)+'H',raw)
        return (all(k<len(self.font) and self.font[k]==c for k,c in zip(keys,codes))
                and not any(keys[len(codes):]))
    def custom_row(self,text):
        codes=glyph_codes(text)
        if not codes or not self.font:return
        indexes=[]
        for c in codes:
            if c in self.font:indexes.append(self.font.index(c))
            elif c in officer_font.CODES and officer_font.enabled():indexes.append(officer_font.CODES[c])
            else:return
        return struct.pack('<4H',*(indexes+[0]*(4-len(indexes)))),bytes([len(indexes)])
    def change(self,i,old,new,valid):
        if not 41<=i<COUNT:return False
        locs=(self.base+0x56+8*i,self.base+0xca6+i)
        order=(0,1) if old[1]<=new[1] else (1,0)
        expected=list(old)
        def safe():
            return (ptr(self.g,0x75d59c)==self.base and writable(self.g,self.base,0xca6+394)
                    and self.row(i)==tuple(expected))
        for j in order:
            if old[j]==new[j]:continue
            if not valid() or not safe():break
            done=Z()
            if not writebytes(self.g.h,locs[j],new[j],len(new[j]),ct.byref(done)) or done.value!=len(new[j]):break
            expected[j]=new[j]
        if tuple(expected)==new:return self.row(i)==new
        # A failed second write must not leave the new length with the old
        # glyphs. Roll back only if this is still the exact intermediate row.
        j=order[0]
        if expected[j]!=old[j] and safe():
            done=Z()
            writebytes(self.g.h,locs[j],old[j],len(old[j]),ct.byref(done))
        return False
    def update(self,wanted,valid,custom=None):
        if not wanted and not custom and not self.owned:return set()
        base=ptr(self.g,0x75d59c)
        if base!=self.base:
            self.base=base
            self.owned.clear()
        if not 0x1000000<=base<0x7fff0000 or not writable(self.g,base,0xca6+394):return set()
        if self.font is None:
            raw=self.g.read(FONT,5832)
            if len(raw)!=5832:return set()
            self.font=struct.unpack('<2916H',raw)
        if self.g.read(base+0x54,2)!=bytes(2) or not self.matches(13,self.row(13)):return set()
        targets={i:(r,self.row(r)) for i,r in wanted.items() if 41<=i<COUNT and 0<=r<41}
        for i,(r,text) in (custom or {}).items():
            if 41<=i<COUNT and i not in wanted and r>=4000:
                row=self.custom_row(text)
                if row:targets[i]=(r,row)
        for i,(r,old,new) in list(self.owned.items()):
            if self.row(i)!=new:del self.owned[i]
            elif targets.get(i)!=(r,new) and self.change(i,new,old,lambda:True):del self.owned[i]
        verified=set()
        for i,(r,new) in targets.items():
            old=self.row(i)
            if r<41 and not self.matches(r,new):continue
            if old!=new:
                if not self.matches(i,old) or not self.change(i,old,new,valid):continue
                self.owned[i]=(r,old,new)
            verified.add(r)
        return verified

class BattleNames:
    def __init__(self,g):
        self.g=g
        self.owned={}
        self.custom={}
        self.strings=NameText(g)
    def swap(self,index,old,new):
        if not 41<=index<COUNT:return False
        loc=TABLE+4*index
        if not writable_table(self.g) or self.g.read(loc,4)!=pack(old):return False
        done=Z()
        return bool(writebytes(self.g.h,loc,pack(new),4,ct.byref(done)) and done.value==4
                    and self.g.read(loc,4)==pack(new))
    def update(self,scene,valid):
        requested=mappings(scene)
        created={}
        if getattr(scene,'custom',None):
            raw=self.g.read(FONT,5832)
            if len(raw)==5832 and hashlib.sha256(raw).hexdigest()==FONT_HASH:
                codes=set(struct.unpack('<2916H',raw))
                if officer_font.enabled():codes.update(officer_font.CODES)
                created=custom_bindings(scene,codes)
        if not requested and not self.owned and not self.custom and not created:return {}
        data=self.g.read(TABLE,4*COUNT)
        if len(data)!=4*COUNT:return {}
        words=ints(data)
        for model,(role,text,at) in list(self.custom.items()):
            if words[model]!=at:
                del self.custom[model]
            elif (created.get(model)!=(role,text)
                    or self.g.read(at,8)!=self.strings.encoded(text)):
                if self.swap(model,at,standard(model)):
                    words[model]=standard(model)
                    del self.custom[model]
        for model,role in list(self.owned.items()):
            if words[model]!=standard(role):
                del self.owned[model]
            elif requested.get(model)!=role and self.swap(model,standard(role),standard(model)):
                words[model]=standard(model)
                del self.owned[model]
        for model,role in requested.items():
            if model in self.owned or words[model]!=standard(model) or words[role]!=standard(role):continue
            raw=self.g.read(standard(role),8)
            if len(raw)!=8 or raw.split(b'\0')[0]!=name(role).encode('cp950'):continue
            if valid() and self.swap(model,standard(model),standard(role)):
                self.owned[model]=role
        labels={}
        for model,(role,text) in created.items():
            if model in self.owned or model in requested:continue
            if model in self.custom:
                old,previous,at=self.custom[model]
                if (old==role and previous==text
                        and self.g.read(at,8)==self.strings.encoded(text)):
                    labels[model]=(role,text)
                continue
            if words[model]!=standard(model):continue
            raw=self.g.read(standard(model),8)
            stock=original_bytes(model)
            if not stock or len(raw)!=8 or raw.split(b'\0')[0]!=stock or not valid():continue
            # HUD glyphs have separate storage. They can still represent the
            # officer when a read-only pointer table prevents native text.
            labels[model]=(role,text)
            if not writable_table(self.g):continue
            at=self.strings.store(text,valid)
            if at and valid() and self.swap(model,standard(model),at):
                self.custom[model]=(role,text,at)
        return labels
    def restore(self):
        self.update(None,lambda:False)

def name_scene(g):
    """Identify the active roster, including the prebattle information menu."""
    link=battle(g)
    if link:return link[0],g.scene
    # SM5 already displays officer names at frame zero. Its actor pool is
    # still empty (600 free, capacity 600), so the combat guard rejects it.
    # Accept this state for names only, with the actual menu and deployment.
    if g.read(0x768110,4)!=pack(0) or not pause_open(g):return
    p=ptr(g,0x75d490)
    sim=ptr(g,0x75d544)
    a=ptr(g,0x75d51c)
    if (p<0x1000000 or a<0x1000000 or sim!=p+slots_tc.SIM
            or ptr(g,0x75d498)!=p-slots_tc.BEFORE or ptr(g,0x75d494)!=0x7b5898
            or ptr(g,0x7b5898+0x1f0)!=1 or ptr(g,p+0x35190)!=slots_tc.COUNT
            or g.read(sim+0x54f60,8)!=pack(sim+slots_tc.QUEUES,slots_tc.COUNT)
            or ptr(g,0x75d53c)!=0x7680f0 or ptr(g,a+8)!=a+0x90
            or g.read(a+0x90+0x46e48,4)!=struct.pack('<hh',600,600)
            or not writable(g,p,0x35200) or not writable(g,a,slots_tc.BODY_RANGE)):return
    sc=identify(g,p+slots_tc.STAGE)
    if sc and ptr(g,0x75d490)==p:return p,sc

def watch():
    # Separate from the menu and combat worker so their refresh cycles
    # cannot change the display mapping or reset in-battle timers.
    singleton=function(k,'CreateMutexW',P,P,w.BOOL,w.LPCWSTR)
    lock=singleton(None,False,'Local\\SM5CommanderDisplayNames_v1')
    if not lock or ct.get_last_error()==183:return
    for _ in range(90):
        try:
            g=Game(True)
            break
        except RuntimeError:time.sleep(1)
    else:return
    names=BattleNames(g)
    glyphs=NameGlyphs(g)
    gauges=Overhead()
    player_gauge=PlayerGauge()
    labels=set()
    try:
        last={}
        checked=None
        while iswindow(g.win):
            for display in (gauges,player_gauge):
                message=display.poll(g)
                if message:
                    try:log(message)
                    except OSError:pass
            link=None if (HERE/'combat.off').exists() else name_scene(g)
            if link and g.read(0x7b5898+0x98,8)==pack(0,0):
                p,sc=link
                valid=lambda:(ptr(g,0x75d490)==p and
                             g.read(p+slots_tc.STAGE,200)==sc.raw[:200] and
                             g.read(p+slots_tc.STAGE+200,4608)==sc.parts[1])
                custom=names.update(sc,valid)
                correct=glyphs.update(names.owned,valid,custom)
                if correct!=labels:
                    labels=correct
                    created={r:text for r,text in custom.values()}
                    log('Chinese overhead labels verified '+str([created[i] if i in created else name(i) for i in sorted(labels)]))
                if sc.models and checked!=(p,sc.index):
                    report=model_report(g,sc,p)
                    if report:
                        log(report)
                        checked=(p,sc.index)
            else:
                glyphs.update({},lambda:False)
                labels=set()
                names.restore()
                checked=None
            if last!=names.owned:
                log('Chinese officer labels '+str([name(i) for i in names.owned.values()]))
                last=names.owned.copy()
            time.sleep(.22)
    finally:
        if iswindow(g.win):
            glyphs.update({},lambda:False)
            names.restore()
        g.release()

if __name__=='__main__':
    try:watch()
    except Exception:
        import traceback
        log(traceback.format_exc())
