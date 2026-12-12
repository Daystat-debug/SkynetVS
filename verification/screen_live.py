"""One visible-screen-only Windows test with explicit per-run consent. Never persist pixels in evidence."""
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



def observe(path=None):
    script = (root/"verification/videocheck.ps1").read_text("utf8")
    shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([shell,"-NoLogo","-NoProfile","-NonInteractive","-Command",script],
                            env=dict(os.environ,SV_VIDEO_FILE=str(path or "")),timeout=15,
                            creationflags=subprocess.CREATE_NO_WINDOW,capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr[:700].decode(errors="replace"))
    observation = json.loads(result.stdout)
    check(observation["audio_streams"]==0 and observation["decoded"]==2,"tracks")
    return observation


def main():
    check(LAB in stage.parents and sys.argv[2:]==["--approved-one-screen-only"],"approval")
    check(observe()["span_s"]==2,"decoder")
    assets = Assets(stage/"assets")
    helper = assets.get("recorder")
    app = QApplication([])
    p = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),DEFAULTS.copy())
    uid = token()[:12]
    h = Host("desk-video-"+uid,True,platform=p)
    c = Console(h)
    view = Desktop(c,True)
    rec = p.recorder
    trace = dict(helper=sha(helper),mic=False,loopback=False,events=[])
    dest = stage/("screen-"+uid+".json")
    def send(text,skill):
        q = c.invoke("text",text)
        check(q.get("code")=="windows" and q["preview"]["skill"]==skill,"skill")
        if skill=="START_SCREEN_RECORDING":
            check(h.pending[3][4].state==[True,False,False,0,128000],"video only")
        result = c.invoke("approve",q["nonce"])
        trace["events"].append([skill,result["status"],result["code"]])
        check(result["status"]=="SUCCEEDED","not confirmed")
    try:
        view.show()
        app.processEvents()
        view.widgets["capture"].setChecked(True)
        view.save()
        check(not p.options["record_mic"] and not p.options["loopback"],"no audio")
        send("начни запись экрана","START_SCREEN_RECORDING")
        limit = time.monotonic()+3
        while time.monotonic()<limit:
            app.processEvents()
            time.sleep(.025)
        trace["indicator"] = view.stop_capture.isEnabled() and view.capture_badge.isVisible()
        send("останови запись","STOP_RECORDING")
        trace["bytes"] = rec.path.stat().st_size
        trace["media"] = observe(rec.path)
        check(trace["media"]["span_s"]>1 and trace["media"]["nonuniform"],"no usable video")
    finally:
        try:
            if rec.proc:
                rec.stop()
        finally:
            try:
                path = rec.path
                if path and path.exists():
                    check(path.parent==h.profile.path and path.resolve()==path and path.suffix==".mp4"
                          and path.stat().st_nlink==1 and len(path.stem)==32,"foreign file")
                    for retry in range(10):
                        try:
                            path.unlink()
                            break
                        except PermissionError:
                            time.sleep(.2)
                    trace["temporary_video_removed"] = not path.exists()
                    check(trace["temporary_video_removed"],"cleanup")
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
