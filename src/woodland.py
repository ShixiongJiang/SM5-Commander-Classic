"""Connected woodland areas derived offline from SM5's stage tree placements.
The 96x96 movement grid alone has no vegetation flag. Keep walkable cells with
at least 3 distinct trees within 2.5 tiles, including one within 1.55. Ignore
isolated fragments smaller than 3 cells. Four-way connectivity, no fort cells.
"""
from mod_paths import ASSETS
import json
from pathlib import Path

FORESTS=tuple({p:int(k) for k,tiles in sheet.items() for p in tiles}
              for sheet in json.loads((ASSETS/'woodland.json').read_text('utf8')))

def forest_id(scene,x,z):
    """Native world coordinates. Bases always take precedence."""
    a=getattr(scene,'area',None)
    if not isinstance(a,int) or not 0<=a<len(FORESTS) or not (0<=x<96000 and 0<=z<96000):return None
    p=int(z//1000)*96+int(x//1000)
    key=FORESTS[a].get(p)
    if key is None or scene.grid[p] in scene.cells:return None
    return key
