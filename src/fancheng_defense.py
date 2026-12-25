"""Keep the Fan Castle garrison inside the ramparts until 水攻 resolves in 231.

Only the starting position determines membership, including delayed spawns.
Ordinary defense, engagement, in-castle movement and skills remain available.
No gate state, flood condition, wall collision or deployment is changed.
"""
import actor_layout as slots_tc
from struct import unpack_from

# Terrain 12. Outer gates connect 34–109 and 36–110. Include the tower,
# overhead passages and parapets so a walk on the wall remains a legal order.
CASTLE = frozenset((8, 9, 10, 11, *range(37, 48), 56, *range(58, 73),
                    *range(83, 87), *range(89, 99), *range(100, 105),
                    107, 109, 110, 119, 120, 121))
XU_HUANG = 19  # officer identity, independent of slot and appearance
RESOLVED = (1 << 27) | (1 << 28) | (1 << 33)
REASON = '水攻成敗未定，樊城守軍須留在城內（徐晃除外）'


def inside(scene, point):
    if not isinstance(point, (tuple, list)) or len(point) != 2:
        return False
    x, z = point
    return (0 <= x < 96 and 0 <= z < 96 and scene.grid[int(z)*96+int(x)] in CASTLE)


def starting_guards(scene):
    if getattr(scene, 'index', None) != 231:
        return {}
    roster = scene.roster
    attached = {**getattr(scene, 'escorts', {}), **getattr(scene, 'linked', {})}
    guards = {}
    for i, row in roster.items():
        lead = roster.get(attached.get(i), row)
        if (2 <= i < 60 and row[1] == lead[1] == 1 and XU_HUANG not in (row[12], lead[12])
                and inside(scene, (lead[9]/10, lead[10]/10))):
            guards[i] = row[12]
    return guards


def resolution(game, stage, scene):
    """Read the same engine event latch in the panel and combat processes."""
    read = game.read
    raw = read(0x75d550, 4)
    if not raw or len(raw) != 4:
        return None
    manager = int.from_bytes(raw, 'little')
    if not (0x100000 < manager < 0xffffe000 and
            read(manager + 0x1b00, 4) == (stage + slots_tc.STAGE + scene.s5).to_bytes(4, 'little')):
        return None
    bits = read(manager + 0x1984, 8)
    if bits and len(bits) == 8 and read(0x75d550, 4) == raw:
        return bool(int.from_bytes(bits, 'little') & RESOLVED)


class CastleDefense:
    def __init__(self, scene):
        self.scene = scene
        self.guards = starting_guards(scene)
        self.released = False
        self.last = 0
        self.follow = {}
        self.recalled = {}
        self.walks = {}

    def update(self, game, stage, frame):
        if frame < self.last:
            self.released = False
            self.follow.clear()
            self.recalled.clear()
            self.walks.clear()
        self.last = frame
        if not self.released and frame and resolution(game, stage, self.scene):
            # Success is latched by e27 even when the flood animation must
            # wait for the player. A missed read never frees an unresolved unit.
            self.released = True
            self.follow.clear()
            self.recalled.clear()

    def member(self, b, i):
        from factions import native_side
        return (not self.released and i in self.guards and native_side(i) == 1
                and self.guards[i] == b.roles.get(i))

    def permits(self, b, i, kind, target):
        if not self.member(b, i):
            return True
        if kind in ('敵將', '護衛'):
            dest = b.units.get(target)
        elif kind in ('撤退', '攻城', '守城', '突擊'):
            dest = self.scene.forts.get(target)
        elif kind in ('移動', '守點', '隱藏') and target is not None:
            dest = target
        else:
            return True
        return inside(self.scene, dest)

    def accepts(self, b, cmd):
        """Recheck native orders after the final refresh, including free AI jobs."""
        if cmd[0] != 220 or not self.member(b, cmd[1]):
            return True
        if cmd[4] and cmd[3] in (3, 7):
            return inside(self.scene, b.units.get(cmd[5]))
        if cmd[6]:
            return inside(self.scene, self.scene.forts.get(cmd[7]))
        return not cmd[8] or inside(self.scene, cmd[9:11])

    def record(self, cmd):
        i = cmd[1]
        if not self.released and i in self.guards:
            if cmd[4] and cmd[3] in (3, 7):
                self.follow[i] = cmd[5]
            else:
                self.follow.pop(i, None)

    def post(self, point):
        """Request an ordinary native hold on the inner side of the nearest gate."""
        x, z = point
        if inside(self.scene, point) and x > 41 and z < 39:
            return int(x), int(z)
        return (43, 24) if (x-40)**2+(z-23)**2 < (x-58)**2+(z-40)**2 else (60, 35)

    def recall(self, c):
        """An enemy may cross the wall after an attack or escort was accepted."""
        b = c.b
        if self.released or not c.frame or b.pending or c.inflight:
            return
        from story_ai import players
        from scenario import hold
        def needed(i):
            if (not self.member(b, i) or i not in b.units or i in c.hidden or
                    i in c.stagger or i in c.retiring or any(j[0] == i for j in c.jobs)):
                return False
            j = self.follow.get(i)
            return (not inside(self.scene, b.units[i]) or
                    (j in b.units and not inside(self.scene, b.units[j])))
        for i in self.guards:
            if c.frame - self.recalled.get(i, -180) < 120 or not needed(i):
                continue
            cmd = hold(i, *self.post(b.units[i]))
            def valid():
                human = players(b)
                return human is not None and i not in human and needed(i)
            if b.issue(i, cmd, '樊城守備', None, False, check=valid) is not False:
                self.recalled[i] = c.frame
                for table in (c.targets, c.guard_acks, c.relief):
                    table.pop(i, None)
                c.states[i] = '守備樊城'
                return

    def outward(self, q, leader, body):
        """Stop a native chase step at an outer edge, without touching combat."""
        if (self.released or not leader or q.team != 1 or q.owner not in self.guards
                or leader.role != self.guards[q.owner] or leader.team != 1
                or q.node not in CASTLE or not body[152] & 8
                or (q.x > 41900 and q.z < 38100)):
            return False
        x, z = unpack_from('<f4xf', body, 32)
        if not (0 < x < 96000 and 0 < z < 96000):
            return False
        return ((x < q.x <= 41900 or z > q.z >= 38100)
                and not inside(self.scene, (x/1000, z/1000)))

    def walking(self, field, frame, groups, leaders, tg, exclude, change):
        """Suppress only the outward walk bit, with SM5 owning all target pointers.

        Walks that survive the resolution with *identical* owner, waypoint and
        AI target may resume. Never resume a new walk, a rooted unit or a
        recycled group. Scripted reserves and replacements have live IDs.
        """
        self.update(field.g, field.p, frame)
        previous, self.walks = self.walks, {}
        if self.released and not previous:
            return
        second = field.g.read(0x7b5898 + 0x190, 4)
        if not second or len(second) != 4:
            self.walks = previous
            return
        player = int.from_bytes(second, 'little')
        for q in groups.values():
            i = q.owner
            if (i not in self.guards or i == player or i in exclude or
                    not 0 < q.slot < 300 or len(tg) < (q.slot+1)*176):
                continue
            leader = leaders.get(i)
            body = tg[176*q.slot:176*(q.slot+1)]
            if not body[152] & 1:
                continue
            outbound = self.outward(q, leader, body)
            if not outbound and q.slot not in previous:
                continue
            raw = body[152:153]
            signature = ((i, q.sub, q.team, q.role), body[32:44], body[120:152], raw[0] & ~8)
            resume = previous.get(q.slot) == signature and not raw[0] & 8
            if not resume and not outbound:
                continue
            address = field.ai + q.slot*176
            formation = field.ai - 0x2d00 + i*144
            if (not leader or leader.team != 1 or leader.role != self.guards[i]
                    or not field.officer_ok(leader)
                    or unpack_from('<II', body, 120) != (q.slot, formation)
                    or field.g.read(formation + 88, 4) != i.to_bytes(4, 'little')
                    or field.g.read(field.p+0x5020+616*q.slot+68, 4) != i.to_bytes(4, 'little')
                    or field.g.read(address+32, 12) != body[32:44]
                    or field.g.read(address+120, 33) != body[120:153]):
                continue
            if self.released:
                if resume:
                    change(address + 152, raw, bytes([raw[0] | 8]))
            elif resume or change(address + 152, raw, bytes([raw[0] & ~8])):
                self.walks[q.slot] = signature


def permits(b, i, kind, target):
    guard = getattr(b, 'fan_defense', None)
    return not guard or guard.permits(b, i, kind, target)
