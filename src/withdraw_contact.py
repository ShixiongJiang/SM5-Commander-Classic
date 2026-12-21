"""Keep named attacks on target and break incidental pursuit of withdrawing troops."""
from collections import defaultdict
from math import hypot

from stratagems import FPS


def near(a, b, radius):
    return abs(a.y-b.y) <= 1400 and hypot(a.x-b.x, a.z-b.z) <= radius


class WithdrawalContacts:
    def __init__(self):
        self.rear = {}
        self.held = {}
        self.diverted = {}
        self.frame = -1

    def update(self, frame, groups, leaders, retreat, objectives, blocked, posts):
        """Return verified native objectives that need the disengage bit.

        A withdrawing officer can get home long before a deputy or a group
        of replacement soldiers. Remember only those same scattered squads
        until they rejoin, disappear or change owners.
        """
        if frame < self.frame or frame-self.frame > FPS*3:
            self.rear.clear()
            self.held.clear()
            self.diverted.clear()
        self.frame = frame
        named = {i:j for i,(kind,j) in objectives.items()
                 if kind == 3 and i not in blocked and i not in retreat
                 and i in leaders and j in leaders and leaders[i].team != leaders[j].team}
        if not retreat and not self.rear and not named:
            self.held.clear()
            self.diverted.clear()
            return {}
        routed = defaultdict(list)
        target_ids = set(named.values())
        targets = defaultdict(list)
        rear = {}
        for d in groups.values():
            if d.owner >= 60 or not d.count:
                continue
            if d.owner in target_ids:
                targets[d.owner].append(d)
            chief = leaders.get(d.owner)
            if d.sub and chief:
                identity = (d.key, d.team, chief.key)
                if d.owner in retreat or (self.rear.get(d.slot) == identity
                                           and not near(d, chief, 2500)):
                    rear[d.slot] = identity
            if d.owner in retreat or d.slot in rear:
                routed[d.owner].append(d)
        self.rear = rear

        # q.target is a squad index, including for the trailing infantry.
        # Do not rely on a main-to-main lock or a visible 3D actor.
        locks = defaultdict(set)
        engaged = set()
        distractions = defaultdict(set)
        columns = defaultdict(list)
        for q in groups.values():
            i = q.owner
            if i not in objectives or i not in leaders or i in blocked or i in retreat:
                continue
            columns[i].append(q)
            d = groups.get(q.target)
            if not d or d.team == q.team or not d.count:
                continue
            if objectives[i] == (3, d.owner):
                # The native flag affects everyone. Never break contact
                # with the named column because a deputy found another one.
                engaged.add(i)
            else:
                if i in named:
                    distractions[i].add(d.owner)
                if d.owner in retreat or d.slot in rear:
                    locks[i].add(d.owner)

        # The native order may still name the right enemy even when the
        # engine has the entire column attacking a different fort. Let it
        # walk past that fight until the named formation is within reach.
        # A new order, control effect or replacement officer ends the override.
        diverted, release = {}, {}
        for i,j in named.items():
            q = leaders[i]
            key = (q.key, q.team, leaders[j].key, j)
            if (i in engaged or (i not in distractions and self.diverted.get(i) != key)
                    or any(near(q, d, max(2500, q.reach)) for d in targets[j])):
                continue
            diverted[i] = key
            release[i] = objectives[i]
            if i in posts:
                posts[i]['pursuing'] = j
        self.diverted = diverted

        # One native clear applies to the entire formation. Keep it through
        # reacquisition range, except when a standing opponent needs fighting.
        held = {}
        for i in locks.keys() | self.held.keys():
            if i not in columns or i in engaged or i in named:
                continue
            q = leaders[i]
            key = (q.key, q.team)
            previous, owners = self.held.get(i, (None, set()))
            current = locks[i]
            candidates = current | (owners if previous == key else set())
            avoid = {j for j in candidates if j in routed and objectives[i] != (3, j)
                     and (j in current or any(near(a, d, 6000) for a in columns[i]
                                              for d in routed[j] if a.team != d.team))}
            if not avoid:
                continue
            held[i] = key, avoid
            if not current.intersection(avoid):
                if any(d.team != q.team and d.owner not in retreat and d.slot not in rear
                       and near(q, d, max(2500, q.reach)) for d in groups.values()):
                    continue
            release[i] = objectives[i]
            if i in posts:
                posts[i]['break_pursuit'] = sorted(avoid)
        self.held = held
        return release
