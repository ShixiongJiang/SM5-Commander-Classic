"""Temporary directed targets for 離間 on the original TC actor selector.

Keep faction, hit eligibility and payment separate. Only target selection
sees this table. The normal collision mask still rejects friendly damage,
which is already settled once through Betrayal for both camera states.
"""
from hashlib import sha256
from struct import Struct, pack

from contact_idle import discord_pair, player_seats_clear
from more_models import replace_idle_routine
from musou_damage import menu
from player_guard import private_data, put
from stratagems import followers

START, STOP = 0x476bd0, 0x476fa0
STOCK = 'fd7ef2509c6a4c46fa00d0732a579bde8c3bbf07a8d407de571f68d4c3d7eb3a'
import actor_layout as _actors
if _actors.EXPANDED:
    STOCK = '0f270a90caaae98f702c66d0b02e69d7356f6feb897830738321a914121341cf'
ENTRY = Struct('<4I')
EMPTY = bytes(300 * ENTRY.size)
BLOCKED = 0xffffffff
WINDOW = 12
# nasm -f bin tests/native_discord.asm. Only the two indicated spans move.
_TAG = pack('<I',0x12340000)
_FIRST = bytes.fromhex(
    'e87201000051eb428b473c85c074328b487881f92c0100007327c1e10481c1000034123901'
    '751a8b15108176002b51083b510c730c8b563c3b51040f94c0c2040089f0e9a7fdffff9090')
_SECOND = bytes.fromhex(
    'e815000000d95c2418f30f1044241c0f57c9f30f10542418eb460f1045000f100b0fc6c0880fc6c9880f5a'
    'c00f5ac9660f5cc1660f59c00f12c8f20f58c1660f5ac0660f7ec050e836e0f8ff59c3909090909090909090909090909090')
_CALL = b'\xe8'+pack('<i',0x476da9-0x476bfb)


def code(stock, mail):
    if (not stock or sha256(stock).hexdigest()!=STOCK or not mail
            or mail%4096 or not 0x1000000<=mail<0x7fff0000):
        return
    buf = bytearray(stock)
    buf[0x476bf6-START:0x476bfb-START] = _CALL
    buf[0x476da1-START:0x476deb-START] = _FIRST.replace(_TAG,pack('<I',mail))
    buf[0x476efe-START:0x476f5b-START] = _SECOND
    return bytes(buf)


def table(field, frame, groups, cmd, players):
    """Bind only live directional pairs from this tick's paid contact plan."""
    data = bytearray(EMPTY)
    attached = followers(field.scene)
    active = {i:r for i,r in cmd.controls.items() if r['kind']=='離間'
              and i not in players and r['start']<=frame<r['end']}
    if not active:
        return EMPTY
    for j,q in groups.items():
        if not 0<j<300 or not q.active or not q.count or q.owner in players:
            continue
        owner = attached.get(q.owner,q.owner)
        effect = active.get(owner)
        dest = groups.get(cmd.discord_targets.get(j))
        receiver = BLOCKED
        if (dest and dest.active and 0<dest.slot<300 and dest.owner not in players
                and discord_pair(field,cmd,q,dest,frame)
                and player_seats_clear(field.g.read,cmd,q,dest)):
            effect = effect or active.get(attached.get(dest.owner,dest.owner))
            receiver = field.ai + dest.slot*176
        # Units moving towards their assigned ally may not resume attacking
        # the original enemy while they wait for that ally to load.
        if not effect or owner in players or not 2<=owner<80:
            continue
        ENTRY.pack_into(data,j*ENTRY.size,field.ai+j*176,receiver,frame,
                        min(WINDOW,effect['end']-frame))
    return bytes(data)


class NativeDiscord:
    def __init__(self):
        self.stock = self.mail = self.installed = None
        self.enabled = self.idle = self.pending = self.warning = False
        self.next_check = 0.

    def poll(self, game, enabled, now):
        if self.enabled==enabled or now<self.next_check:
            return
        self.next_check = now+.1
        try:
            prior, self.idle = self.idle, menu(game)
            if not prior or not self.idle:
                return
            current = game.read(START,STOP-START)
            if enabled and current and sha256(current).hexdigest()==STOCK:
                self.stock = current
                self.mail = self.mail or private_data(game,len(EMPTY))
                self.installed = code(current,self.mail)
                if (self.installed and put(game,self.mail,EMPTY)
                        and replace_idle_routine(game,START,current,self.installed,menu)):
                    self.enabled = True
                    self.warning = self.pending = False
                    return 'Native 離間 targeting enabled'
            elif not enabled and current==self.installed and self.stock:
                self.clear(game)
                if replace_idle_routine(game,START,current,self.stock,menu):
                    self.enabled = False
                    return 'Native 離間 targeting removed'
        except (OSError, ValueError, OverflowError):
            self.idle = False
        if not self.warning:
            self.warning = True
            return 'Native 離間 targeting unchanged. Could not validate the idle TC game.'

    def clear(self, game):
        if self.pending and put(game,self.mail,EMPTY):
            self.pending = False

    def step(self, field, frame, groups, cmd, players):
        if not self.enabled:
            return
        if not any(r['kind']=='離間' for r in cmd.controls.values()):
            self.clear(field.g)
            return
        data = table(field,frame,groups,cmd,players)
        game = field.g
        if data==EMPTY or not field.good() or game.read(0x75d498,4)!=pack('<I',field.ai-0x2d00):
            self.clear(game)
            return
        self.pending = True
        # A failed refresh must not leave a stale target. The native side
        # independently rejects rewound, expired and reused squad pointers.
        if not put(game,self.mail,data):
            self.clear(game)
