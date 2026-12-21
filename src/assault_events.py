"""Audited native 突擊 launches. The controller checks the live team and role.

An event completion bit identifies the event only. Every admitted officer
has a launch on every possible branch. Alternate routes describe ONE order
per (event, owner). A follow-up waypoint does not start a fresh charge.

Excluded: 200's custom player tile 西路令, 216's fire-ship objective,
227's unreferenced message 5, and ordinary attacks without a scripted
charge (including 呂布's appearance at 虎牢關).
"""
from scenario import ints
from scenario_power import actions


def _move(owner, x, y, selector=36):
    return (220, owner, 4, 14, 0, selector, 0, 0, 1, x, y, 0)


def _capture(owner, site, selector=36):
    return (220, owner, 9, 4, 0, selector, 1, site, 0, 0, 0, 0)


def _attack(owner, target, site=0):
    return (220, owner, 9, 3, 1, target, 0, site, 0, 0, 0, 0)


_CAO_REN = (220, 2, 9, 3, 1, 9, 0, 0, 0, 42, 23, 0)

# Scenario -> launch event -> (campaign role ID, branch 1 action[, branch 2]).
# Preserve even unused fields so edited orders cannot silently inherit 突擊.
_LAUNCHES = {
    # e26 announces 呂布軍團. 侯成 heads to the same HQ. 貂蟬 escorts
    # 呂布 and 宋憲 attacks a different outpost.
    204: {27: [(16, _move(12, 31, 11, 0)), (113, _capture(17, 6, 0))]},
    # e144 activates 趙雲 on both branches. Only e84 issues his attack.
    213: {84: [(10, _attack(13, 36))]},
    # e27 announces 張飛. 周倉 receives the same independent assault order.
    220: {28: [(12, _capture(11, 8)), (132, _capture(15, 8))]},
    # 黃忠, 嚴顏, 雷銅 move together. 夏侯淵 and 曹彰 are responding.
    226: {19: [(31, _move(15, 20, 28)), (103, _move(19, 20, 28)),
               (270, _move(25, 20, 28))]},
    227: {37: [(31, _move(5, 20, 28))]},  # 黃忠 after e36
    228: {17: [(272, _move(21, 20, 28))],  # 李傕
          19: [(67, _move(22, 13, 35))]},  # 郭汜
    # e83 names 關平 only if alive. e51 requires e83 and checks him
    # alive again. His earlier e48 deployment is unrelated.
    229: {51: [(33, _move(15, 30, 42, 2))]},
    # Both routes dispatch 關羽 and 張飛 in e18. e47 requires e18 and
    # both alive to announce it. e19/20 repeat the same e18 routes.
    230: {18: [(11, _move(14, 42, 22), _move(14, 57, 37)),
               (12, _move(15, 42, 22), _move(15, 57, 37))]},
    # Both gates: 呂布 targets 曹仁. Others hold at a gate (9/5).
    232: {14: [(16, _CAO_REN, _CAO_REN)]},
    # e10 announces the coalition. e23 spawns 袁術軍, e24 announces
    # their attack. Only e11 and e25 actually assign the two waves.
    240: {
        11: [(98, _attack(14, 2)), (190, _attack(12, 2)),
             (250, _attack(10, 2)), (165, _attack(9, 2))],
        25: [(101, _capture(20, 2)), (68, _capture(23, 2)), (271, _capture(21, 2)),
             (49, _attack(19, 2, 2)), (223, _attack(22, 2, 2)),
             (278, _attack(24, 2, 2)), (296, _attack(25, 2, 2))],
    },
    # 魏延 starts on side 1. e43 switches him to side 0 before e19
    # directs him toward 蜀軍本陣, then e20-21 target 諸葛亮.
    243: {19: [(32, (220, 17, 4, 14, 0, 16, 1, 18, 0, 0, 0, 0))]},
}

# First condition in each separated launch is "event X completed".
_PRIOR = {
    (204, 27): 26, (213, 84): 144, (220, 28): 27, (227, 37): 36,
    (229, 51): 83, (230, 18): 44, (240, 11): 10, (240, 25): 24,
    (243, 19): 43,
}

# Where the preceding event supplies a necessary order, require it too.
_REQUIRED = {
    213: [(144, b, (200, 13)) for b in (1, 2)],
    243: [(43, 1, (250, 17, 0))],
}

# Only include a later site when it belongs to this charge, not a
# subsequent offensive. Other direct base orders have the site in word 7.
_LATER = {
    (204, 27, 12): (29, _capture(12, 6)),
    (229, 51, 15): (54, (220, 15, 4, 14, 0, 2, 1, 3, 0, 55, 22, 0)),
}


def dispatches(scene):
    """Return launch event -> [(owner, role, branch, action or None)].

    None marks a charge switch. No message, event-power change or generic
    movement alone can qualify a replacement officer or a new scene.
    """
    launches = _LAUNCHES.get(getattr(scene, 'index', None))
    if not launches:
        return {}
    side = 0 if scene.index in (227, 232) else 1
    required = _REQUIRED.get(scene.index, ())
    codes = {row[1][0] for rows in launches.values() for row in rows}
    codes.update(a[0] for _, _, a in required)
    parsed = {(event, branch, tuple(action)) for opcode in codes
              for event, branch, action in actions(scene, opcode)}
    if not all(order in parsed for order in required):
        return {}
    result = {}
    for event, rows in launches.items():
        if event >= len(scene.events):
            continue
        header = ints(scene.events[event][:64])
        if len(header) < 8 or header[0] != event:
            continue
        prior = _PRIOR.get((scene.index, event))
        if prior is not None and header[12:16] != [0, 0, prior, 1]:
            continue
        for role, *orders in rows:
            owner = orders[0][1]
            row = scene.roster.get(owner)
            if (not row or row[1] != side or row[12] != role
                    or owner in scene.escorts or len(orders) != 1 + bool(header[6])):
                continue
            if all((event, b, a) in parsed for b, a in enumerate(orders, 1)):
                result.setdefault(event, []).extend(
                    (owner, role, b, a if a[0] == 220 else None)
                    for b, a in enumerate(orders, 1))
    return result


def objective(scene, event, owner):
    """Return the validated base site for this dispatch, or None."""
    for slot, _, _, order in dispatches(scene).get(event, ()):
        if slot != owner or order is None:
            continue
        later = _LATER.get((scene.index, event, owner))
        if later:
            step, order = later
            if not any(e == step and b == 1 and tuple(a) == order
                       for e, b, a in actions(scene, 220)):
                return None
        return order[7] if order[6] and order[7] in scene.bases else None
    return None
