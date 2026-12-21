"""Local, non-stacking gold traits. Resolve only when an order or timer starts."""
from balance import is_general
from personality import LABELS
from trait_range import first,within
from specialties import hp


def _formation(q):
    return not q.sub and (is_general(q) or 60<=q.owner<80 or
                          (2<=q.owner<60 and q.leader and 345<=q.role<=360))


def _reaches(tactics,tag,target,*,allied=False,officers=False):
    """Pick once per provider against the whole field, never just splash victims."""
    if not target.count or target.owner in tactics.inactive:return False
    for q in tactics.generals:
        if (not q.count or hp(q)<=0 or q.owner in tactics.inactive or tag not in LABELS.get(q.role,())
                or (q.team==target.team)!=allied or q.owner==target.owner or not within(q,target)):
            continue
        # Confusion belongs to a formation. A passing squad must not use up a
        # place. Named deputies can cast Stone, so include them for 鳳雛.
        rows=tactics.generals if officers else tactics.groups.values()
        candidates=[a for a in rows if a.team==target.team and a.owner!=q.owner
                    and a.owner not in tactics.inactive and a.count
                    and (officers or _formation(a))
                    and within(q,a)]
        if any(a.slot==target.slot for a in first(q,candidates,formations=True)):return True
    return False


def duration_factor(tactics,dst):
    # A guard's owner encodes its home base. The holder has to occupy that
    # same friendly base. Neither visitors nor another garrison are covered.
    if 60<=dst.owner<80 and dst.owner not in tactics.inactive and any(
            q.team==dst.team and q.count and hp(q)>0 and q.owner not in tactics.inactive
            and '洞察' in LABELS.get(q.role,()) and tactics.station.get(q.slot)==dst.owner-60
            for q in tactics.generals):
        return 0.
    prolong=1.30 if _reaches(tactics,'虛實',dst) else 1.
    return prolong*(.50 if _reaches(tactics,'神眼',dst,allied=True) else 1.)


def success_factor(tactics,src):
    return .60 if _reaches(tactics,'鳳雛',src,officers=True) else 1.
