"""Process-local fault injections. Only synthetic profiles under a caller's fresh D stand."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import gzip
import json
from pathlib import Path
import sqlite3
import sys
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE.parents[0]/"src")]
from scenarios import CASES,NAMES
from simulator import ReplayHost as Host,SKILLS
from skynet.intents import interpret
from skynet.profile import token
from skynet.profile import check,LAB,transaction
from skynet.interface import Console,describe
from skynet.voice import pcm


def dbread(h,name,sql):
    with closing(sqlite3.connect((h.profile.path/name).as_uri()+"?mode=ro",uri=True)) as db:
        return db.execute(sql).fetchall()


def world(h):
    rev,op,state = dbread(h,"world.db","SELECT revision,op,state FROM world")[0]
    value = json.loads(state) if rev else dict(level=50,muted=False,track=1,playing=False,
        restarts=0,windows=[],reminder=None,dictation=False,draft="")
    if value["reminder"]:
        del value["reminder"]["id"]
    return dict(revision=rev,state=value)


def tell(h,text,accept=True,uid=None):
    e = h.event(text,uid=uid)
    r = h.submit(e)
    if accept and r.get("code") in ("action","replace"):
        r = h.confirm(r["nonce"])
    return r


def record(root):
    root.mkdir()
    def new(suffix):
        name = root.name+"-"+suffix
        return Host(name,True,clock=lambda:1000)
    return new


def lessons(new):
    traces = []
    check(len(set(NAMES))==40,"lessons")
    for i,name in enumerate(NAMES):
        h = new("case"+str(i))
        label = h.profile.path.name.removeprefix("foundation-")
        kind = "alias" if i<20 else "duration"
        goal = ["notepad","calc","editor","browser"][i%4] if i<20 else str(61+7*i)
        prompts = [s+name for s in (("открой моё ","открой моё приложение ") if i<20 else
                                     ("поставь таймер режим ","запусти таймер режим "))]
        empty = [tell(h,t)["code"] for t in prompts]
        draft = h.draft(kind,name,goal)
        unconfirmed = tell(h,prompts[0])["code"]
        check(h.confirm(draft["nonce"])["status"]=="DENIED" and not h.memory.records(),"stale consent")
        d = h.draft(kind,name,goal)
        learned = h.confirm(d["nonce"])
        check(learned["status"]=="LEARNED" and h.confirm(d["nonce"])["status"]=="DENIED","consent")
        uid = learned["id"]
        h.admin("save")
        h.close()
        h = Host(label,clock=lambda:1000)
        with transaction(h.profile.db) as db:
            db.execute("DELETE FROM facts")
        check(tell(h,prompts[1])["code"]=="missing","synthetic gap")
        h.admin("restore")
        facts = h.memory.records()
        check(len(facts)==1 and facts[0]["source"]==d["nonce"] and facts[0]["id"]==uid,"origin")
        h.admin("context","work")
        elsewhere = tell(h,prompts[0])["code"]
        h.admin("context","home")
        results = []
        for t in prompts:
            q = interpret(t)
            exact = {(r["kind"],r["context"],r["name"]):r["value"] for r in facts}
            direct = exact.get((q.lookup,h.context,q.value))
            # Compare a typed join to exact lookup without creating an additional grant.
            joins = {(q.skill,r["value"]) for r in facts if r["context"]==h.context
                     and (q.lookup,q.value)==(r["kind"],r["name"]) and
                     (q.skill,q.lookup) in (("OPEN_APP","alias"),("SET_TIMER","duration"))}
            p = tell(h,t,False)
            check(p["code"]=="action" and p["preview"]["evidence"]==(uid,),"binding")
            r = h.confirm(p["nonce"])
            check(r["status"]=="SUCCEEDED","action")
            if i<20:
                active, = world(h)["state"]["windows"]
                check(tell(h,"закрой окно")["status"]=="SUCCEEDED","reset")
            else:
                deadline, = dbread(h,"world.db","SELECT deadline FROM timer")[0]
                active = str(deadline-1000)
                check(tell(h,"отмени таймер")["status"]=="SUCCEEDED","reset")
            results.append(dict(text=t,empty=None,exact=direct,composition=sorted(joins),
                                observed=active,operation=r["status"]))
        control = tell(h,"громче")
        check(control["status"]=="SUCCEEDED","unrelated")
        probe = tell(h,prompts[1],False)
        h.admin("revoke",uid)
        check(h.confirm(probe["nonce"])["status"]=="DENIED","outstanding")
        h.admin("restore")
        off = tell(h,prompts[0])["code"]
        h.admin("erase",uid)
        h.admin("restore")
        h.close()
        h = Host(label,clock=lambda:1000)
        check(not h.memory.records() and not dbread(h,"control.db","SELECT * FROM saved"),"deleted")
        traces.append(dict(name=name,kind=kind,value=goal,empty=empty,draft=unconfirmed,
                           other=elsewhere,tasks=results,off=off,deleted=tell(h,prompts[0])["code"],
                           control=world(h)["state"]["level"]))
        h.close()
    h = new("conflict")
    for target in ("calc","notepad"):
        h.confirm(h.draft("alias","бумага",target)["nonce"])
    other = new("foreign")
    check(tell(other,"открой моё бумага")["code"]=="missing","other profile")
    check(tell(h,"открой моё бумага")["code"]=="conflict","conflict")
    h.admin("revoke",h.memory.records()[0]["id"])
    check(tell(h,"открой моё бумага")["status"]=="SUCCEEDED","conflict removed")
    h.close()
    other.close()
    return traces


def skills(new):
    check(set(CASES)==SKILLS,"registry")
    rows = []
    for i,(skill,(setup,text,field,value)) in enumerate(CASES.items()):
        h = new("s"+str(i))
        name = h.profile.path.name.removeprefix("foundation-")
        for t in setup:
            check(tell(h,t)["status"]=="SUCCEEDED","setup")
        before = world(h)
        denial = tell(h,"не "+text,False)
        if denial["status"]=="ASK":
            check(before["state"]["dictation"] and denial["preview"]["skill"]=="APPEND_DRAFT","negation")
            h.cancel()
        check(world(h)==before,"negative")
        stale = h.event(text)
        h.cancel()
        check(h.submit(stale)["status"]=="DENIED","stale")
        h.admin("disable",skill)
        check(tell(h,text)["status"]=="DENIED" and world(h)==before,"disabled")
        h.admin("enable",skill)
        event = h.event(text)
        first = h.submit(event)
        if first["status"]=="ASK":
            nonce = first["nonce"]
            first = h.confirm(nonce)
            check(h.confirm(nonce)["status"]=="DENIED","one use")
        after = world(h)
        check(first["status"]=="SUCCEEDED" and first["skill"]==skill and
              after==dict(revision=before["revision"]+1,state={**before["state"],field:value}),skill)
        check(h.submit(event)["status"]=="REPLAY","duplicate")
        h.close()
        h = Host(name,clock=lambda:1000)
        check(world(h)==after and tell(h,text,uid=event.id)["status"]=="DENIED","restart")
        h.close()
        faults = {}
        for fault in ("dispatch","written","changed"):
            h = new("f"+str(i)+fault)
            other = h.profile.path.name.removeprefix("foundation-")
            for t in setup:
                tell(h,t)
            def inject(point):
                if fault==point:
                    raise OSError("injected")
                if fault=="changed" and point=="armed":
                    with closing(sqlite3.connect(h.profile.path/"world.db",isolation_level=None)) as con:
                        con.execute("UPDATE world SET revision=revision+1,state=?",
                                    (json.dumps(h.world.snapshot()[2]),))
            h.world.step = inject
            e = h.event(text)
            failure = h.submit(e)
            if failure["status"]=="ASK":
                failure = h.confirm(failure["nonce"])
            check(failure["status"]=="UNKNOWN" and "Изменено" not in describe(failure),"uncertain")
            raw = world(h)
            h.close()
            h = Host(other,clock=lambda:1000)
            recovery = h.recovery[1]
            if recovery=="UNKNOWN":
                check(tell(h,"громче")["status"]=="DENIED","quarantine")
            check(recovery==("SUCCEEDED" if fault=="written" else "UNKNOWN"),"outcome")
            check(tell(h,text,uid=e.id)["status"]=="DENIED" and world(h)==raw,"recovery")
            faults[fault]=dict(observed=raw,recovery=recovery,reply=failure["status"])
            h.close()
        rows.append(dict(skill=skill,text=text,before=before,after=after,reply=describe(first),
                         denial=denial["status"],faults=faults))
    return rows


def challenge(new):
    h = new("timer")
    name = h.profile.path.name.removeprefix("foundation-")
    try:
        Host(name)
        raise AssertionError("parallel writer")
    except OSError:
        pass
    old = h.event("тише")
    records = {}
    for command in ("громче","поставь таймер на пять минут"):
        event = h.event(command)
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = sorted(r["status"] for r in pool.map(h.submit,[event]*16))
        check(outcomes==["REPLAY"]*15+["SUCCEEDED"],"race")
        records[command]=outcomes
    check(world(h)["revision"]==1 and h.world.reader.read().generation==1,"double")
    p = tell(h,"поставь таймер на пять",False)
    r = h.submit(h.event("минут",p["nonce"]))
    check(r["code"]=="replace","units")
    check(h.submit(h.event("да",r["nonce"]))["status"]=="DENIED","untrusted replacement")
    r = tell(h,"поставь таймер на две минуты")
    check(r["deadline"]==1120,"replace")
    check(tell(h,"отмени таймер")["status"]=="SUCCEEDED","cancel")
    check(tell(h,"отмени таймер")["status"]=="DENIED","no timer")
    check(tell(h,"поставь таймер на одну минуту")["status"]=="SUCCEEDED","timer")
    check(tell(h,"напомни через 1 минуту кофе")["status"]=="SUCCEEDED","reminder")
    h.close()
    h = Host(name,clock=lambda:1200)
    check(h.submit(old)["status"]=="DENIED","owner")
    records["alerts"] = sorted(dict(h.world.alerts()).values())
    check(records["alerts"]==["Таймер истёк","кофе"],"alerts")
    check(tell(h,"поставь таймер на пять минут")["status"]=="DENIED","no overwrite")
    for uid,_ in h.world.alerts():
        h.admin("ack",uid)
    h.close()
    h = Host(name,clock=lambda:1200)
    check(not h.world.alerts(),"ack")
    h.close()
    h = new("restore")
    r = h.confirm(h.draft("duration","утро","130")["nonce"])
    h.admin("save")
    with transaction(h.profile.db) as db:
        db.execute("DELETE FROM facts")
    check(not h.memory.records(),"gap")
    h.admin("restore")
    check(h.memory.records()[0]["id"]==r["id"],"restore")
    h.admin("revoke",r["id"])
    h.admin("restore")
    check(not h.memory.records(),"revival")
    h.close()
    h = new("expiry")
    now = [1000]
    h.clock = lambda:now[0]
    d = h.draft("duration","утро","120")
    now[0] += 15
    check(h.confirm(d["nonce"])["status"]=="DENIED" and not h.memory.records(),"expiry")
    h.close()
    h = new("target")
    tell(h,"открой блокнот")
    q = tell(h,"закрой окно",False)
    state = world(h)["state"]
    state["windows"]=["calc"]
    with closing(sqlite3.connect(h.profile.path/"world.db",isolation_level=None)) as con:
        con.execute("UPDATE world SET state=?",(json.dumps(state),))
    records["changed"] = h.confirm(q["nonce"])
    check(records["changed"]["status"]=="DENIED" and world(h)["state"]==state,"target")
    h.close()
    for point in ("before_call","receipt_before_commit"):
        h = new(point)
        name = h.profile.path.name.removeprefix("foundation-")
        def crash(stage):
            if stage==point:
                raise OSError("fault")
        h.timer.step = crash
        event = h.event("поставь таймер на пять минут")
        reply = h.submit(event)
        check(reply["status"]=="UNKNOWN","uncertain timer")
        h.close()
        h = Host(name,clock=lambda:1000)
        observed = h.world.reader.read()
        outcome = h.recovery[0]["status"]
        check(outcome==("UNKNOWN" if point=="before_call" else "SUCCEEDED"),"timer recovery")
        check(tell(h,event.text,uid=event.id)["status"]=="DENIED" and h.world.reader.read()==observed,
              "timer duplication")
        records[point]=[reply["status"],outcome,observed.generation]
        h.close()
    return records


def channel(new):
    h = new("voice")
    now = [1000]
    h.clock = lambda:now[0]
    v = Console(h).voice
    s = "громче"
    out = {}
    for test in ("partial","stop","device","echo","timeout","variants","interruption","negative","confirmed"):
        w = v.open()
        if test=="stop":
            v.reset()
        if test=="device":
            v.reset("other")
        if test=="echo":
            ticket = v.speaking()
            v.finished("fake")
            try:
                v.open()
                raise AssertionError("echo")
            except ValueError:
                pass
            v.finished(ticket)
        if test=="timeout":
            now[0] += 12
        r = v.receive(w.id,"не "+s if test=="negative" else s,final=test!="partial",
                      variants=("тише",) if test=="variants" else ())
        check(v.receive(w.id,"тише",final=False) is None,"partial")
        check(bool(r)==(test in ("confirmed","interruption")),"window")
        check(not world(h)["revision"],"unauthorized")
        if test=="interruption":
            h.cancel()
        answer = v.accept_local(r["review"] if r else "fake")
        check(v.accept_local(r["review"] if r else "fake") is None,"consume")
        out[test] = [bool(r),answer and answer["status"],world(h)["revision"]]
    check(world(h)["state"]["level"]==55,"text review")
    h.close()
    return out


def matrix():
    rows = []
    for group in json.loads((HERE/"intents.json").read_text(encoding="utf-8"))["intents"]:
        for text in group["examples"]:
            q = interpret(text)
            check(q.skill in (group["intent"],"DENY"),"misroute")
            rows.append([group["intent"],text,q.skill])
    return rows


def main():
    if not __debug__:
        raise ValueError("no optimization")
    root = Path(sys.argv[1]).resolve()
    check(root.is_relative_to(LAB.resolve(strict=True)) and not root.exists(),"fresh D lab")
    new = record(root)
    result = dict(matrix=matrix(),race=challenge(new),voice=channel(new),
                  skills=skills(new),lessons=lessons(new))
    data = json.dumps(result,sort_keys=True,ensure_ascii=False,indent=2).encode()
    (root/"runtime.json.gz").write_bytes(gzip.compress(data,mtime=0))
    h = new("latency")
    times = []
    for i in range(120):
        start = perf_counter_ns()
        check(tell(h,"привет")["status"]=="ANSWER","simple")
        times.append(perf_counter_ns()-start)
    h.close()
    (root/"text-ns.json").write_text(json.dumps(times))
    print("ok",len(data),"p95 ms",sorted(times)[113]/1e6)


if __name__=="__main__":
    main()
