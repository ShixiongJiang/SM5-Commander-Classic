"""Read-only formation selection for SM5's native deployment and pause maps."""
from functools import lru_cache
from math import isfinite,pi
from struct import Struct,unpack_from

from campaign import ROLES,extension_slots,squad_type
from deployment import base,free_rows

POSE=Struct('<f3I')
# First word of each 72-byte model entry in Chinese LINKDATA record 8.
# Officer IDs 0..325 use their physical model. Soldier icons need translation.
SQUAD_ICONS=(333,333,333,333,333,360,361,361,362,362,353,334,352,359,355,354)

@lru_cache(maxsize=45)
def _native(index):
    """Only originally empty rows can become new independent formations."""
    return frozenset(free_rows(base(index).rows))

def _model(game,slot,team):
    scene=game.scene
    row=scene.roster.get(slot)
    if not row or team not in (0,1) or row[1]!=team:return
    role=row[12]
    if game.roles.get(slot)!=role:return
    model=scene.models.get(role,role)
    if role in ROLES:
        if not (0<=model<=325 and scene.aliases.get(model,model)==role):return
    elif not (345<=model<=360 and model==role and squad_type(row)):return
    return model

def _opening(game,slot,row):
    """Preview an opening unit only while its own auxiliary slot is vacant."""
    if game.frame or slot not in getattr(game,'unplaced',()) or row[6]:return False
    scene=game.scene
    if slot not in scene.extra or slot not in extension_slots(scene):return False
    host,start,count=scene.extra[slot]
    if not (2<=host<36 and 1<=start<start+count<=9 and host in game.units):return False
    staged=scene.rows[host]
    at=12+2*start
    if (staged[1]!=row[1] or staged[6] or staged[at]!=scene.models.get(row[12],row[12])
            or staged[at+1]!=row[13]):return False
    # Bridge.unplaced can also include a failed split or an occupied support
    # slot. Match the same vacant-owner fields as independent.prepare.
    data=game.read(game.roster+248*slot,220)
    return (len(data)==220 and unpack_from('<I',data,32)[0]==slot
            and unpack_from('<I',data,40)[0]==3 and not unpack_from('<I',data,68)[0]
            and unpack_from('<3I',data,208)==(game.roster+248*slot+188,10,0))

def points(game,controller,viewer):
    """Use the frozen battle roster, never unsaved editor or future deployments.

    The native pause screen shows both armies independently of F6/F7 sight.
    Keep concealed owners and their linked overflow squads off this map.
    """
    scene=game.scene
    try:native=_native(scene.index)
    except (OSError,ValueError):native=frozenset()
    slots=native | (set(scene.extra) & set(extension_slots(scene)))
    hidden=getattr(controller,'hidden',{})
    concealed=getattr(controller,'status',{}).get('concealed') or {}
    def masked(i):
        return i in hidden or i in concealed or str(i) in concealed
    result=[]
    for slot in sorted(slots):
        row=scene.roster.get(slot)
        if not row or masked(slot) or (slot in scene.linked and masked(scene.linked[slot])):continue
        team=row[1]
        if _model(game,slot,team) is None:continue
        pos=game.units.get(slot)
        if pos is None:
            if not _opening(game,slot,row):continue
            pos=row[9]/10,row[10]/10
        if len(pos)==2 and all(0<v<96 for v in pos):
            result.append((slot,team,pos))
    return result

def heading(game,slot,team):
    """Recheck the native pose just before adding a map or information row."""
    model=_model(game,slot,team)
    if model is None:return
    if slot not in game.units:
        if _opening(game,slot,game.scene.roster[slot]):return 0. if team else pi
        return
    data=game.read(game.roster+248*slot+36,POSE.size)
    if len(data)!=POSE.size:return
    yaw,side,icon,body=POSE.unpack(data)
    expected=model if model<=325 else SQUAD_ICONS[model-345]
    if side==team and body==model and icon==expected and isfinite(yaw):return yaw
