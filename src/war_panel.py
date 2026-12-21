"""Control mode and terrain preview for battle command panels."""
from campaign import HERE
from war_game import CPU,DUAL,CLASSIC,mode_save,preference,panel_scope
from war_ground import Ground

def status(m):return getattr(m.ai,'status',{}).get('war',{})
def observer(m):
    return m.side==2 or bool(m.side and current(m)==CPU)

def current(m):
    # Frame zero can remain paused indefinitely. Read the latest choice
    # from the editor or F6 even when the field has not published it yet.
    if not getattr(m.game,'frame',1) and (HERE/'war-mode.txt').is_file():
        if m.ai:m.ai.panel_request=None
        return preference(HERE,panel_scope(m))
    mode=status(m).get('mode')
    requested=getattr(m.ai,'panel_request',None)
    if requested:
        if mode!=requested:return CPU
        m.ai.panel_request=None
    return mode or getattr(m.ai,'strategy_mode',None) or preference(HERE,panel_scope(m))

def toggle(m):
    if m.side:return
    mode=DUAL if current(m)==CPU else CPU
    try:mode_save(HERE,mode,panel_scope(m))
    except OSError:
        m.notify('無法儲存對戰模式')
        return
    # Revoke manual control immediately when switching back to CPU.
    # A prior dual-mode sample can still arrive during the next few ticks.
    m.ai.panel_request=mode
    m.ai.strategy_mode=mode
    if getattr(m,'three_armies',False):
        m.notify('雙人 · F6 青軍　F7 赤軍　F9 觀戰' if mode==DUAL else '人機 · F7 赤軍、F9 黃軍觀戰')
    else:m.notify('雙人 · F6 青軍　F7 赤軍' if mode==DUAL else '人機 · 電腦指揮赤軍，F7 觀戰')

def preview(m):
    if not status(m) or current(m)==CLASSIC:return ''
    x,z=(m.mpos[0]-141)/m.scale,(m.mpos[1]-74)/m.scale
    if not (0<=x<96 and 0<=z<96):return ''
    sc=m.game.scene
    gates=getattr(m.ai.sight,'gates',{})
    g=getattr(m,'map_ground',None)
    if not g or g.sc is not sc or g.gates!=gates:
        g=m.map_ground=Ground(sc,gates)
    if not 0<g.node((x,z))<128:return '不可通行'
    lane=g.lane((x,z))[0]
    base=sc.bases.get(sc.cells.get(g.node((x,z))),'')
    return f'{base} {lane}   合攻遞減　將逾3　近兵逾6'

