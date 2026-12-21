"""Single-use strategy traps. Fixed impact, no native special requests or extra rolls."""
from dataclasses import dataclass,field
from copy import copy
from balance import is_general,ratings
from woodland import forest_id
from personality import LABELS,TIER
from skills import Cast,FPS,SPECIAL,FIRE,EFFECTS,bound
from rockfall import rock_seconds

SPELLS={'火計準備':FIRE,'落石準備':'落石'}

def trap_stats(intelligence,kind,*,extension=0,kindle=False):
    """Seconds, field power multiplier, fort HP budget in thousandths."""
    edge=((bound(intelligence,1,100)-1)/99.)**2
    fire=SPELLS[kind]==FIRE
    enhanced=fire and kindle
    seconds=(bound(round(3+4*edge)+extension+int(enhanced),3,10)
             if fire else rock_seconds(intelligence,extension,prepared=True))
    strength=1.10 if enhanced else 1.
    return seconds,(.75+.5*edge)*strength,round((60+180*edge)*strength) if fire else None

@dataclass
class TrapCast(Cast):
    # Never overwrite a normal skill report, activation count or cooldown.
    prepared:dict=field(default_factory=dict)
    origin:object=None
    prepared_rule:object=None

@dataclass(frozen=True)
class Placement:
    """Keep the officer's own bonuses at the trap, outside the live roster."""
    origin:object
    rule:object
    intelligence:int
    traits:tuple
    extension:int
    reach:int
    spread:int
    scorch:int
    placed:int

def placement(q,tactics,placed,target=None):
    rule=tactics.resolve(q,target)
    traits=LABELS.get(q.role,()) if q.owner not in tactics.inactive else ()
    return Placement(copy(q),rule,ratings(q.role)[2],tuple(traits),
                     rule.seconds+tactics.battle.parts(q,'focus')[0],
                     tactics.reaction(q,'reach'),tactics.reaction(q,'spread'),
                     tactics.reaction(q,'scorch'),placed)

def available(q):
    return (q and q.count and is_general(q) and
            (q.observed is None or q.observed>0))

class PreparedEffects:
    def __init__(self):
        self.active={}
        self.bodies={}
        self.report={}

    def trigger(self,frame,kind,q,d,tactics,site=None,*,setup=None):
        """Start a trap centered on the entrant, never on a moving caster."""
        skill=SPELLS.get(kind)
        if (not skill or not available(q) or not d or not d.count or d.team==q.team
                or site is not None and (skill!=FIRE or d.sub or not is_general(d)
                    or tactics.scene.base_at(d.x,d.z)!=site)):return None
        prior=self.active.get(q.owner)
        if prior and prior.end>frame:return None
        forest=forest_id(tactics.scene,d.x,d.z) if skill==FIRE and site is None else None
        area=site is not None or forest is not None
        if setup is None:setup=placement(q,tactics,frame,d)
        intelligence=setup.intelligence
        # Only the originator's own modifiers count. A fire or rock trap
        # must not gain 神將 just because the officer normally uses 神速.
        rule,traits=setup.rule,setup.traits
        seconds,scale,budget=trap_stats(intelligence,kind,extension=setup.extension,kindle='火攻' in traits)
        siege=4 if '鳳雛' in traits and d.slot in tactics.station else 0
        extra=max(siege,setup.reach)*100
        spread=setup.spread
        end=frame+seconds*FPS
        row=dict(kind=kind,skill=skill,owner=q.owner,role=q.role,team=q.team,
                 target=d.owner,site=site,forest=forest,started=frame,end=end,seconds=seconds,
                 intelligence=intelligence,tier=TIER.get(q.role,0),trap_scale=round(scale,6),
                 trap_budget=budget if area else None,trap_scorch=setup.scorch,placed=setup.placed,
                 radius=None if area else min(2400,EFFECTS[skill][0]+extra),
                 squads=None if area else min(4,EFFECTS[skill][1]+spread),
                 hits=0,troop_hits=0,soldier_damage=0.)
        self.active[q.owner]=TrapCast(phase=SPECIAL,started=frame,end=end,
                    impact=(d.x,d.y,d.z,d.key,q.key),fire_site=site,fire_forest=forest,
                    fire_power=bound(rule.skill_power,0,50),extra_radius=extra,
                    extra_squads=spread,prepared=row,origin=setup.origin,prepared_rule=rule)
        return row

    def step(self,frame,groups,cmd,tactics,gates,skills):
        """Run after the normal skill draws and before the shared HP settlement."""
        self.report={}
        if not self.active:return
        for owner,c in tuple(self.active.items()):
            q=c.origin
            if not c.started<=frame<c.end:
                del self.active[owner]
                continue
            self.report[owner]=c.prepared
            # Use the same physical positions for the hit as for entry.
            # Leave the ordinary special, formation buffs and other traps alone.
            if self.bodies:
                view=copy(tactics)
                view.sites=tactics.sites.copy()
                for j,d in self.bodies.items():
                    site=tactics.scene.base_at(d.x,d.z)
                    if site is None:view.sites.pop(j,None)
                    else:view.sites[j]=site
                skills.late_area(q,c,{**groups,**self.bodies},cmd,view,gates,c.prepared)
            else:
                skills.late_area(q,c,groups,cmd,tactics,gates,c.prepared)
