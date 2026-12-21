"""Field soldier modifiers, keyed by SM5 formation kind and faction-neutral model.

The percentages affect the actual member only. No effects on the commander,
reserve capacities, scripted weapons, base crews or siege machines.
"""
from functools import lru_cache

# Native 355 and 357 are both mounted (running speed 120 vs foot 60).
MOUNTS=frozenset((355,357))
BOW_SQUADS=frozenset((3,6,7,8,9,15,16))
CLOSE=600.
CLEAR=950.

def bow_pace(kind,gap):
    # A model 358 archer needs the same draw space in every formation.
    floor=.16
    if gap>=CLEAR:return 1.
    if gap<=CLOSE:return floor
    return floor+(1.-floor)*(gap-CLOSE)/(CLEAR-CLOSE)

INFANTRY=4
PIKES=5
HORSES=10
SHIELD_LINE=frozenset((2,3,17,19))
OPEN_LINE=frozenset((4,5,6,18,20))
MISSILES=frozenset((9,11,15,16))
FIELD_KINDS=SHIELD_LINE|OPEN_LINE|MISSILES|{7,8,10}
ORDINARY=(1.,1.,1.)

@lru_cache(None)
def drill(kind,model,foe=-1):
    """Return durability, attack and decision speed for one soldier."""
    if kind not in FIELD_KINDS:return ORDINARY
    if model in MOUNTS:
        power=.90 if foe==PIKES else 1.50 if foe in MISSILES else 1.28
        return 1.60,power,1.30
    if model in (352,354) and foe==HORSES:
        return 1.,1.20,1.10
    if model==358:
        a,t=1.,1.
    elif model==360:
        # Throwers excel at supporting a line from behind. Their own
        # health stays ordinary, and they cannot suppress a target for free.
        a,t=1.50,1.35
    else:return ORDINARY
    if foe in OPEN_LINE:
        if model==358:return 1.,a*1.25,t*1.25
        return 1.,a*1.32,t*1.32
    if foe in SHIELD_LINE and model==358:return 1.,a*.78,t
    if foe in SHIELD_LINE or foe==HORSES:return 1.,a*.80,t
    return 1.,a,t
