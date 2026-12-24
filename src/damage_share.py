"""A single willing officer takes part of a leader's actual, settled HP loss."""
from dataclasses import dataclass
from balance import is_officer,is_general,SUPPORT_RADIUS,SUPPORT_HEIGHT,unshared_point

SHARE=.30
MIN_GUARD_HP=300.        # tenths of one percent
GUARD_DISCOUNT=.10

@dataclass(frozen=True)
class Transfer:
    leader:int
    guard:int
    saved:float
    cost:float
    leader_hp:float
    guard_hp:float
    mitigation:float

def discount(role):
    from personality import LABELS
    return GUARD_DISCOUNT if '護衛' in LABELS.get(role,()) else 0.

class Rounding:
    """Keep sub-point transfers only for the very same pair of remote bars.

    Planning can be repeated after the soldiers pay. A replan does not advance
    the carry. Committed writes advance both sides together, failed writes
    discard the proposed rounding for that hit.
    """
    def __init__(self):
        self.balance={}
        self.pending={}

    def begin(self,groups):
        self.pending.clear()
        for pair,(identity,_,_) in tuple(self.balance.items()):
            a,b=(groups.get(i) for i in pair)
            if (not a or not b or a.active&1 or b.active&1 or not a.leader or not b.leader
                    or not a.count or not b.count or b.hp<=MIN_GUARD_HP
                    or (a.team,a.key,b.team,b.key)!=identity[:4]):
                del self.balance[pair]

    def amounts(self,q,g,factor,wanted,loss,available):
        pair=q.slot,g.slot
        identity=q.team,q.key,g.team,g.key,factor
        old,s,c=self.balance.get(pair,(None,0.,0.))
        if old!=identity:s=c=0.
        exact=wanted+s
        saved=min(max(0,round(exact)),int(loss+1e-8),int(available/factor+1e-8))
        # A small discount can round the next cost down to zero forever
        # on repeated single-point hits. Require a real point in both bars,
        # keeping the fractional discount for a larger, affordable payment.
        cost=min(int(available),max(1,round(saved*factor+c))) if saved else 0
        if min(saved,cost)<=0:
            # No write is required for a sub-quantum transfer. Defer only
            # its fractional part, never a large or unaffordable payment.
            if wanted*factor<=available and exact<1.:
                self.pending[pair]=(identity,min(1.,exact),c)
            return 0,0
        self.pending[pair]=(identity,max(-.5,min(.5,exact-saved)),
                            max(-.5,min(.5,saved*factor+c-cost)))
        return saved,cost

    def commit(self,transfers,completed=None):
        if completed is not None:
            paid={(row[0],row[1]) for row in completed}
            for t in transfers:
                pair=t.leader,t.guard
                if pair not in paid:self.pending.pop(pair,None)
        self.balance.update(self.pending)
        self.pending.clear()


def plan(groups,cmd,previous,current,out,shield,rounding=None):
    """Use pre-hit fractions for eligibility, post-hit values for affordability.
    Never redistribute a transfer. One protector per leader, even with several
    deputies and orders. Damage itself is converted in HP, not bar fractions.
    """
    if rounding is not None:rounding.begin(groups)
    if cmd is None or not getattr(cmd,'officers',None) or not previous:return []
    orders=getattr(cmd,'guard_orders',{})
    inactive=getattr(getattr(cmd,'tactics',None),'inactive',())
    inactive_owners=getattr(cmd,'inactive_guards',())
    def health(q):
        before=previous.get(q.key)
        now=current.get(q.key)
        if not before or not now or before[0]!=now[0] or q.slot in shield:return None
        after=out.get(q.slot,now[1])
        if after<=10 or before[1]<=10 or not q.count:return None
        return before[1],after
    wounded={}
    for owner,q in cmd.officers.items():
        # A guarding officer cannot receive protection from anyone, even
        # their own deputies. Check the original orders before filtering
        # by distance, so a chain or cycle cannot enable another link.
        if owner in orders or owner in getattr(cmd,'withdrawing',()):continue
        if q.slot not in groups or q.owner in getattr(cmd,'concealed',{}):continue
        state=health(q)
        if state and state[0]-state[1]>1e-5:wounded[owner]=(q,*state)
    if not wounded:return []
    best={}
    for g in groups.values():
        target=g.owner if g.sub else orders.get(g.owner)
        if target not in wounded or not is_officer(g):continue
        q,pre,post=wounded[target]
        if g.team!=q.team or g.slot==q.slot or g.owner in inactive or g.owner in inactive_owners:continue
        if not g.sub and not is_general(g):continue
        if cmd.locked(g) or abs(g.y-q.y)>SUPPORT_HEIGHT:continue
        if (g.x-q.x)**2+(g.z-q.z)**2>SUPPORT_RADIUS**2:continue
        state=health(g)
        if not state:continue
        before,after=state
        if before<=max(MIN_GUARD_HP,pre)+1e-4 or after<=MIN_GUARD_HP:continue
        # A fixed slot tie-break keeps the result independent of iteration order.
        score=(before,-g.slot)
        if target not in best or score>best[target][0]:best[target]=(score,g,after)
    transfers=[]
    for owner,(_,g,available) in sorted(best.items()):
        q,pre,post=wounded[owner]
        reduction=discount(g.role)
        factor=cmd.stats[q.slot].hp/cmd.stats[g.slot].hp*(1.-reduction)
        # Soldiers may have already paid part of this loss. Preserve the
        # same final point when a deputy or a guarding formation steps in.
        remaining=pre-post-unshared_point(cmd,q)
        if remaining<=1e-7:continue
        saved=min((pre-post)*SHARE,(available-MIN_GUARD_HP)/factor,remaining)
        # Distant HP is stored in whole thousandths. Round each endpoint
        # once, allowing neither a free reduction nor a cost without relief.
        if rounding is not None and not (q.active|g.active)&1:
            saved,cost=rounding.amounts(q,g,factor,saved,remaining,available-MIN_GUARD_HP)
        else:
            if not q.active&1:
                saved=min(round(saved),int(remaining+1e-8),int((available-MIN_GUARD_HP)/factor+1e-8))
            cost=saved*factor
            if not g.active&1:cost=round(cost)
        if min(saved,cost)<1e-5:continue
        transfers.append(Transfer(q.slot,g.slot,saved,cost,post,available,reduction))
    return transfers

def apply_to_results(out,transfers):
    # Offline battles apply a set of simultaneous, non-recursive deltas.
    for t in transfers:
        out[t.guard]=out.get(t.guard,t.guard_hp)-t.cost
        out[t.leader]=out.get(t.leader,t.leader_hp)+t.saved
