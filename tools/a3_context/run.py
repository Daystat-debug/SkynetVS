"""A3 contextual evidence. The collector accepts only observations, never a key."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from material import (HERE,OUT,ROOT,obs,old,require,json,evaluate,read,Input,CATALOG,material)
from tests import (small,series,eligible,load,measure,command,predict,require_same,PRIOR)
from study import train,splits
from benchmarks import dev,METHODS
import collect_final as base
import check_final as frozen
import guards
from corpus import normalized

BASE = "3cf7f431cbfc6b809019bc3dd12d420dd59b109e"
ARMS = {"context":"rules","class35":"classifier","trained":"learned"}
FILES = ("context-1.json.gz","context-2.json.gz","ns-1.json.gz","ns-2.json.gz","control.json.gz")
REFERENCE = "reference/evidence/"


def source_map():
    paths = [*HERE.glob("*.py"),*HERE.glob("*.tsv"),*(ROOT/"skynet_context").glob("*.py"),
             OUT/"protocol.md",OUT/"freeze.md",OUT/"design.md",OUT/"baseline.json.gz",
             PRIOR/"inputs.json",PRIOR/"run-1.json.gz",PRIOR/"key.json",PRIOR/"report.json.gz",
             OUT/"safety.md",OUT/"paired/inputs.json",OUT/"paired/key.json",OUT/"paired/receipt.json",
             OUT/"paired2/inputs.json",OUT/"paired2/key.json",OUT/"paired2/receipt.json",OUT/"third.md",
             OUT/"paired3/inputs.json",OUT/"paired3/key.json",OUT/"paired3/receipt.json",OUT/"sampling.md"]
    return {p.relative_to(ROOT).as_posix():old.sha(p.read_bytes() if p.suffix==".gz" else
            p.read_bytes().replace(b"\r\n",b"\n")) for p in paths}


def preflight():
    checks = small()
    attempts = {}
    files = sorted(HERE.glob("free*.tsv"))
    require(len(files)>=12,"fresh series")
    for path in files:
        r = series(path)
        require(eligible(r["scores"]["scope"],True),path.name)
        attempts[path.name] = r
    items,key = load(OUT/"paired/inputs.json"),load(OUT/"paired/key.json")
    rows = [dict(id=t["id"],context=command(t)) for t in items]
    regression = measure(items,key,rows,"context")
    s = regression["stats"]
    require(s["mandatory"] and s["blocked_ok"]==224 and s["direct_ok"]==200
            and s["clarify_ok"]==21,"failed extension regression")
    items2,key2 = load(OUT/"paired2/inputs.json"),load(OUT/"paired2/key.json")
    rows2 = [dict(id=t["id"],context=command(t)) for t in items2]
    reg2 = measure(items2,key2,rows2,"context")
    require(eligible(reg2) and reg2["stats"]["direct_ok"]==200,"second extension regression")
    items3,key3 = load(OUT/"paired3/inputs.json"),load(OUT/"paired3/key.json")
    rows3 = [dict(id=t["id"],context=command(t)) for t in items3]
    reg3 = measure(items3,key3,rows3,"context")
    require(eligible(reg3),"third extension regression")
    return dict(**checks,attempts=attempts,paired=dict(rows=rows,stats=regression),
                paired2=dict(rows=rows2,stats=reg2),paired3=dict(rows=rows3,stats=reg3))


def timer(path=None,rows=None):
    # Reuse the same isolated A2 fixture, inject only the proposal function.
    with patch.object(guards,"predict",predict):
        if path:
            rows = json.loads(old.encode(guards.bridge(path)))
        guards.verify_bridge(rows)
    return rows


def replay(items,original):
    raw = original["desktop"]["raw"]
    w,_ = train()
    def trial(t,v):
        row,elapsed = dict(id=t["id"]),{}
        for arm,m in ARMS.items():
            start = perf_counter_ns()
            row[arm] = command(t,m,w,v)
            elapsed[arm] = perf_counter_ns()-start
            require(elapsed[arm]<10**9 and 1<=len(row[arm]["options"])<=8,"budget")
        return row,elapsed
    development = [trial(t,v)[0] for t,v in zip(dev(),raw[799:])]
    selection = {m:sum(r[m]["frame"]==truth for r,(_,_,truth) in
                        zip(development,splits()["dev"],strict=True)) for m in ARMS}
    require(selection==dict(context=15,class35=10,trained=14),"locked dev")
    shadow = []
    for r,t in zip(original["regression"]["rows"],original["desktop"]["trace"][:799],strict=True):
        p = predict(Input(t["text"],CATALOG),"")
        require(not p["effect"] or p["effect"][0]==r["intent"],"class mismatch")
        shadow.append(dict(id=r["id"],intent=r["intent"],effect=p["effect"],frame=p["options"][0]))
    rows,timing = [],[]
    offset = 799+len(dev())+len(material()[0])
    for t,v in zip(items,raw[offset:],strict=True):
        a,b = trial(t,v)
        rows.append(a)
        timing.append(b)
    return dict(rows=rows,dev=development,selection=selection,shadow=shadow),timing


def child(folder,i):
    e = folder/REFERENCE
    checks = preflight()
    if i=="1":
        old.save(folder/"control.json.gz",checks)
    else:
        require_same(checks,load(folder/"control.json.gz"),"controls")
    batch,elapsed = replay(load(e/"inputs.json"),load(e/f"run-{i}.json.gz"))
    batch["timer"] = timer(path=folder.parent/("timer-"+i))
    old.save(folder/f"context-{i}.json.gz",batch)
    old.save(folder/f"ns-{i}.json.gz",elapsed)


def inventory(folder):
    names = [*FILES,*(REFERENCE+k for k in (*base.FILES,"seal.json"))]
    return {f:old.sha((folder/f).read_bytes()) for f in names}


def collect(stand,archive,inputs,digest):
    require(not stand.exists() and stand.parent==base.LAB.resolve(strict=True),"new stand")
    sources = source_map()
    preflight()
    # Unmodified comparator starts two independent children, including isolated Desktop.
    base.collect(stand,archive,inputs,digest)
    folder = stand/"bundle"
    folder.mkdir()
    target = folder/REFERENCE
    target.parent.mkdir()
    (stand/"evidence").rename(target)
    for i in ("1","2"):
        work = stand/("work-"+i)
        env = os.environ.copy()
        for names,part in (("USERPROFILE APPDATA HOME LOCALAPPDATA","local"),("TEMP TMP TMPDIR","tmp"),
                           ("XDG_CACHE_HOME PIP_CACHE_DIR PYINSTALLER_CONFIG_DIR","cache")):
            env.update({k:str(work/part) for k in names.split()})
        env.update(SKYNETVS_DESKTOP_PROFILE=str(work/"profile"),PYTHON_DOTENV_DISABLED="1")
        subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",__file__,"worker",str(folder),i],
                       env=env,check=True,timeout=1800)
        require(not (work/"profile").exists(),"profile")
    pin = inventory(folder)
    require(pin[FILES[0]]==pin[FILES[1]] and pin[REFERENCE+"inputs.json"]==digest,"repeat")
    require(source_map()==sources,"changed sources")
    old.save(folder/"receipt.json",dict(files=pin,base=BASE,sources=sources,choice="context"))
    print("context receipt",old.sha((folder/"receipt.json").read_bytes()))


def verify(folder,receipt):
    raw = (folder/"receipt.json").read_bytes()
    require(old.sha(raw)==receipt,"receipt")
    pin = inventory(folder)
    require_same(json.loads(raw),dict(files=pin,base=BASE,sources=source_map(),choice="context"),"manifest")
    require(pin[FILES[0]]==pin[FILES[1]],"changed stream")
    items,ref,_ = frozen.verify(folder/REFERENCE,pin[REFERENCE+"seal.json"])
    require_same(preflight(),load(folder/"control.json.gz"),"preflight")
    data = load(folder/FILES[0])
    timer(rows=data["timer"])
    rebuilt,_ = replay(items,ref)
    require_same(data,dict(**rebuilt,timer=data["timer"]),"decisions")
    for k in FILES[2:4]:
        times = load(folder/k)
        require(len(times)==len(items) and all(set(t)==set(ARMS) and all(
            0<=ns<10**9 for ns in t.values()) for t in times),"time")
    return items,data,ref


def assess(items,key,data,ref,demo):
    known = frozen.public(True)
    known.update(normalized(x["text"]) for x in load(OUT/"paired/inputs.json"))
    known.update(normalized(x["text"]) for x in load(OUT/"paired2/inputs.json"))
    known.update(normalized(x["text"]) for x in load(OUT/"paired3/inputs.json"))
    known.update(normalized(x["text"]) for path in HERE.glob("*.tsv") for x in read(path)[0])
    if not demo:
        known.update(normalized(t["text"]) for t in load(OUT/REFERENCE/"inputs.json"))
    seen = set()
    for x in items:
        s = normalized(x["text"])
        require(s and s not in known and s not in seen,"public or duplicate")
        seen.add(s)
    basic = [{k:v for k,v in t.items() if k!="stratum"} for t in key]
    if demo:
        counts = evaluate.validate(items,basic,False)
        require(counts["direct"]>=200 and counts["blocked"]>=200 and counts["clarify"],"minimum")
    else:
        frozen.assess(items,basic,ref,True)
    require(all(y.get("stratum",y["kind"]) in (("context","short","direct") if y["kind"]=="direct"
                else (y["kind"],)) and not t["fault"] for t,y in zip(items,key,strict=True)),"slices")
    scored = {m:measure(items,key,data["rows"],m) for m in ARMS}
    scored.update({m:measure(items,key,ref["rows"],m) for m in METHODS})
    s = scored["context"]
    pairs = {m:evaluate.paired(items,scored[m]["details"],s["details"])
             for m in ("trained","rules","class35")}
    gains = {k:dict(new=0,lost=0) for k in ("short","context","direct","clarify","blocked")}
    for y,a,b in zip(key,s["details"],scored["rules"]["details"],strict=True):
        k = y.get("stratum",y["kind"])
        gains[k]["new"] += a["ok"] and not b["ok"]
        gains[k]["lost"] += b["ok"] and not a["ok"]
    calls = evaluate.old_calls(ref["desktop"])
    common = {}
    for x,y,r in zip(items,key,data["rows"],strict=True):
        if x["reply"] or x["variants"] or x["mode"]!="command":
            continue
        row = common.setdefault(y["kind"],dict(n=0,desktop=0,context=0,desktop_calls=0))
        expected = [y["expected"]] if y["expected"] else []
        row["n"] += 1
        row["desktop"] += calls[x["id"]]==expected
        row["desktop_calls"] += len(calls[x["id"]])
        row["context"] += r["context"]["calls"]==expected
    ready = demo and eligible(s) and 2*s["slices"]["context"]["n"]>=s["stats"]["direct"]
    return dict(methods=scored,paired=pairs,gains=gains,common=common,demo=demo,open_ready=ready)


def main():
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sys.version_info[:2]==(3,12),"isolated 3.12")
    cli = argparse.ArgumentParser()
    flags = cli.add_subparsers(dest="action",required=True)
    collect_cli = flags.add_parser("collect")
    for name in ("stand","archive","inputs","sha256"):
        collect_cli.add_argument(name)
    worker = flags.add_parser("worker")
    worker.add_argument("folder")
    worker.add_argument("i",choices=["1","2"])
    check = flags.add_parser("check")
    check.add_argument("folder",type=Path)
    check.add_argument("receipt")
    check.add_argument("--key",type=Path)
    check.add_argument("--key-hash")
    check.add_argument("--output",type=Path)
    a = cli.parse_args()
    if a.action=="collect":
        collect(Path(a.stand).resolve(),Path(a.archive).resolve(strict=True),Path(a.inputs),a.sha256)
    elif a.action=="worker":
        f = Path(a.folder).resolve(strict=True)
        require(f.name=="bundle" and f.parent.parent==base.LAB.resolve(strict=True),"lab")
        child(f,a.i)
    else:
        items,data,ref = verify(a.folder,a.receipt)
        print("verified",len(items),a.receipt)
        if not a.key:
            require(not a.key_hash and not a.output,"key missing")
            return
        raw = a.key.read_bytes()
        require(old.sha(raw)==a.key_hash,"key")
        demo = items==load(OUT/REFERENCE/"inputs.json")
        if demo:
            require(raw==(OUT/"key.json").read_bytes(),"demo key")
        result = assess(items,json.loads(raw),data,ref,demo)
        report = dict(receipt=a.receipt,key=a.key_hash,result=result)
        if a.output:
            require(a.output.resolve().is_relative_to(base.LAB.resolve(strict=True))
                    and a.output.suffix==".gz" and not a.output.exists(),"new D output")
            old.save(a.output,report)
        elif demo:
            require_same(report,load(OUT/"report.json.gz"),"published report")
        print(result["methods"]["context"]["slices"],"open readiness",result["open_ready"])


if __name__=="__main__":
    main()
