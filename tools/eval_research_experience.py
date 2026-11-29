"""Freeze calibration, then compare all arms on whole unseen synthetic programs."""
import argparse
import gzip
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_research_experience as build
import eval_hypothesis_lab as grading

read=build.fixtures.read
mem=build.memory
DIR=build.DIR
ARMS=("sequential","discriminate","manual","exact","nearest","empty","pooled")


def distinct(groups):
    shapes=[build.program_shape(g["source"]) for g in groups]
    if len(set(shapes))!=len(shapes):
        raise ValueError("program_shape_overlap")
    return shapes


def calibrate(write):
    group=read(DIR/"calibration.json")
    distinct([*read(DIR/"acquisition.json"),group])
    view=read(DIR/"policy.json")
    scores={}
    log=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=build.fixtures.clone(tmp)
        src=build.fixture(root,group["source"])
        auditor=build.receipts.Auditor(src)
        for margin in (1,8):
            total=0
            for q in group["questions"]:
                for cap in (4,6):
                    out,pick=mem.investigate(root,q,"pooled",cap,view,margin)
                    audit=auditor.admit(out)
                    if audit["technical"] or audit["unverified"]:
                        raise ValueError("invalid_calibration_witness")
                    total+=audit["utility"]*8-len(out["actions"])
                    log.append(dict(margin=margin,question=q,budget=cap,selection=pick,audit=audit))
            scores[str(margin)]=total
    chosen=max((1,8),key=lambda m:(scores[str(m)],m))
    build.archive("calibrated.json",dict(margin=chosen,totals=scores,events=log),write)
    print("calibration",scores,"margin",chosen)


def evaluate(write):
    programs=read(DIR/"final.json")
    distinct([*read(DIR/"acquisition.json"),read(DIR/"calibration.json"),*programs])
    view=read(DIR/"policy.json")
    fingerprint=mem.digest(view)
    margin=read(DIR/"calibrated.json")["margin"]
    scores,traces,times={},{},{}
    with tempfile.TemporaryDirectory() as tmp:
        root=build.fixtures.clone(tmp)
        for group in programs:
            src=build.fixture(root,group["source"])
            pins=grading.pin_map(src)
            for n,c in enumerate(group["cases"]):
                for cap in (4,6):
                    tag=f'{c["id"]}/{cap}'
                    scores[tag],traces[tag],times[tag]={},{},{}
                    for arm in ARMS[n%len(ARMS):]+ARMS[:n%len(ARMS)]:
                        start=perf_counter()
                        if arm in (mem.SEQ,mem.DISC):
                            out=mem.core.research(c["question"],root,arm,steps=cap)
                            pick=dict(chosen=arm,selection={"origin":"native"})
                        else:
                            use=mem.fit([]) if arm=="empty" else view
                            out,pick=mem.investigate(root,c["question"],"pooled" if arm=="empty" else arm,cap,use,margin)
                        times[tag][arm]=round((perf_counter()-start)*1000)
                        assert len(out["actions"])<=cap
                        grade=grading.score(c,out,src,pins,group["truth"],arm)
                        scores[tag][arm]=dict(grade=grade,chosen=pick["chosen"],origin=(pick["selection"] or {}).get("origin"),
                                              fork=bool(pick.get("fork")))
                        traces[tag][arm]=dict(selection=pick,result=out)
                    for arm in ARMS[2:]:
                        row=traces[tag][arm]
                        fixed=row["selection"]["chosen"] or mem.SEQ
                        native=traces[tag][fixed]["result"]
                        for k in ("actions","facts","references","state","snapshot"):
                            if mem.digest(row["result"][k])!=mem.digest(native[k]):
                                raise ValueError(("not_same_continuation",tag,arm,k))
    assert mem.digest(view)==fingerprint
    build.archive("scores.json",scores,write)
    build.archive("trace.json.gz",traces,write)
    if write:
        build.archive("latency.json",times,True)
    print("verified",len(scores),"paired question/budget settings")


def summary():
    from statistics import median
    rows=read(DIR/"scores.json")
    times=read(DIR/"latency.json")
    def quality(r):
        g=r["grade"]
        return (int(not(g["false_full"] or g["foreign"] or g["unsupported"])),len(g["facts"]),g["full"],g["partial"])
    for cap in (4,6):
        tags=[t for t in rows if t.endswith("/"+str(cap))]
        for arm in ARMS:
            records=[rows[t][arm] for t in tags]
            metrics={k:sum(len(x["grade"][k]) if isinstance(x["grade"][k],list) else x["grade"][k] for x in records)
                     for k in ("facts","full","partial","false_full","foreign","unsupported","off_goal","refuted","verified_refutations",
                               "steps","empty_lookups","steps_on_satisfied")}
            different=[t for t in tags if quality(rows[t][mem.SEQ])!=quality(rows[t][mem.DISC])]
            metrics.update(decisive=len(different),right=sum(quality(rows[t][arm])==max(quality(rows[t][a]) for a in (mem.SEQ,mem.DISC)) for t in different),
                           won=sum(quality(rows[t][arm])>quality(rows[t][mem.SEQ]) for t in tags),
                           lost=sum(quality(rows[t][arm])<quality(rows[t][mem.SEQ]) for t in tags),
                           median_ms=median(times[t][arm] for t in tags))
            print(cap,arm,json.dumps(metrics))


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("calibrate","check-calibration","record","verify","summary"))
    m=ap.parse_args().mode
    if m=="summary":
        summary()
    elif m in ("calibrate","check-calibration"):
        calibrate(m=="calibrate")
    else:
        evaluate(m=="record")
