"""Recipients of 火神. Only confirmed enemy 火計 uses this protection."""
from personality import LABELS

def fireproof(tactics,target):
    if tactics is None or target.owner in tactics.withdrawing:return False
    for a in getattr(tactics,'passive_generals',tactics.generals):
        if (a.team!=target.team or not a.count or a.owner in tactics.inactive
                or (a.observed is not None and a.observed<=0)):continue
        if '火神' not in LABELS.get(a.role,()):continue
        if target.owner==a.owner or target.owner in getattr(a,'company',()):return True
        # station contains friendly sites only. The permanent garrison
        # belongs to the fort, unlike other officers passing through it.
        site=tactics.station.get(a.slot)
        if site is not None and target.owner==60+site:return True
    return False
