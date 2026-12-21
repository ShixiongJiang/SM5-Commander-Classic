"""Create mod prerequisites from a verified, local Traditional Chinese game.

--check never writes to the game. Only the launcher and explicit --restore
use the archive writer. Each edition-specific record is checked before use.
"""
from pathlib import Path
import json
import os
import sys

MOD = Path(__file__).resolve().parent
GAME = MOD.parent
sys.path.insert(0, str(MOD / 'src'))
import scenario
from battledata import EXPECTED, findgame

IDX_SHA = '8d42e02fe43bec973df00477765866b456457dab328d510224d606c5af907110'
GAME_SIZE = 1757128704
LOG = MOD / 'Deployments' / 'active-original-200.txt'
COMMAND = MOD / 'YellowTurbans.command'


def require(value, msg):
    if not value:
        raise ValueError(msg)


def check_edition():
    require(sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32,
            '需要 Windows Python 3.13 x64。')
    import tkinter
    for name, digest in [('SM5_WIN.exe', EXPECTED), ('LINKDATA_T.IDX', IDX_SHA)]:
        require(scenario.sha((GAME / name).read_bytes()) == digest,
                f'{name} 版本不符。Requires the supported Traditional Chinese edition.')
    require(scenario.LIVE.stat().st_size == GAME_SIZE, 'LINKDATA_T.BIN 長度不符。')
    require(not findgame(), '請先關閉遊戲。Close this game before continuing.')


def manifest():
    import deployment as d
    raw = (d.BACKUP / 'sha256.json').read_bytes()
    require(scenario.sha(raw) == d.MANIFEST, '部署校驗表損壞，請重新解壓。')
    return json.loads(raw)


def prepare():
    """Validate all source records before generating any missing local files."""
    check_edition()
    import campaign as camp
    import custom_generals
    import deployment as d
    import officer_font
    custom_generals.glyphs()
    hashes = manifest()
    stock = camp.read_record(200)
    require(scenario.sha(stock) == scenario.SHA, '黃巾之亂不是原版，請先還原。')
    require(scenario.sha(camp.read_record(8)) == d.BODY_HASH, '外觀表不符，請先還原。')
    officer_font.extended(camp.read_record(7))
    if COMMAND.is_file():
        built = COMMAND.read_bytes()
    else:
        built = scenario.build(stock)
    files = {COMMAND: built, scenario.SOURCE: stock}
    for i in range(200, 245):
        raw = built if i == 200 else camp.read_record(i)
        require(scenario.sha(raw) == hashes[str(i)], f'劇本 {i} 不符，請確認遊戲版本或先還原其他模組。')
        files[d.BACKUP / f'{i}.bin'] = raw
    for path, data in files.items():
        if path.exists():
            require(path.read_bytes() == data, f'本機備份不符，未覆寫 {path.name}')
    for path, data in files.items():
        if not path.exists():
            d.atomic(path, data)
            require(path.read_bytes() == data, f'備份未完成 {path.name}')
    for i in range(200, 245):
        d.Plan(i).render(campaign_events=True)


def swap200(restore):
    """The editor uses the command edition as record 200's baseline.

    Its standard deployment journal is nested inside this one. Restore
    the rows first, then the user's original Yellow Turbans event record.
    """
    import deployment as d
    if restore and not LOG.exists():
        return
    original, mod = scenario.SOURCE.read_bytes(), COMMAND.read_bytes()
    require(scenario.sha(original) == scenario.SHA and scenario.sha(mod) == manifest()['200'],
            '黃巾之亂本機備份不符。')
    before, after = (mod, original) if restore else (original, mod)
    if restore:
        require(LOG.read_bytes() == scenario.SHA.encode(), '還原記錄損壞。')
    else:
        require(not LOG.exists(), '請先執行 Restore.cmd。')
    with scenario.LIVE.open('r+b') as f:
        def read():
            f.seek(scenario.OFFSET)
            return f.read(scenario.SIZE)
        def write(data):
            f.seek(scenario.OFFSET)
            require(f.write(data) == len(data), '劇本寫入不完整。')
            f.flush()
            os.fsync(f.fileno())
            require(read() == data, '劇本寫入驗證失敗。')
        current = read()
        if restore and current == original:
            LOG.unlink()
            return
        require(current == before, '黃巾之亂已被其他工具變更，未覆寫。')
        if not restore:
            d.atomic(LOG, scenario.SHA.encode())
        require(read() == current, '遊戲檔案已變更。')
        try:
            write(after)
        except BaseException:
            write(before)
            raise
    if restore:
        LOG.unlink()


def recover():
    check_edition()
    import deployment
    import officer_font
    try:
        officer_font.sync(restore=True)
    finally:
        deployment.launch_sync(restore=True)
        swap200(True)


def activate():
    import deployment
    import officer_font
    prepare()
    try:
        swap200(False)
        changes = deployment.launch_sync(walls=True)
        officer_font.sync()
        return sorted(set(changes) | {200})
    except BaseException:
        recover()
        raise


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['--restore']:
            recover()
        elif sys.argv[1:] != ['--check']:
            raise ValueError('Use --check or --restore')
        prepare()
        print('SM5 Classic OK. All 45 scenarios verified.')
    except Exception as error:
        print(f'SM5 Classic - {error}', file=sys.stderr)
        sys.exit(1)
