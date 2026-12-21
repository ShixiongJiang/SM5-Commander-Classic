"""Four officer-name characters for the Chinese HUD and native menu renderer.
Only the launcher's closed-game archive staging path should call sync().
"""
from mod_paths import ASSETS
import hashlib,os,zlib
from pathlib import Path
GLYPHS={'龔':2916,'眭':2917,'莒':2918,'渙':2919}
CODES={int.from_bytes(ch.encode('cp950'),'big'):k for ch,k in GLYPHS.items()}
BASE='2844e810b7484521b941d6d306e5a4b1464237e497381c023cafd5d20f5bb4c6'
EXTENDED='9a40620b6400511ff3649d0242a8ee22f9ca8c82750a472aade57880cbe1197d'
# The menu resolves CP950 to cells 0..2915. Four unused fullwidth lower-case
# cells mirror the HUD masks. The editor and battle data keep the real names.
MENU_KEYS=str.maketrans('龔眭莒渙','ｃｋｐｑ')
def digest(data):return hashlib.sha256(data).hexdigest()
def path():
    import deployment as d
    return d.DIR/'active-namefont.bin'
def enabled():return path().is_file()

def native_menu():
    """Only encode alternate menu keys for the verified staged sheet."""
    if not enabled():return False
    import deployment as d
    try:
        with d.LIVE.open('rb') as f:
            f.seek(d.START[7])
            return digest(f.read(d.INDEX[7][0]))==EXTENDED
    except OSError:return False

def extended(stock):
    # Apply the name corrections to the player's verified local font record.
    if digest(stock)!=BASE:raise ValueError('武將字型版本不符')
    raw=(ASSETS/'namefont.patch').read_bytes()
    if digest(raw)!='1a16e88f002fbe2a160433d74c280448f3004ad0232632b367f5d852c6ec220f':
        raise ValueError('補字差分損壞')
    diff=zlib.decompress(raw)
    if len(diff)!=len(stock):raise ValueError('補字差分長度不符')
    output=bytes(a^b for a,b in zip(stock,diff))
    if digest(output)!=EXTENDED:raise ValueError('字型校驗失敗')
    return output

def sync(restore=False,archive=None):
    import deployment as d
    log=path()
    if restore and not log.exists():return
    file=d.LIVE if archive is None else Path(archive)
    start,size=d.START[7],d.INDEX[7][0]
    if (start,size)!=(76050432,1306320):raise ValueError('字型位置不符')
    with file.open('r+b') as f:
        def read():
            f.seek(start)
            return f.read(size)
        def put(data):
            f.seek(start)
            if f.write(data)!=size:raise OSError('字型寫入不完整')
            f.flush();os.fsync(f.fileno())
            if read()!=data:raise OSError('字型寫入驗證失敗')
        before=read()
        if restore:
            stock=log.read_bytes()
            if digest(stock)!=BASE:raise ValueError('原字型備份不符')
            if before!=stock:
                if digest(before)!=EXTENDED:
                    # Interrupted write or recovery. Accept only a prefix
                    # from one known image and the suffix from the other.
                    patched=extended(stock)
                    def partial(a,b):
                        cut=next((j for j,(x,y) in enumerate(zip(a,before)) if x!=y),len(before))
                        return len(before)==size and before[cut:]==b[cut:]
                    if not any(partial(stock,img) or partial(img,stock)
                               for img in (patched,)):
                        raise ValueError('其他工具已變更字型，未覆寫')
                if read()!=before:raise ValueError('字型已變更')
                put(stock)
            log.unlink()
            return
        if log.exists():raise ValueError('請先還原上次武將字型')
        new=extended(before)
        d.atomic(log,before)
        if log.read_bytes()!=before or read()!=before:raise ValueError('字型備份驗證失敗')
        put(new)
