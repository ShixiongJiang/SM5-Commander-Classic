"""Suppress native contacts during 無雙 preparation and successful 勇 blocks.

Use only the game's data flags. Never replace an actor, motion or move table.
For the actual windup, the skip-contact flag belongs to animation 420. For
軍令 preparation during an unrelated motion, mark just the protected victim
in the attacker's two per-swing contact sets. A shared walk/idle animation
must never grant immunity to other users of the same model.
"""
from collections import namedtuple
from math import dist,isfinite
from struct import Struct
import actor_layout as layout
import contact_banks as banks
from charge_player import player_charge
from combat_horses import LINK,POSITION
from balance import brace_chance,is_general,is_officer
from specialties import unrivalled_block

WORD=Struct('<I')
HEADER=Struct('<9I')
PAIR=Struct('<ff')
WINDUP=420
BLOCK=0x10
PlayerHit=namedtuple('PlayerHit','actor identity motion desc swing source member stamp musou')

def contact_flags(motion,flags):
    """Return the contact kind only for a verified direct damage row.

    The TC banks use 0x2000 across the chain, finisher and mounted sets.
    Other special rows, preparation and non-contact effects stay excluded.
    The light-block and charge-immunity filters remain separate.
    """
    if flags&0x70 not in (0x10,0x40,0x50) or motion in (420,421):return
    if not flags&0x2000:return 'ordinary'
    if 389<=motion<=401 or motion==404 or 408<=motion<=410 or 448<=motion<=463:
        return 'musou'

def light_motion(motion):
    # Normal chains, running/jumping strikes and mounted regular blows in
    # the TC attack banks. Heavy variants reuse some IDs on other models,
    # so the attack flags are checked independently before making a roll.
    return 320<=motion<=338 or motion in (349,352,354,377,378,381,382,385,386,387)

def word(buf,off):
    return WORD.unpack_from(buf,off)[0]

def valid(p):
    return 0x1000000<=p<0x7ffe0000 and not p&3

def descriptor(g,p):
    if not valid(p):return
    raw=g.read(p,HEADER.size)
    if not raw or len(raw)!=HEADER.size:return
    vt,count,key,base,active,moves,attacks,_,_=HEADER.unpack(raw)
    if (vt!=0x71ffbc or count!=512 or active&255!=1 or not valid(base)
            or moves!=base+0x1820 or attacks!=moves+0x8020):return
    return raw,moves,attacks

def linked(field,ab,slot):
    off=slot*728
    return (word(ab,off+0x38)&0xffff==slot and not ab[off+0xe8]&0x20
            and word(ab,off+0x14c)==field.p+layout.META+44*slot)

def same_actor(field,row,motion,desc):
    slot,q,_,ident,_=row
    a=field.a+728*slot
    if not field.actor_ok(slot,q,ident):return False
    data=field.g.read(a+0x38,0x160-0x38)
    return (data and len(data)==0x128 and word(data,0)&0xffff==slot
            and word(data,0x20)==motion and not data[0xb0]&0x20
            and word(data,0x114)==field.p+layout.META+slot*44
            and word(data,0x124)==desc and 0<word(data,0xcc)<=word(data,0xc8))

def _player_stamp(field):
    # The middle word carries mutable flags. The actor ID and packed
    # movement key match the stamp used by Player.identity().
    data=field.g.read(field.a-layout.GAP+4,12)
    if data and len(data)==12 and data[4]&1 and any(data[:4]):
        return bytes(data[:4]+data[8:])

def player_contact(field,cmd,row,*,stamp=None,landed=False):
    """Require a personal lock before a roll. A landed sweep has its own victim bit."""
    slot,q,k,ident,_=row
    dst=getattr(cmd,'player_officer',None)
    if (not dst or dst.owner!=0 or dst.team!=0 or dst.actor!=0 or not is_general(dst)
            or not 1<=slot<layout.COUNT or q.team!=1 or not q.active&(1<<k)):return False
    read=field.g.read
    pool=field.ai-0x2d00+layout.AI
    # +76 is only a candidate. A squad order targeting P1 also says
    # nothing about which opponent a particular soldier is striking.
    npc=read(pool+144*slot,132)
    if (not npc or len(npc)!=132 or word(npc,128)&0x8000003!=3
            or npc[56:64]!=LINK.pack(slot,field.ai+176*q.slot)
            or read(pool+56,8)!=LINK.pack(0,field.ai+176*dst.slot)):return False
    lock=word(npc,72)
    if lock!=pool:
        # The engine can keep another soldier selected while the weapon
        # clips P1. Only a real hit marker may bypass the P1 lock check.
        offset=lock-pool
        if (not landed or not 0<offset<144*layout.COUNT or offset%144
                or offset==144*slot):return False
    body=read(field.a-layout.GAP,0x150)
    if (not body or len(body)!=0x150 or word(body,0)!=0x71fa64 or not body[8]&1
            or word(body,0x38)&0xffff or word(body,0x58)==WINDUP or body[0xe8]&0x20
            or word(body,0x14c)!=0x7b5898+0x7c):return False
    if stamp is not None and body[4:8]+body[12:16]!=stamp:return False
    maximum,hp=PAIR.unpack_from(body,0x100)
    pos=POSITION.unpack_from(npc)
    player=POSITION.unpack_from(body,20)
    if not 0<hp<=maximum<=20000 or any(not (0<x<96000 and 0<z<96000 and -20000<y<40000)
                                       for x,y,z in (pos,player)):return False
    reach=q.reach if landed else min(q.reach,400 if not k and is_general(q) else 800)
    if not 0<dist(pos,player)<=reach:return False
    actor=read(field.a+728*slot,0x150)
    if (not actor or len(actor)!=0x150 or word(actor,0x38)&0xffff!=slot or actor[0xe8]&0x20
            or word(actor,0x14c)!=field.p+layout.META+44*slot):return False
    mx,current=PAIR.unpack_from(actor,0x100)
    return (0<current<=mx==ident[-1] and field.actor_ok(slot,q,ident)
            and field.good() and cmd.player_valid())

def player_hit(field,cmd,row,ab):
    """One key per native P1 melee impact for settling observed HP loss.

    A live target lock alone does not prove a strike. Neither does a contact
    marked by this guard. Both native per-swing sets describe the same hit.
    """
    slot,old,k=row[:3]
    off=slot*728
    if not (1<=slot<layout.COUNT and old.team==1 and ab and len(ab)>=off+728):return
    motion=word(ab,off+0x58)
    if not 320<=motion<512 or motion==WINDUP:return
    swing=word(ab,off+0x34)
    desc=word(ab,off+0x15c)
    if not (valid(swing) and valid(desc) and linked(field,ab,slot)):return
    src=cmd.groups.get(old.slot)
    if not src or src.key!=old.key or src.team!=1:return
    key=(field.a+off,bytes(ab[off:off+8]),motion,desc,swing)
    guard=field.charge_guard
    base=banks.address(field.g.read,swing)
    if base is None:return
    if (guard.player_rolls.get((key,old.key,k))
            or any((*key,base+o,1) in guard.contacts for o in banks.offsets())):return
    hit=banks.sample(field.g.read,swing)
    if not hit or not any(hit[o]&1 for o in banks.offsets()):return
    table=descriptor(field.g,desc)
    if not table:return
    flags=field.g.read(table[2]+64*(motion-320),4)
    if not flags or len(flags)!=4:return
    kind=contact_flags(motion,word(flags,0))
    if kind is None:return
    stamp=_player_stamp(field)
    if not (stamp and player_contact(field,cmd,row,stamp=stamp,landed=True)
            and guard.same_swing(field,key)):return
    live=banks.sample(field.g.read,swing)
    if live and any(live[o]&1 for o in banks.offsets()):
        return PlayerHit(*key,old.key,k,stamp,kind=='musou')

class ChargeGuard:
    def __init__(self):
        self.windups=set()
        self.contacts=set()
        self.rolls={}
        self.player_rolls={}
        self.player_checks={}
        self.pending=None
        self.pending_swing=None

    @property
    def active(self):
        return bool(self.windups or self.contacts)

    def change(self,field,kind,address,old,bit,*,swing=None):
        value=bytes([old[0]^bit])
        self.pending_swing=swing
        self.pending=(kind,address,old,value)
        try:return field.write(kind,address,old,value)
        finally:self.pending=self.pending_swing=None

    def windup(self,field,desc,actor,row,keep):
        info=descriptor(field.g,desc)
        if not info:return False
        header,moves,_=info
        addr=moves+64*WINDUP
        data=field.g.read(addr,16)
        if not data or len(data)!=16:return False
        # Match the recorded windup signature, including the unused second
        # word. Never claim a pre-existing invincibility flag.
        if word(data,0)&~(BLOCK<<16)!=0x80000 or word(data,4):return False
        key=(desc,header,addr,data[4:])
        if row is None:
            if player_charge(field)!=(actor,desc):return False
        elif not same_actor(field,row,WINDUP,desc):return False
        if data[2]&BLOCK:
            keep.add(key)
            return True
        if (not field.good() or field.g.read(desc,len(header))!=header or
                field.g.read(addr,16)!=data):return False
        if self.change(field,'charge_motion',addr+2,data[2:3],BLOCK):
            self.windups.add(key)
            keep.add(key)
            return True
        return False

    def swings(self,field,ab,rows,victims,keep):
        for row in rows:
            slot,q=row[:2]
            off=728*slot
            motion=word(ab,off+0x58)
            swing=word(ab,off+0x34)
            if not (320<=motion<512 and valid(swing) and linked(field,ab,slot)):continue
            targets=[t for t in victims if t[1].team!=q.team]
            if not targets:continue
            desc=word(ab,off+0x15c)
            table=descriptor(field.g,desc)
            if not table:continue
            flags=field.g.read(table[2]+64*(motion-320),4)
            if not flags or len(flags)!=4:continue
            attack=word(flags,0)
            if attack&0x2000 or not attack&0x50:continue
            actor=field.a+off
            if not same_actor(field,row,motion,desc):continue
            for target in targets:
                j=target[0]
                if not same_actor(field,target,word(ab,728*j+0x58),word(ab,728*j+0x15c)):continue
                self.mask(field,(actor,ab[off:off+8],motion,desc,swing),j,keep)

    def mask(self,field,swing_key,j,keep,*,player=None):
        if not 0<=j<layout.COUNT:return False
        base=banks.address(field.g.read,swing_key[4])
        if base is None:return False
        bit=1<<(j%8)
        marked=0
        for offset in banks.offsets():
            addr=base+offset+j//8
            key=(*swing_key,addr,bit)
            current=field.g.read(addr,1)
            if not current or len(current)!=1:continue
            if player and not current[0]&bit:
                cmd,row,stamp=player
                if j!=0 or not player_contact(field,cmd,row,stamp=stamp):continue
            if not field.good() or not self.same_swing(field,key):continue
            keep.add(key)
            if not current[0]&bit and self.change(field,'charge_contact',addr,current,bit,swing=swing_key[4]):
                self.contacts.add(key)
                if player:self.player_checks[key]=(cmd.player_valid,stamp)
                marked+=1
        return marked==2

    @staticmethod
    def rendered(field,ab,rows):
        # Real actors use one decision path for the entire time they are
        # loaded, including the sample after the attacking motion ends.
        targets={}
        for row in rows:
            slot,q,k=row[:3]
            if (slot and not k and q.actor==slot and is_general(q) and brace_chance(q.role)
                    and linked(field,ab,slot) and valid(word(ab,728*slot+0x15c))):
                targets[q.slot]=row
        return targets

    def brace(self,field,ab,rows,cmd,keep):
        prior,self.rolls=self.rolls,{}
        targets=cmd.native_brace
        if not targets:return
        groups=cmd.groups
        battle=getattr(field.skills,'battle',None) or cmd.battle
        # A temporary change of squad AI target must not give the same
        # swing another chance. Keep only decisions, not contact bits,
        # while the same two actors are present but no longer locked.
        if prior:
            actors={slot:(old.key,k) for slot,old,k,*_ in rows}
            for pair,won in prior.items():
                key,attacker,k,j,defender,model=pair
                off=key[0]-field.a
                if (actors.get(off//728)==(attacker,k) and actors.get(j)==(defender,0)
                        and ab[off:off+8]==key[1] and ab[728*j:728*j+8]==model
                        and word(ab,off+0x58)==key[2] and word(ab,off+0x15c)==key[3]
                        and word(ab,off+0x34)==key[4]):
                    self.rolls[pair]=won
        options={}
        for row in rows:
            slot,old,k=row[:3]
            src=groups.get(old.slot)
            if not src or src.key!=old.key:continue
            target=targets.get(src.target)
            if target is None or not slot:continue
            j=target[0]
            dst=groups.get(src.target)
            if not dst or dst.key!=target[1].key or dst.actor!=j:continue
            off=slot*728
            motion=word(ab,off+0x58)
            swing=word(ab,off+0x34)
            if (not light_motion(motion) or not valid(swing) or src.team==dst.team
                    or dst.slot in field.skills.shield or dst.owner in cmd.withdrawing
                    or cmd.locked(dst) or (battle and dst.slot not in battle.active)
                    or not linked(field,ab,slot)):continue
            # Keep the very same direct attack links and squad weights as
            # remote combat. A grazing hit cannot confer blanket immunity.
            source=src.slot if not k and is_officer(src) else ('soldiers',src.slot)
            weight=cmd.escort_parts.get(dst.slot,{}).get(source,0.)
            if weight<=0:continue
            desc=word(ab,off+0x15c)
            key=(field.a+off,ab[off:off+8],motion,desc,swing)
            pair=(key,src.key,k,j,dst.key,ab[j*728:j*728+8])
            if pair in prior:
                if not prior[pair]:continue
            else:
                table=descriptor(field.g,desc)
                if not table:continue
                flags=field.g.read(table[2]+64*(motion-320),4)
                if not flags or len(flags)!=4 or word(flags,0)&0x2070!=0x10:continue
            if (not same_actor(field,row,motion,desc) or not self.same_swing(field,key)
                    or not same_actor(field,target,word(ab,728*j+0x58),word(ab,728*j+0x15c))):continue
            if pair in prior:
                self.mask(field,key,j,keep)
                continue
            self.rolls[pair]=False
            # Never claim an impact which has already been recorded by SM5.
            hit=banks.sample(field.g.read,swing)
            if not hit or any(hit[o+j//8]&(1<<(j%8)) for o in banks.offsets()):continue
            # One weight and one draw per attacking squad, but each soldier
            # has separate native contact sets for that same light volley.
            options.setdefault(dst.slot,{}).setdefault(source,(weight,[]))[1].append((pair,row))
        for victim,sources in options.items():
            dst=groups[victim]
            solo=field.combat.solo.get(victim)
            bonus=unrivalled_block(solo[0]) if solo else 0.
            dodge=min(.24,battle.get(dst,'evade')/100.) if battle else 0.
            parts={source:v[0] for source,v in sources.items()}
            selected=field.combat.select_block(dst,parts,groups,True,dodge,bonus,before_contact=True)
            totals=field.tempo_totals
            totals['brace_windows']=totals.get('brace_windows',0)+1
            for source in selected:
                for pair,row in sources[source][1]:
                    key,_,_,j,_,_=pair
                    if (not same_actor(field,row,key[2],key[3]) or not field.officer_ok(dst)
                            or not same_actor(field,targets[victim],word(ab,728*j+0x58),word(ab,728*j+0x15c))):continue
                    self.rolls[pair]=True
                    # An armed swing may still miss. Never report it as damage
                    # absorbed or count it twice when SM5 refreshes its mask.
                    if self.mask(field,key,j,keep):
                        totals['brace_masks']=totals.get('brace_masks',0)+1

    def player_brace(self,field,ab,rows,cmd,keep):
        # P1 has no NPC post-hit pass. Combine evasion and 勇 here, before
        # contact, and keep both wins and misses for the life of each swing.
        prior,self.player_rolls=self.player_rolls,{}
        dst=getattr(cmd,'player_officer',None)
        ready=dst and is_general(dst) and cmd.player_damage
        if ready:
            battle=cmd.battle
            ready=(dst.owner not in cmd.withdrawing and not cmd.locked(dst)
                   and (not battle or dst.slot in battle.active))
        if not ready and not prior:return
        stamp=None
        sources={}
        for row in rows:
            slot,old,k,_,stats=row
            if not slot or old.team!=1:continue
            off=slot*728
            motion=word(ab,off+0x58)
            if not light_motion(motion):continue
            swing=word(ab,off+0x34)
            desc=word(ab,off+0x15c)
            key=(field.a+off,bytes(ab[off:off+8]),motion,desc,swing)
            pair=(key,old.key,k)
            if pair in prior:self.player_rolls[pair]=prior[pair]
            if not ready or prior.get(pair) is False:continue
            if stamp is None:
                stamp=_player_stamp(field)
                if not stamp:
                    ready=False
                    continue
            if pair in prior and prior[pair]!=(dst.key,stamp):continue
            src=cmd.groups.get(old.slot)
            if (not src or src.key!=old.key or src.team!=1 or not valid(swing)
                    or not linked(field,ab,slot) or not player_contact(field,cmd,row,stamp=stamp)
                    or not self.same_swing(field,key)):continue
            table=descriptor(field.g,desc)
            if not table:continue
            flags=field.g.read(table[2]+64*(motion-320),4)
            if not flags or len(flags)!=4 or word(flags,0)&0x2070!=0x10:continue
            if pair in prior:
                self.mask(field,key,0,keep,player=(cmd,row,stamp))
                continue
            # Do not acquire a partially marked native contact later on.
            self.player_rolls[pair]=False
            hit=banks.sample(field.g.read,swing)
            if not hit or any(hit[o]&1 for o in banks.offsets()):continue
            # With no P1 escort_parts entry, weight only the actual locked
            # actors by their attack. Followers of a squad share one draw.
            attack=PAIR.unpack(stats)[0]
            if not isfinite(attack) or attack<=0:continue
            source=src.slot if not k and is_officer(src) else ('soldiers',src.slot)
            part=sources.setdefault(source,[0.,[]])
            part[0]+=attack
            part[1].append((pair,row))
        if not sources:return
        bonus=unrivalled_block(cmd.player_solo[0]) if cmd.player_solo else 0.
        dodge=min(.24,battle.get(dst,'evade')/100.) if battle else 0.
        if not bonus and not dodge and not brace_chance(dst.role):return
        parts={source:v[0] for source,v in sources.items()}
        selected=field.combat.select_block(dst,parts,cmd.groups,True,dodge,bonus)
        # None is a successful evasion of the whole light volley.
        for source in (sources if selected is None else selected):
            for pair,row in sources[source][1]:
                self.player_rolls[pair]=(dst.key,stamp)
                self.mask(field,pair[0],0,keep,player=(cmd,row,stamp))

    @staticmethod
    def same_swing(field,key):
        actor,model,motion,desc,swing=key[:5]
        read=field.g.read
        return (read(actor,8)==model and read(actor+0x58,4)==WORD.pack(motion)
                and read(actor+0x15c,4)==WORD.pack(desc)
                and read(actor+0x34,4)==WORD.pack(swing)
                and read(swing+0x70,4)==WORD.pack(actor))

    def clear(self,field,windups=(),contacts=()):
        # A different swing owns its own hit history. Never change it, even
        # if the game has recycled the same attack object or actor slot.
        if not self.active or not field.good():return
        read=field.g.read
        for key in tuple(self.contacts):
            if key in contacts:continue
            addr,bit=key[-2:]
            check=self.player_checks.get(key)
            if ((not check or (_player_stamp(field)==check[1] and check[0]())) and self.same_swing(field,key)
                    and banks.owns(read,key[4],addr,bit)):
                old=read(addr,1)
                if not old:continue
                if old[0]&bit and not self.change(field,'charge_contact',addr,old,bit,swing=key[4]):continue
            self.contacts.discard(key)
            self.player_checks.pop(key,None)
        for key in tuple(self.windups):
            if key in windups:continue
            desc,header,addr,tail=key
            raw=read(desc,len(header))
            if not raw or len(raw)!=len(header):continue
            if raw==header:
                now=read(addr,16)
                if not now or len(now)!=16:continue
                if now[4:]==tail and now[2]&BLOCK:
                    if not self.change(field,'charge_motion',addr+2,now[2:3],BLOCK):continue
            self.windups.discard(key)

    def update(self,field,ab,rows,shield,cmd=None):
        keep=set()
        contacts=set()
        player=player_charge(field)
        if player:self.windup(field,player[1],player[0],None,keep)
        if shield:
            victims=[]
            for row in rows:
                slot,q,k=row[:3]
                if k or q.slot not in shield or q.actor!=slot or not linked(field,ab,slot):continue
                if not field.officer_ok(q):continue
                if word(ab,slot*728+0x58)==WINDUP:
                    desc=word(ab,slot*728+0x15c)
                    if self.windup(field,desc,field.a+slot*728,row,keep):continue
                victims.append(row)
            if victims:self.swings(field,ab,rows,victims,contacts)
        if cmd is not None:
            self.brace(field,ab,rows,cmd,contacts)
            self.player_brace(field,ab,rows,cmd,contacts)
        else:
            self.rolls.clear()
            self.player_rolls.clear()
        self.clear(field,keep,contacts)
