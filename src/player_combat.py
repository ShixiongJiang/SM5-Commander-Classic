"""Human officer stats. Keep P1 out of NPC input, cast and damage simulation.

SM5 loads the player into a separate body. The formation's model 465 and
slot-zero targeting records are handles, never sources of combat stats.
"""
from dataclasses import dataclass
from math import isfinite
import struct

from balance import Command, is_officer, normalized
from combat_rules import Group, NEUTRAL_SPIRIT, actor_power, native_finish
from officer_baseline import native_baseline
from player_exchange import NativeAllowance, PlayerExchange, incoming_multiplier
from skills import Tactics
from specialties import LastStand, challengers
from supply_field import player_post
import player_options

POWER=struct.Struct('<ff')
LIFE=struct.Struct('<fff')
WORD=struct.Struct('<I')
ROLE=0x7b5898+0x8c

@dataclass(frozen=True)
class HumanOfficer(Group):
    human=True
    company:frozenset=frozenset()
    world_y:float|None=None
    # Preserve the verified native command seat separately. The surrogate
    # owner 0 must never take over a scripted role solely by sharing a name.
    command_seat:int|None=None


def passive_tactics(player,scene,groups,*args,**kwargs):
    """Resolve nearby and conditional effects once, before the NPC cast loop."""
    if player is None:return Tactics(scene,groups,*args,**kwargs)
    view=groups.copy()
    view[player.slot]=player
    t=Tactics(scene,view,*args,**kwargs)
    # Base occupancy and passive contact use the complete field snapshot.
    t.passive_groups=view
    # The native character owns its input. Reactions and friendly support
    # use the private view without creating another AI caster.
    t.groups=groups
    t.passive_generals=tuple(t.generals)
    t.generals.remove(player)
    t.members.pop((player.team,player.owner),None)
    return t


def command_snapshot(player,scene,groups,*args,**kwargs):
    if player is None:return Command(scene,groups,*args,**kwargs)
    view=groups.copy()
    view[player.slot]=player
    cmd=Command(scene,view,*args,**kwargs)
    cmd.player_officer=player
    cmd.player_solo=challengers(view,cmd).get(player.slot)
    # Retain passive stat tables and verified attachment relationships only.
    cmd.groups=groups
    cmd.officers.pop(player.owner,None)
    return cmd


def scaled(cmd,q,base,core,morale):
    mods=cmd.actor(q,0,q.role)
    if core is not None:mods=normalized(mods,*core)
    power=actor_power(cmd,q,mods,q.role,True,(base.attack,base.defense),morale)
    return base.hp*mods.durability,POWER.pack(*power)


def support_report(cmd,q):
    """One verified tick. Percentages before the caps, separate from hit sharing."""
    nearby=cmd.nearby[q.slot]
    source=cmd.groups.get(cmd.sources.get(q.slot))
    attack,defense={},{}
    cmd.inspiration(q,details=attack)
    cmd.inspiration(q,True,details=defense)
    return dict(allied_soldiers=nearby.allies,enemy_soldiers=nearby.enemies,
                charm_role=source.role if source else None,
                traits=getattr(getattr(cmd.tactics,'gold',None),'changes',{}).get(q.slot,{}),
                attack=attack,defense=defense,
                target=q.target,spirit=q.spirit,
                officer_frontage=(cmd.attacker_scales or {}).get(q.slot,(1.,1.))[0],
                terrain=cmd.line.get(q.slot,(1.,))[0],
                formation_guard=cmd.formation_guard.get(q.slot,0.))


def resize(raw,maximum):
    """Keep actual and trailing HUD fractions separate, including on restore."""
    mx,hp,bar=LIFE.unpack(raw)
    if not (0<hp<=mx<=20000 and 0<=bar<=mx*1.1 and 1<=maximum<=20000):return
    maximum=struct.unpack('<f',struct.pack('<f',maximum))[0]
    if maximum==mx and hp>=1.:return raw
    current,follow=hp*maximum/mx,bar*maximum/mx
    # As for NPC officers, sub-one positive HP must remain hittable.
    # Real zero was rejected above. Do not advance a normal trailing bar.
    if current<1.:current,follow=1.,max(1.,follow)
    return LIFE.pack(maximum,current,follow)


class PlayerCombat:
    def __init__(self):
        self.key=self.base=self.saved_power=self.saved_max=self.last=None
        self.battle_scale=None
        self.player=None
        self.damage=player_options.load().damage
        self.stands=LastStand()
        self.report=None
        self.contacts=set()
        self.pending={}
        self.exchange=PlayerExchange()
        self.incoming=NativeAllowance()

    def valid(self):
        if not self.key or not self.player:return False
        pl=self.player
        stamp,role,owner,j=self.key
        try:
            flag=pl.g.read(pl.actor+0xe8,1)
            return (flag and len(flag)==1 and not flag[0]&0x20 and pl.g.scene is pl.scene and pl.identity()==stamp
                    and pl.observer.proxy()==(owner,j) and pl.g.read(ROLE,4)==WORD.pack(role))
        except (OSError,struct.error):return False

    def sample(self,field,sg,tg,groups):
        self.report=None
        try:
            q=self._sample(field,sg,tg,groups)
        except (OSError,struct.error):
            q=None
        if q is None:self.last=None
        return q

    def _sample(self,field,sg,tg,groups):
        post=player_post(field,sg)
        if post is None or post.role not in field.core:return
        if self.player is None:
            from player_mobility import Player
            self.player=Player(field.g,(field.p,field.a))
        pl=self.player
        if pl.scene is not field.scene or pl.g.scene is not field.scene:return
        pair=pl.observer.proxy()
        if not pair or pair[0]!=post.unit:return
        owner,j=pair
        a=0x5020+616*j
        b=0x2b8+248*owner
        if (not sg[a+16]&1 or sg[a+80]&7 or sg[b+68]&7
                or WORD.unpack_from(sg,a+68)[0]!=owner):return
        stamp=pl.identity()
        body=pl.g.read(pl.actor,0x150)
        if (not stamp or not body or len(body)!=0x150 or body[4:8]+body[12:16]!=stamp
                or body[0xe8]&0x20 or pl.g.read(ROLE,4)!=WORD.pack(post.role)):return
        mx,hp,bar=LIFE.unpack_from(body,256)
        x,world_y,z=LIFE.unpack_from(body,20)
        # Native groups use map-relative height (often zero after moving).
        # Compare like coordinates for auras and use body height for contacts.
        y=struct.unpack_from('<f',sg,a+4)[0]
        spirit=WORD.unpack_from(sg,b+84)[0]
        kind=WORD.unpack_from(sg,a+44)[0]
        if not (0<hp<=mx<=20000 and 0<=bar<=mx*1.1 and 0<x<96000 and 0<z<96000
                and -20000<y<40000 and -20000<world_y<40000 and spirit<=4 and kind<29):return
        # A native officer replaced by the player can leave a nonzero
        # proxy in collect(). Only remove that exact role-465 placeholder.
        if j in groups and (groups[j].role!=465 or groups[j].owner!=owner):return
        key=stamp,post.role,owner,j
        if key!=self.key or self.battle_scale is not field.battle_scale:
            base=(field.battle_scale.base(post.role,True) if field.battle_scale
                  else native_baseline(pl.g,post.role))
            if not base:return
            if key!=self.key:self.saved_power=self.saved_max=None
            self.key,self.base=key,base
            self.battle_scale=field.battle_scale
            self.last=None
            self.contacts.clear()
            self.pending.clear()
            self.incoming=NativeAllowance()
            self.stands=LastStand()
        groups.pop(j,None)
        # Read a real combat lock. Proximity alone never invents a duel.
        off=176*j
        dest=WORD.unpack_from(tg,off+136)[0]-field.ai
        valid_lock=(WORD.unpack_from(tg,off+120)[0]==j and 0<=dest<len(tg)
                    and not dest%176 and tg[off+152]&1)
        target=dest//176 if valid_lock else -1
        if target not in groups or groups[target].team==0:target=-1
        node=WORD.unpack_from(sg,a+72)[0]
        company=frozenset(i for i,parent in getattr(pl.scene,'linked',{}).items()
                          if parent==0 and i in pl.scene.extra and i in pl.scene.roster and pl.scene.escorts.get(i)==0
                          and any(q.owner==i and q.team==0 and not q.sub and q.count
                                  and q.role==pl.scene.roster[i][12] for q in groups.values()))
        ratio=hp*1000./mx
        return HumanOfficer(j,0,0,post.role,0,min(spirit,NEUTRAL_SPIRIT),x,y,z,1,1,target,
                            field.ranges[kind],True,max(1,round(ratio)),0,1,kind,observed=ratio,
                            yaw=struct.unpack_from('<f',sg,a+32)[0],node=node if 0<node<128 else 0,
                            company=company,world_y=world_y,command_seat=owner)

    def _write(self,offset,before,after):
        if before==after:return True
        from player_guard import put
        pl=self.player
        addr=pl.actor+offset
        return (self.valid() and pl.g.read(addr,len(before))==before and put(pl.g,addr,after))

    def apply(self,field,cmd,morale,frame,rows,sg,ab,settled,hit_pulses=None):
        q=cmd.player_officer
        if not self.valid():return
        pl=self.player
        stats=pl.g.read(pl.actor+256,56)
        if not stats or len(stats)!=56:return
        life,current=stats[:12],stats[48:]
        core=None if self.battle_scale else field.core[q.role]
        maximum,power=scaled(cmd,q,self.base,core,morale)
        updated=resize(life,maximum)
        if updated is None or not all(1<=n and isfinite(n) for n in POWER.unpack(current)+POWER.unpack(power)):return
        # Never bootstrap from a previous multiplier. Keep native originals
        # per field, so a refresh of only attack cannot contaminate defense.
        raw=POWER.unpack(current)
        if self.saved_power:
            original,previous=self.saved_power
            raw=tuple(o if v==p else v for o,p,v in zip(original,previous,raw))
        if not self._write(304,current,power):return
        self.saved_power=raw,POWER.unpack(power)
        if not self._write(256,life,updated):return
        mx,hp,bar=LIFE.unpack(updated)
        before=LIFE.unpack(life)[0]
        native=self.saved_max[0] if self.saved_max and before==self.saved_max[1] else before
        self.saved_max=native,mx
        prior=self.last
        self.last=frame,mx,hp
        self.report=dict(frame=frame,role=q.role,slot=q.slot,maximum=mx,hp=hp,attack=self.saved_power[1][0],
                         defense=self.saved_power[1][1],damage=self.damage,
                         support=support_report(cmd,q))
        if not self.damage:return
        from charge_guard import player_hit
        hits={key:r for r in rows if r[1].team!=q.team and (key:=player_hit(field,cmd,r,ab))}
        fresh=hits.keys()-self.contacts
        self.contacts=set(hits)
        if (not prior or not 0<frame-prior[0]<=120 or prior[1]!=mx
                or before!=mx or native_finish(hp*1000/mx) or hp>prior[2]):
            self.pending.clear()
            return
        # Contact flags can be read just before the body HP is committed.
        # Only bridge a still-verified swing, never an old or spent marker.
        pending={key:start for key,start in self.pending.items() if key in hits and 0<=frame-start<=4}
        if hp==prior[2]:
            pending.update(dict.fromkeys(fresh,frame))
            self.pending=pending
            return
        fresh.update(pending)
        self.pending.clear()
        if not fresh:return
        # A change in maximum, a healing item or a distant unrelated hit
        # cannot debit the escort. Only settle a real, surviving contact.
        parts={}
        for key in fresh:
            _,src,k,_,raw=hits[key]
            slot=src.slot if not k and is_officer(src) else ('soldiers',src.slot)
            parts[slot]=parts.get(slot,0.)+POWER.unpack(raw)[0]
        cmd.escort_parts[q.slot]=parts
        unit=mx/1000.
        loss=(prior[2]-hp)/unit
        musou=any(key.musou for key in fresh)
        sources=[cmd.groups[hits[key][1].slot] for key in fresh]
        price=self.incoming.price(frame,cmd,morale,q,sources,prior[2]/unit,hp/unit,mx,self.key,self.stands,
                                  musou=musou)
        if price is not None:
            value,parts=price
            if parts or musou:cmd.escort_parts[q.slot]=parts
            target=value*unit
        else:
            # No active attacker qualified for the measured exchange.
            guard=cmd.battle.get(q,'guard')
            if q.slot in cmd.battle.stands:
                guard=max(guard,self.stands.protect(frame,q,cmd.battle,prior[2]/unit,True,True))
            kept=cmd.guard(q)*(1.-min(65,guard)/100.)*(1.-cmd.formation_guard.get(q.slot,0.))
            if cmd.player_solo:kept/=cmd.player_solo[2]
            kept*=incoming_multiplier(field,cmd,rows,ab,hits,fresh,prior[2]/unit)
            target=prior[2]-max(1.,loss*unit*kept)
        target=max(11.*unit,target)
        if target<hp:
            new=LIFE.pack(mx,target,bar)
            if not self._write(256,updated,new):return
            updated=new
            _,hp,bar=LIFE.unpack(new)
            self.last=frame,mx,hp
            self.report['hp']=hp
        # Escort payment applies to the settled loss above one actor HP.
        refundable=max(0.,(prior[2]-hp-1.)/unit)
        if not refundable:return
        def credit(amount):
            nonlocal updated,hp,bar
            target=min(prior[2]-1.,hp+amount*unit)
            new=LIFE.pack(mx,target,max(bar,target))
            value=LIFE.unpack(new)[1]
            if value<=hp or not self._write(256,updated,new):return
            saved=(value-hp)/unit
            updated=new
            _,hp,bar=LIFE.unpack(new)
            self.last=frame,mx,hp
            self.report['hp']=hp
            return saved
        if target>hp and not credit(min(refundable,(target-hp)/unit)):return
        if not q.company:return
        from troop_payment import settle_player
        return settle_player(field,cmd,sg,ab,rows,settled,(prior[2]-hp)/unit,unit,credit,hit_pulses=hit_pulses)

    def restore(self):
        if not self.valid():return
        pl=self.player
        if self.saved_power:
            old,last=self.saved_power
            raw=pl.g.read(pl.actor+304,8)
            if raw and len(raw)==8:
                values=[o if v==p else v for o,p,v in zip(old,last,POWER.unpack(raw))]
                self._write(304,raw,POWER.pack(*values))
        if self.saved_max:
            old,last=self.saved_max
            raw=pl.g.read(pl.actor+256,12)
            if raw and len(raw)==12 and LIFE.unpack(raw)[0]==last:
                new=resize(raw,old)
                if new:self._write(256,raw,new)
        self.saved_max=self.saved_power=self.last=None
