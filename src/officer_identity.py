"""Ranked tactic rules. Roster labels, signatures and ratings remain in their original files."""
from officer_reactions import REACTIONS
from officer_doctrines import TACTICS as STANDARD

TACTICS = {**STANDARD,
    14:'always weak guard,rescue_line foot attack 80',
    24:'trap self scheme 18,silent_raid foot attack 80',
    29:'river archers tempo 13,joint_watch self guard',
    66:'full friends prepare 1,read_enemy enemy suppress 40',
}

def historical_defaults(role,record):
    if role not in TACTICS:return record
    return dict(record,tactic=TACTICS[role],
                action=REACTIONS.get(record['signature'],record['action']))
