"""TC character layout selected once per launcher session.

The 300 formation IDs, 100 mount records and player-seat marker 600 are
independent of the active-character pool. Offline tools always default to the
original geometry. Only the one-shot launcher hands its verified layout to the
game workers, after the complete matching TC layout has been installed.
"""
import os


def _session(env):
    run = env.get('SM5_COMMAND_RUN', '')
    if len(run) != 24 or not all(c in '0123456789abcdef' for c in run):
        return 0
    fields = env.get('SM5_ACTOR_SESSION', '').split('/')
    if len(fields) != 3 or fields[0] != run or not fields[1].isdigit():
        return 0
    try:
        base = int(fields[2], 16)
    except ValueError:
        return 0
    if 0x1000000 <= base <= 0x7ff00000 and not base % 4096:
        return base
    return 0


CONTACT_DATA = _session(os.environ)
EXPANDED = bool(CONTACT_DATA)
SESSION_PID = int(os.environ['SM5_ACTOR_SESSION'].split('/')[1]) if EXPANDED else None
SESSION_TAG = b'SM5-TC-crowd-300-5'.ljust(32,b'\0')
SESSION_OFFSET = 0x1ffe0
COUNT = 300 if EXPANDED else 150
EMPTY = 450 if EXPANDED else 150
BODY = 0x47000 if EXPANDED else 0x1410
FIRST = BODY + 0x90
GAP = BODY - 0xe30
BODY_RANGE = 0x9a090 if EXPANDED else 0x46f00
META = 0x72400 if EXPANDED else 0x32200
FIELD_RANGE = 0x75800 if EXPANDED else 0x35200
AI = 0x31000 if EXPANDED else 0xfb40
BEFORE = 0x44fa0 if EXPANDED else 0x34fa0
SIM = 0x78340 if EXPANDED else 0x72340
STAGE = SIM + 0x54fe0
QUEUES = 0x75e00 - SIM if EXPANDED else 0x54600
QUEUE_BYTES = 4 * COUNT
