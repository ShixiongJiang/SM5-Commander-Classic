"""Short, same-layer sidesteps for rendered squads pinned against scenery."""
import actor_layout as slots_tc
from dataclasses import dataclass
from math import dist
from struct import pack, unpack
from types import SimpleNamespace

from campaign import ROLES
from retreat_route import allowed, cell, centre, gate_key, path, primary_only, siege_gates
from retreat_speed import U, point, word
from siege import machine_detail

SAMPLE = 12                  # battle frames
STALL = 150                  # allow normal turning, spacing and brief congestion
LOCAL_STALL = 240            # give the officer four seconds to clear a crowd
MIN_ADVANCE = .42            # progress toward the destination, in map tiles
MAX_DRIFT = .80              # allow a real bend away from the destination
LOCAL_FLAGS = (0x1001, 0x1005, 0x8001, 0x8005)


@dataclass
class Track:
    identity: tuple
    anchor: tuple
    since: int
    avoid: frozenset = frozenset()
    step: tuple = ()
    until: int = 0
    doors: tuple = ()
    nudged: bool = False

    def progressed(self, pos, goal):
        # At the 官渡 bend the leader can pace sideways across half a tile
        # without gaining ground. Compare both points to the same current
        # goal so a moving enemy cannot manufacture progress for the unit.
        return (dist(self.anchor,pos)>=MAX_DRIFT or
                dist(self.anchor,goal)-dist(pos,goal)>=MIN_ADVANCE)


def local_walk(q, nav, row):
    """Rendered primary officer following the engine's local navigation."""
    # In the 208 trace the walk bit was clear on both approach 5/5 and
    # capture 4/5. Only accept their complete matching route signatures.
    return (not q.sub and q.role in ROLES and word(row,108) in (4,5) and word(row,112)==5
            and word(nav,152) in LOCAL_FLAGS and nav[165:167]==bytes((3,6))
            and nav[169]==q.node and nav[140:152]==b'\xff'*12
            and nav[16:28]==nav[48:60]==row[64:76] and point(nav,16) is not None)


def free_actor(field, q, root, *, on_wall=False):
    # The officer may have acquired a personal target even when both the
    # squad target and the formation combat flag are clear (e.g. 05:21).
    read = field.g.read
    a = read(root+slots_tc.AI+144*q.actor,144)
    if (not a or len(a)!=144 or word(a,56)!=q.actor or word(a,60)!=field.ai+176*q.slot
            or word(a,64) not in (0,8,28,43) or word(a,68)!=0x91
            or any(a[72:80]) or word(a,112)
            or word(a,88)!=0xffffffff or word(a,108)!=0xffffffff):
        return False
    # A stranded wall sentry may be awaiting a stair exit even with a
    # valid paid order. Keep the ordinary ground recovery filter intact.
    if not (word(a,128) in (1,5,0x201,0x205) and not any(a[32:40])):
        if not (on_wall and word(a,128)==0x401 and word(a,64)==8 and
                word(a,32)==0 and word(a,36)==4 and a[132]==q.node):
            return False
    record = read(field.p+slots_tc.META+44*q.actor+12,16)
    return bool(record and len(record)==16 and word(record,0)==q.actor
                and word(record,4)==q.team and word(record,8)==q.slot and not word(record,12))


def alternate(scene, gates, held, start, goal, avoid):
    """Reroute the approach, then expose only the adjacent ground step to SM5."""
    if gates is None or start == goal:
        return
    if not all(0<n<96 for n in goal) or not 0<scene.grid[goal[1]*96+goal[0]]<128:
        return
    view = SimpleNamespace(area=scene.area, grid=scene.grid, cells=scene.cells, forts={-1:goal})
    held = held | {-1}
    normal = path(view, gates, held, start, -1)
    if not normal:
        return
    failed = avoid | {(start,normal[0])}
    node = scene.grid[96*start[1]+start[0]]
    # A formation may have downhill permission for a distant cliff.
    # Leave the actual drop, door or ladder transition to the game.
    if scene.grid[96*normal[0][1]+normal[0][0]]!=node:return
    upper = primary_only(scene.area)
    if upper[96*start[1]+start[0]] != 128:
        return
    # Do not substitute the other deck of a bridge or wall.
    for _ in range(3):
        route = path(view, gates, held, start, -1, failed)
        if not route or len(route) > len(normal)+5:
            return
        nxt = route[0]
        k = 96*nxt[1]+nxt[0]
        if (dist(start,nxt)==1 and upper[k]==128 and scene.grid[k]==node
                and allowed(scene,gates,held,start,nxt)):
            return nxt, failed | {(start,nxt)}
        failed = failed | {(start,nxt)}


def objective(field, q, leaders, ownership, row):
    """A stable native objective, never the transient target of a rear squad."""
    i = q.owner
    kind = word(row,108)
    if kind == 5 and word(row,112)==5:
        goal = point(row,32)
        if goal:return (kind,goal),goal
    if kind in (4,6):
        site = row[129]
        scene = field.scene
        if (ownership.get(site) != (q.team if kind==6 else 1-q.team)
                or scene.cells.get(row[133])!=site or site not in scene.forts
                or point(row,32)!=scene.forts[site] or scene.base_at(q.x,q.z)==site):
            return
        return (kind,site),scene.forts[site]
    if kind in (3,7):
        d = leaders.get(word(row,96))
        if (d and d.owner!=i and d.hp>0 and d.leader and d.active&1
                and (d.team==q.team)==(kind==7) and d.owner not in field.concealed):
            return (kind,d.key,d.team),cell((d.x/1000.,d.z/1000.))


class MarchRecovery:
    def __init__(self):
        self.clear()

    def clear(self):
        self.last = None
        self.tracks = {}
        self.pending = None

    def address(self, field, j, old, new):
        if (self.pending==(j,old,new) and 0<j<300 and len(old)==len(new)==12
                and old[4:8]==new[4:8] and all(0<v<96000 for v in unpack('<f4xf',new))):
            return field.ai+176*j+32

    def issue(self, field, q, sg, nav, row, step, *, on_wall=False):
        j, i = q.slot, q.owner
        root = field.ai-0x2d00
        a = 0x5020+616*j
        before = nav[32:44]
        x,z = centre(step)
        after = pack('<f',1000*x)+before[4:8]+pack('<f',1000*z)
        # A scene transition, new order, target acquisition or slot recycle
        # between sampling and handoff invalidates the local correction.
        g = field.g
        commander=0x2b8+248*i
        secondary=g.read(0x7b5898+0x190,4)
        if (before==after or not field.good() or g.read(0x75d498,4)!=U.pack(root)
                or g.read(0x7b5898+0x98,8)!=bytes(8) or not secondary or len(secondary)!=4 or secondary==U.pack(i)
                or g.read(field.p+commander+32,40)!=sg[commander+32:commander+72]
                or g.read(field.p+a+16,65)!=sg[a+16:a+81]
                or g.read(field.ai+176*j+120,52)!=nav[120:172]):
            return False
        order = g.read(root+144*i,144)
        if (not order or len(order)!=144 or order[88:116]!=row[88:116] or order[120:124]!=row[120:124]
                or order[128:136]!=row[128:136] or order[32:44]!=row[32:44]):
            return False
        if not word(nav,152)&8 and (order[64:76]!=row[64:76] or not free_actor(field,q,root,on_wall=on_wall)):
            return False
        self.pending = (j,before,after)
        try:
            return field.write('march_waypoint',j,before,after)
        finally:
            self.pending = None

    def step(self,field,frame,sg,tg,groups,leaders,ownership,gates,blocked):
        if self.last is not None:
            delta = frame-self.last
            if 0<=delta<SAMPLE:return
            if not 0<=delta<=60:self.clear()
        self.last = frame
        prior,self.tracks = self.tracks,{}
        if gates is None or not field.march.march_orders:return
        scene = field.scene
        root = field.ai-0x2d00
        waiting = []
        wall = getattr(field,'wall_departure',None)
        for j,q in groups.items():
            i = q.owner
            if wall and j in wall.tracks:continue
            if (not q.active&1 or not q.leader or q.hp<=0 or not 1<=q.actor<slots_tc.COUNT
                    or not 2<=i<60 or i in blocked or i not in leaders or q.target>=0
                    or q.aux_guard or not 0<q.node<128 or j in field.supply.waves
                    or leaders[i].role not in ROLES or q.team!=leaders[i].team
                    or field.postures.report.get(i,{}).get('combat')
                    or machine_detail(word(sg,0x2b8+248*i+68),q.kind)):
                continue
            row = field.march.march_orders.get(i)
            if not row or word(row,88)!=i or not row[120]&1:continue
            nav = tg[176*j:176*(j+1)]
            if (word(nav,120)!=j or word(nav,124)!=root+144*i or word(nav,128)!=999
                    or word(nav,136) or nav[164]
                    or (word(nav,152)&0x3008b!=9 and not local_walk(q,nav,row))
                    or nav[167]!=q.node or not point(nav,32)):
                continue
            pos = q.x/1000.,q.z/1000.
            start = cell(pos)
            if scene.grid[start[1]*96+start[0]]!=q.node:continue
            obj = objective(field,q,leaders,ownership,row)
            local = not word(nav,152)&8
            # A primary officer settling among friendly soldiers at a
            # snapped guard objective should keep the game's spacing.
            if not obj or dist(pos,centre(obj[1]))<=(2.25 if local and obj[0][0]==5 else 1.75):continue
            if q.sub:
                # Never pull the rear rank past a stationary officer.
                head = leaders[i]
                if dist(pos,(head.x/1000.,head.z/1000.))<2.:continue
            identity = (q.key,q.team,q.actor,q.sub,q.node,obj[0],bool(word(nav,152)&8))
            track = prior.get(j)
            if not track or track.identity!=identity or track.progressed(pos,centre(obj[1])):
                track = Track(identity,pos,frame)
            self.tracks[j] = track
            if track.nudged:continue
            if track.until>frame or frame-track.since>=(LOCAL_STALL if local else STALL):
                if local and not free_actor(field,q,root):
                    self.tracks.pop(j)
                    continue
                waiting.append((track.since,j,track,nav,row,start,obj[1]))
        if not waiting:return
        gates = siege_gates(scene,field.g.read,field.p,gates)
        if gates is None:return
        state = gate_key(gates)
        planned = False
        for _,j,track,nav,row,start,goal in sorted(waiting):
            q = groups[j]
            if track.until>frame:
                if track.doors!=state or cell(track.anchor)!=start:
                    self.tracks.pop(j)
                    continue
            else:
                # Budget a single route search per sample, even in a crowd.
                if planned:continue
                planned = True
                held = {k for k,s in ownership.items() if s==q.team}
                result = alternate(scene,gates,held,start,goal,track.avoid)
                track.since = frame
                if not result:
                    track.avoid = frozenset()
                    continue
                track.anchor = (q.x/1000.,q.z/1000.)
                track.step,track.avoid = result
                if (not word(nav,152)&8 and dist(centre(track.step),centre(goal))
                        >dist(track.anchor,centre(goal))+.5):
                    continue
                track.doors,track.until = state,frame+60
            if self.issue(field,q,sg,nav,row,track.step):
                if not word(nav,152)&8:
                    # One request until the officer starts making progress.
                    track.nudged = True
                totals = field.tempo_totals
                totals['march_sidesteps'] = totals.get('march_sidesteps',0)+1
