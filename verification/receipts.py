"""Cross-channel checks with disposable Windows profiles. Never approve a Windows effect."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import sys
import threading

from skynet.assets import Assets
from skynet.desk import Desktop,DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token,transaction

START = 1767250800


def opened(assets,name,now,create=False,**options):
    port = Windows(assets,Understanding(),dict(DEFAULTS,network=True))
    def forbidden(*args,**kwargs):
        raise AssertionError("Windows dispatch forbidden")
    port.execute = forbidden
    return Host(name,create,platform=port,clock=lambda:now[0],**options)


def seed(c,both=False):
    for text in (["три секунды чай","пять секунд кофе"] if both else ["три секунды чай"]):
        q = c.invoke("text","напомни через "+text)
        check(q.get("code")=="action" and c.invoke("approve",q["nonce"])["status"]=="SUCCEEDED","fixture")


def trial(app,assets):
    now = [START]
    with closing(opened(assets,"desk-read-"+token(),now,True)) as h:
        c = Console(h)
        seed(c)
        view = Desktop(c,True)
        view.poller.stop()
        try:
            view.send("поставь таймер на пять",typed=True)
            now[0] += 4
            view.poll()
            view.ack()
            kept = bool(h.pending)
            view.send("минут",typed=True)
            return [kept,len(h.world.alerts()),h.read("TIMER_STATUS")["value"]]
        finally:
            view.exit()
            app.processEvents()


def questions(assets):
    rows = []
    for phrase,answer in [("поставь таймер на пять","минут"),("поставь таймер","пять минут"),
                          ("открой сайт","ютуб"),("найди в гугле","запрос маяк")]:
        now = [START]
        with closing(opened(assets,"desk-q-"+token(),now,True)) as h:
            c = Console(h)
            seed(c,True)
            q = c.invoke("text",phrase)
            before = h.pending
            w = c.invoke("listen")
            proposal = c.invoke("final",w["id"],answer)
            now[0] += 6
            for r in h.world.notices():
                h.mark_read((r,))
            check(h.pending[:4]==before[:4] and h.pending[4]==before[4]+2 and h.pending[5]==before[5],
                  "question was replaced")
            result = c.invoke("review",proposal["review"])
            repeat = c.invoke("review",proposal["review"])
            check(not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"external effect")
            rows.append([q["code"],result["status"],result["code"],repeat["code"],h.read("TIMER_STATUS")["value"]])
            c.invoke("cancel")
    return rows


def guards(assets):
    rows = []
    for case in ("expiry","revision","change","timer","replace","windows","action","learn","duplicate","forged"):
        now = [START]
        with closing(opened(assets,"desk-deny-"+token(),now,True)) as h:
            c = Console(h)
            if case!="timer":
                seed(c)
            if case in ("timer","replace"):
                duration = "три секунды" if case=="timer" else "две минуты"
                check(c.invoke("text","поставь таймер на "+duration)["status"]=="SUCCEEDED","initial timer")
            phrase = dict(replace="поставь таймер на минуту",windows="открой ютуб",
                          action="отмени напоминание").get(case,"поставь таймер на пять")
            q = c.invoke("teach","duration","чай","3") if case=="learn" else c.invoke("text",phrase)
            check(q.get("code") in ("ask_unit","replace","windows","action","learn"),"guard setup "+case)
            before = h.world.reader.read()
            now[0] += 4
            rows_to_ack = h.world.notices()
            if case=="revision":
                with transaction(h.profile.db):
                    h.profile.bump()
            if case=="expiry":
                now[0] = q["until"]
            if case=="change":
                # Fault injection into the isolated world. A receipt must not reissue the snapshot.
                from skynet.profile import connect
                with closing(connect(h.world.reader.path)) as db:
                    db.execute("UPDATE world SET revision=revision+1")
            if case in ("duplicate","forged"):
                bad = rows_to_ack*2 if case=="duplicate" else (replace(rows_to_ack[0],body="другой"),)
                try:
                    h.mark_read(bad)
                except ValueError:
                    check(h.world.notices()==rows_to_ack,"partial receipt")
                else:
                    raise AssertionError("unbound selection")
            else:
                h.mark_read(rows_to_ack)
            result = (c.invoke("text","минут",q["nonce"]) if q["code"]=="ask_unit" else
                      c.invoke("approve",q["nonce"]))
            check(result["status"]=="DENIED" and h.world.reader.read()==before and
                  not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"authorization "+case)
            rows.append([case,q["code"],result["code"]])
    return rows


def competition(app,assets):
    now = [START]
    with closing(opened(assets,"desk-race-"+token(),now,True)) as h:
        c = Console(h)
        seed(c,True)
        view = Desktop(c,True)
        view.poller.stop()
        try:
            now[0] += 4
            view.poll()
            view.read_all.pressed.emit()
            now[0] += 2
            view.poll()
            view.read_all.clicked.emit()
            [(_,body)] = h.world.alerts()
            check(body=="кофе","new arrival marked")
            selection = tuple(r for r in h.world.notices() if r.status=="due")
            stale = h.draft_removal(selection[0])
            barrier = threading.Barrier(6)
            def mark(_):
                barrier.wait(timeout=10)
                try:
                    h.mark_read(selection)
                    return "verified"
                except ValueError as exc:
                    return str(exc)
            with ThreadPoolExecutor(max_workers=6) as pool:
                results = sorted(pool.map(mark,range(6)))
            failed = c.invoke("approve",stale["nonce"])
            check(failed["status"]=="DENIED" and not h.world.alerts() and
                  len(h.read("LIST_REMINDERS")["value"])==2,"stale removal")
            return [body,results,failed["code"]]
        finally:
            view.exit()
            app.processEvents()


def child(path,name,phase):
    def cut(step):
        if step==phase:
            os._exit(85 if step=="receipts_staged" else 86)
    with closing(opened(Assets(path),name,[START+6],step=cut)) as h:
        h.mark_read(h.world.notices())
    raise AssertionError("missed receipt phase")


def cuts(assets,directory):
    observations = []
    code = """
import sys
from pathlib import Path
sys.path[:0] = sys.argv[1:4]
from receipts import child
child(Path(sys.argv[4]),sys.argv[5],sys.argv[6])
"""
    root = Path(__file__).resolve().parents[1]
    for phase in ("receipts_staged","receipts_committed"):
        name = "desk-cut-"+token()
        with closing(opened(assets,name,[START],True)) as h:
            seed(Console(h),True)
            snapshot = h.world.snapshot()
        result = subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",code,root/"src",root/"verification",
                                 directory/"deps",directory/"assets",name,phase],timeout=30)
        with closing(opened(assets,name,[START+6])) as h:
            check(snapshot==h.world.snapshot() and not h.world.pending(),"changed after exit")
            observations.append([phase,result.returncode,[r.status for r in h.world.notices()]])
    return observations


def trials(app,assets,directory):
    from addresses import pinned_ui
    base = "7f8aabad0e409e4aaa6d51aa8aba356dd5cd58e8"
    old = pinned_ui(directory,base,"receipts")
    current = trial(app,assets)
    check(old==[False,0,0] and current==[True,0,300],"inbox comparison")
    return dict(base=base,previous=old,current=current,questions=questions(assets),guards=guards(assets),
                competition=competition(app,assets),cuts=cuts(assets,directory))
