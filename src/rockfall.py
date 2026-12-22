"""Shared battle-clock durations for prepared and special-skill 落石."""

ROCK_LIMIT = 20
ROOT_MIN = 5
ROOT_LIMIT = 90
AUTO_ROOT_LIMIT = 15
AUTO_ROOT_CHANCE = .30
AUTO_TARGETS = 2


def _intellect(zhi):
    return (max(1, min(100, zhi)) - 1) / 99


def rock_seconds(zhi, extension=0, *, prepared=False):
    # The paid cliff trap lasts 5 s at 智 60 and 20 s at 100.
    # Ordinary special-skill casts keep their existing quadratic progression.
    exponent = 5 if prepared else 2
    base = round(4 + (ROCK_LIMIT - 4) * _intellect(zhi)**exponent)
    return max(3, min(ROCK_LIMIT, base + extension))


def root_seconds(source_zhi, target_zhi):
    """One timer per struck formation. 智 100 resists all but the old five seconds."""
    return _duration(source_zhi, target_zhi, ROOT_LIMIT)


def auto_root_seconds(source_zhi, target_zhi):
    """Automatic 落石 only. The prepared trap keeps its full 90-second scale."""
    return _duration(source_zhi, target_zhi, AUTO_ROOT_LIMIT)


def _duration(source_zhi, target_zhi, limit):
    extra = (limit - ROOT_MIN) * _intellect(source_zhi)**2
    return ROOT_MIN + extra * (1 - _intellect(target_zhi)**3)


def auto_root_roll(token, team, owner, started, target):
    """A battle-local draw, independent of camera, victim slots and hit order."""
    from hashlib import blake2s
    seed = (token if isinstance(token, int) else
            int.from_bytes(blake2s(str(token).encode(),digest_size=4).digest(),'big'))
    # Use a separate 32-bit draw so a failed check never changes a later skill roll.
    n = (seed ^ (team*0x9E3779B9) ^ (owner*0x85EBCA6B) ^
         (started*0xC2B2AE35) ^ (target*0x27D4EB2F) ^ 0x51D7348D) & 0xffffffff
    n = ((n ^ (n >> 16)) * 0x7FEB352D) & 0xffffffff
    n = ((n ^ (n >> 15)) * 0x846CA68B) & 0xffffffff
    return ((n ^ (n >> 16)) >> 8) / (1 << 24)
