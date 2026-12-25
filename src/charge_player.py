"""Read-only identification of the local player's native SM5 Musou windup."""
from struct import Struct,error
import actor_layout as layout

_WORD=Struct('<I')
_LIFE=Struct('<ff')
_WINDUP=_WORD.pack(420)
_DESCRIPTOR=_WORD.pack(0x71ffbc)


class _Exact:
    """A missing word must not become a valid zero role, team or slot."""
    __slots__=('game','h','scene')
    def __init__(self,game):
        self.game=game
        self.h=game.h
        self.scene=game.scene

    def read(self,address,size):
        raw=self.game.read(address,size)
        if raw is None or len(raw)!=size:raise OSError('incomplete player record')
        return raw


def _snapshot(read,actor):
    body=read(actor,0x160)
    maximum,hp=_LIFE.unpack_from(body,0x100)
    descriptor=_WORD.unpack_from(body,0x15c)[0]
    if (body[0x58:0x5c]!=_WINDUP or body[0xe8]&0x20 or
            not 0<hp<=maximum<=20000 or descriptor&3 or not 0x10000<=descriptor<0x80000000):
        return None
    # Match the active player object and move key, distinct from NPC slot 0.
    if (body[:4]!=_WORD.pack(0x71fa64) or not body[8]&1 or body[0x38:0x3a]!=b'\0\0' or
            body[0x14c:0x150]!=_WORD.pack(0x7b5898+0x7c)):
        return None
    return body[4:8]+body[12:16],descriptor


def player_charge(field):
    """Return (player actor, current descriptor) or None. Never modify either."""
    try:
        actor=field.a-layout.GAP
        # One cheap motion read for the ordinary, non-charging case. Some
        # offline NPC fixtures do not map the separate player table at all.
        if field.g.read(actor+0x58,4)!=_WINDUP or not field.good():return None
        if field.g.scene is not field.scene:return None
        game=_Exact(field.g)
        before=_snapshot(game.read,actor)
        if not before:return None
        # Player.identity also checks Observer.valid, both formation links,
        # the playable officer and the game's alternate movement key. Import
        # only after combat has loaded, as both helpers import combat.
        from player_mobility import Player
        player=Player(game,(field.p,field.a))
        identity,descriptor=before
        if player.actor!=actor or player.identity()!=identity:return None
        if game.read(descriptor,4)!=_DESCRIPTOR:return None
        # A release, hit, grab, model change or recycled actor during reads
        # must never make the previous motion's descriptor eligible.
        if (not field.good() or field.g is not game.game or field.g.scene is not game.scene
                or field.scene is not game.scene or field.a!=player.a or field.p!=player.p):return None
        # The proxy can be replaced while its old actor still carries 420.
        if player.identity()!=identity:return None
        if _snapshot(game.read,actor)!=before:return None
        return actor,descriptor
    except (OSError,error,OverflowError,AttributeError,TypeError,ValueError,AssertionError):
        return None
