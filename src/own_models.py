"""Native bodies, motions and weapons for added officers.

SM5 first lists every unit type of a stage and only a moment later loads one
body for each. In that gap the body reference of an added officer's stand-in
is pointed at the officer's own body. A stage has 41 body entries (72 with
more_models.py), 108 costume entries and a list of 84 body and army colour
pairs for everything on the field, so the count is taken from the game's own
list and only as many officers are changed as still fit, up to 20 officers
with their own body in one battle. After loading, each reference is compared
with what the game holds and put back if the body is not there. All are put
back when the battle is gone. Shared bodies and these late-loaded bodies
both use the real officer's movement and weapon family when the stage's
separate staging lists have room. The launcher may already have paired a
shared body. These pairs need no writes. An edited NPC can borrow a complete
ordinary or Musou outfit, only for this stage. Only a verified NPC or its
real stand-in indexes the native table, never a virtual role or player slot.

Each value is compared with the stock one before it is written. No code,
file or archive is edited. An empty file named own-models.off beside this
one turns it off.
"""
import actor_layout as slots_tc
import struct,json,time,traceback
from collections import Counter
from campaign import HERE,INDEX,identify,read_record,scenes,pack,name
from deployment import BODY_IDS,BODY_ORIGINAL,OWN_LIMIT as LIMIT,model_space as space,atomic
from officer_edits import look as edited_look
from orders import log
from more_models import capacity,ENTRIES,MORE,ANIM_OWNER,NORMAL_ANIM
import siege
import more_models

TABLE,ROW,COUNT=0x76bc88,72,467
BODIES,BODY_TAG,BODY_FILES=0x768688,0x71fee0,933
SKINS,SKIN_SLOTS=0x76869c,108
PAIRS=84                      # one entry for each body and army colour, players included
KITS=0x7686d0                 # weapon models, loaded after the last body
MOVES,MOVE_TAG=0x7686b0,0x71ff6c
WEAPON_PARTS=0x768720         # pointer to 174 native grade rows, 16 bytes apiece
ROLES=0x71bb8                 # list, capacity, count and flag, then the list itself
STATE=0x7b5898
FRAME=0x768110
MOUNTS=range(60,65)           # loaded for every stage
SHARED_SKINS=16               # costumes of mounts and common props, same in every recorded stage
SPARE,SPARE_SKINS,SPARE_PAIRS=1,4,1   # entries left unused
MOTIONS,WEAPONS,VOICES=30,27,24
STOCK_LIMITS=(MOTIONS,WEAPONS)
# Budget only the slots proven available in this particular game process.
# The expanded loader and the larger animation pool must both be ready.
# The temporary lists are smaller than the final caches. NPC weapons use
# the first grade on stand-ins. Each human uses a motion slot but no NPC
# weapon slot. One spare motion can be made by sharing the two ordinary
# foot troop sets. Set 50 covers every one of 48's 130 active actions.
# Never fold cavalry, archers, weapons or officers into a foot troop set.
FOOT={r+shift for r in (352,354,366,367) for shift in (0,30,60,90)}
ORDINARY={pack(b,w,w) for b,w in ((41,41),(42,42),(43,43),(44,44),(45,41),(45,46),(46,41))}

# Shared animation banks on this edition. Rounded-up KiB of clips
# including their 16-byte headers. Charge each shared bank just once.
BANKS=(({7,40},3462),({15,38},4780),({17,25,32,45},4808),({18,26,31},3729),
       ({19,21,24,27,33},3948),({20,23,28,30},4626),({22,29,36},4200),({34,37,46},4583))

def motion_bytes(motions):
    # Mandatory motion 56, and room for the player's extra motion (Xiao Qiao).
    active=motions|{39,56}
    base=sum(INDEX[1190+i][0] for i in active)
    return base+7*1024**2+1024*sum(k for keys,k in BANKS if keys & active)

def motion_room(motions,limits):
    return (len(motions)<=limits[0] and (limits==STOCK_LIMITS or
            motion_bytes(motions)<=125*1024**2))

def key(table,role,off):
    return struct.unpack_from('<I',table,ROW*role+off)[0]

def equipment(table,role):
    return table[ROW*role+16:ROW*role+24]

def appearance(table,role):
    return table[ROW*role+12:ROW*role+24]

def original_look(stock,role):
    # The archive can already have a launcher-assigned body on these four
    # rows. A selection of the original generic must never follow that alias.
    if role in BODY_IDS:
        body=BODY_ORIGINAL[role]
        family=41 if role==182 else body
        return pack(body,family,family)
    return appearance(stock,role)

def outfit(stock,look):
    """Only known, complete stock triples. Xiao Qiao uses motion 47."""
    if type(look)!=int or not 0<=look<326 or key(stock,look,0)!=look:return
    desired=original_look(stock,look)
    if look<41:
        if desired!=pack(look,47 if look==39 else look,look):return
        if not all(INDEX[1005+2*look+i][0] for i in (0,1)):return
    elif desired not in ORDINARY:return
    body,motion,_=struct.unpack('<3I',desired)
    if INDEX[BODY_FILES+body][0] and INDEX[1190+motion][0]:return desired

def custom_looks(sc,stock):
    """Bindings from the verified active snapshot, independent of editor changes."""
    custom=getattr(sc,'custom',None)
    if not isinstance(custom,dict) or len(stock)!=COUNT*ROW:return {}
    aliases=getattr(sc,'aliases',{})
    rows=getattr(sc,'rows',None)
    actors=[a for row in rows for a in row[12::2]] if rows is not None else None
    result={}
    for role,doc in custom.items():
        if type(role)!=int or role<4000 or not isinstance(doc,dict):continue
        alias,look=sc.models.get(role),edited_look(role)
        if look is None:look=doc.get('look')
        if (type(alias)!=int or not 41<=alias<326 or aliases.get(alias)!=role or
                list(sc.models.values()).count(alias)!=1 or
                actors is not None and actors.count(alias)!=1):continue
        if (key(stock,alias,0)!=alias or
                appearance(stock,alias)!=original_look(stock,alias) or
                appearance(stock,alias) not in ORDINARY):continue
        desired=outfit(stock,look)
        if desired:result[alias]=(desired,str(doc.get('name') or role))
    return result

def outfit_requests(sc,stock):
    result=custom_looks(sc,stock)
    if len(stock)!=COUNT*ROW:return result
    # Only an NPC listed exactly once in the verified script is eligible.
    # Foreign per-stage proxies must not inherit edits to the borrowed ID.
    actors=Counter(a for row in getattr(sc,'rows',None) or () for a in row[12::2])
    aliases=getattr(sc,'aliases',{})
    models=getattr(sc,'models',{})
    for alias,n in actors.items():
        if type(alias)!=int or not 0<=alias<326 or n!=1:continue
        role=aliases.get(alias,alias)
        if type(role)!=int or not 0<=role<326:continue
        look=edited_look(role)
        if look is None or look==role:continue
        if alias in aliases:
            if (not 0<=role<41<=alias or models.get(role)!=alias or
                    list(models.values()).count(alias)!=1 or actors[role]):continue
            # Shared slots may already have a launcher-provided body or kit.
            if appearance(stock,alias) not in ORDINARY and (
                    alias not in BODY_IDS or key(stock,alias,12)!=role or
                    equipment(stock,alias) not in (original_look(stock,alias)[4:],equipment(stock,role))):continue
        elif (role in models or alias in models.values() or
                appearance(stock,alias)!=outfit(stock,alias)):continue
        desired=outfit(stock,look)
        if desired and key(stock,alias,0)==alias:result[alias]=(desired,name(role))
    return result

def weapon_key(role,family,grades):
    # Ordinary stand-ins (including those wearing a Musou outfit) use the
    # first grade. Direct Musou NPCs keep the grade chosen for their slot.
    return 3*family+(grades.get(role,0) if role<41 else 0)

def custom_plan(table,units,players,slots,weapons_used,requests,grades,baseline,limits=STOCK_LIMITS):
    """Reserve complete outfits without displacing the normal roster.

    Keep the old resources in the budget, including rarer generic variants.
    Multiple officers can share a look. Count a body once, its army colours
    separately. A Musou body uses its first costume for every army colour.
    """
    present={r for r,_ in units}
    users=set(range(465,465+players))
    if any(key(table,r,16)>=65 for r in users):return {}
    weapon_cap=limits[1]
    listed={(key(table,r,12),v) for r,v in units if key(table,r,12)<72}
    skins={(b,0 if b<41 else v) for b,v in listed}
    bodies={b for b,_ in listed}|set(MOUNTS)|{key(table,r,12) for r in users if key(table,r,12)<72}
    motions={key(table,r,16) for r in present|users if key(table,r,16)<65}
    weapons={weapon_key(r,key(table,r,20),grades) for r in present if key(table,r,20)<58}
    if len(weapons)!=weapons_used:return {}
    specials={b for b,_ in listed if b<41}
    picked={}
    for alias,(desired,_) in requests.items():
        if (alias not in present or key(table,alias,0)!=alias or
                appearance(table,alias)!=baseline[alias] or
                appearance(table,alias)==desired):continue
        body,motion,family=struct.unpack('<3I',desired)
        colors={(body,v) for r,v in units if r==alias}
        costumes={(b,0 if b<41 else v) for b,v in colors}
        weapon=weapon_key(alias,family,grades)
        if (len(bodies|{body})>slots-SPARE or len(listed|colors)+players>PAIRS-SPARE_PAIRS
                or body<41 and len(specials|{body})>LIMIT
                or len(skins|costumes)+SHARED_SKINS>SKIN_SLOTS-SPARE_SKINS
                or not motion_room(motions|{motion},limits) or len(weapons|{weapon})>weapon_cap):continue
        bodies.add(body)
        if body<41:specials.add(body)
        listed.update(colors)
        skins.update(costumes)
        motions.add(motion)
        weapons.add(weapon)
        picked[alias]=desired
    return picked

def company_priority(sc):
    """Real officer IDs from verified P1 attachments, in deployment order.

    A crowded map can put several of them in a borrowed row. The player
    descriptor itself (465) does not list the soldiers or their leaders.
    """
    roster=getattr(sc,'roster',{})
    ranks={}
    for child,parent in getattr(sc,'linked',{}).items():
        if parent!=0:continue
        for role in roster.get(child,())[12::2]:
            if 0<=role<41 and role in sc.models:
                ranks.setdefault(role,len(ranks))
    return ranks

def gear_plan(table,stock,units,players,counts,pairs,priority=None,limits=STOCK_LIMITS):
    """Select complete motion/weapon pairs using the exact stage roster."""
    present={r for r,_ in units}
    users=set(range(465,465+players))
    if any(key(table,r,16)>=65 for r in users):return {},set()
    motions={key(table,r,16) for r in present|users if key(table,r,16)<65}
    families={key(table,r,20) for r in present}
    move_cap,weapon_cap=limits
    weapons=counts[1]
    picked={}
    foot=set()
    if len(motions)!=counts[0] or len(motions)>move_cap or weapons>weapon_cap:return picked,foot
    # Reserve complete motion/weapon sets for player companions first.
    # Keep pre-paired kits intact and use the old order for all other NPCs.
    rank=priority or {}
    for alias,role in sorted(pairs.items(),key=lambda pair:(rank.get(pair[1],len(rank)),pair[1])):
        if alias not in present or role in present or not 0<=role<41<=alias<326:continue
        if (key(table,alias,0)!=alias or key(table,alias,12)!=role or
                key(stock,role,0)!=role or key(stock,role,12)!=role or
                equipment(table,alias)!=equipment(stock,alias) or
                equipment(table,role)!=equipment(stock,role)):continue
        motion,family=struct.unpack('<II',equipment(stock,role))
        if (family!=role or motion>=65 or not INDEX[1190+motion][0] or
                equipment(stock,alias)==equipment(stock,role)):continue
        # Preserve the original equipment as a usable fallback. The four
        # generic families are also used by the normal support squads.
        if not 41<=key(stock,alias,16)<65 or not 41<=key(stock,alias,20)<58:continue
        if family not in families and weapons>=weapon_cap:continue
        if motion not in motions and not motion_room(motions|{motion},limits):
            if not {48,50}<=motions:continue
            group={r for r in present if key(table,r,16)==48}
            if not group or not group<=FOOT or any(
                    key(stock,r,20)!=47 or equipment(table,r)!=equipment(stock,r) or
                    key(stock,r,16)!=48 or key(table,r,0)!=key(stock,r,0) for r in group):continue
            if not motion_room((motions-{48})|{motion},limits):continue
            foot=group
            motions.remove(48)
        motions.add(motion)
        weapons+=int(family not in families)
        families.add(family)
        picked[alias]=role
    return picked,foot

def loaded_keys(g,base,tag,slots):
    head=g.read(base,16)
    if len(head)!=16:return
    signature,cap,n,at=struct.unpack('<4I',head)
    if signature!=tag or cap!=slots or not 0<n<=slots or not 0x1000000<=at<0x7fff0000:return
    data=g.read(at,12*slots)
    if len(data)!=12*slots or g.read(base,16)!=head:return
    keys={k for ptr,k,size in struct.iter_unpack('<3I',data)
          if 0x1000000<=ptr<0x7fff0000 and size&0x7fffffff}
    if len(keys)==n:return keys

def loaded_gear(g):
    moves=loaded_keys(g,MOVES,MOVE_TAG,34)
    parts=loaded_keys(g,KITS,BODY_TAG,195)
    ptr=siege.u32(g,WEAPON_PARTS)
    if moves is None or parts is None or not 0x1000000<=ptr<0x7fff0000:return
    table=g.read(ptr,174*16)
    if len(table)!=174*16 or siege.u32(g,WEAPON_PARTS)!=ptr:return
    # The loader visits both hands for every weapon, including paired blades.
    weapons=set()
    for weapon in range(174):
        hands={k for k in table[weapon*16:weapon*16+2] if k<192}
        if hands and hands<=parts:weapons.add(weapon)
    return moves,weapons

def weapon_grades(g,p):
    data=g.read(p+0x71b68,80)
    if len(data)!=80:return
    ten=struct.unpack('<20i',data)
    grades={r:v for r,v in zip(ten[::2],ten[1::2]) if 0<=r<41}
    if all(0<=v<=2 for v in grades.values()):return grades

def survey(g,p,grades=None):
    """What the stage is about to load, read from the game's own unit list."""
    head=g.read(p+ROLES,12)
    if len(head)!=12:return
    at,cap,n=struct.unpack('<3I',head)
    players=siege.u32(g,STATE+0x1f0)
    if at!=p+ROLES+16 or cap!=COUNT or not 0<n<=COUNT or not 1<=players<=2:return
    raw,table=g.read(at,4*n),g.read(TABLE,ROW*COUNT)
    if len(raw)!=4*n or len(table)!=ROW*COUNT:return
    units=[(e&0xffff,e>>16&0xff) for e in struct.unpack('<%dI'%n,raw)]
    if any(r>=COUNT for r,_ in units):return
    def key(r,off):return struct.unpack_from('<I',table,r*ROW+off)[0]
    # The game lists each body once for each army colour, then the players.
    # It loads one costume for each pair. A Musou body always takes its first.
    listed={(key(r,12),v) for r,v in units if key(r,12)<72}
    pairs={(b,0 if b<41 else v) for b,v in listed}
    here=[r for r,_ in units]+list(range(465,465+players))
    bodies={b for b,_ in pairs}|set(MOUNTS)|{key(r,12) for r in here[n:] if key(r,12)<72}
    grade=weapon_grades(g,p)
    if grade is None:return
    if grades is not None:grades.update(grade)
    weapons={weapon_key(r,key(r,20),grade) for r,_ in units if key(r,20)<58}
    lists=(len({key(r,16) for r in here if key(r,16)<65}),len({w for w in weapons if w<174}),
           len({key(r,8) for r,_ in units if key(r,8)<54}))
    return units,table,bodies,len(pairs)+SHARED_SKINS,lists,len(listed)+players

class OwnModels:
    def __init__(self):
        self.stock=read_record(8)
        self.set={}            # stand-in -> (stock body, officer), written by this helper
        self.armed={}          # stand-in -> officer for a changed motion and weapon pair
        self.created={}        # NPC -> exact 12-byte outfit installed for this stage
        self.before={}         # includes any normal launcher and added-officer pairing
        self.known={(a,desired) for sc in scenes().values()
                    for a,(desired,_) in outfit_requests(sc,self.stock).items()}
        self.enabled=bool(self.known) or any(sc.models for sc in scenes().values())
        self.foot=set()
        self.stage=None
        self.verify=None
        self.kit_waiting=False
        self.fresh=True        # look once for references an earlier helper left
        self.told=None         # one line for each load
        self.checked=False     # loaded bodies compared and counted for this load
        self.quiet=self.wait=0.
    def cell(self,alias):return TABLE+alias*ROW+12
    def usual(self,alias):
        # Stand-ins are never among the four staged in the archive, so the
        # archive holds the game's own value for their row.
        return struct.unpack_from('<2I',self.stock,alias*ROW)[0]==alias and struct.unpack_from('<I',self.stock,alias*ROW+12)[0]
    def change(self,g,r,off,old,new):
        at=TABLE+r*ROW+off
        return siege.static(g,at,len(old)) and siege.put(g,at,old,new)
    def undo(self,g,alias):
        role=self.armed[alias]
        old=equipment(self.stock,role)
        found=g.read(self.cell(alias)+4,8)
        if len(found)!=8 or (found==old and not self.change(g,alias,16,old,equipment(self.stock,alias))):
            return False
        del self.armed[alias]
        return True
    def undo_foot(self,g):
        for r in sorted(self.foot):
            found=g.read(self.cell(r)+4,4)
            if len(found)==4 and (found!=pack(50) or self.change(g,r,16,pack(50),pack(48))):
                self.foot.remove(r)
    def undo_created(self,g,alias):
        desired=self.created[alias]
        found=g.read(TABLE+ROW*alias,24)
        if len(found)!=24:return
        if (found[:4]!=pack(alias) or found[12:]!=desired or
                self.change(g,alias,12,desired,self.before[alias])):
            del self.created[alias]
            del self.before[alias]
    def reset_gear(self,g):
        for alias in list(self.created):self.undo_created(g,alias)
        if self.created:return False
        for alias in list(self.armed):self.undo(g,alias)
        if not self.armed and not self.created:self.undo_foot(g)
        self.stage=self.verify=None
        return not self.armed and not self.foot and not self.created
    def restore(self,g,keep=()):
        for alias,(body,role) in list(self.set.items()):
            if alias in keep:continue
            at=self.cell(alias)
            if g.read(at,4)==pack(role) and not (siege.static(g,at,4) and siege.put(g,at,pack(role),pack(body))):continue
            del self.set[alias]
    def adopt(self,g,requests):
        # References left by an earlier helper of this session belong to this one now.
        table=g.read(TABLE,ROW*COUNT)
        if len(table)!=ROW*COUNT or len(self.stock)!=ROW*COUNT:return
        known=self.known|{(a,desired) for a,(desired,_) in requests.items()}
        for alias in range(326):
            current=appearance(table,alias)
            if (current!=appearance(self.stock,alias) and (alias,current) in known
                    and key(table,alias,0)==alias):
                self.created[alias]=current
                self.before[alias]=appearance(self.stock,alias)
                continue
            if alias<41:continue
            now,usual=(struct.unpack_from('<I',t,alias*ROW+12)[0] for t in (table,self.stock))
            if now>=41 or key(table,alias,0)!=alias:continue
            if alias not in BODY_IDS and 41<=usual<72:self.set[alias]=(usual,now)
            elif alias not in BODY_IDS or usual!=now:continue
            if key(self.stock,alias,16)>=41 and equipment(table,alias)==equipment(self.stock,now):
                self.armed[alias]=now
        if self.armed or self.created:
            for r in FOOT:
                if equipment(self.stock,r)==pack(48,47) and equipment(table,r)==pack(50,47):
                    self.foot.add(r)
    def equip(self,g,p,sc,pairs,found,still,requests,priority):
        units=found[0]
        players=siege.u32(g,STATE+0x1f0)
        if players not in (1,2) or len(self.stock)!=ROW*COUNT:return
        table=g.read(TABLE,ROW*COUNT)
        if len(table)!=ROW*COUNT or table[465*ROW:]!=found[1][465*ROW:]:return
        roster=g.read(p+ROLES,16+len(units)*4)
        if (len(roster)!=16+len(units)*4 or roster[:12]!=pack(p+ROLES+16,COUNT,len(units)) or
                [(n&65535,n>>16&255) for n, in struct.iter_unpack('<I',roster[16:])]!=units):return
        # On 201 the player roster is present several polls before the
        # animation pool starts. The body has already been installed. Keep
        # the descriptor eligible for another pre-load poll until size is known.
        if more_models.kit_pending(g):
            self.kit_waiting=True
            return
        limits=more_models.kit_capacity(g)
        def safe():
            return (still() and g.read(p+ROLES,len(roster))==roster and
                    siege.u32(g,STATE+0x1f0)==players and
                    g.read(TABLE+465*ROW,2*ROW)==table[465*ROW:]
                    and (limits==STOCK_LIMITS or more_models.kit_capacity(g)==limits))
        # Catch a late helper or a disabled extension. On the crowded 201
        # siege roster keep the launcher's pre-paired kit but avoid adding
        # two large banks to the stock animation region. Count player slots.
        owner=siege.u32(g,ANIM_OWNER)
        limited=(sc.index in (201,202) and found[4][0]>=28 and
                 0x1000000<=owner<0x7fff0000 and siege.u32(g,owner+12)==NORMAL_ANIM-64)
        if limited:
            log(f'Officer kits {sc.index}: original 95 MiB animation pool, keeping stock NPC pairs for player room')
            picked,foot={},set()
        else:
            picked,foot=gear_plan(table,self.stock,units,players,found[4],pairs,priority,limits)
        # A full roster must never need the extra slot until every affected
        # foot troop has switched. A read or write fault rolls back the set.
        for r in sorted(foot):
            if not safe():return
            if not self.change(g,r,16,pack(48,47),pack(50,47)):
                if still():self.undo_foot(g)
                return
            self.foot.add(r)
        for alias,role in picked.items():
            if not safe():return
            if (g.read(self.cell(alias),4)!=pack(role) or
                    not self.change(g,alias,16,equipment(self.stock,alias),equipment(self.stock,role))):
                if still():self.reset_gear(g)
                return
            self.armed[alias]=role
        if requests and not limited:
            # Count the roster again with the ordinary assignments already
            # present. Only a complete body/motion/weapon triple is written.
            grades={}
            staged=survey(g,p,grades)
            if not staged or staged[0]!=units or not safe():return
            # An added named officer might have just received its own
            # complete kit. Keep that as the fallback, not the generic row.
            baseline={}
            for a in requests:
                body=pack(self.set[a][1]) if a in self.set else appearance(self.stock,a)[:4]
                baseline[a]=body+equipment(self.stock,self.armed.get(a,a))
            outfits=custom_plan(staged[1],units,players,capacity(g),staged[4][1],requests,grades,baseline,limits)
            for alias,desired in outfits.items():
                if not safe():return
                if (g.read(TABLE+alias*ROW,4)!=pack(alias) or
                        not self.change(g,alias,12,baseline[alias],desired)):
                    if still():self.reset_gear(g)
                    return
                self.created[alias]=desired
                self.before[alias]=baseline[alias]
            present={r for r,_ in units}
            fallback=[label for a,(desired,label) in requests.items()
                      if a not in present or key(staged[1],a,0)!=a or g.read(self.cell(a),12)!=desired]
            log(f'Created outfits {sc.index} paired {len(requests)-len(fallback)}/{len(requests)}'
                +(', fallback '+', '.join(fallback) if fallback else ''))
        self.stage=(p,sc.index,players,tuple(units),table[465*ROW:])
        pairs={a:r for a,r in pairs.items() if a not in self.created}
        self.verify=(sc.index,dict(pairs),dict(requests))
        if not pairs:return
        fallback=[name(role) for alias,role in pairs.items() if
                  g.read(self.cell(alias),12)!=self.stock[role*ROW+12:role*ROW+24]]
        if priority:
            ready=[name(role) for alias,role in pairs.items() if role in priority
                   and g.read(self.cell(alias),12)==appearance(self.stock,role)]
            log(f'Player company kits {sc.index} paired {ready}')
        log(f'Officer kits {sc.index} paired {len(pairs)-len(fallback)}/{len(pairs)}'
            +(' (shared infantry motion)' if self.foot else '')
            +(f' (expanded slots {limits[0]} motions, {limits[1]} weapons)' if limits!=STOCK_LIMITS else '')
            +(', fallback '+', '.join(fallback) if fallback else ''))
    def verify_gear(self,g):
        if not self.verify or not siege.u32(g,FRAME):return
        index,pairs,requests=self.verify
        loaded=loaded_gear(g)
        bodies=None
        if requests:
            slots=siege.u32(g,BODIES+4)
            if slots in (ENTRIES,MORE):bodies=loaded_keys(g,BODIES,BODY_TAG,slots)
        if not loaded or requests and bodies is None:
            if siege.u32(g,FRAME)>120:
                self.verify=None
                log(f'Officer kits {index} could not verify motion and weapon caches')
            return
        moves,weapons=loaded
        if requests:
            grades=weapon_grades(g,siege.u32(g,0x75d490))
            if grades is None:return
            def held(alias,raw):
                body,move,weapon=struct.unpack('<3I',raw)
                return body in bodies and move in moves and weapon_key(alias,weapon,grades) in weapons
            missing=[]
            for alias,(desired,label) in requests.items():
                observed=g.read(TABLE+alias*ROW,24)
                if len(observed)!=24:return
                if observed[:4]==pack(alias) and observed[12:]==desired and held(alias,desired):continue
                missing.append(label)
                if alias in self.created and observed[12:]==desired and held(alias,self.before[alias]):
                    self.undo_created(g,alias)
            log(f'Created outfits {index} resources verified {len(requests)-len(missing)}/{len(requests)}'
                +(', missing '+', '.join(missing) if missing else ''))
            if not pairs:
                self.verify=None
                return
        missing=[]
        for alias,role in pairs.items():
            motion,family=struct.unpack('<II',equipment(self.stock,role))
            observed=g.read(self.cell(alias),12)
            if len(observed)!=12:return
            if motion in moves and 3*family in weapons and observed==pack(role,motion,family):continue
            missing.append(name(role))
            # If the loader read the old entry, only return to a pair
            # proven resident. Never select missing or half-loaded assets.
            if (alias in self.armed and observed==pack(role,motion,family) and
                    key(self.stock,alias,16) in moves and 3*key(self.stock,alias,20) in weapons):
                self.undo(g,alias)
        self.verify=None
        log(f'Officer kits {index} motion and weapon resources verified {len(pairs)-len(missing)}/{len(pairs)}'
            +(', missing '+', '.join(missing) if missing else ''))
    def poll(self,g):
        # Never let a reading fault reach the combat loop.
        self.kit_waiting=False
        try:self.step(g)
        except Exception:
            if time.monotonic()>=self.quiet:
                self.quiet=time.monotonic()+30.
                log('Own models paused. '+traceback.format_exc())
    def step(self,g):
        now=time.monotonic()
        if now<self.wait:return
        head=g.read(BODIES,16)
        if len(head)!=16:return
        tag,slots,held,at=struct.unpack('<4I',head)
        if tag!=BODY_TAG:return
        empty=not slots and not held and not at
        if not empty and self.checked:
            # A battle with its bodies counted. Look again twice a second for its end.
            self.wait=now+.5
            self.verify_gear(g)
            return
        raw=g.read(0x75d490,12)
        p,state,a=struct.unpack('<3I',raw) if len(raw)==12 else (0,0,0)
        sc=identify(g,p+slots_tc.STAGE) if p>=0x1000000 and a==p-slots_tc.BEFORE and state==STATE else None
        off=(HERE/'own-models.off').exists() or (HERE/'combat.off').exists()
        wanted={alias:role for role,alias in sc.models.items()
                if 0<=role<41 and alias not in BODY_IDS} if sc and not off else {}
        pairs={a:r for r,a in sc.models.items() if 0<=r<41<=a<326 and
               getattr(sc,'aliases',{}).get(a)==r} if sc and not off else {}
        requests=outfit_requests(sc,self.stock) if sc and not off else {}
        if not empty:
            # Bodies are loading or loaded. Only fall back if a required
            # resource turned out not to be there.
            if sc and not self.checked and held and (siege.u32(g,KITS+8) or siege.u32(g,FRAME)):
                self.check(g,sc,slots,held,at)
                if self.checked and (pairs or requests):
                    if not self.verify:self.verify=(sc.index,pairs,requests)
                    self.verify_gear(g)
            return
        if self.checked:self.stage=None
        self.checked=False
        if self.fresh:
            self.fresh=False
            self.adopt(g,requests)
        opening=bool(sc) and g.read(FRAME,4)==pack(0) and g.read(p+0x35194,4)==pack(slots_tc.COUNT)
        if not opening or not (wanted or pairs or requests):
            if not self.reset_gear(g):return
            self.restore(g)
            self.told=None
            return
        # Unwind outfit overlays before removing the named NPC body beneath
        # them, even when changing stages without an intermediate menu tick.
        if self.created and (not self.stage or self.stage[:2]!=(p,sc.index)):
            if not self.reset_gear(g):return
        self.restore(g,{alias for alias,(_,role) in self.set.items() if wanted.get(alias)==role})
        found=survey(g,p)
        if not found:return
        if self.stage!=(p,sc.index,siege.u32(g,STATE+0x1f0),tuple(found[0]),found[1][465*ROW:]):
            if self.armed or self.foot or self.created:
                if not self.reset_gear(g):return
                found=survey(g,p)
                if not found:return
            self.stage=None
        units,table,bodies,skins,lists,listed=found
        present={r for r,_ in units}
        rest=[(alias,role) for alias,role in wanted.items() if alias in present and alias not in self.set]
        priority=company_priority(sc)
        if priority:rest.sort(key=lambda pair:priority.get(pair[1],len(priority)))
        own=len({struct.unpack_from('<I',table,r*ROW+12)[0] for r in present}&set(range(41)))
        slots=capacity(g)      # what the table will be given when it is set up
        room=min(slots-SPARE-len(bodies),SKIN_SLOTS-SPARE_SKINS-skins,PAIRS-SPARE_PAIRS-listed,LIMIT-own)
        def still():
            return (g.read(BODIES,16)==head and g.read(0x75d490,12)==raw and g.read(FRAME,4)==pack(0)
                    and g.read(p+0x35194,4)==pack(slots_tc.COUNT) and g.read(p+slots_tc.STAGE,92)==sc.raw[:92])
        done=[]
        for alias,role in rest[:max(0,room)]:
            body=self.usual(alias)
            at=self.cell(alias)
            if (not 0<=role<41 or not body or not 41<=body<72 or not INDEX[BODY_FILES+role][0]
                    or table[alias*ROW:alias*ROW+4]!=pack(alias) or not siege.static(g,at,4) or not still()):continue
            if siege.put(g,at,pack(body),pack(role)):
                self.set[alias]=(body,role)
                done.append(role)
        if self.stage is None and (present.intersection(pairs) or present.intersection(requests)):
            self.equip(g,p,sc,pairs,found,still,requests,priority)
        state=(sc.index,tuple(sorted(self.set)),len(rest)-len(done))
        if state!=self.told and (rest or self.set):
            self.told=state
            left=[name(role) for alias,role in rest if alias not in self.set]
            log(f'Own models {sc.index} {sc.title}: own body set for {len(self.set)} of {len(self.set)+len(left)} added officers '
                +str([name(role) for _,role in self.set.values()])
                +(f', general body kept for {left}' if left else '')
                +f'. Bodies {len(bodies)+len(done)}/{slots}, costumes {skins+len(done)}/{SKIN_SLOTS}, '
                +f'body and colour pairs {listed+len(done)}/{PAIRS}, officers with their own body {own+len(done)}/{LIMIT}')
            use=((len(bodies)+len(done),slots),(listed+len(done),PAIRS),*zip(lists,(*more_models.kit_capacity(g),VOICES)))
            over=[f'{label} {n}/{limit}' for label,(n,limit) in zip(('bodies','body and colour pairs','motion sets','weapons','voices'),use) if n>limit]
            if over:
                log(f'Own models {sc.index}: this stage asks for more than the game holds. '+', '.join(over)
                    +'. Remove an added officer or squad type from this script.')
    def check(self,g,sc,slots,held,at):
        rows=g.read(at,12*slots) if slots in (ENTRIES,MORE) and 0x1000000<=at<0x7fff0000 else b''
        if len(rows)!=12*slots or g.read(BODIES,16)!=pack(BODY_TAG,slots,held,at):return
        cells=struct.unpack('<%dI'%(3*slots),rows)
        loaded={key for data,key in zip(cells[::3],cells[1::3]) if data and key<72}
        missing=[]
        for alias,(body,role) in list(self.set.items()):
            if role in loaded or g.read(self.cell(alias),4)!=pack(role):continue
            # The game read the row before it was changed. Its stock body is loaded.
            missing.append(name(role))
            if alias in self.armed and not self.undo(g,alias):continue
            if siege.static(g,self.cell(alias),4) and siege.put(g,self.cell(alias),pack(role),pack(body)):del self.set[alias]
        self.checked=True
        if self.set or missing:
            log(f'Own models {sc.index} verified {len(self.set)}/{len(self.set)+len(missing)}'
                +(' not loaded, general body kept: '+', '.join(missing) if missing else '')
                +f'. Bodies in use {held}/{slots}')
        try:
            # Room for further officers in this script, by the tightest of the three counts.
            found=survey(g,siege.u32(g,0x75d490))
            free=slots-held-SPARE
            if found:
                units,table=found[:2]
                own=len({struct.unpack_from('<I',table,r*ROW+12)[0] for r,_ in units}&set(range(41)))
                free=min(free,SKIN_SLOTS-SPARE_SKINS-found[3],PAIRS-SPARE_PAIRS-found[5],LIMIT-own)
            path=space()
            seen=json.loads(path.read_text('utf8')) if path.exists() else {}
            seen[str(sc.index)]=dict(free=max(0,free),own=len(loaded&set(range(41))),time=time.strftime('%Y-%m-%d %H:%M'))
            atomic(path,json.dumps(seen).encode('utf8'))
        except (OSError,ValueError,TypeError):pass
