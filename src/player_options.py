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

DEFAULT=Options('npc',True)

def load():
    try:
        data=json.loads(FILE.read_text(encoding='utf-8-sig'))
    except (OSError,ValueError,RecursionError):
        return DEFAULT
    if not isinstance(data,dict):return DEFAULT
    target=data.get('target')
    if target=='allies':target='npc'  # Previous releases used this middle option.
    damage=data.get('damage')
    return Options(target if target in TARGETS else DEFAULT.target,
                   damage if type(damage) is bool else DEFAULT.damage)

def save(options):
    if options.target not in TARGETS or type(options.damage) is not bool:
        raise ValueError('Invalid player options')
    out=tempfile.NamedTemporaryFile('w',encoding='utf8',dir=FILE.parent,
                                    prefix='player-options-',suffix='.tmp',delete=False)
    try:
        with out:
            json.dump(options._asdict(),out)
            out.write('\n')
        os.replace(out.name,FILE)
    finally:
        try:os.unlink(out.name)
        except FileNotFoundError:pass
