"""Local water, riverbank and ship terrain in native TC world coordinates.

Record 177 + area contains 128 seven-byte node descriptors. Cross-checking
against the original four-texel-per-tile radar, node byte 0 distinguishes
shallow (2, cyan) and deep water (3/4, blue). Surface byte 4 == 8 marks
ship decks, including deck structures not painted as wood on the radar.
Do not classify wooden planks or a map's title as water.
"""
from functools import lru_cache
from struct import iter_unpack

from campaign import TITLES, read_record, split

WIDTH = 96
EMPTY = bytes(WIDTH * WIDTH)


@lru_cache(maxsize=len(TITLES))
def _area_data(area):
    parts = split(read_record(177 + area))
    nodes = tuple(iter_unpack('<7B', parts[0]))
    grid = parts[2][1::5]
    if len(nodes) != 128 or len(grid) != len(EMPTY):
        return EMPTY, frozenset()
    channels = {i for i, node in enumerate(nodes) if i and node[0] in (2, 3, 4)}
    decks = {i for i, node in enumerate(nodes) if i and node[4] == 8}
    wet = bytearray(EMPTY)
    for i, region in enumerate(grid):
        if region in channels:
            # One adjacent terrain cell, diagonals included. Shoreline
            # expansion comes from open water only, never from another bank.
            z, x = divmod(i, WIDTH)
            for v in range(max(0, z - 1), min(WIDTH, z + 2)):
                for u in range(max(0, x - 1), min(WIDTH, x + 2)):
                    j = v * WIDTH + u
                    if 0 < grid[j] < 128:
                        wet[j] = 1
        elif region in decks:
            wet[i] = 1
    return bytes(wet), frozenset(node for i, node in enumerate(grid) if wet[i])


def _data(scene):
    area = getattr(scene, 'area', None)
    if type(area) is not int or not 0 <= area < len(TITLES):
        return EMPTY, frozenset()
    return _area_data(area)


def water_mask(scene):
    """One byte per terrain cell, indexed by z * 96 + x. Shared across sides."""
    return _data(scene)[0]


def near_water(scene, x, z):
    """Coordinates in world units. A tile spans 1,000 units on either axis."""
    if not (0 <= x < 96000 and 0 <= z < 96000):
        return False
    return bool(water_mask(scene)[int(z // 1000) * WIDTH + int(x // 1000)])


def water_sites(scene):
    """A fort is waterside if any tile of its actual footprint qualifies."""
    nodes = _data(scene)[1]
    return frozenset(site for node, site in getattr(scene, 'cells', {}).items()
                     if node in nodes)


def water_site(scene, site):
    return site in water_sites(scene)
