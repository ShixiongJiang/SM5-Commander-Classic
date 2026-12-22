"""Offer live friendly commanders to SM5's generic player approach tests.

The original interpreter still evaluates the complete event. Normally only the
subject number changes. In 231 the water objective also uses the verified
formation leaders to qualify native area checks in the current battle. ID 36 remains the
default. In particular, IDs 0/1 in character-specific scenes, player actions,
away checks, event flags, script queues and the archive are never rewritten.
"""
from dataclasses import dataclass
from math import hypot
from struct import unpack_from
from campaign import ROLES, ints, pack, squad_type

PLAYER = 36
ALL, ANY = 99998, 99999
WORDS = {0:4, 10:6, 20:5, 30:4, 40:2, 50:4, 60:3, 70:4, 80:4, 90:5,
         100:6, 110:8, 120:4, 130:7, 140:6, 150:8, 160:7, 170:6, 180:4,
         190:4, 270:4, 290:4, 300:5, 310:4, 320:5, 330:2}


def parse(words, pos, end, enabled=True):
    """Return the spatial clauses, with offsets in words from this event."""
    if pos+2 > end:
        raise ValueError('truncated condition')
    op, neg = words[pos:pos+2]
    if neg not in (0, 1):
        raise ValueError('invalid condition')
    enabled = enabled and not neg
    if op in (ALL, ANY):
        who, size = words[pos+2:pos+4]
        pos += 4
        stop = pos + size
        if not 0 <= who <= size//2 or stop > end:
            raise ValueError('invalid condition group')
        children = []
        for _ in range(who):
            pos, child = parse(words, pos, stop, enabled)
            if child:
                children.append(child)
        if pos != stop:
            raise ValueError('wrong condition size')
        if not children:
            return pos, None
        return pos, children[0] if len(children) == 1 else (op, tuple(children))
    width = WORDS.get(op, 0)
    if not width or pos+width > end:
        raise ValueError('unknown condition')
    record = tuple(words[pos:pos+width])
    # 100 compares two officers. Leave explicit player-to-player meetings,
    # inverted range checks, and all player safety exclusions alone.
    if (enabled and width >= 4 and record[2] == PLAYER and (op == 300 or
            (op in (110, 130) and record[-1] == 0) or
            (op == 100 and 2 <= record[3] < 36 and record[5] == 1))):
        return pos+width, (op, (pos+2, record))
    return pos+width, None


def leaves(tree):
    op, data = tree
    if op in (ALL, ANY):
        for child in data:
            yield from leaves(child)
    else:
        yield data


def alternatives(tree):
    # Only split ORs above an AND, never a choice within a compound zone.
    if tree[0] == ANY:
        for child in tree[1]:
            yield from alternatives(child)
    else:
        yield tree


def clauses(scene):
    events = {}
    for j, event in enumerate(scene.events):
        if scene.index == 200 and 25 <= j <= 29:
            continue  # original mod's player-operated command pads
        w = ints(event)
        if len(w) < 8 or w[0] != j or w[1] in (0, 7000):
            continue
        if w[2] != scene.offsets[j]+32 or any(v % 4 for v in (w[2], w[3], w[5])):
            raise ValueError('event header')
        pos = 8
        groups = []
        # A start condition and its branch selector are independent.
        for offset in (w[3], w[5]):
            end = 8+(offset-w[2])//4
            if not pos < end <= len(w):
                raise ValueError('event conditions')
            pos, tree = parse(w, pos, end)
            if pos != end:
                raise ValueError('unexpected data between conditions')
            if tree:
                # Alternatives can have different witnesses. Inside an AND
                # (e.g. Red Cliffs e55) one officer must meet every constraint.
                for branch in alternatives(tree):
                    groups.append((branch, tuple(i for i, _ in leaves(branch))))
        if groups:
            events[j] = groups
    return events


@dataclass(frozen=True)
class Position:
    x: float
    z: float
    node: int


def snapshot(b, data, chiefs):
    """Use the same native formation snapshot as sight, including unseen NPCs."""
    places = {}
    officers = []
    def word(i):
        return unpack_from('<I', data, i)[0]
    for i in range(60):
        r = 0x2b8+248*i
        flags = word(r+68)
        if not flags or flags & 0x17 or word(r+32) != i:
            continue
        x, _, z = unpack_from('<3f', data, r)
        if not (0 < x < 96000 and 0 < z < 96000):
            continue
        index = word(r+52)
        if not index < word(r+216) <= 10:
            continue
        slot = unpack_from('<H', data, r+188+index*2)[0]
        if slot >= 300:
            continue
        group = 0x5020+616*slot
        if word(group+24) != slot or word(group+68) != i:
            continue
        # Targets can be civilians, or another friendly commander. They
        # need a position but never become witnesses just by being present.
        places[i] = Position(x, z, word(group+72))
        row = b.scene.roster.get(i)
        if (2 <= i < 60 and i != PLAYER and i in chiefs and i in b.units
                and row and not squad_type(row) and i not in b.scene.escorts
                and not word(r+40) and not index and not word(group+28)
                and b.roles.get(i) in ROLES
                and word(group+48) == b.scene.models.get(b.roles[i], b.roles[i])):
            officers.append(i)
    return places, officers


def inside(tree, i, places, nodes):
    op, data = tree
    if op in (ALL, ANY):
        return (all if op == ALL else any)(inside(t, i, places, nodes) for t in data)
    _, record = data
    p = places[i]
    if op == 100:
        target, radius = record[3:5]
        q = places.get(target)
        return (target != i and q is not None
                and int(hypot(p.x-q.x, p.z-q.z)/100) <= radius)
    if op == 110:
        x, z, xx, zz = record[3:7]
        return x <= int(p.x/4000) <= xx and z <= int(p.z/4000) <= zz
    if op == 130:
        return p.node < 128 and p.node == nodes.get(record[3:6])
    if op == 300:
        return (int(p.x/1000), int(p.z/1000)) == record[3:5]
    return False


def select(groups, frame, nodes):
    places, officers = frame
    edits = {}
    if 0 not in places:
        return edits
    for tree, fields in groups:
        if inside(tree, 0, places, nodes):
            continue
        for i in officers:
            if inside(tree, i, places, nodes):
                edits.update(dict.fromkeys(fields, i))
                break
    return edits


def water_fields(scene):
    """Find only the exact neutral subgroups generated for this deployment."""
    if scene.index != 231:
        return {}
    import fancheng231 as fan
    rule = fan.water_rule()
    fields = {}
    for j in (16, 17, 27):
        w = ints(scene.events[j])
        gate = fan.water_gate(rule, j == 17)
        end = 8 + (w[3] - w[2]) // 4
        # The subgroup must be the last condition, never part of an action.
        k = end - len(gate)
        if k < 12 or w[k:end] != gate:
            return {}
        fields[j] = k
    return fields


def water_control(scene, data, leaders):
    """Use the first, living officer group only, even for an unseen enemy.

    Leaders were checked against the formation table in vision.read_scouts.
    The area belongs to the officer's own group, not the current march head.
    Read allegiance from this frame, including defections. Pass only a bool
    to the event handler, never add an enemy to the AI's observations.
    """
    import fancheng231 as fan
    checks = fan.water_rule().zones(scene.grid)
    zones = set()
    for i in leaders:
        if not fan.primary(scene, i):
            continue
        r = 0x2b8 + 248*i
        slot = unpack_from('<H', data, r+188)[0]
        group = 0x5020 + 616*slot
        side = unpack_from('<I', data, r+40)[0]
        node = unpack_from('<I', data, group+72)[0]
        zones.add((side, node))
    return fan.secured(checks, zones)


class Approaches:
    def __init__(self, b):
        self.start = b.start
        self.events = clauses(b.scene)
        self.water = water_fields(b.scene)
        self.cells = {r[3:6] for groups in self.events.values()
                      for tree, _ in groups for _, r in leaves(tree) if r[0] == 130}
        self.owned = {}
        self.last = -1

    def nodes(self, b):
        # This table is indexed X then Z. Some tile types have two zones.
        grid = b.roster-0x2b8+0x57cd8
        result = {}
        for x, z, alt in self.cells:
            cell = b.read(grid+6*(96*x+z), 6)
            if len(cell) == 6:
                result[x, z, alt] = cell[0 if alt and cell[4] == 5 else 1]
        return result

    def apply(self, b, j, wanted):
        old = self.owned.get(j, {})
        if old == wanted:
            return
        address = b.ev(j)
        # Match the complete relocated event, including both action lists.
        # A command channel, third-party change or stale map cannot qualify.
        if (b.start != self.start or not b.current()
                or b.read(self.start+b.s5+4+4*j, 4) != pack(address)):
            return
        stock = b.channel.stock(j)
        live = b.read(address, len(stock))
        if old and live == stock:
            # Retrying a stage can reuse its address with a fresh event table.
            self.owned.pop(j, None)
            old = {}
        defaults = ints(stock)
        expected = bytearray(stock)
        for k, owner in old.items():
            expected[4*k:4*k+4] = pack(owner)
        if live != expected:
            return
        owned = self.owned.setdefault(j, {})
        for k in sorted(old.keys() | wanted.keys()):
            before = old.get(k, defaults[k])
            after = wanted.get(k, defaults[k])
            if before == after:
                continue
            if b.read(address+4*k, 4) != pack(before):
                return
            b._write(address+4*k, pack(after))
            if after == defaults[k]:
                owned.pop(k, None)
            else:
                owned[k] = after
        if not owned:
            self.owned.pop(j, None)

    def update(self, b, sight):
        if not self.events or self.start != b.start:
            return
        frame = getattr(sight, 'story_frame', None)
        if b.frame < self.last or not b.frame or not frame:
            self.close(b)
            if not b.frame or not frame:
                return
        if self.last == b.frame:
            return
        self.last = b.frame
        held = getattr(sight, 'water_held', None)
        for j, k in self.water.items():
            # e33 must be unfinished in the parent trigger. On control,
            # OR(true, ...) starts/finishes and AND(false, ...) cannot pause.
            # On loss, invert just the neutral predicate in each stock group.
            # Restore native conditions when a full snapshot is unavailable.
            wanted = {} if held is None else (
                {k: ALL if j == 17 else ANY} if held else {k+7: int(j != 17)})
            self.apply(b, j, wanted)
        nodes = self.nodes(b)
        for j, groups in self.events.items():
            self.apply(b, j, select(groups, frame, nodes))

    def close(self, b):
        for j in tuple(self.owned):
            self.apply(b, j, {})
        self.last = -1
