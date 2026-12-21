"""Match active 護衛 commands against current officers and command identities."""
from balance import is_general

def member(q,owner):
    if (q is None or q.owner!=owner or q.sub or not q.count or q.team not in (0,1)
            or not is_general(q) or q.observed is not None and q.observed<=0):
        return None
    return q.team,q.role,q.slot

class GuardOrders:
    """No panel state or extra memory reads. RetreatSpeed refreshes the snapshot."""
    def __init__(self):
        self.frame=-1
        self.bound={}

    def read(self,field,frame,leaders,inactive):
        if frame<self.frame:self.bound.clear()
        self.frame=frame
        active={}
        current={}
        for owner,target in field.march.guard_targets.items():
            if owner==target:continue
            source=member(leaders.get(owner),owner)
            recipient=member(leaders.get(target),target)
            key=(owner,target)
            identity=(source,recipient)
            # Don't let an uninterrupted order transfer to a reinforcement
            # taking over either roster slot. Rebinding needs a fresh order.
            current[key]=self.bound.get(key,identity)
            if (source and recipient and source[0]==recipient[0] and current[key]==identity
                    and owner not in inactive and target not in inactive):
                active[owner]=target
        self.bound=current
        return active
