"""Scale confirmed defeats, reward enemy HQ control and cancel native passive gains. No formation spirit changes."""
FPS=60
NATIVE=6*FPS
# An update may precede the native change on the boundary and the next frame.
SETTLE=3

def timed_gain(frame,ours,enemy):
    """Compatibility for offline battle replays. Time alone never earns morale."""
    return 0

class MoraleRecovery:
    """Observe existing native points only. Never grant points on a quiet clock."""
    def __init__(self):
        self.sample=None
        self.handled=0
        self.removed=0
        self.missed=0

    def update(self,frame,values,commit):
        ours,enemy=values
        if self.sample is None or frame<self.sample[0]:
            self.sample=(frame,enemy)
            self.handled=frame//NATIVE*NATIVE if frame%NATIVE>SETTLE else 0
            return values
        last,previous=self.sample
        if frame==last:return values
        self.sample=(frame,enemy)
        boundary=frame//NATIVE*NATIVE
        # Only interpret a change bracketing one known six-second update.
        # Do not guess what happened after a long pause in observation.
        if (boundary<=self.handled or last<boundary-NATIVE or
                last>boundary+SETTLE or enemy==previous):
            return values
        # Recorded event changes are in fives (usually +/-25 or +50).
        # -24 means a loss of 25 with one native point in the same sample.
        # A large deficit can trigger two points in some scenarios.
        gain=(enemy-previous)%5
        if gain not in (1,2) or enemy<gain:return values
        target=enemy-gain
        if gain==2 and target>=ours:return values
        if not commit(target):
            # Keep the preceding reading for a fresh comparison if the
            # snapshot changed between read and write. No blind retry.
            self.sample=(last,previous)
            self.missed+=1
            return values
        self.handled=boundary
        self.removed+=gain
        self.sample=(frame,target)
        return (ours,target)

    def report(self):
        return dict(retained=0,removed=self.removed,stale=self.missed)

# Ordinary SM5 routs and primary officer defeats cost the losing army 25.
# Keep parity at 25, damp early losses for the army with more resources
# and bound the additional pressure on an army already falling behind.
NATIVE_LOSS=25

def site_sizes(scene):
    """Read the static map footprint and full capture requirement once per battlefield."""
    from collections import Counter
    from base_capture import LIMITS
    from campaign import read_record,split
    cells=Counter(scene.cells.get(cell) for cell in scene.grid)
    kinds=split(read_record(177+scene.area))[3]
    return {j:(cells[j],LIMITS[kinds[3*j]]) for j in scene.forts}

def size_factor(size):
    # Match the 25 / 64 tile cutoffs for garrison readiness. Objective
    # strength matters too, but twice the budget never doubles a penalty.
    tiles,limit=size
    return (.75 if tiles<=25 else 1. if tiles<=64 else 1.25)*(limit/150)**.25

def loss_points(kind,team,soldiers,bases,size=None):
    """Morale cost of one confirmed event, using the same pre-event counts for both sides."""
    if kind not in ('general','base') or team not in (0,1):raise ValueError('loss event')
    def share(counts):
        total=counts[0]+counts[1]
        return counts[1-team]/total if total else .5
    men,posts=share(soldiers),share(bases)
    x=(3*men+posts)/4 if kind=='general' else (men+3*posts)/4
    weight=4*x**3.5
    base=5+25*weight/(weight+(1-x)**3.5)
    if kind=='base' and size is not None:base*=size_factor(size)
    return int(.5+base)

# The native loss and the roster transition can straddle two reads. Only
# match nearby signals, never an unrelated script change or a flag flip.
MAX_GAP=120
SKEW=6

def defeated(flags):
    """A routed officer can be unloaded before the next sample (0xA -> 0xE)."""
    return flags&15 in (10,14)

def event_state(owner,flags):
    # The additional despawn bit is not a second defeat. Keep all fort
    # states distinct, including an ordinary 0 -> 8 garrison rout.
    return 10 if owner<60 and defeated(flags) else flags&15

def roster_state(sg,scene):
    """Army, identity and state of field commanders and real map posts."""
    from struct import unpack_from
    from campaign import ROLES
    records={}
    hostile=bool(sg[24]&4)
    for owner in range(2,80):
        if owner>=60:
            if owner-60 not in scene.forts:continue
        elif owner>=36 and owner not in scene.extra:continue
        off=0x2b8+owner*248
        serial,team,model,flags=unpack_from('<I4xII20xI',sg,off+32)
        if serial!=owner or not flags:continue
        if team==2 and hostile:team=1
        if team>1:continue
        role=scene.aliases.get(model,model) if owner<60 else model
        if owner<60 and role not in ROLES:continue
        records[owner]=(team,role,event_state(owner,flags))
    return records

def field_soldiers(groups,scene):
    from balance import soldier_count
    n=[0,0]
    for q in groups.values():
        if 2<=q.owner<36 or q.owner in scene.extra:
            n[q.team]+=soldier_count(q)
    return tuple(n)

def held_bases(records):
    n=[0,0]
    for owner,(team,_,flags) in records.items():
        if owner>=60 and not flags&3:n[team]+=1
    return tuple(n)

HQ_PERIOD=15*FPS
GUANDU_HQ_SECONDS=5
HQ_LIMIT=200
# Strongholds that use a place name rather than 本陣. Keep the IDs from
# each scenario, even if the deployment editor moves its commander.
OTHER_HQ={
    206:(0,),                # 新帝城
    208:(9,0),209:(9,0),     # 官渡城、烏巢
    210:(12,),               # 許都西南陣地 (the attacking HQ site in 211/212)
    218:(15,16),             # 涪城、成都城
    219:(0,),220:(9,),221:(9,2),  # 江陵城、零陵城、長沙城
    222:(0,5),223:(0,5),     # 合淝西、東城 are paired objectives
    224:(5,),225:(8,0),      # 東城 / 巢湖東砦 and 西城
    226:(9,2),227:(2,9),228:(2,), # 定軍山、天蕩山
    235:(0,),236:(0,),237:(0,),   # 漢中城
    240:(6,),                # 皖城
}

def headquarters(scene):
    """Initial army of each actual stronghold. No HQ in the 長坂 escape."""
    from campaign import ints
    if scene.index in (213,214):return {}
    home=ints(scene.parts[2])[2:22]
    return {j:home[j] for j,label in scene.bases.items()
            if home[j] in (0,1,2) and
            (label.endswith(('本陣','本阵')) or j in OTHER_HQ.get(scene.index,()))}

class HeadquartersMorale:
    """One clock per army, based solely on continuous enemy HQ ownership."""
    def __init__(self,scene):
        self.home=headquarters(scene)
        self.period=GUANDU_HQ_SECONDS*FPS if scene.index==208 else HQ_PERIOD
        self.held=[(),()]
        self.due=[None,None]
        self.earned=[0,0]
        self.last=None
        self.writing=None
        self.stale=0

    def update(self,frame,values,records,hostile,commit,pending=(None,None)):
        if self.last is not None:
            if frame==self.last:return values
            if frame<self.last:
                self.held=[(),()]
                self.due=[None,None]
                self.earned=[0,0]
                self.stale=0
        self.last=frame
        holding=[[],[]]
        for site,army in self.home.items():
            if army==2 and not hostile:continue
            rec=records.get(60+site)
            # The old flag may still be visible during a garrison rout.
            if rec and rec[2]==0 and rec[0]==(0 if army else 1):
                holding[rec[0]].append(site)
        result=list(values)
        for side,sites in enumerate(holding):
            prior=self.held[side]
            self.held[side]=tuple(sites)
            if not sites or values[side]>HQ_LIMIT:
                self.due[side]=None
                continue
            if self.due[side] is None or not any(j in prior for j in sites):
                self.due[side]=frame+self.period
                continue
            if frame<self.due[side] or pending[side]:continue
            old=result[side]
            self.writing=(side,old,old+1,tuple(sites))
            try:ok=commit(side,old+1)
            finally:self.writing=None
            if not ok:
                self.stale+=1
                continue
            result[side]+=1
            self.earned[side]+=1
            if result[side]>HQ_LIMIT:
                self.due[side]=None
                continue
            # Keep the original phase across skipped samples. Never burst-pay
            # unseen intervals after a long interruption of the observer.
            self.due[side]+=self.period*(1+(frame-self.due[side])//self.period)
        return tuple(result)

    def report(self):
        return dict(home=self.home,held=tuple(self.held),due=tuple(self.due),
                    earned=tuple(self.earned),stale=self.stale)

def transitions(old,new):
    """Defeat flags from the same formation. A field retreat alone is not a defeat."""
    for owner,(team,role,flags) in new.items():
        prior=old.get(owner)
        if not prior or prior[:2]!=(team,role):continue
        before=prior[2]&15
        if owner>=60:
            if before==0 and flags&15==8:yield team,owner,'base'
        elif before in (0,8) and defeated(flags):
            yield team,owner,'general'

class LossTracker:
    """Replace one confirmed native debit per rout. No writes without both signals."""
    def __init__(self,sizes=None):
        self.sizes=sizes or {}
        self.sample=None
        self.pending=[None,None]
        self.count=[0,0]
        self.charged=[0,0]
        self.stale=0
        self.last=None
        self.writing=None

    def update(self,frame,values,records,soldiers,commit):
        values=tuple(values)
        prev=self.sample
        if prev is not None and frame==prev[0]:return values
        if prev is None or not 0<frame-prev[0]<=MAX_GAP:
            self.pending=[None,None]
            self.sample=(frame,values,records,soldiers)
            return values
        _,prior,old,men=prev
        signals=[[],[]]
        for side,owner,kind in transitions(old,records):
            signals[side].append((owner,kind))
        result=list(values)
        for side,events in enumerate(signals):
            before,now=prior[side],values[side]
            carry=self.pending[side]
            self.pending[side]=None
            if carry and frame-carry[0]>SKEW:carry=None
            if not events and now>=before and not carry:continue
            counts=(men,held_bases(old))
            if carry:
                # Exactly one missing signal may arrive on the next sample.
                _,earlier,initial,readback,original=carry
                if earlier and not events:
                    if all(records.get(k)==old.get(k) for k,_ in earlier):
                        events,counts=earlier,original
                elif not earlier and events and before==readback==now:
                    before,counts=initial,original
                elif not earlier and not events and before==readback==now:
                    self.pending[side]=carry
                    continue
            if not events:
                # Roster update delayed. Only a native-sized loss is a candidate.
                if now<before and (not now or (before-now)%NATIVE_LOSS==0):
                    self.pending[side]=(frame,[],before,now,counts)
                continue
            if now==before:
                if before:self.pending[side]=(carry[0] if carry else frame,events,before,now,counts)
                continue
            # Protect scripted changes and do not restore more than a clipped
            # loss actually removed. Events in one tick share the same counts.
            if now!=max(0,before-NATIVE_LOSS*len(events)):continue
            costs=[loss_points(kind,side,*counts,self.sizes.get(owner-60)) for owner,kind in events]
            target=max(0,before-sum(costs))
            if target!=now:
                self.writing=(side,now,target,tuple(owner for owner,_ in events))
                try:ok=commit(side,target)
                finally:self.writing=None
                if not ok:
                    self.stale+=1
                    continue
            result[side]=target
            self.count[side]+=len(events)
            self.charged[side]+=before-target
            self.last=dict(frame=frame,side=side,events=events,costs=costs,soldiers=counts[0],
                           bases=counts[1],before=before,native=now,after=target)
        result=tuple(result)
        self.sample=(frame,result,records,soldiers)
        return result

    def report(self):
        return dict(events=tuple(self.count),charged=tuple(self.charged),last=self.last,stale=self.stale)
