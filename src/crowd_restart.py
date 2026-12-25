"""Renew 300 slots only after a confirmed normal exit of this SM5 instance.

The launcher consumes the checked flag before installation. If either process
crashes, the absence of that flag selects 150 on the following fresh launch.
The independent single-use ticket can never opt into automatic renewal.
"""
import json
import os

from battledata import HERE, P, close, ct, findgame, function, k, opengame, w
import crowd_trial as trial
import crowd_setting

ENABLED = HERE / 'crowd-300.on'
_WAIT = function(k,'WaitForSingleObject',w.DWORD,P,w.DWORD)
_EXIT = function(k,'GetExitCodeProcess',w.BOOL,P,ct.POINTER(w.DWORD))
_SYNCHRONIZE_QUERY = 0x00100000 | 0x1000
_INFINITE = 0xffffffff


def _record(pid,**updates):
    """Preserve last battle counters. Never overwrite a newer launch."""
    try:
        data=json.loads(trial.STATE.read_text(encoding='utf8'))
        if (isinstance(data,dict) and data.get('pid')==pid
                and data.get('layout')==trial.LAYOUT):
            trial.status(dict(data,**updates))
    except (OSError,ValueError):
        pass


class ExitMonitor:
    def __init__(self,pid,handle):
        self.pid=pid
        self.handle=handle

    def _exit_code(self):
        handle,self.handle=self.handle,None
        if not handle:return None
        try:
            code=w.DWORD()
            if _WAIT(handle,_INFINITE)==0 and _EXIT(handle,ct.byref(code)):
                return code.value
        except OSError:
            pass
        finally:
            close(handle)
        return None

    def finish(self,report,workers_ready):
        if not self.handle:return
        code=self._exit_code()
        renewed=False
        if code==0 and workers_ready and crowd_setting.permitted(ENABLED.parent):
            try:
                # Do not overwrite a manual setting or a new layout.
                with ENABLED.open('x',encoding='ascii') as f:
                    f.write(trial.LAYOUT+'\n')
                renewed=True
            except OSError as exc:
                report('300 character renewal failed. '+str(exc))
        slots=300 if renewed else 150
        result='unknown' if code is None else '0x%08X'%code
        report('300 character session PID %d exit %s. Next launch %d.'%(self.pid,result,slots))
        _record(self.pid,mode='closed' if renewed else 'fallback',
                exit_code=code,next_launch=slots,renew_on_clean_exit=False)


def start(start_ns,report):
    """Called only after ShellExecute from the launcher's fresh-game branch."""
    os.environ.pop('SM5_CROWD_RENEW',None)
    if not ENABLED.is_file():
        trial.activate(start_ns,report)
        return None
    # Two valid flags should still mean a single attempt after a crash.
    if trial.TICKET.is_file() and not trial.ticket():
        report('Conflicting character settings. Original 150 active.')
        return None
    pid=trial.activate(start_ns,report,source=ENABLED)
    if not pid:return None
    handle=opengame(_SYNCHRONIZE_QUERY,False,pid)
    if handle:
        # Pin the process before rechecking the verified game's PID.
        found=findgame()
        if found and found[1]==pid:
            os.environ['SM5_CROWD_RENEW']='1'
            _record(pid,renew_on_clean_exit=True)
            report('300 characters will be renewed after a clean SM5 exit.')
            return ExitMonitor(pid,handle)
        close(handle)
    report('SM5 exit cannot be verified. Next launch 150.')
    return None
