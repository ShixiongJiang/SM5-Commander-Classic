"""Single-player follow camera, spatial listener and native fort HUD.

Only a verified live actor can supply camera coordinates. Its logical squad
can already supply the streaming centre before SM5 has allocated that actor.
"""
import actor_layout as slots_tc
import math
import struct
from battledata import pack
from balance import same_deputy_model
from combat import battle, ptr
from player_mobility import Player
from more_models import change
from follow_stream import Stream

# Supported Traditional Chinese PC camera layout, relative to the human actor.
FIELDS = (0x4140ab, 0x4140b9, 0x414173)
DEFAULT = (0x180, 0x188, 0x1d0)
STRIDE = 728
GAP = slots_tc.GAP

# Display and listener reads only. Player.identity() verifies one player
# and squad 0. The HUD indexes *squads*, while the listener uses *actors*.
HUD_NODE = 0x54b5fb
PLAYER_NODE = 0x5020 + 72
PREVIOUS_X, LISTENER = 0x59ec11, 0x59ec18
PLAYER_BODY = 0xe30


def hud_matches(game, node):
    # The native HUD takes the node through the map's region -> base lookup.
    # Leave its owner, effective HP calculation and leave timer intact.
    expected = (bytes.fromhex('8b068b0d94d4750069c0f80000008b84089c000000'
                              '8b0d90d4750069c0680200008b8408') + pack(node)
                + bytes.fromhex('69c04c0400000fb68408195b030032d283f814'))
    return game.read(0x54b5d7, len(expected)) == expected


def listener_matches(game, previous, body):
    # Single-player sound update calls listener 0. The first component of
    # previous position is read before the body pointer supplies Y/Z and XYZ.
    expected = (bytes.fromhex('a11cd5750085c07505a130d575008b40088bd169d2f0020000f30f108c02')
                + pack(previous) + b'\x8d\x84\x02' + pack(body)
                + bytes.fromhex('f30f1040140f5ac08d5814'))
    return (game.read(0x59a6d6, 7) == bytes.fromhex('33c9e803450000')
            and game.read(0x59ebf3, len(expected)) == expected)


def listener_ready(game, player, offset):
    # A streaming transition can briefly leave the model without motion history.
    if game.read(player.a-slots_tc.FIRST+8, 4) != pack(player.actor-PLAYER_BODY):
        return False
    history = game.read(player.actor+offset+0x190, 16)
    return len(history) == 16 and all(map(math.isfinite, struct.unpack('<4f', history)))


def matches(game, values):
    xy, zw, ground = values
    return (game.read(FIELDS[0]-4, 22) ==
            b'\xf3\x0f\x7e\x86'+pack(xy)+b'\x66\x0f\xd6\x44\x24\x18\xf3\x0f\x7e\x86'+pack(zw)
            and game.read(FIELDS[2]-4, 8) == b'\xf3\x0f\x10\x86'+pack(ground))


def formation(g, p, q):
    """The officer record survives recycling of its near-field model."""
    if q is None or not q.officer_alive or not 0 < q.slot < 300 or not 2 <= q.owner < 60:
        return
    group = p + 0x5020 + 616*q.slot
    raw = g.read(group, 84)
    if len(raw) != 84:
        return
    row = struct.unpack('<21I', raw)
    if (row[6:8] != (q.slot, q.sub) or row[17] != q.owner
            or row[12] != g.scene.models.get(q.role, q.role) or not row[4] & 1
            or not 0 < row[14] <= 1000 or row[20] & 7):
        return
    return row


def linked(g, p, q, row):
    if not 0 <= q.sub < 10 or not 0 < row[10] <= row[9] <= 30:
        return False
    x, y, z = struct.unpack('<3f', struct.pack('<3I', *row[:3]))
    if not (0 < x < 96000 and 0 < z < 96000 and -20000 < y < 40000):
        return False
    addr = p + 0x2b8 + 248*q.owner
    roster = g.read(addr, 220)
    if len(roster) != 220:
        return False
    words = struct.unpack('<55I', roster)
    return (words[8] == q.owner and words[10] == q.team and words[17] and not words[17] & 7
            and words[52:54] == (addr+188, 10) and q.sub < words[54] <= 10
            and struct.unpack_from('<H', roster, 188+2*q.sub)[0] == q.slot)


def subject(g, p, actors, q):
    """Reacquire loaded slot each sample. Neither roster index alone is stable."""
    row = formation(g, p, q)
    if row is None or not row[5] & 1 or not 0 < row[13] < slots_tc.COUNT:
        return
    group = p + 0x5020 + 616*q.slot
    slot = row[13]
    entry = p + slots_tc.META + 44*slot
    actor = actors + STRIDE*slot
    ident = g.read(entry+12, 32)
    body = g.read(actor, 336)
    if len(ident) != 32 or len(body) != 336:
        return
    n, team, unit, member, model, _, _, flags = struct.unpack('<8I', ident)
    if ((n, team, unit, member) != (slot, q.team, q.slot, 0) or flags & 1
            or not (model == row[12] or same_deputy_model(q.role, model))
            or body[:4] != pack(0x71f8a4) or body[0x14c:] != pack(entry)):
        return
    mx, hp = struct.unpack_from('<2f', body, 256)
    x, y, z, w = struct.unpack_from('<4f', body, 20)
    floor = g.read(actor+0x1d0, 4)
    if not (0 < hp <= mx <= 20000 and 0 < x < 96000 and 0 < z < 96000
            and -20000 < y < 40000 and math.isfinite(w) and len(floor) == 4
            and -20000 < struct.unpack('<f', floor)[0] < 40000):
        return
    if g.read(group+52, 4) == pack(slot) and g.read(entry+12, 20) == ident[:20]:
        return slot


class Camera:
    def __init__(self, game):
        self.game = game
        self.reason = '確認鏡頭'
        link = battle(game)
        if not link or link[0]+0x2b8 != game.roster or not matches(game, DEFAULT):
            raise ValueError('目前戰場不支援跟隨鏡頭')
        self.player = Player(game, link)
        self.identity = self.player.identity()
        if not self.identity:
            raise ValueError('請在單人戰鬥中使用跟隨')
        # A different HUD or sound mod must not disable the visual camera.
        self.defaults = dict(zip(FIELDS, DEFAULT))
        if hud_matches(game, PLAYER_NODE):
            self.defaults[HUD_NODE] = PLAYER_NODE
        if listener_matches(game, PLAYER_BODY+0x190, PLAYER_BODY):
            self.defaults[PREVIOUS_X] = PLAYER_BODY+0x190
            self.defaults[LISTENER] = PLAYER_BODY
        self.values = self.defaults.copy()
        self.stream = Stream(game, link[0])

    def restore_view(self):
        # Only restore values owned by this instance, even at battle teardown.
        for addr, default in self.defaults.items():
            old = self.values[addr]
            if old == default:
                continue
            raw = self.game.read(addr, 4)
            if len(raw) != 4:
                continue
            if raw == pack(old):
                if not change(self.game, addr, old, default):
                    continue
            self.values[addr] = default
        return self.values == self.defaults

    def targets(self, q, row, slot):
        g, current = self.game, self.values
        if not matches(g, (current[addr] for addr in FIELDS)):
            raise ValueError('其他鏡頭設定正在使用')
        offset = GAP + STRIDE*slot
        target = dict(zip(FIELDS, (offset+20, offset+28, offset+0x1d0)))
        if HUD_NODE in current:
            if not hud_matches(g, current[HUD_NODE]):
                raise ValueError('據點顯示設定已變更')
            node = row[18]
            base = g.read(self.player.p+0x35b19+0x44c*node, 1) if node < 128 else b''
            # Site 20 is the normal "outside" state and starts the native fade.
            valid = len(base) == 1 and base[0] <= 20
            target[HUD_NODE] = PLAYER_NODE + (616*q.slot if valid else 0)
        if LISTENER in current:
            if not listener_matches(g, current[PREVIOUS_X], current[LISTENER]):
                raise ValueError('戰場聲音設定已變更')
            body = PLAYER_BODY + (offset if listener_ready(g, self.player, offset) else 0)
            target[PREVIOUS_X] = body+0x190
            target[LISTENER] = body
        return target

    def restore(self):
        try:
            view = self.restore_view()
        finally:
            stream = self.stream.restore()
        return view and stream

    def close(self):
        if not self.restore() and not self.restore():
            raise ValueError('無法還原鏡頭，請重新啟動遊戲')

    def update(self, q):
        g, player = self.game, self.player
        if not player.good() or player.identity() != self.identity:
            self.close()
            raise ValueError('主角已變更，停止跟隨')
        ctrl = ptr(g, 0x75d484)
        view = ptr(g, ctrl+4) if ctrl >= 0x1000000 else 0
        self.reason = '等候一般鏡頭'
        if not (view >= 0x1000000 and ptr(g, ctrl) == 0x719d24 and ptr(g, view) == 0x719cf0
                and view == ptr(g, player.actor+0xa0) == ptr(g, 0x75d474)+0x38
                and g.read(ctrl+0x2c, 4) == pack(0)):
            self.close()
            return False
        row = formation(g, player.p, q)
        if row is None or (self.stream.supported and not linked(g, player.p, q, row)):
            self.reason = '等候武將資料'
            self.close()
            return False
        try:
            streaming = self.stream.select(q.slot)
            slot = subject(g, player.p, player.a, q)
            if slot is None:
                if streaming:
                    # A swap between samples can also mean a lost formation.
                    row = formation(g, player.p, q)
                    if row is None or not linked(g, player.p, q, row) or not player.good():
                        self.reason = '等候武將資料'
                        self.close()
                        return False
                # Keep requesting this formation even while its actor is absent.
                # Never follow the soldier who inherited the previous slot.
                if not self.restore_view() and not self.restore_view():
                    raise ValueError('無法還原鏡頭')
                self.reason = '載入附近部隊' if streaming else '無法遠距載入，等候靠近'
                return False
            self.reason = ''
            for addr, value in self.targets(q, row, slot).items():
                old = self.values[addr]
                if old == value:
                    continue
                if not change(g, addr, old, value):
                    # The write may have completed even if its verification
                    # read failed. Restore only if the new number is present.
                    if g.read(addr, 4) == pack(value):
                        self.values[addr] = value
                    raise ValueError('無法切換跟隨鏡頭')
                self.values[addr] = value
        except Exception:
            self.close()
            raise
        return True
