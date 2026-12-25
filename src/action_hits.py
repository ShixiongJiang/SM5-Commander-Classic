"""Damage journal for the post-settlement stage of Field.tick.

Each unit's full bar is 1000, regardless of actor or reserve representation.
Only an acknowledged skill/trap/stratagem pulse identifies its source exactly.
Native HP records have no source ID. Keep the unique continuous target-lock
estimate in its own column, and leave every ambiguous payment unattributed.
This module only consumes local snapshots. It never reads or writes SM5.
"""
from math import isfinite
from balance import is_officer, soldier_count, troop_type

EPS=.0001
OFFICER='hit_officer'
SOLDIER='hit_soldier'


def _add(row,k,v):
    row[k]=row.get(k,0.)+v


def _key(q,book):
    # A deputy can retain a slot and model when its root officer changes.
    # Do not reuse the previous commander's engagement across that boundary.
    return q.team,q.owner,q.role,q.sub,q.kind,q.full,id(book.row(q))


def _body(q,skill=False):
    if is_officer(q):
        if not skill and soldier_count(q):
            return 'mixed'
        return 'deputy' if q.sub else 'chief'
    return 'men' if soldier_count(q) else 'mixed'


def _unknown(book,category,n):
    if n>EPS and isfinite(n):
        _add(book.unattributed,category,n)


def _credit(book,category,n,row,mode,body):
    if n<=EPS or not isfinite(n):
        return
    if row is None:
        _unknown(book,category,n)
        return
    _add(row,category,n)
    _add(row,category+'_'+body,n)
    if mode=='contact':
        _add(row,category+'_contact',n)
    else:
        _add(row,category+'_skill',n)
        _add(row,category+'_'+mode,n)


def _locks(field,groups,cmd,book):
    # Use only the engine's attack links already checked by frontage for
    # level, reach, visibility, control and opposing sides. Proximity, orders
    # and the number of formations in an area do not establish a hit.
    incoming={}
    for i,j in field.combat.front[1].items():
        a,d=groups.get(i),groups.get(j)
        if not d or not a or a.target!=j or a.team==d.team or not a.count:
            continue
        if a.owner in cmd.withdrawing or a.owner in getattr(cmd,'preparing',()):
            continue
        incoming.setdefault(j,[]).append((i,_key(a,book)))
    # An engine fire, siege tower, or mixed contact must not be mistaken
    # for an ordinary attack from a general standing nearby.
    excluded=set(getattr(cmd,'tower_targets',()))
    excluded.update(field.skills.native_losses)
    excluded.update(field.fire.reserves)
    for actor in field.fire.members:
        item=field.soldiers.previous.get(actor)
        if item:
            excluded.add(item[0][0][0])
    return {j:(_key(groups[j],book),slots) for j,slots in incoming.items() if j not in excluded}


def _source(j,prior,now,groups,book):
    """Only classify a native loss if both snapshots agree on one troop."""
    old,current=prior.get(j),now.get(j)
    if not old or not current or old[0]!=current[0]:
        return None,None
    # Don't guess which individual landed the blow even within one army.
    # A source soldier, a separate deputy and a mixed squad stay distinct.
    row=body=None
    for i,key in current[1]:
        if (i,key) not in old[1]:
            return None,None
        q=groups[i]
        recipient=book.row(q)
        if recipient is None or row is not None and recipient is not row:
            return None,None
        row=recipient
        kind=_body(q)
        body=kind if body in (None,kind) else 'mixed'
    if len(old[1])!=len(current[1]):
        return None,None
    return row,body


def _trap_row(book,q,prepared):
    # An armed trap can outlive its officer. Even the same officer can
    # return to the same formation after a defection, with a new report.
    if (prepared.get('team'),prepared.get('owner'),prepared.get('role'))!=(q.team,q.owner,q.role):
        return
    placed=prepared.get('placed',prepared.get('started'))
    if placed is None:
        return
    for row in reversed(book.rows):
        if ((row['side'],row['id'],row['role'])==(q.team,q.owner,q.role)
                and row['first_frame']<=placed<=row['last_frame']):
            return row


def _cast(field,frame,groups,cmd,book,d,soldier):
    if d is None:
        return
    if soldier:
        pulse=field.skills.troop_pulses.get((d.team,d.owner))
        if not pulse or pulse[1]!=d.slot:
            return
        _,_,source,c=pulse
    else:
        pulse=field.skills.hits.get(d.slot)
        if not pulse:
            return
        _,c,source=pulse
    prepared=getattr(c,'prepared',None)
    origin=getattr(c,'origin',None)
    if isinstance(prepared,dict):
        if not origin or origin.team==d.team or not is_officer(origin):
            return
        return _trap_row(book,origin,prepared),'trap',_body(origin,True)
    q=groups.get(source)
    if not q:
        return
    if getattr(c,'betrayal',False):
        # A coalition of controlled squads can pay one pulse together.
        # Give it once to the strategist, never also to the controlled ally.
        active=field.strategies.active
        from stratagems import followers
        attached=followers(getattr(field,'scene',None))
        source_owner=attached.get(q.owner,q.owner)
        victim=attached.get(d.owner,d.owner)
        affected=getattr(c,'affected',-1)
        if affected<0:affected=source_owner
        r=active.get(affected)
        if (not r or r['kind']!='離間' or r['team']!=q.team
                or source_owner==victim or affected!=victim and (affected!=source_owner or r['target']!=victim)
                or d.team!=q.team or not r['start']<=frame<r['end']):
            return
        caster=cmd.officers.get(r['source'])
        if (not caster or caster.role!=r['source_role'] or
                caster.team==d.team and not r.get('rival_cast')):
            return
        return book.row(caster),'betrayal',_body(caster,True)
    if q.team==d.team or not is_officer(q):
        return
    mode='special' if soldier or d.slot in field.skills.special_hits else 'musou'
    return book.row(q),'trap' if prepared else mode,_body(q,True)


def _soldier_losses(field,groups,reserve_before):
    # A remote reserve and its streamed actors must never both debit the
    # same payment. Ignore slot reuse, camera handoffs and changed capacity.
    loss={}
    for (team,key),values in field.reserves.previous.items():
        old=reserve_before.get((team,key))
        if not old or old[1:3]!=values[1:3] or old[0]<=values[0]:
            continue
        j=key[1]
        q=groups.get(j)
        if (not q or q.active or q.team!=team or q.key!=key or q.full<q.count
                or not 0<values[0]<old[0]<=q.capacity<=1000000):
            continue
        n=soldier_count(q)
        if n:
            loss[j]=(old[0]-values[0])*1000.*(n+q.full-q.count)/q.capacity
    for slot,(identity,hp) in field.soldiers.previous.items():
        old=field.soldiers.old.get(slot)
        if not old or old[0]!=identity or not 0<hp<old[1]<=1000.001:
            continue
        ident,team=identity
        j,k,role=ident[:3]
        q=groups.get(j)
        if (q and q.team==team and q.active&(1<<k) and (k or not is_officer(q))
                and 350<=troop_type(role)<375):
            _add(loss,j,old[1]-hp)
    return loss


class HitLedger:
    def __init__(self):
        self.frame=None
        self.reserves={}
        self.contacts={}

    def step(self,field,frame,groups,cmd,book,hit_pulses,redirected,corrected,losses,soldier_shares=()):
        """Consume only committed deltas, after the health ledger has run.

        The journal contains (slot,None) for a successful officer pulse,
        (slot,paid_pm) for a successful soldier pulse and (slot,paid_pm,chief)
        for a completed soldier payment. The health ledger supplies final
        officer losses before recovery, including verified lethal samples.
        """
        if self.frame==frame:
            return
        contiguous=self.frame is not None and 0<frame-self.frame<=120
        prior=self.contacts if contiguous else {}
        now=_locks(field,groups,cmd,book)
        troops=_soldier_losses(field,groups,self.reserves) if contiguous else {}
        # Reserves.step creates a fresh dictionary each tick. Keep the final
        # post-payment reference and avoid copying every reserve on every tick.
        self.reserves=field.reserves.previous
        self.contacts=now
        self.frame=frame
        sources={}
        def normal(j,category,n):
            if n<=EPS:
                return
            if j not in sources:
                sources[j]=_source(j,prior,now,groups,book)
            row,body=sources[j]
            _credit(book,category,n,row,'contact',body)

        def pulse(j,category,n):
            if n<=EPS:
                return
            source=_cast(field,frame,groups,cmd,book,groups.get(j),category==SOLDIER)
            if source is None:
                _unknown(book,category,n)
                return
            _credit(book,category,n,*source)

        officer_pulses={}
        for payment in hit_pulses:
            j,amount=payment[:2]
            if amount is None:
                officer_pulses[j]=field.combat.pulse_loss.get(j,0.)
                continue
            if not amount>0 or not isfinite(amount):
                continue
            # A pulse on a new actor need not have a prior HP sample. Its
            # guarded debit is definitive even when the native delta is absent.
            if j in troops:
                troops[j]-=amount
            if len(payment)==3:
                normal(payment[2],SOLDIER,amount)
            else:
                pulse(j,SOLDIER,amount)
        for j,amount in troops.items():
            normal(j,SOLDIER,amount)

        # A guard can also be hit in their own right. Remove just the debit
        # paid for someone else from their own damage before attribution.
        paid={}
        transferred={}
        for leader,guard,saved,cost,_ in redirected:
            _add(paid,guard,cost)
            transferred[leader]=(saved,cost)
        for j in losses.keys()|officer_pulses.keys()|transferred.keys():
            special=officer_pulses.get(j,0.)
            saved,cost=transferred.get(j,(0.,0.))
            net=max(0.,losses.get(j,0.)-paid.get(j,0.))
            if j not in losses and special:
                net=max(0.,special-saved)
            if not special:
                normal(j,OFFICER,net+cost)
            elif not saved or not cost:
                pulse(j,OFFICER,min(net,special))
                normal(j,OFFICER,net-special)
            elif net+saved<=special+EPS:
                pulse(j,OFFICER,net+cost)
            else:
                # Both pulse and ordinary damage were paid on a single frame.
                # SM5 does not say which part was transferred. Attribute only
                # the portions guaranteed to remain after the guard's relief.
                known_skill=max(0.,special-saved)
                known_contact=max(0.,net-special)
                pulse(j,OFFICER,known_skill)
                normal(j,OFFICER,known_contact)
                _unknown(book,OFFICER,net+cost-known_skill-known_contact)
