"""Army-wide command traits. Rebuilt for every battle snapshot on either side."""
from specialties import hp,close
from trait_range import first
from personality import LABELS

# Role, signature, requires engagement, targets opposition, text.
# Values are minima competing with equivalent effects, never extra rolls.
RULES={
 11:('威震華夏',True,False,'友將體力≤50%時無雙率+2點'),
 16:('天下無雙',True,False,'友將無雙威力+5%'),
 2:('狼顧',False,True,'交戰敵將特技率相對−4%')}
SHORT={11:'威震',16:'無雙',2:'狼顧'}

class ArmyTraits:
    def __init__(self,t,special,extra=(),withdrawn=()):
        self.sent={}
        self.received={}
        self.active=set()
        # Every formation has a leader, but each side has just one scenario
        # chief. Never promote an escort, a scripted objective or a surviving
        # officer when that chief is absent or the scene is unknown.
        officers=getattr(t,'passive_generals',t.generals)
        def chief(q):
            seat=getattr(q,'command_seat',q.owner)
            if seat is None or t.chiefs.get(t.affiliations.get(seat,q.team))!=seat:return False
            if not getattr(q,'human',False):return True
            row=getattr(t.scene,'roster',{}).get(seat)
            return bool(row and row[12]==q.role)
        self.chiefs={q.slot for q in officers if not q.sub and chief(q)}
        live=[q for q in officers if q.owner not in t.inactive and q.owner not in withdrawn
              and q.count and hp(q)>0]
        engaged=t.battle.engaged.union(extra)
        for q in live:
            if q.role not in RULES or q.slot not in self.chiefs:continue
            tag,fighting,hostile,_=RULES[q.role]
            if tag not in LABELS.get(q.role,()):continue
            self.sent[q.slot]=0
            if (q.slot in engaged or (q.team,q.role) in special)!=fighting:continue
            self.active.add(q.slot)
            candidates=[]
            eligible=t.opposed if hostile else t.same_army
            for v in live:
                if q.slot==v.slot or not eligible(q,v):continue
                if q.role==11 and hp(v)>500+1e-4:continue
                if q.role==2 and v.slot not in engaged:continue
                if close(q,v):candidates.append(v)
            for v in first(q,candidates):
                self.received.setdefault(v.slot,set()).add(q.role)
                self.sent[q.slot]+=1

    def for_unit(self,q):
        return self.received.get(q.slot,())

    def report(self,q,row):
        if q.role in RULES:
            row['army_chief']=q.slot in self.chiefs
            row['army_active']=q.slot in self.active
            row['army_targets']=self.sent.get(q.slot,0)
        if q.slot in self.received:row['army_traits']=sorted(self.received[q.slot])
