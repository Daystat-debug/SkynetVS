"""R01. Real Host, transactions and broker. Only test profiles and synthetic endpoints."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,contextmanager
from io import BytesIO
import json
from multiprocessing import get_context
import os
from pathlib import Path
import re
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"src"),str(HERE)]
from skynet import output,profile,recording,services,win32
from skynet.assets import Assets
from skynet.host import Host
from skynet.interface import Console
from skynet.kernel.action_broker import ActionBroker
from skynet.kernel.coordinator import digest
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,token
from skynet.responses import VERIFIED
from contracts import ownership
import dispute_cases as disputes

# Windows spawn imports this file as __mp_main__ before opening a child profile.
if __name__ in ("__main__","__mp_main__"):
    stand,uid = Path(sys.argv[1]),sys.argv[2]
    check(stand.resolve(strict=True)==stand and profile.LAB in stand.parents
          and re.fullmatch("[0-9a-f]{12}",uid),"stand")
    root = stand/("r01-"+uid)
    if __name__=="__main__":
        root.mkdir()
    check(root.resolve(strict=True)==root,"fixture root")
    profile.LAB = root

REQUEST = "громче"
STOP = "останови запись"
CUTS = ("before_arm","before_call","in_call","after_effect","receipt_staged","committed")


def owner(name,create=False):
    return Host(name,create,platform=Windows(None,Understanding(),{}),clock=lambda:1777770000)


@contextmanager
def endpoint(trace,mode=""):
    """The append itself is the effect. All processes, including reopens, see the same device."""
    view = output.Outputs((output.OutputDevice("fake","Стенд"),),("fake",)*3)
    def volume():
        level = .2 + .1*trace.read_bytes().count(b"+")
        return None,["fake",level,False]
    def mark(value):
        with trace.open("ab",buffering=0) as f:
            check(f.write(value)==1,"device write")
            os.fsync(f.fileno())
    def apply(old,new):
        mark(b"C")
        if mode=="in_call":
            os._exit(92)
        check(old==volume()[1] and new==["fake",.3,False],"device target")
        mark(b"+")
        if mode=="after_effect":
            os._exit(93)
        if mode=="lost_reply":
            raise OSError("fixture")
    with (patch.object(output,"snapshot",return_value=view),patch.object(win32,"volume",volume),
          patch.object(win32,"set_audio",apply),patch.object(win32,"wait_until",
              lambda predicate:mode!="unverified" and predicate())):
        yield


def crash(name,cut,pipe):
    with endpoint(root/name,cut),closing(owner(name,True)) as h:
        event = h.event(REQUEST,uid="original")
        q = h.submit(event)
        check(q["preview"]["skill"]=="VOLUME_UP","preview")
        pipe.send((event,q["nonce"]))
        pipe.close()
        port = h.platform
        execute,settle = port.execute,port._settle
        def dispatch(*args,**kwargs):
            if cut=="before_arm":
                os._exit(90)
            answer = execute(*args,**kwargs)
            if cut=="committed" and answer["status"]=="SUCCEEDED":
                os._exit(95)
            return answer
        def receipt(db,op,binding,status):
            settle(db,op,binding,status)
            if cut=="receipt_staged" and status=="SUCCEEDED" and db.in_transaction:
                os._exit(94)
        port.execute,port._settle = dispatch,receipt
        if cut=="before_call":
            ActionBroker.execute = lambda *args:os._exit(91)
        Console(h).invoke("approve",q["nonce"])
    raise AssertionError("missed cut")


def external(db,op):
    return [r[0] for r in db.execute("SELECT state FROM external WHERE id=?",(op,))]


def denied(answer,code):
    check(answer["status"]=="DENIED" and answer["code"]==code and
          answer.get("message") not in VERIFIED.values(),"unexpected reply "+str(answer))
    return answer["code"]


def barrier(h):
    c = Console(h)
    codes = []
    for text in (REQUEST,disputes.SET,disputes.TEXT,"запусти аудиозапись"):
        r = c.invoke("text",text)
        if text==disputes.TEXT and r["status"]=="ASK":
            r = c.invoke("approve",r["nonce"])
        codes.append(denied(r,"disabled_or_unresolved"))
    check(not h.pending and not h.world.snapshot()[0] and not h.world.reader.read().generation
          and not h.world.pending() and not h.timer_hold(),"fallback")
    try:
        h.review_queue()
    except ValueError as exc:
        check(str(exc)=="not_unknown","unexpected review error")
    else:
        raise AssertionError("queue review for Windows")
    return codes


def interrupt(cut):
    name = "cut-"+cut
    trace = root/name
    trace.touch(exist_ok=False)
    ctx = get_context("spawn")
    reader,writer = ctx.Pipe(False)
    child = ctx.Process(target=crash,args=(name,cut,writer))
    child.start()
    writer.close()
    child.join(30)
    if child.is_alive():
        child.terminate()
        child.join(10)
        raise AssertionError("fixture timeout")
    check(child.exitcode==90+CUTS.index(cut),"cut "+cut)
    with reader:
        event,nonce = reader.recv()
    with closing(profile.connect(profile.home(name)/"control.db")) as db:
        op = digest([db.execute("SELECT scope FROM meta").fetchone()[0],event.id])[:32]
        check(db.execute("SELECT outcome FROM events WHERE id=?",(op,)).fetchone()[0]=="consumed","event")
        before = external(db,op)
    expected = {"before_arm":[],"committed":["SUCCEEDED"]}.get(cut,["ARMED"])
    marks = {"before_arm":"","before_call":"","in_call":"C"}.get(cut,"C+")
    check(before==expected and trace.read_text()==marks,"crash observation")
    held = before==["ARMED"]
    boots = []
    with endpoint(trace):
        for boot in range(3 if held else 2):
            with closing(owner(name)) as h:
                c = Console(h)
                locked = held and boot<2
                state = (["UNKNOWN" if locked else "REVIEWED"] if held else before)
                check(external(h.profile.db,op)==state and bool(h.blocked("VOLUME_UP"))==locked
                      and h.recovery==[None,None] and not h.pending,"recovery")
                replay = [denied(h.submit(event),"invalid"),
                          denied(c.invoke("text",REQUEST,"",event.id),"consumed"),
                          denied(c.invoke("approve",nonce),"stale")]
                if locked:
                    check([r["id"] for r in h.platform.uncertain()]==[op],"lost hold")
                    blocked = barrier(h)
                else:
                    blocked = []
                    q = c.invoke("text",REQUEST)
                    check(q["code"]=="windows" and q["status"]=="ASK","fresh consent required")
                    h.cancel()
                    denied(c.invoke("approve",q["nonce"]),"stale")
                if held and boot==1:
                    check(c.invoke("reviewed",op)["status"]=="UPDATED" and
                          external(h.profile.db,op)==["REVIEWED"],"manual review")
                check(h.profile.db.execute("SELECT count(*) FROM external").fetchone()[0]==len(before)
                      and not h.pending and not h.world.snapshot()[0] and not h.world.reader.read().generation,
                      "alternative dispatch")
            check(trace.read_text()==marks,"duplicate effect")
            boots.append(dict(state=state,replay=replay,blocked=blocked,trace=trace.read_text()))
    observed = trace.read_text()
    return dict(cut=cut,exit=child.exitcode,before=before,trace=observed,boots=boots,
                calls=observed.count("C"),effects=observed.count("+"))


def controls(mode):
    name = "control-"+mode
    trace = root/name
    trace.touch(exist_ok=False)
    dispatch = ActionBroker.execute
    grants = []
    def twice(broker,request,grant):
        result = dispatch(broker,request,grant)
        duplicate = dispatch(broker,request,grant)
        grants.append([duplicate.status.value,duplicate.code])
        return result
    with endpoint(trace,mode),closing(owner(name,True)) as h,patch.object(ActionBroker,"execute",twice):
        c = Console(h)
        event = h.event(REQUEST,uid="original")
        q = h.submit(event)
        check(h.submit(event)["status"]=="REPLAY" and not trace.read_bytes(),"preview replay")
        with ThreadPoolExecutor(8) as pool:
            replies = list(pool.map(lambda _:c.invoke("approve",q["nonce"]),range(16)))
        results = [r for r in replies if r["status"]!="DENIED"]
        check(len(results)==1 and grants==[["DENIED","grant_unavailable"]],"single grant")
        r, = results
        for other in replies:
            if other is not r:
                denied(other,"stale")
        success = mode=="verified"
        check(r["status"]==("SUCCEEDED" if success else "UNKNOWN") and
              r["message"]==(VERIFIED["VOLUME_UP"] if success else "Результат не подтверждён. Повтор не выполнялся.")
              and external(h.profile.db,r["operation"])==[r["status"]] and h.submit(event)["status"]=="REPLAY"
              and trace.read_text()=="C+","verification and replay")
        return dict(mode=mode,trace=trace.read_text(),grant=grants[0],denied=len(replies)-1,
                    status=r["status"],code=r["code"],message=r["message"])


class ControlPipe(BytesIO):
    def __init__(self):
        super().__init__()
        self.signals = []

    def write(self,data):
        self.signals.append(data)
        return super().write(data)


class Producer:
    """A pipe and exit state in memory. No recorder executable or capture source."""
    pid = 123
    returncode = None

    def __init__(self):
        self.stdin = ControlPipe()
        self.stdout = BytesIO()

    def poll(self):
        return self.returncode

    def wait(self,timeout):
        check(self.stdin.closed and self.stdin.signals==[b"\n"],"stop signal")
        self.returncode = 0
        return 0


def stop_case(mode):
    name = "stop-"+mode
    trace = root/name
    trace.touch(exist_ok=False)
    producer = Producer()
    def fail(point):
        if point in ("before_call","dispatch"):
            raise OSError("fixture")
    def inspect(*args):
        if mode=="bad_file":
            raise OSError("fixture")
        return {"ms":100}
    with endpoint(trace,"lost_reply"),patch.object(recording,"inspect_media",inspect),closing(owner(name,True)) as h:
        c = Console(h)
        port = h.platform
        rec = port.recorder
        rec.proc,rec.started,rec.sources,rec.expected = producer,1,(False,False,True),(False,True)
        rec.path = h.profile.path/(token()+".m4a")
        rec.path.write_bytes(b"synthetic"*8)
        rec.key = services.recording_key(rec.path)
        if mode in ("timer","queue"):
            h.timer.step = h.world.step = fail
            text = disputes.SET if mode=="timer" else disputes.TEXT
            r = c.invoke("text",text,"","original")
            if mode=="queue":
                r = c.invoke("approve",r["nonce"])
            check(r["status"]=="UNKNOWN" and not h.closed,"local interruption")
            denied(c.invoke("text",STOP),"disabled_or_unresolved")
            h.close()
            check(rec.closing.done.wait(5),"shutdown timeout")
            result = dict(path="close",reply=None)
        else:
            text = REQUEST
            q = c.invoke("text",text,"","original")
            r = c.invoke("approve",q["nonce"])
            op = r["operation"]
            check(r["status"]=="UNKNOWN" and r["code"]=="executor_exception","missing hold")
            barrier(h)
            c.invoke("disable","STOP_RECORDING")
            denied(c.invoke("text",STOP),"disabled_or_unresolved")
            c.invoke("enable","STOP_RECORDING")
            denied(c.invoke("text","останови запись экрана"),"wrong_recording")
            q = c.invoke("text",STOP)
            h.cancel()
            denied(c.invoke("approve",q["nonce"]),"stale")
            port.ui = object()  # use the worker and collect the receipt through Host
            q = c.invoke("text",STOP)
            check(q["preview"]["skill"]=="STOP_RECORDING" and not producer.stdin.signals,"unapproved stop")
            waiting = c.invoke("approve",q["nonce"])
            check(waiting["status"]=="WAITING" and port.finalizing.done.wait(5),"stop timeout")
            denied(c.invoke("approve",q["nonce"]),"stale")
            denied(c.invoke("text",STOP),"recording_busy")
            stop = c.invoke("collect_recording")
            ok = mode=="verified"
            check(stop["status"]==("SUCCEEDED" if ok else "UNKNOWN") and
                  stop["message"]==(VERIFIED["STOP_RECORDING"] if ok else
                  "Завершение записи не подтверждено. Проверьте процесс, файл в профиле и диагностику.")
                  and external(h.profile.db,op)==["UNKNOWN"] and rec.proc is None,"stop result")
            denied(c.invoke("text",STOP),"not_recording")
            barrier(h)
            result = dict(path=waiting["status"],reply=stop["status"],message=stop["message"])
    with closing(owner(name)) as h:
        check(h.blocked("VOLUME_UP"),"lost hold on restart")
        denied(h.submit(h.event(text,uid="original")),"consumed")
        states = [list(row) for row in h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        if mode=="timer":
            check(h.timer_hold()=="unknown" and not states,"timer lock")
        elif mode=="queue":
            check(h.world.pending()["status"]=="UNKNOWN" and not states,"queue lock")
        else:
            check(states==[["VOLUME_UP","UNKNOWN"],["STOP_RECORDING",result["reply"]]]
                  and external(h.profile.db,op)==["UNKNOWN"],"independent receipts")
        files = len(recording.recordings(h.profile))
        check(files==int(mode=="verified") and producer.poll()==0 and producer.stdin.signals==[b"\n"]
              and trace.read_text()==("C+" if states else ""),"stop witness")
        return dict(result,mode=mode,external=states,signals=[b.hex() for b in producer.stdin.signals],
                    exit=producer.poll(),files=files,hold=h.timer_hold() or
                    ("external" if states else h.world.pending()["status"]))


def repeat():
    assets_path = root/"fixture"/"assets"
    assets_path.mkdir(parents=True)
    assets = Assets(assets_path)
    with (patch.object(output,"snapshot",side_effect=OSError),patch.object(win32,"volume",side_effect=OSError),
          patch("psutil.virtual_memory",side_effect=OSError)):
        rows = dict(timers=disputes.timer_cases(assets),crashes=disputes.boundaries(assets),
                    refusals=disputes.guards(assets),degraded=disputes.degraded(assets))
        owners = ownership(assets,"owners")
    baseline = json.loads((HERE.parent/"docs/desktop/evidence/disputes.json").read_bytes())
    check(rows=={k:baseline[k] for k in rows},"disputes changed")
    with closing(owner("workspace",True)) as h:
        rejected = []
        for skill in sorted(h.platform.skills):
            try:
                h.world.execute(skill,"",token(),h.world.snapshot(),h.ready()+5)
            except ValueError as exc:
                check(str(exc)=="outside_workspace","wrong rejection")
                rejected.append(skill)
            else:
                raise AssertionError("alternate executor "+skill)
        check(not h.world.snapshot()[0] and not h.world.pending(),"workspace effect")
    return dict(disputes=rows,ownership=owners,rejected=rejected)


def main():
    data = dict(cuts=[interrupt(cut) for cut in CUTS],
                controls=[controls(mode) for mode in ("verified","unverified","lost_reply")],
                stops=[stop_case(mode) for mode in ("verified","bad_file","timer","queue")],
                **repeat())
    path = root/"replay.json"
    with path.open("x",encoding="utf8",newline="\n") as f:
        json.dump(data,f,ensure_ascii=False,indent=2,sort_keys=True)
        f.write("\n")
    print(path)


if __name__=="__main__":
    main()
