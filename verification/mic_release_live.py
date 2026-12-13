"""One explicit owner-authorized microphone opening. Synthetic output, no recognition."""
from pathlib import Path
import json
import os
import subprocess
import sys
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def sample(stage,live):
    sys.path[:0] = [str(ROOT/"src"),str(stage/"deps")]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    import sounddevice as sd
    from skynet.desk import Desktop,DEFAULTS
    from skynet.assets import Assets,sha
    from skynet.host import Host
    from skynet.interface import Console
    from skynet.language import Understanding
    from skynet.native import Windows
    from skynet.profile import check,token
    from skynet import sound
    manifest = json.loads((stage/"build47/manifest.json").read_bytes())
    check(manifest["zip"]=="6a46130720ca97c36c4cde3d9ed57918855c110de93a88434770659a1ea38246" and
          all(sha(ROOT/"src"/p)==v for p,v in manifest["sources"].items()),"build mismatch")
    app = QApplication([])
    port = Windows(Assets(stage/"assets"),Understanding(),dict(DEFAULTS,interrupt=True,spoken=True))
    host = Host("desk-mic-"+token(),True,platform=port)
    view = Desktop(Console(host),True)
    view.show()
    view.poller.stop()
    app.processEvents()
    view.speech.name = "small"
    ready,closed,playing,release = [threading.Event() for i in range(4)]
    times,blocks,restarts = [],[],[]
    binding = sound.input_binding
    stream = sd.RawInputStream
    class Input:
        def __init__(self,callback,**options):
            check(not times and options["channels"]==1 and options["blocksize"]==800,"one input")
            times.append(time.monotonic())
            self.callback = callback
            if live:
                self.real = stream(callback=self.discard,**options)
        def discard(self,_raw,frames,timing,status):
            # Real input is never copied, passed on or retained.
            self.callback(bytes(1600),frames,None,status)
        def start(self):
            if live:
                self.real.start()
            else:
                for _ in range(4):
                    self.discard(None,800,None,False)
        def close(self,ignore_errors):
            check(not ignore_errors,"ignored close")
            if live:
                self.real.close(ignore_errors=False)
                check(self.real.closed,"input still open")
            times.append(time.monotonic())
            closed.set()
    def drain(chunks,cancel,validate,*,stop_only):
        check(stop_only,"not a command channel")
        for piece in chunks:
            check(piece==bytes(1600),"unexpected bytes")
            blocks.append(1)
            if len(blocks)>=4:
                ready.set()
    def silent(text,opts,stop):
        playing.set()
        check(release.wait(3),"output stalled")
        return not stop.is_set()
    def process(ready):
        end = time.monotonic()+1.4
        while not ready() and time.monotonic()<end:
            app.processEvents()
            time.sleep(.005)
        check(ready(),"timeout")
    view.listen = lambda:restarts.append(True)
    try:
        with patch.object(sd,"RawInputStream",Input),patch.object(sd,"RawOutputStream",
             side_effect=AssertionError("no speaker")),patch.object(sound,"input_binding",
             binding if live else lambda name:(0,"synthetic")),patch.object(view.speech,"play",silent), \
             patch.object(view.speech,"addressed",drain):
            print("ready",flush=True)
            check(sys.stdin.readline()=="start\n","parent")
            if live:
                (stage/"mic-release-47.used").touch(exist_ok=False)
            view.standby = True
            view.monitor.setText("Отключить микрофон")
            view.say("Тест.")
            speaker = view.stop_event
            process(lambda:ready.is_set() and playing.is_set())
            view.monitor.click()
            process(lambda:closed.is_set() and speaker.monitor.released.is_set())
            check(not speaker.is_set() and view.client.voice.output and not view.standby
                  and not speaker.monitor.fault and not speaker.released.is_set(),"reply lost")
            release.set()
            process(lambda:not view.worker)
            view.resume_audio()
            check(not restarts and not view.client.voice.output and speaker.released.is_set()
                  and not host.profile.db.execute("SELECT 1 FROM external").fetchone(),"rearm")
    finally:
        release.set()
        view.exit()
        host.close()
    print(json.dumps(dict(live=live,zip=manifest["zip"],runner=sha(Path(__file__)),openings=1,
          input_ms=round(1000*(times[1]-times[0])),discarded_blocks=len(blocks),recognition=False,
          output="test",closed=closed.is_set(),speech_continued=True,restarts=len(restarts),
          external=0,window_closed=not view.isVisible())),flush=True)


def main():
    stage = Path(sys.argv[1]).resolve(strict=True)
    if stage!=Path("D:/SkynetVS-Lab/B16-afe96736") or sys.argv[2] not in ("--fixture","--one-input"):
        raise ValueError("scope")
    if len(sys.argv)==4 and sys.argv[3]=="--child":
        return sample(stage,sys.argv[2]=="--one-input")
    with subprocess.Popen([sys.executable,"-I","-B","-X","utf8",__file__,stage,sys.argv[2],"--child"],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            if child.stdout.readline().strip()!="ready":
                raise ValueError("setup")
            start = time.monotonic()
            data,_ = child.communicate("start\n",timeout=4)
            if child.returncode:
                raise ValueError("no verified result")
            report = json.loads(data)
            report["process_ms"] = round(1000*(time.monotonic()-start))
            print(report)
            if report["live"]:
                with (stage/"mic-release-47.json").open("x",encoding="utf-8",newline="\n") as out:
                    json.dump(report,out,indent=2)
                    out.write("\n")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


if __name__=="__main__":
    main()
