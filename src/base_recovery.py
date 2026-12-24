"""Limit native recovery only under attack. Never write a heal or change a capture."""
from dataclasses import dataclass, field
from struct import Struct
from base_capture import LIMITS
from vision import FORTS_OFFSET, FORT_SIZE

IDENTITY = Struct('<III')       # index, native class, terrain region
STATE = Struct('<IiI')         # side, signed capture counter, handover
HP = Struct('<i')
FPS = 60


def retreat_owners(scene,records):
    """Native fort owners, before yellow is folded into red for combat.

    The garrison can stay with the old faction throughout a handover. Neither
    side may retreat there until both records agree. A failed read is not an
    empty battlefield, so leave live withdrawals pending on incomplete data.
    """
    if not records or len(records)!=20*FORT_SIZE:return None
    owners={}
    for j in scene.forts:
        if not 0<=j<20:continue
        b=FORT_SIZE*j
        index,kind,node=IDENTITY.unpack_from(records,b+192)
        native,hp,transition=STATE.unpack_from(records,b+464)
        if (index==j and scene.cells.get(node)==j and kind<len(LIMITS)
                and native in (0,1,2) and not transition and 0<hp<=LIMITS[kind]):
            owners[j]=native
    return owners


@dataclass
class Site:
    identity: tuple
    hp: int
    frame: int
    used: set = field(default_factory=set)
    arriving: dict = field(default_factory=dict)
    credit: dict = field(default_factory=dict)
    allowed: int = 0
    denied: int = 0

    def defenders(self, present, limit):
        # Each officer's formation can start a defense once per ownership.
        # Snapshot field strength upon entry, even if the order comes later.
        for pool in (self.arriving, self.credit):
            for key in tuple(pool):
                if key not in present:del pool[key]
        for key,(soldiers,defending) in present.items():
            if key in self.used:continue
            n=self.arriving.setdefault(key,soldiers)
            if not defending:continue
            self.used.add(key)
            del self.arriving[key]
            if self.hp < limit and n>0:self.credit[key]=n

    def spend(self,n):
        for key in tuple(self.credit):
            paid=min(n,self.credit[key])
            n-=paid
            self.credit[key]-=paid
            if not self.credit[key]:del self.credit[key]
            if not n:break


def contested_sites(tactics,downhill):
    # Use the actual footprint and all live squads, including the vanguard.
    # A friendly supply column never counts as an intruder. Ranged fire can
    # reach a base even if the enemy is still outside its boundary.
    threatened=set(downhill.attacked) if downhill.last==tactics.frame else set()
    occupants=getattr(tactics,'passive_groups',tactics.groups)
    for slot,site in tactics.sites.items():
        q=occupants.get(slot)
        if q is not None and q.count and q.team!=tactics.ownership.get(site,q.team):
            threatened.add(site)
    return threatened


class BaseRecovery:
    def __init__(self):
        self.sites={}
        self.report={}
        self.pending=None

    def step(self,field,frame,records,owners,posts,blocked,patrols,contested):
        self.report={}
        if not records or len(records)!=20*FORT_SIZE:return
        sc=field.scene
        inside={}
        for i,p in posts.items():
            site=p.get('site')
            if (not 2<=i<60 or not p.get('general') or not p.get('officer_hp')
                    or site is None or owners.get(site)!=p['team'] or i in patrols):continue
            # Postures has already excluded supply waves, officers and deputies
            # from the soldier count. Retiring units may arrive at their home
            # before their withdrawal switches to a genuine guard assignment.
            key=(i,p['role'])
            defending=(field.march.base_defenses.get(i)==site or p.get('combat')
                       or p.get('guard',0)>0)
            inside.setdefault(site,{})[key]=(p['soldiers'],bool(defending and i not in blocked))
        for j,side in owners.items():
            if not 0<=j<20 or side not in (0,1):continue
            b=FORT_SIZE*j
            index,kind,node=IDENTITY.unpack_from(records,b+192)
            native,hp,transition=STATE.unpack_from(records,b+464)
            if (index!=j or sc.cells.get(node)!=j or kind>=len(LIMITS)
                    or native!=side or transition or hp>LIMITS[kind]):
                self.sites.pop(j,None)
                continue
            limit=LIMITS[kind]
            identity=(kind,node,side)
            s=self.sites.get(j)
            present=inside.get(j,{})
            if s is None or s.identity!=identity or frame<s.frame:
                # Opening defenders and an army already standing on a freshly
                # captured site do not earn a future repair by staying there.
                s=self.sites[j]=Site(identity,hp,frame,used=set(present))
            elif frame>s.frame:
                # An officer that departs or begins withdrawing forfeits
                # unspent recovery. A surviving wave is never a new arrival.
                for key in tuple(s.credit):
                    if key[0] in blocked:del s.credit[key]
                s.defenders(present,limit)
                gain=hp-s.hp
                gap=frame-s.frame
                # Native recovery is +1 per second, staggered by site. Larger
                # scripted adjustments are not normal regeneration. Never
                # apply a correction across a long gap or ownership change.
                if 0<gain<=(gap+FPS-1)//FPS and gap<=2*FPS:
                    # Leave SM5's normal recovery alone as soon as the base
                    # is clear. Reinforcement dispatch is independent of HP.
                    under_attack=j in contested
                    allow=min(gain,sum(s.credit.values())) if under_attack else gain
                    denied=gain-allow
                    if denied:
                        old,new=HP.pack(hp),HP.pack(hp-denied)
                        self.pending=(j,old,new,identity)
                        try:
                            if field.write('base_recovery',j,old,new):
                                hp-=denied
                                s.denied+=denied
                        finally:self.pending=None
                    if under_attack:s.spend(allow)
                    s.allowed+=allow
                if hp>=limit:s.credit.clear()
                s.frame,s.hp=frame,hp
            self.report[j]=dict(side=side,counter=hp,remaining=sum(s.credit.values()),
                                restored=s.allowed,blocked=s.denied)
        for j in tuple(self.sites):
            if j not in owners:del self.sites[j]

    def address(self,field,j,old,new):
        # Verify the current base and ownership again just before the normal
        # Field.write compare-and-write. Only the signed counter is writable.
        if (not self.pending or self.pending[:3]!=(j,old,new) or not 0<=j<20
                or len(old)!=4 or len(new)!=4 or not 1<=HP.unpack(old)[0]-HP.unpack(new)[0]<=2):
            raise ValueError('unverified base recovery')
        kind,node,team=self.pending[3]
        addr=field.p+FORTS_OFFSET+FORT_SIZE*j
        if (not field.good() or field.g.read(addr+192,12)!=IDENTITY.pack(j,kind,node)
                or field.g.read(addr+464,12)!=STATE.pack(team,HP.unpack(old)[0],0)):return
        return addr+468
