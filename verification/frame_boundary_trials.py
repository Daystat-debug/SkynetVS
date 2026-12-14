"""Paired Transfer and Transfer v2 comparison. No ID or annotation enters a worker."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from frame_transfer_trials import (OPEN, SETS, BASE, WORKER, SRC, predict, check_frame,
                                   digest, require, local, unique, project, measure, web)

V2 = HERE/"frames_transfer_v2.py"
FROZEN = BASE.with_name("frames-transfer.json")
NEW = {"boundaries":HERE/"frames_boundaries.json","extra_forms":HERE/"frames_boundaries_extra.json"}
FILES = OPEN | SETS | NEW


def matches(x,row):
    """One annotated relation with an exact witness, not whole-graph credit."""
    focus = re.escape(x["focus"])
    refs = [(m.start(),m.end()) for m in re.finditer(r"(?<!\w)"+focus+r"(?!\w)",x["text"])]
    require(len(refs)==1)
    return any(edge["role"]==x["relation"] and tuple(edge["span"][1:])==refs[0]
               for edge in row.get("boundary",[]))


def verify(turn,row):
    check_frame(turn,row)
    for edge in row.get("boundary",[]):
        require(set(edge)=={"role","span","anchor","basis"} and edge["basis"])
        for t,a,b in (edge["span"],edge["anchor"]):
            require(t=="text" and 0<=a<b<=len(turn["text"]))
        if edge["role"] in {"independent","condition","uncertain"}:
            require(row["selected"] is None and not row["candidates"])


def scores(items,rows,trace):
    out = dict(structure=measure(items,rows),exact_query=0,false_web=0,changed=0,missed_query=0)
    hits = []
    for x in items:
        expected = web(x["gold"])
        actual = web(project(rows[x["id"]]))
        hits.append(actual==expected)
        if expected:
            out["exact_query" if expected==actual else "changed" if actual else "missed_query"] += 1
        if expected is None and actual is not None:
            out["false_web"] += 1
    out.update(web=sum(hits),web_pairs=sum(a and b for a,b in zip(hits[::2],hits[1::2],strict=True)))
    if trace and "focus" in items[0]:
        out["witnesses"] = sum(matches(x,rows[x["id"]]) for x in items)
    return out


def inputs(stand,external):
    if external:
        src = local(Path(external[0]))
        require(stand in src.parents and src.suffix==".json" and src.stat().st_size<=2**20)
        raw = src.read_bytes()
        require(sha256(raw).hexdigest()==external[1])
        sets = {"blind":json.loads(raw,object_pairs_hook=unique)}
    else:
        sets = {k:json.loads(p.read_bytes(),object_pairs_hook=unique) for k,p in FILES.items()}
        from frame_schemas import VERBS, SCHEMAS
        require(set(SCHEMAS)=={"OPEN_APP","SET_TIMER","SEARCH_WEB"})
        for name in NEW:
            for x in sets[name]:
                if "unseen" in x:
                    word = x["unseen"]
                    require(word not in VERBS and word in re.findall(r"\w+",x["text"].lower().replace("ё","е")))
    turns = {}
    for items in sets.values():
        require(isinstance(items,list) and 1<=len(items)<=512)
        for x in items:
            if external:
                require(set(x) in ({"id","text"},{"id","text","reply"}))
            key = x["id"]
            require(re.fullmatch("[a-z0-9_-]{1,48}",key) and key not in turns)
            turns[key] = {k:x[k] for k in ("text","reply") if k in x}
            require(all(type(s) is str and 0<len(s)<=256 and s.strip() and s.isprintable()
                        for s in turns[key].values()))
    return sets,turns


def run(stand,uid,assets,*external):
    require(re.fullmatch("[0-9a-f]{12}",uid))
    require(digest(FROZEN)=="9ea8cfdd044d626ef1404b43bcf0c6486b7b70909fe4876c9ed088a53c29a49c")
    frozen = json.loads(FROZEN.read_bytes())
    require(digest(BASE)==frozen["base"] and digest(WORKER)==frozen["files"][WORKER.name]
            and frozen["input"]=={k:digest(p) for k,p in (OPEN|SETS).items()})
    for name in ("frame_transfer_trials.py","frame_schemas.py","frame_links.py"):
        require(digest(HERE/name)==frozen["files"][name])
    sets,turns = inputs(stand,external)
    v3 = json.loads(BASE.read_bytes())
    report = dict(stage="blind" if external else "development",base=digest(FROZEN),
                  input=external[1] if external else {k:digest(p) for k,p in FILES.items()},
                  worker=digest(V2),mechanism=digest(HERE/"frame_boundaries.py"),
                  runner=digest(Path(__file__)),model=None,modes={})
    for mode in (["off"] if assets=="off" else ["off","on"]):
        args = [mode]
        if mode=="on":
            pin = json.loads((SRC/"resources.json").read_bytes())["nlu"]
            require(pin["sha256"]==frozen["model"])
            args.append(str(local(Path(assets)/pin["path"])))
            report["model"] = pin["sha256"]
        for worker in ([V2] if external else [WORKER,V2]):
            prefix = "" if worker==V2 else "transfer_"
            rows = predict(worker,args,turns)
            record = report["modes"][prefix+mode] = dict(rows=rows)
            for k,r in rows.items():
                verify(turns[k],r)
                require(dict(r,rank=[])==report["modes"][prefix+"off"]["rows"][k])
            if not external:
                old = (v3 if worker==V2 else frozen)["modes"][mode]["rows"]
                require(len(old)==(176 if worker==V2 else 256) and all(rows[k]==r for k,r in old.items()))
                if worker==V2:
                    require(all(row["rank"]==report["modes"]["transfer_"+mode]["rows"][k]["rank"]
                                for k,row in rows.items()))
                record["scores"] = {name:scores(sets[name],rows,worker==V2) for name in SETS|NEW}
                print(prefix+mode,"identical archived rows",len(old),record["scores"])
    out = stand/("frames-transfer-v2-"+uid+".json")
    with out.open("xb") as f:
        f.write((json.dumps(report,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(report["stage"],digest(out))
    print(out)


if __name__=="__main__":
    try:
        run(local(Path(sys.argv[1])),*sys.argv[2:])
    except Exception:
        raise SystemExit("I01 transfer v2: invalid input, environment or worker result.") from None
