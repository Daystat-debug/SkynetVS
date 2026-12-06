"""Manual text-only context ceiling, common proof grading and historical regression."""
import argparse
import ast
import gzip
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_composed_relation as old
import skynet_context_search as new

base=old.previous
engine=base.engine
DIR=old.DIR.parent/"core_40"
WEIGHT_SHA="10068fffc937ad8a5eec6c42b8d9f066e4c9d599c26be2590088bb13a79522c0"


def read(name):
    return base.load(DIR/(name+".json"))


def frozen():
    data=(old.DIR/"model_204.json.gz").read_bytes()
    assert hashlib.sha256(data).hexdigest()==WEIGHT_SHA
    model=json.loads(gzip.decompress(data))
    return old.new.Decoder(model["bank"],model["weights"])


def core_hint(decoder,q):
    if old.either(q):
        return None
    h,margin=decoder.decode(q)
    return h if margin>0.60 else None


class Runner:
    def __init__(self):
        self.src=engine.core.Snapshot()
        self.trees={p:ast.parse(raw) for p,raw in self.src.raw.items()}
        self.rows={tuple(r.subject):r for r in engine.lab.candidates(self.trees)}

    def run(self,c,h,mode,context=None,address=None):
        q,form=c["q"],c["form"]
        if mode in ("directed","structural"):
            return base.execute(self.src,self.trees,self.rows,q,h,form,mode)
        if not h:
            return dict(abstained="no interpretation")
        start=perf_counter()
        if mode=="known":
            assert address
            out=engine.run(self.src,q,form,h,mode,6,address=address)
        else:
            assert address is None
            out=new.search(self.src,q,form,h,context,mode)
        if "abstained" not in out:
            proof,view=out["proof"],out["public"]
            base.prior.history.prev.audit(self.src,proof,perf_counter()-start,6)
            ob=engine.old.Obligation.from_question(q,form)
            if proof["selected"]:
                row=self.rows[tuple(proof["selected"])]
                base.prior.history.prev.audit_exclusions(proof,row,ob,self.trees)
                if mode=="checked":
                    w=new.Profile(row).witness(context[0])
                    check=out["search"]["context_check"]
                    assert check["lines"]==[w.lineno,w.end_lineno] and check["label"]==context[0]
                    assert self.src.span(row.fn.path,w.lineno,w.end_lineno)["ref"]["id"] in {a["id"] for a in proof["evidence"]}
            if view["state"]=="answered":
                assert base.prior.history.check(self.src,proof["selected"],ob,proof)["closed"]
                assert view["relation"]==out["search"]["binding"]
        return out


def ceiling(panel,record):
    run=Runner()
    results={}
    gold=read(panel+"_gold")
    for c in read(panel):
        i=c["id"];g=gold[i];h=g["hint"]
        results[i]={}
        for mode in ("directed","structural","bag","checked","known"):
            context=g["context"] if mode in ("checked","bag") else None
            address=g["proof"]["binding"]["subject"] if mode=="known" and h else None
            out=run.run(c,h,mode,context,address)
            results[i][mode]=dict(out=out,grade=base.grade(out,g["proof"]))
    base.save(DIR,panel+"_ceiling.json.gz",results,record)
    print({m:[sum(v[m]["grade"][k] for v in results.values()) for k in ("address","full","false_full","foreign")] for m in next(iter(results.values()))})


def historical():
    model=frozen()
    run=Runner()
    scores=json.loads(gzip.decompress((old.DIR/"scores.json.gz").read_bytes()))
    traces=json.loads(gzip.decompress((old.DIR/"trace.json.gz").read_bytes()))
    forms=old.read("boundaries")
    for c in old.read("final"):
        i=c["id"]
        if i not in {"F001","F002","F003","F004","F026"}:
            continue
        a=scores[i]["204/composed"]
        h=core_hint(model,c["q"])
        assert h==a["hint"]
        for mode in ("directed","structural"):
            assert run.run({**c,"form":forms[i]},h,mode)==traces[i][a["trace"]][mode]
    print("five frozen interpretations and ten historical proof traces reproduced")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    cli.add_argument("panel",choices=("pilot","final","historical"))
    args=cli.parse_args()
    if args.panel=="historical":
        historical()
    else:
        ceiling(args.panel,args.action=="record")
