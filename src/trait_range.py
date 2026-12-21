"""Per-source limits. A formation can contain many actual squads."""
from balance import is_general, soldier_count, SUPPORT_RADIUS, SUPPORT_HEIGHT

def limit(q):return tier_limit(q.role)

def tier_limit(role):
    from personality import TIER
    return max(1,4-TIER.get(role,5))

def distance(q,a):
    return ((q.x-a.x)**2+(q.z-a.z)**2,a.slot)

def within(q,a):
    return abs(q.y-a.y)<=SUPPORT_HEIGHT and distance(q,a)[0]<=SUPPORT_RADIUS**2

def first(q,rows,*,formations=False,count=None):
    """The nearest eligible recipients. Preserve all selected squad records."""
    if count is None:count=limit(q)
    if len(rows)<=count:return rows
    if not formations:return sorted(rows,key=lambda a:distance(q,a))[:count]
    owners={}
    for a in rows:
        k=(a.team,a.owner)
        rank=(a.owner!=q.owner or a.team!=q.team,*distance(q,a))
        if k not in owners or rank<owners[k]:owners[k]=rank
    if len(owners)<=count:return rows
    chosen=set(sorted(owners,key=owners.get)[:count])
    return [a for a in rows if (a.team,a.owner) in chosen]

def orders(q,nearby):
    """Wei Wu and Eight Arrays both reserve a formation place for the caster."""
    # Include independent infantry, archers and attached troop owners.
    # A wounded/dead commander cannot be replaced by a passing sub-squad.
    leaders=[a for a in nearby if a.owner!=q.owner and not a.sub and
             (is_general(a) or (a.owner<60 and soldier_count(a)))]
    return first(q,leaders,formations=True,count=2)

def pulse(q,rows,formation):
    if len(rows)<=limit(q):return rows
    if formation:
        rows=first(q,rows,formations=True)
        # A formation-wide pulse can reach several named officers in one
        # formation. Apply the officer ceiling independently.
        officers=[a for a in rows if is_general(a) and a.slot!=q.slot]
        if len(officers)>limit(q):
            selected={a.slot for a in first(q,officers)}
            rows=[a for a in rows if not is_general(a) or a.slot==q.slot or a.slot in selected]
        return rows
    return first(q,rows)
