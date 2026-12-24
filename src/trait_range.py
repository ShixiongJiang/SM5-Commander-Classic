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

def formation_owner(a,player):
    """Only the verified P1 company shares an owner across native slots."""
    if player is not None and a.team==player.team and a.owner in getattr(player,'company',()):
        return player.owner
    return a.owner

def expanded(owners,player):
    if player is not None and player.owner in owners:owners.update(getattr(player,'company',()))
    return owners

def first(q,rows,*,formations=False,count=None,player=None):
    """The nearest eligible recipients. Preserve all selected squad records."""
    if count is None:count=limit(q)
    if len(rows)<=count:return rows
    if not formations:return sorted(rows,key=lambda a:distance(q,a))[:count]
    if player is None and getattr(q,'company',()):player=q
    owners={}
    source=formation_owner(q,player)
    for a in rows:
        k=(a.team,formation_owner(a,player))
        rank=(k!=(q.team,source),*distance(q,a))
        if k not in owners or rank<owners[k]:owners[k]=rank
    if len(owners)<=count:return rows
    chosen=set(sorted(owners,key=owners.get)[:count])
    return [a for a in rows if (a.team,formation_owner(a,player)) in chosen]

def post_aid(q,rows,*,player=None):
    """Owner IDs at the same friendly post, including the provider's own.

    Callers check site, allegiance and inactivity. A field formation is
    positioned by its living primary, never a passing deputy or escort.
    All garrison squads compete as a single formation.
    """
    if player is None and getattr(q,'company',()):player=q
    if player is not None and player.team!=q.team:player=None
    source=formation_owner(q,player)
    candidates=[]
    for a in rows:
        if not a.count or a.owner==source or a.team!=q.team or not within(q,a):continue
        if a.owner!=formation_owner(a,player):continue
        if a.owner<60:
            if (a.sub or not a.leader or a.hp<=0 or
                    a.observed is not None and a.observed<=0):continue
        elif a.owner>=80:continue
        candidates.append(a)
    other=first(q,candidates,formations=True,count=min(2,limit(q)))
    return expanded({source,*(a.owner for a in other)},player)

def orders(q,nearby,*,player=None):
    """Wei Wu and Eight Arrays both reserve a formation place for the caster."""
    # Include independent infantry, archers and attached troop owners.
    # A wounded/dead commander cannot be replaced by a passing sub-squad.
    if player is None and getattr(q,'company',()):player=q
    source=formation_owner(q,player)
    leaders=[a for a in nearby if a.owner!=source and a.owner==formation_owner(a,player) and not a.sub and
             (is_general(a) or (a.owner<60 and soldier_count(a)))]
    return first(q,leaders,formations=True,count=2)

def pulse(q,rows,formation,*,player=None):
    if len(rows)<=limit(q):return rows
    if formation:
        rows=first(q,rows,formations=True,player=player)
        # A formation-wide pulse can reach several named officers in one
        # formation. Apply the officer ceiling independently.
        officers=[a for a in rows if is_general(a) and a.slot!=q.slot]
        if len(officers)>limit(q):
            selected={a.slot for a in first(q,officers)}
            rows=[a for a in rows if not is_general(a) or a.slot==q.slot or a.slot in selected]
        return rows
    return first(q,rows)
