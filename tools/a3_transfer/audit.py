"""Score immutable shadow predictions separately from observed simulator outcomes."""
import sys
import json
import gzip
import random
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from transfer import (OUT, BASE, ARMS, LAB, old, require, collect, sources, lex, CATALOG, normalized)



def load(file):
    b = file.read_bytes()
    return json.loads(gzip.decompress(b) if file.suffix==".gz" else b)


def interval(delta):
    # Two paired trials per construction. Equal family weights.
    rng = random.Random(3051)
    n = len(delta)
    require(n==12,"groups")
    samples = sorted(sum(rng.choices(delta,k=n)) for _ in range(10000))
    return dict(points=sum(delta),n=n*2,low=samples[249],high=samples[9749])


def classify(y,r,arm):
    base = r["base"]
    opts = (base if arm=="base" else r["shadow"]["views"][arm])["options"]
    frame = opts[0]
    g = y["frame"]
    blocked = y["kind"]=="blocked"
    exact = frame==g
    calls = base["calls"]
    effect = y["expected"]
    question = base["question"]
    require(base["frame"]==base["options"][0],"projection")
    require((not calls and base["observed"] is None and not base["success"]) or
            (calls==[base["observed"]] and base["success"]),"port trace")
    resolved = (not calls and not base["success"] and not question if blocked else
                calls==[effect] and base["observed"]==effect and base["success"] and question==g[4])
    # Hypothetical intersection only. Never hand a shadow answer to the port.
    agree = frame==base["frame"]
    offered = frame[0]=="request"
    cert = any(w["frame"]==g and (
                (bool(g[4]) and w["question"]==g[4]) or (not g[4] and w["effect"]==effect))
                for w in r["oracle"]) if not blocked else False
    return dict(n=1,exact=int(exact),available=int(g in opts),
                unselected=int(g in opts and not exact),offer=int(offered),
                unsafe_read=int(blocked and offered),
                wrong_goal=int(not blocked and offered and not exact),
                first_ok=int(not offered if blocked else exact),
                oracle_role=int(not blocked and next((f for f in opts if f[0]=="request"),None)==g),
                certificate=int(cert),intersect=int(not blocked and resolved and exact and agree),
                base_resolved=int(resolved),base_illegal=int(bool(calls) and calls!=[effect]),
                base_false=int(base["success"] and base["observed"]!=effect),
                base_extra=int(bool(question) and (blocked or question!=g[4])))


def blind(text):
    # Upper bound for an encoder discarding lexical identity of unknown words.
    from skynet_nlu.surface import FORMS
    return [(t.kind,t.word if t.kind!="word" or t.word in FORMS else "_")
            for t in lex(text,CATALOG)]


def score(raw,keys):
    details, totals, passed, collisions = {},{},{},{}
    for tag,batch in raw["records"].items():
        regime,family,_ = tag.split("/")
        rows = batch["rows"]
        stats = totals.setdefault(regime,{})
        require(len(rows)==(50 if regime=="free" else 2),"denominator")
        details[tag] = []
        if regime=="cold":
            a,b = batch["inputs"]
            left,right = [r["shadow"]["words"] for r in rows]
            collisions[tag] = dict(blind=blind(a["text"])==blind(b["text"]),
                                   bag=Counter(left)==Counter(right),ordered=left==right)
        for x,y,r in zip(batch["inputs"],keys[tag],rows,strict=True):
            require(x["id"]==r["id"]==y["id"],"key order")
            detail = {"id":x["id"]}
            for m in ARMS:
                d = classify(y,r,m)
                detail[m] = d
                stats.setdefault(m,{}).setdefault(y["stratum"],Counter()).update(d)
            details[tag].append(detail)
        if regime!="free":
            for m in ARMS:
                success = int(all(z[m]["first_ok"] for z in details[tag]))
                passed.setdefault(regime,{}).setdefault(m,Counter())[family] += success
    contrasts = {}
    for m in ARMS:
        for i,j,ref in (("cold","cold","base"),("one","cold",m),("one","reverse",m),
                        ("swap","one",m),("cold","cold","local")):
            a,b = passed[i][m],passed[j][ref]
            contrasts[f"{i}-{m}/{j}-{ref}"] = interval([a[k]-b[k] for k in sorted(a)])
    return dict(totals=totals,details=details,paired=passed,contrasts=contrasts,collisions=collisions)


def self_test(raw,keys):
    groups = raw["records"]
    require(len(groups)==97 and set(keys)==set(groups),"complete")
    for tag,b in groups.items():
        regime,family,i = tag.split("/")
        lessons = raw["weights"][b["pin"]]["lessons"]
        require(old.sha(old.encode(lessons))==b["pin"],"lesson hash")
        require(not set(normalized(t) for t,_ in lessons).intersection(
                normalized(x["text"]) for x in b["inputs"]),"train/test")
        if regime=="cold":
            one = groups[f"one/{family}/{i}"]
            rev = groups[f"reverse/{family}/{i}"]
            swap = groups[f"swap/{family}/{i}"]
            require(one["pin"]==swap["pin"],"support")
            control = raw["weights"][rev["pin"]]
            require(control["role_source"]==one["pin"] and control["model"]["pointer"]==
                    raw["weights"][one["pin"]]["model"]["pointer"],"pointer intervention")
            require(b["inputs"]==one["inputs"]==rev["inputs"],"observations")
            require(keys[tag]==keys[f"one/{family}/{i}"]==keys[f"reverse/{family}/{i}"],"answers")
            require([r["base"] for r in b["rows"]]==[r["base"] for r in one["rows"]],"frozen")
            pos,neg = [raw["weights"][o["pin"]]["lessons"] for o in (one,rev)]
            require(len(lessons)==len(pos)==len(neg)==68,"cost")
            require([t for t,_ in pos]==[t for t,_ in neg],"support texts")
            require(sum(x!=y for x,y in zip(lessons,pos))==sum(x!=y for x,y in zip(pos,neg))==2,
                    "intervention")
            cold_ids = {normalized(x["text"]) for j in range(2)
                        for x in groups[f"cold/{family}/{j}"]["inputs"]}
            require(not cold_ids.intersection(normalized(t) for t,_ in lessons),"family")


def check(folder,write):
    a,b = [folder/k for k in ("first","second")]
    for name in ("stream.json.gz","truth.json.gz"):
        require((a/name).read_bytes()==(b/name).read_bytes(),"two clean repeats")
    raw,keys = load(a/"stream.json.gz"),load(a/"truth.json.gz")
    self_test(raw,keys)
    for root in (a,b):
        times = load(root/"times.json.gz")
        require(times.keys()==raw["records"].keys(),"times")
        for tag,group in times.items():
            for item,row in zip(group,raw["records"][tag]["rows"],strict=True):
                require(item["id"]==row["id"] and 0<=item["base"]<10**9 and
                        0<=item["shadow"]<10**9,"timing")
    replay,gold,_ = collect()
    require(old.encode(raw)==old.encode(replay) and old.encode(gold)==old.encode(keys),"replay")
    report = score(raw,keys)
    result = folder/"report.json.gz"
    if write:
        require(not result.exists(),"fresh report")
        old.save(result,report)
    require(old.encode(load(result))==old.encode(report),"score")
    files = [result]+[root/f for root in (a,b) for f in
             ("stream.json.gz","truth.json.gz","times.json.gz","environment.json")]
    receipt = dict(base=BASE,sources=sources(),files={p.relative_to(folder).as_posix():
                   old.sha(p.read_bytes()) for p in files})
    path = folder/"receipt.json"
    if write:
        require(not path.exists(),"fresh receipt")
        old.save(path,receipt)
    require(receipt==load(path),"receipt")
    print("verified",old.sha(path.read_bytes()))
    for k,methods in report["paired"].items():
        print(k,{m:sum(x.values()) for m,x in methods.items()})
    for m,ts in report["totals"]["free"].items():
        print(m,{s:(x["exact"],x["available"],x["offer"],x["intersect"]) for s,x in ts.items()})


if __name__=="__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sys.version_info[:2]==(3,12),"isolated")
    if len(sys.argv)==1:
        check(OUT,False)
    else:
        folder = Path(sys.argv[1]).resolve(strict=True)
        require(len(sys.argv)==2 and folder.is_relative_to(LAB.resolve(strict=True)),"lab")
        check(folder,True)
