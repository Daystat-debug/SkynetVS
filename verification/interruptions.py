"""Interrupt real synthesis children and drive offscreen Qt with synthetic input and output."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"src"),str(Path(__file__).resolve().parent)]
from PySide6.QtWidgets import QApplication
from skynet.assets import Assets
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB
from skynet.sound import Speech,waveform
from skynet.voice import pcm


def until(app,finished,seconds=15):
    end = time.monotonic()+seconds
    while not finished() and time.monotonic()<end:
        app.processEvents()
        time.sleep(.01)
    check(finished(),"deadline")


def processes(speech):
    real = subprocess.Popen
    rows = []
    for voice in ("irina","pavel","ruslan"):
        stopped = threading.Event()
        children = []
        def start(*args,**kwargs):
            proc = real(*args,**kwargs)
            children.append(proc)
            check(proc.poll() is None,"child already gone")
            stopped.set()
            return proc
        with patch("subprocess.Popen",start):
            check(speech.render("Проверка длинной реплики. "*12,voice,cancel=stopped) is None,"late data")
        check(len(children)==1 and children[0].poll() not in (0,None),"not stopped")
        check(waveform(speech.render("Готово.",voice,cancel=threading.Event()))["peak"]>0,"restart")
        rows.append([voice,len(children),children[0].returncode,True])
    return rows


def boundaries(speech,wav):
    cases = []
    for point in ("before","render","write"):
        stopped = threading.Event()
        calls = []
        def render(*args,**kwargs):
            calls.append("render")
            if point=="render":
                stopped.set()
            return wav
        class Output:
            def __init__(self,**kwargs):
                calls.append("open")
            def start(self):
                pass
            def close(self,ignore_errors):
                check(not ignore_errors,"silent close")
                calls.append("close")
            def write(self,chunk):
                calls.append("write")
                stopped.set()
            def abort(self,ignore_errors):
                check(not ignore_errors,"abort ignored")
                calls.append("abort")
        if point=="before":
            stopped.set()
        with patch.object(speech,"render",render),patch("sounddevice.RawOutputStream",Output):
            check(speech.speak("Тест.",DEFAULTS,stopped) is False,"cancelled output")
        cases.append([point,calls])
    check(cases==[["before",[]],["render",["render"]],["write",["render","open","write","abort","close"]]],
          "boundary calls")
    return cases


def network(speech):
    log = []
    stopped = threading.Event()
    class Offline:
        def __init__(self,*a,**kw):
            log.append("create")
        async def save(self,path):
            try:
                log.append("save")
                stopped.set()
                await asyncio.sleep(6)
            finally:
                log.append("released")
    opts = dict(DEFAULTS,voice="edge",network=True,online_once=True)
    with patch("edge_tts.Communicate",Offline),patch.object(speech,"render",side_effect=AssertionError):
        check(speech.speak("Тест.",opts,stopped) is False and
              speech.online("Тест.",opts,stopped) is False and log==["create","save","released"],"online")
    return log


def monitored(app,view,stand,mode):
    """Use a real Vosk endpoint and real WinRT synthesis. Substitute only audio devices."""
    ready,consumed,resumed = threading.Event(),threading.Event(),threading.Event()
    entered,closed = threading.Event(),threading.Event()
    order = {"voice":[7,3,2],"control":[7,3,8],"button":[7,3],"device":[7,3,2],"quit":[7,3]}[mode]
    audio = b"".join(pcm((stand/"dialogue"/f"{i}.wav").read_bytes())+bytes(32000) for i in order)
    chunks = []
    released = []
    seen = []
    heard = []
    voice = view.client.voice
    read = view.speech.addressed
    def observe(*args,**kwargs):
        check(kwargs.get("stop_only"),"wrong reader")
        result = read(*args,**kwargs)
        if result:
            heard.append(result.text)
        return result
    def blocks(seconds,cancel,device):
        try:
            entered.set()
            check(seconds is None and ready.wait(9),"no synthesis")
            for n in range(0,len(audio),1600):
                yield audio[n:n+1600]
            consumed.set()
            end = time.monotonic()+10
            while not cancel.is_set() and time.monotonic()<end:
                time.sleep(.01)
        finally:
            closed.set()
    class Output:
        def __init__(self,**kwargs):
            check(kwargs["samplerate"]==16000,"rate")
        def start(self):
            pass
        def stop(self,ignore_errors):
            check(not ignore_errors,"silent drain")
        def close(self,ignore_errors):
            check(not ignore_errors,"silent close")
            released.append("close")
        def write(self,data):
            check(len(data)<=800,"block")
            chunks.append(len(data))
            ready.set()
            if len(chunks)==1:
                if mode=="control":
                    check(consumed.wait(8),"did not reach control tail")
                else:
                    check(view.stop_event.wait(10),"did not interrupt")
        def abort(self,ignore_errors):
            released.append("abort")
    def standby(opts,cancel):
        seen.append([closed.is_set(),released[-1:] == ["close"],bool(voice.listener),bool(voice.output)])
        resumed.set()
        cancel.wait(10)
    def binding(device):
        return (0,"changed" if mode=="device" and ready.is_set() else "fixture")
    with patch("skynet.sound.blocks",blocks),patch("skynet.sound.input_binding",binding), \
         patch.object(view.speech,"addressed",observe),patch.object(view.speech,"wait_address",standby), \
         patch("sounddevice.RawOutputStream",Output):
        view.standby = True
        view.options.update(interrupt=True,voice="irina",spoken=True)
        view.say("Длинная реплика для проверки остановки. "*7)
        old = view.ticket
        check(view.skip_reply.isVisible() and voice.output==old and not voice.listener,"speaker")
        until(app,lambda:entered.is_set() and ready.is_set())
        if mode in ("button","quit"):
            until(app,consumed.is_set)
            if mode=="button":
                view.skip_reply.click()
            else:
                view.exit()
                check(view.isVisible() and view.exiting and not view.isEnabled(),"early exit")
        if mode=="device":
            until(app,lambda:not view.worker)
            check(not resumed.is_set() and not view.standby and
                  "Ошибка голоса или микрофона" in view.log.toPlainText(),"lost input")
        elif mode=="quit":
            until(app,lambda:not view.isVisible() and not view.worker)
            check(not resumed.is_set() and not view.standby,"reopened")
        else:
            until(app,resumed.is_set)
            check(seen==[[True,True,True,False]] and view.standby,"overlap")
            # A duplicate completion cannot retire or replace the new microphone job.
            current = view.ticket
            view.completed("speak",old,False)
            check(view.worker and view.ticket==current and current!=old and voice.listener,"late completion")
            view.monitor.click()
            until(app,lambda:not view.worker)
        check(closed.is_set() and not voice.listener and not voice.output and not view.standby and
              not view.host.pending and not voice.preview and not view.host.profile.db.execute(
              "SELECT 1 FROM events").fetchone(),"unexpected event")
        check(heard==(["скайнет замолчи"] if mode=="voice" else []),"interruption gate")
        check(released==(["close"] if mode=="control" else ["abort","close"]) and
              (len(chunks)>1 if mode=="control" else len(chunks)==1),"delivery")
        return dict(mode=mode,order=order,pcm=hashlib.sha256(audio).hexdigest(),heard=heard,
                    blocks=len(chunks),released=released,resume=seen,stopped=True)


def legacy_stops(stand):
    """Run only the two pinned dispatch functions with fixed NLU results and control callbacks."""
    import tempfile
    from types import SimpleNamespace
    import importlib.util
    old = "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba"
    root = Path(__file__).resolve().parents[1]
    pins = {"command_window_runtime":"04667557d771b0e27f992f44d2c776cd0178d7184ade3ca35ea31fc5f1a47b36",
            "speech_interrupt":"96c0ad09e1cfca3d7bf771c717e8887bb0a087a3aa17bdc0259142516c3fc956"}
    rows = []
    with tempfile.TemporaryDirectory(dir=stand) as work:
        for name,pin in pins.items():
            raw = subprocess.check_output(["git","show",old+":modules/"+name+".py"],cwd=root)
            check(hashlib.sha256(raw).hexdigest()==pin,"0.8.9 control dispatch")
            path = Path(work)/(name+".py")
            path.write_bytes(raw)
            spec = importlib.util.spec_from_file_location("_legacy_"+name,path)
            m = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(m)
            finally:
                del sys.modules[spec.name]
            for active in (False,True):
                for label in ("STOP_LISTEN","STOP_TALKING"):
                    calls = []
                    state = SimpleNamespace(is_command_window_open=lambda:active,has_pending_command=lambda:False,
                        event=lambda *a:None,is_speaking=lambda:active,stop=lambda:calls.append("stop"))
                    predict = lambda *a,**kw:{"intent":label}
                    if name=="command_window_runtime":
                        r = m.handle_command_window_phrase("тест",mode_manager=state,logger=state,now=1,
                            pending_command_wait_sec=1,is_only_hotword_func=lambda s:False,norm_func=str,
                            merge_phrases_func=lambda a,b:a+b,looks_incomplete_command_func=lambda s:False,
                            handle_command_text_func=predict,extend_cmd_window_func=lambda:calls.append("extend"),
                            close_cmd_window_func=lambda *a,**kw:calls.append("close"))
                    else:
                        r = m.handle_phrase_while_tts_speaking("тест",tts=state,logger=state,
                            has_hotword_func=lambda s:False,strip_hotword_func=str,
                            normalize_func=lambda s:(s,False),predict_func=predict)
                    rows.append([name,active,label,r.handled,r.reason,calls])
    return dict(base=old,pins=pins,rows=rows)


def idle_stops(view):
    """Observe commands before a stream is opened, without assuming that success is correct."""
    rows = []
    def idle():
        voice = view.client.voice
        check(not view.worker and not view.standby and not voice.listener and not voice.output,"idle")
    for phrase in ("стоп слушать","замолчи"):
        idle()
        r = view.client.invoke("text",phrase)
        if r.get("code")=="windows":
            r = view.client.invoke("approve",r["nonce"])
        rows.append([phrase,r.get("skill"),r["status"],r["message"]])
        idle()
    return rows


def interruptions_at_claim(app,assets,uid):
    """Stop before reservation, release after verifier timeout or lose the owner."""
    rows = []
    for mode in ("cancel","timeout","retire"):
        name = "desk-stop-"+mode+"-"+uid
        def owner(create):
            return Host(name,create,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
        h = owner(True)
        view = Desktop(Console(h),True)
        view.poller.stop()
        entered,release = threading.Event(),threading.Event()
        try:
            def output(cancel):
                check(cancel.wait(10),"missing stop")
                check(release.wait(10),"held output")
                return False
            view.audio("preview",output)
            run = view.stop_event
            request = run.request
            def delayed(claim):
                entered.set()
                if mode=="cancel":
                    check(release.wait(3),"held claim")
                request(claim)
            run.request = delayed
            event = h.event("замолчи")
            q = h.submit(event)
            r = h.confirm(q["nonce"])
            job = h.platform.background
            check(r["status"]=="WAITING" and entered.wait(2),"missing claim")
            if mode=="cancel":
                check(h.stop_background(),"early cancel")
                release.set()
            else:
                check(run.wait(2) and not h.stop_background(),"late cancel")
                if mode=="retire":
                    h.close()
                    release.set()
            check(job.done.wait(7),"missing receipt")
            if mode=="retire":
                check(h.collect_background() is None,"retired host")
                status = "retired"
            else:
                status = h.collect_background()["status"]
                if mode=="cancel":
                    check(not run.is_set() and not job.claimed and status=="FAILED","unexpected stop")
                    view.interrupt_reply()
                else:
                    check(status=="UNKNOWN" and not run.released.is_set(),"false success")
                release.set()
            until(app,lambda:not view.worker)
            check(run.released.is_set(),"worker")
        finally:
            release.set()
            view.exit()
            until(app,lambda:not view.worker)
            h.close()
        reopened = owner(False)
        try:
            receipt = [tuple(row) for row in reopened.profile.db.execute("SELECT skill,state FROM external")]
            expected = "FAILED" if mode=="cancel" else "UNKNOWN"
            check(receipt==[("STOP_TALKING",expected)] and
                  bool(reopened.blocked("SET_TIMER"))==(expected=="UNKNOWN") and
                  reopened.submit(event)["status"]=="DENIED" and reopened.confirm(q["nonce"])["status"]=="DENIED",
                  "reopen safety")
            rows.append([mode,job.claimed,status,receipt[0][1]])
        finally:
            reopened.close()
    return rows


def monitor_race(app,assets,uid,wav):
    """Control the gap between consent and reservation with and without silent input frames."""
    import sounddevice as sd
    results = []
    for feed in (False,True):
        host = Host("desk-gap-"+str(int(feed))+"-"+uid,True,
                    platform=Windows(assets,Understanding(),dict(DEFAULTS,interrupt=True,spoken=True,voice="irina")))
        c = Console(host)
        view = Desktop(c,True)
        view.show()
        view.poller.stop()
        app.processEvents()
        reading,playing,release,closed = (threading.Event() for i in range(4))
        class Input:
            def __init__(self,callback,**options):
                self.feed = callback
            def start(self):
                def deliver():
                    while not closed.wait(.05):
                        try:
                            self.feed(bytes(1600),800,None,False)
                        except sd.CallbackStop:
                            return
                if feed:
                    self.thread = threading.Thread(target=deliver,daemon=True)
                    self.thread.start()
                reading.set()
            def close(self,ignore_errors):
                closed.set()
                if feed:
                    self.thread.join(1)
                    check(not self.thread.is_alive(),"input fixture")
        class Output:
            def __init__(self,**options):
                pass
            def start(self):
                playing.set()
            def write(self,chunk):
                check(release.wait(6),"output fixture")
            def close(self,ignore_errors):
                pass
            stop = abort = close
        try:
            view.speech.load("small")
            with patch("skynet.sound.input_binding",return_value=(0,"fixture")), \
                 patch.object(sd,"RawInputStream",Input),patch.object(sd,"RawOutputStream",Output), \
                 patch.object(view.speech,"render",return_value=wav):
                view.standby = True
                view.say("Тест.")
                until(app,lambda:playing.is_set() and reading.is_set())
                speaker = view.stop_event
                monitor = speaker.monitor
                request = monitor.request
                def delayed(claim):
                    time.sleep(1.35)
                    request(claim)
                q = c.invoke("text","перестань слушать")
                with patch.object(monitor,"request",delayed):
                    r = c.invoke("approve",q["nonce"])
                    job = host.platform.background
                    check(r["status"]=="WAITING" and job.done.wait(5),"reservation")
                    result = c.invoke("collect_background")
                check(closed.is_set() and job.claimed==feed and speaker.is_set()!=feed,"stream state")
                release.set()
                until(app,lambda:not view.worker)
                journal = [x[0] for x in host.profile.db.execute("SELECT state FROM external")]
                replay = c.invoke("approve",q["nonce"])
                row = [feed,job.claimed,speaker.is_set(),result["status"],journal,replay["status"],view.standby]
                check(monitor.fault==(None if feed else "input_stalled") and
                      ("Данные микрофона перестали поступать" in view.log.toPlainText())!=feed,
                      "input fault classification")
                expected = "SUCCEEDED" if feed else "FAILED"
                check(row==[feed,feed,not feed,expected,[expected],"DENIED",False],str(row))
                results.append(row)
        finally:
            release.set()
            view.exit()
            until(app,lambda:not view.worker)
            host.close()
    return results


def split_controls(app,view):
    """Stream lifetimes are independent. Route typed controls through Qt and Host."""
    view.speech.load("small")
    c,h,port = view.client,view.host,view.port
    view.options.update(interrupt=True,spoken=True,voice="irina")
    log = []
    def record():
        return [list(row) for row in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
    def settle():
        view.poll()
        return not port.background
    view.confirm = lambda text:True
    for mode in ("talk","monitor","address","single","close_error"):
        started,reading,release,resumed = [threading.Event() for i in range(4)]
        order = []
        class Output:
            def __init__(self,**kw):
                pass
            def start(self):
                order.append("play")
                started.set()
            def write(self,chunk):
                if mode=="monitor":
                    check(release.wait(7),"reply not released")
                else:
                    check(view.stop_event.wait(7),"reply still active")
            def stop(self,ignore_errors):
                check(not ignore_errors,"silent drain")
                order.append("drain")
            def abort(self,ignore_errors):
                check(not ignore_errors,"silent abort")
                order.append("abort")
            def close(self,ignore_errors):
                check(not ignore_errors,"silent release")
                order.append("output closed")
        class Input:
            def __init__(self,**kw):
                pass
            def start(self):
                reading.set()
            def close(self,ignore_errors):
                check(not ignore_errors,"silent input release")
                order.append("input error" if mode=="close_error" else "input closed")
                if mode=="close_error":
                    raise OSError("close")
        def resume(opts,cancel):
            check(sorted(order)==sorted(["input closed","abort","play","output closed"]),"early resume")
            resumed.set()
            cancel.wait(7)
        with patch("skynet.sound.input_binding",return_value=(0,"fixture")), \
             patch("sounddevice.RawInputStream",Input),patch("sounddevice.RawOutputStream",Output):
            view.standby = mode in ("talk","monitor","address")
            if mode in ("talk","monitor"):
                with patch.object(view.speech,"wait_address",resume):
                    view.say("Тест.")
                    until(app,lambda:started.is_set() and reading.is_set())
                    speaker = view.stop_event
                    view.send("замолчи" if mode=="talk" else "перестань слушать",typed=True)
                    check(view.stopping(),"missing audio wait")
                    until(app,settle)
                    if mode=="monitor":
                        check(order==["play","input closed"] and not view.standby and c.voice.output
                              and not speaker.is_set() and view.worker,"reply lost")
                        release.set()
                        until(app,lambda:not view.worker)
                        check(order[-2:]==["drain","output closed"] and not resumed.is_set(),"wrong stop")
                    else:
                        until(app,resumed.is_set)
                        check(view.standby and c.voice.listener and not c.voice.output,"lost standby")
                        view.stop_audio()
                        until(app,lambda:not view.worker)
                    check(speaker.monitor.released.is_set() and speaker.released.is_set(),"release")
            else:
                view.listen()
                until(app,reading.is_set)
                original = view.ticket
                view.send("замолчи",typed=True)
                check(view.ticket==original and not view.stop_event.is_set() and not h.pending,"wrong direction")
                view.send("стоп слушать",typed=True)
                check(view.stopping(),"missing input wait")
                until(app,settle)
                until(app,lambda:not view.worker)
                view.completed("listen",original,"поставь таймер на пять минут")
                check(not view.standby and not c.voice.window and not c.voice.listener and not c.voice.preview
                      and not h.pending and not h.world.reader.read().active(h.clock()),"late input")
            expected = ["STOP_TALKING" if mode=="talk" else "STOP_LISTEN",
                        "UNKNOWN" if mode=="close_error" else "SUCCEEDED"]
            check(record()[-1]==expected and len(record())==len(log)+1,"unproved release")
            log.append([mode,sorted(order) if mode=="talk" else order,resumed.is_set(),*expected])
    check(h.blocked("SET_TIMER"),"failed close did not block")
    return log


def approvals(app,view):
    c,h = view.client,view.host
    cases = []
    def rows():
        return [list(r) for r in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
    def hold(cancel):
        return not cancel.wait(5)
    view.audio("preview",hold)
    q = c.invoke("text","замолчи")
    view.interrupt_reply()
    until(app,lambda:not view.worker)
    view.audio("preview",hold)
    stale = c.invoke("approve",q["nonce"])
    check(stale["status"]=="DENIED" and not view.stop_event.is_set() and not rows(),"stale target")
    cases.append(["replaced",stale["status"]])
    q = c.invoke("text","замолчи")
    with patch.object(h,"clock",return_value=h.clock()+16):
        late = c.invoke("approve",q["nonce"])
    check(late["status"]=="DENIED" and not view.stop_event.is_set() and not rows(),"late target")
    cases.append(["expired",late["status"]])
    view.interrupt_reply()
    until(app,lambda:not view.worker)
    return cases


def reviewed(view):
    c,h = view.client,view.host
    view.standby = True
    w = c.invoke("standby")
    p = c.invoke("final",w["id"],"скайнет перестань слушать")
    q = c.invoke("review",p["review"])
    check(view.standby and q["preview"]["skill"]=="STOP_LISTEN","premature stop")
    accepted = c.invoke("approve",q["nonce"])
    check(accepted["status"]=="SUCCEEDED" and not view.standby and not view.worker,"standby stop")
    w = c.invoke("standby")
    check(c.invoke("final",w["id"],"скайнет")["status"]=="WAKE","no wake")
    q = c.invoke("text","стоп слушать")
    check(c.voice.awaiting and q["status"]=="ASK","lost followup")
    follow = c.invoke("approve",q["nonce"])
    check(follow["status"]=="SUCCEEDED" and not c.voice.awaiting,"followup stop")
    rows = [["standby",accepted["status"]],["followup",follow["status"]]]
    w = c.invoke("standby")
    check(c.invoke("final",w["id"],"скайнет")["status"]=="WAKE","no wake")
    h.cancel()
    stale = c.invoke("text","стоп слушать")
    check(stale["code"]=="no_listener","stale wake")
    rows.append(["expired wake",stale["status"]])
    c.voice.reset()
    view.standby = True
    q = c.invoke("text","стоп слушать")
    view.quiet()
    view.standby = True
    changed = c.invoke("approve",q["nonce"])
    check(changed["status"]=="DENIED" and view.standby,"changed standby")
    rows.append(["replaced standby",changed["status"]])
    view.quiet()
    for phrase in ("замолчи","стоп слушать"):
        w = c.invoke("listen")
        p = c.invoke("final",w["id"],phrase)
        r = c.invoke("review",p["review"])
        check(r["status"]=="DENIED","idle transcript")
        rows.append([phrase,r["code"]])
    check(h.profile.db.execute("SELECT COUNT(*) FROM external").fetchone()[0]==2,"unexpected operation")
    return rows


def exercise(app,stand,uid):
    assets = Assets(stand/"assets")
    host = Host("desk-break-"+uid,True,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    view = Desktop(Console(host),True)
    try:
        view.show()
        view.poller.stop()
        app.processEvents()
        view.speech.load("small")
        report = dict(processes=processes(view.speech),online=network(view.speech),
                      boundaries=boundaries(view.speech,(stand/"dialogue/2.wav").read_bytes()))
        report["legacy_stops"] = legacy_stops(stand)
        host.profile.db.execute("INSERT INTO external VALUES('fixture','MUTE','','UNKNOWN',0)")
        check(host.blocked("SET_TIMER"),"fixture")
        report["streams"] = [monitored(app,view,stand,mode) for mode in ("voice","control","button","device","quit")]
        check([tuple(r) for r in host.profile.db.execute("SELECT id,state FROM external")]==
              [("fixture","UNKNOWN")],"lost hold")
        report["unknown_preserved"] = True
        return report
    finally:
        if not view.exiting:
            view.exit()
        until(app,lambda:not view.worker)
        host.close()


if __name__=="__main__":
    stand = Path(sys.argv[1]).resolve()
    check(LAB in stand.parents,"stand")
    app = QApplication([])
    with patch("sounddevice.RawInputStream",side_effect=AssertionError("real input")), \
         patch("sounddevice.RawOutputStream",side_effect=AssertionError("real output")):
        result = exercise(app,stand,sys.argv[2])
        port = Windows(Assets(stand/"assets"),Understanding(),dict(DEFAULTS,spoken=False))
        idle_host = Host("desk-idle-"+sys.argv[2],True,platform=port)
        idle_view = Desktop(Console(idle_host),True)
        try:
            idle_view.show()
            idle_view.poller.stop()
            app.processEvents()
            result["idle_stops"] = idle_stops(idle_view)
            result["reviewed"] = reviewed(idle_view)
        finally:
            idle_view.exit()
            idle_host.close()
        control = Host("desk-split-"+sys.argv[2],True,platform=Windows(port.assets,Understanding(),DEFAULTS.copy()))
        view = Desktop(Console(control),True)
        try:
            view.show()
            view.poller.stop()
            app.processEvents()
            result["approvals"] = approvals(app,view)
            result["separation"] = split_controls(app,view)
            result["claims"] = interruptions_at_claim(app,port.assets,sys.argv[2])
        finally:
            view.exit()
            until(app,lambda:not view.worker)
            control.close()
        result["monitor_race"] = monitor_race(app,port.assets,sys.argv[2],(stand/"dialogue/2.wav").read_bytes())
        from listening import compare,delayed_reply
        result["rearm"] = compare(app,port.assets,stand)
        result["during_render"] = delayed_reply(app,port.assets,(stand/"dialogue/2.wav").read_bytes())
    dest = stand/("interruptions-"+sys.argv[2]+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(result,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(dest)
