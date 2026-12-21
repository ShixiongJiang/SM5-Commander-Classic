"""Temporary command ownership for SM5 narrative missions.

Use the game's own event bits. Do not guess a deadline from a dialogue,
the ETA, a unit's combat state, or the presence of any 220 attack order.
"""
from collections import defaultdict, deque
from dataclasses import dataclass

from factions import native_side, opponents_of
from scenario import attack, ints
from scenario_power import actions
from story_cases import MOVEMENTS


def story_locked(c, i):
    check = getattr(c, 'story_block', None)
    return bool(check and check(i))


# Only dedicated pursuit legs. In particular a mass attack on an enemy
# commander is an ordinary order, even though it also uses 220/9/3.
# (native event(s), target slot, story resolution or replacement order(s)).
# The actual pursuers come from the orders on BOTH possible branches.
PURSUITS = {
    205: [((26,), 2, (30, 31)), ((28,), 2, (33, 34))],  # 劉備 calls them back
    208: [((121,), 16, (6, 125, 127))],  # e120 has two different targets, below
    # Prevent the prayer / intercept the fire ship. A temporary interruption
    # of the prayer does not resolve it.
    215: [((42, 43), 23, (46, 47, 48, 84, 85, 86, 91, 98, 99)),
          ((44, 45), 23, (47, 48, 84, 85, 86, 91, 98, 99))],
    216: [((76, 85, 89, 91, 93, 95), 5, (97, 109, 112, 114, 117, 147, 151)),
          ((127,), 4, (137, 138, 147, 151))],
    222: [((14,), 12, (15, 36))],  # 張遼's sortie against 孫權
    226: [((19,), 15, (26, 28)), ((21, 23, 25), 3, ())],
    227: [((34,), 5, (47,)), ((39, 42, 45), 14, (46, 50))],
    233: [((27,), 29, (39, 41, 51, 65, 82))],
    235: [((32,), 4, ()), ((32,), 18, ())],  # 月英 / 甄宓
    238: [((11, 25), 6, (30, 35))],  # 曹休 rescued or lost
    239: [((11,), 15, (15, 30)), ((12,), 10, (29, 30, 31))],
    # 合淝新城: fire trap front changes to a normal offensive.
    241: [((28,), 12, (76, 91)), ((33,), 11, (34, 68)), ((36,), 10, (37, 72)),
          ((46,), 10, (72, 73)), ((47,), 11, (68, 69))],
    242: [((49,), 27, (50, 93)), ((53,), 21, (54, 95))],
    243: [((20, 21), 16, (45,)), ((22, 25), 4, ())],
    # e31 follows e48 on the ordinary branch, but precedes e49 if the
    # player is 魏延. 張郃 (e53) is never part of that withdrawal.
    244: [((48,), 4, (31, 54, 73)), ((49, 53), 4, (54, 73))],
}

# A start or finish tuple matches ANY listed completion. e3 on 244 is
# the player-as-魏延 branch. No lock on that branch, including e49.
_WUZHANG = {
    243: [(12, (15, 16, 28), (17, 29, 31), '山道突出'),
          (17, (43, 19), (20, 21, 45), '突擊諸葛亮')],
    244: [(4, (70, 24, 71), (3, 72, 73, 26), '追擊魏軍'),
          (6, (20,), (21, 81), '台地進軍'),
          (16, (48,), (53, 54, 73), '迂迴追擊'),
          (19, (28, 29), (30, 65, 49), '山道進軍')],
}


def mask(ids):
    return sum(1 << e for e in set(ids))


@dataclass(frozen=True)
class Mission:
    slot: int
    start: int
    end: int
    reason: str
    target: int = -1


def compile_missions(sc):
    """Resolve stock actor slots from this deployment, never from names."""
    idx = sc.index
    runs = []
    def add(i, start, end, reason, target=-1):
        if i in sc.roster and max((*start, *end)) < len(sc.events):
            runs.append(Mission(i, mask(start), mask(end), reason, target))

    for rows in (MOVEMENTS, _WUZHANG):
        for row in rows.get(idx, ()):
            add(*row)
    # The Wei rearguard withdraws to the platform, then returns to
    # ordinary movement. Do not treat the subsequent mass advance as a lock.
    if idx == 244:
        for i, end in ((20, 37), (21, 38), (25, 39), (23, 40), (24, 41),
                       (22, 42), (29, 43), (30, 44), (31, 45)):
            add(i, (31,), (end, 47, 49, 50, 51) if i not in (23, 24) else (end, 49, 51, 54),
                '魏軍誘敵')
        add(32, (36,), (46, 47, 49, 50, 51, 57), '魏軍誘敵')
        for i, end in ((23, 33), (24, 34)):
            add(i, (32,), (end, 31, 48, 49), '小路誘敵')
    if idx not in PURSUITS:
        return runs
    chases = defaultdict(set)
    for e, branch, a in actions(sc, 220):
        if idx == 244 and e == 51 and a[1] in (23, 24) and a[2:6] == [1, 14, 1, 4]:
            add(a[1], (51,), (54, 73), '劇情追擊', 4)
        if (a[2:5] == [9, 3, 1] and a[1] != a[5] and a[5] in sc.roster
                and sc.modes[e] != 7000):
            chases[e, branch].add((a[1], a[5]))
    for starts, target, ends in PURSUITS[idx]:
        for e in starts:
            candidates = chases[e, 1]
            if candidates and ints(sc.events[e][:32])[6]:
                candidates = candidates & chases[e, 2]
            for i, j in sorted(candidates):
                if j == target:
                    add(i, (e,), ends, '劇情追擊', target)
    # 官渡 e120: the branch tests 顏良's survival. e121 supersedes it
    # when he falls. Neither one is a general attack on 袁紹.
    if idx == 208 and chases[120, 1] == {(6, 15)} and chases[120, 2] == {(6, 16)}:
        for j in (15, 16):
            add(6, (120,), (6, 121, 127), '追擊顏良、文醜', j)
    return runs


def active(sc, missions, done, units, roles, team, hostile):
    """Evaluate a snapshot. Off-camera officers remain in the live roster."""
    def here(i):
        return i in units and i in sc.roster and roles.get(i) == sc.roster[i][12]

    result = {}
    for m in missions:
        i = m.slot
        if not done & m.start or done & m.end or not here(i):
            continue
        side = team(i)
        if m.target >= 0:
            if not here(m.target) or team(m.target) not in hostile(side):
                continue
        elif sc.index == 243 and i == 17:
            if side != 0 or not here(16) or team(16) not in hostile(side):
                continue
        elif sc.index == 215 and i == 35:
            # 龐統's announced defection is part of the chain scheme.
            if side != int(bool(done & (1 << 68))):
                continue
        elif side != sc.roster[i][1]:
            continue
        if sc.index == 244 and i == 16 and not here(4):
            continue
        if sc.index == 244 and i == 4:
            # Before e71, 司馬懿 must be alive for the lure to begin.
            # After e71 only 諸葛亮 and 魏延 must survive until the rescue.
            if not here(3) or not done & (1 << 71) and not here(15):
                continue
        result[i] = m.reason
    return result


class StoryControl:
    """One read per refresh, with an additional check at native dispatch."""
    def __init__(self, b):
        self.scene = b.scene
        self.missions = compile_missions(self.scene)
        self.owners = {m.slot for m in self.missions}
        self.locks = {}
        self.applied = {}
        self.frame = None
        self.done = 0
        # Only single, unambiguous native approach legs can be restored
        # after an enemy stratagem. Never replay dialogue or other actions.
        legs = {243: {(19, 17)}, 244: {(24, 4), (48, 16)}}
        wanted = legs.get(self.scene.index)
        self.routes = {}
        if wanted:
            for e, branch, a in actions(self.scene, 220):
                if (e, a[1]) in wanted and branch == 1 and a[2:4] == [4, 14]:
                    self.routes[a[1]] = e, tuple(a)

    def refresh(self, b, force=False):
        if not self.missions or (not force and self.frame == b.frame):
            return
        if not b.frame:
            self.locks = {}
        else:
            from story_ai import completed
            bits = completed(b)
            if bits is None:
                return  # keep the last confirmed ownership across a missed read
            self.done = bits
            self.locks = active(self.scene, self.missions, bits, b.units, b.roles,
                                native_side, lambda side: opponents_of(b, side))
        self.frame = b.frame

    def reason(self, b, i, force=False):
        if i not in self.owners:
            return ''
        self.refresh(b, force)
        return self.locks.get(i, '')

    def recovery(self, b, i, force=False):
        """After a forced hold/chase, restore just the current story leg."""
        if not self.reason(b, i, force):
            return
        for m in self.missions:
            if (m.slot == i and m.target >= 0 and m.start & self.done and not m.end & self.done
                    and m.target in b.units and b.roles.get(m.target) == self.scene.roster[m.target][12]
                    and native_side(m.target) in opponents_of(b, native_side(i))):
                return tuple(attack(i, m.target))
        if i in self.routes:
            e, cmd = self.routes[i]
            if self.done & (1 << e):
                return cmd

    def sync(self, c):
        """Retire stale mod orders without issuing a stop or touching SM5's script."""
        self.refresh(c.b, force=True)
        if not self.locks and not self.applied:
            return
        import strategy_orders
        for i in self.locks.keys() - self.applied.keys():
            # Keep pre-earned automatic story charges. Story.native attaches
            # their effects to the original route without issuing a command.
            scripted = c.story and (i in c.story.armed or i in c.story.marching)
            if not scripted:
                strategy_orders._cancel(c, i, story=True)
            c.manual.discard(i)
            for table in (c.states, c.capture_checks, c.marches, c.trap_requests,
                          c.failed_retreats, c.releasing, c.assignments):
                table.pop(i, None)
            c.trace_order(i, '劇情接管 '+self.locks[i])
        for i in self.applied.keys() - self.locks.keys():
            c.trace_order(i, '劇情結束 '+self.applied[i])
        self.applied = self.locks
        if c.jobs and any(job[0] in self.locks for job in c.jobs):
            c.jobs = deque(job for job in c.jobs if job[0] not in self.locks)
            if c.points:
                c.points.reconcile(c.jobs)
