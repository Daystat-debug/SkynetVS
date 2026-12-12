"""Frozen comparison and destructive-choice controls on disposable reminder queues only."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import tempfile

from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding,parse
from skynet.native import Windows
from skynet.profile import check,connect,token
from skynet.responses import spoken_reply

START = 1767250800
CREATE = ["завтра в девять утра купить хлеб","через два часа купить чай","через час купить хлеб"]
PROMPT = "отмени напоминание про хлеб"
REQUESTS = ["отмени напоминание про чай","отмени напоминание про купить чай",PROMPT,
            "отмени напоминание про купить хлеб","найди напоминание про чай","какие напоминания на завтра",
            "покажи напоминания про хлеб","покажи напоминания","выбери второе",
            "отмени напоминание про ай","отмени напоминание на завтра про хлеб",
            "покажи напоминания на сегодня про хлеб","покажи напоминания на послезавтра"]


def fixture(assets,now):
    port = Windows(assets,Understanding(),DEFAULTS.copy())
    def forbidden(*args,**kwargs):
        raise AssertionError("Windows dispatch")
    port.execute = forbidden
    return Host("desk-find-"+token(),True,platform=port,clock=lambda:now[0])


def add(c,rows=CREATE):
    for text in rows:
        q = c.invoke("text","напомни "+text)
        check(q.get("code")=="action" and c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","fixture")


def outcome(r):
    if r.get("code")=="action":
        return ["preview",r["preview"]["target"]["deadline"]-START]
    if "followup" in r:
        return ["choice",[row["deadline"]-START for row in r["followup"]["preview"]]]
    if r.get("skill")=="LIST_REMINDERS":
        return ["list",[row["deadline"]-START for row in r["value"]]]
    return [r["status"],r.get("code")]


def trial(app,assets):
    with closing(fixture(assets,[START])) as h:
        c = Console(h)
        add(c)
        before = h.world.snapshot()
        rows = []
        for phrase in REQUESTS:
            rows.append([phrase,*outcome(c.invoke("text",phrase))])
            c.invoke("cancel")
        check(h.world.snapshot()==before,"comparison effect")
        return rows


def legacy(directory):
    from migration import historical,REV,WRITER
    with tempfile.TemporaryDirectory(dir=directory) as work:
        repo = historical(Path(work))(Path(work)/"data/reminders.json")
        for i,(after,title) in enumerate([(82800,"купить хлеб"),(7200,"купить чай"),(3600,"купить хлеб")]):
            repo.add(text=title,due_at_epoch=START+after,created_at_epoch=START+i)
        rows = [[query,[int(r.due_at_epoch)-START for r in repo.search_text(query)]]
                for query in ("чай","купить чай","хлеб","купить хлеб","ай","купить","кофе")]
        return dict(revision=REV,writer=WRITER,rows=rows)


def guards(assets):
    rows = []
    for case in ("expiry","explicit","context","generation","snapshot","approval","timer","disabled","after"):
        now = [START]
        with closing(fixture(assets,now)) as h:
            c = Console(h)
            add(c)
            if case=="timer":
                check(c.invoke("text","поставь таймер на три секунды")["status"]=="SUCCEEDED","timer")
            before = h.world.snapshot()
            q = c.invoke("text",PROMPT)
            check(q.get("code")=="ambiguous_reminder" and "nonce" not in q,"no grant")
            follow = q["followup"]
            uid = follow["nonce"]
            if case=="expiry":
                now[0] = follow["until"]
            elif case=="explicit":
                c.invoke("cancel")
            elif case=="context":
                c.invoke("context","work")
            elif case=="generation":
                h.platform.generation += 1
            elif case=="snapshot":
                # Artificially advance just the queue revision, leaving the same visible rows.
                with closing(connect(h.world.reader.path)) as db:
                    db.execute("UPDATE world SET revision=revision+1")
            elif case=="disabled":
                c.invoke("disable","CANCEL_REMINDER")
            elif case=="timer":
                now[0] += 4
                c.invoke("ack",h.world.alerts()[0][0])
            if case=="approval":
                r = c.invoke("approve",uid)
            else:
                r = c.invoke("text","номер два",uid)
                if case=="after":
                    check(r["code"]=="action","grant setup")
                    now[0] = r["until"]
                    r = c.invoke("approve",r["nonce"])
            check(r["status"]=="DENIED" and h.world.snapshot()[2]==before[2],"unexpected grant "+case)
            rows.append([case,r["code"]])
    return rows


def selection(assets):
    with closing(fixture(assets,[START])) as h:
        c = Console(h)
        add(c)
        before = h.world.snapshot()
        rejected = []
        for text in ("да","нет","не второе","второе или первое","номер два и три","открой сайт","отмени таймер",
                     "все","вместо первого второе","номер три","пример номер два","номер ноль","номер 02",
                     "он сказал второе","если можно второе","id:2"):
            q = c.invoke("text",PROMPT)
            r = c.invoke("text",text,q["followup"]["nonce"])
            check(r.get("code")=="reminder_reply" and not h.pending,"unbound answer")
            rejected.append([text,r["code"]])
        positive = []
        for text,after in [("номер один",3600),("2",82800),("второе",82800),("сегодня",3600),("завтра",82800)]:
            q = c.invoke("text",PROMPT)
            reply = c.invoke("text",text,q["followup"]["nonce"])
            check(outcome(reply)==["preview",after],"order")
            c.invoke("cancel")
            check(c.invoke("approve",reply["nonce"])["code"]=="stale","revoked")
            positive.append([text,after])
        check(before==h.world.snapshot(),"selection only")
        add(c,["через три часа купить хлеб","через четыре часа купить хлеб"])
        broad = c.invoke("text",PROMPT)
        check(broad.get("code")=="ambiguous_reminder" and not h.pending,"no hidden truncation")
        return dict(positive=positive,rejected=rejected,limit=len(h.world.notices())-1)


def audio(assets):
    from skynet.sound import Speech,waveform
    from skynet.voice import pcm
    speech = Speech(assets)
    speech.load("small")
    cases = [
        ("Отмени напоминание про хлеб","command",["choice",[3600,82800]]),
        ("Номер два","reply",["preview",7200]),
        ("Второе","reply",["preview",7200]),
        ("Номер один","reply",["preview",3600]),
        ("Первое","reply",["preview",3600]),
        ("Отмени напоминание про чай","command",["preview",7200]),
        ("Какие напоминания на завтра","command",["list",[82800]]),
        ("Покажи напоминания про хлеб","command",["list",[3600,82800]]),
        ("Не отменяй напоминание про чай","command",["DENIED","unsupported"]),
        ("Не второе","reply",["DENIED","reminder_reply"]),
        ("Номер два или один","reply",["DENIED","reminder_reply"]),
        ("Выбери третье","reply",["preview",82800]),
        ("Отмени напоминание на завтра про хлеб","command",["preview",82800])]
    with closing(fixture(assets,[START])) as h:
        c = Console(h)
        add(c)
        add(c,["через три часа обзвонить врачей"])
        before = h.world.snapshot()
        def proposal(text,kind):
            uid = ""
            if kind=="reply":
                question = c.invoke("text","отмени напоминание про купить")
                uid = question["followup"]["nonce"]
            elif parse(text,START).skill not in {"CANCEL_REMINDER","LIST_REMINDERS","DENY"}:
                return ["wrong_intent",parse(text,START).skill]
            r = c.invoke("text",text,uid)
            c.invoke("cancel")
            return outcome(r)
        question = c.invoke("text",PROMPT)
        compact = spoken_reply(question,question["message"])
        verbose = "Какое отменить? Первое 01.01 в 11:00. купить хлеб. Второе 02.01 в 09:00. купить хлеб."
        c.invoke("cancel")
        durations = []
        rows = []
        for voice in ("irina","pavel"):
            for phrase,speed in [(verbose,100),(compact,100),(compact,70)]:
                wav = speech.render(phrase,voice,speed)
                durations.append([voice,speed,phrase,sha256(wav).hexdigest(),waveform(wav)])
            for text,kind,goal in cases:
                check(proposal(text,kind)==goal,"written reference "+text)
                wav = speech.render(text,voice,100)
                raw = speech.transcribe(pcm(wav))
                actual = proposal(raw,kind)
                check(actual==goal or actual[0]=="DENIED","incorrect target "+str(actual))
                rows.append([voice,text,kind,goal,sha256(wav).hexdigest(),raw,actual])
        check(before==h.world.snapshot() and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"audio effects")
        return dict(rows=rows,durations=durations)


def trials(app,assets,directory):
    from addresses import pinned_ui
    base = "a47321b90712e8c2d2256fffcd9fcf66c7b78a5a"
    return dict(base=base,previous=pinned_ui(directory,base,"agenda"),current=trial(app,assets),
                old=legacy(directory),guards=guards(assets),selection=selection(assets),audio=audio(assets))
