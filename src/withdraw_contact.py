"""Keep named attacks on target and break incidental pursuit of withdrawing troops."""
from collections import defaultdict
from math import hypot

from stratagems import FPS
from war_ground import open_line
from personality import LABELS
from contact_idle import OFFICER_RANGE, contact


def near(a, b, radius):
    return abs(a.y-b.y) <= 1400 and hypot(a.x-b.x, a.z-b.z) <= radius


class WithdrawalContacts:
    def __init__(self):
        self.rear = {}
        self.held = {}
        self.diverted = {}
        self.intercepted = {}
        self.progress = {}
        self.frame = -1

    def update(self, frame, groups, leaders, retreat, objectives, blocked, posts, *, scene=None, gates=None,
               focus=None, hidden=(), player=None):
        """Return verified native objectives that need the disengage bit.

        A withdrawing officer can get home long before a deputy or a group
        of replacement soldiers. Remember only those same scattered squads
        until they rejoin, disappear or change owners.
        """
        if frame < self.frame or frame-self.frame > FPS*3:
            self.rear.clear()
            self.held.clear()
            self.diverted.clear()
            self.progress.clear()
        prior, self.progress = self.progress, {}
        self.frame = frame
        self.intercepted = {}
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
        incoming = defaultdict(list)
        for d in groups.values():
            if not d.count:
                continue
            if named and d.target >= 0:
                incoming[d.target].append(d)
            if d.owner >= 60:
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

        def local_enemy(q, d, except_owner=None):
            # A proximate body can be on the other side of a closed gate.
            # Use the same 3D melee radius and gate checks as visible actors.
            return (scene is not None and gates is not None and d.team!=q.team and d.count
                    and d.owner!=except_owner and d.owner not in hidden and d.owner not in retreat
                    and d.slot not in rear and (not d.leader or d.hp>0)
                    and contact(scene.grid,gates,(q.x,q.y,q.z),(d.x,d.y,d.z),min(q.reach,OFFICER_RANGE)))

        def blockers(i, except_owner=None):
            for q in columns[i]:
                if player is not None and local_enemy(q,player,except_owner):yield player.slot
                for d in groups.values():
                    if (abs(q.x-d.x)<=OFFICER_RANGE and abs(q.z-d.z)<=OFFICER_RANGE
                            and local_enemy(q,d,except_owner)):
                        yield d.slot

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
            # A nearby interceptor cannot divert a 長驅 column. Use the
            # movement flag only until any squad can engage the named enemy.
            # Its owner remains hittable and the paid objective is unchanged.
            if focus and focus.locked.get(i)==j:
                if i in posts:posts[i]['long_drive']=j
                if i not in focus.reachable and (i in distractions or self.diverted.get(i)==key):
                    diverted[i]=key
                    release[i]=objectives[i]
                continue
            if focus and j in focus.guards.get(i,{}):
                # A guard in reach can already take contact before the
                # command panel finishes the temporary native redirection.
                continue
            # A named target can be close in map coordinates but unreachable
            # across a closed gate. Let the officer answer a local attack even
            # before the engine has acquired a diversion. Keep the paid order.
            nearby = [d for d in targets[j] if near(q, d, max(2500, q.reach))]
            obscured = (nearby and scene is not None and gates is not None and q.node
                        and all(not open_line(scene, gates, q, d) for d in nearby))
            override = i not in engaged and (i in distractions or self.diverted.get(i) == key)
            if not obscured and (not override or nearby):
                continue
            if override and not nearby:
                diverted[i] = key
            # Preserve scripted/final pursuits and a named chase of a retreat.
            # An ordinary column can answer a local threat straight away,
            # even if it has not yet been struck (樂進 at 官渡).
            if j in retreat or i in getattr(focus,'missions',()):
                if i in diverted:release[i]=objectives[i]
                continue
            close=set(blockers(i,j))
            if scene is not None and gates is not None and q.node:
                watch = prior.get(i)
                if not watch or watch[0] != key or hypot(q.x-watch[1], q.z-watch[2]) > 350:
                    watch = key, q.x, q.z, frame
                self.progress[i] = watch
                pinned = frame-watch[3] >= 2*FPS
                candidates = groups.values() if pinned else incoming.get(q.slot, ())
                close.update(d.slot for d in candidates
                         if d.team != q.team and d.count
                         and d.owner != j and d.node == q.node
                         and d.owner not in hidden and d.owner not in retreat and d.slot not in rear
                         and (not d.leader or d.hp>0)
                         and near(q, d, min(1000, q.reach))
                         and (pinned or near(q, d, d.reach))
                         and open_line(scene, gates, q, d))
            if close:
                self.intercepted[i] = (j, close)
                if i in posts:
                    posts[i]['intercepted_by'] = sorted(close)
                continue
            if i in diverted:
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
            if ('莽撞' in LABELS.get(q.role,()) and avoid & retreat
                    and not (set(posts.get(i,{}).get('opponents',())) - set(retreat))):
                # Do not disengage a real withdrawing column between the
                # officer's first local lock and the temporary attack order.
                continue
            held[i] = key, avoid
            if next(blockers(i),None) is not None:
                continue
            if not current.intersection(avoid):
                if any(d.team != q.team and d.owner not in retreat and d.slot not in rear
                       and near(q, d, max(2500, q.reach)) for d in groups.values()):
                    continue
            release[i] = objectives[i]
            if i in posts:
                posts[i]['break_pursuit'] = sorted(avoid)
        self.held = held
        return release
