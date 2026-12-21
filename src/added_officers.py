"""Identify the extra named commanders in the deployed scenario."""
from campaign import ROLES, Scene, extension_slots
from deployment import base, free_rows


def added(scene):
    """Return owner -> (side, canonical role) for the initial deployment.

    Compare against slots that were empty in the verified original. Native
    additions need no JSON snapshot. For extensions, deployment.extend has
    already checked the frozen launch plan and decoded its model aliases.
    Never consult pending editor changes. Callers must match the identity
    against the live side and role again before sending an order.
    """
    if not isinstance(scene, Scene):
        return {}
    try:
        native = free_rows(base(scene.index).rows)
    except (OSError, ValueError, KeyError):
        return {}
    extra = scene.extra.keys() & set(extension_slots(scene))
    result = {}
    for owner in sorted(set(native) | extra):
        row = scene.roster.get(owner)
        if not row or owner in scene.escorts:
            continue
        team, role = row[1], row[12]
        if team not in (0, 1, 2) or role not in ROLES:
            continue
        # An extension loads through a same-side host's member list. Check
        # the actual staged identity there, not the host's own leader.
        if owner in extra:
            host, start, count = scene.extra[owner]
            if not (2 <= host < 36 and 1 <= start < start + count <= 9):
                continue
        else:
            host, start = owner, 0
        staged = scene.rows[host]
        raw = staged[12 + 2 * start]
        if staged[1] == team and scene.aliases.get(raw, raw) == role:
            result[owner] = team, role
    return result
