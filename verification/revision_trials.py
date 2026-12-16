"""Bound answer edits and competing readings. No microphone, transport or OS actions."""
from contextlib import closing
from hashlib import sha256
import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog,QLabel,QLineEdit,QMessageBox,QPushButton

from agenda import fixture,add,START,PROMPT
from skynet.desk import Desktop
from skynet.interface import Console
from skynet.language import parse
from skynet.profile import check


def offer(c,question,raw):
    c.invoke("cancel")
    c.invoke("text",question)
    check(c.host.pending,"missing question")
    return c.invoke("final",c.invoke("listen")["id"],raw)["review"]


def trial(app,assets):
    """Run the same manual correction in build29 and in the candidate."""
    h = fixture(assets,[START])
    c = Console(h)
    view = Desktop(c,True)
    view.poller.stop()
    try:
        view.show()
        uid = offer(c,"поставь таймер на пять","секунд")
        observed = []
        def edit():
            box = app.activeModalWidget()
            if isinstance(box,QMessageBox):
                observed.append("composer")
                next(b for b in box.buttons() if b.text()=="Исправить").click()
            elif isinstance(box,QDialog):
                observed.append("bound")
                box.findChild(QLineEdit).setText("минут")
                next(b for b in box.findChildren(QPushButton) if b.text()=="Принять ответ").click()
        QTimer.singleShot(0,edit)
        view.accept_transcript(dict(text="секунд",review=uid))
        if view.text.text()=="секунд":
            view.text.setText("минут")
            view.submit()
        timer = h.world.reader.read()
        return [observed,timer.generation,h.read("TIMER_STATUS")["value"],
                c.invoke("review",uid)["code"],bool(h.pending)]
    finally:
        view.exit()
        app.processEvents()
        h.close()


def cases(app,assets):
    """Each edit has a separate permit. Inspect the final dialog and always decline it."""
    from skynet.responses import answer_hint
    h = fixture(assets,[START])
    h.platform.options["network"] = True
    c = Console(h)
    view = Desktop(c,True)
    view.poller.stop()
    rows = []
    try:
        view.show()
        add(c)
        before = h.world.snapshot()
        for question,raw,edit,expected in [
                (PROMPT,"номер один","номер два","02.01.2026"),
                ("найди в интернете","запрос окна","запрос двери","«двери»"),
                ("найди на ютубе","запрос звуки","запрос волны","«волны»"),
                ("открой приложение","блокнот","калькулятор","калькулятор")]:
            view.text.setText("черновик")
            uid = offer(c,question,raw)
            slot = c.voice.inspect_review(uid)[1]
            row = [slot[0],raw,edit]
            def decline():
                box = app.activeModalWidget()
                if isinstance(box,QMessageBox) and box.parent() is view:
                    row.append(expected in box.text() and box.defaultButton()==box.button(QMessageBox.No))
                    box.button(QMessageBox.No).click()
            def amend():
                box = app.activeModalWidget()
                if type(box) is not QDialog:
                    if box:
                        box.reject()
                    return
                field = box.findChild(QLineEdit)
                label = box.findChild(QLabel,"active")
                submit = next(b for b in box.findChildren(QPushButton) if b.text()=="Принять ответ")
                row.append(label.text())
                field.setText("включи музыку")
                row.append(submit.isEnabled())
                field.setText(edit)
                row.append(label.text())
                if submit.isEnabled():
                    if question!="открой приложение":
                        QTimer.singleShot(0,decline)
                    submit.click()
                else:
                    box.reject()
            QTimer.singleShot(0,amend)
            view.accept_transcript(dict(text=raw,review=uid))
            if question=="открой приложение":
                job = h.platform.background
                check(job and job.launch and job.preparing and not h.pending and job.done.wait(7),
                      "edit prepares only")
                QTimer.singleShot(0,decline)
                view.poll()
            check(row[3:]==[answer_hint(slot,raw),False,answer_hint(slot,edit),True]
                  and view.text.text()=="черновик" and not h.pending and before==h.world.snapshot()
                  and not c.voice.preview and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),
                  "bound edit "+question)
            rows.append(row)
        uid = offer(c,"поставь таймер","семь минут")
        corrected = c.invoke("review_answer",uid,"две минуты")
        check(corrected["status"]=="SUCCEEDED" and h.read("TIMER_STATUS")["value"]==120,"duration")
        uid = offer(c,"поставь таймер на три","минут")
        replace = c.invoke("review_answer",uid,"часа")
        check(replace["code"]=="replace" and replace["preview"]["seconds"]==10800
              and h.read("TIMER_STATUS")["value"]==120,"replacement requires permit")
        c.invoke("cancel")
        uid = offer(c,"установи громкость","сорок")
        volume = answer_hint(c.voice.inspect_review(uid)[1],"пять")
        check(volume=="Громкость · 5%","volume display")
        c.invoke("cancel")
        return dict(dialogs=rows,duration=120,replace=replace["preview"]["seconds"],volume=volume)
    finally:
        view.exit()
        app.processEvents()
        h.close()


def guards(assets):
    now = [START]
    results = []
    with closing(fixture(assets,now)) as h:
        c = Console(h)
        for case in ("expiry","cancel","epoch","device","generation","playback","next","forged",
                     "standalone","command","empty","overflow","control","disable","question"):
            uid = offer(c,"поставь таймер на пять","секунд")
            text = "минут"
            if case=="expiry":
                now[0] += 12
            elif case=="cancel":
                c.invoke("cancel")
            elif case=="epoch":
                c.invoke("context","home")
            elif case=="device":
                c.voice.reset("other")
            elif case=="generation":
                h.platform.target = None
            elif case=="playback":
                c.voice.speaking()
            elif case=="next":
                c.invoke("listen")
            elif case=="forged":
                orig_uid = uid
                uid += "x"
            elif case=="standalone":
                c.invoke("cancel")
                uid = c.invoke("final",c.invoke("listen")["id"],"привет")["review"]
                text = "поставь таймер на пять минут"
            elif case=="command":
                text = "поставь таймер на пять минут"
            elif case=="empty":
                text = " "
            elif case=="overflow":
                text = "я"*257
            elif case=="control":
                text = "минут\n"
            elif case=="disable":
                c.invoke("disable","SET_TIMER")
                c.invoke("enable","SET_TIMER")
            else:
                h.ask("ask_duration","other",{})
            r = c.invoke("review_answer",uid,text)
            # R41: a forged review id must not consume or clear a newer preview.
            preview_ok = (bool(c.voice.preview) and c.voice.preview[0]==orig_uid) if case=="forged" else (not c.voice.preview)
            check(r["status"]=="DENIED" and preview_ok and not h.world.reader.read().generation
                  and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),case)
            results.append([case,r["code"]])
    return results


REQUESTS = [
    "отмени напоминание про чай","отмени напоминание про хлеб","покажи напоминания про чай",
    "найди напоминание про обед","найди в интернете адрес музея","найди в интернете билеты в орел",
    "найди на ютубе белый шум","найди на ютубе русский язык","таймер на шесть минут",
    "таймер на десять минут","таймер на семь секунд","таймер на пять минут",
    "поставь громкость на тридцать процентов","поставь громкость на шестьдесят процентов",
    "открой сайт яндекс","открой папку документы"]
CONTROLS = [
    "не отмени напоминание про чай","отмени напоминание про хлеб или чай","не ищи в интернете адрес музея",
    "не открывай сайт яндекс","он сказал таймер на пять минут","таймер на пять или шесть минут",
    "не включай звук","не показывай напоминания про чай"]


def readings(speech,frames):
    """Offer the same consumed endpoint, without a post-endpoint tail, to both decoders."""
    import vosk
    used = []
    def chunks():
        for i in range(0,len(frames),1600):
            used.append(frames[i:i+1600])
            yield used[-1]
    first = speech.utterance(chunks())
    rec = vosk.KaldiRecognizer(speech.model,16000)
    rec.SetMaxAlternatives(8)
    for i,chunk in enumerate(used):
        if rec.AcceptWaveform(chunk):
            if i+1==len(used):
                return first,[a["text"].strip() for a in json.loads(rec.Result())["alternatives"] if a.get("text")]
            break
    return first,[]


def audio(assets):
    from skynet.sound import Speech
    from skynet.voice import pcm
    speech = Speech(assets)
    speech.load("small")
    rows = []
    for group,stimuli in [("request",REQUESTS),("guard",CONTROLS)]:
        for text in stimuli:
            goal = parse(text)
            check((goal.skill=="DENY")== (group=="guard"),"written reference")
            for voice in ("irina","pavel"):
                wave = speech.render(text,voice,100)
                first,options = readings(speech,pcm(wave)+bytes(64000))
                top = parse(first)
                valid = {parse(o) for o in options if parse(o).skill!="DENY"}
                state = "ok" if top==goal else "miss" if top.skill=="DENY" else "wrong"
                conflict = top.skill!="DENY" and bool(valid-{top})
                rows.append(dict(group=group,text=text,voice=voice,wav=sha256(wave).hexdigest(),
                                 first=first,options=options,state=state,conflict=conflict,available=goal in valid))
    return rows


def trials(app,assets,directory):
    from addresses import pinned_ui
    base = "eac72bf069841d024fc8ea57c0a48cc29912f1bb"
    return dict(base=base,previous=pinned_ui(directory,base,"revision"),current=trial(app,assets),
                cases=cases(app,assets),guards=guards(assets),audio=audio(assets))
