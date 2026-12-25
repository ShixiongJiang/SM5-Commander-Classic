"""One read-only journal per native SM5 battle. No work on a menu frame."""
import actor_layout as slots_tc
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from secrets import token_hex
import traceback
from campaign import name, unit_name, ROLES, DEPUTY_NAMES, ints
from action_troops import TroopLedger
from action_hp import HealthLedger
from action_hits import HitLedger


@lru_cache(maxsize=64)
def endings(scene):
    """Parse terminal actions in the script, never guess from a boss losing HP."""
    signals=[set(),set()]
    terminal=[{},{}]
    for j,event in enumerate(scene.events):
        r=ints(event)
        if len(r)<8 or r[0]!=j:continue
        a,b=[(r[k]-scene.offsets[j])//4 for k in (5,7)]
        if not 8<=a<b<=len(r) or b-a<2:continue
        act,which=r[b-2:b]
        if act==160 and r[1]==6000 and which in (0,1):signals[which].add(j)
        if act==170 and which in (2,3) and r[1]==(0,5000)[which-2]:
            terminal[which-2][j]={r[k+2] for k in range(8,a-3)
                                    if r[k]==r[k+1]==0 and r[k+3]==1}
    # Several scripts have more than one valid defeat sequence. Match the
    # prerequisites to the particular end action (including both in 222).
    return tuple((sum(1<<n for n in s),tuple((1<<j,sum(1<<n for n in s & deps))
                  for j,deps in t.items())) for s,t in zip(signals,terminal))


def winner(scene,bits):
    flags=endings(scene)
    sides=[side for side,(call,end) in enumerate(flags)
           if bits & call and not bits & flags[1-side][0]
           and any(bits & flag and bits & prior for flag,prior in end)]
    return sides[0] if len(sides)==1 else None


def read_end(game,book):
    """Use the same identity checks as the order channel, also during cutscenes."""
    def word(p):
        raw=game.read(p,4)
        return int.from_bytes(raw,'little') if raw and len(raw)==4 else 0
    if word(0x75d490)!=book.stage:return None
    m=word(0x75d550)
    if not 0x100000<m<0x7fff0000:return None
    script=book.stage+slots_tc.STAGE+book.scene.s5
    if word(m+0x1b00)!=script:return None
    count=(len(book.scene.events)+7)//8
    flags=game.read(m+0x1984,count)
    if not flags or len(flags)!=count:return None
    result=winner(book.scene,int.from_bytes(flags,'little'))
    if result is None or game.read(book.stage+slots_tc.STAGE,92)!=book.scene.raw[:92]:return None
    last=word(0x768110)
    if (last<book.frame or word(0x75d550)!=m or word(m+0x1b00)!=script
            or word(0x75d490)!=book.stage):return None
    return result,last


def label(sc,i,role):
    if i>=60:return sc.bases.get(i-60,'據點 '+str(i-60))+'守軍'
    if role in ROLES:return name(role)
    if role in DEPUTY_NAMES:return DEPUTY_NAMES[role]+' '+str(i)
    row=sc.roster.get(i)
    if row and row[12]==role:return unit_name(i,row)
    return ('支援隊 ' if i not in sc.roster else '部隊 ')+str(i)


class Book:
    def __init__(self,field):
        self.scene=field.scene
        self.stage=field.p
        self.token=field.confusion.token
        self.started=datetime.now().isoformat(timespec='seconds')
        self.rows=[]
        self.current={}
        self.most_recent={}
        self.unattributed={}
        self.frame=0
        self.samples=0
        self.skills={}
        self.hp=HealthLedger()
        self.troops=TroopLedger()
        self.hits=HitLedger()
        self.issues=set()
        self.done=False

    def row(self,q):
        return self.current.get((q.team,q.owner))

    def bind(self,frame,groups):
        identities={}
        for q in groups.values():
            if q.team not in (0,1) or not 2<=q.owner<80 or not q.count:continue
            key=q.team,q.owner
            if q.owner>=60:identities[key]=-1
            elif not q.sub and not q.aux_guard:identities[key]=q.role
            elif key not in identities:identities[key]=None
        for (side,i),role in identities.items():
            r=self.most_recent.get(i)
            if role is None:
                if r and r['side']==side:role=r['role']
                elif i in self.scene.roster:role=self.scene.roster[i][12]
                else:role=-1
            if not r or r['side']!=side or r['role']!=role:
                if r:
                    r['closed']='轉陣營' if r['side']!=side else '換將'
                    self.current.pop((r['side'],i),None)
                r=dict(id=i,side=side,role=role,name=label(self.scene,i,role),
                       first_frame=frame,last_frame=frame,
                       group='fort' if i>=60 else 'field' if i in self.scene.roster else 'support',
                       note=('' if not r else r['closed']),musou=0,special=0)
                self.current[side,i]=self.most_recent[i]=r
                self.rows.append(r)
            r['last_frame']=frame

    def count_skills(self,field,groups):
        for slot,s in field.skills.report.items():
            q=groups.get(slot)
            if not q or q.role!=s['role'] or q.owner!=s['owner']:continue
            r=self.row(q)
            if not r:continue
            key=(q.owner,q.role,q.sub)
            a,b=s['uses']
            old=self.skills.get(key,(0,0))
            r['musou']+=max(0,a-old[0])
            r['special']+=max(0,b-old[1])
            self.skills[key]=a,b

    def record(self,field,frame,groups,cmd,sg,corrected,pulses,redirected,shares,morale,counts):
        if self.done or frame<=self.frame:return
        if not self.samples:
            self.first_frame=frame
            self.opening=list(counts)
        self.frame=frame
        self.samples+=1
        self.morale=list(morale)
        self.remaining=list(counts)
        self.bind(frame,groups)
        losses={}
        for k in ('soldiers','health','hits','skills'):
            if k in self.issues:continue
            try:
                if k=='soldiers':self.troops.step(field,frame,groups,cmd,self,sg)
                elif k=='health':losses=self.hp.step(field,frame,groups,cmd,self,sg,corrected)
                elif k=='hits' and cmd is not None:
                    self.hits.step(field,frame,groups,cmd,self,pulses,redirected,corrected,losses,shares)
                elif k=='skills' and cmd is not None:self.count_skills(field,groups)
            except Exception:
                # A diagnostic must never interrupt combat, repeatedly retry or
                # silently convert a missing category to zero.
                self.issues.add(k)
                self.problem(k)

    def export(self,side,last):
        return dict(scene=self.scene.index,title=self.scene.title,started=self.started,
                    result=side,frame=last,last_sample=self.frame,first_frame=self.first_frame,
                    samples=self.samples,opening=self.opening,remaining=self.remaining,morale=self.morale,
                    issues=sorted(self.issues),rows=self.rows,unattributed=self.unattributed,
                    commanders=[self.scene.chiefs.get(k) for k in (0,1)])


class Reports:
    """Lives as long as formation.pyw. Identical tokens survive pause/reconnect."""
    def __init__(self,here,log,finish=None):
        self.root=Path(here)
        self.log=log
        self.book=None
        self.disabled=None
        self.last_poll=-1.
        self.pending=None
        self.retry=0.
        self.attempts=0
        self.warned=set()
        if finish is None:
            from battle_results import publish_results
            finish=publish_results
        self.finish=finish

    def problem(self,kind):
        if kind in self.warned:return
        self.warned.add(kind)
        try:self.log('Battle report '+kind+' '+traceback.format_exc())
        except Exception:pass

    def sample(self,field,frame,*args):
        try:
            token=field.confusion.token
            if not token or self.disabled==token or frame<=0:return
            b=self.book
            if (not b or b.token!=token or b.stage!=field.p or field.scene is not b.scene):
                self.book=b=Book(field)
                b.problem=self.problem
                self.warned.clear()
                self.last_poll=-1.
            b.record(field,frame,*args)
        except Exception:
            self.disabled=getattr(field.confusion,'token',None)
            self.problem('sample')

    def poll(self,game,now,disconnected=False):
        if self.pending and now>=self.retry:self.deliver(now)
        b=self.book
        if not b or not b.samples or b.done or b.token==self.disabled:return
        if not disconnected and now-self.last_poll<.09:return
        self.last_poll=now
        try:
            end=read_end(game,b)
            if not end:return
            b.done=True
            # No publish on mere loss of focus, missing actors or clock changes.
            self.pending=dict(b.export(*end),report_id=token_hex(5))
            self.attempts=0
            self.deliver(now)
        except Exception:self.problem('finish')

    def deliver(self,now):
        try:
            self.finish(self.root,self.pending)
            self.pending=None
        except Exception:
            self.problem('save')
            self.retry=now+1.5
            self.attempts+=1
            if self.attempts>=3:self.pending=None
