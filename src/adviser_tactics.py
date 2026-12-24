"""Army-wide tactic odds, independent of AI skill, income and caster stats."""

MAX_POINTS = 40.


def influence(zhi):
    # Smooth midrange, steep elite tail. The two coefficients anchor
    # 100 vs 60 at 40 points and 100 vs 99 at 10 points.
    value = min(100, max(1, zhi)) / 100.
    return 13.031081897253895 * value**4 + 28.657746354938435 * value**40


def adjustment(source_zhi, target_zhi):
    """Signed percentage points. An unidentified army gives neither side a bonus."""
    if not source_zhi or not target_zhi:
        return 0.
    delta = influence(source_zhi) - influence(target_zhi)
    return min(MAX_POINTS, max(-MAX_POINTS, delta))


def adjusted(chance, source_zhi, target_zhi, *, ceiling=100., guaranteed=False):
    """Apply after officer and aura effects. Never consume recognition chance."""
    if guaranteed:
        return chance
    return min(ceiling, max(0., chance + adjustment(source_zhi, target_zhi)))


def army_zhi(scene, side, advisers=None):
    """Use the appointed 軍師, or the commander after a confirmed defeat.

    The report can come from AdviserClock or its JSON equivalent. A synthetic
    encounter without army appointments has no additional advantage.
    """
    from advisers import assignments
    from campaign import ROLES
    if side is None or not getattr(scene, 'roster', None):
        return None
    chief, officer = assignments(scene).get(side, (None, None))
    report = (advisers or {}).get(str(side), {})
    role = scene.roster[officer][12] if officer is not None else None
    if role is None or (report.get('defeated') is True and report.get('chief') == chief
                        and report.get('owner') == officer and report.get('role') == role):
        role = scene.roster[chief][12] if chief is not None else None
    if role in ROLES:
        return min(100, max(1, ROLES[role][4]))


def adviser(scene, side, pairs=None):
    from campaign import ROLES, name
    if pairs is None:
        from advisers import assignments
        pairs = assignments(scene)
    chief, strategist = pairs.get(side, (None, None))
    for slot in (strategist, chief):
        row = getattr(scene, 'roster', {}).get(slot)
        if row and len(row) > 12 and row[1] == side and row[12] in ROLES:
            return name(row[12]), min(100, max(1, ROLES[row[12]][4]))
    return '無軍師', 60


def succession(c, side):
    """Return the live chief's name and 智 only after this army's adviser is routed."""
    status = getattr(c, 'status', None) or {}
    reports = status.get('advisers')
    report = reports.get(str(side)) if isinstance(reports, dict) else None
    if not isinstance(report, dict) or report.get('defeated') is not True:
        return None
    scene = getattr(getattr(c, 'b', None), 'scene', None)
    frame, stamp = getattr(c, 'frame', None), status.get('frame')
    token = getattr(c, 'token', None)
    if (not scene or not token or status.get('token') != token or status.get('scenario') != scene.index
            or not frame or not isinstance(stamp, int) or not -60 <= frame-stamp <= 180):
        return None
    chief, officer = getattr(c, 'advisers', {}).get(side, (None, None))
    row = scene.roster.get(officer)
    if (not row or row[1] != side or report.get('owner') != officer
            or report.get('role') != row[12] or report.get('chief') != chief):
        return None
    from campaign import ROLES, name
    from command_points import commander_role
    role = commander_role(c.b, side)
    if role in ROLES:
        return name(role), min(100, max(1, ROLES[role][4]))


def controller_zhi(c, side):
    """Actual officer rating for the command panel, including live succession."""
    scene = getattr(getattr(c, 'b', None), 'scene', None)
    if side is None or not getattr(scene, 'roster', None):
        return None
    pairs = getattr(c, 'advisers', None)
    if pairs is None or side not in pairs:
        return army_zhi(scene, side)
    if pairs[side] == (None, None):
        return None
    current = succession(c, side) or adviser(scene, side, pairs)
    return current[1]


def contest(scene, source, target, affiliations=None, adviser_zhi=None):
    """Resolve the two actual armies, including separate red and yellow commands."""
    sides = affiliations or {}
    def rating(q):
        side = sides.get(q.owner, q.team)
        if adviser_zhi is not None:
            return adviser_zhi.get(side)
        return army_zhi(scene, side)
    return rating(source), rating(target)
