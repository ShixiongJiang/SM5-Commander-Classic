"""Open the user's SM5 installation, or show its already running commander panel."""
from pathlib import Path
import os,sys,subprocess,traceback,time
# Shortcuts launch this file with the game directory as the working folder.
SRC = Path(__file__).resolve().parent / 'src'
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from battledata import HERE,ROOT,EXPECTED,sha,findgame
import classic_setup
def report(message):
    try:
        with (HERE/'last-session.log').open('a',encoding='utf8') as f:
            f.write(time.strftime('%H:%M:%S ')+message+'\n')
    except OSError:pass
def restore():
    # The game releases the shared archive a little after closing its window.
    for delay in range(30):
        if findgame():return
        try:
            classic_setup.recover()
            return
        except PermissionError:time.sleep(.5)
    raise RuntimeError('遊戲仍在使用戰役資料。請在退出後重新開啟軍令以還原。')
def main():
    # A worker layout never carries across launches, including restarts from
    # the editor. The trial runs only when this launcher opens a new game.
    os.environ.pop('SM5_ACTOR_SESSION',None)
    os.environ.pop('SM5_CROWD_RENEW',None)
    monitor=None
    local=ROOT/'SM5_WIN.exe'
    # When the volume has 8.3 names, use the verified short path on
    # systems where the legacy game cannot open Unicode asset paths.
    import ctypes
    game=local
    buf=ctypes.create_unicode_buffer(32768)
    n=ctypes.windll.kernel32.GetShortPathNameW(str(local),buf,len(buf))
    if 0<n<len(buf) and local.is_file() and Path(buf.value).samefile(local):
        game=Path(buf.value)
    if not game.is_file() or sha(game.read_bytes())!=EXPECTED:
        raise RuntimeError('SM5 版本不符。')
    changed=[]
    running=findgame()
    if not running:
        if '--show-only' in sys.argv:return
        # Only the editor opened by this launch may choose the first battle.
        # Inherit the launch ID in both the panel and field processes.
        os.environ['SM5_COMMAND_RUN']=os.urandom(12).hex()
        restore()
        if '--edit' in sys.argv:
            from editor import standalone
            if not standalone():return
        if not findgame():
            changed=classic_setup.activate()
            try:
                trial=None
                try:
                    import crowd_setting
                    if crowd_setting.prepare(HERE):
                        from crowd_restart import start as trial
                except Exception:
                    report('Crowd setup unavailable. Original 150 active. '+traceback.format_exc())
                started=time.time_ns()
                os.startfile(str(game),'open',cwd=str(game.parent))
                if trial:monitor=trial(started,report)
            except Exception:
                if changed:restore()
                raise
    workers_ready=False
    try:
        for program in ('menu.pyw','formation.pyw','officer_names.py','player_mobility.py'):
            args=['--edit'] if program=='menu.pyw' and '--edit' in sys.argv and not changed and running else []
            # The command panel and combat loop stay at normal priority.
            # Give the renderer first choice over background monitors.
            background=program in ('officer_names.py','player_mobility.py')
            subprocess.Popen([sys.executable,'-E','-B',str(SRC/program),*args],
                             cwd=str(HERE),creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS if background else 0)
        workers_ready=True
    finally:
        # Keep the SM5 handle until exit even with no campaign edits.
        # The 300 flag stays consumed unless this game returns zero.
        if monitor:
            monitor.finish(report,workers_ready)
        if changed:
            report('Deployment rows verified '+str(changed))
            if not monitor:
                for _ in range(180):
                    if findgame():break
                    time.sleep(.5)
            while findgame():time.sleep(1.)
            restore()
            report('Restored original deployment rows')
if __name__=='__main__':
    try:main()
    except Exception as exc:
        import tkinter.messagebox
        with (HERE/'last-session.log').open('a',encoding='utf8') as f:f.write(traceback.format_exc())
        tkinter.messagebox.showerror('SM5 軍令','無法啟動軍令\n'+str(exc))
