"""Build the Windows x64 release from a clean Classic repository.

Run with Python 3.13 on Windows. The runtime inputs are pinned and cached
outside the checkout. No Python installation is needed on a player's PC.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY = 'https://www.python.org/ftp/python/3.13.17/'
INPUTS = {
    'python-3.13.17-embed-amd64.zip': (
        PY + 'python-3.13.17-embed-amd64.zip',
        '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'),
    'tcltk.msi': (PY + 'amd64/tcltk.msi',
        'ae3e5f9dd998b36d14655cd3444d0af906c1849c60aee40994eeb1e460a3cabf'),
    'tcl-license.terms': (
        'https://raw.githubusercontent.com/tcltk/tcl/core-8-6-15/license.terms',
        'c0a69a2bfd757361ec7e6143973b103c90409316b49e9c88db26ad6388e79f16'),
}


def runtime_files(cache, temp):
    for name, (url, digest) in INPUTS.items():
        path = cache / name
        if not path.is_file():
            with urlopen(url, timeout=90) as f:
                path.write_bytes(f.read())
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Unexpected checksum for {name}')
    tk = temp / 'tk'
    # /a extracts the component to a private build folder, without installing it.
    subprocess.run([str(Path(os.environ['SystemRoot']) / 'System32/msiexec.exe'),
                    '/a', str(cache / 'tcltk.msi'), '/qn', '/norestart', 'TARGETDIR=' + str(tk)],
                   check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    with zipfile.ZipFile(cache / 'python-3.13.17-embed-amd64.zip') as archive:
        for name in archive.namelist():
            if name not in ('python313._pth', 'python.cat'):
                yield name, archive.read(name)
    yield 'python313._pth', b'python313.zip\r\n.\r\nLib\r\n..\r\n..\\src\r\n'
    yield 'tcl/tcl8.6/license.terms', (cache / 'tcl-license.terms').read_bytes()
    for dll in ('_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll', 'zlib1.dll'):
        yield dll, (tk / 'DLLs' / dll).read_bytes()
    for sub in ('Lib/tkinter', 'tcl/tk8.6', 'tcl/tcl8.6', 'tcl/tcl8'):
        for file in sorted((tk / sub).rglob('*')):
            if file.is_file() and 'demos' not in file.parts and '__pycache__' not in file.parts:
                yield file.relative_to(tk).as_posix(), file.read_bytes()


def package_files():
    # Never package a developer's live backups, reports, game data or personal plans.
    if (ROOT.parent / 'SM5_WIN.exe').exists():
        raise ValueError('Use a source checkout outside the game directory')
    tracked = subprocess.check_output(['git', '-C', str(ROOT), 'ls-files', '-z'])
    names = sorted(tracked.decode('utf8').split('\0'))
    for required in ('src/player_company.py', 'src/player_options.py', 'src/guandu_pressure.py',
                     'src/player_gauge.py', 'src/player_combat.py', 'src/adviser_tactics.py',
                     'src/last_pursuit.py', 'src/officer_doctrines.py', 'src/san14.py',
                     'src/actor_layout.py', 'src/battle_scale.py', 'src/contact_banks.py',
                     'src/crowd_radius.py', 'src/crowd_restart.py', 'src/crowd_setting.py',
                     'src/crowd_tc.py', 'src/crowd_tc_bodies.py', 'src/crowd_tc_collision.py',
                     'src/crowd_tc_draw.py', 'src/crowd_tc_gear.py', 'src/crowd_tc_hits.py',
                     'src/crowd_tc_staging.py', 'src/crowd_trial.py', 'src/duel_ai.py',
                     'src/duel_rules.py', 'src/musou_damage.py', 'src/native_discord.py',
                     'src/native_ranking.py', 'src/renbu.py', 'src/wall_defense.py',
                     'src/wall_departure.py'):
        if required not in names:
            raise ValueError('Missing tracked Classic module: ' + required)
    for name in names:
        # Classic ships the original rule-based controller only. Check the full
        # tracked list, including files that are not normally packaged.
        low = name.lower()
        if (low.startswith(('commanderv', 'qwen', 'simulator/', 'training/', 'assets/commander-')) or
                low.startswith('src/commander_') and low != 'src/commander_rescue.py' or
                low == 'src/guandu_commander.py' or
                low.endswith(('.f32', '.pt', '.pth', '.onnx', '.safetensors', '.npy', '.npz', '.gguf'))):
            raise ValueError('Non-Classic file in checkout: ' + name)
        if name.startswith(('assets/', 'docs/', 'src/', 'Deployments/')) or name in {
                'README.md', 'classic_install.py', 'classic_setup.py', 'launch.pyw',
                'more-models.on', 'Backups/before-battle-editor/scenarios/sha256.json',
                'Install.cmd', 'Play.cmd', 'Editor.cmd', 'Restore.cmd'}:
            path = ROOT / name
            if path.suffix.lower() in ('.bin', '.exe', '.dll', '.pyd', '.pyc') or path.name.startswith('active-'):
                raise ValueError(name)
            yield name, path.read_bytes()


def build(out):
    out.mkdir(parents=True, exist_ok=True)
    system = Path(os.environ['SystemRoot'])
    compiler = system / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    with tempfile.TemporaryDirectory(dir=out) as folder:
        temp = Path(folder)
        bundle = temp / 'payload.zip'
        hashes = temp / 'files.sha256'
        seen = {}
        with zipfile.ZipFile(bundle, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            def add(name, data):
                if name in seen:
                    raise ValueError(name)
                seen[name] = hashlib.sha256(data).hexdigest()
                z.writestr(name, data)
            for name, data in package_files():
                add(name, data)
            for name, data in runtime_files(out, temp):
                add('runtime/' + name, data)
        hashes.write_text(''.join(f'{h} {p}\n' for p, h in seen.items()), encoding='utf8')
        # Authenticate both the file path and the exact bytes shipped in earlier EXEs.
        upgrade = temp / 'upgrade.sha256'
        known = set()
        for version in ('1.1.0', '1.1.1', '1.1.2', '1.1.3', '1.1.4', 'content'):
            manifest = HERE / f'upgrade-{version}.sha256'
            for line in manifest.read_text(encoding='utf8').splitlines():
                digest, name = line.split(' ', 1)
                if len(digest) != 64 or len(bytes.fromhex(digest)) != 32:
                    raise ValueError('Bad prior checksum for ' + name)
                if name in seen and seen[name] != digest:
                    known.add(line)
        upgrade.write_text(''.join(line + '\n' for line in sorted(known)), encoding='utf8')
        exe = out / 'SM5-Commander-Classic.exe'
        subprocess.run([str(compiler), '/nologo', '/target:winexe', '/platform:x64',
                        '/optimize+', '/codepage:65001', '/win32icon:' + str(HERE / 'seal.ico'),
                        '/r:System.IO.Compression.dll',
                        '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll',
                        '/resource:' + str(bundle) + ',classic.zip',
                        '/resource:' + str(hashes) + ',files.sha256',
                        '/resource:' + str(upgrade) + ',upgrade.sha256',
                        '/out:' + str(exe), str(HERE / 'Classic.cs')], check=True)
        print(exe, exe.stat().st_size, hashlib.sha256(exe.read_bytes()).hexdigest())


if __name__ == '__main__':
    build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT.parent / 'classic-build')
