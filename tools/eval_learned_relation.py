"""Core 0.38 experiment. Fit on train, choose abstention on calibration, evaluate frozen arms."""
import argparse
import ast
from collections import Counter
import gzip
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_relation_search as prior
from skynet_learned_relation import FIELDS, fit, interpret
from skynet_relation_baselines import Memory, either, fixed, normalize

DIR = prior.DIR.parent / "core_38"
ARMS = ("fixed","exact","nearest","trained","manual")
SEARCH = ("structural","directed")
GRID = {"nearest": (0.25,0.40,0.55), "trained": (0,2,5)}
load = prior.load
engine = prior.engine


def save(folder,name,value,record):
    path = folder / name
    raw = json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    if record:
        with path.open("xb") as f:
            f.write(gzip.compress(raw,mtime=0) if name.endswith(".gz") else raw+b"\n")
    else:
        stored = gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_text(encoding="utf-8").strip().encode()
        if raw != stored:
            raise ValueError(f"replay differs: {name}")


def meaning(hint):
    return tuple(hint[k][0] for k in FIELDS) if hint else None


def audit_design():
    design,bounds,rubrics = [load(DIR/f"{key}.json") for key in ("design","boundaries","rubrics")]
    seen_questions,seen_ops,seen_families,ids,evaluated = set(),set(),set(),set(),set()
    learned,concepts = set(),set()
    groups = Counter()
    for split in ("train","calibration","final"):
        cases = load(DIR/f"{split}.json")
        ops,families = set(),set()
        for case in cases:
            ident,q,hint = case["id"],case["q"],case["hint"]
            data = design[ident]
            assert normalize(q) not in seen_questions and ident not in ids
            ids.add(ident)
            seen_questions.add(normalize(q))
            families.add(data["family"])
            if split != "train":
                evaluated.add(ident)
                ob = engine.old.Obligation.from_question(q,bounds[ident])
                assert (rubrics[ident] is None) == (hint is None)
                if hint:
                    engine.Query.read(q,hint,ob)
                    assert data["operation"] == rubrics[ident]["binding"]["subject"]
            if hint is None:
                assert data["operation"] is None
            else:
                ops.add(tuple(data["operation"]))
                assert set(hint)==set(FIELDS) and all(quote in q for _,quote in hint.values())
                key = meaning(hint)
                if split=="train":
                    learned.add(key)
                    concepts.update(key[2:])
                if split=="final":
                    assert (key in learned)==(data["group"]=="rephrase")
                    assert set(key[2:]) <= concepts
                    assert key[0] in {v[0] for v in learned} and key[1] in {v[1] for v in learned}
            groups[split,data["group"]] += 1
        assert ops.isdisjoint(seen_ops) and families.isdisjoint(seen_families)
        seen_ops.update(ops)
        seen_families.update(families)
    assert ids==set(design) and evaluated==set(bounds)==set(rubrics)
    assert groups["final","rephrase"]==groups["final","recombine"]==12
    assert groups["train","acquire"]>=60 and groups["calibration","calibrate"]>=12
    print(dict(groups))


def training():
    return [{k:r[k] for k in ("q","hint")} for r in load(DIR/"train.json")]


def predict(arm,q,memory,model,thresholds):
    if either(q):
        return None
    if arm=="fixed":
        return fixed(q)
    if arm=="exact":
        return memory.exact.get(normalize(q))
    if arm=="nearest":
        return memory.nearest(q,thresholds[arm])
    if arm=="trained":
        return interpret(q,model,thresholds[arm])
    raise ValueError(arm)


def acquire(folder,record):
    samples = training()
    model = fit(samples)
    save(folder,"model.json.gz",model,record)
    memory = Memory(samples)
    calibration = load(DIR/"calibration.json")
    thresholds,details = {},{}
    for arm,grid in GRID.items():
        trials = []
        for threshold in grid:
            calls = {c["id"]:predict(arm,c["q"],memory,model,{arm:threshold}) for c in calibration}
            right = sum(calls[c["id"]]==c["hint"] for c in calibration if c["hint"])
            wrong = sum(calls[c["id"]] is not None and calls[c["id"]]!=c["hint"] for c in calibration)
            trials.append(dict(threshold=threshold,right=right,wrong=wrong,utility=right-2*wrong,predictions=calls))
        thresholds[arm] = max(trials,key=lambda t:(t["utility"],t["threshold"]))["threshold"]
        details[arm] = trials
    save(folder,"calibrated.json",dict(thresholds=thresholds,trials=details),record)
    print("calibrated",thresholds)


def execute(src,trees,rows,q,hint,form,mode):
    if hint is None:
        return {"abstained":"interpreter"}
    ob = engine.old.Obligation.from_question(q,form)
    try:
        engine.Query.read(q,hint,ob)
    except ValueError:
        return {"abstained":"incompatible with common proof boundary"}
    start = perf_counter()
    out = engine.run(src,q,form,hint,mode,6)
    proof,view = out["proof"],out["public"]
    prior.history.prev.audit(src,proof,perf_counter()-start,6)
    if proof["selected"]:
        prior.history.prev.audit_exclusions(proof,rows[tuple(proof["selected"])],ob,trees)
    ids = {e["id"] for e in proof["evidence"]}
    assert all(w["ref_id"] in ids for w in out["search"].get("witnesses",[]))
    if view["state"]=="answered":
        assert prior.history.check(src,proof["selected"],ob,proof)["closed"]
        assert view["relation"]==out["search"]["binding"]
    return out


def grade(out,gold):
    binding = gold["binding"] if gold else None
    if "abstained" in out:
        return dict(address=False,relation=False,content=False,full=False,false_full=False,
                    foreign=False,refusal=True,state="insufficient",hits=[])
    proof,search,view = out["proof"],out["search"],out["public"]
    right = bool(gold and search["binding"]==binding)
    facts = prior.history.prev.grade({**proof,**view},gold or {"facts":[]})
    full = right and facts["full"]
    return dict(address=bool(gold and proof["selected"]==binding["subject"]),relation=right,
                content=facts["content"],hits=facts["hits"],state=view["state"],full=full,
                false_full=view["state"]=="answered" and not full,
                foreign=bool(view["claims"]) and not right,refusal=not view["claims"])


def series(folder,record):
    audit_design()
    model = json.loads(gzip.decompress((folder/"model.json.gz").read_bytes()))
    thresholds = load(folder/"calibrated.json")["thresholds"]
    memory = Memory(training())
    src = engine.core.Snapshot()
    trees = {p:ast.parse(raw) for p,raw in src.raw.items()}
    rows = {tuple(r.subject):r for r in engine.lab.candidates(trees)}
    cases = load(DIR/"final.json")
    bounds,golds = [load(DIR/f"{f}.json") for f in ("boundaries","rubrics")]
    traces,scores = {},{}
    for case in cases:
        key,q,expected = case["id"],case["q"],case["hint"]
        traces[key],scores[key] = {},{}
        for arm in ARMS:
            hint = expected if arm=="manual" else predict(arm,q,memory,model,thresholds)
            traces[key][arm] = {"interpretation":hint}
            scores[key][arm] = dict(abstained=hint is None,
                                    labels=bool(expected and meaning(hint)==meaning(expected)),
                                    interpretation=bool(expected and hint==expected))
            for mode in SEARCH:
                out = execute(src,trees,rows,q,hint,bounds[key],mode)
                traces[key][arm][mode] = out
                scores[key][arm][mode] = grade(out,golds[key])
    save(folder,"trace.json.gz",traces,record)
    save(folder,"scores.json",scores,record)
    for arm in ARMS:
        print(arm, "interpretations",sum(s[arm]["interpretation"] for s in scores.values()),
              [(m, {k:sum(s[arm][m][k] for s in scores.values()) for k in ("full","false_full","foreign")}) for m in SEARCH])


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("verify","record","audit"))
    cli.add_argument("series", nargs="?", choices=("fit","final"))
    cli.add_argument("--out",type=Path,default=DIR,help="fitted parameters and measured artifacts")
    args = cli.parse_args()
    if args.action=="audit":
        audit_design()
    elif args.series:
        args.out.mkdir(exist_ok=True,parents=True)
        (acquire if args.series=="fit" else series)(args.out,args.action=="record")
    else:
        cli.error("choose fit or final")
