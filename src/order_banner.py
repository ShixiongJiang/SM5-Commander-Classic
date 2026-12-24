"""Serialise Commander notices with SM5's own battle reports and dialogue."""
from native_report import MANAGER,QUIET,ready,publish,radar_cue
from report_sprites import MESSAGE,word
from order_notices import FPS

class BattleBanner:
    def __init__(self):
        self.binding=None
        self.hide()

    def hide(self):
        # A published message belongs to the game through the closing frame.
        self.quiet=None
        self.waiting=None

    def display(self,ctrl,viewer):
        b=ctrl.b
        feed=ctrl.order_feed
        feed.discard_departed(ctrl)
        if not feed.pending:
            self.hide()
            return
        frame=b.frame
        msg=word(b,MESSAGE)
        manager=word(b,MANAGER)
        binding=feed,msg,manager
        if binding!=self.binding:
            self.hide()
            self.binding=binding
        if not ready(b,msg,manager):
            self.quiet=None
            return
        if self.quiet is None or frame<self.quiet:self.quiet=frame
        if frame-self.quiet<QUIET:return
        item=feed.pending[0]
        if item.cast_id and item.cast_id not in feed.resolved:
            # Allow the paid cast to resolve, including while dialogue is busy.
            # Do not point to a false destination until it actually succeeds.
            if self.waiting is None or self.waiting[0] is not item:
                self.waiting=item,item.issued if item.issued is not None else frame
            if frame-self.waiting[1]<5*FPS:return
            point=None
        else:
            point=item.map_point(ctrl,viewer)
        self.quiet=None
        if not publish(b,msg,manager,item):return
        feed.pending.popleft()
        self.waiting=None
        if point is not None:radar_cue(b,point)
