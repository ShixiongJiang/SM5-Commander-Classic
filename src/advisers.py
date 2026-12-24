"""Battle appointments and independent, formation-aware strategy clocks."""
from struct import unpack_from

from factions import three_way
from army_morale import defeated
from campaign import ROLES, name
import strategy_points as planning
from command_points import guandu_income_side

# First choices for the edited campaign, in script order (blue, red, optional yellow).
# A named reserve cannot earn points before it appears. Prefer field officers.
NOMINEES = {
    200: ('皇甫嵩','張寶'), 201: ('逢紀','李儒'), 202: ('陳宮','鮑信'),
    203: ('郭嘉','陳宮'), 204: ('朱治','陳宮'), 205: ('陳宮','陳登'),
    206: ('周瑜','許劭','紀靈'), 207: ('孫乾','楊弘'), 208: ('郭嘉','沮授'),
    209: ('陳宮','郭嘉','沮授'), 210: ('周瑜','董昭'), 211: ('陳宮','荀彧'),
    212: ('司馬師','程昱'), 213: ('賈詡','諸葛亮'), 214: ('諸葛亮','賈詡'),
    215: ('賈詡','周瑜'), 216: ('周瑜','賈詡'), 217: ('陳宮','賈詡','周瑜'),
    218: ('龐統','鄭度'), 219: ('陸遜','王甫'), 220: ('朱治','諸葛亮'),
    221: ('陳宮','諸葛亮'), 222: ('蔣濟','諸葛瑾'), 223: ('諸葛瑾','蔣濟'),
    224: ('朱治','賈詡'), 225: ('陳宮','朱治'), 226: ('郭淮','法正'),
    227: ('法正','郭淮'), 228: ('陳宮','李儒'), 229: ('滿寵','馬良'),
    230: ('朱治','馬良'), 231: ('馬良','滿寵'), 232: ('陳宮','滿寵'),
    233: ('陸遜','黃權'), 234: ('黃權','陸遜'), 235: ('司馬懿','諸葛亮'),
    236: ('諸葛亮','劉曄'), 237: ('陳宮','鄭度','曹丕'), 238: ('賈逵','周魴'),
    239: ('周魴','蔣濟'), 240: ('陳宮','許劭'), 241: ('滿寵','陸遜'),
    242: ('陸遜','滿寵'), 243: ('司馬懿','諸葛亮'), 244: ('諸葛亮','司馬懿'),
}

ALTERNATES = {
    '曹操': ('荀攸','荀彧','郭嘉','程昱','賈詡','劉曄','司馬懿'),
    '袁紹': ('沮授','田豐','審配','荀諶','郭圖'),
    '劉備': ('諸葛亮','龐統','法正','徐庶','馬良','孫乾','簡雍'),
    '孫權': ('周瑜','魯肅','陸遜','呂蒙','諸葛瑾','張昭'),
    '孫策': ('周瑜','張昭','張紘'), '孫堅': ('朱治','程普','周瑜'),
    '呂布': ('陳宮','張遼'), '董卓': ('李儒','賈詡'),
    '關羽': ('馬良','王甫','廖化'), '曹仁': ('滿寵','趙儼','董昭'),
}


def assignments(scene, rows=None):
    """Use the same primary slots for panel, field and editor, never actor indices."""
    roster = getattr(scene,'roster',{}) if rows is None else rows
    entries = roster.items() if hasattr(roster,'items') else enumerate(roster)
    candidates = {i:r for i,r in entries if 2<=i<60 and r and len(r)>12
                  and r[1] in (0,1,2) and r[12] in ROLES and not 345<=r[12]<=360}
    chosen = NOMINEES.get(getattr(scene,'index',None),(None,None))
    result = {}
    sides = 3 if three_way(scene) else 2
    for side in range(sides):
        army = {i:r for i,r in candidates.items() if r[1]==side}
        chief = getattr(scene,'chiefs',{}).get(side)
        if chief not in army:
            chief = min(army,key=lambda i:(army[i][5]!=4,army[i][6]!=0,i),default=None)
        if chief is None:
            result[side] = (None,None)
            continue
        title = name(army.pop(chief)[12])
        choices = chosen[side:side+1]+ALTERNATES.get(title,())
        def priority(i):
            r = army[i]
            n = name(r[12])
            return (r[6]!=0,choices.index(n) if n in choices else len(choices),-ROLES[r[12]][4],i)
        result[side] = (chief,min(army,key=priority,default=None))
    return result


class AdviserClock:
    """Integrate each sampled rate until the next battle frame, regardless of panel state."""
    def __init__(self,scene):
        self.scene = scene
        self.pairs = assignments(scene)
        # Use the appointed commander in the deployed roster, independent
        # of the controlled side, adviser availability and officer slot.
        slow_side = guandu_income_side(self)
        self.last = None
        self.report = {}
        self.staff = {}
        for side,(chief,i) in self.pairs.items():
            role = scene.roster[i][12] if i is not None else None
            zhi = min(100,max(1,ROLES[role][4])) if role is not None else 0
            self.report[str(side)] = dict(planning.report(0,zhi,active=False,guandu_slow=side==slow_side),
                                          chief=chief,owner=i,role=role,defeated=False,contributors=[],
                                          reason='未出陣' if role is not None else '無軍師')
            # Sort once per battle. Reserves qualify only after spawning. Ignore
            # subordinate fragments and any mirror of the appointed officer.
            self.staff[side] = sorted(
                ((j,r[12],min(100,max(1,ROLES[r[12]][4])))
                 for j,r in getattr(scene,'roster',{}).items()
                 if 2<=j<60 and r[1]==side and r[12]!=role and r[12] in ROLES
                 and not 345<=r[12]<=360 and j not in getattr(scene,'linked',{})
                 and ROLES[r[12]][4]>planning.STAFF_THRESHOLD),
                key=lambda item:(-item[2],item[0]))

    def restore(self,previous,frame):
        for key,row in self.report.items():
            old = previous.get(key,{})
            minimum = planning.minimum_weight(row)
            if all(old.get(k)==row[k] for k in ('owner','role')):
                total, income, weight = (old.get(k) for k in ('frames','income','weight'))
                if (all(type(n) is int for n in (total,income,weight)) and 0<=total<=frame
                        and minimum*total<=income<=planning.MAX_WEIGHT*total
                        and minimum<=weight<=planning.MAX_WEIGHT):
                    # Keep accrued income. Older snapshots may predate the
                    # modifier, so scale only the next interval's rate.
                    if row['guandu_slow'] and not old.get('guandu_slow'):
                        weight = planning.guandu_growth(weight)
                    row['defeated'] = old.get('defeated') is True and old.get('chief')==row['chief']
                    row.update(frames=total,income=income,weight=weight,
                               rate=weight/(planning.SCALE*planning.UNIT))
        self.last = frame

    def _defeated(self,row,side,roster):
        # Same confirmed rout as action_hp. Script locks, off-camera absence,
        # retreat (8), a player replacement and a recycled slot are not defeats.
        # Preserve confirmation until the appointed officer actually returns.
        i = row['owner']
        off = 0x2b8+248*i
        if roster and len(roster)>=off+72:
            slot,team,model,initial,flags = unpack_from('<I4xIII16xI',roster,off+32)
            if (slot==i and team==side and initial!=465
                    and self.scene.aliases.get(model,model)==row['role']):
                if defeated(flags):return True
                if flags and not flags&7:return False
        return row['defeated']

    def tactic_zhi(self, roster=None):
        """Resolve before this frame's rolls, without advancing strategy income."""
        result = {}
        for side, (chief, officer) in self.pairs.items():
            row = self.report[str(side)]
            if officer is not None and not self._defeated(row, side, roster):
                result[side] = row['zhi']
                continue
            if chief is None:
                continue
            role = self.scene.roster[chief][12]
            off = 0x2b8 + 248 * chief
            if roster and len(roster) >= off + 72:
                slot, team, model, initial = unpack_from('<I4xIII', roster, off + 32)
                actual = self.scene.aliases.get(model, model)
                if slot == chief and team == side and initial != 465 and actual in ROLES:
                    role = actual
            if role in ROLES:
                result[side] = min(100, max(1, ROLES[role][4]))
        return result

    def step(self,frame,postures,unavailable=(),*,withdrawing=(),controlled=(),affiliations=None,roster=None):
        if self.last is not None and frame<self.last:return self.report
        delta = frame-self.last if self.last is not None else 0
        blocked = set(unavailable).union(withdrawing,controlled)
        def live(i,side,role):
            unit = postures.get(i)
            if not unit or not unit.get('general') or unit['role']!=role or unit['officer_hp']==0:
                return False
            # The combat engine can project both non-player armies to team 1.
            # Use the original affiliation when sampling the independent clocks.
            current = unit.get('command_side',unit['team'])
            if affiliations is not None:
                current = affiliations.get(i,current)
            return current==side
        for side in self.pairs:
            row = self.report[str(side)]
            # A state change applies at this frame, never retroactively to
            # all the earnings since the previous sample.
            row['frames'] += delta
            row['income'] += delta * row['weight']
            i = row['owner']
            unit = postures.get(i)
            combat = False
            if i is not None:
                row['defeated'] = self._defeated(row,side,roster)
            if i is None:
                reason = '無軍師'
            elif row['defeated']:
                reason = '軍師敗退'
            elif not live(i,side,row['role']):
                reason = '未在場'
            elif i in controlled:
                reason = '受控中'
            elif i in withdrawing:
                reason = '撤退中'
            elif i in unavailable:
                reason = '無法指揮'
            else:
                combat = unit['combat'] or any(parent==i and postures.get(child,{}).get('combat')
                                              for child,parent in getattr(self.scene,'linked',{}).items())
                reason = '交戰中' if combat else ''
            slots,others,seen = [],[],set()
            extra={}
            for j,role,zhi in self.staff[side]:
                if j in blocked or role in seen or not live(j,side,role):continue
                slots.append(j)
                others.append(zhi)
                seen.add(role)
                if planning.extra_staff(role,zhi):extra[j]=zhi
            active = not reason or combat
            if (active and i not in getattr(self.scene,'linked',{})
                    and planning.extra_staff(row['role'],row['zhi'])):
                extra[i]=row['zhi']
            weight = planning.weight(row['zhi'],combat,[*others,*extra.values()],active,guandu_slow=row['guandu_slow'])
            row.update(eligible=active,reason=reason,combat=combat,contributors=slots,others=others,extra_staff=extra,
                       weight=weight,rate=weight/(planning.SCALE*planning.UNIT))
        self.last = frame
        return self.report
