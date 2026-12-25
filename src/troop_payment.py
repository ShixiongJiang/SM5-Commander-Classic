"""Settle a verified officer hit against actual escort HP in the Field adapter.

Each rendered body pays from its own health. A fully distant group instead
pays from its integer troop reserve. The two representations never overlap.
"""
import actor_layout as slots_tc
from collections import defaultdict
from dataclasses import dataclass,replace
from math import ceil,cos,floor,isfinite,sin
from struct import Struct

from balance import STANDARD_HP,is_officer,soldier_count,troop_type,unshared_point
from escort_rules import HEIGHT,allocate,eligible,fraction,near,radius
from field_contact import field_squad,remote_share
from reserve_units import known_pool

U=Struct('<I')
F=Struct('<f')
PAIR=Struct('<ff')
XYZ=Struct('<fff')
_TEMPLATE=Struct('<96i')

def _position(ab,slot):
    x,y,z=XYZ.unpack_from(ab,728*slot+20)
    if 0<x<96000 and 0<z<96000 and -20000<y<40000:
        return x,y,z

def _member_hp(field,cmd,q):
    """Mean full HP of a reserve soldier using the squad's model template."""
    roles=[r for r in field.models[q.kind][1:q.full] if 350<=troop_type(r)<=360]
    if q.leader and 350<=troop_type(q.role)<=360:
        roles.append(q.role)
    if not roles:
        roles=[350 if is_officer(q) else q.role]
    total=0.
    for role in roles:
        base=field.core.get(role,(0,))[0]
        total+=(base if 0<base<=20000 else 60.)*cmd.trooper(q,role).durability
    # Reserve points and displayed actor HP must use the same units,
    # including when a rendered general receives cover from a distant pool.
    return total/len(roles)*getattr(cmd,'hp_scale',1.)

@dataclass
class _Bucket:
    q:object
    count:int
    hp:float
    unit:float
    before:bytes
    actor:int=0
    ident:tuple=()
    available:int|None=None
    projected:bool=False

    @property
    def points(self):
        return self.hp-1 if self.available is None else self.available

    @property
    def room(self):
        # The game owns deaths and kill credit, including the last reserve point.
        return self.points*self.unit

def _offsets(field,kind):
    """Read SM5's actual formation offsets once per battle and template.

    Record 11 in memory packs its three flags together. The next 30 X and
    30 Z offsets use 100 world units per step, followed by the model table
    already read by Field. Never guess a formation for another layout.
    """
    cache=vars(field).setdefault('_escort_offsets',{})
    if kind not in cache:
        raw=field.g.read(0x769008+kind*_TEMPLATE.size,_TEMPLATE.size)
        if not raw or len(raw)!=_TEMPLATE.size:return
        row=_TEMPLATE.unpack(raw)
        size=row[0]
        if (not 1<size<=30 or row[66:]!=tuple(field.models[kind])
                or any(abs(v)>8 for v in row[6:66]) or not any(row[6:66])):
            cache[kind]=None
        else:
            cache[kind]=tuple((100*x,100*z) for x,z in zip(row[6:6+size],row[36:36+size]))
    return cache[kind]

def _nearby_count(field,cmd,sg,chief,origin,q,n):
    """Project living members, never just the head of a long formation.

    A squad can straddle either edge of the radius. Return None for unknown
    layouts. Rendered bodies always use measured positions.
    """
    offsets=_offsets(field,q.kind) if field_squad(q,cmd.scene) and known_pool(q) else None
    alive=U.unpack_from(sg,0x5020+616*q.slot+16)[0]
    return formation_count(chief,origin,q,n,field.models,offsets,alive)

def formation_count(chief,origin,q,n,models,offsets,alive):
    """Count living escorts in reach using the same layout in field and replay."""
    if abs(origin[1]-q.y)>HEIGHT:return 0
    if (not offsets or q.full>len(offsets) or not isfinite(q.yaw)
            or alive>>q.full or alive.bit_count()!=q.count):
        return None
    # Transform the officer to local formation coordinates once. This is
    # the inverse of the native X'=X*cos+Z*sin, Z'=Z*cos-X*sin spawn rotation.
    dx,dz=origin[0]-q.x,origin[2]-q.z
    c,s=cos(q.yaw),sin(q.yaw)
    x,z=dx*c-dz*s,dx*s+dz*c
    reach=radius(chief)**2
    count=0
    for k in range(q.full):
        if not alive&(1<<k):continue
        role=models[q.kind][k] if k else q.role
        if not 350<=troop_type(role)<=360:continue
        u,v=offsets[k]
        if (x-u)**2+(z-v)**2<=reach:count+=1
    return min(n,count)

def _buckets(field,cmd,sg,ab,bodies,chief,origin):
    rendered=origin
    if getattr(chief,'world_y',None) is not None:rendered=(chief.x,chief.world_y,chief.z)
    for q in cmd.groups.values():
        if not eligible(cmd,chief,q):continue
        n=soldier_count(q)
        if not n:continue
        if q.active:
            # Even one streamed actor disqualifies the entire reserve.
            seen=set()
            for slot,k,ident in bodies.get(q.slot,()):
                if k in seen or len(seen)>=n or (not k and is_officer(q)):continue
                point=_position(ab,slot)
                if not point or not near(rendered,point,chief):continue
                pos=slot*728+256
                mx,hp,bar=XYZ.unpack_from(ab,pos)
                if not (1.<hp<=mx and 0<=bar<=mx*1.1):continue
                # Skip an actor resized or struck by a skill earlier this tick.
                # Never restore from the stale, pre-adjustment snapshot.
                record=field.soldiers.previous.get(slot)
                if not record or record[0]!=(ident,q.team) or abs(record[1]-1000.*hp/mx)>.001:continue
                seen.add(k)
                yield _Bucket(q,1,hp,1.,bytes(ab[pos+4:pos+12]),slot,ident)
            continue
        reserve=U.unpack_from(sg,0x5020+616*q.slot+60)[0]
        if not 1<reserve<=q.capacity<=1000000:continue
        base=field.reserves.previous.get((q.team,q.key))
        if not base or base[:3]!=(reserve,q.capacity,q.count):continue
        close=_nearby_count(field,cmd,sg,chief,origin,q,n)
        projected=close is not None
        if not projected:
            # Unknown templates keep only the original centre-based share.
            if not near(origin,(q.x,q.y,q.z),chief):continue
            close=n
        # Only close members may fund a transfer. The HP value of a reserve
        # point, however, still describes the original, whole formation.
        available=(reserve-1)*close//n
        if not available:continue
        members=n+q.full-q.count
        unit=members*_member_hp(field,cmd,q)/q.capacity
        if unit>0:yield _Bucket(q,close,reserve,unit,U.pack(reserve),available=available,projected=projected)

def _write(field,cmd,sg,settled,b,old,new):
    """Compare the full identity and exact prior value again, also on rollback."""
    q=b.q
    if b.actor:
        if not field.actor_ok(b.actor,q,b.ident):return False
        if field.g.read(field.p+0x5020+616*q.slot+68,4)!=U.pack(q.owner):return False
        if not field.write('health',b.actor,old,new):return False
        hp=1000.*F.unpack_from(new)[0]/b.ident[-1]
        field.soldiers.applied(b.actor,hp)
        if q.owner in getattr(cmd,'preparing',()):
            field.postures.previous['m',q.team,q.key,b.actor,b.ident[1]]=hp
        field.changes[1]+=1
    else:
        off=0x5020+616*q.slot
        snapshot=sg[off+16:off+72]
        # The officer and soldiers can be in the same record. Its officer
        # may already have had a successful normal combat correction.
        if q.slot in settled and not q.active:
            snapshot=snapshot[:40]+settled[q.slot]+snapshot[44:]
        if field.g.read(field.p+off+16,56)!=snapshot:return False
        if not field.write('reserve',q.slot,old,new):return False
        sg[off+60:off+64]=new
        value=U.unpack(new)[0]
        field.reserves.applied(q,value)
        if q.owner in getattr(cmd,'preparing',()):
            field.postures.previous['s',(q.team,q.key),q.capacity]=value
    return True

def _plan(buckets,amount,residuals):
    """Split real HP evenly. Carry fractional reserve costs between hits.

    A reserve is quantized to whole points. Charge the largest outstanding
    fractions first, rotating an otherwise permanent first-squad rounding bias.
    """
    shares=allocate(amount,[(b.count,b.room) for b in buckets])
    debts={}
    writes=[]
    paid=0.
    remote=[]
    for b,part in zip(buckets,shares):
        if b.actor:
            value=F.unpack(F.pack(max(1.,b.hp-part)))[0]
            new,cost=PAIR.pack(value,value),b.hp-value
            if cost>0:
                writes.append((b,new))
                paid+=cost
        else:
            due=part+residuals.get(b.q.slot,0.)
            whole=min(b.points,max(0,floor(due/b.unit)))
            debts[b.q.slot]=due-whole*b.unit
            remote.append([b,whole])
    due=sum(debts.values())
    remote.sort(key=lambda row:debts[row[0].q.slot]/row[0].unit,reverse=True)
    for b,whole in remote:
        if due>1e-8 and whole<b.points:
            whole+=1
            due-=b.unit
            debts[b.q.slot]-=b.unit
        if whole:
            writes.append((b,U.pack(b.hp-whole)))
            paid+=whole*b.unit
    writes.sort(key=lambda row:(row[0].q.slot,row[0].actor))
    return writes,paid,debts

def _record(field,q,value,live,settled,corrected):
    j=q.slot
    if q.active&1:
        health=live[j][1][-1]*value/1000.
        settled[j]=PAIR.pack(health,health)
        corrected[j]=replace(q,observed=value)
    else:
        settled[j]=U.pack(int(value))
        corrected[j]=replace(q,hp=int(value))
    field.combat.applied(q,value)
    if field.war:field.postures.settled_health(q,value)

def limit_ambush(field,cmd,sg,ab,live,settled,corrected,shares):
    """Apply the ordinary ambush limit to the officer's actual settled loss.

    The cap applies even to an unprotected officer. A cap correction never
    appears in the payment report and consumes no soldier HP.
    """
    battle=field.combat
    paid={s['leader']:s['saved'] for s in shares}
    changed=set()
    for j,(baseline,minimum) in battle.ambush_floor.items():
        q=cmd.groups[j]
        current=corrected.get(j,q)
        hp=current.observed if q.active&1 else current.hp
        expected=battle.escort_hits[j][2]+paid.get(j,0.)
        if hp is None or hp<=10 or abs(hp-expected)>.001 or q.key not in battle.previous:continue
        if hp<minimum-1e-5:
            value=field.recover_hp(q,minimum,sg,ab,live,settled.get(j),transfer=True)
            if value is not None:
                _record(field,current,value,live,settled,corrected)
                hp=value
                changed.add(j)
        battle.ambush_net.spend(battle.frame,(q.team,q.key),baseline-hp)
    return changed

def _remote_contact(field,cmd,chief,buckets):
    return (all(b.projected for b in buckets)
            and remote_exchange(field.combat,cmd,chief,(b.q for b in buckets),field.skills))

def remote_exchange(battle,cmd,chief,donors,skills):
    """Apply the extra screen only to a verified remote army exchange.

    A real officer loss may also come from an indirect hit. Require a live
    soldier contribution on the native targeting front, not just a nearby
    enemy. Partly streamed escorts retain only the normal paid transfer.
    """
    j=chief.slot
    if (j not in battle.remote_impact
            or not field_squad(chief,cmd.scene) or cmd.locked(chief) or j in cmd.tower_targets
            or j in battle.pulses or j in battle.ambush_floor or j in battle.capped
            or j in getattr(skills,'native_losses',()) or j in getattr(skills,'hits',())
            or any(not field_squad(q,cmd.scene) or not known_pool(q) for q in donors)):
        return False
    parts=cmd.escort_parts.get(j,{})
    if not any(isinstance(k,tuple) and k[0]=='soldiers' and w>0 for k,w in parts.items()):
        return False
    attackers=[cmd.groups[i] for i,dst in battle.front[1].items() if dst==j]
    if not attackers or any(not field_squad(q,cmd.scene) for q in attackers):return False
    return not any(q.active and eligible(cmd,chief,q) for q in cmd.groups.values())

def exposure_shares(share,count,ratio):
    """Return ordinary and total protection as fractions of the capped hit.

    The near estimate describes pressure before the common cap. Only its
    outstanding difference can be intercepted. Price the normal escort
    share on that smaller exposure too, so the same soldiers are not
    charged again through the extra line damage.
    """
    if not 0.<share<1.:return share,share
    fitted=remote_share(share,count)
    exposure=min(1.,(1.-fitted)*ratio/(1.-share))
    if exposure>=1.:return share,share
    normal=share*exposure
    return normal,normal+(1.-exposure)

def _extra_paid(field,buckets,charged,paid,baseline,debt):
    """Credit only committed extra whole reserve points, never the normal share.

    Re-run the allocation without the remote adjustment using the same opening
    balances. A rounding point shifting between squads is not an extra payment.
    """
    normal,cost,_=_plan(buckets,baseline,debt) if baseline else ([],0.,{})
    previous={b.q.slot:U.unpack(new)[0] for b,new in normal}
    remaining=paid-cost
    for b,new in charged:
        extra=previous.get(b.q.slot,b.hp)-U.unpack(new)[0]
        points=min(extra,floor((remaining+1e-8)/b.unit))
        if points>0:
            field.reserves.escort_paid(b.q,field.combat.frame,points)
            remaining-=points*b.unit

def _bodies(rows):
    bodies=defaultdict(list)
    for slot,q,k,ident,_ in rows:
        if 350<=troop_type(ident[2])<=360:
            bodies[q.slot].append((slot,k,ident))
    return bodies

def _journal(hit_pulses,charged,j):
    # Only journal completed transfers. A failed debit or a rollback
    # is never a fresh hit. Keep each recipient's own HP denominator.
    if hit_pulses is None:return
    for b,new in charged:
        if b.actor:
            loss=(b.hp-F.unpack_from(new)[0])*1000./b.ident[-1]
        else:
            members=soldier_count(b.q)+b.q.full-b.q.count
            loss=(b.hp-U.unpack(new)[0])*1000.*members/b.q.capacity
        hit_pulses.append((b.q.slot,loss,j))

def settle_player(field,cmd,sg,ab,rows,settled,loss,unit,credit,*,hit_pulses=None):
    """Fund a real P1 loss from linked soldiers, without an NPC officer record.

    The caller validates the ordinary hit. Only its callback may refund P1.
    Soldier debits and rollback compare the actual HP and ownership afresh.
    """
    chief=getattr(cmd,'player_officer',None)
    valid=getattr(cmd,'player_valid',None)
    if (not chief or chief.owner!=0 or chief.team!=0 or not valid or not callable(credit)
            or not 0<loss<=1000 or not 0<unit<=20 or not field.good() or not valid()):return
    # There is only one measured player loss per combat snapshot. A second
    # pass cannot re-use the same hit even when an updated reserve still has HP.
    key=('player',chief.slot,chief.role)
    stamp=(field.combat.frame,key)
    if getattr(field,'_player_transfer',None)==stamp:return
    origin=chief.x,chief.y,chief.z
    bodies=_bodies(rows)
    buckets=[b for b in _buckets(field,cmd,sg,ab,bodies,chief,origin)
             if b.actor or b.unit<=loss*unit+1e-8]
    if not buckets:return
    counts=defaultdict(int)
    for b in buckets:counts[b.q.slot]+=b.count
    share=fraction(cmd,chief,[(cmd.groups[j],n) for j,n in counts.items()])
    if not 0<share<=1:return
    limit=min(loss-1./unit,sum(b.room for b in buckets)/unit)
    if limit<=0:return
    goal=min(limit,loss*share)
    family=(unit,tuple((b.q.key,b.q.capacity,b.count,b.unit) for b in buckets if not b.actor))
    old,carry,debt=field.soldier_pay_carry.get(key,(None,0.,{}))
    if old!=family:carry,debt=0.,{}
    quantum=min(0. if b.actor else b.unit/unit for b in buckets)
    bound=max(.5,quantum)
    target=min(limit,goal+carry)
    field._player_transfer=stamp
    if target<=0 or target+1e-8<quantum:
        field.soldier_pay_carry[key]=(family,min(bound,goal+carry),debt)
        return
    writes,paid,remaining=_plan(buckets,target*unit,debt)
    if not writes or paid<=0:
        field.soldier_pay_carry[key]=(family,min(bound,goal+carry),debt)
        return
    charged=[]
    committed=False
    try:
        for b,new in writes:
            if not valid() or not _write(field,cmd,sg,settled,b,b.before,new):return
            charged.append((b,new))
        if not valid():return
        saved=credit(min(target,paid/unit))
        if saved is None or not isfinite(saved) or saved<=0:return
        committed=True
    finally:
        if not committed:
            for b,new in reversed(charged):
                _write(field,cmd,sg,settled,b,new,b.before)
    carry=max(-bound,min(bound,goal+carry-saved))
    field.soldier_pay_carry[key]=family,carry,remaining
    _journal(hit_pulses,charged,chief.slot)
    return dict(leader=chief.slot,saved=saved,paid_hp=paid,soldiers=sum(counts.values()))

def settle(field,cmd,sg,ab,rows,live,settled,corrected,*,hit_pulses=None):
    """Debit nearby soldiers before refunding the verified ordinary hit."""
    hits=field.combat.escort_hits
    if not hits or not field.good():return []
    bodies=_bodies(rows)
    results=[]
    for j,(pre,ordinary,expected) in sorted(hits.items()):
        chief=cmd.groups.get(j)
        if not chief or not field.officer_ok(chief):continue
        prior=field.combat.previous.get(chief.key)
        visible=bool(chief.active&1)
        if not prior or prior[0]!=(chief.team,chief.actor,visible):continue
        current=corrected.get(j,chief)
        hp=current.observed if visible else current.hp
        if hp is None or abs(hp-expected)>.001 or not 10<hp<pre<=1000 or ordinary<=0:continue
        if visible:
            if j not in live:continue
            slot,ident=live[j]
            origin=_position(ab,slot)
            if not origin or slot!=chief.actor or not field.actor_ok(slot,chief,ident):continue
            pos=slot*728+260
            if field.g.read(field.a+pos,8)!=settled.get(j,ab[pos:pos+8]):continue
            unit=ident[-1]/1000.
        else:
            if chief.actor!=slots_tc.EMPTY or field.g.read(field.p+0x5020+616*j+56,4)!=U.pack(int(hp)):continue
            origin=chief.x,chief.y,chief.z
            unit=STANDARD_HP*cmd.stats[j].durability*getattr(cmd,'hp_scale',1.)/1000.
        # Some distant pools represent several HP with a single point. If
        # even the entire hit could not use one point, this pool cannot pay.
        # Keep one actual HP on the struck actor, in the current bar's scale.
        # Only the excess can be reimbursed by a soldier payment.
        maximum=min(pre-hp-unshared_point(cmd,chief),ordinary)
        if maximum<=1e-7:continue
        buckets=[b for b in _buckets(field,cmd,sg,ab,bodies,chief,origin)
                 if b.actor or b.unit<=maximum*unit+1e-8]
        if not buckets:continue
        counts=defaultdict(int)
        for b in buckets:counts[b.q.slot]+=b.count
        share=fraction(cmd,chief,[(cmd.groups[k],n) for k,n in counts.items()])
        if not 0<share<=1.:continue
        limit=min(maximum,sum(b.room for b in buckets)/unit)
        normal=share
        remote=not visible and _remote_contact(field,cmd,chief,buckets)
        if remote:
            normal,share=exposure_shares(share,sum(counts.values()),field.combat.remote_impact[j])
        ordinary_goal=min(limit,ordinary*normal)
        goal=min(limit,ordinary*share)
        # Fractional bar units are useful only while the same officer,
        # representation and reserve identities are still present.
        key=chief.team,chief.key
        family=visible,chief.actor,remote,tuple((b.q.key,b.q.capacity,b.count,b.unit) for b in buckets if not b.actor)
        old,carry,debt=field.soldier_pay_carry.get(key,(None,0.,{}))
        if old!=family:carry,debt=0.,{}
        # Require a fresh debit and keep the rounding balance for this exact
        # set of pools. Briefly defer a sub-quantum share until a subsequent
        # hit can fund a point. Credit can never exceed that hit's own loss.
        quantum=min(0. if b.actor else b.unit/unit for b in buckets)
        if not visible:quantum=max(1,ceil(quantum-1e-8))
        target=min(limit,goal+carry) if visible else min(floor(limit+1e-7),round(goal+carry))
        bound=max(.5,quantum)
        if target<=0 or target+1e-8<quantum:
            field.soldier_pay_carry[key]=(family,min(bound,goal+carry),debt)
            continue
        writes,paid,remaining=_plan(buckets,target*unit,debt)
        if not writes or paid<=0:
            field.soldier_pay_carry[key]=(family,min(bound,goal+carry),debt)
            continue
        charged=[]
        final=None
        for b,new in writes:
            if not _write(field,cmd,sg,settled,b,b.before,new):break
            charged.append((b,new))
        else:
            final=field.recover_hp(chief,hp+target,sg,ab,live,settled.get(j),transfer=True)
        if final is None or final<=hp:
            for b,new in reversed(charged):
                _write(field,cmd,sg,settled,b,new,b.before)
            continue
        _record(field,current,final,live,settled,corrected)
        if goal>ordinary_goal:
            baseline=min(floor(limit+1e-7),round(ordinary_goal+carry))
            if target>baseline:
                _extra_paid(field,buckets,charged,paid,baseline*unit if baseline>=quantum else 0.,debt)
        carry=max(-bound,min(bound,goal+carry-(final-hp)))
        field.soldier_pay_carry[key]=family,carry,remaining
        results.append(dict(leader=j,saved=final-hp,paid_hp=paid,soldiers=sum(counts.values())))
        _journal(hit_pulses,charged,j)
    return results
