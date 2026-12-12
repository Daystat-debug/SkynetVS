"""Cross-channel Desktop trials. The Qt thread owns the timer and profile. No audio devices."""
from threading import Event
import time

from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token


def trial(app,assets,case="answer"):
    now = [1767250800]
    port = Windows(assets,Understanding(),dict(DEFAULTS,spoken=True))
    h = Host("desk-mix-"+token(),True,platform=port,clock=lambda:now[0])
    c = Console(h)
    view = Desktop(c,True)
    view.poller.stop()
    entered,release,done = Event(),Event(),Event()
    log = []
    def sink(text,options,cancel):
        log.append(text)
        if not entered.is_set():
            entered.set()
            release.wait(5)
            done.set()
        elif not done.is_set():
            log.append("overlap")
        return not cancel.is_set()
    def drain():
        end = time.monotonic()+4
        for _ in range(500):
            app.processEvents()
            view.poll()
            if not view.worker and not view.announcements or time.monotonic()>end:
                break
            time.sleep(.01)
        check(not view.worker and not view.announcements and not c.voice.output,"drain "+case)
    def send(text):
        view.text.setText(text)
        view.submit()
    view.speech.speak = sink
    view.confirm = lambda text:False
    try:
        for body in ("чай","кофе"):
            q = c.invoke("text","напомни через три секунды "+body)
            check(q.get("code")=="action" and c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","alarm")
        if case=="listen":
            view.options["spoken"] = False
        send("поставь таймер на пять")
        check(h.pending and h.pending[2]=="ask_unit","question")
        if case=="listen":
            view.options["spoken"] = True
            def listen(cancel):
                sink("capture",{},cancel)
                return "секунд"
            view.audio("listen",listen)
            stale = c.voice.window.id
        check(entered.wait(2),"audio never entered")
        now[0] += 4
        view.poll()
        check(len(view.announcements)==2 and len(log)==1 and not done.is_set(),"priority")
        if case=="expire":
            now[0] = h.pending[1]
        elif case=="reset":
            view.dismiss_question()
        elif case=="late":
            now[0] = h.pending[1]
            send("поставь таймер на десять минут")
        else:
            send("минут")
            if case=="listen":
                check(c.invoke("final",stale,"секунд")["status"]=="IGNORED","stale capture")
            if case=="stop":
                view.stop_audio()
            if case=="ack":
                view.ack()
            if case=="context":
                c.invoke("context","work")
            if case=="new":
                send("статус таймера")
            if case=="mute":
                view.options["spoken"] = False
            if case=="delay":
                now[0] += 15
        stopped = view.stop_event.is_set()
        check(len(log)==1 and not done.is_set(),"worker race")
        release.set()
        drain()
        if case=="expire":
            send("поставь таймер на десять минут")
            drain()
        inbox = [body for _,body in h.world.alerts()]
        seconds = h.read("TIMER_STATUS")["value"]
        view.ack()
        view.poll()
        check(not h.world.alerts() and not view.worker and not h.pending,"not settled")
        return dict(case=case,seconds=seconds,stopped=stopped,spoken=log,inbox=inbox,
                    shown=view.log.toPlainText().count("Уведомление    "))
    finally:
        release.set()
        view.exit()
        app.processEvents()
        h.close()


def authority(assets):
    """Neither an old voice review nor a typed yes can replace a timer."""
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-bind-"+token(),True,platform=port,clock=lambda:1767250800)
    c = Console(h)
    view = Desktop(c,True)
    view.poller.stop()
    try:
        view.options["spoken"] = False
        view.send("поставь таймер на пять",typed=True)
        question = h.pending
        window = c.invoke("listen")
        proposal = c.invoke("final",window["id"],"секунд")
        check(question==h.pending and proposal["review"],"review question")
        view.send("минут",typed=True)
        stale = c.invoke("review",proposal["review"])
        before = h.world.reader.read()
        replace = c.invoke("text","поставь таймер на десять минут")
        check(replace.get("code")=="replace","replacement")
        view.send("да",typed=True)
        late = c.invoke("approve",replace["nonce"])
        after = h.world.reader.read()
        check(before==after and after.generation==1 and h.read("TIMER_STATUS")["value"]==300 and
              stale["status"]==late["status"]=="DENIED","retained authority")
        return [stale["code"],replace["code"],late["code"],after.generation,after.deadline-h.ready()]
    finally:
        view.exit()
        h.close()


def trials(app,assets,directory):
    from addresses import pinned_ui
    base = "0f88ca8a55c6b8ebdf976f2a37e98e6e28ae240b"
    before = pinned_ui(directory,base,"overlap")
    cases = "answer listen new reset expire late stop ack context mute delay".split()
    rows = [trial(app,assets,case) for case in cases]
    check(before["seconds"]==0 and before["spoken"]==["В каких единицах?"] and
          rows[0]["seconds"]==300 and rows[0]["spoken"][2:]==["чай","кофе"],"comparison")
    return dict(base=base,previous=before,current=rows,authority=authority(assets))
