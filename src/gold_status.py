"""Local, non-stacking gold traits. Resolve only when an order or timer starts."""
from adviser_relief import field


def duration_factor(tactics, dst, src=None):
    return field(tactics).factor(dst, '混亂', src)


def success_factor(tactics, src):
    return field(tactics).chance(src)
