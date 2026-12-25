"""Resume a stalled move off a rampart using the stairs and a real gate.

Only steer the primary squad's next local step. Leave the original order,
current region and actor positions alone. SM5 still walks the entire route.
"""
import actor_layout as slots_tc
from dataclasses import dataclass
from math import dist
from struct import iter_unpack, pack
from types import SimpleNamespace

from campaign import ROLES, gate_count
from independent import GATES, GATE_SIZE
from march_recovery import SAMPLE, STALL, LOCAL_STALL, free_actor, objective
from retreat_route import cell, centre, crossing, exits, gate_key, path, primary_only, siege_gates
from retreat_speed import point, word
from siege import REGIONS, REGION, WAYS, gate_details, machine_detail, wall_walk
from vision import read_gates


def walk_nodes(field, count):
    read, p = field.g.read, field.p
    raw = read(p+GATES, count*GATE_SIZE)
    if not raw or len(raw) != count*GATE_SIZE:
        return set()
    def tile(x,z):
        return read(p+0x57cd8+6*(96*x+z), 2) or b''
    nodes = set()
    for a in range(0, len(raw), GATE_SIZE):
        nodes.update(wall_walk(raw[a:a+GATE_SIZE], tile)[1])
    return nodes


def connections(field, node):
    raw = field.g.read(field.p+REGIONS+REGION*node+WAYS, 24)
    if not raw or len(raw) != 24:
        return set()
    return {dst for dst, out, back in iter_unpack('3B',raw) if out == back == 2}


def route(field, nodes, doors, held, start, goal, attack=False):
    """Require a complete path to the objective, using live stair links.

    The terrain file still lists drops which Siege.wall closed in the battle.
    A grid search using that file alone walks into the parapet at 虎牢關.
    """
    scene = field.scene
    view = SimpleNamespace(area=scene.area, grid=scene.grid, cells=scene.cells, forts={-1:goal})
    blocked = set()
    links = exits(scene.area)
    for src in nodes:
        live = connections(field, src)
        for a,b in links:
            if a == src and (b not in live or (b,a) not in links):
                blocked.update(crossing(scene.area,a,b))
    region = scene.grid[96*goal[1]+goal[0]]
    targets = [goal]
    if attack and region in doors and not any(state == 3 for *_,state in doors[region]):
        # A sealed hostile fort is an objective, never a walkable shortcut.
        # Find a legal approach on the *outside* of one of its actual doors.
        targets = sorted({a for x,z,out,state in doors[region]
                          for a,b in crossing(scene.area,out,region)
                          if dist((x,z),((a[0]+b[0]+1)/2,(a[1]+b[1]+1)/2)) <= .85},
                         key=lambda tile:(dist(start,tile),tile))
    for dest in targets:
        steps = path(view, doors, held | {-1}, start, -1, blocked, dest=dest)
        if steps:
            break
    else:
        return ()
    # Never use a second layer over a gate or a multi-tile bridge as a stair.
    upper = primary_only(scene.area)
    prior = start
    for i,tile in enumerate(steps):
        k = 96*tile[1]+tile[0]
        if dist(prior,tile) != 1 or upper[k] != 128:
            return ()
        if scene.grid[k] not in nodes:
            return tuple(steps[:i+1])
        prior = tile
    return ()


@dataclass
class Departure:
    identity: tuple
    anchor: tuple
    since: int
    course: tuple = ()
    doors: tuple = ()
    retry: int = 0


class WallDeparture:
    def __init__(self):
        self.clear()

    def clear(self):
        self.last = self.pending = self.scene = None
        self.scan_after = 0
        self.tracks = {}
        self.nodes = set()

    def address(self, field, slot, old, new):
        if (self.pending == (slot,old,new) and 0 < slot < 300 and len(old) == len(new) == 1
                and 0 < old[0] < 128 and 0 < new[0] < 128 and old != new):
            return field.ai + 176*slot + 169

    def _scripted(self,field,i):
        # Wait for the script's actual release event. Unknown story state is
        # unsafe only for slots assigned a dedicated mission in this script.
        if i not in self.story:
            return False
        from story_ai import completed
        ptr = field.g.read(0x75d550,4)
        if not ptr or len(ptr) != 4:
            return True
        done = completed(SimpleNamespace(scene=field.scene,read=field.g.read,
                                         channel=SimpleNamespace(manager=word(ptr,0)),
                                         start=field.p+slots_tc.STAGE))
        return done is None or any(done & m.start and not done & m.end for m in self.story[i])

    def _issue(self, field, q, sg, nav, row, tile, key):
        i,j = q.owner,q.slot
        read = field.g.read
        root = field.ai-0x2d00
        node = field.scene.grid[96*tile[1]+tile[0]]
        def valid():
            if self._scripted(field,i):
                return False
            if word(row,108) in (4,6):
                site = 0x2b8+(60+row[129])*248+32
                if (read(field.p+site,12) != sg[site:site+12]
                        or read(field.p+site+36,4) != sg[site+36:site+40]):
                    return False
            doors = siege_gates(field.scene, read, field.p, read_gates(field.scene,read,field.p))
            if doors is None or gate_key(doors) != key:
                return False
            gates = read(field.p+GATES,self.count*GATE_SIZE)
            if (not gates or len(gates) != self.count*GATE_SIZE
                    or any(i in gate_details(gates[a:a+GATE_SIZE]) for a in range(0,len(gates),GATE_SIZE))):
                return False
            if node != q.node and (node not in connections(field,q.node)
                                   or q.node not in connections(field,node)):
                return False
            return read(field.p+0x57cd8+6*(96*tile[0]+tile[1]),2) == bytes((128,node))
        if (not valid() or read(field.p+0x5020+616*j,12) != sg[0x5020+616*j:0x5020+616*j+12]
                or read(root+144*i+116,4) != row[116:120]):
            return
        x,z = centre(tile)
        desired = pack('<f',1000*x)+nav[36:40]+pack('<f',1000*z)
        changed = nav[32:44] != desired
        if changed:
            if not field.march_recovery.issue(field,q,sg,nav,row,tile,on_wall=q.actor != slots_tc.EMPTY):
                return
            totals = field.tempo_totals
            totals['wall_steps'] = totals.get('wall_steps',0)+1
        # Remote AI also needs the adjoining region for an actual crossing.
        # Never interfere with a visible actor's own transition or reservation.
        if q.actor != slots_tc.EMPTY or q.node == node or nav[169] != q.node:
            return
        squad,owner = 0x5020+616*j,0x2b8+248*i
        fresh = read(root+144*i,144)
        if (not fresh or len(fresh) != 144 or fresh[32:44] != row[32:44]
                or fresh[88:124] != row[88:124] or fresh[128:136] != row[128:136]
                or not valid() or not field.good() or read(0x75d498,4) != pack('<I',root)
                or read(0x7b5898+0x98,8) != bytes(8)
                or read(0x7b5898+0x190,4) != self.secondary
                or read(field.p+owner+32,40) != sg[owner+32:owner+72]
                or read(field.p+squad,81) != sg[squad:squad+81]
                or read(field.ai+176*j+32,12) != desired
                or read(field.ai+176*j+120,52) != nav[120:172]):
            return
        before,after = nav[169:170],bytes((node,))
        self.pending = (j,before,after)
        try:
            field.write('wall_region',j,before,after)
        finally:
            self.pending = None

    def step(self,field,frame,sg,tg,groups,leaders,ownership,gates,blocked):
        scene = field.scene
        if self.scene is not scene or self.last is not None and not 0 <= frame-self.last <= 90:
            self.clear()
            self.scene = scene
            self.count = gate_count(scene) if getattr(scene,'parts',None) else 0
        if not self.count or self.last is not None and frame-self.last < SAMPLE:
            return
        self.last = frame
        prior,self.tracks = self.tracks,{}
        if gates is None or not field.march.march_orders:
            return
        if not self.nodes:
            if frame < self.scan_after:
                return
            self.scan_after = frame+60
            self.nodes = walk_nodes(field,self.count)
            if not self.nodes:
                return
            from story_control import compile_missions
            self.story = {}
            for m in compile_missions(scene):
                self.story.setdefault(m.slot,[]).append(m)
        root = field.ai-0x2d00
        waiting = []
        for i,q in leaders.items():
            j = q.slot
            posture = field.postures.report.get(i,{})
            if (q.node not in self.nodes or i in blocked or not 2 <= i < 60
                    or q.sub or not q.leader or q.role not in ROLES or q.hp <= 0
                    or q.aux_guard or q.target >= 0 or j in field.supply.waves
                    or posture.get('combat') or posture.get('phase') == 'prepare'
                    or not (0 < q.x < 96000 and 0 < q.z < 96000)
                    or machine_detail(word(sg,0x2b8+248*i+68),q.kind)):
                continue
            row = field.march.march_orders.get(i)
            if (not row or len(row) != 144 or word(row,88) != i or not row[120]&1
                    or word(row,108) not in (4,5,6) or word(row,116) or self._scripted(field,i)):
                continue
            obj = objective(field,q,leaders,ownership,row)
            if not obj:
                continue
            goal = obj[1]
            pos = q.x/1000., q.z/1000.
            start = cell(pos)
            if (not goal or scene.grid[96*start[1]+start[0]] != q.node
                    or scene.grid[96*goal[1]+goal[0]] in self.nodes
                    or primary_only(scene.area)[96*goal[1]+goal[0]] in self.nodes):
                continue
            nav = tg[176*j:176*(j+1)]
            remote = q.actor == slots_tc.EMPTY and not q.active
            if (len(nav) != 176 or word(nav,120) != j or word(nav,124) != root+144*i
                    or word(nav,128) != 999 or word(nav,136) or nav[140:152] != b'\xff'*12
                    or nav[164:168] != bytes((0,3,6,q.node)) or nav[169] != q.node
                    or not point(nav,32) or nav[16:28] != nav[48:60] or nav[16:28] != row[64:76]):
                continue
            if remote:
                if word(nav,152) not in (0x9009,0x900d,0x1009,0x100d):
                    continue
            elif (not 1 <= q.actor < slots_tc.COUNT or not q.active&1 or word(nav,152) not in (0x9001,0x9005,0x1001,0x1005)
                  or not free_actor(field,q,root,on_wall=True)):
                continue
            identity = q.key,q.team,q.actor,row[32:44],row[88:116]
            track = prior.get(j)
            if (not track or track.identity != identity
                    or not track.course and dist(pos,track.anchor) > .3):
                track = Departure(identity,pos,frame)
            self.tracks[j] = track
            if frame >= track.retry and frame-track.since >= (STALL if remote else LOCAL_STALL):
                waiting.append((track.retry,j,track,nav,row,start,goal))
        if not waiting:
            return
        doors = siege_gates(scene,field.g.read,field.p,gates)
        self.secondary = field.g.read(0x7b5898+0x190,4)
        if doors is None or not self.secondary or len(self.secondary) != 4:
            return
        key = gate_key(doors)
        planned = False
        for _,j,track,nav,row,start,goal in sorted(waiting):
            q = groups[j]
            if word(self.secondary,0) == q.owner:
                continue
            held = frozenset(k for k,s in ownership.items() if s == q.team)
            if track.doors != (key,held) or start not in track.course:
                if planned:
                    continue
                planned = True
                steps = route(field,self.nodes,doors,held,start,goal,word(row,108)==4)
                track.doors = key,held
                if not steps:
                    track.course = ()
                    track.retry = frame+60
                    continue
                track.course = (start,*steps)
            index = track.course.index(start)
            if index+1 < len(track.course):
                self._issue(field,q,sg,nav,row,track.course[index+1],key)
