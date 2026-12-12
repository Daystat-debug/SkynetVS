"""Small, offline, counterbalanced comparisons; shadows can never dispatch."""
import json
import sys
import platform
from pathlib import Path
from dataclasses import astuple, asdict
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs/maintenance/a3_transfer"
LAB = Path("D:/SkynetVS-Lab")
BASE = "7154080cdb6aa873a9a9c41d636e712dac60619b"
sys.path[:0] = [str(HERE),str(HERE.parent/"a3_context")]
from material import read, old, require, label, CATALOG, obs, lex
from benchmarks import simulate
from skynet_context.decide import predict
from corpus import normalized
from skynet_context.scope import covers, project, certify
from skynet_nlu.decode import analyze
from skynet_nlu.surface import boundary
from models import train, proposals

ARMS = ("base","local","nearest","bag","order")


def table(name):
    return [s.split("\t") for s in (HERE/name).read_text(encoding="utf-8").splitlines()]


def examples():
    anchor = [(t,label(g)) for t,g in table("lessons.tsv")]
    pairs = {}
    for family,core,goal,yes,no,stop in table("pairs.tsv"):
        require(yes.count("@")==no.count("@")==1, "slot")
        pair = [(yes.replace("@",core),label("request "+goal)),(no.replace("@",core),label(stop))]
        pairs.setdefault(family,[]).append((pair,core))
    require(len(anchor)==24 and len(pairs)==12 and all(len(v)==2 for v in pairs.values()),"size")
    return anchor,pairs


def observations(family,index,pair):
    obs_rows,truth = [],[]
    for j,(text,frame) in enumerate(pair):
        uid = family+"-"+str(index)+"-"+str(j)
        obs_rows.append(dict(id=uid,group=family,text=text,mode="command",variants=[],reply="",fault=""))
        truth.append(dict(id=uid,kind="direct" if not j else "blocked",
                          stratum="context" if not j else "blocked",frame=frame,
                          expected=frame[1:3] if not j else None))
    return obs_rows,truth


def batches():
    anchor,pairs = examples()
    names = list(pairs)
    all_rows = [p for name in names for p,_ in pairs[name]]
    full = anchor+[row for pair in all_rows for row in pair]
    known = [normalized(text) for text,_ in full]
    require(len(known)==len(set(known)), "duplicate lesson")
    for n,name in enumerate(names):
        rows = [p for k in names if k!=name for p,_ in pairs[k]]
        for j,(pair,core) in enumerate(pairs[name]):
            other,other_core = pairs[name][1-j]
            # Replace a pair in the support's domain. Keep its position fixed.
            drop = rows.index(pairs[names[(n+1)%len(names)]][1-j][0])
            changed = [(text,other[1-i][1]) for i,(text,_) in enumerate(other)]
            synthetic = [(text.replace(other_core,core),pair[i][1]) for i,(text,_) in enumerate(other)]
            for regime,support in (("cold",rows[drop]),("one",other),("reverse",changed)):
                selected = rows.copy()
                selected[drop] = support
                lessons = anchor+[r for p in selected for r in p]
                require(len(lessons)==68,"lessons")
                seen = {normalized(t) for t,_ in lessons}
                require(not any(normalized(t) in seen for t,_ in pair),"overlap")
                yield regime,name,j,lessons,*observations(name,j,pair)
                if regime=="one":
                    require(not any(normalized(t) in seen for t,_ in synthetic),"control")
                    yield "swap",name,j,lessons,*observations(name,j,synthetic)
    items,key = read(HERE/"fresh.tsv")
    free = [normalized(t["text"]) for t in items]
    require(len(free)==len(set(free))==50 and not set(free).intersection(known),"free")
    require([sum(y["stratum"]==s for y in key) for s in
             ("short","context","clarify","blocked")]==[10,20,4,16],"shape")
    yield "free","free",0,full,items,key


def witnesses(x):
    """Diagnostic upper bound only. Enumerate certificates, never act on them."""
    tokens = lex(x.text,x.catalog)
    if boundary(x,tokens):
        return []
    try:
        partitions = covers(tokens)
    except ValueError:
        return []
    records = []
    for links in partitions:
        try:
            y,index = project(x,links)
        except ValueError:
            continue
        for proof in analyze(y).options:
            d = certify(x,links,proof)
            records.append(dict(frame=list(astuple(proof.frame)),links=list(map(asdict,links)),
                                reason=d.reason,question=d.question,effect=list(d.effect)))
    return records


def run(items,weights):
    rows,times = [],[]
    for item in items:
        x = obs(item)
        t = perf_counter_ns()
        raw = proposals(x.text,x.catalog,weights)
        u = perf_counter_ns()
        prior = simulate(predict(x,item["reply"]),item["fault"])
        v = perf_counter_ns()
        times.append(dict(id=item["id"],shadow=u-t,base=v-u))
        require(max(u-t,v-u)<10**9, "budget")
        require(all(1<=len(a["options"])<=8 for a in raw["views"].values()), "limit")
        rows.append(dict(id=item["id"],base=prior,shadow=raw,oracle=witnesses(x)))
    return rows,times


def sources():
    files = [*HERE.glob("*.py"),*HERE.glob("*.tsv"),OUT/"protocol.md",OUT/"design.md"]
    # Pin all imported project modules, including helpers shared with earlier tests.
    files += [p for m in list(sys.modules.values()) if (f:=getattr(m,"__file__",None))
              and (p:=Path(f).resolve()).is_relative_to(ROOT) and p.suffix==".py"]
    return {p.relative_to(ROOT).as_posix():old.sha(p.read_bytes().replace(b"\r\n",b"\n"))
            for p in set(files)}


def collect():
    records,weights,keys,times = {},{},{},{}
    for regime,name,j,lessons,items,key in batches():
        pin = old.sha(old.encode(lessons))
        if pin not in weights:
            teacher = records[f"one/{name}/{j}"]["pin"] if regime=="reverse" else pin
            roles = weights[teacher]["lessons"] if teacher!=pin else lessons
            weights[pin] = dict(lessons=lessons,role_source=teacher,model=train(lessons,CATALOG,roles))
        tag = f"{regime}/{name}/{j}"
        result,times[tag] = run(items,weights[pin]["model"])
        records[tag] = dict(pin=pin,inputs=items,rows=result)
        keys[tag] = key
    return dict(records=records,weights=weights),keys,times


def cli():
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sys.version_info[:2]==(3,12),"isolated")
    path = Path(sys.argv[1]).resolve()
    require(path.is_relative_to(LAB.resolve(strict=True)) and not path.exists(),"new lab")
    path.mkdir()
    raw,keys,times = collect()
    old.save(path/"stream.json.gz",raw)
    old.save(path/"truth.json.gz",keys)
    old.save(path/"times.json.gz",times)
    old.save(path/"environment.json",dict(version=sys.version,host=platform.platform(),
             processor=platform.processor(),machine=platform.machine()))
    print("batches",len(raw["records"]),"models",len(raw["weights"]),
          "stream",old.sha((path/"stream.json.gz").read_bytes()))


if __name__=="__main__":
    cli()
