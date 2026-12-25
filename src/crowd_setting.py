"""Per-installation on-screen character limit, separate from formation count."""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from actor_layout import SESSION_TAG

LAYOUT = SESSION_TAG.rstrip(b'\0').decode('ascii')
CHOICE = 'crowd-limit.txt'
ENABLED = 'crowd-300.on'
ONCE = 'crowd-300.once'


def _write(path, text):
    with NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='ascii',
                            suffix='.tmp') as f:
        f.write(text+'\n')
    try:
        Path(f.name).replace(path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def permitted(home):
    try:
        return (home/CHOICE).read_text('ascii').strip() == '300'
    except FileNotFoundError:
        return True
    except (OSError, UnicodeError):
        return False


def fresh(home):
    # A consumed ticket on a previous installation must stay consumed.
    return not any((home/n).exists() for n in (CHOICE, ENABLED, ONCE, 'crowd-trial.json'))


def selected(home):
    if not permitted(home):
        return 150
    if fresh(home) or os.environ.get('SM5_CROWD_RENEW') == '1':
        return 300
    for name in (ENABLED, ONCE):
        try:
            if (home/name).read_text('ascii').strip() == LAYOUT:
                return 300
        except (OSError, UnicodeError):
            continue
    return 150


def save(home, count):
    if count not in (150, 300):
        raise ValueError('Expected 150 or 300')
    _write(home/CHOICE, str(count))
    (home/ONCE).unlink(missing_ok=True)
    # The running 300 session owns renewal until a verified clean exit.
    # Clicking the current setting must not defeat crash recovery.
    if count == 300 and os.environ.get('SM5_CROWD_RENEW') != '1':
        _write(home/ENABLED, LAYOUT)
    else:
        (home/ENABLED).unlink(missing_ok=True)


def prepare(home):
    """Initialize only once, after the editor and before a fresh SM5 launch."""
    if fresh(home):
        # Write the initialization marker before arming, including on a
        # machine where the launcher itself could be interrupted.
        with (home/CHOICE).open('x', encoding='ascii') as f:
            f.write('300\n')
        _write(home/ENABLED, LAYOUT)
    return permitted(home) and any((home/n).is_file() for n in (ENABLED, ONCE))
