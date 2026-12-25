"""Local combat choices. Rates are per free decision, never per frame."""
from dataclasses import dataclass
from functools import lru_cache

LIGHT, HEAVY, ROLL, GUARD = 50, 51, 60, 61
NAMES = {LIGHT:'light', HEAVY:'heavy', ROLL:'roll', GUARD:'guard'}
# No global RNG calls. Combat blocks, special draws and hit RNG keep their streams.
def draw(frame, actor, target, channel):
    x=(frame*0x9e3779b1+actor*0x45d9f3b+target*0x6c8e9cf5+channel*0x27d4eb2d)&0xffffffff
    x=((x^(x>>16))*0x7feb352d)&0xffffffff
    x=((x^(x>>15))*0x846ca68b)&0xffffffff
    return (x^(x>>16))/4294967296.

def curve(n):
    return (max(0,min(n,100)-1)/99.)**4

def special_rate(zhi):
    # Preserve the common 60-intelligence clock. This multiplier applies
    # after the existing personality and counter-skill calculation.
    return 1.+(curve(zhi)-curve(60))/(1.-curve(60))

@dataclass(frozen=True)
class Style:
    attack: float
    heavy: float
    guard: float
    roll: float
    rally: float
    squad: int
    special: float

@lru_cache(maxsize=512)
def style(tong,yong,zhi,mei=60):
    t,y,z=map(curve,(tong,yong,zhi))
    return Style(.30+.62*y,.14+.20*y,.32+.10*t+.09*z,
                 .075+.16*z+.045*y,.12+.72*t,2+round(2*t),special_rate(zhi))

def choose(s, threat, guarding, wounded, can_roll, rooted, a, b):
    """Choose at most one input. A strong wind-up favors rolling over blocking."""
    if threat:
        roll=(s.roll+(.22 if threat==2 else 0.)+(.08 if wounded else 0.)) if can_roll and not rooted else 0.
        if a<roll:return ROLL
        if a<min(.91,roll+s.guard+(.06 if wounded else 0.)):return GUARD
        if b<.24*s.attack:return LIGHT
    elif a<s.attack:
        return HEAVY if b<s.heavy+(.38 if guarding else 0.) else LIGHT
    return None  # Leave the native selector in charge.

def pressure(source, target, soldiers, ranged):
    """Calibrated change in expected ordinary contact opportunities.

    Only sets the one-second contact budget. No free hits or second block
    roll. A 60-vs-60 matchup is neutral. Only the present melee share can
    benefit from the leader's coordination.
    """
    ref=style(60,60,60)
    melee=min(1.,soldiers/4.)*(1.-ranged)
    personal=1./(1.+.065*soldiers)
    initiative=.052*(source.attack-ref.attack)*personal
    support=.047*(source.rally-ref.rally)*melee
    response=.042*(target.guard+target.roll-ref.guard-ref.roll)
    return 1.+initiative+support-response
