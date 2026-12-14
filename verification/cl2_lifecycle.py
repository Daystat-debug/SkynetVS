"""Open retention checks and end-to-end file protocol, using only new synthetic files."""
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_trials import HERE,batch,digest,require,save
from cognitive_core import digest as pin
from cl2_blind import SOURCES,local
from cl2_teacher import TABLE,TEST,example,lessons,predict,train

WORKER = "cl2_ledger.py"


def lifecycle(tasks,rules,pairs):
    contexts = [x["context"] for x in tasks]
    extra = [dict(list(lessons())[i][1],context=contexts[0]) for i in (1,2)]
    sessions = train(tasks+extra)[2::3]
    a,b,c = (sessions[i] for i in (0,-2,-1))
    events,rows = [],[]
    changes = [dict(op="add",session=x) for x in sessions[:-1]]+[
        dict(op="revoke",target=b["pin"]),dict(op="replace",target=a["pin"],session=c),
        dict(op="revoke",target=c["pin"])]
    for i,op in enumerate(changes):
        change = dict(op,parent=pin(events),teacher="lab")
        req = dict(events=events,pin=pin(events),contexts=contexts,pairs=pairs)
        result, = batch(WORKER,[dict(req,change=change)])
        events.append(change)
        restored, = batch(WORKER,[dict(req,pin=result["pin"])])
        require(restored==result and result["pin"]==pin(events))
        for j,key in enumerate(contexts):
            state = "unique" if j<=i else "missing"
            r = rules[j]
            if j==0:
                if i==12:
                    state = "conflict"
                if i==14:
                    r = list(lessons())[2][0]
                if i==15:
                    state = "missing"
            v = result["views"][key]
            expected = [TABLE[r][k] for k in TEST] if state=="unique" else [None]*8
            require(v["state"]==state and v["answers"]==expected)
        rows.append(result)
    require(rows[11]["views"]==rows[13]["views"])
    require(rows[11]["views"][contexts[0]]["answers"]!=rows[14]["views"][contexts[0]]["answers"])
    base = dict(events=events,pin=pin(events),contexts=contexts,pairs=pairs)
    fresh = train([dict(list(lessons())[3][1],context="world1")])[2]
    require("approval" in fresh)
    bad = [dict(op="add",session=a),dict(op="revoke",teacher="foreign",target=sessions[1]["pin"]),
           dict(op="revoke",target=a["pin"]),dict(op="add",session=dict(fresh,approval=None)),
           dict(op="replace",target=sessions[2]["pin"],session=fresh),
           dict(op="add",session=fresh,parent=pin([]))]
    denied = [dict(base,change=dict({"teacher":"lab","parent":pin(events)},**x)) for x in bad]
    denied.append(dict(base,events=events[:-1]))
    errors = batch(WORKER,denied)
    require(errors==[dict(error="rejected")]*6+[dict(error="stale")])
    return dict(events=events,rows=rows,denied=[x.get("change") for x in denied],errors=errors)


def blind(tasks,pairs):
    root,uid = local(Path(sys.argv[1])),sys.argv[2]
    sandbox = root/f"cl2-open-{uid}"
    sandbox.mkdir()
    def write(name,obj):
        path = sandbox/(name+".json")
        with path.open("xb") as f:
            f.write((json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
        return path
    def call(mode,path,book=None,wrong=False,fail=False,wrong_book=False):
        args = [sys.executable,"-I","-B","-X","utf8",str(HERE.parent/"sv.py"),"--stand",str(root),
                "cognitive-v2-"+mode,"--"+("teacher" if mode=="teach" else "review"),
                str(path),"--sha256","0"*64 if wrong else digest(path)]
        if book:
            args.extend(["--sessions",str(book),"--sessions-sha256","0"*64 if wrong_book else digest(book)])
        p = subprocess.run(args,capture_output=True,timeout=60)
        if fail:
            require(p.returncode!=0 and b"Invalid CL2" in p.stderr)
            return p.returncode
        require(p.returncode==0)
        sha,out = p.stdout.decode("utf8").strip().split(" ",1)
        dest = local(Path(out))
        require(sha==digest(dest))
        return dest
    course = tasks[:-1]+[dict(tasks[-1],consent=False)]
    teacher = write("teacher",dict(teacher=course))
    book = call("teach",teacher)
    sessions = json.loads(book.read_bytes())
    direct = train(course)
    require(sessions["sessions"]==direct)
    review = [dict(episode=x["episode"],pairs=pairs) for x in reversed(course)]
    query = write("review",dict(review=review))
    output = call("review",query,book)
    predictions = json.loads(output.read_bytes())
    expected = predict(direct,{x["episode"]:pairs for x in course})
    require([r["output"] for r in predictions["rows"]]==expected)
    require(all(r["rule"] is None for r in expected[-3:]))
    mixed = write("mixed",dict(review=review,teacher=course))
    overlap = write("overlap",dict(review=[dict(x,pairs=[example(1)]) for x in review]))
    leaked = write("leaked",dict(review=[dict(x,gold=True) for x in review]))
    rejected = dict(wrong_hash=call("teach",teacher,wrong=True,fail=True),
                    wrong_role=call("teach",query,fail=True),mixed=call("teach",mixed,fail=True),
                    overlap=call("review",overlap,book,fail=True),gold=call("review",leaked,book,fail=True),
                    review_hash=call("review",query,book,wrong=True,fail=True),
                    sessions_hash=call("review",query,book,wrong_book=True,fail=True))
    return dict(course=course,review=review,sessions=sessions,predictions=predictions,
                sha256=digest(output),rejected=rejected)


def main():
    course = list(lessons())[0:78:7]
    tasks = [dict(t,context=f"world{i}") for i,(r,t) in enumerate(course)]
    rules = [r for r,t in course]
    pairs = [example(k,2) for k in TEST]
    life = lifecycle(tasks,rules,pairs)
    files = blind(tasks,pairs)
    summary = dict(added=sum(range(1,13))*8,retained=sum(range(12))*8,interventions=4*12*8,
                   refused=len(life["errors"]),blind=len(files["predictions"]["rows"]),
                   file_refusals=len(files["rejected"]))
    save("v2-3",SOURCES+[WORKER,"cl2_lifecycle.py"],
         dict(pairs=pairs,life=life,blind=files,summary=summary))


if __name__=="__main__":
    main()
