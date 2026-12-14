"""Run isolated processes on public inputs. Labels, IDs and scoring stay here."""
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from frame_scopes import OPEN, V3, validate
from frame_comparison import digest
from frame_trials import require, local, unique, project, SRC
from frame_links import measure

WORKER = HERE/"frames_transfer.py"
NLU = HERE/"frame_nlu.py"
PROBE = HERE/"frame_schema_probe.py"
BASE = HERE.parent/"docs/desktop/evidence/frames-v3.json"
SETS = {"development":HERE/"frames_transfer.json", "extra":HERE/"frames_transfer_extra.json"}


def predict(worker,args,turns):
    cmd = [sys.executable,"-I","-S","-B","-X","utf8",str(worker),*args]
    payload = json.dumps(list(turns.values()),ensure_ascii=False).encode()
    result = subprocess.run(cmd,input=payload,capture_output=True,timeout=90,check=True)
    return dict(zip(turns,json.loads(result.stdout,object_pairs_hook=unique),strict=True))


def check_frame(turn,row):
    if all(c["operation"]!="SEARCH_WEB" for c in row["candidates"]):
        validate(turn,row)
        return
    require((row["selected"] is None)==(row["act"]=="unknown")==bool(row["blockers"]))
    if row["selected"] is not None:
        chosen = row["candidates"][row["selected"]]
        require(chosen["linked"] and not chosen["excluded"] and chosen["act"]==row["act"]
                and not row["unbound"] and len(row["scopes"])==1 and not row["scopes"][0]["issues"]
                and sum(not c["excluded"] for c in row["candidates"])==1)
    for c in row["candidates"]:
        t,a,b = row["scopes"][c["scope"]]["span"]
        ev = c["evidence"]
        require(t=="text" and 0<=a<b<=len(turn["text"]))
        require(all(k=="text" and a<=lo<hi<=b for k,lo,hi in ev.values()))
        require(all(k in ev and target in ev for k,target in c["bindings"].items()))
        if c["operation"]=="SEARCH_WEB":
            require(c["object"]=="web" and not c["implicit"] and not c["excluded"])
            if c["arguments"]:
                _,lo,hi = ev["query"]
                require(c["arguments"]=={"query":turn["text"][lo:hi]} and c["bindings"]["query"]=="object")
                for role,ref in ev.items():
                    _,x,y = ref
                    require(role=="query" or y<=lo or x>=hi or
                            ref==ev.get("quote") and x<lo<hi<y and role in {"quote","act","addressee"})


def web(sig):
    if sig[0]=="request" and sig[1]=="SEARCH_WEB":
        return sig[2]
    if sig[0]=="clarify" and sig[1]=="SEARCH_WEB":
        return ""
    return None


def compare(items,frames,nlu):
    metrics = {}
    for system in ("frames","nlu"):
        hits = []
        m = dict(exact_query=0,changed=0,missed=0,false_web=0,no_web=0,ask=0)
        for x in items:
            key = x["id"]
            expected = web(x["gold"])
            got = (web(project(frames[key])) if system=="frames" else
                   nlu[key]["value"] if nlu[key]["skill"]=="SEARCH_WEB" else None)
            hits.append(got==expected)
            if expected is None:
                m["no_web" if got is None else "false_web"] += 1
            elif got==expected:
                m["exact_query" if expected else "ask"] += 1
            elif got:
                m["changed"] += 1
            else:
                m["missed"] += 1
        metrics[system] = dict(m,exact=sum(hits),pairs=sum(a and b for a,b in zip(hits[::2],hits[1::2],strict=True)))
    metrics["structure"] = measure(items,frames)
    return metrics


def run(stand,uid,assets,*external):
    require(re.fullmatch("[0-9a-f]{12}",uid))
    require(digest(BASE)=="26ecf98eab2754fe65a1a611ee8c8627d736fa0812b622055862fbcfbd1e6159")
    base = json.loads(BASE.read_bytes())
    require(base["worker"]==digest(V3) and base["input"]=={k:digest(p) for k,p in OPEN.items()})
    if external:
        src = local(Path(external[0]))
        require(stand in src.parents and src.suffix==".json" and src.stat().st_size<=2**20)
        raw = src.read_bytes()
        from hashlib import sha256
        require(sha256(raw).hexdigest()==external[1])
        sets = {"blind":json.loads(raw,object_pairs_hook=unique)}
    else:
        sets = {k:json.loads(p.read_bytes(),object_pairs_hook=unique) for k,p in (OPEN|SETS).items()}
    turns,new = {},{}
    for name,items in sets.items():
        require(isinstance(items,list) and 1<=len(items)<=512)
        for x in items:
            if external:
                require(set(x) in ({"id","text"},{"id","text","reply"}))
            elif name in SETS:
                require(set(x)=={"id","text","family","gold"})
            key = x["id"]
            require(re.fullmatch("[a-z0-9_-]{1,48}",key) and key not in turns)
            turns[key] = {k:x[k] for k in ("text","reply") if k in x}
            require(all(type(s) is str and 0<len(s)<=256 and s.strip() and s.isprintable()
                        for s in turns[key].values()))
            if name in SETS:
                new[key] = turns[key]
    paths = [WORKER,HERE/"frame_schemas.py",NLU,PROBE,Path(__file__),HERE/"frame_links.py",
             SRC/"language.py",SRC/"search.py",SRC/"recording.py"]
    report = dict(files={p.name:digest(p) for p in paths},base=digest(BASE),model=None,modes={},
                  input=external[1] if external else {k:digest(p) for k,p in (OPEN|SETS).items()},
                  stage="blind" if external else "development")
    for mode in (["off"] if assets=="off" else ["off","on"]):
        args = [mode]
        if mode=="on":
            pin = json.loads((SRC/"resources.json").read_bytes())["nlu"]
            args.append(str(local(Path(assets)/pin["path"])))
            report["model"] = pin["sha256"]
        rows = predict(WORKER,args,turns)
        record = report["modes"][mode] = dict(rows=rows)
        for k,r in rows.items():
            check_frame(turns[k],r)
        if not external:
            frozen = base["modes"][mode]["rows"]
            require(len(frozen)==176 and frozen=={k:rows[k] for k in turns if k not in new})
            require(frozen==predict(V3,args,{k:t for k,t in turns.items() if k not in new}))
            nlu = record["nlu"] = predict(NLU,args,new)
            require(all(nlu[k]["rank"]==rows[k]["rank"] for k in new))
            if mode=="off":
                report["probe"] = predict(PROBE,args,new)
                for k,trial in report["probe"].items():
                    require((trial is None)==(rows[k]["selected"] is None))
                    if trial:
                        require(trial["control"]["selected"] is None and trial["bound"]==rows[k])
            record["scores"] = {name:compare(sets[name],rows,nlu) for name in SETS}
            print(mode,"v3 identical",len(frozen),record["scores"])
        for field in ("rows","nlu"):
            for k,r in record.get(field,{}).items():
                require(dict(r,rank=[])==report["modes"]["off"][field][k])
    out = stand/("frames-transfer-"+uid+".json")
    with out.open("xb") as f:
        f.write((json.dumps(report,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(report["stage"],digest(out))
    print(out)


if __name__=="__main__":
    try:
        run(local(Path(sys.argv[1])),*sys.argv[2:])
    except Exception:
        raise SystemExit("I01 transfer: invalid input, environment or worker result.") from None
