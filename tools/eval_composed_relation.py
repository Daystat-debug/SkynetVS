"""Fit and replay the preregistered Core 0.39 factorial experiment."""
import argparse
import ast
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_learned_relation as previous
import skynet_composed_relation as new
from skynet_relation_baselines import Memory, either, fixed
from skynet_learned_relation import FIELDS, fit, interpret

DIR=previous.DIR.parent/"core_39"
LEVELS=(1,2,4)
ARMS=("nearest","dictionary","perceptron","composed")
GRID={"nearest":(0.25,0.40,0.55),"perceptron":(0,2,5),
      "dictionary":(0,0.25,0.60),"composed":(0,0.25,0.60)}
load,save=previous.load,previous.save


def read(name):
    return load(DIR/(name+".json"))


def meanings(h):
    return tuple(h[f][0] for f in FIELDS)


def skeleton(row):
    q=row["q"]
    for field,(_,quote) in sorted(row["hint"].items(),key=lambda x:-len(x[1][1])):
        q=q.replace(quote,"@"+field)
    return q.casefold()


def audit():
    design,bounds,rubrics=read("design"),read("boundaries"),read("rubrics")
    calibration_quotes=read("calibration_quotes")
    assert calibration_quotes=={i:r["quotes"] for i,r in rubrics.items() if i.startswith("C")}
    history={r["q"].casefold() for s in ("train","calibration","final")
             for r in load(previous.DIR/(s+".json"))}
    questions,frames,addresses,ids=set(),set(),set(),set()
    trained=set()
    for split in ("train","calibration","final"):
        records=read(split)
        positive=[c for c in records if c["hint"]]
        ops={tuple(design[c["id"]]["op"]) for c in positive}
        assert not ops & addresses
        addresses.update(ops)
        for c in records:
            i,q,h=c["id"],c["q"],c["hint"]
            assert i not in ids and q.casefold() not in questions|history
            ids.add(i)
            questions.add(q.casefold())
            if h:
                sk=skeleton(c)
                assert sk not in frames
                frames.add(sk)
                key=meanings(h)
                if split=="train":
                    assert c["round"]==design[i]["round"]
                    trained.add(key)
                if split=="final":
                    same=design[i]["group"]=="familiar"
                    assert (key in trained)==same
                    if not same:
                        assert key[2:] not in {v[2:] for v in trained}
                        assert set(key[2:]) <= {label for v in trained for label in v[2:]}
                        assert key[0] in {v[0] for v in trained} and key[1] in {v[1] for v in trained}
            if split!="train":
                ob=previous.engine.old.Obligation.from_question(q,bounds[i])
                rub=rubrics[i]
                if h:
                    previous.engine.Query.read(q,h,ob)
                    assert design[i]["op"]==rub["proof"]["binding"]["subject"]
                    assert all(opts[0]==h[f][1] and all(x and x in q for x in opts)
                               for f,opts in rub["quotes"].items())
                else:
                    assert rub=={"quotes":None,"proof":None} and design[i]["op"] is None
        print(split,len(positive),len(records)-len(positive),len(ops))
    assert ids==set(design)
    assert set(bounds)==set(rubrics)=={i for i in ids if not i.startswith("T")}
    assert Counter(design[c["id"]]["group"] for c in read("final"))==dict(familiar=24,combined=24,unknown=6,ambiguous=6)
    assert [len(examples(n)) for n in LEVELS]==[51,102,204]


def examples(level):
    return [{k:c[k] for k in ("q","hint")} for c in read("train") if c["round"]<=level]


def semantic(h,g,rub):
    if g is None:
        return dict(control_refusal=h is None)
    a=meanings(h) if h else (None,)*4
    b=meanings(g)
    quotes={k:bool(h and h[k][1] in rub["quotes"][k]) for k in FIELDS}
    concepts=sorted(a[2:],key=str)==sorted(b[2:])
    roles=a[2:]==b[2:]
    return dict(abstain=h is None,domain=a[0]==b[0],kind=a[1]==b[1],concepts=concepts,
                roles=roles,source=a[2]==b[2],target=a[3]==b[3],citations=quotes,
                spans=all(quotes.values()),labels=a==b,full=a==b and all(quotes.values()))


class Participants:
    def __init__(self,samples,model):
        self.memory=Memory(samples)
        self.old=model["perceptron"]
        self.decoders={"dictionary":new.Decoder(model["bank"]),
                       "composed":new.Decoder(model["bank"],model["weights"])}
        self.cache={}

    def call(self,arm,q,t):
        if either(q):
            return None
        if arm=="perceptron":
            return interpret(q,self.old,t)
        if arm=="nearest":
            return self.memory.nearest(q,t)
        key=arm,q
        if key not in self.cache:
            self.cache[key]=self.decoders[arm].decode(q)
        hint,gap=self.cache[key]
        return hint if gap>t else None


def acquire(folder,record):
    # Isolate calibration rubrics by ID. The optimizer sees only training q and hint.
    calibration=read("calibration")
    rubrics={i:{"quotes":quotes} for i,quotes in read("calibration_quotes").items()}
    calibrated={}
    for level in LEVELS:
        samples=examples(level)
        bank=new.phrasebank(samples)
        model=dict(bank=bank,perceptron=fit(samples),weights=new.train(samples,bank))
        size=str(len(samples))
        save(folder,"model_"+size+".json.gz",model,record)
        arms=Participants(samples,model)
        calibrated[size]={}
        for arm in ARMS:
            trials=[]
            for t in GRID[arm]:
                calls={c["id"]:arms.call(arm,c["q"],t) for c in calibration}
                right=sum(semantic(calls[c["id"]],c["hint"],rubrics[c["id"]])["full"]
                          for c in calibration if c["hint"])
                wrong=sum(v is not None for v in calls.values())-right
                trials.append(dict(threshold=t,correct=right,incorrect=wrong,utility=right-2*wrong,predictions=calls))
            best=max(trials,key=lambda v:(v["utility"],v["threshold"]))
            calibrated[size][arm]=dict(threshold=best["threshold"],trials=trials)
        print(size,{a:v["threshold"] for a,v in calibrated[size].items()},flush=True)
    save(folder,"calibrated.json.gz",calibrated,record)


def collisions(design,bounds,final):
    """Witness equality of all four gold values at two distinct real operations."""
    observed=defaultdict(set)
    panel=defaultdict(set)
    for c in (*read("train"),*read("calibration"),*final):
        if c["hint"]:
            key=meanings(c["hint"])
            observed[key].add(tuple(design[c["id"]]["op"]))
            if c["id"].startswith("F"):
                form=bounds[c["id"]]
                projection,keyquote=form["object"]
                formkey=tuple(form[k][0] for k in ("condition","boundary","direction","effect"))+(projection,keyquote if projection in ("keyword","item") else "")
                panel[key,formkey].add(tuple(design[c["id"]]["op"]))
    archive={}
    for c in final:
        i=c["id"]
        if c["hint"]:
            key=meanings(c["hint"])
            target=tuple(design[i]["op"])
            archive[i]=dict(observed=sorted(observed[key]-{target}),
                            final_same_boundary=sorted({op for (k,_),ops in panel.items() if k==key and target in ops for op in ops if op!=target}))
    return archive


def series(folder,record):
    cases=read("final")
    bounds,golds,design=read("boundaries"),read("rubrics"),read("design")
    calibrated=json.loads(gzip.decompress((folder/"calibrated.json.gz").read_bytes()))
    inputs={c["id"]:{} for c in cases}
    for level in LEVELS:
        samples=examples(level)
        size=str(len(samples))
        model=json.loads(gzip.decompress((folder/("model_"+size+".json.gz")).read_bytes()))
        arms=Participants(samples,model)
        for c in cases:
            for arm in ARMS:
                t=calibrated[size][arm]["threshold"]
                inputs[c["id"]][size+"/"+arm]=arms.call(arm,c["q"],t)
    src=previous.engine.core.Snapshot()
    trees={p:ast.parse(raw) for p,raw in src.raw.items()}
    rows={tuple(r.subject):r for r in previous.engine.lab.candidates(trees)}
    traces,scores={},{}
    for c in cases:
        i,q,h=c["id"],c["q"],c["hint"]
        inputs[i]["fixed"]=None if either(q) else fixed(q)
        inputs[i]["manual"]=h
        unique={}
        traces[i],scores[i]={},{}
        for arm,pred in inputs[i].items():
            key=json.dumps(pred,sort_keys=True,ensure_ascii=False)
            if key not in unique:
                ref=str(len(unique))
                unique[key]=ref
                traces[i][ref]={m:previous.execute(src,trees,rows,q,pred,bounds[i],m) for m in previous.SEARCH}
            ref=unique[key]
            scores[i][arm]=dict(trace=ref,hint=pred,semantic=semantic(pred,h,golds[i]),
                                **{m:previous.grade(out,golds[i]["proof"]) for m,out in traces[i][ref].items()})
    save(folder,"trace.json.gz",traces,record)
    save(folder,"scores.json.gz",scores,record)
    save(folder,"collisions.json",collisions(design,bounds,cases),record)
    for arm in scores[cases[0]["id"]]:
        print(arm,sum(v[arm]["semantic"].get("full",False) for v in scores.values()),
              [(m,tuple(sum(v[arm][m][k] for v in scores.values()) for k in ("full","false_full","foreign"))) for m in previous.SEARCH])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify","audit"))
    cli.add_argument("stage",nargs="?",choices=("fit","final"))
    cli.add_argument("--out",type=Path,default=DIR)
    args=cli.parse_args()
    if args.action=="audit":
        audit()
    elif args.stage:
        args.out.mkdir(exist_ok=True,parents=True)
        (acquire if args.stage=="fit" else series)(args.out,args.action=="record")
    else:
        cli.error("choose fit or final")
