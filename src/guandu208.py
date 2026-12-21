"""Validated, fixed-length neutral reinforcement cue for SM5 Guandu 208.

Pure functions. Reads and writes of the staged record belong to deployment.py.
Only use when the stock role 38 in reinforcement slot 13 has been replaced.
"""
import scenario

SIZE = 46872
# SHA-256 of the record excluding the command editor's 36 deployment rows.
# Include header offsets, event conditions, text, missions and final padding.
STOCK = "0baac4290e176231030bea0600401322b40efd654eb90dfaad2c27a8fc5b13c6"
NEUTRAL = "af5e1d9a41bbd30acc832197b392af904fef660794f7b9e172a07525e799e679"


def _envelope(raw):
    if not isinstance(raw, (bytes,bytearray)) or len(raw)!=SIZE:
        return None
    return scenario.sha(raw[:200]+raw[4808:])


def is_neutral(raw):
    """Only the exact neutral envelope. The caller must check the row journal."""
    return _envelope(raw)==NEUTRAL


def neutral_208(raw):
    """Preserve all event IDs, branches and tests. Remove 甄宓 presentation."""
    signature = _envelope(raw)
    if signature == NEUTRAL:
        return bytes(raw)
    if signature != STOCK:
        raise ValueError("Unrecognized Guandu 208 record")
    p = scenario.split(bytes(raw))
    events = [scenario.ints(b) for b in scenario.unlist(p[5])]
    if len(events) != 154:
        raise ValueError("Unexpected Guandu layout")
    # 7000 opening. Preserve 張郃's role-specific initialization.
    e = events[1]
    if e[4] != 2 or e[6] != 0 or e[-6:] != [470,20,0,470,38,0]:
        raise ValueError("Unexpected Guandu initialization")
    del e[-3:]
    e[4] = 1
    e[7] -= 12
    # Keep either deployment path and one matching arrival cue, matching
    # generic arrival 138. No address of the voiced line @03164 remains.
    e = events[133]
    a = 8 + (e[5]-e[2])//4
    b = 8 + (e[7]-e[2])//4
    suffix = [30,13,0,10,13,19,30,13,0,0,23]
    if (e[4] != 5 or e[6] != 5 or e[a:b] != [210,13,20,14]+suffix
            or e[b:] != [200,13]+suffix):
        raise ValueError("Unexpected arrival branches")
    left = [210,13,20,14,30,13,0,0,17]
    right = [200,13,30,13,0,0,17]
    e[a:] = left+right
    e[4] = e[6] = 3
    e[7] = e[5]+4*len(left)
    before = len(p[5])
    p[5] = scenario.compile_events(events)
    freed = before-len(p[5])
    texts = scenario.unlist(p[6])
    if (freed != 60 or b'@03164' not in scenario.unlist(p[8])[19]
            or '甄宓'.encode('cp950') not in texts[23]):
        raise ValueError("Unexpected dialogue format")
    # Use the native notice 17 in both branches. Disable the old label,
    # retaining its unused string space so record 209 never moves.
    texts[23] = texts[17].ljust(len(texts[23])+freed,b'\0')
    p[6] = scenario.enlist(texts)
    out = scenario.archive(p)
    if len(out) != len(raw) or out[43488:] != raw[43488:]:
        raise ValueError("Guandu archive boundaries changed")
    if not is_neutral(out) or out[200:4808]!=raw[200:4808]:
        raise ValueError("Unexpected Guandu event or deployment changes")
    return out
