"""Single executable entry. All product requests are bound to Windows."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support()

if not getattr(sys,"frozen",False):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from skynet import profile as _profile
from skynet.profile import ProfileBusyError,home,check,token

STAND_LAB = Path("D:/SkynetVS-Lab")


def _allowed_lab_roots():
    return (_profile.LAB,STAND_LAB) if _profile.LAB.is_relative_to(STAND_LAB) else (_profile.LAB,)
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.language import Understanding
from skynet.host import Host
from skynet.interface import Console


def standby_probe(window,lab):
    """Feed continuous PCM to the release decoder, never open a device or approve a proposal."""
    import threading
    from skynet.voice import pcm
    from skynet.winvoice import edge_text,ssml
    c = window.client
    trials = []
    for order,want in (((6,8,1),"review"),((4,6,0),"WAKE"),((6,3),"IGNORED"),
                       ((6,4),"IGNORED"),((8,9),"review")):
        ticket = c.voice.arm()
        frames = bytes(13*32000)
        for i in order:
            frames += pcm((lab/"dialogue"/f"{i}.wav").read_bytes())+bytes(32000)
        consumed = []
        def stream():
            for n in range(0,len(frames),1600):
                data = frames[n:n+1600]
                consumed.append(len(data)//2)
                yield data
        start = time.monotonic()
        result = window.speech.addressed(stream(),threading.Event())
        observed = c.voice.endpoint(ticket,result) or {}
        state = "review" if "review" in observed else observed.get("status","IGNORED")
        check(state==want and not c.voice.endpoint(ticket,result),"standby routing")
        check(not window.host.pending and not window.host.world.reader.read().active(window.host.ready()),
              "observation only")
        trials.append(dict(order=list(order),samples=sum(consumed),state=state,
                           text=result.text if result else "",span_ms=round(result.duration*1000) if result else 0,
                           elapsed_ms=round((time.monotonic()-start)*1000)))
        c.invoke("cancel")
    check(all(t["samples"]>13*16000 for t in trials),"long idle")
    check(not trials[3]["text"] and "таймер" in trials[0]["text"] and
          "напомни" in trials[4]["text"],"recognition")
    # During playback even a recognized command is ineligible. Only a stop may return.
    frames = b"".join(pcm((lab/"dialogue"/f"{i}.wav").read_bytes())+bytes(32000) for i in (7,3,2))
    stop = window.speech.addressed((frames[i:i+1600] for i in range(0,len(frames),1600)),
                                   threading.Event(),stop_only=True)
    check(stop and stop.text=="скайнет замолчи","stop only")
    phrase = "Скайнет на связи."
    check(ssml(phrase).count("<phoneme")==1 and "&lt;" in ssml("<на связи>") and
          edge_text(phrase)=="Скайнет на свя́зи." and edge_text("на связисте")=="на связисте","pronunciation")
    return dict(trials=trials,stop=stop.text,phrase={v:len(pcm(window.speech.render(phrase,v)))//2
                                     for v in ("irina","pavel")})


def turn_probe(window,lab):
    """Late speech in the finite channel, same frames with each time policy."""
    from skynet.sound import CaptureLimit
    from skynet.voice import pcm
    c = window.client
    trials = []
    data = bytes(3700*32)+pcm((lab/"audio/0.wav").read_bytes())+bytes(32000)
    for extend in (False,True):
        budget = CaptureLimit(5,extend)
        def frames():
            for n in range(0,len(data),1600):
                block = budget.take(data[n:n+1600],n/32000)
                if not block:
                    break
                yield block
        key = c.invoke("listen")["id"]
        text = window.speech.utterance(frames())
        offer = c.invoke("final",key,text)
        check(("review" in offer)==extend and not c.host.pending and
              text==("поставь таймер на пять минут" if extend else ""),"finite channel")
        trials.append([extend,budget.seconds,text,"review" in offer])
        window.cancel()
        check(not window.host.world.reader.read().active(window.host.ready()),"no timer")
    return trials


def example_probe(app,assets):
    """Two synthesized endpoints, isolated one-shot sample and local approvals. No device input."""
    from hashlib import sha256
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    from skynet.voice import Endpoint,pcm
    name = "desk-example-"+token()
    def open_host(create=False):
        return Host(name,create,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    h = open_host(True)
    c = Console(h)
    view = Desktop(c,True)
    wavs,decisions,texts = [],[],[]
    try:
        view.poller.stop()
        view.speech.load("small")
        def frames(phrase):
            data = view.speech.render(phrase,"irina",100)
            wavs.append(sha256(data).hexdigest())
            return pcm(data)+bytes(48000)
        start = frames("Скайнет режим обучения")
        sample = frames("Доброе утро")
        def hear(opts,cancel):
            check(not opts["network"] and not opts["finish_phrase"],"isolated input")
            text = view.speech.utterance((sample[i:i+1600] for i in range(0,len(sample),1600)),cancel)
            texts.append(text)
            return text
        view.speech.hear = hear
        key = c.voice.arm()
        text = view.speech.utterance((start[i:i+1600] for i in range(0,len(start),1600)),choices=True)
        texts.append(text)
        offer = c.voice.endpoint(key,Endpoint(text,time.monotonic(),len(start)/32000))
        q = c.invoke("review",offer["review"])
        check(q["preview"]["skill"]=="START_LEARNING" and not q["preview"]["evidence"],"teaching request")
        expected = ["START_LEARNING","один голосовой ввод","«доброе утро» → Приветствие"]
        def confirm(prompt):
            if len(decisions)>=len(expected) or expected[len(decisions)] not in prompt:
                return False
            decisions.append(expected[len(decisions)])
            return True
        view.confirm = confirm
        check(view.handle(q,voice=True)["status"]=="SUCCEEDED","entry")
        end = time.monotonic()+10
        while view.worker and time.monotonic()<end:
            app.processEvents()
            time.sleep(.01)
        check(not view.worker and decisions==expected and view.stack.currentIndex()==2 and
              not h.pending and not h.personal(texts[1]).ids,"inactive example")
        [item] = h.memory.examples.rows(h.context)
        check(item.text==texts[1] and item.label=="GREET","queue row")
        check(c.invoke("text",item.text)["status"]=="DENIED","automatic activation")
    finally:
        view.exit()
        app.processEvents()
        h.close()
    h = open_host()
    try:
        c = Console(h)
        check(h.memory.examples.rows(h.context)==[item],"reopen")
        q = c.invoke("use_example",item)
        check(q["code"]=="use_example" and not h.personal(item.text).ids,"separate review")
        learned = c.invoke("approve",q["nonce"])
        replay = c.invoke("approve",q["nonce"])["status"]
        key = c.invoke("listen")["id"]
        proposal = c.invoke("final",key,item.text)
        answer = c.invoke("review",proposal["review"])
        check(learned["status"]=="LEARNED" and answer["status"]=="ANSWER" and answer["skill"]=="GREET"
              and answer["evidence"]==(item.uid,) and not h.memory.examples.rows(h.context),"greeting")
        c.invoke("erase",item.uid)
        after = c.invoke("text",item.text)["status"]
        journal = [list(r) for r in h.profile.db.execute("SELECT skill,state FROM external")]
        check(replay==after=="DENIED" and journal==[["START_LEARNING","SUCCEEDED"]],"voice example")
        return dict(text=texts,wav=wavs,decisions=decisions,queue="inactive",reopened=True,
                    model=False,replay=replay,active=answer["skill"],after=after,journal=journal)
    finally:
        h.close()


def lesson_probe(app,window):
    """Two synthesized phrases via the sample worker. Only local timer and greeting outcomes."""
    from skynet.voice import pcm
    c = window.client
    window.select(2)
    rows = []
    for phrase,value in (("доброе утро","GREET"),("пора заваривать чай","180")):
        check(c.invoke("text",phrase)["status"]=="DENIED","novel phrase")
        data = pcm(window.speech.render(phrase,"irina"))
        window.audio("sample",lambda cancel:window.speech.transcribe(data))
        end = time.monotonic()+10
        while window.worker and time.monotonic()<end:
            app.processEvents()
            time.sleep(.015)
        sample = window.phrase.text()
        check(sample==phrase and not window.worker and not window.meaning.currentData() and
              not c.host.personal(phrase).ids and not c.host.pending,"owner label needed")
        q = c.invoke("teach","phrase",sample,value)
        check(q["code"]=="learn" and not c.host.personal(phrase).ids,"learn review")
        learned = c.invoke("approve",q["nonce"])
        check(learned["status"]=="LEARNED","learning")
        window.phrase.clear()
        transcript = window.speech.transcribe(data)
        w = c.invoke("listen")
        offer = c.invoke("final",w["id"],transcript)
        check("review" in offer and not c.host.pending,"transcript only")
        reply = c.invoke("review",offer["review"])
        seconds = 0
        if value=="GREET":
            check(reply["status"]=="ANSWER" and reply["skill"]=="GREET"
                  and reply["evidence"]==(learned["id"],),"greeting")
        else:
            check(reply["code"]=="action" and reply["preview"]["skill"]=="SET_TIMER" and
                  reply["preview"]["evidence"]==(learned["id"],) and
                  not c.host.read("TIMER_STATUS")["value"],"timer consent")
            result = c.invoke("approve",reply["nonce"])
            seconds = c.host.read("TIMER_STATUS")["value"]
            check(result["status"]=="SUCCEEDED" and 179<=seconds<=180,"timer readback")
            check(c.invoke("text","отмени таймер")["status"]=="SUCCEEDED","timer cleanup")
        c.invoke("erase",learned["id"])
        after = c.invoke("text",phrase)
        check(after["status"]=="DENIED","revoked")
        rows.append([phrase,sample,value,learned["status"],transcript,reply["status"],seconds,after["status"]])
    window.select(0)
    return rows


def personal_probe(window):
    """WAV, a reviewed lesson, separate permission and a real page change in the lab UI."""
    from skynet.voice import pcm
    from skynet.responses import preview
    c = window.client
    phrase = "пора учиться"
    window.select(0)
    window.text.setText(phrase)
    window.submit()
    check(window.correction and window.correction[0]==phrase and not window.host.pending,"correction")
    window.learn_input.click()
    check(window.stack.currentIndex()==2 and window.phrase.text()==phrase and
          not window.meaning.currentData() and not window.host.personal(phrase).ids,"unlabelled phrase")
    lesson = c.invoke("teach","phrase",phrase,"START_LEARNING")
    check(lesson["code"]=="learn" and phrase in preview(lesson),"lesson review")
    learned = c.invoke("approve",lesson["nonce"])
    check(learned["status"]=="LEARNED","lesson")
    window.phrase.clear()
    window.select(0)
    data = pcm(window.speech.render(phrase,"irina"))+bytes(32000)
    raw = window.speech.utterance(data[n:n+1600] for n in range(0,len(data),1600))
    check(raw==phrase,"lesson audio")
    key = c.invoke("listen")["id"]
    proposal = c.invoke("final",key,raw)
    check("review" in proposal and not c.host.pending,"transcript")
    q = c.invoke("review",proposal["review"])
    check(q.get("code")=="windows" and q["preview"]["skill"]=="START_LEARNING" and
          q["preview"]["evidence"]==(learned["id"],) and learned["id"] in preview(q) and
          phrase in preview(q) and window.stack.currentIndex()==0,"separate consent")
    result = c.invoke("approve",q["nonce"])
    page = window.stack.currentIndex()
    check(result["status"]=="SUCCEEDED" and page==2,"page verification")
    duplicate = c.invoke("approve",q["nonce"])["status"]
    c.invoke("erase",learned["id"])
    window.select(0)
    after = c.invoke("text",phrase)["status"]
    rows = [list(r) for r in window.host.profile.db.execute("SELECT skill,state FROM external")]
    check(duplicate==after=="DENIED" and rows==[["START_LEARNING","SUCCEEDED"]],"one journal entry")
    return dict(transcript=raw,lesson=learned["status"],permission=q["code"],page=page,
                journal=rows,duplicate=duplicate,after_erase=after)


def health_probe(app,assets):
    """Stop before a timer write. Only a disposable profile and in-memory synthesis."""
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    from skynet.responses import spoken_reply
    from skynet.sound import waveform
    name = "desk-timer-"+token()
    def fault(point):
        if point=="before_call":
            raise OSError("test interruption")
    rows = []
    for create in (True,False):
        h = Host(name,create,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
        try:
            c = Console(h)
            view = Desktop(c,True)
            try:
                if create:
                    h.timer.step = fault
                    check(c.invoke("text","поставь таймер на пять минут")["status"]=="UNKNOWN","interrupt")
                before = tuple(h.timer.journal.unresolved())
                view.select(4)
                view.review()
                uid = c.invoke("listen")["id"]
                offer = c.invoke("final",uid,"состояние системы")
                answer = c.invoke("review",offer["review"])
                text = spoken_reply(answer,answer["message"])
                services = answer["services"]
                phase = services["Журнал таймера"]
                check(phase==("restart" if create else "unknown") and
                      ("Перезапустите" if create else "недоступно") in text and
                      text==view.health_note.text() and len(text)<=400 and
                      json.loads(view.info.toPlainText())["Службы"]["Журнал таймера"]==phase and
                      h.profile.scope not in text and before[0] not in text and
                      services["Громкость"].startswith("прочитана") and
                      services["Вывод звука"].endswith("— 3"),"service report")
                audio = waveform(view.speech.render(text,"irina"))
                blocked = c.invoke("text","поставь таймер на пять минут")
                check(blocked["code"]=="disabled_or_unresolved" and tuple(h.timer.journal.unresolved())==before
                      and not h.world.reader.read().generation and not h.platform.uncertain() and
                      not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"guard")
                rows.append(dict(phase=phase,spoken=text,wave=audio,blocked=blocked["code"],
                                 volume=services["Громкость"],outputs=services["Вывод звука"],generation=0))
            finally:
                view.exit()
                app.processEvents()
        finally:
            h.close()
    return rows


def revision_probe(app,assets):
    """Edit a valid but unintended transcript and a bound answer on a disposable profile."""
    from hashlib import sha256
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog,QLabel,QLineEdit,QMessageBox,QPushButton
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    from skynet.voice import pcm
    start = 1767250800
    name = "desk-revise-"+token()
    def open_host(new=False):
        return Host(name,new,clock=lambda:start,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    h = open_host(True)
    c = Console(h)
    view = Desktop(c,True)
    observations = []
    def modal(action):
        box = app.activeModalWidget()
        if not isinstance(box,QDialog) or box.parent() is not view:
            return
        try:
            action(box)
        except Exception:
            observations.append("unexpected")
            box.reject()
    def edit(box):
        observations.append(box.informativeText())
        next(b for b in box.buttons() if b.text()=="Исправить").click()
    def decline(box):
        observations.append(box.text())
        box.button(QMessageBox.No).click()
    def answer(box):
        field = box.findChild(QLineEdit)
        label = box.findChild(QLabel,"active")
        buttons = {b.text():b for b in box.findChildren(QPushButton)}
        observations.append([field.text(),label.text(),buttons["Отмена"].isDefault()])
        field.setText("открой блокнот")
        observations.append(buttons["Принять ответ"].isEnabled())
        field.setText("минут")
        observations.append(label.text())
        buttons["Принять ответ"].click()
    try:
        view.poller.stop()
        view.show()
        view.speech.load("small")
        for text in ("врачей","купить чай"):
            q = c.invoke("text","напомни через час "+text)
            check(c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","edit fixture")
        before = h.world.snapshot()
        wav = view.speech.render("Отмени напоминание про чай","irina",100)
        frames = pcm(wav)+bytes(64000)
        heard = view.speech.utterance((frames[i:i+1600] for i in range(0,len(frames),1600)),choices=True)
        # Keep the collision test useful even if a future decoder fixes this pronunciation.
        sample = "отмени напоминание врачей"
        injected = heard!=sample
        raw = sample if injected else heard
        offer = c.invoke("final",c.invoke("listen")["id"],raw)
        QTimer.singleShot(0,lambda:modal(edit))
        view.accept_transcript(offer)
        check(view.text.text()==raw and not h.pending and not c.voice.preview and
              c.invoke("review",offer["review"])["status"]=="DENIED","old text consumed")
        view.text.setText("отмени напоминание про чай")
        QTimer.singleShot(0,lambda:modal(decline))
        view.submit()
        check(before==h.world.snapshot() and not h.pending,"unapproved edit")
        view.send("поставь таймер на пять",typed=True)
        view.text.setText("личный черновик")
        offer = c.invoke("final",c.invoke("listen")["id"],"секунд")
        QTimer.singleShot(0,lambda:modal(answer))
        view.accept_transcript(offer)
        check(view.text.text()=="личный черновик" and observations==[
            "Отмена напоминания · полный текст «врачей»","Отменить напоминание?\n01.01.2026 11:00:00\nкупить чай",
            ["секунд","Установка таймера · 5 с",True],False,"Установка таймера · 300 с"],"edit dialogs")
        late = c.invoke("review_answer",offer["review"],"часов")
        check(late["status"]=="DENIED" and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"reuse")
    finally:
        view.exit()
        app.processEvents()
        h.close()
    h = open_host()
    try:
        timer = h.world.reader.read()
        check(h.world.snapshot()==before and timer.generation==1 and timer.deadline==start+300,"reopened profile")
        return dict(wav=sha256(wav).hexdigest(),heard=getattr(heard,"first",heard),injected=injected,
                    dialogs=observations,seconds=timer.deadline-start,
                    reminders=len(h.read("LIST_REMINDERS")["value"]),late=late["code"])
    finally:
        h.close()


def agenda_probe(app,assets):
    """Two endpoint decisions and one local Qt approval. No physical input or playback."""
    from hashlib import sha256
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    from skynet.responses import spoken_reply
    from skynet.sound import waveform
    from skynet.voice import pcm
    start = 1767250800
    now = [start]
    name = "desk-pick-"+token()
    def open_host(new=False):
        return Host(name,new,clock=lambda:now[0],platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    h = open_host(True)
    c = Console(h)
    view = Desktop(c,True)
    heard = []
    def listen(phrase):
        wav = view.speech.render(phrase,"irina",100)
        frames = pcm(wav)+bytes(48000)
        raw = view.speech.utterance((frames[i:i+1600] for i in range(0,len(frames),1600)))
        check(raw==phrase.lower(),"unexpected reminder transcript")
        uid = c.invoke("listen")["id"]
        proposal = c.invoke("final",uid,raw)
        heard.append([raw,sha256(wav).hexdigest()])
        return c.invoke("review",proposal["review"])
    try:
        view.poller.stop()
        view.show()
        view.speech.load("small")
        for when in ("завтра в девять утра","через час"):
            q = c.invoke("text","напомни "+when+" купить хлеб")
            check(c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","agenda fixture")
        original = h.world.snapshot()
        r = listen("Отмени напоминание про хлеб")
        check(r["status"]=="DENIED" and r["followup"]["code"]=="ask_reminder","ambiguous")
        view.handle(r)
        prompt = spoken_reply(r,r["message"])
        ticket = c.voice.speaking()
        stats = waveform(view.speech.render(prompt,"irina",100))
        c.voice.finished(ticket)
        now[0] += 1+stats["frames"]//stats["rate"]
        choice = listen("Номер два")
        check(choice.get("code")=="action" and choice["nonce"]!=r["followup"]["nonce"] and
              choice["preview"]["skill"]=="CANCEL_REMINDER" and
              choice["preview"]["target"]["deadline"]==start+82800 and h.world.snapshot()==original,
              "no authority from answer")
        dialogs = []
        def consent():
            box = app.activeModalWidget()
            if isinstance(box,QMessageBox) and box.parent() is view:
                valid = (box.defaultButton() is box.button(QMessageBox.No) and
                         box.text()=="Отменить напоминание?\n02.01.2026 09:00:00\nкупить хлеб")
                dialogs.append(valid)
                box.button(QMessageBox.Yes if valid else QMessageBox.No).click()
        QTimer.singleShot(0,consent)
        result = view.handle(choice)
        check(dialogs==[True] and result["status"]=="SUCCEEDED","local approval")
        late = c.invoke("approve",choice["nonce"])
        check(late["status"]=="DENIED","duplicate")
    finally:
        view.exit()
        app.processEvents()
        h.close()
    h = open_host()
    try:
        [row] = h.read("LIST_REMINDERS")["value"]
        check(row["deadline"]==start+3600 and row["body"]=="купить хлеб" and
              h.world.snapshot()[0]==3,"wrong reminder")
        return dict(heard=heard,prompt=prompt,pcm=stats,dialogs=dialogs,late=late["code"],left=row["deadline"]-start)
    finally:
        h.close()


def inbox_probe(app,assets):
    """Qt buttons, real local grants and a cold reopen, with a synthetic clock."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    now = [1767250800]
    name = "desk-mail-"+token()
    def open_host(new=False):
        return Host(name,new,clock=lambda:now[0],platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    h = open_host(True)
    c = Console(h)
    view = Desktop(c,True)
    dialogs = []
    try:
        view.poller.stop()
        view.show()
        for when in ("три секунды","пять секунд","семь секунд"):
            q = c.invoke("text","напомни через "+when+" чай")
            check(c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","inbox setup")
        view.send("поставь таймер на пять",typed=True)
        question = h.pending
        now[0] += 6
        view.poll()
        view.buttons[5].click()
        app.processEvents()
        box = view.inbox
        check(box.items.isVisible() and box.items.count()==3,"mail tab")
        box.items.setCurrentRow(1)
        chosen = box.current()
        box.query.setText("нет совпадений")
        check(not box.remove.isEnabled() and not box.read.isEnabled(),"hidden selection")
        box.query.clear()
        box.items.setCurrentRow(1)
        box.read.click()
        states = [r.status for r in box.rows]
        check(states==["due","read","waiting"] and box.rows[1].uid==chosen.uid and
              h.pending[:4]==question[:4] and h.pending[5]==question[5],"receipt identity")
        view.send("минут",typed=True)
        seconds = h.read("TIMER_STATUS")["value"]
        check(seconds==300,"reply after receipt")
        view.buttons[5].click()
        def choose(accept):
            dialog = app.activeModalWidget()
            if isinstance(dialog,QMessageBox) and dialog.parent() is view:
                good = dialog.defaultButton() is dialog.button(QMessageBox.No) and dialog.text().endswith(
                    time.strftime("%d.%m.%Y %H:%M:%S",time.localtime(chosen.deadline))+"\nчай")
                dialogs.append([good,accept])
                dialog.button(QMessageBox.Yes if good and accept else QMessageBox.No).click()
        for accept in (False,True):
            box.items.setCurrentRow(2)
            check(box.current().uid==chosen.uid and box.remove.isEnabled(),"selected receipt")
            QTimer.singleShot(0,lambda:choose(accept))
            box.remove.click()
            check(len(h.world.notices())==3-int(accept),"owner decision")
        check(dialogs==[[True,False],[True,True]],"selection confirmation")
    finally:
        view.exit()
        app.processEvents()
        h.close()
    h = open_host()
    try:
        remaining = [[r.deadline-1767250800,r.status] for r in h.world.notices()]
        check(remaining==[[3,"due"],[7,"waiting"]] and h.read("TIMER_STATUS")["value"]==300,"reopen")
        return dict(states=states,seconds=seconds,dialogs=dialogs,remaining=remaining)
    finally:
        h.close()


def queue_probe(app,assets):
    """Interrupt a synthetic cancellation before dispatch and test the actual review dialog."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication,QCheckBox,QDialogButtonBox,QPlainTextEdit
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    name = "desk-queue-"+token()
    def open_host(new=False):
        return Host(name,new,platform=Windows(assets,Understanding(),DEFAULTS.copy()))
    h = open_host(True)
    try:
        c = Console(h)
        q = c.invoke("text","напомни через час проверить почту")
        check(c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","fixture")
        before = h.world.snapshot()
        def fault(point):
            if point=="armed":
                raise OSError("test interruption")
        h.world.step = fault
        q = c.invoke("text","отмени напоминание","","cancel-mail")
        view = Desktop(c,True)
        try:
            check(c.invoke("approve",q["nonce"])["status"]=="UNKNOWN" and h.closed,"interruption")
            view.select(4)
            view.review()
            check("Перезапустите" in view.queue_note.text() and not view.info.toPlainText(),"closed profile")
        finally:
            view.exit()
    finally:
        h.close()
    h = open_host()
    cases = []
    try:
        check(h.recovery[1]=="UNKNOWN" and h.blocked("CREATE_REMINDER"),"hold")
        view = Desktop(Console(h),True)
        try:
            view.show()
            app.processEvents()
            view.select(4)
            check("UNKNOWN" in view.info.toPlainText(),"diagnosis")
            for approve in (False,True):
                def decide():
                    dialog = QApplication.activeModalWidget()
                    box = dialog.findChild(QDialogButtonBox)
                    yes = box.button(QDialogButtonBox.Ok)
                    no = box.button(QDialogButtonBox.Cancel)
                    body = dialog.findChild(QPlainTextEdit).toPlainText()
                    cases.append([yes.isEnabled(),no.isDefault(),"проверить почту" in body,approve])
                    if approve:
                        dialog.findChild(QCheckBox).click()
                        yes.click()
                    else:
                        no.click()
                QTimer.singleShot(0,decide)
                view.review()
                check(bool(h.world.pending())!=approve and h.world.snapshot()==before,"owner decision")
            check("REVIEWED_UNCHANGED" in view.info.toPlainText() and
                  "Спор по напоминанию закрыт" in view.queue_note.text(),"receipt")
        finally:
            view.exit()
            app.processEvents()
    finally:
        h.close()
    h = open_host()
    try:
        c = Console(h)
        replay = c.invoke("text","отмени напоминание","","cancel-mail")
        check(replay["code"]=="consumed" and not h.pending and h.world.snapshot()==before,"duplicate")
        q = c.invoke("text","напомни через час чай")
        check(q["code"]=="action" and c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","fresh action")
        items = [r["body"] for r in h.read("LIST_REMINDERS")["value"]]
        check(items==["проверить почту","чай"] and not h.profile.db.execute(
              "SELECT 1 FROM external").fetchone(),"queue after reopening")
        return dict(dialog=cases,restart_notice=True,operation="CANCEL_REMINDER",transition=["UNKNOWN","REVIEWED_UNCHANGED"],
                    replay=replay["code"],items=items,external=0)
    finally:
        h.close()


def migration_probe(window,lab):
    """Use only a fresh synthetic 0.8.9 copy. Never examine a real profile."""
    import tempfile
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication,QCheckBox,QDialogButtonBox,QPlainTextEdit
    from skynet import transfer
    from skynet.desk import settings
    from skynet.native import Windows
    cases = []
    with tempfile.TemporaryDirectory(dir=lab,prefix="copy-") as scratch:
        assets = Assets(window.port.assets.root,stand=Path(scratch))
        folder = Path(scratch)/"imports"/"fixture"
        (folder/"data").mkdir(parents=True)
        now = int(time.time())
        transfer.write(folder/"desktop-voice.json",dict(voice="pavel",speed=109,volume=17))
        transfer.write(folder/"recording.json",dict(video=1,audio=96000,microphone=True,system=True,folder="ignored"))
        transfer.write(folder/"data/reminders.json",dict(version=1,reminders=[
            dict(id=token(),text="открой блокнот",created_at_epoch=now-20,due_at_epoch=now+3600.25),
            dict(id=token(),text="позвонить",created_at_epoch=now-19,due_at_epoch=now+600),
            dict(id=token(),text="вчера",created_at_epoch=now-30,due_at_epoch=now-1)]))
        import sqlite3
        from contextlib import closing
        from skynet.chat import Chat
        source = folder/transfer.HISTORY
        source.parent.mkdir()
        with closing(sqlite3.connect(source)) as copy:
            window.chat.db.backup(copy)
        plan = transfer.preview(assets,"fixture")
        check(len(plan.archive)==1 and [r[3] for r in plan.archive[0][2]]==["missing","proved"],"chat input")
        before = window.host.stamp()
        for accept in (False,True):
            def decide():
                dlg = QApplication.activeModalWidget()
                box = dlg.findChild(QDialogButtonBox)
                ok = box.button(QDialogButtonBox.Ok)
                reject = box.button(QDialogButtonBox.Cancel)
                note = dlg.findChild(QPlainTextEdit).toPlainText()
                cases.append([ok.isEnabled(),reject.isDefault(),all(t in note for t in
                              ("открой блокнот","позвонить","срок прошёл","вчера","Архив чата  ·  диалогов 1, сообщений 2",plan.name)),accept])
                if accept:
                    dlg.findChild(QCheckBox).click()
                    ok.click()
                else:
                    reject.click()
            QTimer.singleShot(0,decide)
            name = transfer.review(assets,"fixture",window)
            check(name==(plan.name if accept else None) and home(plan.name).exists()==accept,"approval")
        check(cases==[[False,True,True,False],[False,True,True,True]] and before==window.host.stamp(),
              "migration dialog")
        h = Host(name,platform=Windows(assets,Understanding(),{}))
        try:
            options = settings(h.profile.path/"settings.json")
            check(options["voice"]=="pavel" and options["speed"]==109 and options["gain"]==17
                  and options["bitrate"]==96000 and options["quality"]==1 and not any(options[k] for k in
                  ("spoken","network","system","recycle","capture","record_mic","loopback")),"settings")
            transfer.verify(h,plan,options)
            rows = Console(h).invoke("text","список напоминаний")["value"]
            check([(r["body"],r["deadline"]-now) for r in rows]==
                  [("позвонить",600),("открой блокнот",3601)],"queue")
            check(h.draft_import_reminder(now+600,"запрет")["status"]=="DENIED","published profile")
            for attempt in range(2):
                chat = Chat(window,h.profile.path,window.chat.runtime)
                try:
                    check(chat.dialogs.count()==2 and not chat.archived() and chat.send.isEnabled(),"fresh chat")
                    chat.dialogs.setCurrentIndex(0)
                    chat.input.setPlainText("открой блокнот")
                    chat.submit()
                    proof = chat.pages[3].toPlainText()
                    check(chat.archived() and not chat.send.isEnabled() and not chat.input.isEnabled() and
                          chat.active is None and chat.pending is None and chat.messages.count()==2 and
                          "из первого текста" in chat.messages.currentItem().text() and
                          proof==plan.archive[0][2][1][-1] and "claims" in proof and
                          not chat.db.execute("SELECT 1 FROM turns").fetchone(),"archive")
                    chat.dialogs.setCurrentIndex(1)
                    check(chat.send.isEnabled() and not chat.input.toPlainText() and not chat.messages.count()
                          and not chat.pending and "claims" not in chat.pages[3].toPlainText(),"separate")
                finally:
                    chat.close()
                    chat.db.close()
        finally:
            h.close()
        check(transfer.preview(assets,"fixture")==plan,"source changed")
    return dict(dialog=cases,archive=["missing","proved",2,0],created=2,excluded=1,seconds=[600,3601],voice="pavel",external=0,
                active_unchanged=True,source_unchanged=True)


def correction_probe(window):
    """Check the real correction dialog, including cancellation and a fresh, denied submission."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from skynet.voice import pcm,Readings
    c = window.client
    check(not window.options["network"] and not window.worker,"offline")
    window.speech.load("small")
    phrase = "покажи мой внешний ай пи адрес"
    data = pcm(window.speech.render(phrase,"irina"))+bytes(64000)
    heard = window.speech.utterance((data[n:n+1600] for n in range(0,len(data),1600)),choices=True)
    check(isinstance(heard,Readings) and phrase in heard.alternatives,"spoken alternative")
    window.select(0)
    choices = []
    for initial,choice in (("моя строка","Отмена"),("","Отмена"),("","Исходный текст"),("","Другой вариант")):
        window.text.setText(initial)
        key = c.invoke("listen")["id"]
        proposal = c.invoke("final",key,heard)
        check(proposal["status"]=="CORRECTION" and "review" not in proposal and
              proposal["suggestion"]==phrase and not c.voice.preview,"edit only")
        def select():
            dlg = QApplication.activeModalWidget()
            enabled = {button.text():button for button in dlg.buttons() if button.isEnabled()}
            choices.append([choice,"Другой вариант" in enabled,"Исходный текст" in enabled,
                            dlg.defaultButton().text()])
            if choice in enabled:
                enabled[choice].click()
            else:
                dlg.reject()
        QTimer.singleShot(0,select)
        window.correct_transcript(proposal)
        expected = {"Отмена":initial,"Другой вариант":phrase,"Исходный текст":heard.first}
        check(window.text.text()==expected[choice] and not c.host.pending and not c.voice.edit and
              not c.voice.take_correction(proposal["edit"]),"one copy")
    check(all(r[1:]==[i!=0,i!=0,"Отмена"] for i,r in enumerate(choices)),"correction choices")
    # New text still needs the ordinary network policy. Never switch it on.
    submitted = c.invoke("text",window.text.text())
    window.text.clear()
    check(submitted["code"]=="network_disabled" and not c.host.pending and
          not c.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"network bypass")
    return dict(first=heard.first,other=phrase,choices=choices,submitted=submitted["code"],external=0)


def address_probe(window):
    """No requests online. Read the local Windows interfaces twice, never export the values."""
    from skynet.responses import spoken_reply
    c = window.client
    check(not window.options["network"],"offline")
    denied = c.invoke("text","мой внешний ip")
    check(denied.get("code")=="network_disabled","external IP denied")
    try:
        window.options["network"] = True
        key = c.invoke("listen")["id"]
        offer = c.invoke("final",key,"какой у меня внешний ай пи")
        request = c.invoke("review",offer["review"])
        check(request.get("code")=="windows" and "api.ipify.org" in request["preview"]["target"] and
              c.host.pending[3][4].state=="public","public site preview")
        c.invoke("cancel")
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication,QMessageBox
        dialogs = []
        for text,site in [("покажи погоду в минске","wttr.in"),("мой внешний ip","api.ipify.org")]:
            def decline():
                box = QApplication.activeModalWidget()
                no = box.button(QMessageBox.No)
                dialogs.append([site,site in box.text(),no==box.defaultButton()])
                no.click()
            q = c.invoke("text",text)
            check(q.get("code")=="windows" and site in q["preview"]["target"],"online review")
            QTimer.singleShot(0,decline)
            window.handle(q)
            check(c.invoke("approve",q["nonce"])["status"]=="DENIED" and not window.port.background and
                  window.stop_request.isHidden(),"no network dispatch")
        check(dialogs==[["wttr.in",True,True],["api.ipify.org",True,True]],"default refuse")
    finally:
        window.options["network"] = False
    check(c.invoke("approve",request["nonce"])["status"]=="DENIED","late approval")
    q = c.invoke("text","мой айпи")
    check(q.get("code")=="windows" and q["preview"]["skill"]=="SHOW_IP" and
          c.host.pending[3][4].state=="local","unqualified scope")
    answer = c.invoke("approve",q["nonce"])
    check(answer["status"]=="SUCCEEDED" and answer["message"].startswith("Локальные IPv4 · ") and
          spoken_reply(answer,answer["message"])=="Результат показан в окне помощника." and
          window.port.response is None,"local readback")
    journal = [list(r) for r in c.host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
    check(journal==[["START_LEARNING","SUCCEEDED"],["SHOW_IP","SUCCEEDED"]],"IP journal")
    return dict(local=answer["status"],public=denied["code"],cancelled=True,spoken_address=False,journal=journal,dialogs=dialogs)


def decoder_probe(window,lab):
    """Use a second small decoder to test transport and loss without loading the large model."""
    from skynet.voice import Disagreement,pcm
    from skynet.decoder import Decoder
    peer = Decoder(window.port.assets)
    data = pcm((lab/"audio/0.wav").read_bytes())
    text = window.speech.transcribe(data)
    check(text=="поставь таймер на пять минут","test input")
    try:
        peer.start("small")
        end = time.monotonic()+30
        while not peer.ready() and peer.state=="loading" and time.monotonic()<end:
            time.sleep(.025)
        check(peer.ready(),"isolated decoder")
        agreed = peer.compare(data,text,None)
        opposed = peer.compare(data,"отмени таймер",None)
        check(agreed==text and opposed==Disagreement("отмени таймер",text),"paired text")
        c = window.client
        key = c.invoke("listen")["id"]
        draft = c.invoke("final",key,opposed)
        check(draft==dict(status="DISAGREEMENT",text="отмени таймер",suggestion=text)
              and not c.voice.preview and not c.host.pending and not c.host.read("TIMER_STATUS")["value"],
              "no authority from difference")
        check(c.invoke("final",key,text)["status"]=="IGNORED","no second final")
        peer.proc.terminate()
        peer.proc.join(3)
        check(not peer.proc.is_alive(),"process still running")
        fallback = peer.compare(data,text,None)
        check(fallback==text and peer.state=="failed","decoder recovery")
        return dict(model="small",agreement=agreed,conflict=draft,fallback=fallback,exit=peer.state)
    finally:
        peer.close()


def provider_probe(app,window):
    """Run two completed synthetic voice turns. Decline the actual Qt browser prompt."""
    from hashlib import sha256
    from urllib.parse import quote_plus
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog,QLabel,QLineEdit,QMessageBox,QPushButton
    from skynet.voice import pcm
    c = window.client
    observed = []
    audio = []
    topic = "обучение помощника"
    def step(text,reply,action):
        wav = window.speech.render(text,"irina",100)
        frames = pcm(wav)+bytes(64000)
        raw = window.speech.utterance((frames[i:i+1600] for i in range(0,len(frames),1600)),choices=not reply)
        check(raw==text.lower(),"provider transcript")
        uid = c.invoke("listen")["id"]
        offer = c.invoke("final",uid,raw)
        check("review" in offer and not offer.get("suggestion"),"query promoted to another command")
        audio.append([raw,sha256(wav).hexdigest()])
        def press():
            box = app.activeModalWidget()
            if isinstance(box,QDialog) and box.parent() is window:
                try:
                    action(box)
                except Exception:
                    observed.append("unexpected")
                    box.reject()
        QTimer.singleShot(0,press)
        window.accept_transcript(offer)
    def first(box):
        observed.append(box.informativeText())
        next(b for b in box.buttons() if b.text()=="Принять").click()
    def refuse():
        box = app.activeModalWidget()
        if isinstance(box,QMessageBox) and box.parent() is window:
            observed.append([box.text(),box.defaultButton()==box.button(QMessageBox.No)])
            box.button(QMessageBox.No).click()
    def choose(box):
        field = box.findChild(QLineEdit)
        label = box.findChild(QLabel,"active")
        submit = next(b for b in box.findChildren(QPushButton) if b.text()=="Принять ответ")
        observed.append(label.text())
        field.setText("гугл и ютуб")
        observed.append(submit.isEnabled())
        field.setText("ютуб")
        observed.append(label.text())
        if submit.isEnabled():
            QTimer.singleShot(0,refuse)
            submit.click()
        else:
            box.reject()
    check(not window.options["network"] and not window.options["spoken"],"offline fixture")
    window.options["network"] = True
    try:
        step("Найди обучение помощника",False,first)
        check(c.host.pending and c.host.pending[2]=="ask_provider","provider question")
        nonce = c.host.pending[0]
        step("Гугл",True,choose)
        dest = "https://www.youtube.com/results?search_query="+quote_plus(topic)
        check(observed==[f"Поиск · «{topic}» · нужно выбрать сервис",
              f"Поиск в Google · «{topic}»",False,f"Поиск в YouTube · «{topic}»",
              [f"Передать запрос браузеру?\nwww.youtube.com\n«{topic}»\n{dest}",True]]
              and not c.host.pending and not c.host.profile.db.execute("SELECT 1 FROM external").fetchone(),
              "wrong query or unintended start")
        late = c.invoke("text","гугл",nonce)
        check(late["status"]=="DENIED","provider replay")
        return dict(audio=audio,dialogs=observed,late=late["code"],external=0)
    finally:
        window.options["network"] = False
        c.invoke("cancel")


def search_probe(window):
    """Two owner-reviewed transcripts with an explicit provider. Never approve a URL."""
    from skynet.responses import preview
    c = window.client
    def review(text):
        w = c.invoke("standby")
        offer = c.invoke("final",w["id"],text)
        check("review" in offer,"voice question")
        return c.invoke("review",offer["review"])

    check(not window.options["network"],"offline by default")
    window.options["network"] = True
    try:
        rows = []
        for where,site in [("в интернете","https://www.google.com/search?q="),
                           ("на ютубе","https://www.youtube.com/results?search_query=")]:
            first = review("Скайнет найди "+where)
            check(first["code"]=="ask_search" and not c.host.dictating(),"missing query")
            key = c.voice.speaking()
            c.voice.finished(key)
            second = review("запрос C++ & Qt")
            dest = second["preview"]["target"]
            check(second["code"]=="windows" and dest==site+"C%2B%2B+%26+Qt"
                  and second["nonce"]!=first["nonce"] and "«C++ & Qt»" in preview(second),"search destination")
            rows.append([first["preview"]["provider"],second["preview"]["skill"],dest])
            c.invoke("cancel")
        return rows
    finally:
        window.options["network"] = False
        c.invoke("cancel")


def recycle_probe(window):
    """Check the disabled path and PIDL membership in a disposable two-file directory only."""
    from ctypes import POINTER,byref
    from tempfile import TemporaryDirectory
    from skynet import recycle,win32
    check(not window.port.options.get("recycle") and
          window.client.invoke("text","очисти корзину")["code"]=="bin_disabled","bin default")
    def shell_item(path):
        item = POINTER(recycle.Item)()
        check(win32.shell.SHCreateItemFromParsingName(str(path),None,byref(recycle.Item._iid_),
                                                     byref(item))==0 and item,"test item")
        return item
    with TemporaryDirectory(dir=window.host.profile.path) as work:
        area = Path(work)
        for name in ("left.txt","right.txt"):
            (area/name).write_bytes(b"fixture")
        root = shell_item(area)
        rows = recycle.children(root)
        check(len(rows)==2 and set(rows)==set(recycle.children(root)),"shell items")
        with recycle.pidl(root) as directory:
            try:
                recycle.key(directory,root)
                raise AssertionError("not a child")
            except ValueError:
                pass
        # The operation only has a policy. Nothing is staged or executed.
        check(bool(recycle.operation()),"shell operation")
        del root,rows
    return dict(default="bin_disabled",children=2,parent_refused=True,staged=0)


def snapshot_probe(window):
    """No acquisition. Cancel real geometry previews and encode only a GDI test pattern."""
    from skynet import snapshots,win32
    from PySide6.QtGui import QImage
    def pattern(dc,mem):
        check(win32.g.PatBlt(mem,0,0,30,20,0xff0062),"pattern")
    image = win32.bitmap(None,128,64,pattern)
    decoded = QImage.fromData(snapshots.encode(image),"PNG")
    check(decoded.pixel(0,0)==0xffffffff and decoded.pixel(30,20)==0xff000000,"pixels")
    c = window.client
    check(not window.port.screens and c.invoke("text","снимок всех экранов")["code"]=="screens_disabled",
          "screen opt-in")
    try:
        window.screens.click()
        monitors = snapshots.layout()
        sizes = {}
        for mode in ("primary","all"):
            q = c.invoke("text","сделай скриншот")
            check(q.get("code")=="ask_target","region")
            response = c.invoke("text",snapshots.LABEL[mode],q["nonce"])
            (x,y,w,h),boxes = snapshots.region(monitors,mode)
            check(response["code"]=="windows" and response["preview"]["target"].startswith(
                  f"{snapshots.LABEL[mode]} · {w} × {h} · дисплеев {len(boxes)}."),"display preview")
            c.invoke("cancel")
            sizes[mode] = [w,h,len(boxes)]
    finally:
        window.screens.setChecked(False)
        c.invoke("cancel")
    check(not window.port.screens and not window.host.pending,"snapshot reset")
    return dict(previews=sizes,synthetic=[128,64],cancelled=2)


def target_probe(window):
    """Two complete spoken turns ending before the Windows approval boundary."""
    from skynet.voice import pcm
    c = window.client
    speech = window.speech
    def hear(text):
        wave = speech.render(text,"irina",100)
        heard = speech.transcribe(pcm(wave))
        check(heard==text.lower(),"target transcript")
        uid = c.invoke("listen")["id"]
        proposal = c.invoke("final",uid,heard)
        return heard,c.invoke("review",proposal["review"])

    original = window.options["network"]
    try:
        window.options["network"] = True
        records = []
        for start,end,expected in [("Открой сайт","Ютуб","https://www.youtube.com"),
                                   ("Открой раздел настроек","Звук","ms-settings:sound")]:
            a,q = hear(start)
            check(q.get("code")=="ask_target","question")
            b,r = hear(end)
            check(r.get("code")=="windows" and r["nonce"]!=q["nonce"] and
                  r["preview"]["target"]==expected,"target mismatch")
            records.append([a,b,q["message"],r["preview"]["skill"],expected])
            c.invoke("cancel")
        return records
    finally:
        window.options["network"] = original
        c.invoke("cancel")


def owners_probe(host):
    """Prove disjoint ownership and reject Windows operations at the local persistence boundary."""
    from skynet.host import TIMERS,READS
    world = host.world
    groups = dict(windows=sorted(host.platform.skills),observe=sorted(host.platform.reads),
                  local=sorted(world.specs),timers=sorted(TIMERS),read=sorted(READS))
    names = [name for values in groups.values() for name in values]
    check(len(names)==len(set(names))==53 and groups["local"]==["CANCEL_REMINDER","CREATE_REMINDER"],
          "operation ownership")
    before = world.snapshot()
    denied = []
    for skill in groups["windows"]:
        try:
            world.execute(skill,"",token(),before,host.ready()+5)
        except ValueError as exc:
            check(str(exc)=="outside_workspace","local route not sealed")
            denied.append(skill)
        else:
            raise ValueError("unexpected local effect")
    check(before==world.snapshot() and not world.pending() and
          not host.profile.db.execute("SELECT 1 FROM certainty").fetchone(),"local side effect")
    return dict(groups=groups,rejected=denied,revision=before[0])


def output_probe(window):
    """Read Windows defaults, prepare an owner preview and cancel. No playback or approval."""
    from skynet import output,win32
    view = output.snapshot()
    keys = [d.id for d in view.active]
    check(win32.volume()[1][0]==view.defaults[1],"multimedia")
    roles = [view.defaults.index(key) for key in view.defaults]
    rows = []
    for field in output.OPTIONS:
        widget = window.widgets[field]
        check([widget.itemData(i) for i in range(1,widget.count())]==keys,"outputs in Qt")
    other = next((key for key in keys if key!=view.defaults[1]),None)
    if other:
        try:
            window.options.update(headphones=other,speakers=view.defaults[1])
            for calls in (False,True):
                window.options["include_calls"] = calls
                q = window.client.invoke("text","переключи на наушники")
                check(q.get("code")=="windows","output preview")
                state = window.host.pending[3][4].state
                expected = (other,other,other if calls else view.defaults[2])
                check(state["before"]==view.defaults and state["after"]==expected and
                      all(role in q["preview"]["target"] for role in output.ROLES),"output scope")
                window.cancel()
                check(not window.host.pending,"cancel")
                rows.append([calls,expected[2]==view.defaults[2],"cancelled"])
        finally:
            window.options.update(headphones="",speakers="",include_calls=False)
    check(output.snapshot().defaults==view.defaults and
          not window.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"outputs changed")
    return dict(active=len(keys),roles=roles,unchanged=True,previews=rows)


def interrupt_probe(app,window):
    """Cancel a long preview during synthesis only. Never open a capture or playback stream."""
    import threading
    speech = window.speech
    phrase = "Проверка отмены длинной реплики. "*11
    rows = []
    for voice in ("irina","pavel","ruslan"):
        entered = threading.Event()
        stopped = []
        def synthesize(cancel):
            entered.set()
            result = speech.render(phrase,voice,cancel=cancel)
            stopped.append(cancel.is_set() and result is None)
            return result is not None
        window.audio("preview",synthesize)
        check(entered.wait(2) and window.skip_reply.isVisible(),"preview control")
        window.skip_reply.click()
        end = time.monotonic()+8
        while window.worker and time.monotonic()<end:
            app.processEvents()
            time.sleep(.01)
        check(not window.worker and stopped==[True] and not window.client.voice.output and
              window.skip_reply.isHidden() and window.saved.text()=="Проверка прервана." and
              not window.host.pending,"interrupt preview")
        rows.append([voice,len(phrase),stopped[0]])
    return rows


def overlap_probe(app,window):
    """Use only the lab timer. Gate the first output before a real audio backend."""
    from threading import Event
    started,released = Event(),Event()
    log = []
    speech,enabled = window.speech,window.options["spoken"]
    original = speech.speak
    def output(text,options,cancel):
        log.append(text)
        if len(log)==1:
            started.set()
            released.wait(4)
            return not cancel.is_set()
        return True
    speech.speak = output
    try:
        window.options["spoken"] = True
        window.text.setText("поставь таймер на пять")
        window.submit()
        check(started.wait(2) and log==["В каких единицах?"],"question playback")
        window.text.setText("минут")
        window.submit()
        active = window.host.world.reader.read().active(window.host.ready())
        check(active and len(log)==1 and window.stop_event.is_set(),"timer before audio release")
        released.set()
        end = time.monotonic()+5
        while window.worker and time.monotonic()<end:
            app.processEvents()
            time.sleep(.01)
        check(not window.worker and not window.client.voice.output and len(log)==2 and
              log[1].startswith("Таймер установлен до "),"timer after release")
        return [log[0],active,len(log),log[1].split(" до ")[0]]
    finally:
        released.set()
        speech.speak = original
        window.options["spoken"] = enabled


def rearm_probe(app,assets):
    """Test local mic revocation and an endpoint overtaking STOP_LISTEN. No native stream."""
    from threading import Event
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    port = Windows(assets,Understanding(),dict(DEFAULTS,interrupt=True))
    h = Host("desk-rearm-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    view.poller.stop()
    # A regression must never reach listen() in the test build.
    restarts = []
    view.listen = lambda:restarts.append(True)
    rows = []
    try:
        for mode in ("button","endpoint"):
            finish,arrived,allow = Event(),Event(),Event()
            def held(run):
                check(finish.wait(5),"speaker hold")
                run.monitor.set()
                run.monitor.finish(False)
                return True
            view.standby = True
            view.audio("speak",held,monitor=True)
            speaker = view.stop_event
            mic = speaker.monitor
            if mode=="button":
                view.monitor.click()
                check(not view.standby and mic.is_set() and not speaker.is_set()
                      and not mic.released.is_set() and c.voice.output,"mic control")
                finish.set()
            else:
                request = mic.request
                def delayed(claim):
                    arrived.set()
                    check(allow.wait(5),"release hold")
                    request(claim)
                mic.request = delayed
                q = c.invoke("text","перестань слушать")
                r = c.invoke("approve",q["nonce"])
                job = port.background
                check(r["status"]=="WAITING" and arrived.wait(2) and not mic.is_set(),"reservation")
                finish.set()
            check(speaker.released.wait(2) and mic.released.is_set(),"receipt")
            until = time.monotonic()+2
            while view.worker and time.monotonic()<until:
                app.processEvents()
                time.sleep(.005)
            if mode=="endpoint":
                allow.set()
                check(job.done.wait(2) and not job.claimed,"late claim")
                result = c.invoke("collect_background")
                check(result["status"]=="FAILED" and result["code"]=="audio_not_sent"
                      and c.invoke("approve",q["nonce"])["status"]=="DENIED","false success")
            view.resume_audio()
            journal = [x[0] for x in h.profile.db.execute("SELECT state FROM external")]
            check(not view.worker and not view.standby and not c.voice.output and not restarts and
                  journal==([] if mode=="button" else ["FAILED"]),"unwanted resume")
            rows.append([mode,mic.released.is_set(),speaker.is_set(),view.standby,len(restarts),journal])
        return rows
    finally:
        finish.set()
        allow.set()
        view.exit()
        app.processEvents()
        h.close()


def dictation_probe(app,assets):
    """Bound voice edit and separate consent. No external field, no hardware."""
    from hashlib import sha256
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QComboBox,QLineEdit,QPushButton
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    from skynet.voice import pcm
    now = [1767250800]
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-field-"+token(),True,clock=lambda:now[0],platform=port)
    c = Console(h)
    view = Desktop(c,True)
    observations = []
    try:
        view.poller.stop()
        view.show()
        view.text.setText("черновик")
        view.speech.load("small")
        wav = view.speech.render("выключи режим диктовки","irina",100)
        frames = pcm(wav)+bytes(48000)
        raw = view.speech.utterance(frames[i:i+1600] for i in range(0,len(frames),1600))
        check(raw=="выключи режим диктовку","dictation fixture")
        port.dictation = ["isolated mode"]
        def proposal():
            ticket = c.invoke("standby")
            item = c.invoke("final",ticket["id"],raw)
            check(item["text"]==raw and not h.pending,"new field proposal")
            return item,ticket
        def choose():
            dialog = app.activeModalWidget()
            try:
                field = dialog.findChild(QLineEdit)
                action = dialog.findChild(QComboBox)
                buttons = {b.text():b for b in dialog.findChildren(QPushButton)}
                ok = buttons["Проверить действие"]
                observations.append([action.currentData(),field.text(),buttons["Отмена"].isDefault()])
                field.setText("я"*257)
                observations.append(ok.isEnabled())
                action.setCurrentIndex(action.findData("DICTATION_MODE_OFF"))
                observations.append([field.isEnabled(),ok.isEnabled(),h.dictating()])
                ok.click()
            except Exception:
                observations.append("unexpected")
                if dialog:
                    dialog.reject()
        permits = []
        for decision in ("cancel","timeout","accept"):
            item,w = proposal()
            def confirm(text):
                event = h.pending[3][0]
                permits.append([decision,h.dictating(),event.id==w["id"],h.pending[1]==w["expires"],
                                "Завершить диктовку" in text])
                if decision=="timeout":
                    now[0] = w["expires"]
                return decision!="cancel"
            view.confirm = confirm
            QTimer.singleShot(0,choose)
            view.accept_transcript(item)
            check(h.dictating()==(decision!="accept") and not h.pending and view.text.text()=="черновик" and
                  c.invoke("review",item["review"])["status"]=="DENIED","field consent")
        journal = [list(r) for r in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        check(observations==[["APPEND_DRAFT",raw,True],False,[False,True,True]]*3 and
              all(row[1:]==[True]*4 for row in permits) and
              journal==[["DICTATION_MODE_OFF","SUCCEEDED"]],"field review")
        return dict(wav=sha256(wav).hexdigest(),heard=raw,observations=observations,permits=permits,journal=journal)
    finally:
        view.exit()
        app.processEvents()
        h.close()


def short_stop_probe(app,assets):
    """Same phrase, different audio owners. WAV input and held worker only."""
    from threading import Event
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    from skynet.voice import pcm,interruption
    port = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),DEFAULTS.copy())
    h = Host("desk-short-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    restarts = []
    try:
        view.poller.stop()
        view.listen = lambda:restarts.append(True)
        word = "остановись"
        idle = c.invoke("text",word)
        check(idle["code"]=="no_audio","idle stop")
        view.standby = True
        view.confirm = lambda text:False
        view.send(word,typed=True)
        check(view.standby and not h.pending,"declined stop")
        stale = c.invoke("text",word)
        view.quiet()
        view.standby = True
        changed = c.invoke("approve",stale["nonce"])
        check(changed["status"]=="DENIED" and view.standby,"new listener")
        view.speech.load("small")
        data = pcm(view.speech.render("скайнет "+word,"irina"))+bytes(48000)
        heard = view.speech.utterance(data[i:i+1600] for i in range(0,len(data),1600))
        check(heard=="скайнет "+word and not interruption(heard),"short stop WAV")
        w = c.invoke("standby")
        draft = c.invoke("final",w["id"],heard)
        q = c.invoke("review",draft["review"])
        check(view.standby and q["preview"]["skill"]=="STOP_LISTEN" and
              not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"early stop")
        off = c.invoke("approve",q["nonce"])
        check(off["status"]=="SUCCEEDED" and not view.standby and
              c.invoke("approve",q["nonce"])["status"]=="DENIED","stop once")
        started = Event()
        def held(cancel):
            started.set()
            check(cancel.wait(7),"missing stop")
            return False
        view.standby = True
        view.audio("preview",held)
        check(started.wait(2),"audio worker")
        both = c.invoke("text",word)
        check(both["code"]=="ambiguous_stop" and view.standby and not h.pending
              and not view.stop_event.is_set(),"two owners")
        view.end_listening()
        q = c.invoke("text",word)
        check(q["preview"]["skill"]=="STOP_TALKING","speaker only")
        view.confirm = lambda text:True
        r = view.handle(q)
        job = port.background
        check(r["status"]=="WAITING" and job.done.wait(7),"speaker release")
        view.poll()
        end = time.monotonic()+2
        while view.worker and time.monotonic()<end:
            app.processEvents()
            time.sleep(.005)
        journal = [list(row) for row in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        check(journal==[["STOP_LISTEN","SUCCEEDED"],["STOP_TALKING","SUCCEEDED"]] and
              not view.worker and not c.voice.output and not restarts and
              c.invoke("approve",q["nonce"])["status"]=="DENIED","stop receipts")
        timers = []
        for text in ("выключи таймер","удали таймер"):
            check(c.invoke("text","таймер на 60 секунд")["status"]=="SUCCEEDED","timer")
            remaining = c.invoke("text","сколько времени осталось на таймере")["value"]
            result = c.invoke("text",text)
            check(0<remaining<=60 and result["status"]=="SUCCEEDED" and
                  c.invoke("text",text)["status"]=="DENIED","cancel timer once")
            timers.append([text,remaining,result["status"]])
        return dict(idle=idle["code"],stale=changed["status"],heard=heard,both=both["code"],
                    journal=journal,timers=timers)
    finally:
        view.exit()
        app.processEvents()
        h.close()


def stop_probe(app,assets):
    """Delayed cleanup on an isolated Qt profile. No physical input or output."""
    from threading import Event
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-stops-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    release = Event()
    try:
        view.poller.stop()
        rows = []
        for kind,phrase,skill,idle in (("preview","замолчи","STOP_TALKING","no_playback"),
                                       ("listen","стоп слушать","STOP_LISTEN","no_listener")):
            release.clear()
            started,closing = Event(),Event()
            def controlled(cancel):
                started.set()
                check(cancel.wait(7),"missing stop")
                closing.set()
                check(release.wait(7),"stalled test")
                if kind=="listen":
                    raise ValueError("cancelled")
                return False
            denied = c.invoke("text",phrase)
            check(denied["status"]=="DENIED" and denied["code"]==idle,"idle action")
            view.audio(kind,controlled)
            check(started.wait(2),"audio worker")
            view.confirm = lambda text:False
            view.send(phrase,typed=True)
            check(not view.stop_event.is_set() and not h.pending,"decline changed worker")
            q = c.invoke("text",phrase)
            view.confirm = lambda text:q["preview"]["skill"]==skill
            r = view.handle(q)
            job = port.background
            check(r["status"]=="WAITING" and job.audio is view.stop_event and closing.wait(2),"stop claim")
            def receipt():
                return h.profile.db.execute("SELECT state FROM external WHERE id=?",(r["operation"],)).fetchone()[0]
            view.poll()
            before = receipt()
            check(before=="ARMED" and not job.done.is_set() and not h.stop_background(),"early stop")
            release.set()
            check(job.done.wait(7),"stop completion")
            view.poll()
            end = time.monotonic()+2
            while view.worker and time.monotonic()<end:
                app.processEvents()
                time.sleep(.005)
            replay = c.invoke("approve",q["nonce"])["status"]
            check(not view.worker and not view.standby and not c.voice.output and not c.voice.window and
                  not port.background and receipt()=="SUCCEEDED" and replay=="DENIED","release receipt")
            rows.append([kind,idle,skill,r["status"],before,receipt(),replay])
        return rows
    finally:
        release.set()
        view.exit()
        app.processEvents()
        h.close()


def capture_end_probe(app,assets,fixture):
    """Fixed control-pipe test with an already written fixture. Never launch the recorder."""
    from skynet import recording
    from skynet.assets import sha
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    check(fixture.resolve(strict=True)==fixture and any(r in fixture.parents for r in _allowed_lab_roots())
          and 32<fixture.stat().st_size<512*1024,"fixture")
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-end-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    # No asset path for a recorder in this mode. Only a fixed control pipe.
    from types import SimpleNamespace
    marker = object()
    def get(key):
        check(key in {"recorder","inspector"},"fixture assets")
        return marker if key=="recorder" else assets.get(key)
    port.assets = SimpleNamespace(get=get)
    def spawn(helper,path,*sources):
        check(helper is marker and path.parent==h.profile.path and path.suffix==".m4a"
              and sources==(False,False,True,0,128000),"fixture scope")
        with path.open("xb") as f:
            f.write(fixture.read_bytes())
        shell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        code = "[Console]::WriteLine('READY'); if ([Console]::OpenStandardInput().ReadByte() -ne 10) {exit 2}"
        return subprocess.Popen([shell,"-NoLogo","-NoProfile","-NonInteractive","-Command",code],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        view.poller.stop()
        port.options.update(capture=True,loopback=True)
        request = c.invoke("text","запиши системный звук")
        check(request["preview"]["skill"]=="START_AUDIO_RECORDING","preview")
        rec = h.pending[3][4].capture
        rec.spawn = spawn
        view.confirm = lambda text:request["preview"]["target"] in text
        response = view.handle(request)
        startup = port.background
        check(response["status"]=="WAITING" and startup and startup.ready.wait(10)
              and not port.recorder.proc and view.stop_capture.isEnabled(),"start")
        before_start = h.profile.db.execute("SELECT state FROM external WHERE id=?",(startup.op,)).fetchone()[0]
        check(before_start=="ARMED" and not recording.recordings(h.profile),"early start")
        view.poll()
        state_start = h.profile.db.execute("SELECT state FROM external WHERE id=?",(startup.op,)).fetchone()[0]
        duplicate = c.invoke("approve",request["nonce"])["status"]
        check(startup.done.wait(3) and port.recorder is rec and rec.proc.poll() is None
              and state_start=="SUCCEEDED" and duplicate=="DENIED","ready")
        start = dict(initial=response["status"],before_poll=before_start,state=state_start,replay=duplicate)
        q = c.invoke("text","останови запись")
        view.confirm = lambda text:rec.path.name in text
        check(q["preview"]["skill"]=="STOP_RECORDING","preview")
        answer = view.handle(q)
        job = port.finalizing
        check(answer["status"]=="WAITING" and job and job.done.wait(10),"stop")
        def state():
            return h.profile.db.execute("SELECT state FROM external WHERE id=?",(job.op,)).fetchone()[0]
        before = state()
        check(before=="ARMED" and not recording.recordings(h.profile),"early receipt")
        view.poll()
        replay = c.invoke("approve",q["nonce"])["status"]
        signature = recording.lookup(h.profile,rec.path.name,assets)[2]
        check(not port.finalizing and not rec.proc and state()=="SUCCEEDED" and replay=="DENIED"
              and sha(fixture)==signature and view.log.toPlainText().count("Запись завершена.")==1,"receipt")
        return start,dict(initial=answer["status"],before_poll=before,state=state(),replay=replay,sha256=signature)
    finally:
        rec = port.recorder
        if rec.proc and not port.finalizing:
            try:
                rec.stop()
            except Exception:
                pass
        h.close()
        view.exit()
        until = time.monotonic()+15
        while port.ui and time.monotonic()<until:
            app.processEvents()
            time.sleep(.01)
        check(port.ui is None,"cleanup")


def copy_probe(app,assets,fixture):
    """Programmatic approval confined to a fresh profile and a lab AAC fixture."""
    from types import SimpleNamespace
    from skynet import recording
    from skynet.assets import sha
    from skynet.desk import Desktop,DEFAULTS
    from skynet.native import Windows
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    h = Host("desk-copy-"+token(),True,platform=port)
    c = Console(h)
    view = Desktop(c,True)
    try:
        view.poller.stop()
        p = h.profile
        source = p.path/(token()+".m4a")
        check(fixture.resolve(strict=True)==fixture and any(r in fixture.parents for r in _allowed_lab_roots())
              and 32<fixture.stat().st_size<512*1024,"fixture")
        with source.open("xb") as f:
            f.write(fixture.read_bytes())
        report = recording.inspect_media(assets,source,False,True)
        signature = sha(source)
        recording.remember(p,SimpleNamespace(finalized=True,proc=None,path=source,expected=(False,True),
                           receipt=(recording.identity(source),report,signature)))
        dest = _profile.LAB/("exports-"+p.path.name)/"test.m4a"
        port.export_item,port.export_destination = source.name,dest
        q = c.invoke("text","сохрани копию записи")
        check(q["preview"]["skill"]=="EXPORT_RECORDING" and str(dest) in q["preview"]["target"]
              and str(source) in q["preview"]["target"],"copy preview")
        view.confirm = lambda text:str(dest) in text and str(source) in text
        answer = view.handle(q)
        port.export_item = port.export_destination = None
        check(answer["status"]=="WAITING" and port.background.transfer and
              port.background.done.wait(10),"copy operation")
        state = "SELECT state FROM external WHERE id=?"
        def receipt():
            return p.db.execute(state,(answer["operation"],)).fetchone()[0]
        check(receipt()=="ARMED" and "Копия сохранена." not in view.log.toPlainText(),"early receipt")
        view.poll()
        replay = c.invoke("approve",q["nonce"])["status"]
        check(receipt()=="SUCCEEDED" and not port.background and replay=="DENIED"
              and sha(fixture)==sha(source)==sha(dest)==signature and
              view.log.toPlainText().count("Копия сохранена.")==1,"copy receipt")
        return dict(initial=answer["status"],before_poll="ARMED",state=receipt(),replay=replay,
                    sha256=signature,ms=recording.inspect_media(assets,dest,False,True)["ms"])
    finally:
        view.exit()
        app.processEvents()
        h.close()


def probe(app,window,assets,lab):
    """No OS changes, microphone or playback. Fresh synthetic profile only."""
    from skynet.voice import pcm
    from skynet.sound import input_devices
    import winrt.windows.media.control
    from skynet import win32
    result = {}
    window.show()
    app.processEvents()
    window.send("привет")
    check("Здравствуйте" in window.log.toPlainText(),"window")
    window.select(3)
    window.widgets["speed"].setValue(97)
    window.save()
    result["settings"] = json.loads((window.host.profile.path/"settings.json").read_bytes())["speed"]
    window.select(0)
    result["overlap"] = overlap_probe(app,window)
    timer = window.host.world.reader.read()
    check(timer.active(window.host.ready()),"timer")
    result["timer"] = timer.generation
    window.send("отмени таймер")
    check(not window.host.world.reader.read().active(window.host.ready()),"stop")
    result["owners"] = owners_probe(window.host)
    # Missing observation at recognition time. No desktop metadata is read here.
    event = window.host.event("какое окно активно")
    denied = window.host.submit(event,focus=())
    replay = window.host.submit(event,focus=())
    check(denied==dict(status="DENIED",code="no_observation") and replay["status"]=="REPLAY","focus guard")
    result["focus_guard"] = [denied["code"],replay["status"]]
    # No selected target. Both explicit modes must refuse without reading another application.
    from skynet.language import parse
    check(window.port.target is None,"unexpected selection")
    guards = []
    for phrase in ("закрой активное окно","закрой выбранное окно"):
        typed = window.client.invoke("text",phrase)
        uid = window.client.invoke("standby")["id"]
        proposal = window.client.invoke("final",uid,"скайнет "+phrase)
        reviewed = window.client.invoke("review",proposal["review"])
        again = window.client.invoke("review",proposal["review"])
        check(all(r["status"]=="DENIED" for r in (typed,reviewed,again)) and not window.host.pending,
              "unbound close")
        guards.append([parse(phrase).value,typed["code"],reviewed["code"],again["code"]])
    result["close_guard"] = guards
    # Pure timeline checks only. No access to any current Windows session.
    from skynet.music import Timeline,TICKS
    from dataclasses import replace
    before = Timeline(0,90*TICKS,0,90*TICKS,12*TICKS,10)
    after = replace(before,position=0,updated=30)
    checks = [before.restarted(sample,20,40) for sample in
              (after,replace(after,position=-1),replace(after,updated=15),replace(after,updated=60),
               replace(after,end=80*TICKS),replace(after,position=4*TICKS),replace(after,low=TICKS))]
    check(checks==[True]+[False]*6,"timeline evidence")
    result["playback_timeline"] = checks
    # Cancel before the worker starts. Initialize WinRT but never request a session.
    from skynet.background import Lookup
    lookup = Lookup("MUSIC_PAUSE")
    lookup.stop()
    lookup.start()
    check(lookup.done.wait(5) and lookup.initialized and lookup.cancelled.is_set() and
          lookup.result is None,"cancelled player lookup")
    result["player_worker"] = ["initialized","cancelled before lookup"]
    # No approval: prepare a real system file, check the exact target and cancel.
    command = window.client.invoke("text","открой диспетчер задач")
    check(command.get("code")=="launch_lookup" and not window.host.pending,"launch preparation")
    preparation = window.port.background
    check(preparation.done.wait(7) and preparation.initialized,"launch worker")
    preview = window.client.invoke("collect_background")
    path = Path(os.environ["SystemRoot"])/"System32/Taskmgr.exe"
    check(preview.get("code")=="windows" and preview["preview"]["target"]==str(path) and
          preview["preview"]["skill"]=="OPEN_TASK_MANAGER","task manager target")
    window.client.invoke("cancel")
    check(not window.host.pending and not window.port.background and
          not window.host.profile.db.execute("SELECT 1 FROM external WHERE skill='OPEN_TASK_MANAGER'").fetchone(),
          "approval boundary")
    result["launch_worker"] = ["initialized","taskmgr","cancelled before approval"]
    # Read-only. Never enable system actions or send a lock request in diagnostics.
    try:
        console = win32.console_lock()
        result["console"] = "stable_unlocked" if not console[1] and console==win32.console_lock() else "unavailable"
    except (ValueError,OSError):
        result["console"] = "unavailable"
    result["classes"] = len(window.port.language.model.labels)
    result["devices"] = bool(input_devices())
    result["audio_output"] = bool(win32.volume()[1][0])
    result["outputs"] = output_probe(window)
    result["snapshot"] = snapshot_probe(window)
    result["recycle"] = recycle_probe(window)
    result["refusals"] = []
    for text in ("открой ютуб","начни запись экрана","заблокируй экран","не включай музыку"):
        r = window.client.invoke("text",text)
        check(r["status"]=="DENIED","unexpected dispatch")
        result["refusals"].append(r["code"])
    p = window.client.invoke("text","громкость 37")
    if p["status"]!="ASK":
        p = window.client.invoke("text","громкость 38")
    window.cancel()
    check(window.client.invoke("approve",p["nonce"])["status"]=="DENIED","late")
    window.open_chat()
    dialog = window.chat
    result["chat"] = []
    for text in ("В модуле hotword как получить очищенный текст для проверки префикса?","из первого текста"):
        dialog.input.setPlainText(text)
        dialog.submit()
        end = time.monotonic()+34
        while dialog.active and time.monotonic()<end:
            app.processEvents()
            time.sleep(.025)
        result["chat"].append(dialog.db.execute("SELECT state FROM turns ORDER BY rowid DESC LIMIT 1").fetchone()[0])
    check(result["chat"]==["missing","proved"],"chat")
    speech = window.speech
    speech.load("small")
    from skynet.sound import waveform
    from skynet.responses import spoken_reply
    result["interrupt"] = interrupt_probe(app,window)
    result["stops"] = stop_probe(app,assets)
    result["short_stop"] = short_stop_probe(app,assets)
    result["dictation"] = dictation_probe(app,assets)
    result["rearm"] = rearm_probe(app,assets)
    samples = {voice:speech.render("Проверка.",voice) for voice in ("irina","pavel","ruslan")}
    result["synthesis"] = {v:len(data) for v,data in samples.items()}
    result["waveforms"] = {v:waveform(data) for v,data in samples.items()}
    # Synthetic answers only. Values never enter the profile or a real audio device.
    from skynet.interface import describe
    from datetime import datetime
    deadline = int(datetime(2026,1,1,9,15,0).timestamp())
    queue = dict(status="ANSWER",skill="LIST_REMINDERS",
                 value=[dict(deadline=deadline+i*60,body="проверить почту" if i==0 else "чай") for i in range(256)])
    display = describe(queue)
    summary = spoken_reply(queue,display)
    check(len(display)>400 and len(summary)<=400 and "проверить почту" in summary and "чай" not in summary,
          "spoken list")
    result["spoken_list"] = dict(lines=len(display.splitlines()),chars=len(display),summary=summary,
                                 wave=waveform(speech.render(summary,"irina")))
    from skynet.recording import inspect_media
    synthetic = lab/"generated-media"
    result["containers"] = {name:inspect_media(assets,synthetic/name,screen,audio)
                            for name,screen,audio in [("tone.m4a",False,True),("video.mp4",True,False),
                                                      ("both.mp4",True,True)]}
    result["wav"] = []
    for i in range(10):
        w = window.client.invoke("listen")
        text = speech.transcribe(pcm((lab/"audio"/f"{i}.wav").read_bytes()))
        offer = window.client.invoke("final",w["id"],text)
        result["wav"].append([i,text,"review" in offer])
        window.cancel()
    check([i for i,t,ok in result["wav"] if ok]==[0,2,4,6,7],"wav gate")
    # Only the timer cases can be exercised here, even if a decoder changes.
    result["roundtrip"] = []
    for i,action in ((0,"SET_TIMER"),(4,"CANCEL_TIMER")):
        text = result["wav"][i][1]
        from skynet.language import parse
        check(parse(text).skill==action,"unexpected timer transcript")
        uid = window.client.invoke("listen")["id"]
        proposal = window.client.invoke("final",uid,text)
        reply = window.client.invoke("review",proposal["review"])
        check(reply.get("action")==action and reply["status"]=="SUCCEEDED","local timer")
        active = window.host.world.reader.read().active(window.host.ready())
        check(active==(action=="SET_TIMER"),"readback")
        audio = speech.render(reply["message"],"irina")
        check(len(audio)>44,"spoken result")
        result["roundtrip"].append([action,active,len(audio)])
    result["clarify"] = []
    for word in ("поставь таймер на пять","минут"):
        uid = window.client.invoke("listen")["id"]
        proposal = window.client.invoke("final",uid,word)
        answer = window.client.invoke("review",proposal["review"])
        result["clarify"].append(answer["status"])
        if answer["status"]=="ASK":
            speaking = window.client.voice.speaking()
            check(speech.render(answer["message"],"irina"),"question")
            window.client.voice.finished(speaking)
    check(result["clarify"]==["ASK","SUCCEEDED"],"spoken clarification")
    window.send("отмени таймер")
    if (lab/"dialogue").is_dir():
        from skynet.voice import interruption
        result["dialogue"] = []
        for i in range(12):
            data = pcm((lab/"dialogue"/f"{i}.wav").read_bytes())+bytes(32000)
            raw = speech.utterance(data[j:j+1600] for j in range(0,len(data),1600))
            uid = window.client.invoke("standby")["id"]
            proposal = window.client.invoke("final",uid,raw)
            state = "review" if "review" in proposal else proposal["status"]
            result["dialogue"].append([i,raw,state,interruption(raw)])
            window.cancel()
        check([r[2] for r in result["dialogue"][:10]]==
              ["WAKE","review","review","IGNORED","IGNORED","review","IGNORED","review","IGNORED","review"],
              "activation")
        check([i for i,t,s,stop in result["dialogue"] if stop]==[2,10],"interrupt gate")
        def receive(index):
            key = window.client.invoke("standby")["id"]
            return window.client.invoke("final",key,result["dialogue"][index][1])
        check(receive(0)["status"]=="WAKE","single address")
        ticket = window.client.voice.speaking(ack=True)
        check(len(speech.render("Слушаю.","irina"))>44,"ack")
        window.client.voice.finished(ticket)
        proposal = receive(8)
        check(parse(proposal["text"]).skill=="SET_TIMER","timer text")
        r = window.client.invoke("review",proposal["review"])
        seconds = window.host.read("TIMER_STATUS")["value"]
        check(r.get("action")=="SET_TIMER" and r["status"]=="SUCCEEDED" and 59<=seconds<=60,"followup")
        result["followup_seconds"] = seconds
        check(receive(8).get("status")=="IGNORED","wake consumed")
        window.send("отмени таймер")
        result["standby"] = standby_probe(window,lab)
    result["lessons"] = lesson_probe(app,window)
    result["example"] = example_probe(app,assets)
    result["decoder"] = decoder_probe(window,lab)
    result["search"] = search_probe(window)
    result["provider"] = provider_probe(app,window)
    result["targets"] = target_probe(window)
    result["turns"] = turn_probe(window,lab)
    if assets.pack.present():
        result["pack"] = assets.get("large").name
    check(not window.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"unexpected effect")
    result["correction"] = correction_probe(window)
    result["personal"] = personal_probe(window)
    result["addresses"] = address_probe(window)
    result["migration"] = migration_probe(window,lab)
    result["revision"] = revision_probe(app,assets)
    result["agenda"] = agenda_probe(app,assets)
    result["inbox"] = inbox_probe(app,assets)
    result["queue_review"] = queue_probe(app,assets)
    result["health"] = health_probe(app,assets)
    result["capture_start"],result["capture_end"] = capture_end_probe(app,assets,synthetic/"tone.m4a")
    result["export"] = copy_probe(app,assets,synthetic/"tone.m4a")
    return result


def cycle(app,view,phase):
    """Offscreen, freshly minted profiles only. Observe Qt shutdown and the actual successor."""
    from PySide6.QtCore import QTimer
    host = view.host
    previous = [list(row) for row in host.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
    expected = [] if phase=="first" else [["RESTART_SKYNETVS","SUBMITTED"]]
    check(previous==expected,"unexpected history")
    if phase=="first":
        view.widgets["speed"].setValue(103)
        view.save()
    check(view.options["speed"]==103,"successor lost profile")
    sample = "солнечного утра"
    if phase=="first":
        q = view.client.invoke("teach","phrase",sample,"GREET")
        lesson = view.client.invoke("approve",q["nonce"])["status"]
        check(lesson=="LEARNED","cycle learning")
    else:
        recalled = view.client.invoke("text",sample)
        lesson = recalled.get("skill")
        check(lesson=="GREET" and recalled["status"]=="ANSWER" and len(recalled["evidence"])==1,"recall")
        view.client.invoke("erase",recalled["evidence"][0])
        check(view.client.invoke("text",sample)["status"]=="DENIED","cycle deletion")
    phrase = "перезапусти себя" if phase=="first" else "заверши свою работу"
    skill = "RESTART_SKYNETVS" if phase=="first" else "EXIT_SKYNETVS"
    w = view.client.invoke("standby")
    voice = view.client.invoke("final",w["id"],"Скайнет "+phrase)
    proposal = view.client.invoke("review",voice["review"])
    check(proposal["preview"]["skill"]==skill and proposal["code"]=="windows","wrong lifecycle request")
    outcome = view.client.invoke("approve",proposal["nonce"])
    check(outcome["status"]=="SUBMITTED","lifecycle dispatch")
    QTimer.singleShot(8000,app.quit)
    app.exec()
    check(view.exiting and not view.isVisible() and view.restart==(phase=="first"),"Qt shutdown")
    return dict(skill=skill,status=outcome["status"],visible=view.isVisible(),
                speed=view.options["speed"],previous=previous,lesson=lesson)


def _resolve_assets_dir(base: Path, explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    internal = base/"_internal"/"assets"
    return internal if internal.exists() else base/"assets"


def _report_access_denied(profile_label: str, exc: BaseException) -> None:
    msg = (f"Ошибка доступа к профилю «{profile_label}»: отказано в доступе к каталогу или файлу "
           f"({type(exc).__name__}). Автоматический сброс и создание обходного профиля отключены.")
    if sys.stderr is not None:
        if hasattr(sys.stderr,"reconfigure") and not sys.stderr.isatty():
            try:
                sys.stderr.reconfigure(encoding="utf-8",errors="replace")
            except Exception:
                pass
        print(msg,file=sys.stderr,flush=True)
    if os.environ.get("QT_QPA_PLATFORM")!="offscreen" and (sys.stderr is None or sys.stderr.isatty()):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None,"SkynetVS · Ошибка доступа к профилю",msg)
    sys.exit(3)


def run_installed_preflight(base: Path, explicit_assets: Path | None, link, *, no_classifier: bool = False) -> int:
    """Passive verification of bundled Assets and NLU Classifier without audio, UI, or profile writes."""
    import threading
    from skynet.lab_updates import checked

    def _watch_parent():
        while not link.should_stop():
            time.sleep(0.2)
        os._exit(2)

    threading.Thread(target=_watch_parent,daemon=True).start()
    local_appdata = os.environ.get("LOCALAPPDATA")
    if not local_appdata:
        raise ValueError("Не задан каталог LOCALAPPDATA.")
    la_root = checked(Path(local_appdata)).resolve(strict=True)
    models_parent = checked(la_root/"SkynetVS-Models")
    models_lab = checked(models_parent/"lab")
    _profile.INSTALLED_MODELS_ROOT = models_lab

    if not getattr(sys,"frozen",False) and explicit_assets is not None:
        deps = explicit_assets.resolve().parent/"deps"
        if deps.is_dir() and str(deps) not in sys.path:
            sys.path.insert(0,str(deps))

    assets = Assets(_resolve_assets_dir(base,explicit_assets))
    for key in assets.index:
        if key=="large":
            continue
        assets.get(key)
    if not no_classifier:
        Classifier(assets.get("nlu").read_bytes())
    from skynet.desk import Desktop  # noqa: F401
    from skynet.native import Windows  # noqa: F401
    from skynet.ui.desktop_shell import ProductionDesktopShell  # noqa: F401

    (link.path/"probe-ok").touch()
    return 0


def run_installed_worker(args, outer_profile: Path, base: Path, link=None) -> None:
    """Run the installed Lab worker inside <outer_profile>\\desktop-b without mutating 0.8.9 files."""
    import ctypes
    from skynet.lab_runtime import ProfileInstance, configure_installed_b_container

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SkynetVS.Desktop.Lab")
    except Exception:
        pass
    os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(outer_profile)
    parent_pid = None
    parent_exe = None
    parent_args = None
    if link is not None:
        try:
            parent_pid = int(link.parent.pid)
        except Exception:
            parent_pid = None
        try:
            parent_exe = str(Path(link.parent.exe()))
        except Exception:
            parent_exe = None
        try:
            raw_cmdline = list(link.parent.cmdline() or ())
            parent_args = [str(a) for a in raw_cmdline[1:]] if raw_cmdline else []
        except Exception:
            parent_args = []
    if not getattr(sys,"frozen",False) and args.assets:
        deps = args.assets.resolve().parent/"deps"
        if deps.is_dir() and str(deps) not in sys.path:
            sys.path.insert(0,str(deps))

    instance = ProfileInstance(outer_profile)
    window = None
    try:
        if not instance.owner:
            instance.request_show()
            return
        _b_container,b_profile = configure_installed_b_container(
            outer_profile,
            refresh_shortcuts=bool(
                getattr(sys,"frozen",False)
                and args.probe is None
                and not args.preflight
                and os.environ.get("QT_QPA_PLATFORM")!="offscreen"
            ),
        )
        folder = home(b_profile)
        check(folder.name.startswith("foundation-desk-"),"use a desk- profile")

        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from skynet.desk import Desktop,has_explicit_gain,has_explicit_spoken_mode,settings
        from skynet.native import Windows
        from skynet.ui.icons import load_app_icon

        app = QApplication.instance() or QApplication([])
        app.setWindowIcon(load_app_icon())
        assets = Assets(_resolve_assets_dir(base,args.assets))
        model = None if args.no_classifier else Classifier(assets.get("nlu").read_bytes())
        platform = Windows(assets,Understanding(model),{})
        try:
            h = Host(b_profile,not folder.exists(),platform=platform)
        except ProfileBusyError:
            sys.exit(2)
        except PermissionError as exc:
            _report_access_denied(b_profile,exc)

        clean_loop = False
        try:
            want_ui = "modern"
            try:
                cfg_file = folder/"settings.json"
                explicit_ui_mode = None
                if cfg_file.exists():
                    raw_cfg = json.loads(cfg_file.read_bytes())
                    if isinstance(raw_cfg,dict) and raw_cfg.get("ui_mode") in ("classic","modern"):
                        explicit_ui_mode = raw_cfg["ui_mode"]
                want_ui = args.ui or explicit_ui_mode or "modern"
                platform.options.update(settings(cfg_file,ergonomic=(want_ui=="modern")))
                if explicit_ui_mode is None:
                    platform.options["ui_mode"] = "modern"
                if want_ui=="modern" and not has_explicit_spoken_mode(cfg_file):
                    platform.options["spoken_mode"] = "always"
                    platform.options["spoken"] = True
                if not has_explicit_gain(cfg_file):
                    platform.options["gain"] = 85
            except PermissionError as exc:
                _report_access_denied(b_profile,exc)

            window = Desktop(Console(h),False)
            if hasattr(window,"configure_lab_context"):
                window.configure_lab_context(
                    installed=True,
                    link=link,
                    outer_profile=outer_profile,
                    install_dir=base,
                )
            else:
                window.lab_installed = True
                window.lab_link = link
                window.lab_outer_profile = outer_profile
                window.lab_install_dir = base
                window.handoff_exit = False

            if want_ui=="modern":
                h.set_policy("ergonomic")
                window.open_modern_ui()
            else:
                window.show()

            bound_hwnds: set[int] = set()

            def _bind_all_hwnds():
                targets = [window]
                shell = getattr(window,"modern_shell",None)
                if shell is not None:
                    for attr in ("expanded","compact"):
                        w_obj = getattr(shell,attr,None)
                        if w_obj is not None:
                            targets.append(w_obj)
                for w_obj in targets:
                    try:
                        hwnd = int(w_obj.winId())
                    except Exception:
                        continue
                    if hwnd and hwnd not in bound_hwnds:
                        if instance.bind_hwnd(hwnd):
                            bound_hwnds.add(hwnd)

            _bind_all_hwnds()
            lab_timer = QTimer(window)
            lab_timer.setInterval(150)

            def _poll_lab_session():
                _bind_all_hwnds()
                if link is not None and not link.informed:
                    link.ready()
                if instance.poll() and not window.exiting:
                    if hasattr(window,"reveal_active_ui"):
                        window.reveal_active_ui()
                    elif getattr(window,"modern_active",False) and getattr(window,"modern_shell",None) is not None:
                        shell = window.modern_shell
                        target = shell.expanded if shell.expanded.isVisible() else shell.compact
                        target.showNormal()
                        target.raise_()
                        target.activateWindow()
                    else:
                        window.showNormal()
                        window.raise_()
                        window.activateWindow()
                if link is not None and not window.exiting and link.should_stop():
                    window.handoff_exit = True
                    window.exit()
                    return
                if window.exiting and window.port.ui is None:
                    lab_timer.stop()
                    app.quit()

            lab_timer.timeout.connect(_poll_lab_session)
            lab_timer.start()
            QTimer.singleShot(0,_poll_lab_session)
            try:
                app.exec()
                clean_loop = True
            finally:
                lab_timer.stop()
        finally:
            h.close()
            if link is not None:
                if clean_loop or link.informed:
                    link.mark_exit(handoff=bool(getattr(window,"handoff_exit",False)))
                else:
                    try:
                        if link.path.is_dir():
                            (link.path/"failed").touch()
                    except OSError:
                        pass
    finally:
        instance.close()

    if window is not None and window.restart and not getattr(window,"handoff_exit",False):
        if link is not None:
            relaunch_pid = parent_pid if parent_pid is not None else int(link.parent.pid)
            relaunch_exe = parent_exe or str(Path(link.parent.exe()))
            preserved_args = list(parent_args) if parent_args is not None else []
            helper_cmd = [sys.executable]
            if not getattr(sys,"frozen",False):
                helper_cmd.extend(["-I","-B",str(Path(__file__).resolve())])
            helper_cmd.extend([
                "--wait-parent",str(relaunch_pid),
                "--relaunch",str(relaunch_exe),
                "--relaunch-args",json.dumps(preserved_args,ensure_ascii=False),
            ])
            relaunch_env = dict(
                os.environ,
                PYINSTALLER_RESET_ENVIRONMENT="1",
                SKYNETVS_DESKTOP_PROFILE=str(outer_profile),
            )
            subprocess.Popen(helper_cmd,env=relaunch_env)
        else:
            restart_target = getattr(window,"restart_exe",None)
            cmd = [str(restart_target)] if restart_target else [sys.executable]
            if not restart_target and not getattr(sys,"frozen",False):
                cmd.extend(["-I","-B",str(Path(__file__).resolve())])
            subprocess.Popen(cmd+sys.argv[1:],env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))


def main():
    parser = argparse.ArgumentParser(description="SkynetVS Desktop · отдельный профиль на D:")
    parser.add_argument("--profile",default="desk-b")
    parser.add_argument("--assets",type=Path)
    parser.add_argument("--import-copy",help="Имя копии внутри imports стенда")
    parser.add_argument("--probe",type=str,default=None,help="Fresh D: stand containing test audio/")
    parser.add_argument("--no-classifier",action="store_true")
    parser.add_argument("--ui",choices=["classic","modern"],default=None,help="Выбор интерфейса при запуске")
    parser.add_argument("--cycle",choices=["first","successor"])
    parser.add_argument("--desktop-worker",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--update-lab",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--preflight",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--msi-cleanup",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--recover-base",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--import-small-vosk",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--import-vosk",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--vosk-manifest",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--wait-parent",type=int,help=argparse.SUPPRESS)
    parser.add_argument("--relaunch",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--relaunch-args",type=str,default=None,help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.wait_parent is not None or args.relaunch is not None:
        check(args.wait_parent is not None and args.relaunch is not None,"relaunch args")
        relaunch_args = None
        if args.relaunch_args is not None:
            parsed_args = json.loads(args.relaunch_args)
            check(isinstance(parsed_args,list) and all(isinstance(x,str) for x in parsed_args),"relaunch args")
            relaunch_args = parsed_args
        from skynet.lab_runtime import wait_and_relaunch
        wait_and_relaunch(
            args.wait_parent,
            args.relaunch,
            args.profile if args.profile!="desk-b" else None,
            relaunch_args=relaunch_args,
        )
        return

    if args.msi_cleanup:
        check(len(sys.argv)==2,"msi_cleanup_args")
        from skynet.lab_runtime import remove_packages
        remove_packages()
        return

    if args.import_small_vosk is not None:
        check(len(sys.argv)==3 and args.import_small_vosk.exists(),"import_small_vosk")
        return

    if args.import_vosk is not None or args.vosk_manifest is not None:
        check(
            args.import_vosk is not None
            and not any((args.update_lab,args.probe,args.preflight,args.recover_base,args.desktop_worker)),
            "import_vosk_mode",
        )
        local_appdata = os.environ.get("LOCALAPPDATA")
        check(bool(local_appdata),"localappdata")
        from skynet.lab_updates import checked
        from skynet.vosk_pack import Pack
        la_root = checked(Path(local_appdata)).resolve(strict=True)
        _profile.INSTALLED_MODELS_ROOT = checked(checked(la_root/"SkynetVS-Models")/"lab")
        try:
            Pack(la_root).install(args.import_vosk.resolve(strict=True))
        finally:
            _profile.INSTALLED_MODELS_ROOT = None
        return

    local_appdata_env = os.environ.get("LOCALAPPDATA")
    installed_mode = bool(args.desktop_worker or args.update_lab or args.recover_base or args.preflight) or (
        getattr(sys,"frozen",False)
        and not args.cycle
        and args.probe in (None,"gui")
        and bool(local_appdata_env)
        and Path(sys.executable).resolve()==(Path(local_appdata_env).resolve()/"SkynetVS Desktop Lab"/"SkynetVS.exe")
    )

    if installed_mode:
        from skynet.lab_runtime import (
            WorkerLink,
            installation_in_use,
            run_manager,
            validate_installed_lab_profile,
        )
        from skynet.lab_updates import Slots, plain

        check(not args.cycle and args.import_copy is None and args.probe in (None,"gui"),"installed_args")
        if args.preflight and not args.desktop_worker:
            raise ValueError("Пассивная проверка требует сеанса менеджера.")
        selected_profile = Path(args.profile) if args.profile!="desk-b" else None
        outer_profile = validate_installed_lab_profile(selected_profile,"lab")
        if not args.desktop_worker:
            with installation_in_use("lab"):
                run_manager(outer_profile,"lab",args.probe=="gui",args.recover_base)
            return
        import psutil
        parent = psutil.Process(os.getppid())
        loc = args.desktop_worker
        if (
            parent.name().lower()!="skynetvs.exe"
            or not loc.is_dir()
            or not loc.name.startswith("run-")
            or plain(loc).resolve().parent!=Slots(Path(parent.exe()),outer_profile,"lab").root
        ):
            raise ValueError("Недопустимый сеанс установщика.")
        link = WorkerLink(loc,parent=parent)
        base = Path(sys.executable).parent if getattr(sys,"frozen",False) else _profile.LAB/"B16-afe96736"
        if args.preflight:
            run_installed_preflight(base,args.assets,link,no_classifier=args.no_classifier)
            return
        run_installed_worker(args,outer_profile,base,link=link)
        return

    allowed_lab = _allowed_lab_roots()
    default_lab = STAND_LAB if _profile.LAB.is_relative_to(STAND_LAB) else _profile.LAB
    probe_path = Path(args.probe) if args.probe is not None else None
    base = Path(sys.executable).parent if getattr(sys,"frozen",False) else default_lab/"B16-afe96736"
    folder = home(args.profile)
    check(folder.name.startswith("foundation-desk-"),"use a desk- profile")
    lab = (probe_path or _profile.LAB/"desktop-b-runtime").resolve()
    check(lab.is_relative_to(_profile.LAB) and _profile.LAB.resolve()==_profile.LAB,"stand")
    if args.import_copy is not None:
        check(not probe_path and not args.cycle,"mode")
    if args.cycle:
        import re
        check(probe_path and getattr(sys,"frozen",False) and re.fullmatch("desk-cycle-[a-f0-9]{24}",args.profile),
              "offscreen cycle only")
        check(folder.exists()==(args.cycle=="successor"),"cycle profile")
    elif probe_path:
        check(not folder.exists(),"new profile required")
    scratch = lab/"local"
    scratch.mkdir(parents=True,exist_ok=True)
    check(scratch.resolve()==scratch,"scratch")
    for key in ("TEMP","TMP","TMPDIR","LOCALAPPDATA","APPDATA","XDG_CACHE_HOME"):
        os.environ[key] = str(scratch)
    os.environ["SKYNETVS_DESKTOP_PROFILE"] = str(folder)
    if probe_path:
        os.environ["QT_QPA_PLATFORM"]="offscreen"
    if not getattr(sys,"frozen",False) and args.assets:
        resolved_arg_assets = args.assets.resolve()
        asset_parent = (resolved_arg_assets.parent.parent if resolved_arg_assets.parent.name=="_internal"
                        else resolved_arg_assets.parent)
        deps = asset_parent/"deps"
        check(any(r in deps.parents for r in allowed_lab) and deps.resolve()==deps,"dependencies")
        sys.path.insert(0,str(deps))
    from PySide6.QtWidgets import QApplication
    from skynet.desk import Desktop,load_ergonomic_prefs,settings
    from skynet.native import Windows
    from skynet.ui.icons import load_app_icon
    if not probe_path and not args.cycle:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SkynetVS.Desktop.Lab")
        except Exception:
            pass
    app = QApplication([])
    app.setWindowIcon(load_app_icon())
    # Packages share their stand's content-addressed model store across slot changes.
    stand = lab
    assets_dir = _resolve_assets_dir(base,args.assets)
    if not getattr(sys,"frozen",False):
        resolved_assets = assets_dir.resolve()
        stand = resolved_assets.parent.parent if resolved_assets.parent.name=="_internal" else resolved_assets.parent
    elif not probe_path and base.name.startswith("slot-") and any(r in base.parent.parents for r in allowed_lab):
        stand = base.parent
    assets = Assets(assets_dir,stand=stand)
    if args.import_copy is not None:
        from skynet.transfer import review,failure
        try:
            created = review(assets,args.import_copy)
        except Exception as exc:
            raise SystemExit(failure(exc)) from None
        print("Перенос отменён." if not created else "Готово. Запуск через sv.py start --profile "+created)
        return
    model = None
    if not args.no_classifier:
        model = Classifier(assets.get("nlu").read_bytes())

    # Profile verifies all paths and takes the write lock before reading any settings.
    platform = Windows(assets,Understanding(model),{})
    try:
        h = Host(args.profile,not folder.exists(),platform=platform)
    except ProfileBusyError:
        if not probe_path and not args.cycle:
            sys.exit(2)
        raise
    except PermissionError as exc:
        if not probe_path and not args.cycle:
            _report_access_denied(args.profile,exc)
        raise
    try:
        cfg_file = folder/"settings.json"
        want_ui = "classic"
        try:
            platform.options.update(settings(cfg_file))
            if not probe_path and not args.cycle:
                want_ui = args.ui or platform.options.get("ui_mode","classic")
                if want_ui=="modern":
                    load_ergonomic_prefs(cfg_file,platform.options)
        except PermissionError as exc:
            if not probe_path and not args.cycle:
                _report_access_denied(args.profile,exc)
            raise
        window = Desktop(Console(h),bool(probe_path))
        if args.cycle:
            window.show()
            app.processEvents()
            observation = cycle(app,window,args.cycle)
        elif probe_path:
            try:
                result = probe(app,window,assets,lab)
                with (lab/(args.profile+".json")).open("x",encoding="utf-8") as f:
                    json.dump(result,f,ensure_ascii=False,indent=2)
            finally:
                window.exit()
            return
        else:
            if want_ui=="modern":
                h.set_policy("ergonomic")
                window.open_modern_ui()
            else:
                window.show()
            app.exec()
    finally:
        h.close()
    if args.cycle:
        with (lab/(args.profile+"-"+args.cycle+".json")).open("x",encoding="utf-8") as f:
            json.dump(observation,f)
    if window.restart:
        restart_target = getattr(window,"restart_exe",None)
        if restart_target:
            cmd = [str(restart_target)]
        else:
            cmd = [sys.executable]
            if not getattr(sys,"frozen",False):
                cmd.extend(["-I","-B",str(Path(__file__).resolve())])
        args_next = sys.argv[1:]
        if args.cycle:
            args_next[args_next.index("--cycle")+1] = "successor"
        child = subprocess.Popen(cmd+args_next,env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1"))
        if args.cycle:
            check(child.wait(timeout=45)==0,"successor exit")


if __name__=="__main__":
    if getattr(sys,"frozen",False) and "--probe" in sys.argv:
        probe_idx = sys.argv.index("--probe")
        probe_val = sys.argv[probe_idx+1] if probe_idx+1<len(sys.argv) else ""
        if probe_val=="gui":
            main()
        else:
            try:
                main()
            except Exception:
                import traceback
                location = Path(probe_val).resolve()
                if location.is_relative_to(_profile.LAB):
                    with (location/("fault-"+token()+".txt")).open("x",encoding="utf-8") as log:
                        traceback.print_exc(file=log)
                sys.exit(1)
    else:
        main()
