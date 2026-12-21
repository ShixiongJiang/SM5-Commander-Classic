"""Destinations for manual 防守地點. Independent of the AI's gate posts.

These are region IDs in the TC terrain files, not fixed pixel rectangles.
Use the entire elevated walkway, including batteries, bends and the spans
between gates. Do not extend an AI siege zone or change a siege route.
"""
from functools import lru_cache
from math import dist
from struct import iter_unpack
from campaign import read_record, split

# Matched to the ramparts and their access paths in each native map. Keep
# stair approaches, the ground outside a gate, and unrelated cliffs separate.
# An artillery crew is not required for the wall to be a player destination.
REGIONS = {
    1:  (49, 50, 51),                              # 虎牢關
    2:  (62, 65, 66, 68, 69, 70, 71, 72, 73, 74), # 下邳
    3:  (82,),                                     # 吳郡
    4:  (64, 65),                                  # 官渡
    5:  (66, 68, 71, 72, 73, 74),                 # 許都
    8:  (98, 100),                                 # 成都
    9:  (49,),                                     # 荊州
    10: (85, 87),                                  # 合淝
    12: (95, 96, 97, 98, 107, 90, 91, 92),         # 樊城, including inner walls
    15: (53, 54),                                  # 石亭
    16: (54, 62, 61, 65, 30, 68, 81),             # 合淝新城
}


@lru_cache(maxsize=18)
def tiles(area):
    """Map (x,z) to the native destination layer, 0 on a plain wall, 1 above a passage."""
    regions = REGIONS.get(area)
    if not regions:
        return {}
    terrain = split(read_record(177+area))[2]
    if len(terrain) != 96*96*5:
        return {}
    result = {}
    for k, (upper, main, _, _, kind) in enumerate(iter_unpack('5B', terrain)):
        x, z = k%96, k//96
        if not x or not z or not 0 < main < 128:
            continue
        if kind == 5 and upper in regions:
            result[x,z] = 1
        elif main in regions and upper == 128:
            result[x,z] = 0
    return result


def walks(scene):
    return tiles(getattr(scene, 'area', None))


def pick(walk, point, ground):
    """A precise hit wins. Keep the existing tolerance beside narrow walks."""
    here = int(point[0]), int(point[1])
    if here in walk:
        return here
    def gap(q):
        return dist((q[0]+.5, q[1]+.5), point)
    near = min(walk, key=gap, default=None)
    return near if near is not None and gap(near) <= 1.6 else ground
