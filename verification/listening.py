"""Race actual Qt dispatch and A2 without opening devices. Compare the pinned UI independently."""
import threading
import time
from unittest.mock import patch

from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token


BASE = "7a458b701ac99733bad509385c8535337b73edfe"


def pump(app,ready,seconds=3):
    end = time.monotonic()+seconds
    while not ready() and time.monotonic()<end:
        app.processEvents()
        time.sleep(.005)
    check(ready(),"audio deadline")


def trial(app,assets):
    rows = []
    for case in ("speak","address","listen","prepare","button","button-no-monitor","decline","stop","talk","late"):
        port = Windows(assets,Understanding(),dict(DEFAULTS,spoken=False,interrupt=True))
        h = Host("desk-rearm-"+token(),True,platform=port)
        c = Console(h)
        v = Desktop(c,True)
        v.poller.stop()
        v.show()
        app.processEvents()
        v.speech.name = "small"
        v.standby = True
        v.monitor.setText("Отключить микрофон")
        started,finish,entered,allow = (threading.Event() for i in range(4))
        resumed = []
        kind = case if case in ("address","listen","prepare") else "speak"
        monitor = kind=="speak" and case!="button-no-monitor"
        def stream(run):
            started.set()
            check(finish.wait(5),"held stream")
            if run.monitor and not run.monitor.released.is_set():
                run.monitor.set()
                run.monitor.finish(run.monitor.requested)
            if kind=="prepare":
                return True
            return (not run.is_set()) if kind=="speak" else ""
        def resume(opts,cancel,**kwargs):
            resumed.append([original.released.is_set(),not monitor or original.monitor.released.is_set()])
            cancel.wait(6)
        try:
            with patch.object(v.speech,"wait_address",resume),patch.object(v.speech,"hear",resume):
                v.audio(kind,stream,monitor=monitor,wake=True)
                check(started.wait(2),"missing stream")
                original = v.stop_event
                ticket = v.ticket
                receiver = original.monitor if monitor and case!="talk" else original
                result = replay = None
                if case.startswith("button"):
                    v.monitor.click()
                else:
                    q = c.invoke("text","замолчи" if case=="talk" else "перестань слушать")
                    check(q["status"]=="ASK" and not original.is_set() and v.standby,"proposal")
                    if case=="decline":
                        c.invoke("cancel")
                    else:
                        request = receiver.request
                        def hold(claim):
                            entered.set()
                            check(allow.wait(5),"reservation")
                            request(claim)
                        with patch.object(receiver,"request",hold):
                            r = c.invoke("approve",q["nonce"])
                            job = port.background
                            check(r["status"]=="WAITING" and entered.wait(2),"expected reservation")
                            if case in ("stop","talk"):
                                allow.set()
                                check(receiver.wait(2),"requested")
                            if case=="late":
                                allow.set()
                                check(receiver.wait(2),"stop during speech")
                                original.monitor.finish(True)
                            else:
                                finish.set()
                                check(original.released.wait(2),"natural finish")
                                if case in ("speak","listen","prepare","address"):
                                    pump(app,lambda:not v.worker)
                                allow.set()
                            check(job.done.wait(3),"pending receipt")
                            result = c.invoke("collect_background")["status"]
                            replay = c.invoke("approve",q["nonce"])["status"]
                output_stopped = original.is_set()
                input_stopped = bool(monitor and original.monitor.is_set())
                finish.set()
                check(original.released.wait(2),"release")
                pump(app,lambda:v.audio_id!=ticket)
                v.completed(kind,ticket,True)
                # Let both the normal 80 ms and the deferred 500 ms resumes run.
                end = time.monotonic()+.65
                pump(app,lambda:time.monotonic()>=end)
                journal = [x[0] for x in h.profile.db.execute("SELECT state FROM external")]
                check(journal==([result] if result else []) and not h.pending and
                      not c.voice.preview and not c.voice.output and all(all(x) for x in resumed),"late data")
                rows.append([case,result,replay,v.standby,len(resumed),output_stopped,input_stopped])
        finally:
            allow.set()
            finish.set()
            v.stop_audio()
            pump(app,lambda:not v.worker)
            v.exit()
            h.close()
    return rows


def delayed_reply(app,assets,wav):
    """Keep the output behind a synthesis barrier. Use real Vosk on digital silence."""
    import sounddevice as sd
    rows = []
    for case in ("button","command","emergency","close-error"):
        p = Windows(assets,Understanding(),dict(DEFAULTS,interrupt=True,spoken=True,voice="irina"))
        h = Host("desk-delay-"+token(),True,platform=p)
        client = Console(h)
        v = Desktop(client,True)
        v.poller.stop()
        v.show()
        app.processEvents()
        entered,reading,release,closed = (threading.Event() for i in range(4))
        sent = []
        def delay(*args,**kwargs):
            entered.set()
            check(release.wait(5),"synthesis hold")
            return wav
        def blocks(seconds,cancel,device):
            try:
                while not cancel.is_set():
                    reading.set()
                    yield bytes(1600)
                    time.sleep(.05)
                raise ValueError("cancelled")
            finally:
                closed.set()
                if case=="close-error":
                    raise OSError("close")
        class Output:
            def __init__(self,**options):
                check(closed.is_set(),"overlap")
            def start(self):
                sent.append("start")
            def write(self,chunk):
                if sent[-1]!="write":
                    sent.append("write")
            def stop(self,ignore_errors):
                sent.append("drain")
            def close(self,ignore_errors):
                sent.append("closed")
        try:
            v.speech.load("small")
            with patch("skynet.sound.input_binding",return_value=(0,"fixture")), \
                 patch("skynet.sound.blocks",blocks),patch.object(sd,"RawOutputStream",Output), \
                 patch.object(v.speech,"render",delay):
                v.standby = True
                v.say("Тест.")
                speaker = v.stop_event
                pump(app,lambda:entered.is_set() and reading.is_set())
                end = time.monotonic()+1.1
                pump(app,lambda:time.monotonic()>=end)
                check(not closed.is_set() and not sent,"unexpected close")
                if case=="button":
                    v.monitor.click()
                elif case=="emergency":
                    v.stop_audio()
                else:
                    q = client.invoke("text","перестань слушать")
                    r = client.invoke("approve",q["nonce"])
                    check(r["status"]=="WAITING" and p.background.done.wait(3),"stop receipt")
                    expected = "SUCCEEDED" if case=="command" else "UNKNOWN"
                    check(client.invoke("collect_background")["status"]==expected and
                          client.invoke("approve",q["nonce"])["status"]=="DENIED","stop status")
                pump(app,speaker.monitor.released.is_set)
                abort = case in ("emergency","close-error")
                check(closed.is_set() and speaker.is_set()==abort and not v.standby and not sent,"lifetime")
                release.set()
                pump(app,lambda:not v.worker)
                check(sent==([] if abort else ["start","write","drain","closed"])
                      and not client.voice.output and not v.standby,"playback")
                journal = [x[0] for x in h.profile.db.execute("SELECT state FROM external")]
                rows.append([case,closed.is_set(),speaker.is_set(),sent,journal])
        finally:
            release.set()
            v.exit()
            pump(app,lambda:not v.worker)
            h.close()
    return rows


def compare(app,assets,stand):
    from addresses import pinned_ui
    before = pinned_ui(stand,BASE,"listening")
    after = trial(app,assets)
    for old,new in zip(before,after,strict=True):
        check(old[:3]==new[:3],"receipt change")
        if old[0] in ("speak","address","listen","prepare"):
            check(old[3:5]==[True,1] and new[3:5]==[False,0],"rearm")
        elif old[0].startswith("button"):
            check(old[5] and not new[5],"reply lost")
        else:
            check(old==new,"unrelated change")
    return dict(base=BASE,before=before,after=after)
