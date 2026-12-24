"""Per-battle announcements. Only accepted, paid decisions enter the feed."""
from collections import deque
from dataclasses import dataclass,replace
from confusion import FPS

TEXT='#14141c'
SITE='#926d06'
# Native report code 4 already provides the yellow/gold palette via SITE.
ARMY=('#143b96','#a32228',SITE)
FORT={'攻城':'進攻','守城':'守衛','突擊':'突擊','撤退':'撤往','大撤退':'大撤退，撤往'}
OFFICER={'敵將':'討伐','追殺':'追殺','迎擊':'迎擊','護衛':'護衛','支援':'支援'}
ACTION={'火計準備':'準備火計','落石準備':'準備落石','突擊準備':'準備突擊','待機':'原地待命','隱藏':'隱藏行蹤',
        '解除隱藏':'解除隱藏','原地防守':'原地防守'}

@dataclass(frozen=True)
class Notice:
    spans:tuple
    cast_id:str=None
    tile:tuple=None
    officer:tuple=None
    private:int=None
    issued:int=None
    participants:tuple=()

    @property
    def text(self):
        return ''.join(word for word,_ in self.spans)

    def current(self,ctrl):
        """A departed officer can leave a name and scripted role in the slot."""
        b=ctrl.b
        for slot,role,side in self.participants:
            if slot not in b.units or b.roles.get(slot)!=role:return False
            if side is not None and ctrl.side(slot)!=side:return False
        return True

    def map_point(self,ctrl,viewer):
        """Orders use tile centres. Officers use only the viewer's visible contact."""
        if self.private is not None and self.private!=viewer:return
        if self.tile is not None:
            return self.tile[0]+.5,self.tile[1]+.5
        if self.officer:
            slot,role=self.officer
            if role is not None and ctrl.b.roles.get(slot)==role:
                return ctrl.map_position(slot,viewer)

class OrderFeed:
    def __init__(self):
        self.pending=deque()
        self.active=None
        self.last=None
        self.elapsed=0
        self.resolved=set()

    def enqueue(self,notice):
        if notice.cast_id:
            # Reserve the next line for tactics without interrupting an order
            # already on screen. Keep simultaneous casts in their original order.
            index=next((j for j,item in enumerate(self.pending) if not item.cast_id),len(self.pending))
            self.pending.insert(index,notice)
        else:
            self.pending.append(notice)

    def discard_departed(self,ctrl):
        # Never touch the game's current line. Only pending instructions
        # refer to living units. Cast results and armed traps are history.
        if self.pending and any(not item.current(ctrl) for item in self.pending):
            self.pending=deque(item for item in self.pending if item.current(ctrl))

    def resolve(self,event):
        """Complete the paid cast's own line, even if already visible."""
        uid=event.get('id')
        if not uid or uid in self.resolved or 'success' not in event:return
        self.resolved.add(uid)
        if event['success']:
            result=f"成功，持續{event['seconds']:g}秒" if 'seconds' in event else '成功'
        elif '被識破' in event['text']:
            result='被識破'
        else:
            result='未生效'
        def complete(item):
            # An unsuccessful feint never sends the target to the false destination.
            return replace(item,spans=item.spans[:-1]+(('　'+result,SITE),),
                           tile=item.tile if event['success'] else None)
        if self.active and self.active.cast_id==uid:
            self.active=complete(self.active)
            self.elapsed=0
            self.last=None
            return
        for j,item in enumerate(self.pending):
            if item.cast_id==uid:
                self.pending[j]=complete(item)
                return
        # Reconnecting to an ongoing battle can miss the initial submission.
        # The battle clock snapshots both names at resolution, before slot reuse.
        side=event.get('command_side',event.get('side'))
        if side in (0,1,2):
            tile=tuple(event['point']) if event['success'] and event.get('point') else None
            self.enqueue(Notice(((event['text'],ARMY[side]),),uid,tile,
                                (event.get('target'),event.get('target_role'))))

    def suspend(self):
        self.last=None

    def show(self,frame):
        """Use battle time. Preserve every order during bursts and pauses."""
        if self.active is not None:
            if self.last is not None:self.elapsed+=max(0,frame-self.last)
            self.last=frame
            duration=(2 if self.pending else 3.5)*FPS
            if self.elapsed<duration:return self.active
            # Briefly separate identical consecutive commands.
            if self.pending and self.elapsed<duration+FPS//6:return None
            self.active=None
        if self.pending:
            self.active=self.pending.popleft()
            self.last=frame
            self.elapsed=0
        return self.active

def announce(c,side,i,kind,target=None,cast_id=None):
    """Snapshot live aliases, squad numbers and target names before slots change."""
    feed=getattr(c,'order_feed',None)
    if feed is None:return
    b=c.b
    scene=getattr(b,'scene',None)
    names=getattr(b,'names',{})
    def name(slot,default='部隊'):
        if slot in names:return names[slot]
        if slot in getattr(scene,'roster',{}):
            from campaign import unit_name
            return unit_name(slot,scene.roster[slot])
        return default
    def enemy_colour(slot):
        owner=c.side(slot) if hasattr(c,'side') else None
        if owner not in (0,1,2) or owner==side:
            row=getattr(scene,'roster',{}).get(slot)
            owner=row[1] if row else None
        return ARMY[owner] if owner in (0,1,2) and owner!=side else ARMY[int(side==0)]
    chief=getattr(scene,'chiefs',{}).get(side)
    tile=None
    subject=i
    color=ARMY[side]
    spans=[(name(chief,('青軍主將','赤軍主將','黃軍主將')[side]),color),('下令：',TEXT)]
    if kind not in ('大撤退','總攻'):
        spans.append(('本隊' if i==chief else name(i),color))
    if kind=='總攻':
        # The shared reservation emits one notice. Point at the objective,
        # never the first selected formation to deliver its order.
        action,goal=target
        spans.append(('各隊總攻',TEXT))
        if action=='攻城':
            subject=None
            tile=getattr(scene,'forts',{}).get(goal)
            spans.append((getattr(scene,'bases',{}).get(goal,'據點'),SITE))
        elif action=='敵將':
            subject=goal
            spans.append((name(goal),enemy_colour(goal)))
        else:return
    elif kind in ('挑釁','離間','偽報'):
        enemy=target[0] if kind=='偽報' else target
        subject=enemy
        spans.extend((('對',TEXT),(name(enemy),enemy_colour(enemy)),('施展',TEXT),(kind,SITE)))
        if kind=='偽報':tile=tuple(target[1])
    elif kind in FORT:
        tile=getattr(scene,'forts',{}).get(target)
        spans.extend(((FORT[kind],TEXT),(getattr(scene,'bases',{}).get(target,'據點'),SITE)))
    elif kind in OFFICER:
        subject=target
        friendly=kind in ('護衛','支援')
        spans.extend(((OFFICER[kind],TEXT),(name(target),color if friendly else enemy_colour(target))))
    elif kind=='回防城門':
        tile=tuple(target)
        spans.append((kind,TEXT))
    elif kind in ('移動','守點'):
        tile=tuple(target)
        base=scene.base_at(tile[0]*1000+500,tile[1]*1000+500) if hasattr(scene,'base_at') else None
        location=getattr(scene,'bases',{}).get(base)
        spans.extend((('移往' if kind=='移動' else '駐守',TEXT),
                      (location or '指定地點',SITE if location else TEXT)))
    else:
        if kind=='隱藏' and target is not None:tile=tuple(target)
        spans.append((ACTION.get(kind,kind),TEXT))
    spans.append(('！',TEXT))
    roles=getattr(b,'roles',{})
    role=roles.get(subject)
    participants=()
    if not cast_id:
        named=[chief]
        if kind not in ('大撤退','總攻'):named.append(i)
        if kind in OFFICER or kind=='總攻':named.append(subject)
        # A tile marker alone cannot identify the recipient of a withdrawal.
        # In a mass command the first unit is only the shared billing handle.
        participants=tuple((slot,roles[slot],c.side(slot) if hasattr(c,'side') else None)
                           for slot in dict.fromkeys(named)
                           if slot is not None and slot in roles and slot in getattr(b,'units',()))
    feed.enqueue(Notice(tuple(spans),cast_id,tile,(subject,role),
                        side if kind in ('隱藏','火計準備','落石準備') else None,getattr(c,'frame',None),
                        participants))

def preparation_notice(c,event):
    """Serialize starts, interruptions and activations through the native report queue."""
    from campaign import name
    feed=c.order_feed
    uid,kind,phase=event['id'],event['kind'],event['phase']
    if (uid in feed.resolved or kind not in ('火計準備','落石準備') or
            phase not in ('start','cancel','ready','trigger')):return
    side,i,role=event.get('command_side',event.get('team')),event['source'],event['role']
    active=feed.active and feed.active.cast_id==uid
    line=feed.active if active else next((n for n in feed.pending if n.cast_id==uid),None)
    # A routed caster has no live side when the field rejects delivery.
    if line is not None:side=line.private
    if side not in (0,1,2):return
    feed.resolved.add(uid)
    b=c.b
    # Preserve an alias only if the same officer still occupies this slot.
    current=b.roles.get(i)==role
    actor=getattr(b,'names',{}).get(i,name(role)) if current else name(role)
    spell=kind[:-2]
    if phase=='start' and line:return line.text
    if phase=='cancel' and line:
        # Rejected at receipt. Finish the one original command line.
        text=replace(line,spans=line.spans[:-1]+(('，未生效！',TEXT),))
        if active:feed.active=text
        else:feed.pending[feed.pending.index(line)]=text
        return text.text
    spans=[(actor,ARMY[side])]
    if phase=='trigger':
        site=getattr(b.scene,'bases',{}).get(event.get('site'))
        if site:spans.extend((('在',TEXT),(site,SITE)))
        spans.extend((('發動',TEXT),(spell,SITE),('！',TEXT)))
    else:
        status={'start':'開始準備','ready':'準備完成','cancel':'準備中斷'}[phase]
        if phase=='start':spans.extend(((status,TEXT),(spell,SITE),('！',TEXT)))
        else:spans.extend(((spell,SITE),(status+'！',TEXT)))
    point=event.get('point')
    tile=tuple(map(int,point)) if point else None
    # Announce all armies' decisions, but never expose a concealed trap's
    # precise position to the other player until it has actually fired.
    notice=Notice(tuple(spans),uid,tile,(i,role),None if phase=='trigger' else side,event['frame'])
    feed.enqueue(notice)
    return notice.text
