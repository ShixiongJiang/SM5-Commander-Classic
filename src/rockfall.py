"""Shared battle-clock durations for prepared and special-skill 落石."""

ROCK_LIMIT = 20
ROOT_MIN = 5
ROOT_LIMIT = 90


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
    extra = (ROOT_LIMIT - ROOT_MIN) * _intellect(source_zhi)**2
    return ROOT_MIN + extra * (1 - _intellect(target_zhi)**3)
