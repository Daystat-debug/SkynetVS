"""One approved system-audio run. No microphone, screen capture, playback or retained media."""
import threading
import json
import os
import subprocess
from pathlib import Path
import sys
import time

root = Path(__file__).resolve().parents[1]
stage = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root/"src"),str(stage/"deps")]
os.environ["QT_QPA_PLATFORM"]="offscreen"

from skynet.assets import Assets,sha
from skynet.classifier import Classifier
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB,token
from skynet.desk import Desktop,DEFAULTS
from PySide6.QtWidgets import QApplication


def observe(path):
    result = subprocess.run([stage/"audiocheck.exe",path],timeout=10,check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW,capture_output=True)
    return json.loads(result.stdout)


def cutoff(rec,cancel,forced):
    while not cancel.wait(.005):
        process = rec.proc
        if process:
            if not cancel.wait(2.6) and process.poll() is None:
                forced.set()
                try:
                    process.stdin.close()
                finally:
                    if not cancel.wait(.45) and process.poll() is None:
                        process.kill()
            return


def main():
    check(stage==LAB/"B16-afe96736" and sys.argv[2:]==["--approved-one-loopback-only"],"approval")
    check(sha(stage/"audiocheck.exe")=="90427f287c6f0954f84ba2631d5eaf196ecbfc1ed325128880d35d7f96c2be17"
          and observe(stage/"audio/0.wav")["pcm_frames"]==48080,"decoder")
    assets = Assets(stage/"assets")
    helper = assets.get("recorder")
    app = QApplication([])
    p = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),DEFAULTS.copy())
    uid = token()[:12]
    h = Host("desk-sound-"+uid,True,platform=p)
    c = Console(h)
    view = Desktop(c,True)
    rec = None
    trace = dict(helper=sha(helper),mic=False,screen=False,loopback=True,events=[])
    dest = stage/("loopback-"+uid+".json")
    done,forced = threading.Event(),threading.Event()
    def wait(predicate,seconds):
        limit = time.perf_counter()+seconds
        while not predicate() and time.perf_counter()<limit:
            app.processEvents()
            time.sleep(.005)
        check(predicate(),"timeout")
    def approve(q,skill):
        check(q["code"]=="windows" and q["preview"]["skill"]==skill,"skill")
        result = c.invoke("approve",q["nonce"])
        check(result["status"]=="WAITING","wait")
        job = p.background if skill=="START_AUDIO_RECORDING" else p.finalizing
        def state():
            return h.profile.db.execute("SELECT state FROM external WHERE id=?",(job.op,)).fetchone()[0]
        before = state()
        wait(lambda:job.done.is_set() or getattr(job,"ready",done).is_set(),8)
        view.poll()
        replay = c.invoke("approve",q["nonce"])["status"]
        trace["events"].append([skill,result["status"],before,state(),replay])
        check(before=="ARMED" and state()=="SUCCEEDED" and replay=="DENIED","receipt")
    try:
        view.poller.stop()
        view.show()
        app.processEvents()
        view.widgets["capture"].setChecked(True)
        view.widgets["loopback"].setChecked(True)
        view.save()
        check(not any(p.options[x] for x in ("record_mic","network","spoken","wake")),"only system")
        request = c.invoke("text","начни запись системного звука")
        plan = h.pending[3][4]
        check(plan.state==[False,False,True,0,128000],"source")
        rec = plan.capture
        thread = threading.Thread(target=cutoff,args=(rec,done,forced),daemon=True)
        thread.start()
        before = time.perf_counter()
        approve(request,"START_AUDIO_RECORDING")
        check(p.recorder is rec and rec.sources==(False,False,True),"process")
        trace["indicator"] = view.stop_capture.isEnabled() and view.capture_badge.isVisible()
        limit = min(time.perf_counter()+1.6,before+2.1)
        while time.perf_counter()<limit:
            app.processEvents()
            time.sleep(.01)
        approve(c.invoke("text","останови запись"),"STOP_RECORDING")
        trace["elapsed_ms"] = round((time.perf_counter()-before)*1000)
        check(not rec.proc and rec.finalized and not forced.is_set(),"cutoff")
        done.set()
        thread.join(1)
        trace["bytes"] = rec.path.stat().st_size
        trace["media"] = observe(rec.path)
        media = trace["media"]
        check(media["codec"]=="AAC" and 1<media["pcm_frames"]/media["hz"]<=4,"audio")
    finally:
        try:
            view.exit()
            wait(lambda:p.ui is None,18)
        finally:
            try:
                if rec and rec.proc and rec.proc.poll() is None:
                    rec.proc.kill()
                    rec.proc.wait(2)
                done.set()
                path = rec and rec.path
                if path and path.exists():
                    check(path.parent==h.profile.path and path.resolve()==path and path.suffix==".m4a"
                          and path.stat().st_nlink==1 and len(path.stem)==32,"foreign file")
                    for retry in range(10):
                        try:
                            path.unlink()
                            break
                        except PermissionError:
                            time.sleep(.2)
                    trace["temporary_audio_removed"] = not path.exists()
                    check(not path.exists(),"cleanup")
            finally:
                trace["forced"] = forced.is_set()
                trace["window_closed"] = p.ui is None and not view.isVisible()
                h.close()
                with dest.open("x",encoding="utf-8",newline="\n") as f:
                    json.dump(trace,f,indent=2)
                print(dest,trace)


if __name__=="__main__":
    main()
