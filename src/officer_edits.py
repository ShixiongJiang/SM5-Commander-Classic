"""Saved officer overrides. IDs, names, signature traits and original records stay fixed.

This module is also used during campaign import. Keep it independent of the
combat modules until they have registered their own in-memory tables.
"""
from mod_paths import ASSETS
import json,os,sys,tempfile
from pathlib import Path
import custom_generals as lib

def _stock():
    ratings=json.loads((ASSETS/'ratings.json').read_text('utf8'))
    traits=json.loads((ASSETS/'traits.json').read_text('utf8'))
    return {int(i):dict(name=row[0],stats=row[2:],look=None,labels=traits[i]['labels'],
                        signature=traits[i].get('signature')) for i,row in ratings.items()}

_STOCK=_stock()

def _original(role):
    if type(role)==int:
        if role in _STOCK:return _STOCK[role]
        if role in lib.VIRTUAL:return lib.VIRTUAL[role]
    raise ValueError('找不到武將')

def get(role,original=False):
    row=_original(role)
    if not original:row=_edits.get(role,row)
    return dict(stats=list(row['stats']),labels=list(row['labels']),look=row['look'])

def modified(role):
    return role in _edits

def look(role):
    """Only a changed appearance requests a model swap. Model zero is valid."""
    if role in _edits:
        value=_edits[role]['look']
        if value!=_original(role)['look']:return value

def _validate(role,row):
    base=_original(role)
    if not isinstance(row,dict) or row.keys()!={'stats','labels','look'}:
        raise ValueError('武將資料不完整')
    stats,labels,model=row['stats'],row['labels'],row['look']
    if not isinstance(stats,list) or len(stats)!=4 or any(type(n)!=int or not 1<=n<=100 for n in stats):
        raise ValueError('統、勇、智、魅各為 1 到 100 的整數')
    if not isinstance(labels,list) or len(labels)>6 or not all(isinstance(t,str) for t in labels):
        raise ValueError('每位武將至多六項個性')
    signature=base.get('signature')
    if signature and labels[:1]!=[signature]:raise ValueError('首項專屬個性不可更改')
    shared=labels[1:] if signature else labels
    if len(set(labels))!=len(labels) or set(shared)-lib.tags():
        raise ValueError('請選擇不同的通用個性')
    if (model is not None or role not in _STOCK) and (type(model)!=int or model not in lib.LOOKS):
        raise ValueError('請選擇武將外觀與配套武器')
    if model==role:model=None
    return dict(stats=list(stats),labels=list(labels),look=model)

def _path():
    return lib.CATALOG.with_name('officer-edits.json')

def _stamp():
    path=_path()
    try:s=path.stat()
    except FileNotFoundError:return (path,)
    return path,s.st_mtime_ns,s.st_size,s.st_ino

def _read(*,for_save=False):
    try:raw=_path().read_text('utf-8-sig')
    except FileNotFoundError:return {}
    doc=json.loads(raw)
    if not isinstance(doc,dict) or doc.get('version')!=1 or not isinstance(doc.get('officers'),dict):
        raise ValueError('無法辨識編輯武將資料')
    rows={}
    for key,row in doc['officers'].items():
        if not key.isdecimal() or str(int(key))!=key or not isinstance(row,dict):
            raise ValueError('武將編號或資料有誤')
        role=int(key)
        # The running helper can predate a newly created custom identity.
        # Ignore just that row until restart. A writer must know every ID.
        if not for_save and lib.FIRST<=role<=lib.LIMIT and role not in lib.PROFILES:continue
        if row.pop('name',None)!=_original(role)['name']:raise ValueError('武將身分與名冊不符')
        edit=_validate(role,row)
        if edit!=get(role,original=True):rows[role]=edit
    return rows

# A damaged optional file must never prevent startup. Any save still has to
# parse the entire file strictly under lock before it may replace anything.
_edits={}
_loaded=None
try:
    _loaded=_stamp()
    _edits=_read()
except (ValueError,OSError):pass

def apply_ratings(roles):
    for role,row in _edits.items():
        if role in roles:roles[role][2:]=row['stats']

def apply_labels(data,labels):
    for role,row in _edits.items():
        if role in data:
            data[role]['labels']=list(row['labels'])
            labels[role]=tuple(row['labels'])

def _install(rows,stamp):
    global _edits,_loaded
    _loaded=stamp
    if rows==_edits:return False
    changed=rows.keys()|_edits.keys()
    _edits=rows
    campaign=sys.modules.get('campaign')
    personality=sys.modules.get('personality')
    for role in changed:
        if role not in _STOCK and role not in lib.VIRTUAL:continue
        row=get(role)
        if campaign and role in campaign.ROLES:campaign.ROLES[role][2:]=row['stats']
        if personality and role in personality.DATA:
            personality.DATA[role]['labels']=row['labels']
            personality.LABELS[role]=tuple(row['labels'])
    if personality:personality.refresh_assault()
    # All consumers retain references to the original dictionaries. Discard
    # cached calculations keyed just by officer ID, including deputy bonuses.
    for module,names in (
        ('balance',('officer','deputy','brace_chance','damage_taken','escort_multiplier')),
        ('personality',('profile','resolve','tactic_lines')),
        ('character_actions',('loadout',)),('specialties',('effects',))):
        obj=sys.modules.get(module)
        if obj:
            for name in names:getattr(obj,name).cache_clear()
    return True

def reload():
    """Reload a complete revision between battles. Keep the last good one on error."""
    stamp=_stamp()
    return _install(_read(),stamp)

def refresh():
    if _loaded==_stamp():return False
    return reload()

def _write(rows):
    path=_path()
    doc=dict(version=1,officers={i:dict(name=_original(i)['name'],**row) for i,row in sorted(rows.items())})
    raw=json.dumps(doc,ensure_ascii=False,indent=2).encode('utf8')
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.officer-edits-',suffix='.tmp')
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)

def save(role,profile,expected):
    """Reject stale drafts, merge edits to other officers, reset by saving defaults."""
    import msvcrt
    row=_validate(role,profile)
    original=get(role,original=True)
    lib.CATALOG.parent.mkdir(parents=True,exist_ok=True)
    with lib.CATALOG.with_suffix('.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        try:
            if role in lib.PROFILES and lib.read().get(role)!=lib.PROFILES[role]:
                raise ValueError('自創武將名冊已變更，請重開軍令')
            rows=_read(for_save=True)
            if rows.get(role,original)!=expected:raise ValueError('武將已由其他視窗變更，請重新載入')
            if row==original:rows.pop(role,None)
            else:rows[role]=row
            _write(rows)
            _install(rows,_stamp())
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
    return get(role)
