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
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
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
            def __enter__(self):
                return self
            def __exit__(self,*args):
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
        def __enter__(self):
            return self
        def __exit__(self,*args):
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
        finally:
            idle_view.exit()
            idle_host.close()
    dest = stand/("interruptions-"+sys.argv[2]+".json")
    with dest.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(result,out,ensure_ascii=False,indent=2)
        out.write("\n")
    print(dest)
