"""Build TC equipment edits as (image address, old bytes, new bytes).
No file I/O or game access. Install only before manager construction in an
appropriately sized arena. The caller owns manager sizing and actor ID changes.
"""
from struct import pack

OFFSET = 0x7D000
COUNT = 704
STRIDE = 0xA4
END = OFFSET + COUNT * STRIDE
WORD = lambda x: pack("<I", x)


def edits(offset=OFFSET, count=COUNT):
    """Manager-relative weapon objects. Includes CRT exception cleanup."""
    if offset < 0x47000 or offset % 16 or count < 700 or offset + count * STRIDE > 0x7FFFFFFF:
        raise ValueError("Invalid TC equipment storage")
    changes = []
    # Constructor, destructor, instance init, active release, allocator, SEH.
    for p in (0x4E491C, 0x4E4A3D, 0x4E4BEC, 0x4E4D5C, 0x4FE2B8, 0x6CDCC9):
        changes.append((p, WORD(0x24CD0), WORD(offset)))
    changes.append((0x4FE285, WORD(0x24D0A), WORD(offset + 0x3A)))
    for p in (0x4E4911, 0x4E4A32, 0x4E4BF1, 0x4E4D61, 0x4FE29F, 0x6CDCBC):
        changes.append((p, WORD(300), WORD(count)))
    return tuple(sorted(changes))


def matrices(count=COUNT):
    """Optional independent world+0x38 storage for articulated weapon IDs.
    Requires enough spare TC heap space before world init. The 15 iteration
    CRT ctor/dtor loops are deliberately unchanged since their callbacks
    are no-ops in this version. Real initialization (0x4f4150) and all clear
    passes now visit count records. TC retains ownership of the heap block.
    """
    if not 15 <= count <= 704:
        raise ValueError("Invalid auxiliary matrix capacity")
    # Allocator padding matches the original 15*0x504 + 0x24 allocation.
    new_size = (count * 0x504 + 0x24 + 15) & ~15
    # Preserve branch destinations. INC replaces ADD, CMP sets all flags.
    items = [
        (0x4E8749, WORD(0x4B60), WORD(new_size)),
        (0x4F41C5, bytes.fromhex("83 c0 01 81 c1 04 05 00 00 83 f8 0f"),
         bytes.fromhex("40 81 c1 04 05 00 00 3d") + WORD(count)),
    ]
    for p in (0x4F4159, 0x4E8E30, 0x4E8F84, 0x50076A):
        items.append((p, WORD(15), WORD(count)))
    return tuple(sorted(items))


def mount_ids():
    """Horse attachment return values, if not already handled by caller."""
    return tuple((p, WORD(150), WORD(300)) for p in (0x4FFCAC, 0x4FFD4C))
