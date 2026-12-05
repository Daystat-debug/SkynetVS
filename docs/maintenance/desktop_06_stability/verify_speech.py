"""Exercise the installed Lab MSI on fresh profiles. No physical microphone input required."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import uuid

import psutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop_06"))
from verify_installer import desktop,wait

EXE=Path(os.environ["LOCALAPPDATA"])/"SkynetVS Desktop Lab/SkynetVS.exe"


class Run:
    def __init__(self,env):
        self.profile=Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Profiles/lab"/("stability-"+uuid.uuid4().hex)
        self.log=self.profile/"data/logs/runtime.jsonl"
        self.process=subprocess.Popen([EXE,"--profile",self.profile,"--probe","gui"],env=dict(
            os.environ,**(dict(SKYNETVS_DIAGNOSTIC_SYNC="0",TTS_VOICE="ru-RU-SvetlanaNeural")|env)))
        self.worker=wait(lambda:next(iter(psutil.Process(self.process.pid).children()),None))
        self.window=desktop.window(self.worker)
        self.window.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=60)
        self.start=time.monotonic()
        self.owned=[]
    def rows(self):
        return desktop.rows(self.log)
    def phases(self):
        return [{k:r[k] for k in ("kind","phase","outcome","elapsed_ms","budget_s","provider","cause") if k in r}
                for r in self.rows() if str(r.get("kind","")).startswith("speech_")]
    def mark(self,phase):
        wait(lambda:any(r.get("kind")=="speech_phase_started" and r["phase"]==phase for r in self.rows()),30)
        children=self.worker.children()
        self.owned.extend(children)
        return children
    def submit(self,n):
        desktop.submit(self.profile,n)
    def returned(self,n):
        wait(lambda:sum(r.get("event")=="COMMAND_RETURNED" for r in self.rows())>=n,45)
    def skip(self,n):
        self.window.child_window(title="Приостановить",control_type="Button").invoke()
        self.window.child_window(title="Прослушивание приостановлено",control_type="Text").wait("visible",timeout=4)
        self.submit(n);time.sleep(.35)
        self.window.child_window(title="Возобновить",control_type="Button").invoke()
        self.window.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=4)
    def reminders(self):
        path=self.profile/"data/reminders.json"
        return json.loads(path.read_bytes())["reminders"] if path.exists() else []
    def exit(self, prepared=None):
        # Menu open latency and the actual exit transition are reported separately.
        opening = time.monotonic()
        menu=desktop.UI.window(process=self.worker.pid,class_name="QMenu")
        if prepared is None:
            desktop.tray_item().click_input(button="right")
            menu.wait("visible",timeout=5)
            prepared = menu.child_window(title="Выйти",control_type="MenuItem")
        start=time.monotonic()
        prepared.invoke()
        assert self.process.wait(8)==0
        elapsed=round(time.monotonic()-start,3)
        self.tray_total=round(time.monotonic()-opening,3)
        assert not self.worker.is_running() and all(not child.is_running() for child in self.owned)
        assert any(r.get("event")=="LOOP_EXITED" for r in self.rows())
        return elapsed
    def cleanup(self):
        if self.process.poll() is None:
            try: self.exit()
            except Exception:
                for proc in reversed(psutil.Process(self.process.pid).children(recursive=True)):
                    if proc.is_running():proc.terminate()
                self.process.wait(8)


@contextlib.contextmanager
def silent_proxy():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));sock.listen();sock.settimeout(.1)
        hold=[]
        stop=threading.Event()
        def accept():
            while not stop.is_set():
                try:hold.append(sock.accept()[0])
                except socket.timeout:pass
        thread=threading.Thread(target=accept)
        thread.start()
        url="http://127.0.0.1:"+str(sock.getsockname()[1])
        try:yield {"WSS_PROXY":url,"HTTPS_PROXY":url},hold
        finally:
            stop.set();thread.join()
            for conn in hold:conn.close()


def run_case(name,env,exercise):
    r=Run(env)
    try:
        extra=exercise(r)
        return dict(case=name,**extra,tray_gesture_s=r.tray_total,phases=r.phases())
    finally:r.cleanup()


def live(r):
    r.submit(1);r.returned(1)
    return dict(primary=any(x.get("kind")=="speech_playback_completed" and x.get("provider")=="edge" for x in r.rows()),
                exit_s=r.exit())


def live_sequence(r):
    timings = []
    for step in (1, 2, 4):
        if step == 4:
            r.skip(3)
        start = time.monotonic()
        r.submit(step)
        r.returned(len(timings) + 1)
        timings.append(round(time.monotonic() - start, 3))
    assert len(r.reminders()) == 1
    providers = [x["provider"] for x in r.rows() if x.get("kind") == "speech_playback_completed"]
    assert len(providers) == 3, providers
    return dict(providers=providers, command_s=timings, reminders=1, exit_s=r.exit())


def hang_network(r,connections):
    r.submit(1)
    r.mark("edge_synthesis")
    wait(lambda:connections,6)
    r.returned(1)
    assert any(x.get("outcome")=="timeout" and x["phase"]=="edge_synthesis" for x in r.rows())
    r.submit(2);r.returned(2)
    assert len(r.reminders())==1
    return dict(connections=len(connections),next_reminders=len(r.reminders()),exit_s=r.exit())


def cancel_network(r,connections):
    r.submit(1)
    r.mark("edge_synthesis");wait(lambda:connections,6)
    elapsed=r.exit()
    assert any(x.get("outcome")=="cancelled" for x in r.rows())
    assert not any(x.get("phase")=="sapi_playback" for x in r.rows())
    return dict(exit_s=elapsed,connections=len(connections))


def cancel_compute(r):
    r.submit(1)
    children=r.mark("edge_synthesis")
    renderer=next(p for p in children if "--speech-render" in p.cmdline())
    renderer.suspend()
    elapsed=r.exit()
    assert any(x.get("phase")=="edge_synthesis" and x.get("outcome")=="cancelled" for x in r.rows())
    return dict(exit_s=elapsed)


def player(r,cancel):
    r.skip(1)
    r.submit(2)
    children=r.mark("sapi_playback")
    proc=next(p for p in children if p.name().lower()=="powershell.exe")
    proc.suspend()
    assert len(r.reminders())==1
    if cancel:
        elapsed=r.exit()
        assert len(r.reminders())==1
        assert any(x.get("phase")=="sapi_playback" and x.get("outcome")=="cancelled" for x in r.rows())
    else:
        r.returned(1)
        assert any(x.get("phase")=="sapi_playback" and x.get("outcome")=="timeout" for x in r.rows())
        assert any(x.get("kind")=="command_reply_failed_after_execution" and x.get("retry_queued")==False for x in r.rows())
        r.skip(3);r.submit(4);r.returned(2)
        assert len(r.reminders())==1
        elapsed=r.exit()
    return dict(exit_s=elapsed,reminders=len(r.reminders()))


def edge_player(r):
    r.skip(1)
    # Position the menu before the bounded player starts. Shell discovery itself
    # can take longer than a short utterance's playback deadline on this host.
    menu = desktop.UI.window(process=r.worker.pid, class_name="QMenu")
    for attempt in range(3):
        try:
            if not (menu.exists(timeout=.2) and menu.is_visible()):
                desktop.tray_item().click_input(button="right")
            menu.wait("visible", timeout=4)
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(.5)
    item = menu.child_window(title="Выйти", control_type="MenuItem").wrapper_object()
    r.submit(2)
    def playback():
        phases = r.phases()
        return next((row["phase"] for row in phases
                     if row.get("kind") == "speech_phase_started"
                     and row.get("phase") in ("edge_playback", "sapi_playback")), None)
    phase = wait(playback, 25)
    if phase == "sapi_playback":
        r.returned(1)
        return dict(edge_available=False, preopened_menu=True, exit_s=r.exit(item))
    players = r.mark(phase)
    proc = next(p for p in players if p.name().lower() == "powershell.exe")
    proc.suspend()
    assert len(r.reminders()) == 1
    elapsed = r.exit(item)
    assert any(p.get("phase") == phase and p.get("outcome") == "cancelled" for p in r.phases())
    assert len(r.reminders()) == 1
    return dict(edge_available=True, preopened_menu=True, reminders=1, exit_s=elapsed)


if __name__=="__main__":
    path=Path(sys.argv[1])
    cases=[]
    def save(row):
        cases.append(row);path.write_text(json.dumps(cases,indent=2)+"\n","utf8");print(row,flush=True)
    for name in sys.argv[2:]:
        if name=="live":
            save(run_case(name,{},live))
        elif name=="edge_player_cancel": save(run_case(name,{},edge_player))
        elif name=="live_sequence": save(run_case(name,{},live_sequence))
        elif name in ("network_timeout","network_cancel"):
            with silent_proxy() as (env,connections):
                fn=hang_network if name=="network_timeout" else cancel_network
                save(run_case(name,env,lambda r:fn(r,connections)))
        elif name=="synthesis_cancel":save(run_case(name,{},cancel_compute))
        elif name in ("player_timeout","player_cancel"):
            save(run_case(name,{"TTS_VOICE":"offline-test"},lambda r:player(r,name=="player_cancel")))
        else:raise ValueError(name)
