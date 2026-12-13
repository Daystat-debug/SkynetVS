"""Opt-in only. A real user-approved Yandex Music test. Never log track or device names."""
from pathlib import Path
import json
import subprocess
import sys
import time

root = Path(__file__).resolve().parents[1]
stage = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root/"src"),str(stage/"deps")]
from skynet import win32
from skynet.assets import Assets
from skynet.music import manager,run
from skynet.host import Host
from skynet.profile import check,LAB
from skynet.language import Understanding
from skynet.native import Windows


def main():
    check(sys.argv[2]=="--allow-yandex-and-volume" and stage.is_relative_to(LAB),"approval")
    exe = Path(sys.argv[3])
    check(exe.name=="Яндекс Музыка.exe" and exe.parent.name=="YandexMusic" and exe.is_file(),"app")
    trace = []
    port = Windows(Assets(stage/"assets"),Understanding(),{})
    name = sys.argv[4]
    host = Host(name,True,platform=port)
    def event(text):
        r = host.submit(host.event(text))
        check(r.get("code")=="windows","no permit "+str(r.get("code")))
        if r["preview"]["skill"].startswith("MUSIC_"):
            plan = host.pending[3][4]
            check(plan.apply.__self__.session==selected,"foreign session")
        result = host.confirm(r["nonce"])
        trace.append([r["preview"]["skill"],result["status"],result.get("code")])
        return result["status"]
    playback = run(manager())
    selected = None
    def session():
        nonlocal selected
        current = playback.get_current_session()
        check(current is not None,"media_session_unavailable")
        source = current.source_app_user_model_id.lower()
        check("yandex" in source or "яндекс" in source,"foreign")
        if selected is None:
            selected = current
        check(current==selected,"foreign session")
        return dict(status=current.get_playback_info().playback_status.name.title())
    _,old = win32.volume()
    level = min(3,int(old[1]*100))
    lowered = [old[0],level/100,old[2]]
    ready = False
    started = False
    try:
        check(not list(playback.get_sessions()),"occupied")
        if old!=lowered:
            check(event("громкость "+str(level))=="SUCCEEDED","quiet")
        check(win32.audio_matches(lowered),"volume")
        trace.append(["level",level])
        subprocess.Popen([str(exe)],cwd=exe.parent,creationflags=subprocess.CREATE_NO_WINDOW)
        started = True
        for _ in range(40):
            time.sleep(0.5)
            try:
                current = session()
                ready = True
                break
            except ValueError as exc:
                if str(exc)!="media_session_unavailable":
                    raise
        trace.append(["session",ready])
        if ready:
            check(win32.audio_matches(lowered),"changed output")
            if current["status"]=="Playing":
                event("пауза")
            before = session()
            check(before["status"]=="Paused","not paused")
            check(event("включи музыку")=="SUCCEEDED","play")
            time.sleep(0.6)
            check(session()["status"]=="Playing","play readback")
            check(event("пауза")=="SUCCEEDED","pause")
            check(session()["status"]=="Paused","pause readback")
    finally:
        safe = not started
        try:
            if started:
                try:
                    current = session()
                    if current["status"]=="Playing":
                        check(event("пауза")=="SUCCEEDED","manual review required")
                        time.sleep(0.4)
                    safe = session()["status"] in ("Paused","Stopped","Closed")
                except ValueError as exc:
                    if str(exc)=="media_session_unavailable":
                        import psutil
                        from pycaw.pycaw import AudioUtilities
                        safe = not any(s.Process and "музыка" in s.Process.name().lower() and s.State==1
                                       for s in AudioUtilities.GetAllSessions())
            if safe and win32.audio_matches(lowered) and old!=lowered:
                win32.set_audio(win32.volume()[1],old)
        finally:
            trace.append(["restored",win32.audio_matches(old)])
            print(trace,flush=True)
            with (stage/(name+".json")).open("x") as f:
                json.dump(trace,f)
            host.close()


if __name__=="__main__":
    main()
