"""R23. Real Qt dispatch, Speech, Voice, Host and A2. Memory-only audio and recognizer."""
from contextlib import ExitStack,closing
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from threading import Event
import time
from types import SimpleNamespace
from unittest.mock import patch
import wave

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"src"),str(HERE)]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["GIT_NO_LAZY_FETCH"] = "1"
from PySide6.QtWidgets import QApplication,QMessageBox
from skynet import desk,output,pack_ui,profile,sound,voice,win32
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check
from audit import voice_cycle,voice_indication,sha
from versions import previous

BASE = "2a7e85ceaeea3c83a426e285f1a2db2a0cef05d8"
OLD = "37000069aeb5f986449c5b9d931b51b8f8bf56348f571c864d428e45a4266fba"
ACK = "Слушаю."
COMMAND = "громче"
JOINED = "скайнет "+COMMAND
PLAN = {"stop_plan","close_fault"}
SPLIT = {"split","opening","stop_ack","gap","partial","expired","lost","stop_decode","wake_expired"} | PLAN
CASES = ("joined","split","partial","expired","wake_expired","late_queue","lost","stop_decode",
         "stop_ack","gap","opening","stop_plan","close_fault","replace","deny_text","deny_action",
         "review_expired","stop_reply")


class CallbackStop(Exception):
    pass


class Audio:
    def __init__(self,case):
        self.case = case
        self.now = 1777770000
        self.lines = ["скайнет",COMMAND] if case in SPLIT else [JOINED]
        self.trace,self.calls,self.replies = [],[],[]
        self.level = 20
        self.entered,self.release,self.idle = Event(),Event(),Event()
        self.active = None
        self.index = 0

    def gate(self):
        self.entered.set()
        check(self.release.wait(6),"barrier")

    def binding(self,name):
        if self.case=="lost" and self.index==2 and self.active is None:
            self.trace.append("lost")
            raise OSError("input disconnected")
        return 0,"fixture"

    def input(self,callback,**options):
        self.index += 1
        n = self.index
        self.trace.append("open")
        if (self.case=="opening" or self.case in PLAN) and n==2:
            self.gate()
        def feed():
            try:
                callback(b"\x10\x00"*800,800,None,False)
            except CallbackStop:
                pass
        def start():
            check(self.active is None,"input overlap")
            self.active = "input"
            self.trace.append("start")
            if n>len(self.lines):
                self.idle.set()
            else:
                self.feed = feed
                feed()
        def close(ignore_errors):
            check(not ignore_errors and self.active in (None,"input"),"input close")
            self.active = None
            if self.case=="close_fault" and n==2:
                self.active = "unknown"
                self.trace.append("close failed")
                raise OSError("no receipt")
            self.trace.append("close")
        return SimpleNamespace(start=start,close=close)

    def decoder(self,model,rate):
        def accept(block):
            check(self.active=="input" and len(block)==1600,"frame")
            if self.case=="partial" and self.index==2:
                self.feed()  # run to the configured sample limit, without an endpoint
                return False
            return True
        def result():
            if self.case in ("expired","stop_decode") and self.index==2:
                self.gate()
            line = self.lines[self.index-1]
            self.trace.append(line)
            return json.dumps(dict(text=line,result=[dict(start=0,end=.05)]))
        def tail():
            self.trace.append("forced tail")
            return json.dumps(dict(text=COMMAND))
        return SimpleNamespace(AcceptWaveform=accept,Result=result,FinalResult=tail,SetWords=lambda _:None)

    def render(self,text,*args,**kwargs):
        check(self.active is None,"capture during render")
        self.replies.append(text)
        buf = BytesIO()
        with wave.open(buf,"wb") as wav:
            wav.setparams((1,2,16000,0,"NONE",""))
            wav.writeframes(b"\x10\x00"*800)
        return buf.getvalue()

    def output(self,**kwargs):
        def start():
            check(self.active is None,"output overlap")
            self.active = "output"
        def write(data):
            check(self.active=="output" and bytes(data)==b"\x04\x00"*800,"output PCM")
            self.trace.append("write")
            if self.case in ("stop_ack","stop_reply","wake_expired","release"):
                self.gate()
        def stop(ignore_errors):
            self.trace.append("drain")
        def close(ignore_errors):
            self.active = None
            self.trace.append("released")
        return SimpleNamespace(start=start,write=write,stop=stop,close=close)

    def volume(self):
        return None,["fake",self.level/100,False]

    def apply(self,old,new):
        self.calls.append([round(old[1]*100),round(new[1]*100)])
        check(old==self.volume()[1] and new==["fake",.3,False],"wrong target")
        self.trace.append("effect")
        self.level = 30


def indication(v,sd,pump,mark):
    """Block inside the device calls. Only the Qt thread samples the display."""
    opening,started,closing,closed,writing,drain = (Event() for _ in range(6))
    class Input:
        def __init__(self,**kwargs):
            pass
        def start(self):
            opening.set()
            check(started.wait(5),"start gate")
        def close(self,ignore_errors):
            closing.set()
            check(closed.wait(5),"close gate")
    class Output:
        def __init__(self,**kwargs):
            pass
        def start(self):
            pass
        def write(self,data):
            writing.set()
            check(drain.wait(5),"output gate")
        def stop(self,ignore_errors):
            pass
        def close(self,ignore_errors):
            pass
    sd.RawInputStream,sd.RawOutputStream = Input,Output
    try:
        mark("idle")
        v.standby = True
        v.say("Ответ.")
        pump(lambda:opening.is_set() and writing.is_set())
        mark("monitor_start")
        started.set()
        pump(lambda:v.state.text()=="Озвучивание и микрофон")
        mark("duplex")
        v.monitor.click()
        pump(closing.is_set)
        mark("revoke_monitor")
        check(not v.stop_event.is_set() and not v.stop_event.monitor.released.is_set(),"split stop")
        closed.set()
        pump(lambda:v.stop_event.monitor.released.is_set() and v.state.text()=="Озвучивание")
        mark("output_only")
        class DuringDecision(QMessageBox):
            def exec(self):
                drain.set()
                pump(lambda:not v.worker)
                check(v.state.text()=="Ожидаю решения","nested completion")
                return QMessageBox.No
        v.decision(DuringDecision(v))
        check(not v.standby and not v.indicator.isActive() and v.state.text()=="Готов","unexpected rearm")
        with patch.object(v.speech,"render",side_effect=ValueError("synthesis_failed")):
            v.say("Сбой.")
            pump(lambda:not v.worker)
            mark("synthesis_error")
        with patch.object(sd,"RawInputStream",side_effect=OSError("open")):
            v.listen()
            pump(lambda:not v.worker)
            mark("open_error")
        closing.clear()
        closed.clear()
        with patch.object(Input,"start",side_effect=OSError("start")):
            v.listen()
            pump(closing.is_set)
            mark("closing")
            closed.set()
            pump(lambda:not v.worker)
            mark("start_error")
        opening.clear()
        started.clear()
        closing.clear()
        closed.clear()
        v.listen()
        pump(opening.is_set)
        v.stop_audio()
        mark("cancel_start")
        started.set()
        pump(closing.is_set)
        mark("cancel_close")
        closed.set()
        pump(lambda:not v.worker)
        closing.clear()
        closed.clear()
        v.listen()
        pump(lambda:v.voice_state().mic=="command")
        mark("command")
        v.exit()
        pump(closing.is_set)
        check(v.worker and v.port.ui is v,"early exit")
        mark("exit_pending")
        closed.set()
        pump(lambda:not v.worker and v.port.ui is None)
        mark("exited")
    finally:
        for gate in (started,closed,drain):
            gate.set()


def release_contract(v,a,pump):
    """Keep the original command snapshot while a later input uses a new handle."""
    snapshots = {}
    def command(name,fail):
        finish = Event()
        def close(ignore_errors):
            check(not ignore_errors,"ignored close")
            if fail:
                raise OSError("no receipt")
        def listen(cancel):
            with sound.device_stream(SimpleNamespace(start=lambda:None,close=close),cancel=cancel):
                check(finish.wait(5),"command gate")
            return ""
        v.audio("listen",listen)
        try:
            pump(lambda:v.voice_state().mic=="command")
            snapshots[name] = v.voice_state()
            if not fail:
                # Same window and active command. Only the supplied snapshot changes.
                with patch.object(v,"voice_state",return_value=snapshots["ordinary"]):
                    v.refresh_audio()
                    check(v.state.text()=="Микрофон включён","warning outside snapshot")
                v.refresh_audio()
                check("закрытие не подтверждено" in v.state.text(),"missing previous input warning")
        finally:
            finish.set()
        # Sample after close, before the queued completion updates the session.
        check(v.stop_event.released.wait(3),"missing completion")
        check(v.stop_event.activity.failed is fail and
              v.stop_event.activity.mic==("unknown" if fail else "off"),"individual input close")
        if fail:
            snapshots["before_delivery"] = v.voice_state()
        pump(lambda:not v.worker)
    command("ordinary",True)
    snapshots["failed_close"] = v.voice_state()
    command("next_input",False)
    snapshots["next_closed"] = v.voice_state()
    v.say("Ответ.")
    pump(a.entered.is_set)
    snapshots["speaking"] = v.voice_state()
    a.release.set()
    pump(lambda:not v.worker)
    snapshots["after_speech"] = v.voice_state()
    return snapshots


def trial(app,case,prior=None,states=None):
    a = Audio("stop_ack" if case=="ack" else case)
    opts = dict(desk.DEFAULTS,spoken=True,seconds=2,interrupt=case in ("ack","indication"))
    assets = SimpleNamespace(pack=SimpleNamespace(present=lambda:False))
    port = Windows(assets,Understanding(),opts)
    routes = output.Outputs((output.OutputDevice("fake","Стенд"),),("fake",)*3)
    sd = SimpleNamespace(RawInputStream=a.input,RawOutputStream=a.output,CallbackStop=CallbackStop)
    recognizer = SimpleNamespace(KaldiRecognizer=a.decoder)
    errors = []
    def mark(name):
        state = v.voice_state()
        states[name] = [state.core,state.mic]
    def pump(predicate):
        end = time.monotonic()+4
        while not predicate() and not errors and time.monotonic()<end:
            app.processEvents()
            time.sleep(.002)
        check(not errors and predicate(),str((case,errors,a.trace,a.replies)))
    def settle():
        end = time.monotonic()+.2
        pump(lambda:time.monotonic()>=end)
    class Dialog(QMessageBox):
        def exec(self):
            if self.windowTitle()=="Проверка распознавания":
                if states is not None and case=="split":
                    mark("review")
                check(self.text().endswith("\n"+COMMAND) and not a.calls and not host.pending,"preview")
                accept = case!="deny_text"
                a.trace.append("review" if accept else "deny text")
                if case=="review_expired":
                    a.now += 16
                button = next(b for b in self.buttons() if b.text()==("Принять" if accept else "Отмена"))
                button.click()
                return 0
            if "Непрерывно слушать" in self.text():
                a.trace.append("arm")
                return QMessageBox.Yes
            check(host.pending and host.pending[2]=="windows" and "20% → 30%" in self.text()
                  and not a.calls,"unexpected action")
            if states is not None and case=="split":
                mark("approve")
            accept = case in ("joined","split","stop_reply")
            a.trace.append("approve" if accept else "deny action")
            return QMessageBox.Yes if accept else QMessageBox.No

    with ExitStack() as stack:
        stack.enter_context(patch.dict(sys.modules,sounddevice=sd,vosk=recognizer))
        def replace(obj,key,value):
            stack.enter_context(patch.object(obj,key,value))
        replace(sys,"excepthook",lambda typ,err,tb:errors.append(str(err)))
        replace(desk,"QMessageBox",Dialog)
        replace(pack_ui,"enough_memory",lambda:False)
        replace(desk,"input_devices",lambda:[])
        replace(output,"snapshot",lambda:routes)
        replace(win32,"volume",a.volume)
        replace(win32,"set_audio",a.apply)
        replace(sound,"input_binding",a.binding)
        if prior:
            replace(sound,"blocks",prior.blocks)
        reopen = case=="reopen"
        name = ("old-" if prior else "new-")+("release" if reopen else case)
        host = stack.enter_context(closing(Host(name,not reopen,platform=port,clock=lambda:a.now)))
        client = Console(host)
        v = desk.Desktop(client,True)
        v.poller.stop()
        v.speech.model,v.speech.name = object(),"small"
        replace(v.speech,"render",a.render)
        try:
            if case=="release":
                return release_contract(v,a,pump)
            if reopen:
                return v.voice_state()
            if case=="indication":
                return indication(v,sd,pump,mark)
            endpoints = []
            wait = v.speech.wait_address
            def observe(options,cancel):
                result = wait(options,cancel)
                endpoints.append(result)
                return result
            replace(v.speech,"wait_address",observe)
            v.monitor.click()
            if case=="ack":
                pump(a.entered.is_set)
                check(v.standby and v.options["interrupt"] and v.client.voice.awaiting
                      and v.stop_event.monitor is None and a.replies==[ACK],"ACK routing")
                pump(lambda:v.state.text()=="Озвучивание")
                mark("ack")
                v.monitor.click()
                a.release.set()
                pump(lambda:not v.worker)
                check(a.index==1 and not v.standby and not a.calls,"ACK rearm")
                return
            if case in ("late_queue","replace"):
                old = v.audio_id
                v.worker.join(3)  # Keep the real queued completion outside the Qt loop.
                check(len(endpoints)==1 and v.stop_event.released.is_set(),"missing endpoint")
                if case=="late_queue":
                    replace(voice,"time",SimpleNamespace(monotonic=lambda:time.monotonic()+2))
                    a.trace.append("late")
                else:
                    a.trace.append("revoke")
                    v.monitor.click()
                    pump(lambda:not v.worker)
                    check(not v.standby and not client.voice.listener,"still listening")
                    v.monitor.click()
                    pump(a.idle.is_set)
                    current = v.ticket
                    check(current and current!=old and v.listening_generation==3,"listener reuse")
                    v.bridge.done.emit("address",old,endpoints[0])
                    if states is not None:
                        pump(lambda:v.voice_state().mic=="address")
                        mark("stale")
                    check(client.voice.endpoint(old,endpoints[0]) is None and v.ticket==current
                          and client.voice.listener[0]==current,"old listener")
                    a.trace.append("stale ignored")
            if case in PLAN:
                pump(a.entered.is_set)
                q = client.invoke("text","перестань слушать")
                check(q["status"]=="ASK" and q["preview"]["skill"]=="STOP_LISTEN","stop plan")
                run = v.stop_event
                check(client.invoke("approve",q["nonce"])["status"]=="WAITING" and run.wait(2)
                      and not run.released.is_set() and client.invoke("collect_background") is None,"early receipt")
                a.trace.append("revoke")
                if states is not None and case=="stop_plan":
                    mark("a2_wait")
                a.release.set()
                check(port.background.done.wait(3) and run.released.is_set(),"missing receipt")
                a.trace.append(client.invoke("collect_background")["status"])
                check(client.invoke("approve",q["nonce"])["status"]=="DENIED","stop replay")
            if case in ("opening","stop_ack","stop_reply","expired","wake_expired","stop_decode"):
                pump(a.entered.is_set)
                if states is not None and case=="opening":
                    mark("open")
                if case in ("expired","wake_expired"):
                    a.now += 16
                    a.trace.append("expired")
                else:
                    a.trace.append("revoke")
                    v.monitor.click()
                a.release.set()
            if case=="gap":
                pump(lambda:not v.worker and a.replies==[ACK])
                if states is not None:
                    mark("awake")
                a.trace.append("revoke")
                v.monitor.click()
            if case in PLAN or case in ("opening","stop_ack","stop_reply","gap","stop_decode","lost","deny_action","deny_text"):
                pump(lambda:not v.worker and not v.standby)
                settle()
            else:
                pump(a.idle.is_set)
                check(v.standby and client.voice.listener and v.stop_event.kind=="address","not rearmed")
            standby = v.standby
            if standby:
                a.trace.append("off")
                v.monitor.click()
                pump(lambda:not v.worker)
            check(a.active==("unknown" if case=="close_fault" else None),"stream state")
            if states is not None and case=="close_fault":
                mark("close_fault")
                other = Audio("stop_reply")
                replace(v.speech,"render",other.render)
                sd.RawOutputStream = other.output
                v.say("Ответ.")
                pump(other.entered.is_set)
                mark("speech_after_fault")
                other.release.set()
                pump(lambda:not v.worker)
                mark("after_fault")
            check(not v.standby and not host.pending and not client.voice.preview and not client.voice.awaiting
                  and not client.voice.window and not client.voice.listener and not client.voice.output,"unfinished")
            events = host.profile.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            journal = [list(r) for r in host.profile.db.execute("SELECT skill,state FROM external")]
            return dict(case=case,trace=a.trace,replies=a.replies,events=events,journal=journal,
                        calls=a.calls,level=a.level,returned=standby,generation=v.listening_generation)
        finally:
            a.release.set()
            v.stop_audio()
            if v.worker:
                v.worker.join(3)
                app.processEvents()
            if not v.exiting:
                v.exit()
            v.deleteLater()
            app.processEvents()


def main(stand,uid):
    check(stand.resolve(strict=True)==stand and profile.LAB in stand.parents
          and re.fullmatch("[0-9a-f]{12}",uid),"stand")
    root = stand/("r23-"+uid)
    root.mkdir()
    check(root.resolve(strict=True)==root,"fixture root")
    app = QApplication(["voice-cycle","-platform","offscreen"])
    check(app.platformName()=="offscreen","Qt platform")
    app.setQuitOnLastWindowClosed(False)
    with patch.object(profile,"LAB",root):
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            prior = previous(Path(tmp),BASE,"sound")
            check(sha256(Path(prior.__file__).read_bytes()).hexdigest()==OLD,"baseline")
            before = [trial(app,case,prior) for case in ("opening","stop_plan")]
        states = {}
        rows = [trial(app,case,states=states) for case in CASES]
        for case in ("ack","indication"):
            trial(app,case,states=states)
        release = trial(app,"release")
        release["new_session"] = trial(app,"reopen")
    result = dict(base=BASE,prior=OLD,current=sha256(Path(sound.__file__).read_bytes()).hexdigest(),
                  before=before,rows=rows)
    voice_cycle(result,live=True)
    path = root/"voice-cycle.json"
    with path.open("x",encoding="utf8",newline="\n") as f:
        json.dump(result,f,ensure_ascii=False,indent=2,sort_keys=True)
        f.write("\n")
    data = dict(states=states,cycle=sha(path),driver=sha(Path(__file__)),
                release={k:[s.core,s.mic,s.input_release_unconfirmed] for k,s in release.items()},
                sources={name:sha(HERE.parent/"src/skynet"/name) for name in
                         ("desk.py","sound.py","indication.py")})
    voice_indication(data)
    report = root/"voice-indication.json"
    with report.open("x",encoding="utf8",newline="\n") as f:
        json.dump(data,f,ensure_ascii=False,indent=2,sort_keys=True)
        f.write("\n")
    print(report)
    print(path)


if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
