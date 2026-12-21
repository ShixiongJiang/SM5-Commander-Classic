"""Keep the single spectator camera independent of all panel order drafts."""
from math import dist
from campaign import DEPUTY_NAMES, ROLES, name


def identity(q):
    return q.owner, q.team, q.slot, q.role, q.sub


def _officers(sight, owner, team):
    if sight is None:
        return ()
    # Retreat disables scouting. It does not remove the officer from combat.
    if owner in sight.inactive and owner not in sight.withdrawing:
        return ()
    return (q for q in sight.units.get(owner, ())
            if q.owner == owner and q.team == team and 0 < q.slot < 300
            and q.officer_alive and (q.role in ROLES or q.role in DEPUTY_NAMES))


def selected(panel):
    """Resolve a single live officer. The pending command target is irrelevant."""
    owner = panel.sel
    if owner is None or not panel.game.frame or panel.kind in panel.mass_orders:
        return
    chief = panel.game.roles.get(owner)
    deputy = panel.deputy
    if deputy is not None and deputy[:2] != (owner, chief):
        return
    role = chief if deputy is None else deputy[2]
    squad = _officers(panel.ai.sight, owner, panel.side)
    found = [q for q in squad if q.role == role and bool(q.sub) == (deputy is not None)]
    if len(found) == 1:
        return found[0]


class Follow:
    """Lock the live squad slot and officer identity, even when the list changes."""
    def __init__(self, panel, q):
        from follow_camera import Camera
        self.game = panel.game
        self.session = self.game.session
        self.token = panel.ai.token
        self.frame = self.game.frame
        self.chief = self.game.roles[q.owner]
        self.key = identity(q)
        self.name = DEPUTY_NAMES.get(q.role) or name(q.role)
        self.applied = False
        self.camera = Camera(self.game)
        self.reported = None
        self.closing = False
        self.reason = '確認鏡頭'
        self.distance = None

    def status(self, compact=False):
        if self.closing:
            return '正在還原鏡頭'
        if self.applied:
            return '跟隨 '+self.name
        gap = '' if self.distance is None else f' {self.distance:.0f}格'
        if compact:
            return '等候 '+self.name+gap
        return self.name+gap+' · '+self.reason

    def wait_for_data(self):
        """Keep the officer selected without trusting an obsolete actor slot."""
        self.camera.close()
        self.applied = False
        self.reason = '等候戰場資料'
        self.distance = None

    def update(self, panel):
        """Return False only for a lost subject or a different battle."""
        game, ai = panel.game, panel.ai
        if (game is not self.game or game.session != self.session or game.frame < self.frame
                or self.token and ai.token != self.token):
            return False
        self.token = ai.token
        self.frame = game.frame
        owner, team = self.key[:2]
        if game.roles.get(owner) != self.chief:
            return False
        # A failed read is not proof of defeat. Wait for the next full snapshot.
        if ai.sight is None:
            self.wait_for_data()
            return True
        for q in _officers(ai.sight, owner, team):
            if identity(q) == self.key:
                origin = game.units.get(0)
                self.distance = dist(origin, (q.x, q.z)) if origin else None
                self.applied = self.camera.update(q)
                self.reason = getattr(self.camera, 'reason', '模型未載入')
                return True
        return False

    def close(self):
        self.closing = True
        if self.camera is not None:
            self.camera.close()
            self.camera = None
