"""Convert a confirmed loss in SM5's pooled units into per-model damage.

This factor never rewrites a group's capacity. Supply and native occupancy
continue to use the original integer follower pool. Slot zero has separate
HP. Model HP and map strengths are checked by verify_reserve_units.
"""
from functools import lru_cache

# Record 11, follower count and HP before the deployment's partial-size cut.
_POOLS={
    2:(19,8000),3:(19,9000),4:(19,9000),5:(19,5000),6:(19,19000),
    7:(24,14000),8:(24,29000),9:(18,9000),10:(10,9000),11:(4,1000),
    15:(4,1000),16:(9,2000),17:(7,5000),18:(8,5000),19:(21,5000),20:(21,5000),
}
# Record 8, ordinary field followers only. Faction models repeat every 30.
_HP={350:80,351:60,352:60,353:50,354:50,355:60,357:50,358:50,360:50,362:50}
_STRENGTH=(0,0,5,1,2,0,0,1,1,1,1,5,5,2,1,2,2,3,2,2,3,2,3,2,5,
           1,2,3,4,3,4,4,4,4,4,3,5,3,4,4,2,5,5,5,5)


@lru_cache(maxsize=2048)
def _scale(strength,capacity,followers):
    base=0
    for role in followers:
        if not 345<=role<465:return 1.
        hp=_HP.get((role-345)%30+345)
        if hp is None:return 1.
        base+=hp
    # Level 50 修羅, in hundredths to avoid intermediate rounding. The
    # reference is the original 19 followers of kind 4, excluding its leader.
    bonus=2400*strength
    standard=(11*50+8*60)*296+19*bonus
    members=base*296+len(followers)*bonus
    return capacity*standard/(9000*members)


def known_pool(q):
    # Empty, special and script-replaced pools have no field conversion.
    if q.kind not in _POOLS:return False
    total,pool=_POOLS[q.kind]
    count=q.full-1
    return 0<count<=total and q.capacity==pool*count//total


def reserve_factor(q,scene,models):
    """Scale only ordinary offscreen field damage with a verified pool."""
    if (q.active or getattr(q,'aux_guard',False) or not known_pool(q)
            or not (2<=q.owner<36 or 36<=q.owner<60 and q.owner in getattr(scene,'extra',()))):
        return 1.
    index=getattr(scene,'index',None)
    if not isinstance(index,int) or not 200<=index<=244:return 1.
    count=q.full-1
    try:followers=tuple(models[q.kind][1:q.full])
    except (KeyError,IndexError,TypeError):return 1.
    if len(followers)!=count:return 1.
    return _scale(_STRENGTH[index-200],q.capacity,followers)
