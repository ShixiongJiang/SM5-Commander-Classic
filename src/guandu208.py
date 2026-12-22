"""Validated, fixed-length reinforcement and morale edits for SM5 Guandu 208.

Pure functions. Reads and writes of the staged record belong to deployment.py.
Only use when the stock role 38 in reinforcement slot 13 has been replaced.
"""
import scenario

SIZE = 46872
# SHA-256 of the record excluding the command editor's 36 deployment rows.
# Include header offsets, event conditions, text, missions and final padding.
STOCK = "0baac4290e176231030bea0600401322b40efd654eb90dfaad2c27a8fc5b13c6"
NEUTRAL = "af5e1d9a41bbd30acc832197b392af904fef660794f7b9e172a07525e799e679"
# Accept only the exact old +800 event envelope for journal recovery.
PREVIOUS_800 = "daa1c79ea8a6f65c9af6fab23415f0399e8cabe6c9466ea86650cd6348f98635"
WUCHAO_MORALE = 400

# Byte offsets of the amount in the last [310, 0, amount, 1] action on
# branch 1 of e89 (白馬), e91 (延津) and e112 (烏巢). These positions apply
# only to the fingerprinted NEUTRAL record, after the arrival cue edit.
_AMOUNTS = (29208, 29592, 35360)
_ORIGINAL = (-30, -30, 120)


def _envelope(raw):
    if not isinstance(raw, (bytes,bytearray)) or len(raw)!=SIZE:
        return None
    return scenario.sha(raw[:200]+raw[4808:])


def _morale(raw, *, reverse=False):
    if type(WUCHAO_MORALE) is not int or not 0 <= WUCHAO_MORALE <= 1000:
        raise ValueError("Invalid Wuchao morale amount")
    old, new = _ORIGINAL, (0, 0, WUCHAO_MORALE)
    if reverse:
        old, new = new, old
    out = bytearray(raw)
    for pos, expected, amount in zip(_AMOUNTS, old, new):
        if out[pos-8:pos+8] != scenario.pack(310, 0, expected, 1):
            raise ValueError("Unexpected Guandu morale action")
        # e96 still needs the completion flags of e89 and e91. Keep the
        # native branches, messages, normal base losses and flag updates.
        out[pos:pos+4] = scenario.pack(amount)
    return bytes(out)


def is_neutral(raw):
    """Recognize the previous release and this exact staged revision.

    Undo only the three expected amounts, then check the complete original
    neutral fingerprint. The deployment journal separately guards the rows.
    """
    signature = _envelope(raw)
    if signature in (NEUTRAL, PREVIOUS_800):
        return True
    if signature is None:
        return False
    try:
        return _envelope(_morale(raw, reverse=True)) == NEUTRAL
    except ValueError:
        return False


def neutral_208(raw):
    """Stage the saved Guandu deployment without modifying the input archive."""
    if _envelope(raw) == PREVIOUS_800:
        # Normalize just the three known amounts, retaining the deployment rows.
        restored = bytearray(raw)
        for pos, amount in zip(_AMOUNTS, _ORIGINAL):
            restored[pos:pos+4] = scenario.pack(amount)
        raw = bytes(restored)
    if _envelope(raw) not in (STOCK, NEUTRAL) and is_neutral(raw):
        return bytes(raw)
    return _morale(_reinforcement(raw))


def _reinforcement(raw):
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
    if _envelope(out)!=NEUTRAL or out[200:4808]!=raw[200:4808]:
        raise ValueError("Unexpected Guandu event or deployment changes")
    return out
