"""Manual player skill economy. No AI rolls, synthetic input or native tome writes."""
from math import hypot
from struct import Struct
import ctypes as ct

from battledata import user, function, foreground
from balance import is_officer, soldier_count
from skills import (Cast, FIRST, FPS, INTERVAL, SKILL_TYPES, SPECIAL, TIER, FIRE,
                    activation_rates, bound, special_chance, unobstructed)
from woodland import forest_id

PAIR=Struct('<ff')
WORD=Struct('<I')
F5=0x74
key_state=function(user,'GetAsyncKeyState',ct.c_short,ct.c_int)


def pressed(pl):
    return bool(getattr(pl.g,'win',None) and foreground()==pl.g.win and key_state(F5)&0x8000)


def contact_target(q,cmd,gates):
    """Only a real lock in reach, in either direction. Prefer P1's own target."""
    def eligible(d):
        if not d or not d.count or d.team==q.team or d.owner in cmd.concealed:return False
        if d.target!=q.slot and d.slot!=q.target:return False
        if not is_officer(d) and not soldier_count(d):return False
        if abs(q.y-d.y)>1400:return False
        distance=hypot(q.x-d.x,q.z-d.z)
        if not (d.slot==q.target and distance<=q.reach or d.target==q.slot and distance<=d.reach):
            return False
        return unobstructed(cmd,gates,(q.x/1000,q.z/1000),d)
    direct=cmd.groups.get(q.target)
    if eligible(direct):return direct
    return min((d for d in cmd.groups.values() if eligible(d)),
               key=lambda d:(hypot(q.x-d.x,q.z-d.z),d.slot),default=None)


class Opportunities:
    def __init__(self,hero):
        self.hero=hero
        self.key=None
        self.last=None
        self.down=False
        self.motion=None
        self.gauge=None
        self.progress=0.
        self.engaged=False
        self.window=0
        self.draws=0
        self.used=0
        self.cast=None
        self.paid=(0,0)
        self.report={}

    def reset_contact(self):
        self.last=self.gauge=self.motion=None
        self.engaged=False
        self.down=True
        self.report={}

    def active(self,frame):
        return (self.key==self.hero.key and self.cast is not None
                and self.cast.started<=frame<self.cast.end)

    def meter(self,eligible,rate,motion):
        # Only amplify an observed positive native gain. Never infer a gain
        # from time, a new maximum, a missed sample, a refill or a release.
        pl=self.hero.player
        previous,self.gauge=self.gauge,None
        raw=pl.g.read(pl.actor+0x10c,8)
        if not raw or len(raw)!=8 or motion in (None,389,420):return
        maximum,current=PAIR.unpack(raw)
        if not 0<=current<=maximum<=20000 or maximum<1.:return
        self.gauge=maximum,current
        if not (eligible and previous and previous[0]==maximum
                and previous[1]<current<maximum and rate>1.):return
        new=min(maximum,current+(current-previous[1])*(rate-1.))
        after=PAIR.pack(maximum,new)
        if pl.g.read(pl.actor+0x58,4)!=WORD.pack(motion):return
        if self.hero._write(0x10c,raw,after):
            self.gauge=PAIR.unpack(after)
        else:self.gauge=None

    def accrue(self,dt,q,r,t,modifier,guaranteed):
        if not self.draws and not self.window:
            self.window=bound(FIRST+(r.first-t.battle.get(q,'prepare'))*FPS,2*FPS,5*FPS)
        # Integrate expected opportunities over real combat frames. One
        # stored use at most. Normal windows still consume one-shot effects.
        self.window-=dt
        if self.window<=0:
            self.draws+=1
            for key in ('swift','hesitant','pursuit','hesitation'):t.reaction(q,key,True)
            delay=max(t.reaction(q,'delay',True),t.reaction(q,'hesitate',True))
            if t.reaction(q,'shout',True):delay=0
            self.window+=INTERVAL+bound(delay-t.reaction(q,'advance',True),-4,4)*FPS
            if guaranteed:self.progress=100.
        self.progress=min(100.,self.progress+special_chance(TIER.get(q.role,0),dt,modifier,role=q.role))
        if self.progress>100.-1e-8:self.progress=100.

    def start(self,frame,q,d,t,r,skill):
        c=Cast(phase=SPECIAL,started=frame,special=1,ready=frame+1,troop_ready=frame+1)
        c.impact=(d.x,d.y,d.z,d.key,q.key)
        if skill==FIRE:
            site=t.sites.get(q.slot)
            if site==t.sites.get(d.slot):c.fire_site=site
            if site is None:c.fire_forest=forest_id(t.scene,q.x,q.z)
            c.fire_power=bound(r.skill_power,0,50)
        field=c.fire_site is None and c.fire_forest is None
        duration=t.skill_duration(q,r,field=field,consume=True)
        duration=max(3,duration-t.reaction(q,'disarm',True))
        c.end=c.field_end=frame+duration*FPS
        c.extra_radius=t.reaction(q,'reach')*100
        c.extra_squads=t.reaction(q,'spread')
        # A private accounting row lets the normal hit settlement count P1
        # without registering a synthetic NPC caster or a prepared trap.
        c.prepared=dict(skill=skill,tier=TIER.get(q.role,0),skill_seconds=duration)
        self.cast=c
        self.progress=0.
        self.used+=1
        self.paid=(0,0)

    def step(self,skills,frame,cmd,t,gates,incoming,retreat,suppressed):
        q=cmd.player_officer
        if self.key!=self.hero.key:
            self.__init__(self.hero)
            self.key=self.hero.key
        if not self.hero.valid():
            self.reset_contact()
            return
        pl=self.hero.player
        dt=0 if self.last is None else frame-self.last
        continuous=0<dt<=120
        self.last=frame
        down=pressed(pl)
        trigger=down and not self.down and continuous
        self.down=down
        d=contact_target(q,cmd,gates)
        r,_,_,m,boost,penalty,locked=activation_rates(q,d,None,cmd,t,incoming,retreat,suppressed)
        line=getattr(cmd,'line',{}).get(q.slot)
        engaged=bool(d and not locked and (not line or line[2]>0 or d.slot!=q.target))
        active=continuous and engaged and self.engaged
        self.engaged=engaged
        rate=max(1.,m/12.) if not locked else 1.
        raw=pl.g.read(pl.actor+0x58,4)
        motion=WORD.unpack(raw)[0] if raw and len(raw)==4 else None
        events=set()
        if continuous and motion==389 and self.motion not in (389,None):events.add('musou')
        self.motion=motion
        self.meter(active,rate,motion)
        skill=SKILL_TYPES[q.role]
        guaranteed=skill==FIRE and (q.team,q.owner) in t.gold.fire
        if active:self.accrue(dt,q,r,t,boost-penalty,guaranteed)
        if self.cast:
            totals=self.cast.special_hits,self.cast.troop_hits
            if totals[0]>self.paid[0]:events.add('hit')
            if totals[1]>self.paid[1]:events.add('wave')
            self.paid=totals
            if not self.active(frame) or locked:self.cast=None
        if (trigger and engaged and not self.cast and self.progress>=100
                and motion not in (None,389,420) and self.hero.valid()
                and (skill not in ('強襲','神速') or hypot(q.x-d.x,q.z-d.z)<=q.reach)):
            self.start(frame,q,d,t,r,skill)
            skills.totals[SPECIAL]+=1
            events.add('cast')
        cmd.player_reaction_events=events
        cmd.player_reaction_target=d if engaged else None
        if self.cast:
            skills.special_area(q,self.cast,cmd.groups,cmd,t,gates,self.cast.prepared,d if engaged else None)
        self.report=dict(skill=skill,progress=self.progress,ready=self.progress>=100,
                         musou_rate=round(rate,4),musou_chance=round(m,3),
                         special_boost=boost,special_penalty=penalty,
                         uses=self.used,until=self.cast.end if self.cast else 0,
                         eligible=engaged)
