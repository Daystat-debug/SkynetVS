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
from skynet.profile import check,LAB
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
            old = Host(name)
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
    draft = voice("Скайнет, добавь громкости")
    check(draft["status"]=="DRAFT" and draft["suggestion"]=="громче" and "review" not in draft,"draft")
    for negative in ("Скайнет не добавляй громкости","он сказал Скайнет добавь громкости",
                     "Скайнет если нужно то добавь громкости","Скайнетик проверь систему"):
        check(voice(negative)["status"]=="IGNORED","indirect")
    window.send("добавь громкости")
    check(window.draft=="громче" and not c.host.pending,"no action")
    window.text.setText("моя строка")
    window.copy_draft()
    check(window.text.text()=="моя строка","no overwrite")
    window.text.clear()
    window.copy_draft()
    check(window.text.text()=="громче" and not c.host.pending and not window.draft,"manual only")
    check(not c.host.platform.language.__class__().draft("добавь громкости"),"classifier ablation")
    ticket = c.voice.speaking()
    check(c.invoke("final","expired","открой блокнот")["status"]=="IGNORED","echo")
    check(interruption("Скайнет, замолчи") and not interruption("Скайнет, не замолчи")
          and not interruption("Скайнет открой блокнот"),"interruption")
    c.voice.finished(ticket)
    check(not c.host.profile.db.execute("SELECT 1 FROM external").fetchone(),"no external call")
    return dict(expired=True,reset=True,context=True,draft=window.text.text(),external=0)


def recording(c):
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
    # Container-shaped fixture only. Neither media nor a successful live recording.
    r = p.recorder
    r.path = c.host.profile.path/("a"*32+".m4a")
    raw = b"".join((12).to_bytes(4,"big")+t+b"test" for t in (b"ftyp",b"moov",b"mdat"))
    with r.path.open("xb") as f:
        f.write(raw)
    check(not r.complete(),"never finalized")
    r.finalized = True
    p.export_destination = c.host.profile.path/"other.m4a"
    check(c.invoke("text","сохрани копию записи")["status"]=="DENIED","folder escape")
    p.export_destination = LAB/("exports-"+c.host.profile.path.name)/"test.m4a"
    q = c.invoke("text","сохрани копию записи")
    check(q.get("code")=="windows" and c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","export")
    check(p.export_destination.read_bytes()==raw,"copy")
    check(c.invoke("text","сохрани копию записи")["status"]=="DENIED","overwrite")
    return dict(capture=False,revoked=rejected,mentions=mention,export_sha=hashlib.sha256(raw).hexdigest(),outside=False,overwrite=False)


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.is_relative_to(LAB),"stand")
    uid = sys.argv[2]
    app = QApplication([])
    assets = Assets(directory/"assets")
    model = Classifier(assets.get("nlu").read_bytes())
    p = Windows(assets,Understanding(model),DEFAULTS.copy())
    output = dict(delivery=delivery("desk-due-"+uid,p))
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
            output["recording"] = recording(c)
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
