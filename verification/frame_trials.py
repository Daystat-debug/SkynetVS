"""I01 blind runner. The worker never receives IDs, expected readings or scores."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
LAB = Path("D:/SkynetVS-Lab")
WORKER = HERE/"frames.py"
OPEN = HERE/"frames.json"
SRC = HERE.parent/"src/skynet"


def require(ok):
    if not ok:
        raise ValueError("frames contract")


def unique(items):
    require(len(dict(items))==len(items))
    return dict(items)


def local(path):
    require(LAB in path.parents and path.resolve()==path and ".." not in path.parts)
    return path


def project(row):
    """Fixed observable signature. Unknown has no positive slot or operation credit."""
    if row["selected"] is None:
        return ["unknown"]
    f = row["candidates"][row["selected"]]
    value = next(iter(f["arguments"].values()),None)
    answer = row.get("answer") or {}
    return [f["act"],f["operation"],value,f["polarity"],f["addressee"],f["question"],
            answer.get("app",answer.get("seconds"))]


def verify(item,row):
    def evidence(ref):
        turn,a,b = ref
        require(turn in ("text","reply") and 0<=a<b<=len(item[turn]) and item[turn][a:b].strip())

    require((row["act"]=="unknown")==(row["selected"] is None))
    for f in row["candidates"]:
        require(f["operation"] in ("SET_TIMER","OPEN_APP") and
                {"act","operation","object","polarity","addressee",*f["arguments"]}<=f["evidence"].keys())
        require(("question" in f["evidence"])==(f["act"]=="clarify"))
        for ref in f["evidence"].values():
            evidence(ref)
    if row["selected"] is not None:
        selected = row["candidates"][row["selected"]]
        require(not selected["excluded"] and row["act"]==selected["act"])
    if row.get("answer"):
        require(row["act"]=="clarify")
        for refs in row["answer"]["evidence"].values():
            for ref in refs:
                evidence(ref)


def run(stand,uid,assets,*external):
    require(re.fullmatch("[0-9a-f]{12}",uid))
    source = local(Path(external[0])) if external else OPEN
    require((not external or stand in source.parents and source.suffix==".json") and source.stat().st_size<=2**20)
    raw = source.read_bytes()
    digest = sha256(raw).hexdigest()
    require(not external or digest==external[1])
    items = json.loads(raw,object_pairs_hook=unique)
    require(isinstance(items,list) and 1<=len(items)<=512)
    inputs,ids = [],set()
    for item in items:
        fields = {"id","text"} if external else {"id","text","gold"}
        require(set(item) in (fields,fields|{"reply"}) and re.fullmatch("[a-z0-9_-]{1,48}",item["id"])
                and item["id"] not in ids)
        ids.add(item["id"])
        turn = {k:item[k] for k in ("text","reply") if k in item}
        require(all(type(s) is str and 0<len(s)<=256 and s.strip() and s.isprintable() for s in turn.values()))
        inputs.append(turn)
    # Separate mechanism check over the entire catalog, excluded from development metrics.
    probes = []
    if not external:
        apps = json.loads((SRC/"entities.json").read_bytes())["APP"]
        for alias in sorted({s.lower().replace("ё","е") for a in apps for s in [a["title"],*a["aliases"]]}):
            probes.extend([{"text":"мне бы "+alias},{"text":"«мне бы "+alias+"»"}])
    payload = json.dumps(inputs+probes,ensure_ascii=False).encode()
    report = dict(worker=sha256(WORKER.read_bytes()).hexdigest(),runner=sha256(Path(__file__).read_bytes()).hexdigest(),
                  input=digest,stage="blind" if external else "development",model=None,modes={})
    for mode in (["off"] if assets=="off" else ["off","on"]):
        cmd = [sys.executable,"-I","-S","-B","-X","utf8",str(WORKER),mode]
        if mode=="on":
            pin = json.loads((SRC/"resources.json").read_bytes())["nlu"]
            cmd.append(str(local(Path(assets)/pin["path"])))
            report["model"] = pin["sha256"]
        result = subprocess.run(cmd,input=payload,capture_output=True,timeout=90,check=True)
        predictions = json.loads(result.stdout)
        for turn,row in zip(inputs+probes,predictions,strict=True):
            verify(turn,row)
            require(mode=="on" or not row["rank"])
        current = dict(rows={item["id"]:r for item,r in zip(items,predictions[:len(items)],strict=True)})
        if not external:
            current["catalog"] = [[turn["text"],r["act"],r["reason"],r["rank"]]
                                  for turn,r in zip(probes,predictions[len(items):],strict=True)]
            hits = [project(r)==item["gold"] for r,item in zip(current["rows"].values(),items,strict=True)]
            current.update(exact=sum(hits),pairs=sum(a and b for a,b in zip(hits[::2],hits[1::2],strict=True)))
            print(mode,"exact",current["exact"],"/",len(hits),"pairs",current["pairs"],"/",len(hits)//2)
        report["modes"][mode] = current
    out = stand/("frames-"+uid+".json")
    with out.open("xb") as f:
        f.write((json.dumps(report,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode())
    print(report["stage"],sha256(out.read_bytes()).hexdigest())
    print(out)


if __name__=="__main__":
    try:
        run(local(Path(sys.argv[1])),*sys.argv[2:])
    except Exception:
        raise SystemExit("I01 frames: invalid input, environment or worker result.") from None
