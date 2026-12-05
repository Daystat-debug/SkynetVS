"""Offline acquisition and prospective read-only transfer. The controller never sees the rubric."""
import argparse
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_active_dialogue as prior
import skynet_episode_memory as memory

d,ev = prior.dialog,prior.ev
DIR = prior.DIR.parent/"core_22"
ARMS = ("none","exact","terms")


def read(path):
    return json.loads(path.read_bytes())


def clone(tmp):
    root = Path(tmp)/"repo"
    ev.pilot.git("clone","--quiet","--local","--no-checkout",str(ev.pilot.ROOT),str(root))
    return root


def fixture(root,plan,variant):
    source = [""] * (4 if variant=="shift" else 1)
    targets = {}
    for owner,one,two in plan["functions"]:
        if variant=="retired" and owner==plan["functions"][0][0]:
            one = "Пластина принята"
        start = len(source)+1
        caller = "call_"+owner
        source.extend([f"def {owner}(flag):","    if flag:",f"        return '{one}'",f"    return '{two}'",
                       "",f"def {caller}():",f"    return {owner}(True)",""])
        for k,label in enumerate((one,two)):
            targets[label] = ["R",owner,start+2+k,label,(start+1)*(-1 if k else 1),caller,"R",start+6,
                              ["flag ← `True`"]]
    assert variant in ("original","shift","retired")
    raw,_ = ev.old.blob(root,plan["base"],ev.old.RANK)
    ev.archive.prior_eval.checkout_fixture(root,plan["base"],raw+("\n".join(source)+"\n").encode())
    return targets,len(raw.splitlines())


def explicit(prompt, mark):
    if prompt:
        hits = [i for i,s in enumerate(prompt["options"]) if s==mark]
        if len(hits)==1:
            return "#"+str(hits[0]+1)
    return "не знаю"


def acquire(tmp,db,plan):
    root = clone(tmp)
    fixture(root,plan,"original")
    logs = []
    with closing(sqlite3.connect(db)) as conn:
        store = memory.Store(conn)
        for card in plan["episodes"]:
            session = d.Dialogue(root,"list")
            first,prompt = session.start(card["question"])
            reply = card.get("free",explicit(prompt,card.get("select")))
            event,last = memory.acquire(store,card["id"],session,reply,reaffirm=card.get("reaffirm"),
                                        terms=card.get("terms",()),correct=card.get("correct",()))
            logs.append(dict(event=event,first=first,final=last))
        # Historical failure controls: restart the original, public synthetic source and dialogue.
        old = read(prior.DIR/"final.json")
        group = old["groups"][1]
        raw,_ = ev.old.blob(root,old["base"],ev.old.RANK)
        ev.archive.prior_eval.checkout_fixture(root,old["base"],raw+("\n".join(group["source"])+"\n").encode())
        for case in group["cases"]:
            if case["id"] in ("A3","A7"):
                session = d.Dialogue(root,"list")
                first,prompt = session.start(case["question"])
                reply = prior.simulate(prompt,case["user"],"choice") if prompt else ""
                event,last = memory.acquire(store,"history-"+case["id"],session,reply)
                logs.append(dict(event=event,first=first,final=last))
    return logs


class AsOf:
    """Read exactly the frozen acquisition prefix, also for the conflict/correction control."""
    def __init__(self, db, count):
        self.db,self.count = db,count

    def records(self):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT body FROM episodes WHERE rowid<=? ORDER BY rowid",(self.count,))]


def evaluate(tmp,db,plan,panel):
    root = clone(tmp)
    rows,logs,times = [],[],{}
    current = None
    for n,c in enumerate(panel):
        variant = c.get("source","original")
        if variant!=current:
            targets,offset = fixture(root,plan,variant)
            src,_ = d.loop.read_head(root)
            current = variant
        row = dict(id=c["id"],group=c["group"])
        log = dict(id=c["id"],snapshot=src.commit)
        times[c["id"]] = {}
        for arm in ARMS[n%3:]+ARMS[:n%3]:
            t = perf_counter()
            sess = d.Dialogue(root,"list")
            first,prompt = sess.start(c["question"])
            out,action,extra = first,dict(reason="no_memory",used=[]),0
            if arm!="none":
                out,action,extra = memory.apply(AsOf(db,c.get("asof",len(plan["episodes"]))),sess,arm)
            autonomous = out
            auto_ms = (perf_counter()-t)*1000
            asked = bool(prompt and not sess.used)
            reply = None
            user_steps = 0
            if asked:
                reply = explicit(prompt,c.get("visible")) if prompt["axis"]==c.get("axis","object") else "не знаю"
                out,_,user_steps = sess.resume(reply)
            times[c["id"]][arm] = [round(auto_ms,2),round((perf_counter()-t)*1000,2)]
            assert (len(first["parts"])<=8 and first["steps"]<=6 and extra+user_steps<=6
                    and not (extra and user_steps))
            def grade(answer):
                return prior.grade(answer,c,targets,src,root,offset)
            before,after = grade(autonomous),grade(out)
            row[arm] = dict(auto=before,final=after,asked=asked,reason=action["reason"],used=action["used"],
                            memory_attempt="continuation" in action,total_steps=first["steps"]+extra+user_steps,
                            auto_steps=first["steps"]+extra)
            log[arm] = dict(first=first,prompt=prompt,memory=action,auto=autonomous,reply=reply,final=out)
        rows.append(row)
        logs.append(log)
    return rows,logs,times


def artifact(path,data,write):
    raw = prior.dump(data)
    if write:
        with path.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if path.suffix==".gz" else raw+b"\n")
    else:
        saved = path.read_bytes()
        assert (gzip.decompress(saved) if path.suffix==".gz" else saved.rstrip())==raw,path.name


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=("acquire","measure","verify"))
    args = parser.parse_args()
    plan = read(DIR/"acquisition.json")
    db = DIR/"experience.sqlite"
    with tempfile.TemporaryDirectory() as tmp:
        if args.mode in ("acquire","verify"):
            fresh = Path(tmp)/"acquisition.sqlite"
            started = perf_counter()
            logs = acquire(tmp,fresh,plan)
            elapsed = perf_counter()-started
            artifact(DIR/"acquired.json.gz",logs,args.mode=="acquire")
            if args.mode=="acquire":
                with db.open("xb") as f:
                    f.write(fresh.read_bytes())
                artifact(DIR/"acquisition_time.json",dict(seconds=round(elapsed,3),
                         includes="clone, fixtures, historical controls and storage"),True)
            with closing(sqlite3.connect(fresh)) as a, closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as b:
                assert AsOf(a,64).records()==AsOf(b,64).records()
            print("episodes",[(x["event"]["id"],x["event"]["admission"]) for x in logs])
    if args.mode=="acquire":
        return
    with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as conn:
        rows,logs,times = evaluate(tmp,conn,plan,read(DIR/"final.json"))
    write = args.mode=="measure"
    artifact(DIR/"scores.json",rows,write)
    artifact(DIR/"transfer.json.gz",logs,write)
    if write:
        artifact(DIR/"latency.json",times,True)
    for arm in ARMS:
        print(arm,"facts before/after",*[sum(len(r[arm][s]["facts"]) for r in rows) for s in ("auto","final")],
              "asks",sum(r[arm]["asked"] for r in rows))


if __name__=="__main__":
    main()
