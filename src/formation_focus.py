"""Choose a formation to engage. Never rewrite an actor's live attack pointer."""
import actor_layout as slots_tc
from collections import defaultdict
from math import hypot
from struct import unpack_from
from types import SimpleNamespace

from balance import SUPPORT_RADIUS
from guard_orders import member
from personality import LABELS
from stratagems import followers
from war_ground import open_line

LOCK_RANGE = 5000.  # center to center in native units, not weapon reach


def gap(a, b):
    return hypot(a.x-b.x, a.z-b.z)


class Focus:
    def __init__(self):
        self.guards = {}     # eligible diversions by attacker and original enemy
        self.locked = {}     # only 長驅 may ignore an active screen
        self.units = {}      # attacking squad slot -> actual target formation
        self.contacts = {}   # simulated changes for a pre-existing attack
        self.reachable = set()
        self.missions = set()  # story legs and last-commander hunts
        self.screens = {}    # protected owner -> reachable guard for each attacker


def mission_owners(field, sg, leaders, objectives, rivals):
    """Use the panel's real event boundaries, including reinforcements."""
    from factions import opponents_of
    from story_control import active,compile_missions
    from vision import Scout,_last_chiefs,_pending
    scene=field.scene
    if not hasattr(scene,'events') or not hasattr(scene,'roster'):return set()
    if not hasattr(field,'contact_missions'):
        field.contact_missions=compile_missions(scene)
    owners=set()
    sides=getattr(field,'affiliations',{})
    def team(i):return sides.get(i,leaders[i].team)
    def word(addr):
        data=field.g.read(addr,4)
        return int.from_bytes(data,'little') if data and len(data)==4 else 0
    if field.contact_missions:
        manager=word(0x75d550)
        size=(len(scene.events)+7)//8
        if (0x100000<manager<0x7fff0000 and word(manager+0x1b00)==field.p+slots_tc.STAGE+scene.s5):
            raw=field.g.read(manager+0x1984,size)
            if raw and len(raw)==size:
                field.contact_events=int.from_bytes(raw,'little')
        view=SimpleNamespace(scene=scene,relations=sg[24],rivals=rivals)
        owners.update(active(scene,field.contact_missions,getattr(field,'contact_events',0),
                            leaders,{i:q.role for i,q in leaders.items()},team,
                            lambda side:opponents_of(view,side)))
    chiefs=getattr(scene,'chiefs',{})
    hunted={i:j for i,(kind,j) in objectives.items()
            if kind==3 and i in leaders and j in leaders and chiefs.get(team(j))==j
            and leaders[i].team!=leaders[j].team}
    if hunted:
        pending=dict(_pending(scene,lambda a:unpack_from('<I',sg,a)[0]))
        units={i:[Scout(q.slot,i,team(i),q.x/1000,q.z/1000,q.y/1000,q.yaw,q.role)]
               for i,q in leaders.items()}
        last=_last_chiefs(SimpleNamespace(scene=scene,units=units,inactive=set()),pending)
        owners.update(i for i,j in hunted.items() if j in last)
    return owners


def resolve(scene, gates, groups, leaders, objectives, guards, blocked, retreat, hidden, sides):
    """Keep the paid objective separate from its temporary combat target."""
    result = Focus()
    if gates is None or not getattr(scene, 'grid', None):
        return result
    attached = followers(scene)
    def column(i):
        # An independent formation following a 護衛 order is still its own target.
        parent = attached.get(i, i)
        return parent if parent in leaders and i not in guards else i

    def alive(i):
        return i not in hidden and member(leaders.get(i), i) is not None

    def line(a, d, radius):
        return gap(a, d) <= radius and open_line(scene, gates, a, d)

    screens = defaultdict(list)
    for b, a in guards.items():
        if (a in guards or b in blocked or a in blocked or b in retreat or a in retreat
                or not alive(a) or not alive(b)):
            continue
        A, B = leaders[a], leaders[b]
        if (A.team == B.team and sides.get(a,A.team) == sides.get(b,B.team)
                and line(A, B, SUPPORT_RADIUS)):
            screens[a].append(B)

    priorities = {}
    candidates = {}
    for i, q in leaders.items():
        if i in blocked or i in retreat or not alive(i):
            continue
        kind, goal = objectives.get(i, (0, None))
        drive = kind == 3 and '長驅' in LABELS.get(q.role, ())
        if drive and alive(goal) and goal not in retreat and leaders[goal].team != q.team:
            if line(q, leaders[goal], LOCK_RANGE):
                result.locked[i] = priorities[i] = goal
        if not screens:
            continue
        for a, escorts in screens.items():
            if q.team == leaders[a].team or result.locked.get(i)==a:
                continue
            best = min(((gap(q, b), b.owner) for b in escorts
                        if line(q, b, max(LOCK_RANGE, q.reach))), default=None)
            if best:
                candidates.setdefault(i, {})[a] = best[1]
        if kind == 3 and i in candidates:
            # Also report A -> B while B is the current temporary native target.
            # The panel may have temporarily changed the native goal to
            # the guard. When the original paid target enters 長驅 range,
            # let the panel resume it. Incidental contacts keep their guards.
            possible={a:b for a,b in candidates[i].items()
                      if not (drive and line(q,leaders[a],LOCK_RANGE))}
            if possible:result.guards[i] = possible
            if goal in candidates[i]:
                priorities[i] = candidates[i][goal]
    if not priorities and not candidates:
        return result

    columns = defaultdict(list)
    for d in groups.values():
        if d.count and d.owner not in hidden and not (d.leader and (d.hp <= 0 or
                d.observed is not None and d.observed <= 0)):
            columns[column(d.owner)].append(d)

    for q in groups.values():
        if not q.count or q.owner in blocked or q.owner in retreat or q.owner in hidden:
            continue
        i = column(q.owner)
        src = leaders.get(i)
        if (not src or src.team != q.team or sides.get(i,src.team) != sides.get(q.owner,q.team)):
            continue
        current = groups.get(q.target)
        if i in candidates:result.screens[q.slot]=candidates[i]
        target = priorities.get(i)
        explicit = target is not None
        if not explicit and current and current.team != q.team:
            target = candidates.get(i, {}).get(column(current.owner))
        if target is None:
            continue
        victim = leaders[target]
        choices = [(d.slot != q.target, gap(q, d), d.slot) for d in columns[target]
                   if d.team != q.team and d.team == victim.team
                   and sides.get(d.owner,d.team) == sides.get(target,victim.team)
                   and line(q, d, q.reach)]
        if choices:
            result.reachable.add(i)
        elif not explicit:
            # No named approach order. A distant escort cannot make an
            # opponent immune to a nearby squad that cannot yet hit the guard.
            continue
        result.units[q.slot] = target
        if not current or current.team == q.team or not current.count:
            continue
        # Never supply a fresh hit to an idle squad. A direct attack on
        # this formation keeps its member, including deputies and soldiers.
        dest = min(choices)[-1] if choices else -1
        if dest != q.target:
            result.contacts[q.slot] = dest
    return result
