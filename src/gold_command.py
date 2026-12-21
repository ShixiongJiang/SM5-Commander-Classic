"""Named command effects. All selections use one battle snapshot, before any roll."""
from dataclasses import replace
from balance import ratings
from character_actions import identity
from personality import LABELS
from specialties import contact,hp
from trait_range import first,within

ORDER=frozenset('任才 神威 神將 鬥將 矍鑠 奸雄 梟雄 神機 王佐之才'.split())
SHENJIANG_SKILLS=frozenset(('神速','強襲','齊射'))
SHENJIANG_CHANCE=25
SHENJIANG_SECONDS=5

class CommandTraits:
    def __init__(self,t,skill_types):
        self.borrowed={}
        self.changes={}
        active=[q for q in t.generals if q.count and q.owner not in t.inactive and hp(q)>0]
        for q in active:
            keys=ORDER.intersection(LABELS.get(q.role,()))
            if not keys:continue
            friends=[a for a in t.friends[q.slot] if a.count and hp(a)>0]
            foes=[a for a in active if a.team!=q.team and within(q,a)]
            if '任才' in keys and not q.sub:
                staff=[ratings(a.role) for a in [q]+first(q,friends)]
                self.borrowed[q.owner]=max(v[0] for v in staff),max(v[2] for v in staff)
            if '王佐之才' in keys and not q.sub:
                # Only the soldiers' command input changes. Use the same
                # ownership and activity checks as 任才, without sharing staff.
                lead,_,intel,charm=ratings(q.role)
                prior=self.borrowed.get(q.owner,(lead,intel))
                self.borrowed[q.owner]=max(prior[0],charm),prior[1]
            if '奸雄' in keys:
                for a in first(q,friends):self.put(a,'奸雄')
            if '神機' in keys:
                for a in first(q,foes):self.put(a,'神機')
            if '神威' in keys:
                for a in t.groups.values():
                    if a.team==q.team and a.owner==q.owner and a.count:
                        t.battle.give_troops(q,a,'horse','tempo',14,'神威')
                if q.slot in t.battle.engaged:
                    for a in first(q,foes):
                        if not (t.reaction(a,'clear') or t.reaction(a,'cleanse')):self.put(a,'神威')
            if '神將' in keys:
                # Filter before taking the nearest three. Rock and fire
                # officers never consume one of the support slots.
                eligible=[a for a in friends if skill_types.get(a.role) in SHENJIANG_SKILLS]
                for a in first(q,eligible,count=3):self.put(a,'神將')
            if '鬥將' in keys and sum(a.target==q.slot and contact(a,q) for a in foes)>=2:
                self.put(q,'鬥將')
            if '矍鑠' in keys and t.reactions is not None:
                fought=getattr(t.reactions,'fought',{}).get(identity(q),0)
                if fought>=600:self.put(q,'矍鑠',min(10,fought//600))
            if '梟雄' in keys:
                engaged=[a for a in foes if a.slot in t.battle.engaged]
                for a in first(q,engaged,count=1):
                    self.put(a,'梟雄奪勢')
                    self.put(q,'梟雄')

    def put(self,a,name,n=1):
        self.changes.setdefault(a.slot,{})[name]=n

    def adjust(self,q,r,m):
        effects=self.changes.get(q.slot)
        if not effects:return r,m
        levels=effects.get('矍鑠',0)
        trick=int('神機' in effects)
        duel=int('鬥將' in effects)
        split=int('梟雄' in effects)-int('梟雄奪勢' in effects)
        m+=levels+12*duel-6*('神威' in effects)
        # Friendly duration sources compete in Tactics.skill_duration.
        if trick or duel or split or levels:
            r=replace(r,first=r.first+2*trick,seconds=r.seconds-2*trick,
                      burst=r.burst+duel+split,musou_power=r.musou_power+3*levels)
        return r,max(5,min(45,m))
