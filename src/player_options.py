"""Per-installation preferences for the human actor only, read at battle start."""
import json
import os
import tempfile
from typing import NamedTuple
from mod_paths import MOD

FILE=MOD/'player-options.json'
TARGETS=('normal','npc','ignore')

class Options(NamedTuple):
    target:str
    damage:bool
    speed:bool=True
    jump:bool=True

DEFAULT=Options('npc',True)

def _read():
    try:
        data=json.loads(FILE.read_text(encoding='utf-8-sig'))
    except (FileNotFoundError,ValueError,RecursionError):
        return {}
    return data if isinstance(data,dict) else {}

def load():
    try:data=_read()
    except OSError:return DEFAULT
    target=data.get('target')
    if target=='allies':target='npc'  # Previous releases used this middle option.
    def flag(name):
        value=data.get(name)
        return value if type(value) is bool else getattr(DEFAULT,name)
    return Options(target if target in TARGETS else DEFAULT.target,
                   flag('damage'),flag('speed'),flag('jump'))

def save(options):
    if options.target not in TARGETS or any(type(v) is not bool for v in options[1:]):
        raise ValueError('Invalid player options')
    data=_read()
    data.update(options._asdict())
    out=tempfile.NamedTemporaryFile('w',encoding='utf8',dir=FILE.parent,
                                    prefix='player-options-',suffix='.tmp',delete=False)
    try:
        with out:
            json.dump(data,out)
            out.write('\n')
        os.replace(out.name,FILE)
    finally:
        try:os.unlink(out.name)
        except FileNotFoundError:pass
