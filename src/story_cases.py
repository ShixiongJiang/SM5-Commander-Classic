"""Native scenario routes that need more than a generic pursuit check.

Each row is (formation slot, any start event, any release event, reason).
Use the battle's current completion flags. The native script owns timers,
intermediate waypoints, pauses, side changes and branch selection. A release
flag may already be set at dispatch, for example the player-character flag
in 赤壁. The rows do not issue orders or grant free attacks.
"""

MOVEMENTS = {
    # e29 also ends the sortie early on contact or the three-minute timeout.
    204: [
        (12, (27,), (29,), '呂布出擊'),
    ],
    # 袁紹 makes two explicit stops. The second leg can be superseded by
    # the order to attack 官渡, and losing 烏巢 interrupts either approach.
    208: [
        (12, (82,), (101, 102, 104, 110, 112, 84), '袁紹前往烏巢東陣地'),
        (12, (83,), (103, 104, 110, 112, 84), '袁紹前往白馬'),
    ],
    # The retreat alternates between moving and waiting for the refugees.
    # Neither a waypoint nor a pause ends the flight. e173 changes the
    # objective to a counterattack. e174 orders it on both branches.
    213: [
        (12, (39,), (173, 174, 175, 177), '劉備撤往渡口'),
        (15, (146,), (149, 152, 173, 174, 175, 177), '張飛長坂橋斷後'),
    ],
    214: [
        (2, (8,), (1, 151, 178, 180), '劉備撤往渡口'),
        (5, (23,), (4, 141, 176, 178, 180), '張飛長坂橋斷後'),
    ],
    # e68 reveals 龐統's allegiance. e71 / e74 resolve his mission.
    # 諸葛亮 must stay at the altar beyond arrival (e78). 黃蓋 only
    # appears with the fire event in this version and has no approach.
    215: [
        (35, (56,), (5, 71, 74), '龐統連環計'),
        (21, (66, 68), (71, 74, 75), '周瑜接應龐統'),
        (23, (77,), (84, 85, 86), '諸葛亮祈風'),
        (2, (101,), (1, 108, 128, 130), '曹操撤離赤壁'),
        (20, (110,), (126, 127), '孫權渡江'),
    ],
    # e5 means a human plays 黃蓋. e122 then only displays a marker.
    # On the other branch e132 boards the vessel, e138 ignites the fleet.
    216: [
        (4, (74, 122), (5, 129, 134, 136, 137, 138, 140, 142, 155), '黃蓋火攻'),
        (14, (146,), (152, 157, 160), '曹操撤離赤壁'),
    ],
    # Yellow's fire ship has its own failure, success and alliance routes.
    217: [
        (27, (29,), (33, 61, 62, 63, 78), '黃蓋火攻'),
    ],
    # Each detachment clears its own pass. Some later events assign a
    # separate named pursuit, which is no longer this movement.
    226: [
        (15, (19,), (21, 23, 25), '黃忠奇襲定軍山'),
        (19, (19,), (23,), '嚴顏奇襲定軍山'),
        (25, (19,), (25,), '雷銅奇襲定軍山'),
    ],
    227: [
        (14, (33,), (34, 47, 55), '夏侯淵迎擊黃忠'),
        (5, (37,), (39, 46, 54), '黃忠奇襲定軍山'),
        (8, (40,), (42, 46, 54), '嚴顏奇襲定軍山'),
        (7, (43,), (45, 46, 54), '法正奇襲定軍山'),
    ],
    # e77 can also place 關平 directly. Only e48 assigns the approach.
    # e51 starts a separate three-waypoint charge after the flood.
    229: [
        (15, (48,), (51, 78, 81), '關平引水'),
        (15, (51,), (55,), '關平突擊聯合軍本陣'),
    ],
    # e47 confirms e18 dispatched the two living officers. The route is
    # different on each branch. e21 and e22 conclude them independently.
    230: [
        (14, (47,), (21, 40, 59), '關羽出城反擊'),
        (15, (47,), (22, 40, 59), '張飛出城反擊'),
    ],
    # Defeating 張翼 ends the duel but 朱然 still has to light the fire.
    233: [
        (7, (33,), (35, 39), '朱然火攻'),
    ],
    234: [
        (2, (34,), (45, 84), '劉備撤入石兵八陣'),
    ],
    238: [
        (13, (24,), (25, 30, 35), '甘寧截擊曹休'),
    ],
}
