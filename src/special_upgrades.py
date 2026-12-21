"""Read-only SM5 skill trees for Commander. Never change learned player skills."""
from dataclasses import dataclass
from campaign import read_record,split

# Record 9 has 49 skill nodes for each of the 41 original playable officers.
# Commander models direct damage, reach and duration. Leave movement, siege
# objects, element status, auras and tactical command to the native game.
NODES=dict(enumerate((
    '猛進','猛進・極','神速指揮','分身','分身・極',
    '覺醒','覺醒・極','破壞','粉碎','滅殺',
    '火矢','冰矢','廣射','速射','大矢','神弓','雷矢',
    '業火','業火・極','延燒','延燒・極','巨岩','巨岩・極','轉岩','轉岩・極',
    '延長','延長・極','破甲','破甲・極','牛步','牛步・極','大喝','戰術指揮'),33))

# Relative officer / soldier damage, area in thousandths of a tile, extra
# formations and seconds. Only the strongest source in each column applies.
# Commander approximates arrow density with a single capped squad pulse.
SCALES={
    33:(0,18,0,0,0), 34:(0,35,0,0,0),
    36:(12,10,0,0,0),37:(25,20,0,0,0),
    38:(10,8,0,0,0),39:(25,18,0,0,0),42:(0,24,0,0,0),
    43:(0,12,0,0,0),45:(0,0,450,1,0),46:(0,15,0,0,0),
    47:(12,10,0,0,0),48:(20,22,250,1,0),
    50:(12,12,0,0,0),51:(32,30,0,0,0),
    52:(0,0,250,0,0),53:(0,0,600,1,0),
    54:(10,10,0,0,0),55:(35,35,0,0,0),
    56:(0,0,200,0,0),57:(0,0,600,1,0),
    58:(0,0,0,0,1),59:(0,0,0,0,2),
}
FAMILY_IDS={'神速':range(33,38),'強襲':range(38,43),'齊射':range(43,50),
            '火計':range(50,54),'落石':range(54,58)}

@dataclass(frozen=True)
class Technique:
    signature:str
    nodes:tuple
    officer:int
    soldier:int
    radius:int
    squads:int
    seconds:int

    def tree(self):
        # Keep the highest rank and hide the superseded basic node.
        return '、'.join(NODES[i] for i in self.nodes if i in SCALES
                        and NODES[i]+'・極' not in (NODES[j] for j in self.nodes))

def load_techniques(families):
    trees=split(read_record(9))
    if len(trees)!=41 or any(len(row)!=49 for row in trees):
        raise ValueError('Unexpected SM5 skill tree layout')
    result={}
    for role,family in families.items():
        nodes=tuple(i for i in trees[role] if i>=33) if role<len(trees) else ()
        if any(i not in NODES or i<58 and i not in FAMILY_IDS[family] for i in nodes):
            raise ValueError(f'Unexpected special family for {role}')
        # Preserve native tree metadata for diagnostics. It must not grant
        # additional Commander damage, radius, duration or target count.
        result[role]=Technique('',nodes,0,0,0,0,0)
    return result
