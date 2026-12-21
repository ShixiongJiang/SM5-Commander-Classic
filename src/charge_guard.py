"""Suppress native contacts during 無雙 preparation and successful 勇 blocks.

Use only the game's data flags. Never replace an actor, motion or move table.
For the actual windup, the skip-contact flag belongs to animation 420. For
軍令 preparation during an unrelated motion, mark just the protected victim
in the attacker's two per-swing contact sets. A shared walk/idle animation
must never grant immunity to other users of the same model.
"""
from struct import Struct
from charge_player import player_charge
from balance import brace_chance,is_general,is_officer
from specialties import unrivalled_block

WORD=Struct('<I')
HEADER=Struct('<9I')
WINDUP=420
BLOCK=0x10
CONTACTS=(0,24)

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
            and word(ab,off+0x14c)==field.p+0x32200+44*slot)

def same_actor(field,row,motion,desc):
    slot,q,_,ident,_=row
    a=field.a+728*slot
    if not field.actor_ok(slot,q,ident):return False
    data=field.g.read(a+0x38,0x160-0x38)
    return (data and len(data)==0x128 and word(data,0)&0xffff==slot
            and word(data,0x20)==motion and not data[0xb0]&0x20
            and word(data,0x114)==field.p+0x32200+slot*44
            and word(data,0x124)==desc and 0<word(data,0xcc)<=word(data,0xc8))

class ChargeGuard:
    def __init__(self):
        self.windups=set()
        self.contacts=set()
        self.rolls={}
        self.pending=None

    @property
    def active(self):
        return bool(self.windups or self.contacts)

    def change(self,field,kind,address,old,bit):
        value=bytes([old[0]^bit])
        self.pending=(kind,address,old,value)
        try:return field.write(kind,address,old,value)
        finally:self.pending=None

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

    def mask(self,field,swing_key,j,keep):
        bit=1<<(j%8)
        marked=0
        for offset in CONTACTS:
            addr=swing_key[4]+offset+j//8
            key=(*swing_key,addr,bit)
            current=field.g.read(addr,1)
            if (not current or len(current)!=1 or not field.good()
                    or not self.same_swing(field,key)):continue
            keep.add(key)
            if not current[0]&bit and self.change(field,'charge_contact',addr,current,bit):
                self.contacts.add(key)
                marked+=1
        return marked==len(CONTACTS)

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
            hit=field.g.read(swing,48)
            if not hit or len(hit)!=48 or any(hit[o+j//8]&(1<<(j%8)) for o in CONTACTS):continue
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
            if self.same_swing(field,key):
                old=read(addr,1)
                if not old:continue
                if old[0]&bit and not self.change(field,'charge_contact',addr,old,bit):continue
            self.contacts.discard(key)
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
        if cmd is not None:self.brace(field,ab,rows,cmd,contacts)
        else:self.rolls.clear()
        self.clear(field,keep,contacts)
