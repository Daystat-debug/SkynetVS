"""Characterize the STOP_RECORDING path without capture or audio devices."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"src"),str(Path(__file__).resolve().parent)]
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from skynet import recording
from skynet.assets import Assets,sha
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import LAB,check,token
from recording_trials import PRODUCER


def measure(app,stand,mode):
    name = "desk-finish-"+token()
    fixture = stand/"generated-media/tone.m4a"
    check(fixture.resolve(strict=True)==fixture and LAB in fixture.parents,"lab file")
    assets = Assets(stand/"assets")
    def owner(create):
        return Host(name,create,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    host = owner(True)
    client = Console(host)
    w = Desktop(client,True)
    w.poller.stop()
    rec = host.platform.recorder
    rec.path = host.profile.path/(token()+".m4a")
    rec.expected = (False,True)
    ticks = []
    try:
        # Either wait for EOF and delay finalization, or finish independently while
        # the confirmation is pending. In both cases the bytes are the same fixture.
        code = PRODUCER.replace("sys.stdin.buffer.read()","import time; time.sleep(.6)" if mode=="prior"
                                else "import time; sys.stdin.buffer.read(); time.sleep(.6)")
        child = rec.proc = subprocess.Popen([sys.executable,"-I","-S","-B","-c",code,fixture,rec.path],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
        rec.started = time.monotonic()
        q = client.invoke("text","останови запись")
        check(q["preview"]["skill"]=="STOP_RECORDING" and child.poll() is None,"stop preview")
        if mode=="prior":
            check(child.wait(4)==0,"independent finish")
        alive = child.poll() is None
        w.confirm = lambda text:rec.path.name in text
        start = time.perf_counter()
        QTimer.singleShot(30,lambda:ticks.append(round(1000*(time.perf_counter()-start))))
        r = w.handle(q)
        elapsed = round(1000*(time.perf_counter()-start))
        before = len(ticks)
        while not ticks and time.perf_counter()-start<5:
            app.processEvents()
            time.sleep(.005)
        check(ticks and child.poll()==0 and not rec.proc,"child cleanup")
        replay = client.invoke("approve",q["nonce"])["status"]
    finally:
        w.exit()
        app.processEvents()
        host.close()
    h = owner(False)
    try:
        journal = [list(row) for row in h.profile.db.execute("SELECT skill,state FROM external")]
        names = recording.recordings(h.profile)
        found = names==[rec.path.name] and recording.lookup(h.profile,names[0],assets)[2]==sha(fixture)
        return dict(mode=mode,alive=alive,elapsed=elapsed,signal=ticks[0],early=before,
                    result=r["status"],replay=replay,journal=journal,decoded=found)
    finally:
        h.close()


if __name__=="__main__":
    stand = Path(sys.argv[1]).resolve()
    app = QApplication([])
    rows = [measure(app,stand,case) for case in ("delay","prior")]
    path = stand/("finalization-"+sys.argv[2]+".json")
    with path.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(rows,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(path)
