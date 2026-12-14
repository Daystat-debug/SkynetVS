"""Two separate invocations. Phase one has no review input. Phase two has no teacher input."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from cognitive_trials import HERE,digest
from frame_trials import local,unique,require
from cl2_teacher import TABLE,POOL,POLICIES,TEST,train,predict,signature,static

SOURCES = ["cl2_blind.py","cl2_teacher.py","cl2_relation.py","cl2_session.py","cognitive_core.py",
           "cognitive_language.py","cognitive_trials.py","frame_trials.py","frames.py"]


def pins():
    return {f:digest(HERE/f) for f in SOURCES}


def parse(raw,pin):
    require(sha256(raw).hexdigest()==pin)
    return json.loads(raw.decode("utf8"),object_pairs_hook=unique)


def read(path,pin):
    p = local(Path(path))
    require(p.suffix==".json" and p.is_file() and p.stat().st_size<=4_000_000)
    return parse(p.read_bytes(),pin)


def token(x):
    return type(x)==str and re.fullmatch("[а-яА-ЯёЁa-zA-Z0-9_-]{1,48}",x)


def teach(data,pin):
    require(set(data)=={"teacher"} and type(data["teacher"])==list and 1<=len(data["teacher"])<=128)
    ids = set()
    for row in data["teacher"]:
        require(set(row)=={"episode","context","teacher","seeds","labels","consent"})
        require(all(token(row[k]) for k in ("episode","context","teacher")) and row["episode"] not in ids)
        ids.add(row["episode"])
        ys,ks = row["labels"],row["seeds"]
        require(type(row["consent"])==bool and type(ys)==list and len(ys)==40 and all(type(y)==bool for y in ys))
        require(type(ks)==list and len(ks)==2 and all(type(k)==int and k in POOL for k in ks))
        require(len({ys[POOL.index(k)] for k in ks})==2)
        require(any(ys==[t[k] for k in POOL] for t in TABLE.values()))
    return dict(schema="cl2-sessions-1",files=pins(),teacher_sha256=pin,sessions=train(data["teacher"]))


def review(book,data,session_pin,review_pin):
    require(set(book)=={"schema","files","teacher_sha256","sessions"} and
            book["schema"]=="cl2-sessions-1" and book["files"]==pins())
    sessions = book["sessions"]
    require(set(data)=={"review"} and type(data["review"])==list and
            1<=len(data["review"])<=128 and len(sessions)==3*len(data["review"]))
    pairs = {}
    for row in data["review"]:
        require(set(row)=={"episode","pairs"} and token(row["episode"]) and row["episode"] not in pairs)
        group = row["pairs"]
        require(type(group)==list and 1<=len(group)<=32)
        for pair in group:
            require(type(pair)==list and len(pair)==2 and all(type(side)==list and len(side)==5 and
                    all(type(x)==int and 0<=x<=2 for x in side) for side in pair))
            require(signature(pair) in TEST)
        pairs[row["episode"]] = group
    origins = [s["saved"]["origin"] for s in sessions]
    require(sorted((o["episode"],o["policy"]) for o in origins)==
            sorted((key,p) for key in pairs for p in POLICIES))
    outputs = predict(sessions,pairs)
    rows = []
    for s,o,result in zip(sessions,origins,outputs,strict=True):
        key = o["episode"]
        controls = static(s,pairs[key])
        require(result["rule"]==controls["rule"] and result["answers"]==controls["exhaustive"]
                ==controls["composition"] and controls["live"]==s["saved"]["current"]["live"])
        rows.append(dict(episode=key,policy=o["policy"],questions=len(s["saved"]["history"]),
                         session=s["pin"],output=result,static=controls))
    return dict(schema="cl2-predictions-1",files=pins(),sessions_sha256=session_pin,
                review_sha256=review_pin,rows=rows)


def main():
    _,root,uid,mode,path,pin,*args = sys.argv
    stand = local(Path(root))
    require(re.fullmatch("[0-9a-f]{12}",uid))
    data = read(path,pin)
    if mode=="teach" and not args:
        result = teach(data,pin)
    elif mode=="review" and len(args)==2:
        result = review(read(*args),data,args[1],pin)
    else:
        raise ValueError("mode")
    dest = stand/f"cl2-{mode}-{uid}.json"
    with dest.open("xb") as f:
        f.write((json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(digest(dest),dest)


if __name__=="__main__":
    try:
        main()
    except (ValueError,TypeError,KeyError,IndexError,OSError,RecursionError):
        raise SystemExit("Invalid CL2 file, pin or role")
