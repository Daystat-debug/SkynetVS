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


def cutoff(rec,cancel):
    while not cancel.wait(.01):
        process = rec.proc
        if process:
            if not cancel.wait(2.85) and process.poll() is None:
                process.stdin.close()
                if not cancel.wait(.55) and process.poll() is None:
                    process.kill()
            return


def main():
    check(LAB in stage.parents and sys.argv[2:]==["--approved-one-loopback-only"],"approval")
    check(observe(stage/"audio/0.wav")["pcm_frames"]==48080,"decoder")
    assets = Assets(stage/"assets")
    helper = assets.get("recorder")
    app = QApplication([])
    p = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),DEFAULTS.copy())
    uid = token()[:12]
    h = Host("desk-sound-"+uid,True,platform=p)
    c = Console(h)
    view = Desktop(c,True)
    rec = p.recorder
    trace = dict(helper=sha(helper),mic=False,screen=False,loopback=True,events=[])
    dest = stage/("loopback-"+uid+".json")
    def send(text,skill):
        q = c.invoke("text",text)
        check(q.get("code")=="windows" and q["preview"]["skill"]==skill,"skill")
        if skill=="START_AUDIO_RECORDING":
            check(h.pending[3][4].state==[False,False,True,0,128000],"loopback only")
        result = c.invoke("approve",q["nonce"])
        trace["events"].append([skill,result["status"],result["code"]])
        check(result["status"]=="SUCCEEDED","not confirmed")
    done = threading.Event()
    watcher = threading.Thread(target=cutoff,args=(rec,done),daemon=True)
    try:
        view.show()
        app.processEvents()
        view.widgets["capture"].setChecked(True)
        view.widgets["loopback"].setChecked(True)
        view.save()
        check(not p.options["record_mic"] and p.options["loopback"] and not p.options["network"],"only system")
        watcher.start()
        before = time.monotonic()
        send("начни запись системного звука","START_AUDIO_RECORDING")
        limit = time.monotonic()+2
        while time.monotonic()<limit:
            app.processEvents()
            time.sleep(.025)
        trace["indicator"] = view.stop_capture.isEnabled() and view.capture_badge.isVisible()
        send("останови запись","STOP_RECORDING")
        trace["elapsed_ms"] = round((time.monotonic()-before)*1000)
        trace["bytes"] = rec.path.stat().st_size
        trace["media"] = observe(rec.path)
        media = trace["media"]
        check(media["codec"]=="AAC" and 1<media["pcm_frames"]/media["hz"]<=4,"audio")
    finally:
        try:
            try:
                if rec.proc:
                    rec.stop()
            finally:
                done.set()
        finally:
            try:
                path = rec.path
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
                    check(trace["temporary_audio_removed"],"cleanup")
            finally:
                view.exit()
                app.processEvents()
                trace["window_closed"] = not view.isVisible()
                h.close()
                with dest.open("x",encoding="utf-8",newline="\n") as f:
                    json.dump(trace,f,indent=2)
                print(dest,trace)


if __name__=="__main__":
    main()
