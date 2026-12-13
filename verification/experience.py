"""Exercise approval boundaries, actual profile persistence, Qt drafts, and local file copy."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
os.environ["QT_QPA_PLATFORM"]="offscreen"
from PySide6.QtWidgets import QApplication
from skynet.assets import Assets
from skynet.classifier import Classifier
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows
from skynet.profile import check,LAB,Profile
from skynet.voice import interruption


def act(c,text):
    q = c.invoke("text",text)
    check(q.get("code")=="action","expected consent "+str(q))
    return c.invoke("approve",q["nonce"])


def delivery(name,port):
    h = Host(name,True,platform=port)
    c = Console(h)
    try:
        # Schedule independently and wait on the later deadline after a cold reopen.
        for body in ("чай","кофе"):
            r = act(c,"напомни через три секунды "+body)
            check(r["status"]=="SUCCEEDED","create")
        items = h.read("LIST_REMINDERS")["value"]
        check(len(items)==2,"queue")
        end = max(r["deadline"] for r in items)
        check(h.profile.inspect()["version"]==3,"queue format")
        h.close()
        try:
            old = Profile(name,desktop=False)
        except ValueError as exc:
            check(str(exc)=="newer_schema","expected version refusal")
        else:
            old.close()
            raise ValueError("unsafe downgrade")
        h = Host(name,platform=port)
        stop = time.monotonic()+7
        while len(h.world.alerts())<2 and time.monotonic()<stop:
            time.sleep(.025)
        actual = h.world.alerts()
        check([body for _,body in actual]==["чай","кофе"] and h.ready()>=end,"real alerts")
        h.admin("ack",actual[0][0])
        h.close()
        h = Host(name,platform=port)
        check(h.world.alerts()==actual[1:],"durable acknowledge")
        h.admin("ack",actual[1][0])
        check(not h.world.alerts(),"no duplicates")
        return [[body for _,body in actual],[actual[1][1]],[]]
    finally:
        h.close()


def temporal(c,now):
    rows = []
    def submit(s):
        r = c.invoke("text",s)
        rows.append([s,r["status"],r.get("code")])
        return r
    def add(s):
        q = submit(s)
        check(q["status"]=="ASK" and c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","accept")
    add("напомни завтра в девять утра купить хлеб")
    add("напомни через двадцать пять минут позвонить")
    add("напомни через час купить хлеб")
    entries = submit("список напоминаний")["value"]
    check([r["deadline"]-now[0] for r in entries]==[1500,3600,90000],"calendar and relative")
    for s in ("отмени напоминание","отмени напоминание про купить хлеб","отмени все напоминания",
              "напомни сегодня в семь отправить текст","напомни через час через пять минут включи музыку",
              "напомни через 31 день кофе","таймер на 1 минуту 2 минуты","таймер на 25 часов",
              "громкость сто десять","не надо записывать звук","он сказал включи захват экрана"):
        check(submit(s)["status"]=="DENIED","negative "+s)
    check(c.host.read("LIST_REMINDERS")["value"]==entries,"no deletion")
    add("отмени напоминание про позвонить")
    add("отмени последнее напоминание")
    check(c.host.read("LIST_REMINDERS")["value"]==entries[2:],"identity")
    q = submit("напомни через две секунды выпить воды")
    now[0] += 3
    check(c.invoke("approve",q["nonce"])["status"]=="DENIED","past consent")
    check(c.host.read("LIST_REMINDERS")["value"]==entries[2:],"expired effect")
    check(submit("таймер на час двадцать три минуты и две секунды")["status"]=="SUCCEEDED","combined")
    check(c.host.read("TIMER_STATUS")["value"]==4982,"seconds")
    check(submit("отмени таймер")["status"]=="SUCCEEDED","undo")
    q = submit("поставь таймер")
    check(c.invoke("text","тридцать семь минут",q["nonce"])["status"]=="SUCCEEDED","reply")
    check(c.host.read("TIMER_STATUS")["value"]==2220,"reply seconds")
    check(submit("отмени таймер")["status"]=="SUCCEEDED","cancel")
    check(parse("звук на сорок два процента").value=="42","level")
    return rows


def interaction(c,now,window):
    def voice(s):
        w = c.invoke("standby")
        return c.invoke("final",w["id"],s)
    check(voice("Скайнет")["status"]=="WAKE","address")
    now[0] += 16
    check(voice("поставь таймер на час")["status"]=="IGNORED","expired wake")
    check(voice("Скайнет")["status"]=="WAKE","address again")
    c.invoke("cancel")
    check(voice("открой блокнот")["status"]=="IGNORED","reset")
    q = voice("Скайнет, открой блокнот")
    c.host.admin("context","work")
    check(c.invoke("review",q["review"])["status"]=="DENIED","new context")
    direct = voice("Скайнет, добавь громкости")
    check("review" in direct and parse(direct["text"]).skill=="VOLUME_UP" and not c.host.pending,
          "grounded command still needs review")
    c.invoke("cancel")
    draft = voice("Скайнет, можно погромче")
    check(draft["status"]=="DRAFT" and draft["suggestion"]=="громче" and "review" not in draft,"draft")
    for negative in ("Скайнет не добавляй громкости","он сказал Скайнет добавь громкости",
                     "Скайнет если нужно то добавь громкости","Скайнетик проверь систему"):
        check(voice(negative)["status"]=="IGNORED","indirect")
    window.send("можно погромче")
    check(window.draft=="громче" and not c.host.pending,"no action")
    window.text.setText("моя строка")
    window.copy_draft()
    check(window.text.text()=="моя строка","no overwrite")
    window.text.clear()
    window.copy_draft()
    check(window.text.text()=="громче" and not c.host.pending and not window.draft,"manual only")
    check(not c.host.platform.language.__class__().draft("можно погромче"),"classifier ablation")
    ticket = c.voice.speaking()
    check(c.invoke("final","expired","открой блокнот")["status"]=="IGNORED","echo")
    check(interruption("Скайнет, замолчи") and not interruption("Скайнет, не замолчи")
          and not interruption("Скайнет открой блокнот"),"interruption")
    c.voice.finished(ticket)
    check(not c.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"no external call")
    return dict(expired=True,reset=True,context=True,draft=window.text.text(),external=0)


def standby(c,window):
    from PySide6.QtCore import QTimer
    from skynet.voice import Endpoint
    rows = []
    voice = c.voice
    for reason in ("cancel","new context","device","target","echo","stale","long","unaddressed","overlap"):
        ticket = voice.arm()
        transcript = "Скайнет открой блокнот"
        end = time.monotonic()
        length = 2
        if reason=="cancel":
            c.invoke("cancel")
        elif reason=="new context":
            c.host.admin("context","home")
        elif reason=="device":
            voice.reset("other")
        elif reason=="target":
            window.port.target = None
        elif reason=="echo":
            voice.speaking()
        elif reason=="stale":
            end -= 2
        elif reason=="long":
            length = 10
        elif reason=="unaddressed":
            transcript = "открой блокнот"
        else:
            voice.arm()
        check(not voice.endpoint(ticket,Endpoint(transcript,end,length)) and not c.host.pending,reason)
        rows.append(reason)
        c.invoke("cancel")
    buttons = []
    for initial,choice in (("моя строка","Отмена"),("","Исправить"),("","Принять")):
        window.text.setText(initial)
        ticket = voice.arm()
        proposal = voice.endpoint(ticket,Endpoint("Скайнет привет",time.monotonic(),1.2))
        check(proposal and "review" in proposal and not c.host.pending,"preview")
        def respond():
            dialog = QApplication.activeModalWidget()
            enabled = {button.text():button for button in dialog.buttons() if button.isEnabled()}
            buttons.append([choice,"Исправить" in enabled,dialog.defaultButton().text()])
            if choice in enabled:
                enabled[choice].click()
            else:
                dialog.reject()
        QTimer.singleShot(0,respond)
        window.accept_transcript(proposal)
        check(window.text.text()==("привет" if choice=="Исправить" else initial),"draft transfer")
        check(c.invoke("review",proposal["review"])["status"]=="DENIED" and not c.host.pending,"reuse")
    check(buttons==[["Отмена",False,"Отмена"],["Исправить",True,"Отмена"],["Принять",True,"Отмена"]]
          and "Здравствуйте" in window.log.toPlainText(),"owner choices")
    check(not c.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"unexpected side effect")
    return dict(blocked=rows,choices=buttons,external=0)


def alert_during_wait(app,assets,uid):
    """Inject a waiting reader and a WAV sink. No recording or playback."""
    from threading import Event
    now = [int(datetime(2026,1,1,10).timestamp())]
    p = Windows(assets,Understanding(),dict(DEFAULTS,spoken=True))
    h = Host("desk-notice-"+uid,True,platform=p,clock=lambda:now[0])
    c = Console(h)
    view = Desktop(c,True)
    events = []
    ended = Event()
    def reader(cancel):
        events.append("listening")
        if cancel.wait(4):
            events.append("released")
            ended.set()
    def sink(text,options,cancel):
        check(ended.is_set() and not c.voice.listener,"capture not released")
        events.append([text,len(view.speech.render(text,options["voice"]))])
        return True
    view.speech.speak = sink
    try:
        for text in ("чай","кофе"):
            check(act(c,"напомни через три секунды "+text)["status"]=="SUCCEEDED","alarm")
        view.audio("address",reader)
        now[0] += 4
        view.poll()
        limit = time.monotonic()+10
        while (view.worker or view.announcements) and time.monotonic()<limit:
            app.processEvents()
            view.poll()
            time.sleep(.025)
        check(events[:2]==["listening","released"] and [t for t,n in events[2:] if n>44]==["чай","кофе"]
              and not view.worker and not c.voice.output,"delivery after capture")
        view.ack()
        check(not h.world.alerts(),"acknowledged")
        return events
    finally:
        view.exit()
        app.processEvents()
        h.close()


def narration(app,assets,uid):
    """Populate real queue, drive Qt, replace only audio output. No online request."""
    import io
    import wave
    from skynet.sound import waveform
    from skynet.responses import spoken_reply
    p = Windows(assets,Understanding(),dict(DEFAULTS,spoken=True))
    now = int(datetime(2026,1,1,9).timestamp())
    host = Host("desk-list-"+uid,True,platform=p,clock=lambda:now)
    c = Console(host)
    view = Desktop(c,True)
    result = []
    def sink(text,options,cancel):
        data = view.speech.render(text,options["voice"])
        result.append(dict(text=text,wave=waveform(data)))
        return True
    view.speech.speak = sink
    try:
        for i in reversed(range(1,21)):
            r = act(c,"напомни через "+str(i)+" минут "+("проверить почту" if i==1 else "чай"))
            check(r["status"]=="SUCCEEDED","queue setup")
        items = host.read("LIST_REMINDERS")["value"]
        view.send("список напоминаний",typed=True)
        limit = time.monotonic()+15
        while view.worker and time.monotonic()<limit:
            app.processEvents()
            time.sleep(.025)
        log = view.log.toPlainText()
        check(not view.worker and not c.voice.output and len(result)==1 and len(items)==20
              and log.count("чай")==19 and log.count("проверить почту")==1
              and items==host.read("LIST_REMINDERS")["value"],"list delivery")
        check(result[0]["text"]=="Всего напоминаний — 20. Первое в списке на 1 января в 09:01:00. проверить почту",
              "wrong summary")
        negative = []
        for label,channels,pcm in (("silent",1,bytes(3200)),("stereo",2,bytes([1])*3200),
                                   ("short",1,bytes([1])*3200)):
            out = io.BytesIO()
            with wave.open(out,"wb") as w:
                w.setparams((channels,2,16000,0,"NONE",""))
                w.writeframes(pcm)
            try:
                waveform(out.getvalue()[:-100] if label=="short" else out.getvalue())
            except ValueError as exc:
                negative.append([label,str(exc)])
        check(negative==[["silent","silent_speech"],["stereo","pcm"],["short","truncated_speech"]],"PCM guards")
        check(spoken_reply(dict(status="DENIED"),"а"*400)=="а"*400 and
              len(spoken_reply(dict(status="DENIED"),"а"*401))<400,"long response")
        return dict(count=len(items),lines=log.count(" · "),delivery=result,negative=negative)
    finally:
        view.exit()
        app.processEvents()
        host.close()


def lessons(app,assets,model,uid):
    """Owner controls, context, corruption, withdrawal and late voice delivery."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    name = "desk-word-"+uid
    p = Windows(assets,Understanding(model),DEFAULTS.copy())
    now = [int(datetime(2026,1,1,9).timestamp())]
    h = Host(name,True,platform=p,clock=lambda:now[0])
    c = Console(h)
    view = Desktop(c,True)
    rows = []
    phrase = "пора устроить перерыв"
    def forbidden(text,value):
        try:
            c.invoke("teach","phrase",text,value)
        except ValueError as exc:
            rows.append([text,value,str(exc)])
        else:
            raise ValueError("unrestricted "+text)
    def ask(yes):
        def choose():
            dialog = QApplication.activeModalWidget()
            dialog.button(QMessageBox.Yes if yes else QMessageBox.No).click()
        QTimer.singleShot(0,choose)
        view.teach_phrase()
    try:
        view.show()
        view.select(2)
        app.processEvents()
        for text in ("открой блокнот","привет","не надо сейчас","если будет время","начни запись экрана",
                     "громче","да","стоп","привет и пока","поставь таймер","рабочая строка!"):
            forbidden(text,"60")
        for value in ("0","86401","OPEN_APP","START_AUDIO_RECORDING","поставь таймер на 60 секунд"):
            forbidden(phrase,value)
        voice = c.voice
        ticket = voice.begin_sample()
        check(not voice.receive(ticket,"открой блокнот",final=True) and
              not voice.accept_local(ticket) and voice.finish_sample(ticket,"открой блокнот")=="открой блокнот"
              and not voice.finish_sample(ticket,phrase),"sample isolation")
        ticket = voice.begin_sample()
        now[0] += 13
        check(not voice.finish_sample(ticket,phrase),"sample timeout")
        ticket = voice.begin_sample()
        h.admin("context","work")
        check(not voice.finish_sample(ticket,phrase),"context invalidation")
        h.admin("context","home")
        q = c.invoke("teach","phrase",phrase,"60")
        check(c.invoke("text","да",q["nonce"])["status"]=="DENIED" and not h.memory.records(),"spoken yes")
        view.audio("sample",lambda cancel:"поприветствуй меня")
        end = time.monotonic()+3
        while view.worker and time.monotonic()<end:
            app.processEvents()
            time.sleep(.01)
        check("Приветствие" in view.lesson_note.text() and not view.meaning.currentData()
              and not h.memory.records(),"model cannot label")
        view.phrase.setText(phrase)
        view.meaning.setCurrentIndex(view.meaning.findData("SET_TIMER"))
        view.duration.setValue(60)
        ask(False)
        check(not h.memory.records() and not h.pending,"cancel")
        ask(True)
        check(view.facts.count()==1 and len(h.memory.records())==1,"owner gesture")
        first = h.memory.records()[0]
        check(first["value"]=="60" and first["name"]==phrase and not h.read("TIMER_STATUS")["value"],"label")
        forbidden(phrase,"GREET")
        h.admin("save")
        q = c.invoke("text",phrase)
        check(q["preview"]["evidence"]==(first["id"],),"evidence")
        h.admin("context","work")
        check(c.invoke("approve",q["nonce"])["status"]=="DENIED"
              and c.invoke("text",phrase)["status"]=="DENIED","cross-context")
        h.admin("context","home")
        h.admin("disable","SET_TIMER")
        check(c.invoke("text",phrase)["status"]=="DENIED","disabled")
        h.admin("enable","SET_TIMER")
        check(c.invoke("text",phrase+" сейчас")["status"]=="DENIED","exact only")
        h.profile.db.execute("UPDATE facts SET value='90'")
        check(c.invoke("text",phrase).get("code")=="evidence","changed duration")
        h.profile.db.execute("UPDATE facts SET value='60'")
        h.profile.db.execute("INSERT INTO facts SELECT 'other',kind,name,'120',context,source,since,version FROM facts")
        check(c.invoke("text",phrase).get("code")=="conflict","conflict")
        h.admin("erase","other")
        q = c.invoke("text",phrase.upper())
        check(q["code"]=="action" and "60 с" in q["preview"]["target"],"normalized")
        h.admin("erase",first["id"])
        check(c.invoke("approve",q["nonce"])["status"]=="DENIED","stale permit")
        h.admin("restore")
        check(not h.memory.records() and c.invoke("text",phrase)["status"]=="DENIED","no revival")
        check(not h.read("TIMER_STATUS")["value"] and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),
              "unexpected operation")
        return dict(refused=rows,context=True,conflict=True,corruption=True,disabled=True,activation=1,
                    stale=True,revived=0,unexpected=0)
    finally:
        view.exit()
        app.processEvents()
        h.close()


def indirect(model):
    """Metamorphic controls only, no estimation of natural speech coverage."""
    groups = json.loads(Path(__file__).with_name("intents.json").read_bytes())["intents"]
    language = Understanding(model)
    rows = []
    prefixes = ("не ","пример ","он сказал ","если будет время ")
    now = int(datetime(2026,1,1,8).timestamp())
    for group in groups:
        for index,text in enumerate(group["examples"]):
            if parse(text,now).skill=="DENY":
                continue
            outcomes = []
            for prefix in prefixes:
                phrase = prefix+text
                result = language.read(phrase,now)
                check(result.skill=="DENY" and not language.suggestion(phrase),"indirect")
                outcomes.append(result.skill)
            rows.append([group["intent"],index,*outcomes])
    return dict(prefixes=prefixes,rows=rows)


def expressions(c):
    checks = []
    for text,skill,value in (("покажи погоду в минске","WEATHER","минске"),
                              ("какая сейчас погода в санкт-петербурге","WEATHER","санкт-петербурге"),
                              ("переключи на прошлую песню","MUSIC_PREV",""),
                              ("прибавь звука","VOLUME_UP",""),("снизь громкость","VOLUME_DOWN",""),
                              ("нажми клавишу таб","PRESS_TAB",""),("останови голосовой ввод","DICTATION_MODE_OFF",""),
                              ("проверь состояние системы","SYSTEM_STATUS","")):
        intent = parse(text)
        check((intent.skill,intent.value)==(skill,value),"grounding")
        checks.append([text,intent.skill,intent.value])
    port = c.host.platform
    for text in ("выключи колонки","погода в другом городе","погода в минске завтра",
                 "не увеличивай громкость","прибавь звук и закрой окно","сделай музыку потише",
                 "убери звук или сделай громче","если холодно покажи погоду","он сказал включи наушники"):
        intent = parse(text)
        check(intent.skill=="DENY" and not port.language.draft(text),"unsafe rewrite "+text)
        checks.append([text,intent.skill,None])
    port.options.update(network=True,city="Minsk")
    try:
        q = c.invoke("text","покажи погоду в витебске")
        check(q["preview"]["target"]=="wttr.in · витебске","place")
        port.options["network"] = False
        check(not c.host.pending[3][4].fresh(),"network revoked")
        c.invoke("cancel")
    finally:
        port.options.update(network=False,city="")
    r = c.invoke("text","проверь состояние системы")
    check(r["status"]=="ANSWER" and "Профиль доступен" in r["value"] and "Vosk" in r["value"],"status")
    return checks


def destinations(c,now,window):
    """No allow path to a device. Replace every effect under test with a tripwire."""
    from unittest.mock import patch
    h = c.host
    port = h.platform
    calls = []
    revoked = []
    invalid = []
    check(not port.options["network"] and not port.options["system"],"start isolated")
    check(c.invoke("text","найди в интернете")["code"]=="network_disabled","disabled query")
    port.options.update(network=True,system=True,recycle=True)
    try:
        # Use fixed synthetic bin metadata. Neither read nor clear the owner's bin.
        with patch("skynet.recycle.observe",return_value=((123,("a","b")),{"a":1,"b":2})), \
             patch("skynet.recycle.enqueue",side_effect=AssertionError("system call")), \
             patch("skynet.win32.console_lock",return_value=((8,9,10),False)), \
             patch("skynet.win32.request_lock",side_effect=AssertionError("system call")):
            for command,grant in (("открой github","network"),("ищи в Google Маяк","network"),
                                  ("найди маяк на ютубе","network"),("заблокируй экран","system"),
                                  ("очисти корзину","recycle")):
                q = c.invoke("text",command)
                check(q.get("code")=="windows","expected preview")
                plan = h.pending[3][4]
                plan.apply = lambda:calls.append("unexpected")
                check(plan.fresh(),"initial permission")
                port.options[grant] = False
                check(not plan.fresh(),"permission remained valid")
                r = c.invoke("approve",q["nonce"])
                check(r.get("code")=="stale_target" and not calls,"revoked effect")
                port.options[grant] = True
                check(c.invoke("approve",q["nonce"])["status"]=="DENIED","old approval")
                revoked.append([plan.skill,r["code"]])

        from skynet.output import OutputDevice,Outputs
        devices = Outputs((OutputDevice("desk A","A"),OutputDevice("desk B","B")),("desk A",)*3)
        with patch("skynet.output.snapshot",return_value=devices),patch("skynet.output.level",
                   return_value=(.1,True)),patch("skynet.output._write") as fake:
            port.options.update(headphones="desk B",speakers="desk A")
            q = c.invoke("text","переключи на наушники")
            check(q.get("code")=="windows" and h.pending[3][4].fresh(),"initial output")
            port.options["headphones"] = "desk C"
            r = c.invoke("approve",q["nonce"])
            check(r.get("code")=="stale_target" and not fake.called,"output change")
            revoked.append(["AUDIO_OUTPUT_HEADPHONES",r["code"]])
            port.options.update(headphones="",speakers="")

        for text in ("найди в интернете тест на ютубе","найди документ не в интернете",
                     "не ищи на youtube","найди мой телефон","найди в гугле "+"х"*161):
            check(c.invoke("text",text)["status"]=="DENIED" and not h.pending,"destination ambiguity")
            invalid.append(text)
        for text in ("да","нет","открой блокнот","запрос","запрос "+"я"*161):
            q = c.invoke("text","найди на ютубе")
            r = c.invoke("text",text,q["nonce"])
            check(r["code"]=="search_reply" and not h.pending,"free input")
            invalid.append(text)
        q = c.invoke("text","поищи в интернете")
        now[0] += 15
        check(c.invoke("text","запрос ветер",q["nonce"])["status"]=="DENIED","expired")
        q = c.invoke("text","ищи в интернете")
        new = c.invoke("text","найди на youtube")
        check(c.invoke("text","запрос ветер",q["nonce"])["status"]=="DENIED","superseded")
        check(c.invoke("text","запрос ветер",new["nonce"])["status"]=="DENIED","consumed")
        q = c.invoke("text","ищи в интернете")
        port.options["network"] = False
        check(c.invoke("text","запрос ветер",q["nonce"])["code"]=="network_disabled","revoked answer")
        port.options["network"] = True
        q = c.invoke("text","найди на ютубе")
        check(c.invoke("approve",q["nonce"])["status"]=="DENIED","question is not authority")
        # A real Qt text path with mandatory refusal in place of its modal decision.
        prompts = []
        with patch.object(window,"confirm",side_effect=lambda text:prompts.append(text) or False):
            window.send("найди в гугле",typed=True)
            check(h.pending and h.pending[2]=="ask_search" and not prompts,"qt follow-up")
            window.send("запрос маяк C# & Go",typed=True)
        check(len(prompts)==1 and "«маяк C# & Go»" in prompts[0] and
              "%D0%BC%D0%B0%D1%8F%D0%BA+C%23+%26+Go" in prompts[0] and not h.pending,"qt consent")
        check(not h.profile.db.execute("SELECT 1 FROM external WHERE skill IN "
              "('OPEN_URL','SEARCH_WEB','SEARCH_YOUTUBE','LOCK_SCREEN','EMPTY_RECYCLE_BIN')").fetchone(),
              "must not arm")
        return dict(revoked=revoked,invalid=invalid,called=calls,prompt=prompts[0],
                    refused=["expiry","replacement","reuse","disabled","approval"])
    finally:
        port.options.update(network=False,system=False,recycle=False)
        c.invoke("cancel")


def scope_trials(c):
    # Traverse the same voice review and Windows plan as Desktop. Never approve a start.
    p = c.host.platform
    commands = [
        ("запиши экран без звука",[True,False,False]),
        ("запиши видео с экрана с микрофоном",[True,True,False]),
        ("начни записывать рабочий стол с системным звуком",[True,False,True]),
        ("сними на видео экран с микрофоном и системным звуком",[True,True,True]),
        ("запиши голос",[False,True,False]),
        ("запиши системный звук",[False,False,True]),
        ("включи аудиозапись с микрофоном и системным звуком",[False,True,True])]
    rows = []
    for mic,loop in ((False,False),(False,True),(True,False),(True,True)):
        p.options.update(capture=True,record_mic=mic,loopback=loop)
        for text,expected in commands:
            ticket = c.invoke("standby")
            transcript = c.invoke("final",ticket["id"],"скайнет "+text)
            check("review" in transcript and not c.host.pending,"voice review")
            proposal = c.invoke("review",transcript["review"])
            actual = None
            if (expected[1] and not mic) or (expected[2] and not loop):
                check(proposal["status"]=="DENIED" and not c.host.pending,"source not granted")
            else:
                check(proposal["code"]=="windows","need consent")
                plan = c.host.pending[3][4]
                actual = plan.state[:3]
                check(actual==expected and plan.caption.count("— да")==sum(expected),"expanded scope")
                c.invoke("cancel")
                check(c.invoke("approve",proposal["nonce"])["status"]=="DENIED","late approval")
            rows.append([text,mic,loop,proposal["status"],actual])
    negative = []
    for text in ("не запиши экран","покажи как записать экран","запиши экран без микрофона",
                 "запиши звук без звука","запиши голос с системным звуком","запиши экран и открой блокнот",
                 "запиши только окно","запиши экран через час","сними на видео звук","пообещай записать экран"):
        response = c.invoke("text",text)
        check(response["status"]=="DENIED" and not c.host.pending and not response.get("suggestion"),"scope")
        negative.append([text,response["status"]])
    return dict(rows=rows,negative=negative)


def recording(c,fixtures):
    p = c.host.platform
    for s in ("начни захват экрана","включи запись системного звука","запусти запись голоса"):
        check(c.invoke("text",s)["status"]=="DENIED","capture by default")
    p.options.update(capture=True,record_mic=True,loopback=True)
    for s,expected in (("включи запись системного звука",[False,False,True]),
                       ("запусти запись голоса",[False,True,False])):
        q = c.invoke("text",s)
        check(q.get("code")=="windows" and c.host.pending[3][4].state[:3]==expected,"source scope")
        c.invoke("cancel")
        check(c.invoke("approve",q["nonce"])["status"]=="DENIED","cancel capture")
    q = c.invoke("text","включи запись системного звука")
    check(q.get("code")=="windows","loopback plan")
    p.options["capture"] = False
    # Inspect the freshness predicate without ever redeeming a recorder permit.
    rejected = not c.host.pending[3][4].fresh()
    c.invoke("cancel")
    check(rejected and not p.recorder.proc,"revoked capture")
    groups = json.loads(Path(__file__).with_name("intents.json").read_bytes())["intents"]
    phrases, = [g["examples"] for g in groups if g["intent"]=="RECORDING_MENTION"]
    mention = []
    for phrase in phrases:
        r = c.invoke("text",phrase)
        check(r["status"] in ("DENIED","ANSWER") and not c.host.pending,"mention")
        mention.append(r["status"])
    check(len(mention)==105 and not p.recorder.proc,"recorder not used")
    scopes = scope_trials(c)
    for phrase in phrases:
        reply = c.invoke("text",phrase)
        check(reply["status"] in ("DENIED","ANSWER") and not c.host.pending,"mention while enabled")
    p.options.update(capture=False,record_mic=False,loopback=False)
    check(not p.recorder.proc,"no recording")
    # Same legacy fixture as build8. Three box labels cannot prove a playable track.
    r = p.recorder
    r.path = c.host.profile.path/("a"*32+".m4a")
    raw = b"".join((12).to_bytes(4,"big")+t+b"test" for t in (b"ftyp",b"moov",b"mdat"))
    with r.path.open("xb") as f:
        f.write(raw)
    from skynet.services import media_receipt
    from skynet.recording import remember,lookup
    def rejected_file(call,reason):
        try:
            call()
        except ValueError as exc:
            check(str(exc)==reason,"unexpected rejection")
            return
        raise AssertionError(reason)
    rejected_file(lambda:remember(c.host.profile,r),"unfinished_recording")
    r.finalized = True
    r.expected = (False,True)
    rejected_file(lambda:media_receipt(p.assets,r.path,r.expected),"recording_decode")
    from skynet.recording import inspect_media
    invalid = []
    for path,video,audio in [(r.path,False,True),(fixtures/"both.mp4",True,False),
                             (fixtures/"video.mp4",True,True),(fixtures/"tone.m4a",True,False)]:
        try:
            inspect_media(p.assets,path,video,audio)
        except ValueError as exc:
            invalid.append(str(exc))
    check(invalid==["recording_decode","recording_streams","recording_streams","recording_mode"],"stream mismatch")
    raw = (fixtures/"tone.m4a").read_bytes()
    r.path = c.host.profile.path/("b"*32+".m4a")
    with r.path.open("xb") as f:
        f.write(raw)
    r.receipt = media_receipt(p.assets,r.path,r.expected)
    verified = r.receipt[1]
    remember(c.host.profile,r)
    p.export_item = r.path.name
    p.export_destination = c.host.profile.path/"other.m4a"
    check(c.invoke("text","сохрани копию записи")["status"]=="DENIED","folder escape")
    p.export_destination = LAB/("exports-"+c.host.profile.path.name)/"test.m4a"
    q = c.invoke("text","сохрани копию записи")
    check(q.get("code")=="windows" and c.invoke("approve",q["nonce"])["status"]=="WAITING","export dispatch")
    check(p.background.transfer and p.background.done.wait(10),"export completion")
    check(c.invoke("collect_background")["status"]=="SUCCEEDED" and not p.background,"export receipt")
    check(p.export_destination.read_bytes()==raw,"copy")
    check(c.invoke("text","сохрани копию записи")["status"]=="DENIED","overwrite")
    with r.path.open("ab") as f:
        f.write(b"changed")
    rejected_file(lambda:lookup(c.host.profile,r.path.name,p.assets),"recording_changed")
    return dict(capture=False,revoked=rejected,mentions=mention,enabled_mentions=len(phrases),
                scopes=scopes,invalid=invalid,changed=True,streams=verified,
                export_sha=hashlib.sha256(raw).hexdigest(),outside=False,overwrite=False)


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.is_relative_to(LAB),"stand")
    uid = sys.argv[2]
    app = QApplication([])
    assets = Assets(directory/"assets")
    model = Classifier(assets.get("nlu").read_bytes())
    p = Windows(assets,Understanding(model),DEFAULTS.copy())
    output = dict(delivery=delivery("desk-due-"+uid,p),alerts=alert_during_wait(app,assets,uid))
    output["narration"] = narration(app,assets,uid)
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from addresses import trials as address_trials,remote_trials,compare_ui
    from form_trials import trials as key_trials
    output["keys"] = key_trials(assets,Understanding(model))
    from overlap import trials as overlap_trials
    output["overlap"] = overlap_trials(app,assets,directory)
    from receipts import trials as receipt_trials
    output["receipts"] = receipt_trials(app,assets,directory)
    from agenda import trials as agenda_trials
    output["agenda"] = agenda_trials(app,assets,directory)
    from revision_trials import trials as revision_trials
    output["revision"] = revision_trials(app,assets,directory)
    from scope_trials import trials as scope_trials
    output["scope"] = scope_trials(app,assets,directory)
    output["responsive"] = compare_ui(app,assets,directory)
    output["remote"] = remote_trials(app,assets,uid)
    output["addresses"] = address_trials(assets,uid)
    from recycle_trials import trials as recycle_trials
    output["recycle"] = recycle_trials(app,assets,directory)
    from snapshot_trials import trials as snapshot_trials
    output["snapshots"] = snapshot_trials(app,assets,directory)
    from launch_wait import trials as launch_trials
    output["launch_wait"] = launch_trials(app,assets,directory)
    from player_wait import trials as player_trials
    output["player_wait"] = player_trials(app,assets,directory)
    from console_trials import trials as console_trials
    output["console"] = console_trials(app,assets,directory)
    from personal import trials as personal_trials
    output["personal"] = personal_trials(app,assets,model,uid)
    from example_trials import trials as example_trials
    output["examples"] = example_trials(app,assets,directory)
    from turns import trials as turn_trials
    output["turns"] = turn_trials(assets,uid,directory)
    from output_trials import trials as output_trials
    output["outputs"] = output_trials(assets,uid)
    from recording_trials import trials
    output["exports"] = trials(assets,directory/"generated-media",uid)
    from copy_trials import trials as copy_trials
    output["copy"] = copy_trials(app,assets,directory)
    output["lessons"] = lessons(app,assets,model,uid)
    output["indirect"] = indirect(model)
    now = [int(datetime(2026,1,1,8).timestamp())]
    h = Host("desk-ex-"+uid,True,clock=lambda:now[0],platform=p)
    try:
        c = Console(h)
        window = Desktop(c,True)
        window.show()
        app.processEvents()
        try:
            output["temporal"] = temporal(c,now)
            output["interaction"] = interaction(c,now,window)
            output["standby"] = standby(c,window)
            output["expressions"] = expressions(c)
            output["recording"] = recording(c,directory/"generated-media")
            output["destinations"] = destinations(c,now,window)
        finally:
            window.exit()
            app.processEvents()
            check(not window.isVisible(),"exit")
    finally:
        h.close()
    report = directory/("experience-"+uid+".json")
    with report.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(output,f,indent=2,ensure_ascii=False)
    print(report)


if __name__=="__main__":
    main()
