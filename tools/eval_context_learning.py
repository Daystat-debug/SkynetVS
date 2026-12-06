"""Core 0.40 evaluation: freeze calibration, compare paired proof results, replay traces."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_context_ceiling as bench
from skynet_context_extractor import fit, Extractor

DIR=bench.DIR
THRESHOLDS=(0,0.40,0.70,0.90,None)


def packed(folder,name):
    return json.loads(gzip.decompress((folder/name).read_bytes()))


def audit():
    design=bench.read("operations")
    old_design=bench.old.read("design")
    reserved={tuple(r["op"]) for i,r in old_design.items() if not i.startswith("F") and r["op"]}
    historical={tuple(old_design[i]["op"]) for i in ("F001","F002","F003","F004","F026")}
    questions,covered,seen_ops=set(),set(),set()
    old_text={r["q"].casefold() for panel in ("train","calibration","final") for r in bench.old.read(panel)}
    for panel in ("train","pilot","cal","final"):
        rows=bench.read(panel)
        gold=bench.read(panel+"_gold") if panel!="train" else {}
        ops,pairs=set(),defaultdict(list)
        for c in rows:
            i,q=c["id"],c["q"]
            assert q.casefold() not in questions|old_text and i not in covered
            covered.add(i)
            questions.add(q.casefold())
            op=design[i]
            if op:
                ops.add(tuple(op))
            if panel=="train":
                assert set(c)=={"q","id","context"}
                assert c["context"][1] in q
                continue
            g=gold[i]
            if g["hint"]:
                ob=bench.engine.old.Obligation.from_question(q,c["form"])
                bench.engine.Query.read(q,g["hint"],ob)
                assert g["proof"]["binding"]["subject"]==op
                assert g["context"][1] in q and len(g["context"][0].split(":"))==2
                assert op[1].casefold() not in g["context"][1].casefold().split()
                pairs[g["pair"]].append((tuple(op),bench.old.meanings(g["hint"]),tuple(v[0] for _,v in sorted(c["form"].items())),g["context"][0]))
            else:
                assert op is None and g["proof"] is None and g["context"] is None
        assert ops.isdisjoint(seen_ops)
        seen_ops.update(ops)
        if panel in ("cal","final"):
            assert ops.isdisjoint(reserved|historical)
        if panel=="final":
            assert len(pairs)==12 and len(ops)==24 and len(rows)==60
            for cases in pairs.values():
                assert len(cases)==4 and len(set(v[1:3] for v in cases))==1
                assert sorted(Counter(v[0] for v in cases).values())==[2,2]
                assert len(set((v[0],v[3]) for v in cases))==len(set(v[3] for v in cases))==2
        print(panel,len(rows),len(ops))
    assert covered==set(design)


def core_vocabulary():
    model=packed(bench.old.DIR,"model_204.json.gz")
    return {tag for counts in model["bank"]["entries"].values() for tag in counts}


def stratum(g,core_vocab,ctx_vocab):
    if g["group"]!="positive":
        return g["group"]
    h=g["hint"]
    seen=all((f if f in ("domain","kind") else "entity")+"/"+h[f][0] in core_vocab for f in h)
    return "familiar" if seen and g["context"][0] in ctx_vocab else "unseen_positive"


def decisions(panel,model):
    core=bench.frozen()
    ctx=Extractor(model)
    decisions={}
    for c in bench.read(panel):
        q=c["q"]
        decisions[c["id"]]=dict(base=bench.core_hint(core,q),**ctx.extract(q))
    return decisions


def allowed(row,threshold):
    return threshold is not None and row["context"] is not None and row["confidence"]>threshold


def diagnostics(pred,gold,t,core_vocab,ctx_vocab):
    rows={}
    for i,r in pred.items():
        g=gold[i];h=g["hint"]
        base_ok=bool(h and r["base"]==h)
        ctx_ok=bool(h and r["context"]==g["context"])
        emitted=r["base"] is not None and allowed(r,t)
        rows[i]=dict(stratum=stratum(g,core_vocab,ctx_vocab),base_exact=base_ok,
                     context_label=bool(h and r["context"] and r["context"][0]==g["context"][0]),
                     context_exact=ctx_ok,emitted=emitted,joint=base_ok and ctx_ok,
                     correct=emitted and base_ok and ctx_ok,wrong=emitted and not(base_ok and ctx_ok))
    return rows


def summary(rows):
    return {k:sum(r[k] for r in rows) for k in ("base_exact","context_label","context_exact","emitted","correct","wrong")}


def reliability(pred,rows):
    # The score ranks context proposals. Report empirical joint accuracy given an available base.
    out=[]
    for lo,hi in ((0,0.4),(0.4,0.7),(0.7,0.9),(0.9,1.0)):
        ids=[i for i,r in pred.items() if r["base"] and r["context"] and
             (lo<r["confidence"]<=hi or lo==r["confidence"]==0)]
        out.append(dict(lo=lo,hi=hi,n=len(ids),joint=sum(rows[i]["joint"] for i in ids),
                        context=sum(rows[i]["context_exact"] for i in ids),
                        mean_score=sum(pred[i]["confidence"] for i in ids)/len(ids) if ids else None))
    return out


def acquire(folder,record):
    model=fit([{k:c[k] for k in ("q","context")} for c in bench.read("train")])
    bench.base.save(folder,"context_model.json.gz",model,record)
    pred=decisions("cal",model)
    gold=bench.read("cal_gold")
    trials=[]
    for t in THRESHOLDS:
        rows=diagnostics(pred,gold,t,core_vocabulary(),model["support"])
        totals=summary(list(rows.values()))
        utility=totals["correct"]-2*totals["wrong"]
        trials.append(dict(threshold=t,utility=utility,**totals,rows=rows))
    choice=max(trials,key=lambda v:(v["utility"],v["correct"],2 if v["threshold"] is None else v["threshold"]))
    data=dict(threshold=choice["threshold"],trials=trials,proposals=pred,reliability=reliability(pred,choice["rows"]))
    bench.base.save(folder,"calibrated.json.gz",data,record)
    print("calibration",[(v["threshold"],v["correct"],v["wrong"],v["utility"]) for v in trials],"chosen",choice["threshold"])


def series(folder,record):
    model=packed(folder,"context_model.json.gz")
    threshold=packed(folder,"calibrated.json.gz")["threshold"]
    pred=decisions("final",model)
    rows=bench.read("final")
    gold=bench.read("final_gold")
    diagnostics_rows=diagnostics(pred,gold,threshold,core_vocabulary(),model["support"])
    original=bench.old.Participants(bench.old.examples(4),packed(bench.old.DIR,"model_204.json.gz"))
    oracle=packed(DIR,"final_ceiling.json.gz")
    run=bench.Runner()
    traces,scores={},{}
    for c in rows:
        i=c["id"];r=pred[i];h=r["base"];g=gold[i]
        assert h==original.call("composed",c["q"],0.60)
        raw=r["context"] if allowed(r,0) else None
        calibrated=r["context"] if allowed(r,threshold) else None
        options={"base":("directed",h,None),"structural":("structural",h,None),"text":("text",h,None),
                 "acquired_bag":("bag",h,calibrated),"acquired":("checked",h,calibrated),
                 "uncalibrated":("checked",h,raw),"manual_bag":("bag",h,g["context"]),
                 "manual_context":("checked",h,g["context"]),"oracle_text":("text",g["hint"],None)}
        traces[i],scores[i],cache={},{},{}
        for arm,(mode,meaning,context) in options.items():
            inp=json.dumps([mode,meaning,context],sort_keys=True,ensure_ascii=False)
            if inp not in cache:
                ref=str(len(cache))
                cache[inp]=ref
                traces[i][ref]=run.run(c,meaning,mode,context)
            ref=cache[inp]
            scores[i][arm]=dict(trace=ref,**bench.base.grade(traces[i][ref],g["proof"]))
        for mode,item in oracle[i].items():
            scores[i]["oracle_"+mode]=dict(ceiling=mode,**item["grade"])
    bench.base.save(folder,"proposals.json.gz",dict(proposals=pred,diagnostics=diagnostics_rows,
                                                     reliability=reliability(pred,diagnostics_rows)),record)
    bench.base.save(folder,"scores.json.gz",scores,record)
    bench.base.save(folder,"trace.json.gz",traces,record)
    for arm in scores[rows[0]["id"]]:
        print(arm,tuple(sum(v[arm][k] for v in scores.values()) for k in ("address","full","false_full","foreign","refusal")))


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
