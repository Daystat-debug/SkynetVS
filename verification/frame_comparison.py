"""Run frozen v1 and v2 on identical public inputs. External inputs go to v2 alone."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import frame_trials as old
from frame_trials import require, local, project, verify, unique

V2 = HERE/"frames_v2.py"
NEW = HERE/"frames_v2.json"
SHIFT = HERE/"frames_shift.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def measure(items,rows):
    hits,available,wrong,empty = [],0,0,0
    for item in items:
        gold,row = item["gold"],rows[item["id"]]
        ok = project(row)==gold
        hits.append(ok)
        wrong += int(not ok and row["selected"] is not None)
        empty += int(not row["candidates"])
        # First turn only. Never count excluded values or an "unknown" as a correct hypothesis.
        available += int(any(not c["excluded"] and
            [c["act"],c["operation"],next(iter(c["arguments"].values()),None),
             c["polarity"],c["addressee"],c["question"]]==gold[:6] for c in row["candidates"]))
    return dict(total=len(hits),exact=sum(hits),wrong=wrong,empty=empty,available=available,
                structured=sum(x["gold"]!=["unknown"] for x in items),
                pairs=sum(a and b for a,b in zip(hits[::2],hits[1::2],strict=True)))


def run(stand,uid,assets,*external):
    require(re.fullmatch("[0-9a-f]{12}",uid))
    require(digest(old.WORKER)=="100358e11b683aa828681899310e794e7dafc997dc028fd56dc1a9d77cc51e8f"
            and digest(Path(old.__file__))=="2967d602066df639e55ae165c097b7f4984bb3400bdbf71b691209232f5ec304"
            and digest(old.OPEN)=="fbfb355137731e9bc24a89e94ed3a633d93b0857ebffad79a3c4ebca754e9009")
    if external:
        src = local(Path(external[0]))
        require(stand in src.parents and src.suffix==".json" and src.stat().st_size<=2**20)
        raw = src.read_bytes()
        require(sha256(raw).hexdigest()==external[1])
        sets = {"blind":json.loads(raw,object_pairs_hook=unique)}
    else:
        sets = {k:json.loads(p.read_bytes(),object_pairs_hook=unique)
                for k,p in (("original",old.OPEN),("additional",NEW),("shift",SHIFT))}
    items = []
    for group in sets.values():
        require(isinstance(group,list) and 1<=len(group)<=512)
        items.extend(group)
    turns,ids = [],set()
    for item in items:
        fields = {"id","text"} if external else {"id","text","gold"}
        require(set(item) in (fields,fields|{"reply"}) and re.fullmatch("[a-z0-9_-]{1,48}",item["id"])
                and item["id"] not in ids)
        ids.add(item["id"])
        turn = {k:item[k] for k in ("text","reply") if k in item}
        require(all(type(s) is str and 0<len(s)<=256 and s.strip() and s.isprintable() for s in turn.values()))
        turns.append(turn)
    payload = json.dumps(turns,ensure_ascii=False).encode()
    report = dict(worker=digest(V2),base=digest(old.WORKER),runner=digest(Path(__file__)),
                  input=external[1] if external else [digest(old.OPEN),digest(NEW),digest(SHIFT)],
                  stage="blind" if external else "development",model=None,modes={})
    for mode in (["off"] if assets=="off" else ["off","on"]):
        args = [mode]
        if mode=="on":
            pin = json.loads((old.SRC/"resources.json").read_bytes())["nlu"]
            args.append(str(local(Path(assets)/pin["path"])))
            report["model"] = pin["sha256"]
        for worker in ([V2] if external else [old.WORKER,V2]):
            cmd = [sys.executable,"-I","-S","-B","-X","utf8",str(worker),*args]
            result = subprocess.run(cmd,input=payload,capture_output=True,timeout=90,check=True)
            rows = {}
            for item,turn,row in zip(items,turns,json.loads(result.stdout),strict=True):
                verify(turn,row)
                require(mode=="on" or not row["rank"])
                if worker==V2:
                    require(row["selected"] is None or not (row["blockers"] or row["unbound"]))
                    for c in row["candidates"]:
                        require(all(k in c["evidence"] and v in c["evidence"]
                                    for k,v in c["bindings"].items()))
                rows[item["id"]] = row
            name = mode if worker==V2 else "v1_"+mode
            record = report["modes"][name] = dict(rows=rows)
            if worker==V2 and mode=="on":
                for k,row in rows.items():
                    require(dict(row,rank=[])==report["modes"]["off"]["rows"][k])
            if not external:
                record["scores"] = {k:measure(group,rows) for k,group in sets.items()}
                print(name,record["scores"])
    out = stand/("frames-v2-"+uid+".json")
    with out.open("xb") as f:
        f.write((json.dumps(report,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(report["stage"],digest(out))
    print(out)


if __name__=="__main__":
    try:
        run(local(Path(sys.argv[1])),*sys.argv[2:])
    except Exception:
        raise SystemExit("I01 v2: invalid input, environment or worker result.") from None
