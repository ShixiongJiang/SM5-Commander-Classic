"""Soldiers pay actual HP for intercepted damage, never free officer HP."""
from math import isfinite, exp, expm1
from collections import defaultdict
import balance as b

HEIGHT=500.
# Minimum and maximum horizontal reach are 0.4 and 1.0 map squares.
def radius(chief):
    t,_,z,_=b.ratings(chief.role)
    return 400.+3.*(min(100,max(0,t))+min(100,max(0,z)))

def near(a,d,chief):
    x,y,z=a
    x1,y1,z1=d
    return abs(y-y1)<=HEIGHT and (x-x1)**2+(z-z1)**2<=radius(chief)**2

def center(q):
    return q.x,q.y,q.z

def eligible(cmd,chief,q):
    # Only the officer's own men. Named subordinates have their own detail.
    if (not b.is_general(chief) or not chief.count or not q.count or chief.team!=q.team
        or chief.owner in getattr(cmd,'withdrawing',()) or q.owner in getattr(cmd,'withdrawing',())
        or chief.owner in getattr(cmd,'guard_orders',{}) or chief.owner in cmd.concealed
        or q.owner in cmd.concealed or not b.soldier_count(q)):return False
    if chief.sub:return chief.slot==q.slot
    if q.sub and b.is_general(q):return False
    if q.owner!=chief.owner and cmd.attached.get(q.owner)!=chief:return False
    if not b.is_officer(q) and not 350<=b.troop_type(q.role)<=360:return False
    return True

# Only the combined 統/智 bonus ramps up. Single-stat escorts keep
# their existing ordinary strength and all debits still require real HP.
COORDINATION_SIZE=40.
STRIKE_SIZE=9.

def exposure(cmd,chief,count):
    # Normalised personal attack, independent of the number of followers.
    # The stronger a single blow, the more bodies it takes to intercept it.
    # Apply this only to that blow, never to an entire mixed volley.
    parts=cmd.escort_parts.get(chief.slot)
    if not parts:return 0.
    exposed=officer_total=0.
    for slot,weight in parts.items():
        if isinstance(slot,tuple) or weight<=0:continue
        # A verified human strike can contribute even though P1 never
        # enters the NPC roster. Resolve its actual proxy seat (not always
        # zero) and preserve the officer object used for personal effects.
        enemy=cmd.groups.get(slot)
        if enemy is None:
            enemy=b.contact_roster(cmd.groups,cmd).get(slot)
            if enemy is None:continue
        officer_total+=weight
        if not b.is_general(enemy):continue
        # Frontage already reduced the combined officer damage. Do not
        # reduce the same strike's ability to reach the chief a second time
        # just because a weaker attacker joined. Never spend troop damage.
        crowd=cmd.outgoing_scales(enemy)[0] if enemy.owner not in cmd.withdrawing else 1.
        if crowd<=0:continue
        attack=cmd.attack(enemy)/crowd
        if attack<=1.:continue
        size=STRIKE_SIZE*((attack-1.)/b.GENERAL_ATTACK)**2
        # 天下無雙 changes only the screening of this general's own blow.
        # It grants no damage against an unescorted target and does not
        # transfer to infantry, a deputy, or another attacking formation.
        if (slot in getattr(cmd,'unrivalled',()) or
                (enemy is getattr(cmd,'player_officer',None) and cmd.player_solo)):
            from specialties import UNRIVALLED_BREAK
            size*=1.+UNRIVALLED_BREAK
        if count<4*size:exposed+=(weight/crowd)*exp(-(count/size)**3)
    return min(officer_total,exposed)/sum(parts.values()) if exposed else 0.

def contribution(cmd,chief,members):
    # Use the existing troop quality curve, capped across the whole escort.
    # A small baseline lets ordinary 60/60 officers pass on a real share too.
    t,_,z,_=b.ratings(chief.role)
    baseline=.00085*((t+z)/120.)**2
    raw=extra=0.
    count=0
    for q,n in members:
        if n<=0:continue
        count+=n
        value=n*(baseline+b.escort_weight(cmd.cover_quality(q)-1.))
        raw+=value
        if cmd.battle:extra+=value*cmd.battle.screens.get(q.slot,0.)*.01
    if raw<=0:return 0.
    hp=cmd.battle.escort_hp(chief) if cmd.battle else 1.
    strength=b.escort_cover(chief.role,raw,hp,cmd.rende.get(chief.slot,0))
    # Both disciplines help organize paid interceptions, with larger
    # returns for officers accomplished in both. No change to native HP.
    pair=max(0.,min(1.,(t-60)/40.))*max(0.,min(1.,(z-60)/40.))
    # The final points of 智 have the largest effect when 統 is high too.
    # This changes how much HP to transfer, never how much to discard.
    zprogress=max(0.,min(1.,(z-60)/40.))
    strength*=1.+(.80+1.25*zprogress**25)*pair**2
    base=min(b.ESCORT_LIMIT*hp,raw)
    teamwork=-expm1(-(count/COORDINATION_SIZE)**2)
    strength=base+(strength-base)*teamwork
    strength*=b.OFFICER_HP_MULTIPLIER*cmd.defense_readiness(chief)*(1.+extra/raw)
    gap=exposure(cmd,chief,count)
    if not gap:return strength
    # Intercept the same proportion of each eligible part. Express this
    # as an HP contribution for both the forecast and actual settlement.
    return strength*(1.-gap)/(1.+gap*strength/cmd.vitality(chief))

def fraction(cmd,chief,members):
    strength=contribution(cmd,chief,members)
    personal=cmd.vitality(chief)
    return strength/(personal+strength) if strength>0 else 0.

def allocate(amount,buckets):
    """Split by head, redistributing only shortfalls from exhausted soldiers."""
    pay=[0.]*len(buckets)
    if amount<=0 or not isfinite(amount):return pay
    live=[i for i,(n,hp) in enumerate(buckets) if n>0 and hp>0]
    heads=sum(buckets[i][0] for i in live)
    for i in sorted(live,key=lambda i:buckets[i][1]/buckets[i][0]):
        n,hp=buckets[i]
        share=max(0.,amount/heads)*n
        pay[i]=min(hp,share)
        amount-=pay[i]
        heads-=n
    return pay

def nearby(cmd,chief):
    return [(q,b.soldier_count(q)) for q in cmd.groups.values()
            if eligible(cmd,chief,q) and near(center(chief),center(q),chief)]

def projected_vitality(cmd,chief):
    """Opening snapshot with full, funded escorts. Never used to settle damage."""
    return cmd.vitality(chief)+contribution(cmd,chief,nearby(cmd,chief))
