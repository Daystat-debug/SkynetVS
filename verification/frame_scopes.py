"""Compare sealed v2 and v3 processes. External runs expose v3 only and never score."""
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from frame_comparison import V2, NEW, SHIFT, digest, old
from frame_trials import require, local, verify, unique
from frame_links import measure

V3 = HERE/"frames_v3.py"
OPEN = {"original":old.OPEN,"additional":NEW,"shift":SHIFT,"links":HERE/"frames_v3.json",
        "stress":HERE/"frames_scopes.json"}


def validate(turn,row):
    verify(turn,row)
    for c in row["candidates"]:
        scope = row["scopes"][c["scope"]]
        t,a,b = scope["span"]
        require(t=="text" and 0<=a<b<=len(turn["text"]))
        ev = c["evidence"]
        require(all(k in ev and target in ev for k,target in c["bindings"].items()))
        require(all(t=="text" and a<=lo<hi<=b for t,lo,hi in ev.values()))
    if row["selected"] is not None:
        require(not row["blockers"] and not row["unbound"] and len(row["scopes"])==1
                and not row["scopes"][0]["issues"] and row["candidates"][row["selected"]]["linked"]
                and sum(not c["excluded"] for c in row["candidates"])==1)


def run(stand,uid,assets,*external):
    require(re.fullmatch("[0-9a-f]{12}",uid))
    require(digest(V2)=="02cbd5fdc6f3ccc46b8482fde928afa63807ebc1bb53aa384ebc46e0b3f725cf"
            and digest(old.WORKER)=="100358e11b683aa828681899310e794e7dafc997dc028fd56dc1a9d77cc51e8f"
            and digest(Path(old.__file__))=="2967d602066df639e55ae165c097b7f4984bb3400bdbf71b691209232f5ec304")
    if external:
        src = local(Path(external[0]))
        require(stand in src.parents and src.suffix==".json" and src.stat().st_size<=2**20)
        raw = src.read_bytes()
        from hashlib import sha256
        require(sha256(raw).hexdigest()==external[1])
        sets = {"blind":json.loads(raw,object_pairs_hook=unique)}
    else:
        sets = {k:json.loads(p.read_bytes(),object_pairs_hook=unique) for k,p in OPEN.items()}
    turns = {}
    for group in sets.values():
        require(isinstance(group,list) and 1<=len(group)<=512)
        for item in group:
            fields = {"id","text"} if external else {"id","text","gold"}
            if not external and "readings" in item:
                fields.add("readings")
            require(set(item) in (fields,fields|{"reply"}) and re.fullmatch("[a-z0-9_-]{1,48}",item["id"])
                    and item["id"] not in turns)
            turn = {k:item[k] for k in ("text","reply") if k in item}
            require(all(type(s) is str and 0<len(s)<=256 and s.strip() and s.isprintable() for s in turn.values()))
            turns[item["id"]] = turn
    payload = json.dumps(list(turns.values()),ensure_ascii=False).encode()
    report = dict(worker=digest(V3),base=digest(V2),runner=digest(Path(__file__)),
                  scorer=digest(HERE/"frame_links.py"),model=None,modes={},
                  input=external[1] if external else {k:digest(p) for k,p in OPEN.items()},
                  stage="blind" if external else "development")
    for mode in (["off"] if assets=="off" else ["off","on"]):
        args = [mode]
        if mode=="on":
            pin = json.loads((old.SRC/"resources.json").read_bytes())["nlu"]
            args.append(str(local(Path(assets)/pin["path"])))
            report["model"] = pin["sha256"]
        for worker in ([V3] if external else [V2,V3]):
            cmd = [sys.executable,"-I","-S","-B","-X","utf8",str(worker),*args]
            result = subprocess.run(cmd,input=payload,capture_output=True,timeout=90,check=True)
            rows = dict(zip(turns,json.loads(result.stdout),strict=True))
            prefix = "" if worker==V3 else "v2_"
            for key,row in rows.items():
                (validate if worker==V3 else verify)(turns[key],row)
                if mode=="on":
                    require(dict(row,rank=[])==report["modes"][prefix+"off"]["rows"][key])
                else:
                    require(not row["rank"])
            record = report["modes"][prefix+mode] = dict(rows=rows)
            if not external:
                record["scores"] = {k:measure(group,rows) for k,group in sets.items()}
                print(prefix+mode,record["scores"])
    out = stand/("frames-v3-"+uid+".json")
    with out.open("xb") as f:
        f.write((json.dumps(report,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(report["stage"],digest(out))
    print(out)


if __name__=="__main__":
    try:
        run(local(Path(sys.argv[1])),*sys.argv[2:])
    except Exception:
        raise SystemExit("I01 v3: invalid input, environment or worker result.") from None
