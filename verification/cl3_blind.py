"""Separate, pinned external phases. Prediction only evaluates previously approved trees."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cl3_course import PATHS,POOL,SOURCES,TEST,check,digest,learn,predict,proposal,record,train,worker
from cognitive_trials import HERE,digest as file_hash
from frame_trials import local,unique

ARMS = [(m,7) for m in PATHS]+[(m,12) for m in ("memory","scratch","scratch2")]


def pins():
    return {f:file_hash(HERE/f) for f in SOURCES+["cl3_blind.py"]}


def load(path,pin):
    p = local(Path(path))
    check(p.suffix==".json" and p.is_file() and p.stat().st_size<=32_000_000)
    raw = p.read_bytes()
    check(sha256(raw).hexdigest()==pin)
    return json.loads(raw.decode("utf8"),object_pairs_hook=unique)


def token(value):
    return type(value)==str and re.fullmatch("[a-zA-Z0-9_-]{1,32}",value)


def donor(ids,lengths,key):
    same = [c for c,n in zip(ids,lengths,strict=True) if n==lengths[ids.index(key)]]
    return same[(same.index(key)+1)%len(same)] if len(same)>1 else None


def teach(data,pin):
    check(set(data)=={"courses"} and type(data["courses"])==list and 1<=len(data["courses"])<=48)
    courses,ids,lengths = [],[],[]
    for c in data["courses"]:
        check(set(c)=={"id","tasks"} and token(c["id"]) and c["id"] not in ids)
        ids.append(c["id"])
        tasks = c["tasks"]
        check(type(tasks)==list and 1<=len(tasks)<=12)
        lengths.append(len(tasks))
        names = set()
        for t in tasks:
            check(set(t)=={"name","teacher","seeds","labels","consent"})
            check(token(t["teacher"]) and token(t["name"]) and t["name"] not in names)
            names.add(t["name"])
            ks,labels = t["seeds"],t["labels"]
            check(type(t["consent"])==bool and type(labels)==list and len(labels)==len(POOL)
                  and all(type(y)==bool for y in labels))
            check(type(ks)==list and len(ks)==2 and all(type(k)==int and k in POOL for k in ks))
            check(len({labels[POOL.index(k)] for k in ks})==2)
        # Uniform budgets for every external lesson. No grouping label reaches the worker.
        courses.append(dict(id=c["id"],tasks=[dict(t,group="linked") for t in tasks]))
    check(sum(lengths)<=192)
    rows = iter(train(courses))
    sets = {c["id"]:[next(rows)["sessions"] for _ in c["tasks"]] for c in courses}
    with worker() as exchange:
        for c in courses:
            key = c["id"]
            other = donor(ids,lengths,key)
            if other is None:
                continue
            for i,t in enumerate(c["tasks"][1:],1):
                rotated,_ = learn(exchange,key,t,[z[0] for z in sets[other][:i]],"memory",7)
                sets[key][i].append(rotated)
    return dict(schema="cl3-sessions-1",files=pins(),teacher_sha256=pin,
                courses=[dict(id=k,lessons=sets[k]) for k in ids])


def evaluate(s,prefix,codes):
    check(s["pin"]==digest({k:v for k,v in s.items() if k!="pin"}) and
          s["prefix"]==[x["pin"] for x in prefix])
    card,end = s["card"],s["end"]
    records = [x["card"] for x in prefix if x["card"]]
    if end["state"]=="offer":
        check(s["proposal"]==proposal(s) and s["approval"]==dict(
              proposal=s["proposal"],teacher=s["teacher"],consent=bool(card)))
        if card is not None:
            check(card==record(s["name"],s["proposal"],end["tree"],records) and card["value"]==end["value"])
    else:
        check(card is None and s["approval"] is None and s["proposal"] is None)
    lookup = {r["id"]:r["tree"] for r in records}
    check(not card or s["mode"] not in ("scratch","scratch2","off") or not card["deps"])
    return predict(s,codes,lookup)


def review(book,data,session_pin,review_pin):
    check(set(book)=={"schema","files","teacher_sha256","courses"} and
          book["schema"]=="cl3-sessions-1" and book["files"]==pins())
    check(set(data)=={"review"} and type(data["review"])==list and 1<=len(data["review"])<=192)
    tests = {}
    for q in data["review"]:
        check(set(q)=={"course","name","pairs"} and token(q["course"]) and token(q["name"]))
        key = q["course"],q["name"]
        pairs = q["pairs"]
        check(key not in tests and type(pairs)==list and 1<=len(pairs)<=32)
        codes = []
        for pair in pairs:
            check(type(pair)==list and len(pair)==2 and all(type(x)==int and 0<=x<64 for x in pair))
            k = pair[0]^pair[1]
            check(k in TEST)
            codes.append(k)
        tests[key] = codes
    sets = {c["id"]:c["lessons"] for c in book["courses"]}
    check(len(sets)==len(book["courses"]))
    lengths = [len(g) for g in sets.values()]
    rows = []
    for course,tasks in sets.items():
        other = donor(list(sets),lengths,course)
        for i,sessions in enumerate(tasks):
            name = sessions[0]["name"]
            codes = tests.pop((course,name))
            arms = ARMS+([("memory",7)] if i and other else [])
            for j,(s,(mode,limit)) in enumerate(zip(sessions,arms,strict=True)):
                source = course if j<len(ARMS) else other
                prefix = [z[0] for z in sets[source][:i]]
                check((s["course"],s["name"],s["mode"],s["limit"])==(course,name,mode,limit)
                      and len(s["turns"])<=limit and s["seeds"]==sessions[0]["seeds"])
                answers = evaluate(s,prefix,codes)
                rows.append(dict(course=course,name=name,mode=mode if source==course else "rotated",
                                 limit=limit,prior=source,session=s["pin"],questions=len(s["turns"]),
                                 approved=s["card"] is not None,answers=answers))
    check(not tests)
    return dict(schema="cl3-predictions-1",files=pins(),sessions_sha256=session_pin,
                review_sha256=review_pin,rows=rows)


def main():
    _,root,uid,mode,path,pin,*args = sys.argv
    stand = local(Path(root))
    check(re.fullmatch("[0-9a-f]{12}",uid))
    data = load(path,pin)
    if mode=="teach" and not args:
        result = teach(data,pin)
    elif mode=="review" and len(args)==2:
        result = review(load(*args),data,args[1],pin)
    else:
        raise ValueError("mode")
    dest = stand/f"cl3-{mode}-{uid}.json"
    with dest.open("xb") as f:
        f.write((json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(file_hash(dest),dest)


if __name__=="__main__":
    try:
        main()
    except (ValueError,TypeError,KeyError,IndexError,OSError,RecursionError):
        raise SystemExit("Invalid CL3 file, pin or role")
