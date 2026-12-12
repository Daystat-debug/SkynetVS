"""Faults in manual settlement. Loaded only by the stand, never by Desktop."""
from contextlib import closing
from multiprocessing import get_context
import os
import time

from skynet.assets import Assets
from skynet.desk import DEFAULTS
from skynet.host import Host
from skynet.interface import Console
from skynet.kernel.coordinator import digest
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,connect,token

TEXT = "напомни через час встреча"
CLOSED = "REVIEWED_UNCHANGED"


def open_queue(name,assets,create=False,**options):
    return Host(name,create,platform=Windows(assets,Understanding(),DEFAULTS.copy()),**options)


def interrupted(assets,prior=False,point="armed"):
    name = "desk-check-"+token()
    def stop(place):
        if place==point:
            raise OSError("test interruption")
    with closing(open_queue(name,assets,True)) as h:
        if prior:
            q = h.submit(h.event("напомни через час чай"))
            check(h.confirm(q["nonce"])["status"]=="SUCCEEDED","prior")
        h.world.step = stop
        q = h.submit(h.event(TEXT,uid="original"))
        check(q["code"]=="action","fixture consent")
        result = h.confirm(q["nonce"])
        check(result["status"]=="UNKNOWN" and h.closed==(point=="armed") and
              result["code"]==("storage" if point=="armed" else "executor_exception"),"cut")
    return name


def receipt(h,op,expected):
    row = h.profile.db.execute("SELECT * FROM queue_reviews WHERE id=?",(op,)).fetchone()
    original = h.profile.db.execute("SELECT * FROM certainty WHERE id=?",(op,)).fetchone()
    check(original["status"]==CLOSED and row["prior_status"]=="UNKNOWN" and row["expected"]==original["ticket"]
          and row["observed"]==digest(expected) and row["revision"]==expected[0] and row["reviewed_at"]>0,
          "review receipt")
    check(not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"external effects")
    return [row["prior_status"],original["status"]]


def crash(name,path,point):
    def cut(phase):
        if phase==point:
            os._exit(87 if phase=="review_staged" else 88)
    with closing(open_queue(name,Assets(path),step=cut)) as h:
        h.close_queue_review(h.review_queue()["key"])
    raise AssertionError("missed stop")


def boundaries(assets):
    rows = []
    for phase in ("review_staged","review_committed"):
        name = interrupted(assets)
        with closing(open_queue(name,assets)) as h:
            op = h.world.pending()["id"]
            original = h.world.snapshot()
        child = get_context("spawn").Process(target=crash,args=(name,assets.root,phase))
        child.start()
        child.join(30)
        if child.is_alive():
            child.terminate()
            child.join(10)
            raise AssertionError("timeout settling")
        check(child.exitcode==(87 if phase=="review_staged" else 88),"crash boundary")
        with closing(open_queue(name,assets)) as h:
            pending = bool(h.world.pending())
            check(pending==(phase=="review_staged") and h.world.snapshot()==original,"atomic settlement")
            if pending:
                check(h.close_queue_review(h.review_queue()["key"]),"manual retry")
            history = receipt(h,op,original)
            check(h.submit(h.event(TEXT,uid="original"))["code"]=="consumed","repeated after crash")
            q = h.submit(h.event(TEXT))
            check(q.get("code")=="action" and h.confirm(q["nonce"])["status"]=="SUCCEEDED" and
                  len(h.read("LIST_REMINDERS")["value"])==1,"new request needs consent")
            rows.append([phase,child.exitcode,pending,history])
    return rows


def guards(assets):
    refused = []
    def reject(label,fn):
        try:
            if fn():
                raise AssertionError(label)
        except ValueError:
            pass
        refused.append(label)
    name = interrupted(assets,True)
    now = [int(time.time())]
    with closing(open_queue(name,assets,clock=lambda:now[0])) as h:
        def key():
            return h.review_queue()["key"]
        k = key()
        reject("wrong",lambda:h.close_queue_review("no"))
        reject("spent",lambda:h.close_queue_review(k))
        k = key()
        h.cancel()
        reject("cancel",lambda:h.close_queue_review(k))
        k = key()
        check(h.confirm(k)["status"]=="DENIED","ordinary approval")
        reject("approve",lambda:h.close_queue_review(k))
        k = key()
        h.admin("context","work")
        reject("context",lambda:h.close_queue_review(k))
        k = key()
        now[0]+=60
        reject("time",lambda:h.close_queue_review(k))
        now[0]-=60
        k = key()
        h.submit(h.event("да"))
        reject("text",lambda:h.close_queue_review(k))
        k = key()
        c = Console(h)
        listen = c.invoke("standby")
        heard = c.invoke("final",listen["id"],"Скайнет да")
        check("review" not in heard and not h.pending and h.world.pending(),"voice cannot settle")
        reject("voice",lambda:h.close_queue_review(k))
        k = key()
        h.profile.bump()
        reject("revision",lambda:h.close_queue_review(k))
        k = key()
        check(h.world.pending()["status"]=="UNKNOWN","premature")
    with closing(open_queue(name,assets)) as h:
        reject("session",lambda:h.close_queue_review(k))
        old = h.review_queue()["key"]
        current = h.review_queue()["key"]
        reject("superseded",lambda:h.close_queue_review(old))
        reject("invalidated",lambda:h.close_queue_review(current))
        check(h.close_queue_review(h.review_queue()["key"]),"successful decision")
        reject("second",h.review_queue)
    with closing(open_queue(interrupted(assets,True,"written"),assets)) as h:
        check(h.recovery[1]=="SUCCEEDED" and len(h.read("LIST_REMINDERS")["value"])==2,"committed")
        reject("already_applied",h.review_queue)
    for reason,table,sql in [
            ("world_version","world","UPDATE world SET revision=revision+1"),
            ("world_content","world","UPDATE world SET state='{}'"),
            ("wrong_scope","world","UPDATE world SET scope='foreign'"),
            ("wrong_owner","control","UPDATE meta SET scope='foreign'"),
            ("missing_event","control","DELETE FROM events"),
            ("missing_receipt","control","DELETE FROM certainty WHERE status='SUCCEEDED'"),
            ("changed_receipt","control","UPDATE certainty SET ticket='broken' WHERE status='SUCCEEDED'"),
            ("another_unknown","control","UPDATE certainty SET status='UNKNOWN' WHERE status='SUCCEEDED'"),
            ("different_skill","control","UPDATE certainty SET skill='MUTE' WHERE status='UNKNOWN'"),
            ("different_ticket","control","UPDATE certainty SET ticket='broken' WHERE status='UNKNOWN'")]:
        with closing(open_queue(interrupted(assets,True),assets)) as h:
            key = h.review_queue()["key"]
            with closing(connect(h.profile.path/(table+".db"))) as db:
                db.execute(sql)
            reject(reason,lambda:h.close_queue_review(key))
            check(h.world.pending() and not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"held")
    return refused


def verify_legacy(name,assets):
    """Continue only with the fixture minted in the same run of continuity."""
    with closing(open_queue(name,assets)) as h:
        check(h.recovery[1]=="UNKNOWN" and h.world.pending()["skill"]=="CREATE_REMINDER","legacy hold")
        q = h.review_queue()
        before = h.world.snapshot()
        check(q["revision"]==5 and len(q["entries"])==5 and not h.world.alerts(),"profile mismatch")
        check(h.close_queue_review(q["key"]) and not h.close_queue_review(q["key"]),"single decision")
        check(before==h.world.snapshot() and not h.world.pending(),"no repeated effect")
    with closing(open_queue(name,assets)) as h:
        history = receipt(h,q["operation"],before)
        replay = h.submit(h.event("напомни через час свечи",uid="row-3"))
        check(replay["code"]=="consumed" and h.world.snapshot()==before and not h.pending,"repeated")
        check(h.blocked("MUTE") and not h.world.alerts() and len(h.memory.records())==1,"lost safeguards")
        c = Console(h)
        proposal = c.invoke("text","напомни через час собрание")
        check(proposal["code"]=="action" and h.world.snapshot()==before,"separate consent")
        result = c.invoke("approve",proposal["nonce"])
        check(result["status"]=="SUCCEEDED" and not h.profile.db.execute(
              "SELECT 1 FROM external").fetchone(),"fresh")
        items = [r["body"] for r in h.read("LIST_REMINDERS")["value"]]
        check(len(items)==6 and items.count("собрание")==1 and "свечи" not in items,"new only")
    return dict(revision=[5,result["revision"]],history=history,replay=replay["code"],
                count=len(items),separate=proposal["status"],retained="MUTE",external=0)


SET = "поставь таймер на пять минут"
CANCEL = "отмени таймер"


def timer_crash(name,path,action,point):
    def cut(phase):
        if phase==point:
            os._exit(89)
    with closing(open_queue(name,Assets(path),True,clock=lambda:1000)) as h:
        if action==CANCEL:
            check(h.submit(h.event(SET))["status"]=="SUCCEEDED","timer fixture")
        h.timer.step = cut
        h.submit(h.event(action,uid="original"))
    raise AssertionError("missed timer cut")


def timer_cases(assets):
    rows = []
    for action in (SET,CANCEL):
        for point,now in [("before_call",1001),("returned",1001),("observed",1001),
                          ("receipt_before_commit",1001),("committed",1001),("returned",1300)]:
            name = "desk-timer-"+token()
            child = get_context("spawn").Process(target=timer_crash,args=(name,assets.root,action,point))
            child.start()
            child.join(30)
            if child.is_alive():
                child.terminate()
                child.join(10)
                raise AssertionError("timeout timer")
            check(child.exitcode==89,"uncaught cut")
            written = point!="before_call"
            expected = int(action==CANCEL)+int(written)
            blocked = not written or (action==SET and now>=1300)
            history = []
            for boot in range(2):
                with closing(open_queue(name,assets,clock=lambda:now)) as h:
                    actual = h.world.reader.read()
                    check(actual.generation==expected and actual.state==("idle","active","cancelled")[expected],
                          "timer state")
                    resolution = h.recovery[0]
                    result = resolution["status"] if resolution else "NONE"
                    want = "UNKNOWN" if blocked else "NONE" if boot or point=="committed" else "SUCCEEDED"
                    check(result==want and bool(h.blocked("MUTE"))==blocked,"timer reconciliation")
                    before = [tuple(r) for r in h.timer.journal.db.execute("SELECT * FROM operations")]
                    c = Console(h)
                    report = c.invoke("text","проверь сервисы")
                    phase = report["services"]["Журнал таймера"]
                    check((phase=="unknown")==blocked and ("заблокированы" in report["summary"])==blocked,
                          "safety notice")
                    check(h.submit(h.event(action,uid="original"))["code"]=="consumed","duplicate")
                    if blocked:
                        check(c.invoke("text",SET)["code"]=="disabled_or_unresolved" and
                              c.invoke("text","громче")["code"]=="disabled_or_unresolved","no new effects")
                    check(actual==h.world.reader.read() and not h.pending and
                          before==[tuple(r) for r in h.timer.journal.db.execute("SELECT * FROM operations")] and
                          not h.profile.db.execute("SELECT 1 FROM external").fetchone(),"read only")
                    history.append([result,phase,report["services"]["Таймер"]])
            rows.append(dict(action="SET" if action==SET else "CANCEL",cut=point,now=now,exit=child.exitcode,
                             generation=actual.generation,boots=history,duplicate="consumed",blocked=blocked))
    return rows


def degraded(assets):
    from unittest.mock import patch
    with closing(open_queue(interrupted(assets),assets)) as h:
        h.profile.db.execute("INSERT INTO external VALUES('fixture','MUTE','','UNKNOWN',0)")
        h.admin("disable","WEATHER")
        with patch("skynet.output.snapshot",side_effect=OSError),patch("skynet.win32.volume",side_effect=OSError):
            reply = Console(h).invoke("text","состояние системы")
        details = reply["services"]
        check(details["Спор по напоминанию"]=="UNKNOWN" and details["Непроверенных операций Windows"]==1 and
              details["Громкость"]=="нет согласованного показания" and
              all(word in reply["summary"] for word in ("напоминания","Windows","звуковой выход","команд — 1"))
              and len(reply["summary"])<=400 and h.world.pending() and h.platform.uncertain(),"fault isolation")
        return reply["summary"]


def exercise(name,assets):
    return dict(legacy=verify_legacy(name,assets),refusals=guards(assets),crashes=boundaries(assets),
                timers=timer_cases(assets),degraded=degraded(assets))
