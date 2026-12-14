"""Controller outside the sealed worker. Only the simulator owns the membership table."""
from contextlib import contextmanager
from pathlib import Path
import json
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl3_learner import PATHS,POOL,TEST,check,digest,record
from cognitive_trials import HERE

SOURCES = ["cl3_space.py","cl3_learner.py","cl3_course.py","cognitive_core.py",
           "cognitive_language.py","frames.py","cognitive_trials.py","frame_trials.py"]


@contextmanager
def worker():
    cmd = [sys.executable,"-I","-S","-B","-X","utf8",str(HERE/"cl3_learner.py")]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        def exchange(request):
            proc.stdin.write(json.dumps(request,ensure_ascii=False).encode()+b"\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())
        try:
            yield exchange
        finally:
            proc.stdin.close()
            check(proc.wait(timeout=10)==0)


def request(prefix,mode,limit,seeds):
    req = dict(mode=mode,limit=limit,seeds=seeds)
    if mode=="static":
        req["history"] = [dict(name=s["name"],source=s["proposal"],approved=bool(s["card"]),
                               observations=s["seeds"]+[[t["k"],t["reply"]] for t in s["turns"]])
                          for s in prefix]
    elif mode not in ("off","scratch","scratch2"):
        req["records"] = [s["card"] for s in prefix if s["card"]]
    return req


def proposal(s):
    return digest([s[k] for k in ("course","name","teacher","mode","limit","prefix","seeds","turns","end")])


def learn(exchange,course,task,prefix,mode,limit):
    labels = dict(zip(POOL,task["labels"],strict=True))
    seeds = [[k,labels[k]] for k in task["seeds"]]
    req = request(prefix,mode,limit,seeds)
    view = exchange(req)
    turns = []
    while "k" in view:
        k = view["k"]
        check(k not in [x for x,y in seeds]+[t["k"] for t in turns] and len(turns)<limit)
        answer = labels[k]
        turns.append(dict(view,reply=answer))
        view = exchange(dict(reply=answer))
    s = dict(course=course,name=task["name"],teacher=task["teacher"],mode=mode,limit=limit,
             prefix=[x["pin"] for x in prefix],seeds=seeds,turns=turns,end=view,
             proposal=None,approval=None,card=None)
    if view["state"]=="offer":
        s["proposal"] = proposal(s)
        agrees = all(bool(view["value"]>>k & 1)==y for k,y in labels.items())
        grant = task["consent"] and agrees
        s["approval"] = dict(teacher=task["teacher"],proposal=s["proposal"],consent=grant)
        if grant:
            bank = [x["card"] for x in prefix if x["card"]]
            s["card"] = record(s["name"],s["proposal"],view["tree"],bank)
            check(s["card"]["value"]==view["value"])
    return dict(s,pin=digest(s)),req


def train(courses,benchmark=None):
    rows = []
    with worker() as exchange:
        for course in courses:
            prefix = []
            for task in course["tasks"]:
                paths = list(PATHS)
                sessions = []
                for limit in ([7,12] if task["group"]=="linked" else [7]):
                    if limit==12:
                        paths = ["memory","scratch","scratch2"]
                    for mode in paths:
                        s,req = learn(exchange,course["id"],task,prefix,mode,limit)
                        sessions.append(s)
                        if benchmark is not None and task["group"]=="linked" and limit==7:
                            benchmark.setdefault(mode,[]).append([req,[t["reply"] for t in s["turns"]]])
                rows.append(dict(group=task["group"],sessions=sessions))
                prefix.append(sessions[0])
    return rows


def scalar(tree,k,lookup):
    if type(tree)==int:
        return bool(k & (1<<tree))
    if type(tree)==str:
        return scalar(lookup[tree],k,lookup)
    op,a,b = tree
    x,y = scalar(a,k,lookup),scalar(b,k,lookup)
    return {"&":x and y,"|":x or y,"^":x!=y}[op]


def predict(session,codes,lookup):
    card = session["card"]
    if not card:
        return [None]*len(codes)
    result = [scalar(card["tree"],k,lookup) for k in codes]
    check(result==[bool(card["value"]>>k & 1) for k in codes])
    return result
