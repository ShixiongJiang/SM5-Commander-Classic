"""Reusable officer profiles for the local command panel.

Logical identities never enter an SM5 record. Entries are append-only so that
a profile already referenced by a staged deployment always means the same
thing. Subsequent edits are stored separately from the original profiles.
"""
from mod_paths import ASSETS
from functools import lru_cache
from pathlib import Path
import hashlib,json,os,struct,sys,tempfile
from scenario import HERE
from collections import ChainMap
from historical import OFFICERS,EXTRA_TRAITS,NAMES
from officer_font import CODES as EXTENDED_CODES

FIRST=5000
LIMIT=32767
# One familiar example of every distinct ordinary body/motion/weapon kit.
ORDINARY_LOOKS=(44,80,83,49,65,73,206)
LOOKS=ORDINARY_LOOKS+tuple(range(41))
FAMILIES=('神速','強襲','齊射','火計','落石')
VARIANTS=('神速',)*3+('強襲',)*2+('齊射',)*4+('火計',)*2+('落石',)*2
CATALOG=HERE/'Deployments'/'custom-generals.json'
FONT_SHA='64abe174cfdb20cfb416b6a05f1e4c461e9e44e9f801c9d4b5ed8e9eeee7e0d4'

@lru_cache(None)
def glyphs():
    # Same verified character code table, directly from the local game.
    with (HERE.parent/'SM5_WIN.exe').open('rb') as f:
        f.seek(0x314938)
        data=f.read(5832)
    if hashlib.sha256(data).hexdigest()==FONT_SHA:
        return frozenset(struct.unpack('<2916H',data)).union(EXTENDED_CODES)
    raise ValueError('找不到可核對的遊戲字形表')

@lru_cache(None)
def tags():
    data=json.loads((ASSETS/'traits.json').read_text('utf8')).values()
    return (frozenset(t for r in data for t in r['labels'])-{r.get('signature') for r in data}) | frozenset(EXTRA_TRAITS)

@lru_cache(None)
def originals():
    return {r[0] for r in json.loads((ASSETS/'ratings.json').read_text('utf8')).values()}

def validate(entry,*,existing=False):
    if not isinstance(entry,dict) or entry.keys()!={'name','look','stats','labels','skill'}:
        raise ValueError('自創武將資料不完整')
    name=entry['name']
    if not isinstance(name,str) or not 1<=len(name)<=3:
        raise ValueError('請輸入一至三個遊戲可顯示的漢字')
    if name in originals():raise ValueError('與原有武將同名，請另取姓名')
    if not existing and name in NAMES:raise ValueError('與三國志14武將同名，請另取姓名')
    for c in name:
        try:code=int.from_bytes(c.encode('cp950'),'big')
        except UnicodeEncodeError:code=-1
        if not '\u4e00'<=c<='\u9fff' or code not in glyphs():
            raise ValueError('遊戲字庫沒有「'+c+'」，請改用其他繁體漢字')
    if type(entry['look'])!=int or entry['look'] not in LOOKS:
        raise ValueError('請選擇武將外觀與配套武器')
    v=entry['stats']
    if not isinstance(v,list) or len(v)!=4 or not all(type(x)==int and 1<=x<=100 for x in v):
        raise ValueError('統、勇、智、魅各為 1 到 100 的整數')
    t=entry['labels']
    if not isinstance(t,list) or len(t)>6 or not all(isinstance(k,str) and k in tags() for k in t) or len(t)!=len(set(t)):
        raise ValueError('請選至多六個不同的通用個性')
    if entry['skill'] not in FAMILIES:raise ValueError('請選擇特殊技')
    return dict(name=name,look=entry['look'],stats=list(v),labels=list(t),skill=entry['skill'])

def read():
    if not CATALOG.exists():return {}
    doc=json.loads(CATALOG.read_text('utf-8-sig'))
    if not isinstance(doc,dict) or doc.get('version')!=1 or not isinstance(doc.get('officers'),dict):
        raise ValueError('無法辨識自創武將名冊')
    rows={}
    for key,entry in doc['officers'].items():
        if not key.isdecimal() or str(int(key))!=key or not FIRST<=int(key)<=LIMIT:
            raise ValueError('武將編號不正確')
        rows[int(key)]=validate(entry,existing=True)
    # Older files may contain an archived list. All identities remain selectable.
    if len({v['name'] for v in rows.values()})!=len(rows):
        raise ValueError('自創武將名冊內容有誤')
    return rows

try:PROFILES=read()
except (ValueError,OSError):
    # A broken optional file must not stop the unmodified campaign or
    # overwrite its own contents. Re-read strictly on any editor write.
    PROFILES={}

VIRTUAL=ChainMap(PROFILES,OFFICERS)
def register(roles):
    for i,v in VIRTUAL.items():roles[i]=[v['name'],v.get('source',v['name']),*v['stats']]
    from officer_edits import apply_ratings
    apply_ratings(roles)

def update_catalog(entry):
    # Check for edits by a second panel under a short, process-owned lock.
    import msvcrt
    CATALOG.parent.mkdir(parents=True,exist_ok=True)
    with CATALOG.with_suffix('.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        try:
            rows=read()
            if any(rows.get(i)!=r for i,r in PROFILES.items()):
                raise ValueError('名冊已由另一個視窗變更，請重開軍令')
            row=validate(entry)
            if any(v['name']==row['name'] for v in rows.values()):
                raise ValueError('名冊已有同名武將，請另取姓名')
            idx=max(rows,default=FIRST-1)+1
            if idx>LIMIT:raise ValueError('武將編號已用完')
            rows[idx]=row
            doc=dict(version=1,officers=rows)
            raw=json.dumps(doc,ensure_ascii=False,indent=2).encode('utf8')
            fd,tmp=tempfile.mkstemp(dir=CATALOG.parent,prefix='.officers-',suffix='.tmp')
            try:
                with os.fdopen(fd,'wb') as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp,CATALOG)
            finally:Path(tmp).unlink(missing_ok=True)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
    PROFILES.update(rows)
    from campaign import ROLES
    register(ROLES)
    from personality import register_profiles
    register_profiles()
    s=sys.modules.get('skills')
    if s is not None:s.register_profiles()
    return idx

def kit(table,r):
    stock={182:(45,41,41),194:(43,43,43),273:(44,44,44),323:(43,43,43)}
    return struct.pack('<3I',*stock[r]) if r in stock else table[72*r+12:72*r+24]

def bind(models,used,avoid,table):
    """Match native skill families without changing a stock descriptor."""
    custom=sorted(used & VIRTUAL.keys())
    if not custom:return models
    free=set(range(41,326))-used-set(models.values())-set(avoid)
    def family(r):return VARIANTS[struct.unpack_from('<I',table,72*r+60)[0]]
    for role in custom:
        r=VIRTUAL[role]
        choices=[i for i in free if family(i)==r['skill']]
        if not choices:raise ValueError('本關沒有可用的'+r['skill']+'武將位置，請選另一種特殊技')
        # Prefer an already matching body and weapon, otherwise the ordinary
        # martial model. Actual body/weapon selection happens at stage load.
        alias=min(choices,key=lambda i:(kit(table,i)!=kit(table,r['look']),kit(table,i)[:4]!=struct.pack('<I',43),-i))
        models[role]=alias
        free.remove(alias)
    return models
