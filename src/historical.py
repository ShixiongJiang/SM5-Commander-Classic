"""Immutable 三國志14 officer pack. Recommendations never mutate a deployment."""
from mod_paths import ASSETS
import json
from pathlib import Path

raw=json.loads((ASSETS/'historical.json').read_text('utf8'))
OFFICERS={int(k):v for k,v in raw['officers'].items()}
RECOMMENDED={int(k):tuple(v) for k,v in raw['maps'].items()}
FIRST_ARMY={int(k):frozenset(v) for k,v in raw['first_army'].items()}
CATALOG_ONLY=frozenset(raw.get('catalog_only',()))
def recommended_side(index,role):
    if role in RECOMMENDED.get(index,()):return int(role not in FIRST_ARMY[index])
EXTRA_TRAITS=raw['shared']
NAMES=frozenset(row['name'] for row in OFFICERS.values())
FIRST=4000
if (len(OFFICERS)!=len(NAMES) or not all(FIRST<=i<5000 for i in OFFICERS)
        or set(RECOMMENDED)!=set(range(200,245))
        or set(FIRST_ARMY)!=set(RECOMMENDED) or any(not 0<len(v)<len(RECOMMENDED[i])
            or v-set(RECOMMENDED[i]) for i,v in FIRST_ARMY.items())
        or any(len(v)<8 or len(set(v))!=len(v) or set(v)-OFFICERS.keys() for v in RECOMMENDED.values())
        or any(CATALOG_ONLY.intersection(v) for v in RECOMMENDED.values())
        or set(CATALOG_ONLY).union(*RECOMMENDED.values())!=OFFICERS.keys()):
    raise ValueError('三國志14 武將名單或劇本推薦有誤')
for r in OFFICERS.values():
    ranked=bool(r['tier'])
    if (r['tier'] not in (0,2,3,4,5) or not 1<=len(r['name'])<=3 or r['look'] not in (44,80,83,49,65,73,206)
            or r['skill'] not in ('神速','強襲','齊射','火計','落石')
            or len(r['stats'])!=4 or any(type(n)!=int or not 1<=n<=100 for n in r['stats'])
            or not 1<=len(r['selected'])<=5 or len(r['labels'])!=len(r['selected'])+ranked
            or any(bool(r[k])!=ranked for k in ('signature','action','tactic'))
            or (ranked and r['labels'][0]!=r['signature'])):
        raise ValueError('三國志14 武將設定有誤 '+r['name'])
del raw

# Preserve import provenance and validation above. Publish the same effective
# ranked defaults to the game, editor, reserves and campaign exporter.
from officer_identity import historical_defaults
SOURCES=OFFICERS
OFFICERS={i:historical_defaults(i,r) for i,r in SOURCES.items()}
