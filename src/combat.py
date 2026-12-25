"""Local SM5 Commander combat. Standard single-player battles.
Read the game's own target relationships. Only update data for occupied combat slots.
Never reuse a cached address as an identity. No executable, instruction, or archive edits.
"""
import actor_layout as slots_tc
from battledata import *
from factions import three_way, affiliations, field_rivalry
from combat_rules import *
from rest import Recovery,CEILING
from supply_field import SupplyField
from player_combat import PlayerCombat,passive_tactics,command_snapshot
from renbu import Renbu
from battle_scale import BattleScale
from player_opportunities import Opportunities
from charge_guard import ChargeGuard
import contact_banks
from field_orders import Postures
from retreat_speed import RetreatSpeed
from balance import Command,Reserves,is_general,normalized,troop_type,RANGED,same_deputy_model
from guandu_pressure import opening_defense
from confusion import Confusion
from stratagems import Stratagems,followers
from war_ground import open_line
from strategy_traps import Traps
from fort_flames import FortFlames
from advisers import AdviserClock
from betrayal import Betrayal
from downhill import cliff_attacks
from capture_march import CaptureMarch
from withdraw_contact import WithdrawalContacts
from retreat_route import siege_gates
from retreat_speed import point as order_point
from strategy_route import can_attack,downhill_step
from vision import read_gates, FORTS_OFFSET, FORT_SIZE
from base_recovery import BaseRecovery, contested_sites, retreat_owners
from march_recovery import MarchRecovery
from wall_departure import WallDeparture
from contact_idle import ContactIdle, MAX_GAP as CONTACT_GAP
from duel_ai import LocalCombat,hero_contacts
from crowd_radius import CrowdRadius
from skills import Skills,Tactics,SPECIAL,SKILL_TYPES
from native_fire import Fire,SPECIAL_ACTION,available,active_specials
from campaign import identify,EXTRA,role_key,squad_type,ROLES
from deployment import runtime_settings
from army_morale import MoraleRecovery,LossTracker,HeadquartersMorale,HQ_LIMIT,roster_state,field_soldiers,site_sizes,defeated,event_state
from guard_orders import GuardOrders
from formation_focus import Focus, mission_owners, resolve as formation_focus
from scenario_power import power_slots,qualifies,OPENING,PEAK,NAMED_OPENINGS
from dataclasses import replace
VITAL=struct.Struct('<fff')
from orders import writebytes,log,LEGACY
import traceback,sys,json
import damage_share
import combat_horses
U=struct.Struct('<I')
H=struct.Struct('<H')
PAIR=struct.Struct('<ff')
F=struct.Struct('<f')
STAT=struct.Struct('<Iff')
def u(buf,n):return U.unpack_from(buf,n)[0]
def ptr(g,p):
    raw=g.read(p,4)
    return u(raw,0) if raw else 0
def battle(g):
    p=ptr(g,0x75d490)
    sim=ptr(g,0x75d544)
    if p<0x1000000 or sim!=p+slots_tc.SIM or ptr(g,0x75d498)!=p-slots_tc.BEFORE:return None
    if ptr(g,0x75d494)!=0x7b5898 or ptr(g,0x7b5898+0x1f0)!=1:return None
    sc=identify(g,sim+0x54fe0)
    if sc is None:return None
    g.scene=sc
    if g.read(p+0x35190,4)!=pack(slots_tc.COUNT):return None
    if g.read(sim+0x54f60,8)!=pack(sim+slots_tc.QUEUES,slots_tc.COUNT):return None
    if ptr(g,0x75d53c)!=0x7680f0:return None
    a=ptr(g,0x75d51c)
    if a<0x1000000 or ptr(g,a+8)!=a+0x90 or g.read(a+0x90+0x46e48,4)!=struct.pack('<hh',0,600):return None
    # Check that the game's two data tables are wholly on private, writable pages.
    # One region often spans both tables. Reuse that exact extent only
    # within this check. Revalidate every time we acquire the battle.
    end=0
    for loc,sz in sorted(((p,slots_tc.FIELD_RANGE),(a,slots_tc.BODY_RANGE))):
        if loc+sz<=end:continue
        r=Region()
        if (not query(g.h,loc,ct.byref(r),ct.sizeof(r)) or r.state!=0x1000 or
                r.type!=0x20000 or r.protect!=4 or not r.base or r.base>loc):return None
        end=r.base+r.length
        if loc+sz>end:return None
    return p,a+0x90+slots_tc.BODY

# The stock NPC charge is motion 420. Its duration varies with the move
# set and hit pauses. The AI can leave its charge state long before release.
# Motion 389 is the attack. A full gauge alone never establishes a charge.
MUSOU_WINDUP=420

def native_charges(p,ab,rows,groups):
    charging=set()
    for actor,row,member,ident,_ in rows:
        if member or actor!=row.actor:continue
        q=groups[row.slot]
        pos=actor*728
        if (u(ab,pos+0x58)==MUSOU_WINDUP and is_general(q) and q.observed
                and q.active&1 and q.actor==actor and q.key==row.key
                and H.unpack_from(ab,pos+0x38)[0]==actor
                and u(ab,pos+0x14c)==p+slots_tc.META+44*actor):
            charging.add(q.slot)
    return charging

def taunt_dispatch(controls,leaders,groups,scene,gates,ownership,concealed,affiliations):
    """Keep the order on the caster. Only simulated contacts use squad slots."""
    moving=set()
    attached=followers(scene)
    columns={}
    for i,row in controls.items():
        if row['kind']!='挑釁':continue
        # Attached squads and editor overflow follow their chief's approach.
        # A separate officer with an ordinary escort order remains independent.
        q=leaders.get(attached.get(i,i))
        caster=leaders.get(row['source'])
        if (not q or not caster or q.team==caster.team or not is_general(caster)
                or not caster.count or caster.owner in concealed or caster.role!=row['source_role']):
            moving.add(i)
            continue
        held={j for j,t in ownership.items() if t==q.team}
        if not can_attack(scene,gates,held,(q.x/1000,q.z/1000),
                          (caster.x/1000,caster.z/1000),(q.y-caster.y)/1000):
            moving.add(i)
            continue
        if caster.owner not in columns:
            side=affiliations.get(caster.owner,caster.team)
            columns[caster.owner]=[d for d in groups.values()
                if attached.get(d.owner,d.owner)==caster.owner and d.team==caster.team
                and affiliations.get(d.owner,d.team)==side and d.owner not in concealed
                and d.count and (not d.leader or d.hp>0)]
    targets={}
    if columns:
        for q in groups.values():
            row=controls.get(q.owner)
            if not row or row['kind']!='挑釁' or q.owner in moving:continue
            caster=leaders[row['source']]
            # Preserve a real hit on any member of this formation. Otherwise
            # prefer the chief, then a nearby reachable squad. Never issue a
            # target pointer, create a hit or extend an attacker's own reach.
            choices=[]
            for d in columns[caster.owner]:
                gap=hypot(q.x-d.x,q.z-d.z)
                if gap<=q.reach and q.team!=d.team and open_line(scene,gates,q,d):
                    choices.append((d.slot!=q.target,d.slot!=caster.slot,gap,d.slot))
            if choices:targets[q.slot]=min(choices)[-1]
    return moving,targets

def downhill_waypoint(scene,row,q,gates,ownership):
    """Check the currently executing map leg, not a distant hypothetical destination."""
    if not q.node or gates is None or not row or len(row)!=144:return None
    if u(row,88)!=q.owner or not row[120]&1 or u(row,108) not in (4,5,14):return None
    dest=order_point(row,32)
    if not dest or not all(0<v<96 for v in dest):return None
    # A capture shares the move opcode. Keep old attack orders out of a new control.
    if u(row,108)==4 and scene.cells.get(row[133])==row[129] and scene.forts.get(row[129])==dest:
        return None
    held={j for j,t in ownership.items() if t==q.team}
    if downhill_step(scene,(q.x/1000,q.z/1000),dest,gates,held,q.node):
        return row[108:112],row[32:44],row[128:136]

class Field:
    def __init__(self,g,link):
        self.g=g
        self.p,self.a=link
        self.clock=0x7680f0+32
        self.ai=self.p-slots_tc.BEFORE+0x2d00
        self.last=None
        self.combat=Combat()
        self.player_combat=PlayerCombat()
        self.renbu=Renbu()
        self.battle_scale=None
        self.manual=Opportunities(self.player_combat)
        self.decisions={}
        self.horse_travel={}
        self.contact_idle=ContactIdle()
        self.local_combat=LocalCombat()
        self.crowd_radius=CrowdRadius()
        self.march_recovery=MarchRecovery()
        self.wall_departure=WallDeparture()
        self.tempo_totals={'melee':0,'ranged':0,'braced':0,'recovered':0}
        self.confusion=Confusion()
        self.strategies=Stratagems()
        self.traps=Traps()
        self.flames=FortFlames()
        self.betrayal=Betrayal()
        self.skills=Skills()
        self.fire=Fire()
        self.protected=set()
        self.charge_guard=ChargeGuard()
        self.recovery=Recovery()
        self.adjusted={}
        self.scene=g.scene
        if self.scene.index==231:
            from fancheng_defense import CastleDefense
            self.fan_defense=CastleDefense(self.scene)
        self.adviser_clock=AdviserClock(self.scene)
        self.supply=SupplyField(self.scene)
        self.base_recovery=BaseRecovery()
        self.vital={}
        self.reserves=Reserves()
        self.soldiers=Soldiers()
        self.soldier_pay_carry={}
        self.models=[ints(g.read(0x769008+i*384+264,120)) for i in range(29)]
        # A mixed formation can lose archers independently of its infantry.
        # Member zero uses the actual squad leader model, never the template.
        self.ranged_masks=tuple(sum(1<<k for k,r in enumerate(row)
                                    if k and troop_type(r) in RANGED) for row in self.models)
        models=g.read(0x76bc88,467*72)
        self.core={i:(u(models,i*72+32),u(models,i*72+24)) for i in range(467)} if len(models)==467*72 else {}
        self.base_def={i:u(models,i*72+28) for i in self.core}
        self.leader_stats={}
        self.named_stats={}
        self.stream_context=None
        self.member_stats={}
        self.limiter=set()
        self.start=time.monotonic()
        self.seen={}
        self.changes=[0,0,0]
        self.opening_checked=False
        self.morale_recovery=MoraleRecovery()
        self.morale_losses=LossTracker(site_sizes(self.scene))
        self.hq_morale=HeadquartersMorale(self.scene)
        self.removed_spirit={}
        self.saved_spirit={}
        self.muted_power={}
        self.edited_start={}
        self.march=RetreatSpeed()
        self.capture_march=CaptureMarch()
        self.withdraw_contacts=WithdrawalContacts()
        self.guard_orders=GuardOrders()
        self.war=None
        self.postures=Postures()
        self.withdrawals={}
        self.permissions={}
        self.special_totals={'granted':0,'consumed':0}
        self.capped_hits={}
        self.concealed={}
        self.disengaged={}
        self.ranges=[min(6000,max(1000,100*ptr(g,0x769008+i*384+16))) for i in range(30)]
    def good(self):
        return (ptr(self.g,0x75d490)==self.p and ptr(self.g,0x75d51c)==self.a-slots_tc.FIRST and
                self.g.read(self.p+slots_tc.SIM+0x54fe0,92)==self.scene.raw[:92] and
                ptr(self.g,0x7b5898+0x1f0)==1)
    def write(self,kind,slot,old,new):
        if old==new:return False
        if kind in ('charge_motion','charge_contact'):
            if (self.charge_guard.pending!=(kind,slot,old,new) or len(old)!=1 or len(new)!=1
                    or (old[0]^new[0]).bit_count()!=1
                    or kind=='charge_motion' and old[0]^new[0]!=0x10
                    or kind=='charge_contact' and self.charge_guard.pending_swing is None):
                raise ValueError('unverified windup contact')
            if kind=='charge_contact' and not contact_banks.owns(
                    self.g.read,self.charge_guard.pending_swing,slot,old[0]^new[0]):
                return False
            addr=slot
        elif kind=='renbu':
            addr=self.renbu.address(self,slot,old,new)
            if addr is None:return False
        elif kind in ('combat_choice','combat_turn','combat_link'):
            addr=self.local_combat.address(self,slot,old,new,turn=kind=='combat_turn',link=kind=='combat_link')
            if addr is None:return False
        elif kind in ('idle_rethink','idle_candidate'):
            addr=self.contact_idle.address(self,slot,old,new,kind=='idle_candidate')
            if addr is None:return False
        elif kind=='march_waypoint':
            addr=self.march_recovery.address(self,slot,old,new)
            if addr is None:return False
        elif kind=='wall_region':
            addr=self.wall_departure.address(self,slot,old,new)
            if addr is None:return False
        elif kind in ('horse_call','horse_retry'):
            addr=combat_horses.address(self,slot,old,new,kind=='horse_retry')
            if addr is None:return False
        elif kind=='fort_flame':
            addr=self.flames.address(self,slot,old,new)
            if addr is None:return False
        elif kind=='base_recovery':
            addr=self.base_recovery.address(self,slot,old,new)
            if addr is None:return False
        elif kind=='army_morale':
            if (slot!=1 or len(old)!=4 or len(new)!=4 or u(old,0)>2000
                    or u(old,0)-u(new,0) not in (1,2)):raise ValueError('army morale')
            addr=self.p+312
        elif kind=='hq_morale':
            grant=self.hq_morale.writing
            if (slot not in (0,1) or len(old)!=4 or len(new)!=4 or not grant or
                    grant[:3]!=(slot,u(old,0),u(new,0)) or u(new,0)!=u(old,0)+1 or u(old,0)>HQ_LIMIT):
                raise ValueError('unconfirmed headquarters control')
            addr=self.p+(92,312)[slot]
        elif kind=='morale_loss':
            # Only a confirmed, current event may correct a native loss.
            grant=self.morale_losses.writing
            if (slot not in (0,1) or len(old)!=4 or len(new)!=4 or not grant or
                    grant[:3]!=(slot,u(old,0),u(new,0)) or max(u(old,0),u(new,0))>2000
                    or not -20*len(grant[3])<=u(new,0)-u(old,0)<=23*len(grant[3])):
                raise ValueError('unconfirmed morale loss')
            addr=self.p+(92,312)[slot]
        elif kind=='opening':
            if slot not in self.scene.roster or len(new)!=8 or len(old)!=8:raise ValueError('deployment')
            level=u(new,0)
            if level>2 or new!=pack(level,level) or old!=pack(level+1,level+1):raise ValueError('spirit')
            addr=self.p+0x308+slot*248
        elif kind=='supply_flag':
            if not 2<=slot<36 or len(old)!=1 or len(new)!=1 or old[0]^new[0]!=4:
                raise ValueError('recruitment permission')
            addr=self.p+0x2b8+248*slot+71
        elif kind=='supply_pair':
            if (not 2<=slot<60 or len(old)!=8 or new!=pack(300,300) or
                    self.supply.pending!=(kind,slot,old,new)):raise ValueError('stale reserve')
            addr=self.p+0x2b8+248*slot+132
        elif kind in ('supply_waypoint','supply_next'):
            wave=self.supply.waves.get(slot)
            if (not 1<=slot<300 or not wave or not wave.approach or
                    self.supply.pending!=(kind,slot,old,new)):
                raise ValueError('unverified reserve route')
            if kind=='supply_next':
                if len(new)!=1 or not 0<new[0]<128:raise ValueError('reserve next region')
                addr=self.ai+176*slot+169
            else:
                if (len(new)!=12 or old[4:8]!=new[4:8] or
                        not all(0<v<96000 for v in struct.unpack('<f4xf',new))):
                    raise ValueError('reserve waypoint')
                addr=self.ai+176*slot+32
        elif kind in ('supply_squad','supply_ai'):
            size={'supply_squad':81,'supply_ai':176}[kind]
            if (not 1<=slot<300 or len(old)!=size or len(new)!=size or
                    self.supply.pending!=(kind,slot,old,new)):raise ValueError('unconfirmed arrival')
            if kind=='supply_squad' and (old[80]&7!=6 or u(old,16) or u(old,20) or u(old,40)
                   or old[24:32]!=new[24:32] or old[68:72]!=new[68:72] or u(new,24)!=slot
                   or u(new,20) or not 0<u(new,40)<=u(new,36)<=30
                   or u(new,16).bit_count()!=u(new,40)
                   or new[80] not in (0,2)):raise ValueError('occupied reserve')
            addr=self.ai+176*slot if kind=='supply_ai' else self.p+0x5020+616*slot
        elif kind=='ai_special':
            if (not 2<=slot<60 or slot not in self.scene.roster or len(old)!=4 or len(new)!=4
                    or max(u(old,0),u(new,0))>2):raise ValueError('AI special permission')
            addr=self.p+0x2b8+248*slot+172
        elif kind=='spirit':
            if (not 2<=slot<80 or len(old)!=8 or len(new)!=8 or max(ints(old))>4 or
                    new!=pack(*(min(v,NEUTRAL_SPIRIT) for v in ints(old)))):raise ValueError('spirit ceiling')
            addr=self.p+0x308+slot*248
        elif kind in ('opening_cap','event_spirit'):
            if (len(new)!=8 or len(old)!=8 or max(ints(old))>4 or
                    slot not in self.scene.roster):raise ValueError('scripted spirit')
            role=self.scene.roster[slot][12]
            ceiling=SCRIPT_SPIRIT if qualifies(self.scene,slot,role,OPENING) else NEUTRAL_SPIRIT
            baseline=min(u(old,0),ceiling)
            if kind=='opening_cap':
                if (baseline!=SCRIPT_SPIRIT or new!=pack(baseline,min(u(old,4),baseline))):
                    raise ValueError('opening spirit limit')
            elif (not qualifies(self.scene,slot,role,PEAK) or u(new,0) not in (min(u(old,0),NEUTRAL_SPIRIT),baseline)
                  or not (u(new,4)==SCRIPT_SPIRIT and u(old,4)>=NEUTRAL_SPIRIT or
                          slot in self.saved_spirit and u(old,4)==SCRIPT_SPIRIT and
                          u(new,4)==self.saved_spirit[slot][-1])):
                raise ValueError('scripted spirit')
            addr=self.p+0x308+slot*248
        elif kind=='event_power':
            if (not 1<=slot<slots_tc.COUNT or len(new)!=1 or len(old)!=1 or
                    sorted((new[0],old[0])) not in ([0,1],[0,2],[0,3])):
                raise ValueError('scripted officer power')
            addr=self.a+728*slot+252
        elif kind=='run':
            if not (1<=slot<slots_tc.COUNT and len(old)==len(new)==4 and
                    self.march.valid_run(slot,old,new)):raise ValueError('retreat run')
            addr=self.a+728*slot+312
        elif kind=='stride':
            if not (1<=slot<300 and len(old)==len(new)==12 and old[4:8]==new[4:8]):
                raise ValueError('retreat step')
            x,_,z=VITAL.unpack(new)
            x0,_,z0=VITAL.unpack(old)
            if not (0<x<96000 and 0<z<96000 and (x-x0)**2+(z-z0)**2<=self.march.stride_limit(slot)):
                raise ValueError('retreat distance')
            addr=self.p+0x5020+616*slot
        elif kind=='vitality':
            if not 1<=slot<slots_tc.COUNT or len(new)!=12:raise ValueError('HP')
            addr=self.a+slot*728+256
        elif kind=='protection':
            if not 1<=slot<slots_tc.COUNT or len(new)!=1 or old[0]^new[0]!=2:raise ValueError('actor protection')
            addr=self.p+slots_tc.META+slot*44+40
        elif kind=='commander':
            if slot not in self.scene.bosses or len(new)!=1 or old[0]^new[0]!=64:raise ValueError('protection')
            addr=self.p+0x2b8+slot*248+68
        elif kind in ('power','health'):
            if not 1<=slot<slots_tc.COUNT or len(new)!=8:raise ValueError('actor')
            addr=self.a+slot*728+(304 if kind=='power' else 260)
        else:
            if not 1<=slot<300:raise ValueError('group')
            if kind=='boss' and len(new)==1 and old[0]^new[0]==8:
                addr=self.p+0x5020+616*slot+80
            elif kind=='reserve' and len(new)==4 and 0<u(new,0)<=1000000:
                addr=self.p+0x5020+616*slot+60
            elif kind=='leader' and len(new)==4 and 1<=u(new,0)<=1000:
                addr=self.p+0x5020+616*slot+56
            else:raise ValueError('field')
        if len(old)!=len(new) or self.g.read(addr,len(old))!=old:return False
        n=Z()
        return bool(writebytes(self.g.h,addr,new,len(new),ct.byref(n)) and n.value==len(new))
    def opening_spirit(self,sg,frame):
        # The difficulty draw increments the deployed baseline AND effective level
        # together. The separate 132-byte deployment row already includes the
        # scenario's 560 actions (including conditional choices and substitutions).
        # Remove this first, including random +1 rolls on a low scripted level.
        if self.opening_checked:return sg
        self.opening_checked=True
        if frame>120 or ptr(self.g,0x768108) not in (2,3,4):return sg
        fixed=sg[0x33c34:0x33c34+36*132]
        if not fixed or len(fixed)!=36*132:return sg
        for i in self.scene.roster:
            if i>=36:continue
            pos=0x2a0+248*i
            base=i*132
            if (u(sg,pos+56)!=i or u(sg,pos+64)!=1 or u(fixed,base+4)!=1 or
                    u(sg,pos+92)&0x20000000 or u(sg,pos+68)!=u(fixed,base+48)):continue
            level=u(fixed,base+128)
            if level>2:continue
            at=pos+104
            if sg[at:at+8]!=pack(level+1,level+1):continue
            if any(u(sg,pos+j) for j in (116,124,132,140,148)):continue
            if not self.good() or self.g.read(self.p+pos+56,48)!=sg[pos+56:at]:continue
            corrected=pack(level,level)
            if self.write('opening',i,sg[at:at+8],corrected):
                sg=sg[:at]+corrected+sg[at+8:]
                self.removed_spirit[i]=(u(sg,pos+68),level+1,level)
        return sg
    def scenario_power(self,sg,ab,groups,rows,restore):
        # Action 270 leaves a persistent rank on the formation. SM5 copies
        # that rank onto the commander when he enters the camera again.
        # Keep the marker for script changes, suppress only its combat copy.
        slots=power_slots(self.scene)
        heads={q.owner:q for q in groups.values() if not q.sub and is_general(q) and q.owner in slots}
        visible={q.slot:(slot,ident) for slot,q,k,ident,_ in rows if not k and slot==q.actor}
        active={}
        muted={}
        for i,q in heads.items():
            pos=0x2b8+i*248
            flags=u(sg,pos+68)
            rank=slots[i].get(flags&0x1c00)
            if (not rank or flags&0x80000 or u(sg,pos+80)>4 or
                    self.scene.aliases.get(u(sg,pos+44),u(sg,pos+44))!=q.role):continue
            if q.active&1:
                if q.slot not in visible:continue
                slot,ident=visible[q.slot]
                value=ab[728*slot+252]
                key=(slot,ident[:-1],rank)
                old=self.muted_power.get(i)
                if value not in (0,rank,4):continue
                if (value==rank and not restore) or (restore and value==0 and old==key):
                    if (not self.good() or not self.officer_ok(q) or not self.actor_ok(slot,q,ident)
                            or self.g.read(self.p+pos+32,48)!=sg[pos+32:pos+80]
                            or not self.write('event_power',slot,bytes([value]),bytes([rank if restore else 0]))):
                        continue
                    if not restore:muted[i]=key
                elif not restore and value==0 and old==key:muted[i]=key
            # All ranks still have to be muted, even when no spirit is granted.
            if not restore and rank==3 and qualifies(self.scene,i,q.role,PEAK):active[i]=rank
        self.muted_power=muted
        return active
    def limit_spirit(self,sg,groups,boosts=None,restore=False):
        # Cover scripted deployments before their first contact, plus all
        # active reinforcements, extra squads, support troops and garrisons.
        # Qualifying openings are capped at 3. The strongest temporary event
        # may raise a neutral unit, but a penalty always takes precedence.
        boosts=boosts or {}
        applied={}
        levels={}
        active={q.owner for q in groups.values()}
        heads={q.owner:q.role for q in groups.values() if not q.sub}
        for i in active | self.scene.roster.keys():
            if not 2<=i<80:continue
            saved=self.saved_spirit.get(i)
            if restore and not saved:continue
            pos=0x2b8+i*248
            old=sg[pos+80:pos+88]
            base,current=struct.unpack('<II',old)
            if max(base,current)>4:continue
            if i not in boosts and not saved and max(base,current)<=NEUTRAL_SPIRIT:continue
            flags=u(sg,pos+68)
            side=u(sg,pos+40)
            # Some scripts deploy a third force before it chooses a side.
            if (u(sg,pos+32)!=i or not flags or flags&3 or
                    (side>1 and not (side==2 and (i in self.scene.roster or u(sg,24)&4)))):continue
            if i in EXTRA and i not in active:
                from independent import live
                if i not in self.scene.extra or not live(self.scene,i,sg,pos):continue
            raw=u(sg,pos+44)
            role=self.scene.aliases.get(raw,raw)
            matched=heads.get(i,role)==role and not flags&0x80000
            # The deployment mirror records the actual chosen opening branch,
            # before difficulty rolls. Ignore additions to unrelated slots.
            opening=False
            if matched and base>NEUTRAL_SPIRIT and qualifies(self.scene,i,role,OPENING):
                row=0x33c34+i*132
                initial=u(sg,row+48)
                threshold=3 if (self.scene.index,i) in NAMED_OPENINGS else 4
                opening=(self.scene.aliases.get(initial,initial)==role and u(sg,row+128)==threshold)
            ceiling=SCRIPT_SPIRIT if opening else NEUTRAL_SPIRIT
            baseline=min(base,ceiling)
            identity=(side,raw,baseline)
            prior=min(current,ceiling)
            returning=current==SCRIPT_SPIRIT and saved is not None and saved[:3]==identity
            if returning:prior=saved[-1]
            peak=(not restore and matched and boosts.get(i)==3 and
                  qualifies(self.scene,i,role,PEAK) and prior>=NEUTRAL_SPIRIT)
            level=SCRIPT_SPIRIT if peak else prior
            new=pack(baseline,level)
            kind='event_spirit' if peak or returning else 'opening_cap' if opening else 'spirit'
            if old!=new:
                if (not self.good() or self.g.read(self.p+pos+32,48)!=sg[pos+32:pos+80]
                        or not self.write(kind,i,old,new)):continue
            if peak and prior!=SCRIPT_SPIRIT:self.saved_spirit[i]=(*identity,prior)
            elif saved:del self.saved_spirit[i]
            if level==SCRIPT_SPIRIT:
                applied[i]=SCRIPT_SPIRIT
                levels[i]=level
            elif saved:levels[i]=level
        if levels:
            for j,q in groups.items():
                if q.owner in levels:
                    groups[j]=replace(q,spirit=levels[q.owner],script_power=applied.get(q.owner,0))
        return applied
    def start_values(self,sg,frame):
        # Opening preferences only. Spirit overrides may impose a penalty,
        # never remove a stronger one supplied by the scenario.
        if frame>120 or not self.good():return sg
        d=runtime_settings(self.scene.index)
        if not any(v is not None for v in d['morale']+d['spirit']) and not d['personal']:return sg
        if self.g.read(0x7b5898+0x98,8)!=pack(0,0):return sg
        buf=bytearray(sg)
        def set_value(pos,value,label):
            old=sg[pos:pos+len(value)]
            if not self.good() or self.g.read(self.p+pos,len(old))!=old:return
            if old!=value:
                n=Z()
                if not writebytes(self.g.h,self.p+pos,value,len(value),ct.byref(n)) or n.value!=len(value):return
                buf[pos:pos+len(value)]=value
            self.edited_start[label]=u(value,0)
        for side,pos in enumerate((92,312)):
            v=d['morale'][side]
            if v is not None and u(sg,pos)<=2000:set_value(pos,pack(v),'morale'+str(side))
        for i in self.scene.roster:
            pos=0x2b8+248*i
            idx,_,side,role=struct.unpack_from('<4I',sg,pos+32)
            if idx!=i or side>1 or not u(sg,pos+68):continue
            if i in EXTRA:
                from independent import live
                if not live(self.scene,i,sg,pos):continue
            if role>=326 and not squad_type(self.scene.roster[i]):continue
            parent=self.scene.escorts.get(i)
            leader=self.scene.roster[parent][12] if parent in self.scene.roster else self.scene.aliases.get(role,role)
            value=d['personal'].get(str(leader),d['spirit'][side])
            if value is None or not 0<=value<=NEUTRAL_SPIRIT:continue
            levels=struct.unpack_from('<II',sg,pos+80)
            if max(levels)>4:continue
            if self.g.read(self.p+pos+32,48)!=sg[pos+32:pos+80]:continue
            set_value(pos+80,pack(*(min(value,n) for n in levels)),'spirit'+str(i))
        return bytes(buf)
    def retreat_orders(self,frame,leaders):
        try:
            path=HERE/'retreat.json'
            if not path.exists():return {}
            state=json.loads(path.read_text('utf8'))
            if state['token']!=self.confusion.token or not 0<=frame-state['frame']<=1440000:return {}
            return {i:q.role for i,q in leaders.items() if q.team in (0,1) and
                    getattr(self,'affiliations',{}).get(i,q.team)==state.get('teams',{}).get(str(role_key(i,q.role)),0) and
                    state['active'].get(str(role_key(i,q.role))) in self.scene.forts and role_key(i,q.role) in state['used']}
        except (KeyError,AttributeError,TypeError,ValueError,OSError):return {}
    def cover_orders(self,frame,leaders,sg):
        try:
            data=json.loads((HERE/'concealed.json').read_text('utf8'))
            if data['token']!=self.confusion.token or not 0<=frame-data['frame']<=60:return {}
            from independent import live
            valid={i:q.role for i,q in leaders.items() if i in self.scene.roster and
                    (2<=i<36 or i in self.scene.extra) and q.team in (0,1) and
                    getattr(self,'affiliations',{}).get(i,q.team)==data.get('teams',{}).get(str(i),0) and q.role in ROLES and
                    (i not in self.scene.extra or
                    self.scene.roster[i][1]==getattr(self,'affiliations',{}).get(i,q.team) and self.scene.roster[i][12]==q.role
                    and live(self.scene,i,sg,0x2b8+248*i))}
            return {i:r for i,r in valid.items() if data['active'].get(str(i))==r}
        except (OSError,ValueError,KeyError,TypeError,AttributeError):return {}
    def orders_ai(self,frame,groups,leaders,tg,cmd,restore,cliffs=None,gates=None,returning=None,
                  releases=None):
        # Only native AI records for this single-player battle. Recheck the
        # back-pointers before touching a subunit or a reused character slot.
        root=self.ai-0x2d00
        if ptr(self.g,0x75d498)!=root or not self.good():return
        if self.g.read(0x7b5898+0x98,8)!=pack(0,0):return
        def change(addr,old,new):
            if old==new or self.g.read(addr,len(old))!=old:return False
            n=Z()
            return bool(writebytes(self.g.h,addr,new,len(new),ct.byref(n)) and n.value==len(new))
        controls={} if restore else getattr(cmd,'controls',{})
        retreat={} if restore else self.retreat_orders(frame,leaders)
        for i in controls.keys()|cmd.confusion.keys():retreat.pop(i,None)
        # Bit 16 lets a withdrawing formation disengage. Bit 17 makes
        # enemies skip it entirely and belongs to concealment / passage only.
        ignored={}
        if not restore:
            # A retreat supersedes a pass-through assault order.
            ignored.update(dict.fromkeys(self.postures.passing,3))
            ignored.update(dict.fromkeys(cmd.withdrawing,1))
            ignored.update(dict.fromkeys(self.concealed,3))
            for i,row in controls.items():
                ignored.pop(i,None)
                if row['kind']=='偽報' or (row['kind']=='離間' and i not in getattr(cmd,'discord_engaged',())):
                    ignored[i]=1
                elif i in getattr(cmd,'chasing',()):
                    # Keep incoming hits enabled. Release the bit when the
                    # caster is close enough to resume native attacks.
                    ignored[i]=1
        # Native action 260, mode 2 permits one-way navigation for both
        # squad and individual actor pathfinding. It grants no concealment,
        # combat immunity or movement bonus. Preserve the script's own bits.
        requests=ignored.copy()
        # Only disengage from a diversion. Keep incoming attacks, the
        # native target pointer and pending hits entirely engine-owned.
        if returning and not restore:
            other_player=ptr(self.g,0x7b5898+0x190)
            for i in returning:
                if i!=other_player and i not in ignored:requests[i]=1
        if releases and not restore:
            other_player=ptr(self.g,0x7b5898+0x190)
            for i in releases:
                if i!=other_player and i not in ignored:requests[i]=1
        # SM5 exposes downhill permission at formation scope. Grant only
        # bit 2 while a verified reserve still has a drop on its route.
        arrivals={} if restore else self.supply.descending
        for i in arrivals:
            if i not in ignored and i!=ptr(self.g,0x7b5898+0x190):
                # A detached replacement column can need downhill permission
                # while its commander is breaking an unrelated target lock.
                requests[i]=requests.get(i,0)|4
        if cliffs and not restore:
            other_player=ptr(self.g,0x7b5898+0x190)
            for i in cliffs:
                if i!=other_player:requests[i]=requests.get(i,0)|4
        legs={}
        if not restore and gates is not None:
            other_player=ptr(self.g,0x7b5898+0x190)
            # Only steer a verified order on a directed downhill link. Do not
            # change map collision, gates, troop speed or scenario permissions.
            for i in retreat.keys()|controls.keys():
                if (i not in leaders or i==other_player or i in cmd.retreat_preparing
                        or i in arrivals or i in cmd.confusion or i in self.concealed
                        or i in controls and (controls[i]['kind'] not in ('挑釁','偽報','離間') or i not in ignored)):
                    continue
                leg=downhill_waypoint(self.scene,self.g.read(root+i*144,144),leaders[i],gates,cmd.tactics.ownership)
                if leg:
                    legs[i]=leg
                    requests[i]=requests.get(i,0)|4
        for i in self.disengaged.keys() | requests.keys():
            if not (2<=i<36 or i in self.scene.extra):continue
            a=root+i*144
            q=leaders.get(i)
            prior=self.disengaged.get(i)
            if not q or not self.officer_ok(q) or ptr(self.g,a+88)!=i:
                self.disengaged.pop(i,None)
                continue
            if prior and (q.team!=prior[2] or prior[0]!=q.role):
                self.disengaged.pop(i,None)
                prior=None
            raw=self.g.read(a+122,1)
            if not raw:continue
            flags=raw[0]
            if i in requests:
                # Release our old concealment bit on the transition itself.
                # Never take ownership of protection already set by the story.
                base=flags & ~(prior[1] if prior else 0)
                owned=requests[i] & ~base
                desired=base | requests[i]
                correcting=returning and i in returning and i not in ignored
                releasing=releases and i in releases and i not in ignored
                if correcting or releasing or (owned&4 and not flags&4):
                    row=self.g.read(a,144)
                    if (len(row)!=144 or u(row,88)!=i or not row[120]&1
                            or self.g.read(self.ai+176*q.slot+120,8)!=pack(q.slot,a)):continue
                    if releasing and (u(row,108),u(row,96))!=releases[i]:continue
                    if correcting:
                        site,node=returning[i]
                        if (u(row,108)!=4 or (row[129],row[133])!=(site,node)
                                or order_point(row,32)!=self.scene.forts[site]):continue
                    if i in arrivals and i not in ignored:
                        j=arrivals[i]
                        wave=self.supply.waves.get(j)
                        group=self.g.read(self.p+0x5020+616*j,81)
                        if (not wave or wave.owner!=i or not group or u(group,24)!=j or
                            u(group,68)!=i or group[80]&5 or not u(group,40) or
                            u(group,44)!=wave.kind or u(group,48)!=wave.model or
                            self.g.read(self.ai+176*j+120,8)!=pack(j,a)):continue
                    elif i in legs:
                        if (row[108:112],row[32:44],row[128:136])!=legs[i]:continue
                    elif owned&4 and not correcting and (u(row,108)!=4 or (row[129],row[133])!=cliffs[i]):continue
                if flags==desired or change(a+122,raw,bytes([desired])):
                    self.disengaged[i]=(q.role,owned,q.team)
            elif prior and (not flags&prior[1] or change(a+122,raw,bytes([flags&~prior[1]]))):
                self.disengaged.pop(i,None)
        self.withdrawals=retreat
        castle=getattr(self,'fan_defense',None)
        if castle and not restore:
            castle.walking(self,frame,groups,leaders,tg,
                           cmd.confusion.keys()|cmd.retreat_preparing.keys()|controls.keys(),change)
        previous=self.march.held_walks
        self.march.held_walks={}
        if restore or not (cmd.confusion or ignored or controls):return
        def delay_for(q):
            if q.owner in self.concealed:return 9
            until=cmd.retreat_preparing.get(q.owner,frame)
            effect=cmd.confusion.get(q.owner)
            if effect:until=max(until,effect.end)
            return min(9,until-frame)
        def delay(addr,frames):
            old=self.g.read(addr,4)
            if old and u(old,0)<frames:change(addr,old,pack(frames))
        for q in groups.values():
            held=cmd.locked(q) or q.owner in cmd.retreat_preparing
            forced=controls.get(q.owner)
            if not held and not forced and q.owner not in ignored and q.slot not in getattr(cmd,'discord_targets',{}):continue
            if not (2<=q.owner<36 or q.owner in self.scene.extra or 60<=q.owner<80 or q.aux_guard):continue
            i=q.owner
            r=root+144*i
            a=self.ai+q.slot*176
            body=tg[q.slot*176:(q.slot+1)*176]
            if (body[120:128]!=pack(q.slot,r) or not body[152]&1 or
                    self.g.read(a+120,8)!=body[120:128] or ptr(self.g,r+88)!=i or
                    ptr(self.g,self.p+0x5020+q.slot*616+68)!=i):continue
            if forced and not held:
                # Stop walking only. A rooted archer must retain its AI attack
                # clock, pending shot, selected target and ordinary defenses.
                if forced['kind']=='止步':
                    if body[152]&8:change(a+152,body[152:153],bytes([body[152]&~8]))
                    continue
                # SM5 dereferences +136 while the target bit at +152 is set.
                # Keep that pair engine-owned. The simulated target is already
                # redirected, and strategy_orders.drive issues the native order.
                if (forced['kind']=='挑釁' and i not in ignored and q.target>=0 and
                        u(body,136)==self.ai+176*q.target):continue
            # +164 is the pending distant attack, separate from its AI target.
            if 1<=body[164]<=4:change(a+164,body[164:165],b'\0')
            # Resume only a walk this preparation actually paused. A changed
            # route, attack target or slot must get fresh navigation from SM5.
            walk=None
            if ((i in cmd.retreat_preparing or q.slot in previous) and i in cmd.withdrawing
                    and q.target<0 and u(body,128)==999 and not body[154]&3):
                x,_,z=struct.unpack_from('<fff',body,32)
                if 0<x<96000 and 0<z<96000:
                    identity=(q.team,q.owner,q.sub,q.role,q.kind)
                    walk=(identity,body[32:44],body[120:152],body[152]&~8)
                    if previous.get(q.slot)==walk and not body[152]&8:
                        if i in cmd.retreat_preparing:self.march.held_walks[q.slot]=walk
                        elif (not held and self.g.read(a+32,12)==body[32:44]
                              and self.g.read(a+120,36)==body[120:156]
                              and change(a+152,body[152:153],bytes([body[152]|8]))):
                            if not q.active and q.actor==slots_tc.EMPTY:
                                self.march.points[q.slot]=(identity,frame,(q.x,q.z))
            if not held:continue
            # Short self-expiring delays leave the native withdrawal destination
            # intact. Stop refreshing at the exact departure frame.
            # Clear the walk request without editing position, paths or HP.
            frames=delay_for(q)
            if frames<=0:continue
            if not q.sub and i<60:delay(r+124,frames)
            delay(a+156,frames)
            if body[152]&8 and change(a+152,body[152:153],bytes([body[152]&~8])):
                if walk and i in cmd.retreat_preparing:self.march.held_walks[q.slot]=walk
        if not (cmd.confusion or self.concealed or cmd.retreat_preparing):return
        # The actor scheduler uses its own input buffer and countdown. Iterate
        # all rendered soldiers even when an actor has no usable stat record.
        actors=self.g.read(root+slots_tc.AI,slots_tc.COUNT*144)
        if not actors or len(actors)!=slots_tc.COUNT*144:return
        for slot in range(1,slots_tc.COUNT):
            off=slot*144
            flags=u(actors,off+128)
            if not flags&1 or flags&(1<<27) or u(actors,off+56)!=slot:continue
            ref=u(actors,off+60)-self.ai
            if ref<0 or ref%176:continue
            q=groups.get(ref//176)
            if not q or not q.active or not (cmd.locked(q) or q.owner in cmd.retreat_preparing):continue
            a=root+slots_tc.AI+off
            who=self.g.read(self.p+slots_tc.META+slot*44+12,16)
            if (not who or u(who,0)!=slot or u(who,8)!=q.slot or u(who,12)>=q.full or
                    not q.active&(1<<u(who,12)) or self.g.read(a+56,8)!=actors[off+56:off+64]):continue
            frames=delay_for(q)
            if frames>0:
                delay(a+116,frames)
                change(a+32,actors[off+32:off+40],bytes(8))
    def cadence_ai(self,frame,groups,cmd,rows,corrected,ab=None,gates=None):
        # The 12/24-frame decision clock is independent of animation length.
        # Spend fractional EXTRA frames only while an attack target is in reach.
        prior,self.decisions=self.decisions,{}
        travel,self.horse_travel=self.horse_travel,{}
        root=self.ai-0x2d00
        if not self.good() or ptr(self.g,0x75d498)!=root:return
        standard_player=self.g.read(0x7b5898+0x98,8)==pack(0,0)
        special_contacts=bool(getattr(cmd,'discord_targets',None) or getattr(self.contact_idle,'discord_locks',None)
                              or getattr(cmd,'wall_defenders',None))
        if (not standard_player and not special_contacts
                and getattr(self,'target_priority',None) is None
                and getattr(self,'combat_observer',None) is None):return
        # Damage and orders can take a frame or two to resolve in crowds.
        # Timestamp the actual NPC snapshot, retaining the same-frame
        # identity, motion, action and target rechecks before any change.
        decision_frame=ptr(self.g,self.clock) if self.war and ab is not None and gates is not None else None
        actors=self.g.read(root+slots_tc.AI,slots_tc.COUNT*144)
        if not actors or len(actors)!=slots_tc.COUNT*144:return
        if not standard_player:
            # A replacement officer remains outside the native actor pool.
            # Officers can switch between NPCs in every player mode. Only
            # the NPC targeting mode offers P1 as a replacement candidate.
            if decision_frame is not None and 0<=decision_frame-frame<=CONTACT_GAP:
                self.contact_idle.step(self,decision_frame,groups,cmd,rows,actors,ab,gates,player_only=True)
                self.local_combat.step(self,decision_frame,groups,cmd,rows,actors,ab,gates)
            return
        links=self.combat.front[1]
        for slot,row,k,ident,_ in rows:
            q=groups[row.slot]
            if self.war and not k:
                event=combat_horses.update(self,actors,groups,slot,q,ident,frame,cmd,travel,ab)
                if event:self.tempo_totals[event]=self.tempo_totals.get(event,0)+1
            if q.owner in cmd.withdrawing or cmd.locked(q):continue
            role=ident[2]
            general=not k and is_general(q) and q.actor==slot
            if general:
                if q.slot in self.skills.shield or q.observed is None:continue
                boost=0.
            else:
                if q.slot not in links:continue
                boost=cmd.cadence(q,role)-1.
                if boost==0:continue
            off=slot*144
            flags=u(actors,off+128)
            delay=u(actors,off+116)
            ref=actors[off+56:off+64]
            if (not flags&1 or flags&(1<<27) or not 1<=delay<=24 or
                ref!=pack(slot,self.ai+q.slot*176)):continue
            key=(ident,q.target)
            old=prior.get(slot)
            self.decisions[slot]=(key,frame,delay,0.)
            if not old or old[0]!=key or not 0<frame-old[1]<=8:continue
            elapsed=frame-old[1]
            # A close enemy slows the archer decision clock. Return only
            # time the engine actually spent. Never extend a stationary
            # clock, a newly reset action, or the 24-frame native maximum.
            if boost<0:
                spent=min(elapsed,old[2]-delay)
                if spent<=0:continue
                credit=min(0.,old[3])+spent*boost
            else:credit=min(2.,max(0.,old[3])+elapsed*boost)
            if general:
                # A braced officer can reconsider their action on the next
                # frame. Leave long scripted delays and animations to SM5.
                if q.slot not in self.combat.braced or q.slot not in corrected:continue
                if not 1<delay<=12:continue
                new=1
                event='recovered'
            else:
                if boost<0:new=min(24,delay+int(-credit+1e-9))
                else:new=max(1,delay-int(credit+1e-9))
                event='ranged' if troop_type(role) in RANGED else 'melee'
            self.decisions[slot]=(key,frame,delay,credit)
            if new==delay:continue
            addr=root+slots_tc.AI+off
            if (not self.actor_ok(slot,q,ident) or self.g.read(addr+56,8)!=ref or
                ptr(self.g,addr+128)!=flags or ptr(self.g,addr+116)!=delay):continue
            written=Z()
            if writebytes(self.g.h,addr+116,pack(new),4,ct.byref(written)) and written.value==4:
                self.tempo_totals[event]+=1
                carry=credit-delay+new
                self.decisions[slot]=(key,frame,new,min(0.,carry) if boost<0 else max(0.,carry))
        if decision_frame is not None and 0<=decision_frame-frame<=CONTACT_GAP:
            self.contact_idle.step(self,decision_frame,groups,cmd,rows,actors,ab,gates)
            self.local_combat.step(self,decision_frame,groups,cmd,rows,actors,ab,gates)
    def collect(self,sg,tg,*,march=False,only=None,ranged=None,neutral=None):
        groups={}
        for j in (range(1,300) if only is None else only):
            a=0x5020+616*j
            x,y,z=struct.unpack_from('<fff',sg,a)
            live,vis,num,sub,ang,full,count,kind,role,actor,hp,troops,maxhp,owner=struct.unpack_from('<14I',sg,a+16)
            if (num!=j or not live or not 0<count<=full<=30 or owner<2 or owner>=80 or
                not (0<x<96000 and 0<z<96000 and -20000<y<40000) or kind>=29 or sg[a+80]&(5 if march else 7)):continue
            r=0x2b8+248*owner
            team=u(sg,r+40)
            if team==2 and u(sg,24)&4:team=1
            spirit=u(sg,r+84)
            if (team>1 and not (team==2 and neutral is not None)) or spirit>4 or u(sg,r+32)!=owner or u(sg,r+68)&(5 if march else 7):continue
            b=176*j
            if u(tg,b+120)!=j:continue
            dest=u(tg,b+136)-self.ai
            target=dest//176 if 0<=dest<52800 and not dest%176 and u(tg,b+152)&1 else -1
            if not sub and (owner<36 or owner in self.scene.extra) and H.unpack_from(sg,r+188)[0]!=j:continue
            if role>=467:continue
            role=self.scene.aliases.get(role,role)
            if ranged is not None and owner<60 and team<2:
                members=live & self.ranged_masks[kind] & ((1<<full)-1)
                if live&1 and troop_type(role) in RANGED:members|=1
                if members:ranged[j]=members.bit_count()
            node=u(sg,a+72)
            # Native detached infantry defending a fort can occupy a recycled
            # support slot. They are raid victims only, never new commanders.
            aux_guard=(36<=owner<60 and owner not in self.scene.roster and not sub
                       and 345<=role<=360 and 0<kind<=20 and live&1 and 0<hp<=1000
                       and u(sg,r+44)==380 and u(sg,r+48)==role
                       and u(sg,r+68)&0x20007==0x20000 and H.unpack_from(sg,r+188)[0]==j)
            # Include a neutral yellow army in its own roster totals, never
            # in the active combat or AI simulation until the story enables it.
            bucket=neutral if team==2 else groups
            bucket[j]=Group(j,owner,team,role,sub,min(spirit,NEUTRAL_SPIRIT),x,y,z,count,full,target,
                            self.ranges[kind],bool(live&1),hp,actor,vis,kind,troops,maxhp,
                            yaw=F.unpack_from(sg,a+32)[0],node=node if 0<node<128 else 0,aux_guard=aux_guard)
        return groups
    def leader_model(self,q,model):
        # The squad stores e.g. 345 while the rendered deputy may wear
        # 375, 405 or 435. Never relax model identity for named officers.
        return model==self.scene.models.get(q.role,q.role) or same_deputy_model(q.role,model)
    def leader_record(self,q):
        prior=self.leader_stats.get((q.team,q.owner,q.slot,q.sub))
        if is_general(q) and (not prior or prior[0]!=q.role):
            prior=self.named_stats.get(q.role,prior)
        return prior
    def actor_rows(self,sg,ab,groups):
        for slot in range(1,slots_tc.COUNT):
            off=slots_tc.META+44*slot
            index,side,j,k,role,grade=struct.unpack_from('<6I',sg,off+12)
            q=groups.get(j)
            if index!=slot or not q or q.team!=side and not(side==2 and q.team==1) or k>=q.full or not q.active&(1<<k) or sg[off+40]&1:continue
            pos=728*slot
            if u(ab,pos)!=0x71f8a4:continue
            if not k and (q.owner<36 or q.owner in self.scene.extra) and (not self.leader_model(q,role) or q.actor!=slot or not q.leader):continue
            maxhp,hp=PAIR.unpack_from(ab,pos+256)
            attack,defense=PAIR.unpack_from(ab,pos+304)
            if not(0<hp<=maxhp<=20000 and 1.<=attack and 1.<=defense):continue
            if attack>2000 or defense>2000:
                # Accept unusually high values only when the exact float32
                # field was written for this actor, including a camera reload.
                prior=(self.leader_record(q) if not k and is_officer(q) else
                       self.member_stats.get(self.member_key(q,k,role)))
                if (not prior or attack>2000 and prior[-1][1]!=attack
                        or defense>2000 and prior[-1][2]!=defense):continue
            ident=(j,k,role,q.owner,q.role,side,ab[pos+4:pos+8],maxhp)
            yield slot,q,k,ident,ab[pos+304:pos+312]
    def actor_ok(self,slot,q,ident):
        j,k,role,owner,unit,side,model,mx=ident
        return (self.g.read(self.p+slots_tc.META+44*slot+12,20)==pack(slot,side,j,k,role)
            and self.g.read(self.a+728*slot,8)==pack(0x71f8a4)+model
            and self.g.read(self.a+728*slot+256,4)==F.pack(mx)
            and ptr(self.g,self.p+0x5020+616*j+20)&(1<<k)
            and not ptr(self.g,self.p+slots_tc.META+44*slot+40)&1)
    def officer_ok(self,q):
        addr=self.p+0x5020+616*q.slot
        return (self.g.read(addr+24,8)==pack(q.slot,q.sub) and ptr(self.g,addr+48)==self.scene.models.get(q.role,q.role)
            and ptr(self.g,addr+68)==q.owner and ptr(self.g,addr+16)&1
            and not ptr(self.g,addr+80)&7 and not ptr(self.g,self.p+0x2b8+248*q.owner+68)&3
            and ((q.sub and is_officer(q)) or self.g.read(self.p+0x2b8+248*q.owner+188,2)==H.pack(q.slot)))
    def recover_hp(self,q,target,sg,ab,live,settled=None,*,transfer=False):
        # Recovery can add missing HP or reject a native increase above the
        # allowance. Never write a lethal value or touch a stale/dying actor.
        if not (0<target<=CEILING and self.good() and self.officer_ok(q)):return
        gp=self.p+0x5020+616*q.slot
        if q.active&1:
            if q.slot not in live:return
            slot,ident=live[q.slot]
            pos=slot*728+256
            mx,hp,bar=VITAL.unpack_from(ab,pos)
            prior=ab[pos+4:pos+12] if settled is None else settled
            if settled is not None:hp,bar=PAIR.unpack(prior)
            if not (mx==ident[-1] and 1.<=hp<=mx and 0<=bar<=mx*1.1):return
            if (q.actor!=slot or ptr(self.g,gp+52)!=slot or not self.actor_ok(slot,q,ident)):return
            new=max(1.,F.unpack(F.pack(mx*target/1000.))[0])
            if not 1.<=new<=mx or (not transfer and new>hp and target>self.recovery.heal_cap(q)):return
            if hp==new:return 1000.*hp/mx
            if self.write('health',slot,prior,PAIR.pack(new,new)):
                self.changes[1]+=1
                return new*1000./mx
        elif q.actor==slots_tc.EMPTY and 0<q.hp<=CEILING:
            if not transfer and target>q.hp and target>self.recovery.heal_cap(q):return
            expected=sg[gp-self.p+16:gp-self.p+72]
            if settled is not None:expected=expected[:40]+settled+expected[44:]
            if self.g.read(gp+16,56)!=expected:return
            if self.write('leader',q.slot,expected[40:44],U.pack(int(target))):
                self.changes[2]+=1
                return int(target)
    def share_damage(self,cmd,sg,ab,live,settled,corrected):
        """Move only damage from a verified, completed hit. Never heal on credit."""
        done=[]
        moved={}
        def record(q,value):
            if q.active&1:
                mx=live[q.slot][1][-1]
                hp=mx*value/1000.
                settled[q.slot]=PAIR.pack(hp,hp)
                corrected[q.slot]=replace(q,observed=value)
            else:
                settled[q.slot]=U.pack(int(value))
                corrected[q.slot]=replace(q,hp=int(value))
            self.combat.applied(q,value)
            if self.war:self.postures.settled_health(q,value)
        def write(q,value):
            result=self.recover_hp(q,value,sg,ab,live,settled.get(q.slot),transfer=True)
            if result is not None:record(q,result)
            return result
        def ready(q,expected):
            if q.key not in self.combat.previous or not self.officer_ok(q):return False
            actual=corrected.get(q.slot,q)
            hp=actual.observed if q.active&1 else actual.hp
            if hp is None or abs(hp-expected)>.001:return False
            if q.active&1:
                if q.slot not in live:return False
                slot,ident=live[q.slot]
                pos=slot*728+260
                old=settled.get(q.slot,ab[pos:pos+8])
                return self.actor_ok(slot,q,ident) and self.g.read(self.a+pos,8)==old
            gp=self.p+0x5020+616*q.slot
            return q.actor==slots_tc.EMPTY and self.g.read(gp+56,4)==U.pack(int(hp))
        for t in self.combat.transfers:
            chief,guard=cmd.groups[t.leader],cmd.groups[t.guard]
            before=t.leader_hp+moved.get(t.leader,0.)
            available=t.guard_hp+moved.get(t.guard,0.)
            if not ready(chief,before) or not ready(guard,available):continue
            paid=write(guard,available-t.cost)
            if paid is None:continue
            final=write(chief,before+t.saved)
            if final is None:
                # Restore only the verified debit. Never overwrite a new hit.
                write(guard,available)
                continue
            moved[t.leader]=final-t.leader_hp
            moved[t.guard]=paid-t.guard_hp
            done.append((chief.slot,guard.slot,round(final-before,4),
                         round(available-paid,4),t.mitigation))
        return done
    def unscaled(self,q,mx,current):
        # SM5 can move a leader to another actor slot or reuse the same slot
        # after reinforcement. Compare each field with our exact last write.
        # A newly initialized field is already native. Only undo a carried
        # value, and translate its base if the new model has different stats.
        prior=self.leader_record(q)
        if not prior:return mx,current
        role,raw,modified=prior
        native=[mx,*PAIR.unpack(current)]
        if role!=q.role:
            # Named aliases, including custom officers, keep their command
            # identity here. Base stat records are keyed by native model.
            source=self.scene.models.get(role,role)
            target=self.scene.models.get(q.role,q.role)
            if source not in self.core or target not in self.core:return mx,current
        for i,value in enumerate(native):
            if value!=modified[i] or raw[i]==modified[i]:continue
            if role==q.role:native[i]=raw[i]
            else:
                before=(*self.core[source],self.base_def[source])[i]
                after=(*self.core[target],self.base_def[target])[i]
                if before and after:native[i]=raw[i]*after/before
        return native[0],PAIR.pack(*native[1:])
    def remember_officer(self,q,raw,actual):
        record=(q.role,raw,actual)
        self.leader_stats[q.team,q.owner,q.slot,q.sub]=record
        if is_general(q):self.named_stats[q.role]=record
    def combat_base(self,q,model,mods,officer):
        # Logical stats and the physical slot's unscaled values serve different
        # purposes. Keep the latter intact for camera changes and restoration.
        profile=self.battle_scale.base(q.role if officer else model,officer) if self.battle_scale else None
        if profile is None and officer and model in self.core:
            mods=normalized(mods,*self.core[model])
        return mods,profile
    def stream_health(self,slot,q,ident,current,life,mods,profile):
        # The group HP mirror truncates fractions. Scale the live and trailing
        # bars independently, never copy a previous actor's HP into a new one.
        mx=ident[-1]
        base,original=self.unscaled(q,mx,current)
        maximum=F.unpack(F.pack((profile.hp if profile else base)*mods.durability))[0]
        if maximum==mx or not 1<=maximum<=20000:return
        for attempt in range(2):
            if not life or len(life)!=12:return
            old,hp,bar=VITAL.unpack(life)
            if not (old==mx and 0<hp<=mx and 0<=bar<=mx*1.1):return
            if (not self.good() or not self.officer_ok(q)
                    or ptr(self.g,self.p+0x5020+616*q.slot+52)!=slot
                    or not self.actor_ok(slot,q,ident)):return
            scaled=hp*maximum/mx
            trail=bar*maximum/mx
            if scaled<1.:scaled,trail=1.,max(1.,trail)
            after=VITAL.pack(maximum,scaled,trail)
            if self.write('vitality',slot,life,after):
                self.vital[slot]=(ident[:-1],base,maximum)
                self.remember_officer(q,(base,*PAIR.unpack(original)),(maximum,*PAIR.unpack(current)))
                return after
            # An intervening hit or HUD tick invalidates the compare. Only
            # retry a changed live pair with the very same actor and maximum.
            if attempt:return
            fresh=self.g.read(self.a+728*slot+256,12)
            if fresh==life:return
            life=fresh
    def prepare_officers(self,sg,ab,rows,groups,cmd):
        # Apply durability before movement, skill pulses, combat and power.
        # Use the same resolved stats for named and anonymous deputies.
        for i,(slot,row,k,ident,power) in enumerate(rows):
            if k:continue
            q=groups[row.slot]
            if q.actor!=slot or q.observed is None or not is_officer(q):continue
            mods=cmd.actor(q,0,self.scene.aliases.get(ident[2],ident[2]))
            mods,profile=self.combat_base(q,ident[2],mods,True)
            pos=728*slot+256
            after=self.stream_health(slot,q,ident,power,ab[pos:pos+12],mods,profile)
            if not after:continue
            if isinstance(ab,bytes):ab=bytearray(ab)
            ab[pos:pos+12]=after
            mx,hp,_=VITAL.unpack(after)
            groups[q.slot]=q=replace(q,observed=1000.*hp/mx)
            rows[i]=(slot,q,k,(*ident[:-1],mx),power)
        # Contact keys include slices of the actor snapshot and must remain
        # immutable even on the first frame a leader is rescaled.
        return bytes(ab)
    def refresh_streamed_officers(self):
        # Reuse the final command snapshot. Do not roll abilities, pay damage
        # or run AI a second time just because the renderer loaded a model.
        if not self.stream_context or not self.last:return
        cmd,morale=self.stream_context
        now=ptr(self.g,self.clock)
        if not 0<now-self.last<=30:return
        table=self.g.read(self.p+slots_tc.META,44*slots_tc.COUNT)
        if not table or len(table)!=44*slots_tc.COUNT:return
        # SM5 can reinitialize a body without changing its slot or header.
        ab=self.g.read(self.a,728*slots_tc.COUNT)
        if not ab or len(ab)!=728*slots_tc.COUNT:return
        changed=set()
        for slot in range(1,slots_tc.COUNT):
            pos=44*slot
            if u(table,pos+12)!=slot or u(table,pos+24) or table[pos+40]&1:continue
            j=u(table,pos+20)
            q=cmd.groups.get(j)
            if not q or not q.count or not is_officer(q) or j not in cmd.stats:continue
            prior=self.leader_record(q)
            if prior and prior[0]==q.role:
                body=slot*728
                if (F.unpack_from(ab,body+256)[0],*PAIR.unpack_from(ab,body+304))==prior[2]:continue
            changed.add(j)
        if not changed or not self.good():return
        sg=self.g.read(self.p,slots_tc.FIELD_RANGE)
        tg=self.g.read(self.ai,52800)
        if not sg or not tg:return
        groups=self.collect(sg,tg,only=changed)
        for slot,q,k,ident,current in self.actor_rows(sg,ab,groups):
            if k or q.actor!=slot or not is_officer(q):continue
            prior=cmd.groups[q.slot]
            if (prior.team,prior.key,prior.sub)!=(q.team,q.key,q.sub):continue
            mods=cmd.actor(prior,0,self.scene.aliases.get(ident[2],ident[2]))
            mods,profile=self.combat_base(q,ident[2],mods,True)
            pos=728*slot+256
            base,original=self.unscaled(q,ident[-1],current)
            after=self.stream_health(slot,q,ident,current,ab[pos:pos+12],mods,profile)
            maximum=F.unpack(F.pack((profile.hp if profile else base)*mods.durability))[0]
            if not after and maximum!=ident[-1]:continue
            ident=(*ident[:-1],maximum)
            power=profile[1:] if profile else PAIR.unpack(original)
            updated=PAIR.pack(*actor_power(cmd,prior,mods,q.role,True,power,morale))
            if q.target!=prior.target and PAIR.unpack(updated)[0]<=1.:continue
            if (not self.good() or not self.officer_ok(q) or not self.actor_ok(slot,q,ident)
                    or ptr(self.g,self.p+0x5020+616*q.slot+52)!=slot):continue
            life=self.g.read(self.a+pos,8)
            if not life or len(life)!=8:continue
            mx,hp=PAIR.unpack(life)
            if mx!=maximum or not 0<hp<=mx:continue
            if updated!=current:
                if not self.write('power',slot,current,updated):continue
                self.adjusted[slot]=(ident,original,updated)
                self.changes[0]+=1
            self.remember_officer(q,(base,*PAIR.unpack(original)),(maximum,*PAIR.unpack(updated)))
    def member_key(self,q,k,role):
        # SM5 can promote an entire named squad to another owner, or stream
        # a soldier back into a new actor slot. Model and member number
        # stay stable. Generic units may repeat, so scope those to the squad.
        if is_general(q):return ('named',q.role,k,role)
        return (q.team,q.owner,q.slot,q.role,k,role)
    def combat_seat(self):
        """Validate P1's proxy before opening any other officer's skill."""
        binding=self.g.read(0x7b5898+0x98,8)
        if binding==pack(0,0):return (0,0)
        observer=getattr(self,'combat_observer',None)
        if not observer or not binding or len(binding)!=8:return
        pair=u(binding,0),u(binding,4)
        if observer.valid(pair):return pair
    def native_fire(self,frame,sg,ab,groups,cmd,rows):
        root=self.ai-0x2d00
        seat=self.combat_seat()
        if (ptr(self.g,0x75d498)!=root or ptr(self.g,0x7680f0)&2
                or seat is None):return sg,ab
        def press(addr,ai,slot,rec,body):
            # Revalidate identity, loadout, idle command and scene immediately
            # before requesting the stock NPC preparation sequence.
            if (not self.good() or ptr(self.g,0x75d498)!=root
                    or not 1<=slot<slots_tc.COUNT or addr!=root+slots_tc.AI+144*slot
                    or u(sg,rec+20)==seat[1] or self.g.read(0x7b5898+0x98,8)!=pack(*seat)
                    or self.g.read(self.p+rec+12,24)!=sg[rec+12:rec+36]
                    or self.g.read(self.a+body+0x14c,16)!=ab[body+0x14c:body+0x15c]
                    or self.g.read(self.a+body+0xe0,4)!=pack(0)
                    or self.g.read(self.a+body+0xe8,4)!=ab[body+0xe8:body+0xec]):return False
            check=self.g.read(addr,144)
            if (not check or len(check)!=144 or check[56:72]!=ai[56:72] or check[104:108]!=ai[104:108]
                    or not available(check,ptr(self.g,root+0x30c24))):return False
            n=Z()
            return bool(writebytes(self.g.h,addr+64,pack(SPECIAL_ACTION),4,ct.byref(n)) and n.value==4)
        self.fire.update(self,frame,sg,ab,groups,cmd,rows,press)
        cmd.native_pillars=self.fire.pillars.copy()
        bases=self.fire.bases
        for site,q,slot,ident,value,officer,paid in bases.changes(self,ab,groups,rows,cmd.tactics):
            if not self.good():break
            if slot is None:
                off=0x5020+616*q.slot
                if self.g.read(self.p+off+16,56)!=sg[off+16:off+72]:continue
                if not self.write('reserve',q.slot,U.pack(q.reserve),U.pack(value)):continue
                if isinstance(sg,bytes):sg=bytearray(sg)
                U.pack_into(sg,off+60,value)
                groups[q.slot]=replace(q,reserve=value)
            else:
                # An exact base tick takes precedence over a nearby flame.
                # Never settle the same HP difference twice.
                cmd.native_pillars.pop(slot,None)
                pos=728*slot+260
                if not self.actor_ok(slot,q,ident) or officer and not self.officer_ok(q):continue
                pair=PAIR.pack(value,value)
                if not self.write('health',slot,bytes(ab[pos:pos+8]),pair):continue
                if paid:cmd.tactics.reaction(q,'nerves',True)
                if isinstance(ab,bytes):ab=bytearray(ab)
                ab[pos:pos+8]=pair
                if officer:groups[q.slot]=replace(q,observed=1000.*PAIR.unpack(pair)[0]/ident[-1])
            bases.active[site].corrections+=1
        for site,row in bases.report.items():row['corrections']=bases.active[site].corrections
        return sg,ab

    def ai_specials(self,sg,leaders,cmd,frame,restore):
        # The stock AI tests the formation's permission before choosing its
        # own action. Keep it spent until the same roll as Commander's skill.
        # Never write the player's gauge, scenario events, or skill effects.
        seat=self.combat_seat()
        if ptr(self.g,0x7680f0)&2 or seat is None:return
        for i,q in leaders.items():
            if i==seat[0] or q.slot==seat[1]:continue
            entry=self.scene.roster.get(i)
            if not entry or not 2<=i<60 or not is_general(q) or q.sub or entry[1]!=q.team:continue
            key=self.scene.models.get(q.role,q.role)
            if not 0<=key<326:continue
            o=0x2b8+248*i
            if entry[12]!=q.role:
                # A named subordinate promoted into a vacated slot has a
                # new owner but must still be in this army's actual roster.
                if (not u(sg,o+68)&0x10 or not any(row[1]==q.team and key in row[14::2]
                        for row in self.scene.rows) or
                        any(other.role==q.role and j!=i for j,other in leaders.items())):continue
            if (u(sg,o+32)!=i or sg[o+40:o+56]!=pack(q.team,key,key,0)
                    or u(sg,o+68)&3 or not u(sg,o+68)
                    or sg[o+208:o+216]!=pack(self.p+o+188,10) or not 1<=u(sg,o+216)<=10
                    or H.unpack_from(sg,o+188)[0]!=q.slot):continue
            value=u(sg,o+172)
            if value>2:continue
            identity=(i,q.team,q.role,key,q.slot)
            state=self.permissions.get(identity)
            if state is None:
                if restore or value==2:continue
                state=dict(original=value,last=None,spent=False,open=False)
            elif state['open'] and value!=1:
                if value==2:
                    self.special_totals['consumed']+=1
                    state['spent']=True
                state['open']=False
            cast=self.skills.casts.get((q.team,q.role))
            row=self.skills.report.get(q.slot)
            # A custom officer gets a donor with the same native special.
            # Recheck both identities and the registered family before a cast.
            matched=(key==q.role or (41<=key and self.scene.aliases.get(key)==q.role
                and row and row.get('skill') and row['skill']==SKILL_TYPES.get(key)==SKILL_TYPES.get(q.role)
                ==getattr(self.scene,'custom',{}).get(q.role,{}).get('skill')))
            eligible=bool(not restore and row and row['owner']==i and row.get('skill')!='火計' and cast and cast.engaged
                and cast.phase==SPECIAL and frame<cast.end and cast.special>0 and not cast.remote
                and q.observed is not None and q.active&1 and 1<=q.actor<slots_tc.COUNT
                and not cmd.locked(q) and i not in cmd.withdrawing and matched)
            if restore:
                if state['last']!=value:continue
                target=2 if state['spent'] else state['original']
            else:
                target=1 if eligible and (state['open'] or cast.native_roll<cast.special) else 2
            if value!=target:
                if (not self.good() or self.g.read(0x7b5898+0x98,8)!=pack(*seat)
                    or self.g.read(self.p+o+32,24)!=sg[o+32:o+56]
                    or self.g.read(self.p+o+208,12)!=sg[o+208:o+220] or not self.officer_ok(q)
                    or not self.write('ai_special',i,pack(value),pack(target))):continue
            if restore:continue
            if target==1 and not state['open']:
                cast.native_roll=cast.special
                self.special_totals['granted']+=1
            state.update(last=target,open=target==1)
            self.permissions[identity]=state
            if row is not None:row['native_open']=state['open']
        if restore:self.permissions.clear()
    def contact_losses(self,groups,sg,settled,cmd):
        """Finish only this sample's verified off-camera field losses.

        Soldier HP is already debited for the chief's paid interceptions.
        Recheck the roster and both HP fields, including the exact officer
        bytes accepted earlier this tick. Never edit a count or take the
        last pool point from SM5.
        """
        if not self.reserves.pending or not self.good():return sg
        if not isinstance(sg,bytearray):sg=bytearray(sg)
        for j in tuple(self.reserves.pending):
            q=groups[j]
            off=0x5020+616*j
            value=u(sg,off+60)
            if (value<=1 or self.skills.troop_damage(q) or
                    self.reserves.previous[q.team,q.key][:3]!=(value,q.capacity,q.count)):
                continue
            snapshot=sg[off+16:off+72]
            if j in settled:snapshot=snapshot[:40]+settled[j]+snapshot[44:]
            if self.g.read(self.p+off+16,56)!=snapshot:continue
            loss=min(value-1,self.reserves.residual(q))
            if not loss or not self.write('reserve',j,U.pack(value),U.pack(value-loss)):continue
            self.reserves.applied(q,value-loss)
            if q.owner in getattr(cmd,'preparing',()):
                self.postures.previous['s',(q.team,q.key),q.capacity]=value-loss
            U.pack_into(sg,off+60,value-loss)
        self.reserves.pending.clear()
        return sg

    def tick(self,apply=False,restore=False):
        if restore:self.crowd_radius.restore(self)
        frame=ptr(self.g,self.clock)
        if frame==self.last and not restore:return None
        self.stream_context=None
        if self.last is not None and frame<self.last and not restore:
            self.revert()
            self.contact_events=0
            self.combat=Combat()
            self.player_combat=PlayerCombat()
            self.renbu=Renbu()
            self.battle_scale=None
            self.manual=Opportunities(self.player_combat)
            self.confusion=Confusion()
            self.strategies=Stratagems()
            self.traps=Traps()
            self.flames=FortFlames()
            self.adviser_clock=AdviserClock(self.scene)
            self.betrayal=Betrayal()
            self.skills=Skills()
            self.fire=Fire()
            self.permissions.clear()
            self.special_totals=dict.fromkeys(self.special_totals,0)
            self.capped_hits.clear()
            self.protected.clear()
            self.recovery=Recovery()
            self.supply=SupplyField(self.scene)
            self.base_recovery=BaseRecovery()
            self.adjusted.clear()
            self.vital.clear()
            self.leader_stats.clear()
            self.named_stats.clear()
            self.member_stats.clear()
            self.limiter.clear()
            self.reserves=Reserves()
            self.soldiers=Soldiers()
            self.soldier_pay_carry.clear()
            self.opening_checked=False
            self.morale_recovery=MoraleRecovery()
            self.morale_losses=LossTracker(site_sizes(self.scene))
            self.hq_morale=HeadquartersMorale(self.scene)
            self.removed_spirit.clear()
            self.saved_spirit.clear()
            self.muted_power.clear()
            self.edited_start.clear()
            self.disengaged.clear()
            self.withdrawals.clear()
            self.march=RetreatSpeed()
            self.capture_march=CaptureMarch()
            self.withdraw_contacts=WithdrawalContacts()
            self.guard_orders=GuardOrders()
            self.postures=Postures()
            if self.war:self.war=self.war.fresh()
            self.concealed.clear()
            self.decisions.clear()
            self.horse_travel.clear()
            self.contact_idle.clear()
            self.local_combat=LocalCombat()
            self.march_recovery.clear()
            self.wall_departure.clear()
            self.tempo_totals=dict.fromkeys(self.tempo_totals,0)
        self.last=frame
        sg=self.g.read(self.p,slots_tc.FIELD_RANGE)
        tg=self.g.read(self.ai,52800)
        ab=self.g.read(self.a,728*slots_tc.COUNT)
        if not sg or not tg or not ab or not self.good():return None
        morale=(u(sg,92),u(sg,312))
        if max(morale)>2000 or not 0<frame<=ptr(self.g,self.clock+4):return None
        if apply and not restore and self.war:self.crowd_radius.step(self,frame,sg)
        if apply and not restore and not self.opening_checked:
            sg=self.opening_spirit(sg,frame)
            sg=self.start_values(sg,frame)
            morale=(u(sg,92),u(sg,312))
        if apply and not restore:
            def revise_enemy(target):
                # Verify the current battle and both values. Field.write
                # compares the enemy reading again immediately before use.
                if (not self.good() or ptr(self.g,self.clock)<frame or
                        self.g.read(self.p+92,4)!=sg[92:96]):return False
                return self.write('army_morale',1,sg[312:316],pack(target))
            morale=self.morale_recovery.update(frame,morale,revise_enemy)
        ranged={}
        self.affiliations=affiliations(self.scene,sg) if three_way(self.scene) else {}
        neutral={} if self.affiliations else None
        groups=self.collect(sg,tg,ranged=ranged,neutral=neutral)
        if apply and not restore and self.battle_scale is None:
            self.battle_scale=BattleScale.read(self.g,self.p)
        player=self.player_combat.sample(self,sg,tg,groups) if apply and not restore else None
        if player is None:self.manual.reset_contact()
        self.supply.exclude(sg,groups)
        field_counts=field_soldiers(groups,self.scene)
        if apply and not restore and self.morale_recovery.sample[0]==frame:
            # Read the timer first, then revise only ordinary 25-point events.
            # Keep the timer's next baseline at the actual committed value.
            expected=list(morale)
            def commit_morale(side,target):
                bonus=self.hq_morale.writing
                if not self.good() or ptr(self.g,self.clock)<frame:return False
                if bonus:
                    owners=[60+j for j in bonus[3]]
                    if self.g.read(self.p+24,1)!=sg[24:25]:return False
                else:owners=self.morale_losses.writing[3]
                for owner in owners:
                    off=0x2b8+248*owner+32
                    current=self.g.read(self.p+off,40)
                    if (not current or len(current)!=40 or current[:16]!=sg[off:off+16] or
                            event_state(owner,current[36])!=event_state(owner,sg[off+36])
                            or (bonus and not u(current,36))):return False
                if self.g.read(self.p+(312,92)[side],4)!=pack(expected[1-side]):return False
                kind='hq_morale' if bonus else 'morale_loss'
                if not self.write(kind,side,pack(expected[side]),pack(target)):return False
                expected[side]=target
                return True
            records=roster_state(sg,self.scene)
            morale=self.morale_losses.update(frame,morale,records,field_counts,commit_morale)
            # Account for this point in both baselines. Otherwise a native
            # tick can remove it, or it can mask a defeat in the next sample.
            awarded=self.hq_morale.update(frame,morale,records,bool(sg[24]&4),
                                          commit_morale,self.morale_losses.pending)
            if awarded!=morale:
                morale=awarded
                self.morale_losses.sample=(frame,morale,records,field_counts)
            self.morale_recovery.sample=(frame,morale[1])
        # The native formation mirror truncates the actor's current HP to
        # whole points before converting to thousandths. A live actor with an
        # old fractional HP value can thus have a zero mirror. Never infer life
        # from the mirror alone or resurrect a zero/flagged/departed actor.
        rows=list(self.actor_rows(sg,ab,groups))
        for slot,q,k,ident,_ in rows:
            if k or slot!=q.actor or not self.leader_model(q,ident[2]) or not q.leader:continue
            mx,hp=PAIR.unpack_from(ab,slot*728+256)
            observed=1000.*hp/mx
            if q.hp==0:
                q=replace(q,hp=max(1,round(observed)))
            if is_officer(q):
                groups[q.slot]=replace(q,observed=observed)
        if apply:
            # Include independently aligned yellow officers without making
            # neutral formations combat targets or changing their AI.
            self.renbu.step(self,frame,ab,
                rows+list(self.actor_rows(sg,ab,neutral)) if neutral else rows,
                {**groups,**neutral} if neutral else groups,player,restore)
        converted={}
        if apply:
            boosts=self.scenario_power(sg,ab,groups,rows,restore)
            converted=self.limit_spirit(sg,groups,boosts,restore)
        leaders={q.owner:q for q in groups.values() if not q.sub and (is_general(q) or
                 (345<=q.role<=360 and q.owner in self.scene.roster
                  and self.scene.roster[q.owner][12]==q.role and q.leader))}
        if not leaders and not restore and player is None:
            if apply:self.flames.step(self,{})
            self.postures=Postures()
            self.capture_march=CaptureMarch()
            self.withdraw_contacts=WithdrawalContacts()
            if apply:self.charge_guard.update(self,ab,rows,set())
            # The last officer can fall while soldiers are still leaving.
            if apply:self.march.step(self,frame,sg,tg,ab,groups,None,{})
            if apply:self.supply.step(self,frame,sg,tg,ab,groups,leaders,{},None,set())
            if apply and getattr(self,'records',None):
                self.records.sample(self,frame,groups,None,sg,{},[],[],[],morale,field_counts)
            return None
        recorder=getattr(self,'records',None) if apply and not restore else None
        hit_pulses=[] if recorder else None
        positions={q.slot:(struct.unpack_from('<f',sg,0x2b8+q.owner*248)[0],
                           struct.unpack_from('<f',sg,0x2b8+q.owner*248+8)[0]) for q in leaders.values()}
        effects={}
        controls={}
        chasing_now=set()
        native_hits=set()
        players=set()
        self.concealed=self.cover_orders(frame,leaders,sg) if apply and not restore else {}
        if self.concealed:
            # Native AI may retain a previous enemy for a few frames after
            # disengaging. Do not let that stale target trigger simulated hits
            # or abilities. Keep the actual squads available to sight checks.
            covered={j for j,q in groups.items() if q.owner in self.concealed}
            if player is not None and player.target in covered:
                player=replace(player,target=-1)
            for j,q in groups.items():
                if q.target>=0 and (j in covered or q.target in covered):
                    groups[j]=replace(q,target=-1)
                    if not q.sub and q.owner in leaders:leaders[q.owner]=groups[j]
        # Resolve the current panel, CPU and scripted routes once *before*
        # building any stat/trait snapshots. Movement can pause during a
        # stun without restoring the formation's buffs for a single frame.
        retreat=self.retreat_orders(frame,leaders) if apply and not restore else {}
        retreating=set()
        if apply:moving,retreating=self.march.prepare(self,sg,tg,groups,None,retreat,restore)
        withdrawing=set(retreat)|retreating
        waiting=self.march.countdown(frame,leaders,withdrawing) if apply else {}
        focus=Focus()
        guard_orders={}
        contact_gates=None
        if not restore:
            orders=self.confusion.read_orders() if apply else ()
            ownership={}
            for site in self.scene.forts:
                off=0x2b8+(60+site)*248
                side,flags=u(sg,off+40),u(sg,off+68)
                if self.affiliations and side<=2 and u(sg,off+32)==60+site and flags and not flags&3:
                    self.affiliations[60+site]=side
                if side==2 and u(sg,24)&4:side=1
                if u(sg,off+32)==60+site and flags and not flags&3 and side<=1:ownership[site]=side
            stunned={i for i,e in self.confusion.effects().items() if e.end>frame and i in leaders
                     and (e.team,e.role)==(leaders[i].team,leaders[i].role)}
            # A dead/departed unit isn't a live officer in retreat.
            inactive_roster={i for i in range(2,60) if sg[0x2b8+248*i+68]&15}
            withdrawing.update(i for i in inactive_roster if sg[0x2b8+248*i+68]&8)
            paused=withdrawing|inactive_roster|self.concealed.keys()
            # The leader's squad can disappear before the next combat
            # snapshot. Match the native defeat code used by army_morale.
            self.skills.reactions.defeated={
                i:self.scene.aliases.get(model,model)
                for i in inactive_roster if defeated(sg[0x2b8+248*i+68])
                and u(sg,0x2b8+248*i+32)==i
                for model in [u(sg,0x2b8+248*i+44)]}
            active_special=active_specials(self,frame,groups,rows,sg,ab)
            if player is not None and self.manual.active(frame):active_special.add((player.team,player.role))
            # Auras resolve during construction, before confusion, control
            # and 突擊 can independently request another snapshot this frame.
            rivals=bool(self.affiliations and sg[24]&4 and field_rivalry(self.g,self.scene,self.p))
            tactics=passive_tactics(player,self.scene,groups,positions,ownership,stunned,frame,
                            affiliations=self.affiliations,rivals=rivals,
                            paused=paused,special=active_special,reactions=self.skills.reactions,withdrawing=withdrawing)
            forts=self.g.read(self.p+FORTS_OFFSET,20*FORT_SIZE) or b''
            gates=read_gates(self.scene,self.g.read,self.p,records=forts)
            controlled={i for i,r in self.strategies.active.items() if frame<r['end'] and i in leaders
                        and (r['role'],r['team'])==(leaders[i].role,leaders[i].team)}
            if controlled or stunned:
                orders=[r for r in orders if isinstance(r,list) and len(r)>1 and type(r[1])==int
                        and r[1] not in controlled and r[1] not in stunned]
            adviser_zhi=self.adviser_clock.tactic_zhi(sg)
            effects=self.confusion.step(frame,self.scene,leaders,orders if gates is not None else (),
                                        groups,tactics,paused|controlled,gates,withdrawing=withdrawing,
                                        adviser_zhi=adviser_zhi)
            if apply:
                requests=self.strategies.incoming(HERE,self.confusion.token,frame)
                if self.affiliations:
                    # A delayed strategy must never cross a change of allegiance.
                    requests=[r for r in requests if r.get('command_side')==self.affiliations.get(r['source'])
                              and r.get('target_side')==self.affiliations.get(r['target'])]
                if requests or self.strategies.active or self.traps.active:
                    players={ptr(self.g,0x7b5898+offset) for offset in (0x98,0x190)}
                self.strategies.step(frame,self.scene,groups,leaders,requests,effects,gates,ownership,
                                     paused,players,self.concealed,withdrawing,affiliations=self.affiliations,
                                     rivals=rivals,adviser_zhi=adviser_zhi)
                controls=self.strategies.expand(self.scene,groups,effects)
            override=controls.keys()|effects.keys()
            retasked=bool(override.intersection(withdrawing) or override.intersection(self.concealed))
            if override:
                withdrawing.difference_update(override)
                retreating.difference_update(override)
                for i in override:
                    waiting.pop(i,None)
                    self.concealed.pop(i,None)
                    # Paid withdrawals and scripted retreats keep their deadline,
                    # but receive no retreat movement until control ends.
                    if i not in retreat and (i>=60 or not sg[0x2b8+248*i+68]&8):
                        self.march.departures.pop(i,None)
                    self.march.base_attacks.pop(i,None)
                    self.march.base_defenses.pop(i,None)
                    self.march.guard_targets.pop(i,None)
                paused=withdrawing|inactive_roster|self.concealed.keys()
            if apply:
                inactive=paused|effects.keys()|controls.keys()
                guard_orders=self.guard_orders.read(self,frame,leaders,inactive)
                contact_gates=siege_gates(self.scene,self.g.read,self.p,gates)
                focus=formation_focus(self.scene,contact_gates,groups,leaders,self.march.objectives,
                    guard_orders,inactive|self.postures.passing.keys()|self.confusion.struck,
                    withdrawing,self.concealed,self.affiliations)
                focus.missions=mission_owners(self,sg,leaders,self.march.objectives,rivals)
                if focus.contacts:
                    # Preserve the native links for movement and disengagement.
                    # Combat, posture, skills and damage use the same corrected contacts.
                    groups=groups.copy()
                    for slot,dest in focus.contacts.items():
                        q=groups[slot]
                        groups[slot]=replace(q,target=dest)
                        if not q.sub and q.owner in leaders:leaders[q.owner]=groups[slot]
                    rows=[(slot,groups[q.slot],k,ident,raw) for slot,q,k,ident,raw in rows]
                    retasked=True
            if controls:
                chasing_now,taunt_targets=taunt_dispatch(controls,leaders,groups,self.scene,
                    gates,ownership,self.concealed,self.affiliations)
                changed=False
                for slot,q in groups.items():
                    row=controls.get(q.owner)
                    if not row or row['kind']=='止步':continue
                    other=groups.get(q.target)
                    # A cached target is not a paid hit. A real opposing army
                    # in the same native bucket still owns its combat.
                    if (row['kind']=='離間' and other and other.team==q.team and rivals
                            and self.affiliations.get(q.owner)!=self.affiliations.get(other.owner)):
                        native_hits.add(slot)
                    dest=taunt_targets.get(slot,-1)
                    if q.target==dest:continue
                    changed=True
                    groups[slot]=replace(q,target=dest)
                    if not q.sub and q.owner in leaders:leaders[q.owner]=groups[slot]
                if changed:
                    retasked=True
                    rows=[(slot,groups[q.slot],k,ident,raw) for slot,q,k,ident,raw in rows]
            if stunned!=effects.keys() or retasked:
                tactics=passive_tactics(player,self.scene,groups,positions,ownership,effects,frame,tactics.numbers,
                                affiliations=self.affiliations,rivals=rivals,
                                paused=paused,special=active_special,reactions=self.skills.reactions,withdrawing=withdrawing)
        cmd=command_snapshot(player,self.scene,groups,positions,effects,self.models,None if restore else tactics,
                    retreat_preparing=waiting)
        if apply and not restore:ab=self.prepare_officers(sg,ab,rows,groups,cmd)
        cmd.concealed=self.concealed
        cmd.rest_used=self.recovery.used
        surge=set()
        if apply:retreating.difference_update(cmd.concealed,cmd.confusion,waiting)
        if apply and not restore and self.war:
            inactive=paused|controls.keys()
            actors=((slot,q,k,1000.*F.unpack_from(ab,slot*728+260)[0]/ident[-1])
                    for slot,q,k,ident,_ in rows if k or not is_officer(q))
            # Label 381 is the native 遊擊 formation. Auxiliary slots are
            # recycled, including slots previously used by added officers.
            patrols={i for i in range(36,60) if u(sg,0x2b8+248*i+44)==381}
            surge=self.postures.step(frame,self.scene,groups,leaders,gates,ownership,inactive,
                        effects,self.confusion.struck|controls.keys(),
                        self.postures.receive(HERE/'assault.json',self.confusion.token),actors,patrols=patrols,ranged=ranged,
                        affiliations=self.affiliations,player=player)
            self.traps.step(frame,self.scene,groups,leaders,tactics,self.postures.report,requests,
                            inactive|effects.keys()|self.confusion.struck,players,self.postures.tower_targets,ab,affiliations=self.affiliations)
            if surge:
                # Re-evaluate spirit-dependent traits using the same effective
                # level used by the visible actors and remote formations.
                tactics=passive_tactics(player,self.scene,groups,positions,ownership,effects,frame,tactics.numbers,
                                affiliations=self.affiliations,rivals=rivals,
                                paused=paused,special=active_special,reactions=self.skills.reactions,withdrawing=withdrawing)
                cmd=command_snapshot(player,self.scene,groups,positions,effects,self.models,tactics,retreat_preparing=waiting)
                cmd.concealed=self.concealed
                cmd.rest_used=self.recovery.used
                for i in surge:
                    q=leaders[i]
                    heart=(q.team,q.owner) in cmd.one_heart
                    a,d=factors(q.team,q.spirit-1,morale,q.script_power,one_heart=heart)
                    up,guard=factors(q.team,q.spirit,morale,q.script_power,True,one_heart=heart)
                    cmd.surge_attack[i]=up/a
                    cmd.surge_defense[i]=guard/d
            cmd.standing=self.postures.defense
            cmd.preparing=self.postures.preparing
            cmd.tower_targets=self.postures.tower_targets
            cmd.affiliations=self.affiliations
            melee_snapshot(cmd,rows,ab,contact_gates)
            self.war.update(frame,cmd,leaders,gates,self.confusion,inactive)
            self.base_recovery.step(self,frame,forts,ownership,self.postures.report,
                inactive|effects.keys()|self.confusion.struck|self.postures.passing.keys(),patrols,
                contested_sites(tactics,self.confusion.downhill))
        if not restore and not hasattr(cmd,'melee_bodies'):
            melee_snapshot(cmd,rows,ab,contact_gates)
        if not restore and self.scene.index==208:
            cmd.opening_defense=opening_defense(self,frame,groups,ownership)
        cmd.controls=controls
        cmd.focus=focus
        if player is not None:
            cmd.player_valid=lambda key=self.player_combat.key:key==self.player_combat.key and self.player_combat.valid()
            cmd.player_damage=self.player_combat.damage
            cmd.player_opportunities=self.manual
        cmd.chasing=chasing_now
        cmd.no_attack=chasing_now|{i for i,row in controls.items() if row['kind'] in ('偽報','離間')}
        cmd.rooted={i for i,row in controls.items() if row['kind']=='止步'}
        betrayed={i:r['target'] for i,r in controls.items() if r['kind']=='離間'}
        cmd.discord_targets={}
        if betrayed and contact_gates is not None:
            cmd.discord_targets=self.betrayal.plan(groups,cmd,self.skills,contact_gates,betrayed,
                                                     players=players,native_hits=native_hits)
            cmd.discord_engaged={groups[j].owner for j in cmd.discord_targets}
            # Each squad gets one opponent. Do not simultaneously contribute
            # its old attack to enemy frontage while fighting its own side.
            for j in cmd.discord_targets:
                q=groups[j]
                if q.target<0:continue
                groups[j]=replace(q,target=-1)
                if not q.sub and q.owner in leaders:leaders[q.owner]=groups[j]
        if apply and not restore:
            if getattr(self,'native_discord',None):
                self.native_discord.step(self,frame,groups,cmd,players)
            from wall_defense import defending
            cmd.wall_defenders=defending(self,groups,cmd,players)
        else:
            cmd.wall_defenders={}
        if apply:
            self.supply.exclude(sg,moving)
            self.march.apply(self,frame,sg,tg,ab,moving,retreating,surge,cmd,restore)
            if restore:self.supply.step(self,frame,sg,tg,ab,groups,leaders,{},None,set(),restore=True)
            else:self.supply.step(self,frame,sg,tg,ab,groups,leaders,ownership,gates,
                                   paused.union(self.postures.passing),cmd.supply_intel,cmd.supply_charm)
        if apply:
            cliffs={} if restore else cliff_attacks(self.scene,self.march.base_attacks,
                groups,leaders,ownership,paused|effects.keys(),gates)
            returning={} if restore else self.capture_march.update(frame,self.scene,
                self.march.base_attacks,groups,leaders,ownership,gates,
                paused|effects.keys()|controls.keys()|self.postures.passing.keys(),self.postures.report)
            # Use the same closed outer doors for pursuit and local attack
            # selection without changing the movement or story route.
            releases={} if restore else self.withdraw_contacts.update(frame,moving,leaders,
                withdrawing,self.march.objectives,paused|effects.keys()|controls.keys()|
                self.postures.passing.keys(),self.postures.report,scene=self.scene,gates=contact_gates,
                focus=focus,hidden=self.concealed,
                player=player if getattr(self,'target_priority',None) else None)
            castle=getattr(self,'fan_defense',None)
            guard_castle=castle and (not castle.released or castle.walks)
            if guard_castle or controls or cliffs or returning or releases or self.supply.descending or effects or withdrawing or self.disengaged or self.withdrawals or self.concealed or self.postures.passing or (HERE/'retreat.json').is_file():
                self.orders_ai(frame,groups,leaders,tg,cmd,restore,cliffs,None if restore else gates,returning,releases)
            if self.war and not restore:
                blocked_march=(paused|effects.keys()|controls.keys()|self.postures.passing.keys()|
                               self.confusion.struck|returning.keys()|releases.keys())
                self.wall_departure.step(self,frame,sg,tg,groups,leaders,ownership,gates,blocked_march)
                self.march_recovery.step(self,frame,sg,tg,groups,leaders,ownership,gates,blocked_march)
            else:
                self.wall_departure.clear()
                self.march_recovery.clear()
        if not restore:
            charging=native_charges(self.p,ab,rows,groups)
            if apply and self.war and player is not None:
                cmd.hero_contacts=hero_contacts(self,cmd,rows,ab,contact_gates)
            self.skills.step(frame,groups,cmd,tactics,self.confusion.token,withdrawing,gates,
                             native_charge=charging)
            if apply and self.war:
                self.traps.effects.step(frame,groups,cmd,tactics,gates,self.skills)
                self.flames.step(self,self.traps.effects.report)
                if getattr(self,'rock_view',None):self.rock_view.step(self,frame,ab)
            self.betrayal.step(frame,groups,cmd,self.skills,contact_gates,morale,betrayed,
                               native_hits=native_hits,planned=cmd.discord_targets)
            self.confusion.mark_plans(self.skills.report,frame)
        if apply:
            if restore:self.charge_guard.clear(self)
            else:cmd.native_brace=self.charge_guard.rendered(self,ab,rows)
            self.ai_specials(sg,leaders,cmd,frame,restore)
        # A skipped or unverified fire sample cannot classify a later hit.
        self.fire.members.clear()
        self.fire.reserves.clear()
        self.fire.pillars.clear()
        if apply and not restore:sg,ab=self.native_fire(frame,sg,ab,groups,cmd,rows)
        if apply and not restore:
            inactive=paused|effects.keys()|controls.keys()
            cmd.inactive_guards=inactive
            cmd.guard_orders=guard_orders
        # Combat stores normalized bars. One point on a visible actor is
        # 1000 / max HP, including its freshly rescaled camera entry.
        cmd.visible_max_hp={q.slot:ident[-1] for slot,q,k,ident,_ in rows
                            if not k and q.actor==slot and is_officer(q)}
        if self.battle_scale:cmd.hp_scale=self.battle_scale.factor
        if apply and not restore:self.player_combat.exchange.sample(self,cmd,rows,ab,frame,morale)
        desired={} if restore else self.combat.step(frame,groups,morale,cmd,self.scene.bosses,self.skills,defer_shares=True)
        if apply and not restore:
            self.charge_guard.update(self,ab,rows,self.skills.shield,cmd)
        if not restore:self.soldiers.start(frame,self.combat.front)
        reserves={} if restore else self.reserves.step(groups,cmd,self.models,self.soldiers,self.fire.reserves,morale=morale)
        if not restore:
            for _,j,_,_ in self.skills.troop_pulses.values():
                q=groups[j]
                if not q.active:reserves.setdefault(j,q.reserve)
        if reserves:sg=bytearray(sg)
        for j,value in reserves.items():
            q=groups[j]
            before=value
            unit=1.
            pulse=self.skills.troop_damage(q)
            if pulse and not q.active and 0<q.reserve<=q.capacity<=1000000:
                members=max(1,soldier_count(q)+q.full-q.count)
                unit=1000.*members/q.capacity
                # Reserve is a shared pool. Leave removal and kill credit to SM5.
                raw=pulse*soldier_count(q)/unit
                # Rounding up repeated burns can exceed a tier's allowance
                # for reserve sizes that don't divide evenly into 1000.
                cast=self.skills.troop_pulses[q.team,q.owner][3]
                amount=int(raw+1e-8) if cast.fire_site is not None or getattr(cast,'fire_forest',None) is not None else round(raw)
                loss=min(max(0,value-1),amount)
                value-=int(self.soldiers.limit(q,loss,unit))
            if pulse:self.reserves.pending.pop(j,None)
            if value==q.reserve:continue
            gp=self.p+0x5020+616*j
            if apply and self.g.read(gp+16,56)==sg[gp-self.p+16:gp-self.p+72] and self.write('reserve',j,U.pack(q.reserve),U.pack(value)):
                self.reserves.applied(q,value)
                if q.owner in getattr(cmd,'preparing',()):
                    self.postures.previous['s',(q.team,q.key),q.capacity]=value
                # The officer's identity check below includes these four
                # bytes. Update only our successful write, never a raced row.
                U.pack_into(sg,gp-self.p+60,value)
                if value<before:
                    self.skills.troop_applied(q,(before-value)*unit)
                    if recorder:hit_pulses.append((q.slot,(before-value)*unit))
            else:
                self.reserves.pending.pop(j,None)
        touched=set()
        live={}
        shielded={}
        totals=[0,0]
        for slot,row,k,ident,current in rows:
            q=groups[row.slot]
            totals[q.team]+=1
            touched.add(slot)
            key=ident[:-1]
            mods=cmd.actor(q,k,self.scene.aliases.get(ident[2],ident[2]) if k==0 else ident[2])
            old=self.adjusted.get(slot)
            original=old[1] if old and old[0][:-1]==key and current==old[2] else current
            pos=slot*728+256
            mx,hp,bar=VITAL.unpack_from(ab,pos)
            prev=self.vital.get(slot)
            base=prev[1] if prev and prev[0]==key and prev[2]==mx else mx
            officer=not k and q.actor==slot and q.observed is not None
            if officer:
                base,original=self.unscaled(q,mx,current)
            else:
                member=self.member_key(q,k,ident[2])
                prior=self.member_stats.get(member)
                if prior:
                    raw,modified=prior
                    # Only unscale individual fields matching the exact
                    # last write. A fresh native stat must survive unchanged.
                    native=[mx,*PAIR.unpack(current)]
                    for i,value in enumerate(native):
                        if value==modified[i]:native[i]=raw[i]
                    base,original=native[0],PAIR.pack(*native[1:])
            updated=original
            newmx=base
            if not restore:
                mods,profile=self.combat_base(q,ident[2],mods,officer)
                power=profile[1:] if profile else PAIR.unpack(original)
                updated=PAIR.pack(*actor_power(cmd,q,mods,q.role if officer else ident[2],officer,power,morale,member=k))
                newmx=F.unpack(F.pack((profile.hp if profile else base)*mods.durability))[0]
            resize=mx!=newmx and 0<newmx<=20000 and 0<=bar<=mx*1.1
            actual_mx,actual_power=mx,current
            repair=officer and hp<1. and 0<=bar<=mx*1.1
            if (apply and (updated!=current or resize or repair) and self.actor_ok(slot,q,ident)
                    and (not officer or ptr(self.g,self.p+0x5020+616*q.slot+52)==slot and self.officer_ok(q))):
                if updated!=current and self.write('power',slot,current,updated):
                    actual_power=updated
                    self.adjusted[slot]=(ident,original,updated)
                    self.changes[0]+=1
                if resize or repair:
                    final=newmx if resize else mx
                    # A positive value below 1 bypasses the game's hit handler.
                    # HP=1 is hittable. An actual zero must always stay zero.
                    scaled=hp*final/mx
                    follow=bar*final/mx
                    saved=officer and not restore and q.slot in self.combat.blocked
                    if saved:
                        scaled=max(scaled,min(final,desired[q.slot]*final/1000.))
                        follow=max(scaled,follow)
                    if (officer or hp>=1.) and scaled<1.:
                        scaled=1.
                        follow=max(1.,follow)
                    vit=VITAL.pack(final,scaled,follow)
                    if self.write('vitality',slot,ab[pos:pos+12],vit):
                        actual_mx=final
                        self.vital[slot]=(key,base,final)
                        if repair:self.changes[1]+=1
                        if officer:
                            if saved:
                                # A newly rendered character can need both a
                                # rescale and protection on the very same tick.
                                ratio=1000.*VITAL.unpack(vit)[1]/final
                                self.combat.applied(q,ratio)
                                shielded[q.slot]=replace(q,observed=ratio)
                                self.skills.applied(q.slot)
                            else:self.combat.previous.pop(q.key,None)
                        else:
                            # A newly loaded soldier can be hit on this very
                            # frame. Revalidate against the accepted float32
                            # values before applying the current pulse.
                            mx,hp,bar=VITAL.unpack(vit)
                            resize=False
                        ident=(*ident[:-1],final)
            if officer:live[q.slot]=(slot,ident)
            elif apply and not restore and mx>0 and 350<=troop_type(ident[2])<375:
                # Combine normal hit smoothing and skill damage in one guarded
                # write. No reserve writes to a partially rendered squad.
                corrected_hp=self.soldiers.rendered(slot,q,(ident,q.team),1000.*hp/mx,slot in self.fire.members,cmd)
                old_hp=self.soldiers.old.get(slot)
                no_heal=(q.owner in getattr(cmd,'preparing',()) and old_hp is not None
                         and old_hp[0]==(ident,q.team) and 0<old_hp[1]<1000.*hp/mx-.001)
                if no_heal:corrected_hp=old_hp[1]
                pulse=self.skills.troop_damage(q)
                if ((corrected_hp is not None or pulse) and not resize and 1.<hp<=mx and 0<=bar<=mx*1.1
                    and self.actor_ok(slot,q,ident)):
                    before=1000.*hp/mx if corrected_hp is None else corrected_hp
                    loss=self.soldiers.limit(q,min(pulse,max(0.,before-1000./mx))) if pulse else 0.
                    new=F.unpack(F.pack(min(mx,max(1.,mx*(before-loss)/1000.))))[0]
                    pair=PAIR.pack(new,new if no_heal else max(new,bar))
                    if hp!=new and (hp<new or loss>0 or no_heal) and self.write('health',slot,PAIR.pack(hp,bar),pair):
                        self.soldiers.applied(slot,1000.*new/mx)
                        if no_heal:self.postures.previous['m',q.team,q.key,slot,k]=1000.*new/mx
                        if loss>0:
                            self.skills.troop_applied(q,loss)
                            if recorder:hit_pulses.append((q.slot,loss))
                        self.changes[1]+=1
            if apply and not restore:
                raw=(base,*PAIR.unpack(original))
                modified=(actual_mx,*PAIR.unpack(actual_power))
                if officer:self.remember_officer(q,raw,modified)
                else:self.member_stats[member]=(raw,modified)
        for slot in set(self.adjusted)-touched:
            if ab[slot*728+304:slot*728+312]!=self.adjusted[slot][2]:
                self.adjusted.pop(slot,None)
        for slot in set(self.vital)-touched:
            if ab[slot*728+256:slot*728+260]!=F.pack(self.vital[slot][2]):
                self.vital.pop(slot,None)
        pending=set(self.protected)
        for boss in groups.values():
            if not apply or not is_general(boss):continue
            owner=boss.owner
            final=not boss.sub and owner in self.scene.bosses and boss.team==1
            charging=not restore and boss.slot in self.skills.shield
            if not (final or charging or self.protected) or not self.officer_ok(boss):continue
            in_contact=final and not restore and self.combat.last_rates.get(owner,0)>0
            # Mirror SM5's own removal of commander protection. It uses independent
            # formation, actor and roster flags. Keep unrelated status bits intact.
            flags=[('boss',boss.slot,0x5020+616*boss.slot+80,8)]
            if final:flags.append(('commander',owner,0x2b8+owner*248+68,64))
            if boss.slot in live and self.actor_ok(live[boss.slot][0],boss,live[boss.slot][1]):
                flags.append(('protection',boss.actor,slots_tc.META+boss.actor*44+40,2))
            for kind,n,offset,mask in flags:
                # A named officer can be promoted to a different owner during
                # a charge. The native flag belongs to the matching record.
                key=(self.scene.models.get(boss.role,boss.role),boss.team,kind,n)
                old=sg[offset]
                if charging:
                    # Track only native last-hit flags we supplied. Existing
                    # scenario protection must never be stripped on expiry.
                    if not old&mask and self.write(kind,n,bytes([old]),bytes([old|mask])):pending.add(key)
                elif key in self.protected:
                    # An originally protected commander whose charge ends out
                    # of contact should retain the original scenario flag.
                    if not in_contact and key in self.limiter and old&mask:
                        self.limiter.discard(key)
                        pending.discard(key)
                    elif not old&mask or self.write(kind,n,bytes([old]),bytes([old&~mask])):
                        pending.discard(key)
                elif in_contact and old&mask:
                    if self.write(kind,n,bytes([old]),bytes([old&~mask])):self.limiter.add(key)
                elif not in_contact and key in self.limiter and not old&mask:
                    if self.write(kind,n,bytes([old]),bytes([old|mask])):self.limiter.discard(key)
        # A rendered leader may leave the camera while charging. Its roster
        # entry can outlive its actor. Release only our bit on that same
        # identified record, even if no active actor row remains this frame.
        for key in tuple(pending):
            role,team,kind,n=key
            if not apply or kind!='protection' or not self.owns_flag(key,sg):continue
            off=slots_tc.META+44*n
            j=u(sg,off+20)
            if not restore and j in self.skills.shield and j in live and live[j][0]==n:continue
            old=sg[off+40]
            if not old&2:
                pending.discard(key)
            elif (self.good() and self.g.read(self.p+off+12,20)==sg[off+12:off+32]
                    and self.write(kind,n,bytes([old]),bytes([old&~2]))):
                pending.discard(key)
        # Discard departed/reused identities without touching replacement records.
        self.protected={key for key in pending if self.owns_flag(key,sg)}
        detail={}
        corrected=shielded
        # Recovery in the same frame must compare against the exact HP bytes
        # accepted by the damage correction, still rejecting stale actors.
        settled={}
        for q in groups.values():
            if not is_officer(q):continue
            owner=q.owner if not q.sub else str(q.owner)+'/'+str(q.slot)
            target=desired.get(q.slot)
            on=q.slot in live
            detail[owner]=(q.spirit,q.hp,target,int(on),round(self.combat.last_rates.get(victim(q),0.),2))
            if not apply or target is None or q.slot in shielded or q.key not in self.combat.previous or not self.officer_ok(q):continue
            blocked=q.slot in self.combat.blocked
            pulse=q.slot in self.combat.pulses
            # Only one record is authoritative at a time. SM5 maintains
            # the group mirror for active actors and owns all deaths.
            if q.active&1:
                if not on:continue
                slot,ident=live[q.slot]
                pos=slot*728+260
                hp,follow=PAIR.unpack_from(ab,pos)
                mx=ident[-1]
                new=F.unpack(F.pack(target*mx/1000.))[0]
                if not (1.<=hp<=mx and 1.<=new<=mx and 0<=follow<=mx*1.1):continue
                if not (1.<hp<new or blocked and hp<new or
                        (pulse or q.slot in self.combat.ambushes or q.slot in self.combat.duels or
                         q.slot in self.combat.formation_hits) and new<hp):continue
                if not self.actor_ok(slot,q,ident):continue
                pair=PAIR.pack(new,max(new,follow))
                if not self.write('health',slot,ab[pos:pos+8],pair):
                    # The live bar can move between reading the frame and the
                    # correction. Retry a shield once with a fresh, verified pair.
                    if not blocked or not self.good() or not self.officer_ok(q):continue
                    if self.skills.report.get(q.slot,{}).get('native_charge'):
                        if self.g.read(self.a+slot*728+0x58,4)!=U.pack(MUSOU_WINDUP):continue
                    elif ptr(self.g,self.clock)>=self.skills.report.get(q.slot,{}).get('end',0):continue
                    prior=self.g.read(self.a+pos,8)
                    if not prior or len(prior)!=8:continue
                    now,bar=PAIR.unpack(prior)
                    if not (0<now<new and 0<=bar<=mx*1.1 and self.actor_ok(slot,q,ident)):continue
                    pair=PAIR.pack(new,max(new,bar))
                    if not self.write('health',slot,prior,pair):continue
                self.changes[1]+=1
                self.combat.applied(q,new*1000./mx)
                if q.slot in self.combat.fire_intercepts:cmd.tactics.reaction(q,'nerves',True)
                corrected[q.slot]=replace(q,observed=new*1000./mx)
                settled[q.slot]=pair
            elif q.actor==slots_tc.EMPTY and 0<q.hp<=1000 and 0<target<=1000 and q.hp!=target and (blocked or min(q.hp,target)>10):
                gp=self.p+0x5020+616*q.slot
                if (self.g.read(gp+16,56)==sg[gp-self.p+16:gp-self.p+72] and
                        self.write('leader',q.slot,U.pack(q.hp),U.pack(int(target)))):
                    self.changes[2]+=1
                    self.combat.applied(q,int(target))
                    corrected[q.slot]=replace(q,hp=int(target))
                    settled[q.slot]=U.pack(int(target))
            if q.slot in corrected and (blocked or pulse):
                self.skills.applied(q.slot,q.role,self.combat.pulse_loss.get(q.slot,0))
                if recorder and pulse and not blocked:hit_pulses.append((q.slot,None))
            if q.slot in corrected and q.slot in self.combat.capped:
                raw,kept=self.combat.capped[q.slot]
                self.capped_hits[q.role]=(frame,raw,kept)
        redirected=[]
        soldier_shares=[]
        if apply and not restore:
            if self.skills.rock_hits:
                if not players:players={ptr(self.g,0x7b5898+offset) for offset in (0x98,0x190)}
                rock_groups=tactics.passive_groups if player is not None else groups
                self.strategies.rocks(frame,self.skills.rock_hits,self.scene,rock_groups,leaders,effects,players,
                                      origins=self.skills.rock_origins,token=self.confusion.token,
                                      paused=paused,affiliations=self.affiliations,ownership=ownership)
            if self.war:
                # A late 落石 hit also starts 止步 in this frame.
                self.adviser_clock.step(frame,self.postures.report,inactive_roster,roster=sg,
                                        withdrawing=withdrawing|waiting.keys(),
                                        controlled=override|self.strategies.active.keys(),affiliations=self.affiliations)
            if self.combat.escort_hits:
                if not isinstance(sg,bytearray):sg=bytearray(sg)
                import troop_payment
                soldier_shares=troop_payment.settle(self,cmd,sg,ab,rows,live,settled,corrected,hit_pulses=hit_pulses)
                revised={entry['leader'] for entry in soldier_shares}
                if self.combat.ambush_floor:
                    revised.update(troop_payment.limit_ambush(self,cmd,sg,ab,live,settled,corrected,soldier_shares))
                if revised:
                    # An eligible guard shares only the loss still on the officer.
                    prior,current,shield=self.combat.guard_samples
                    paid=dict(desired)
                    for j in revised:
                        q=corrected[j]
                        paid[j]=q.observed if q.active&1 else q.hp
                    self.combat.transfers=damage_share.plan(groups,cmd,prior,current,paid,shield,self.combat.guard_rounding)
            sg=self.contact_losses(groups,sg,settled,cmd)
            if self.combat.transfers:
                redirected=self.share_damage(cmd,sg,ab,live,settled,corrected)
            self.combat.guard_rounding.commit(self.combat.transfers,redirected)
            if player is not None:
                if player.company and not isinstance(sg,bytearray):sg=bytearray(sg)
                share=self.player_combat.apply(self,cmd,morale,frame,rows,sg,ab,settled,hit_pulses)
                if share:soldier_shares.append(share)
            self.tempo_totals['braced']+=len(self.combat.braced)
            self.cadence_ai(frame,groups,cmd,rows,corrected,ab,contact_gates)
            def write_recovery(q,hp):
                result=self.recover_hp(q,hp,sg,ab,live,settled.get(q.slot))
                if result is not None:
                    self.combat.applied(q,result)
                    if self.war:self.postures.settled_health(q,result)
                return result
            self.recovery.step(frame,{**groups,**corrected},cmd,corrected,write_recovery)
            if recorder:
                recorder.sample(self,frame,groups,cmd,sg,corrected,hit_pulses,redirected,soldier_shares,morale,field_counts)
        nearby={}
        for owner,q in leaders.items():
            local=cmd.nearby[q.slot]
            nearby[owner]=(q.role,local.allies,local.enemies,round(100*(local.attack-1.),2))
        self.seen=dict(frame=frame,nearby=nearby,charisma=cmd.sources,recovery=self.recovery.report,morale=morale,active=totals,writes=self.changes,officers=detail,scenario=self.scene.index,bases={str(k):v for k,v in cmd.base.items()},garrison=cmd.garrison)
        if apply and not restore:self.seen['renbu']=self.renbu.report
        if self.battle_scale:self.seen['stat_scale']=self.battle_scale.settings
        if player is not None and self.player_combat.report:
            self.seen['player']=dict(self.player_combat.report,engaged=player.slot in cmd.battle.engaged)
            self.seen['player_manual']=self.manual.report
        if self.war and not restore:
            self.seen['war']=self.war.report
            # Use the same actual garrison/field contacts and short disengage
            # grace as downhill raids. A march order alone is not a fight.
            self.seen['fighting_bases']=sorted(self.confusion.downhill.fighting)
            self.seen['retreat_owners']=retreat_owners(self.scene,forts)
            if self.contact_idle.report:self.seen['officer_retries']=self.contact_idle.report
            if self.local_combat.stats:self.seen['combat_ai']=self.local_combat.report()
            self.seen['crowd_radius']=self.crowd_radius.report.copy()
            self.seen['postures']=self.postures.report
            self.seen['advisers']=self.adviser_clock.report
            self.seen.update(trap_eligibility=self.traps.options,trap_preparations=self.traps.report(),
                             trap_notices=self.traps.notices,trap_effects=self.traps.effects.report,
                             trap_flames=dict(self.flames.report))
            self.seen['base_recovery']=self.base_recovery.report
            self.seen['base_soldiers']=self.postures.base_soldiers
            if self.war.aid:self.seen['local_aid']=self.war.aid
        if self.confusion.script_contacts:
            self.seen['script_contacts']={i:v for i,v in self.confusion.script_contacts.items()
                if i not in self.march.guard_targets and i not in self.march.base_defenses}
        self.seen.update(field_soldiers=field_counts,supply=self.supply.report,token=self.confusion.token,confusion=self.confusion.report(),exposed=self.confusion.exposed,
                         stratagems=self.strategies.report(),stratagem_notice=self.strategies.notice,
                         stratagem_notices=self.strategies.notices,
                         betrayal=[vars(hit) for hit in self.betrayal.strikes],
                         discord_targets=cmd.discord_targets,
                         wall_posts=getattr(cmd,'wall_posts',{}),
                         recognition=self.confusion.recognition,surprise=self.confusion.surprise,
                         stones=self.confusion.stones.report,tempo=self.tempo_totals.copy(),
                         frontage={str(i):[round(n,3),round(self.combat.front[0][side,i],4)]
                                   for (side,i),n in self.combat.front[2].items()} if not restore else {},
                         skills=self.skills.report,skill_totals=self.skills.totals.copy(),
                         native_specials=self.special_totals.copy(),native_fire=self.fire.totals.copy(),
                         base_burns=self.fire.bases.report.copy(),indirect_hits=self.capped_hits.copy(),
                         stands=self.combat.stands.spent.copy(),
                         retreat_speed=self.march.report,retreat=self.withdrawals,retreat_preparing=waiting,
                         rear_guard=cmd.rear_guard,
                         retreat_defense_loss={i:round((1.-v)*100,2) for i,v in cmd.withdrawal_defense.items()},
                         concealed=self.concealed,random_spirit_removed=self.removed_spirit,
                         scenario_power=converted,edited_start=self.edited_start,
                         morale_recovery=self.morale_recovery.report(),morale_losses=self.morale_losses.report(),
                         hq_morale=self.hq_morale.report(),
                         redirected=redirected,soldier_shares=soldier_shares,
                         guard_orders=getattr(cmd,'guard_orders',{}),
                         guard_candidates=focus.guards if contact_gates is not None else None,
                         long_drive=focus.locked)
        if self.affiliations:
            counts=[0,0,0]
            for q in neutral.values():
                if 2<=q.owner<36 or q.owner in self.scene.extra:counts[2]+=soldier_count(q)
            for q in groups.values():
                if 2<=q.owner<36 or q.owner in self.scene.extra:
                    counts[self.affiliations.get(q.owner,q.team)]+=soldier_count(q)
            self.seen['command_soldiers']=counts
            # The native header has one 220-byte record per army.
            yellow=u(sg,92+220*2)
            self.seen['command_morale']=(*morale,yellow if yellow<=2000 else None)
        if apply and not restore:self.stream_context=(cmd,morale)
        return self.seen
    def owns_flag(self,key,sg):
        role,team,kind,n=key
        if kind=='protection':
            off=slots_tc.META+44*n
            if u(sg,off+12)!=n or u(sg,off+24)!=0 or u(sg,off+28)!=role:return False
            n=u(sg,off+20)
            if not 1<=n<300:return False
        if kind!='commander':
            off=0x5020+616*n
            if u(sg,off+24)!=n or u(sg,off+48)!=role or not u(sg,off+16)&1:return False
            n=u(sg,off+68)
            if not (2<=n<36 or n in self.scene.extra):return False
        elif u(sg,0x2b8+248*n+44)!=role:return False
        side=u(sg,0x2b8+248*n+40)
        return team==side or team==1 and side==2 and bool(u(sg,24)&4)
    def revert(self):
        if getattr(self,'native_discord',None):
            self.native_discord.clear(self.g)
        if not self.good():return
        self.player_combat.restore()
        self.flames.step(self,{})
        self.charge_guard.clear(self)
        self.supply.restore(self)
        self.tick(True,True)
        for slot,(ident,original,updated) in list(self.adjusted.items()):
            if original==updated:continue
            # A character can leave the simulation between ticks. Restore only if its
            # original slot identity, model and exact modified stats still match.
            j,k,role,owner,unit,side,model,mx=ident
            if (self.g.read(self.p+slots_tc.META+44*slot+12,20)==pack(slot,side,j,k,role)
                and self.g.read(self.a+728*slot,8)==pack(0x71f8a4)+model
                and self.g.read(self.a+728*slot+256,4)==F.pack(mx)):
                self.write('power',slot,updated,original)
        self.adjusted.clear()
        self.leader_stats.clear()
        self.named_stats.clear()
        self.member_stats.clear()
