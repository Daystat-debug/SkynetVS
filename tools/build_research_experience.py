"""Lab acquisition from public synthetic questions. This path never imports scoring rubrics."""
import argparse
import ast
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_episode_memory as fixtures
import skynet_experience_receipts as receipts
import skynet_research_experience as memory

DIR=Path(__file__).resolve().parents[1]/"docs/maintenance/core_27"
BASE="882314c508508872864bd1d0928f81505ac9e2aa"


def fixture(root,source):
    raw,_=fixtures.ev.old.blob(root,BASE,fixtures.ev.old.RANK)
    fixtures.ev.archive.prior_eval.checkout_fixture(root,BASE,raw+b"\n"+source.encode()+b"\n")
    return memory.core.loop.read_head(root)[0]


def program_shape(source):
    functions=ast.parse(source).body
    if not all(isinstance(fn,ast.FunctionDef) for fn in functions):
        raise ValueError("only_synthetic_function_fixtures")
    colors={fn.name:"function" for fn in functions}
    for _ in range(len(functions)+1):
        updated={}
        for fn in functions:
            body=deepcopy(fn)
            body.name="function"
            locals_={a.arg:f"param{i}" for i,a in enumerate(body.args.args)}
            for node in ast.walk(body):
                if isinstance(node,ast.arg):
                    node.arg=locals_[node.arg]
                if isinstance(node,ast.Name):
                    node.id=colors.get(node.id,locals_.setdefault(node.id,"var"+str(len(locals_))))
                if isinstance(node,ast.Constant):
                    node.value=type(node.value).__name__
            updated[fn.name]=memory.digest(ast.dump(body))
        colors=updated
    return memory.digest(sorted(colors.values()))


def archive(name,body,write):
    fixtures.artifact(DIR/name,body,write)


def acquire(root,groups,old_logs):
    episodes=[]
    payload={}
    for group in groups:
        src=fixture(root,group["source"])
        auditor=receipts.Auditor(src)
        for case in group["questions"]:
            for budget in (4,6):
                for policy in (memory.SEQ,memory.DISC):
                    name=policy+("4" if budget==4 else "")
                    out,choice=memory.investigate(root,case["question"],policy,budget)
                    historical=old_logs[case["id"]][name]
                    # Fresh execution must reproduce the actual tools, terminal result and proof bytes.
                    for field in ("snapshot","state","actions","facts","references","hypotheses","decisions","gaps"):
                        if memory.digest(out[field])!=memory.digest(historical[field]):
                            raise ValueError(("historical_drift",case["id"],name,field))
                    audit=auditor.admit(out)
                    eid=memory.digest([choice["key"],policy])
                    outcomes=sorted({h.get("reason") for h in out["hypotheses"] if h.get("reason")} |
                                    {g["reason"] for g in out["gaps"]})
                    ep=dict(id=eid,key=choice["key"],policy=policy,group=src.commit,budget=budget,outcomes=outcomes,
                            fork=choice["fork"],steps=len(out["actions"]),actions_hash=memory.digest(out["actions"]),
                            audit=audit,source_case=case["id"],archive_arm=name,source="core26_observed_and_reexecuted",
                            user_confirmation=None)
                    episodes.append(ep)
                    payload[eid]=dict(question=case["question"],episode=ep,selection=choice,result=out)
    return episodes,payload


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("acquire","verify"))
    args=ap.parse_args()
    write=args.mode=="acquire"
    groups=fixtures.read(DIR/"acquisition.json")
    accepted_logs=json.loads(gzip.decompress((DIR.parent/"core_26"/"trace.json.gz").read_bytes()))
    with tempfile.TemporaryDirectory() as tmp:
        root=fixtures.clone(tmp)
        start=perf_counter()
        episodes,payload=acquire(root,groups,accepted_logs)
        acquire_ms=round(1000*(perf_counter()-start))
        t=perf_counter()
        view=memory.fit(episodes)
        fit_ms=round(1000*(perf_counter()-t),3)
        assert memory.fit(episodes+episodes)==view
        archive("episodes.json.gz",payload,write)
        archive("policy.json",view,write)
        if write:
            archive("fit_time.json",dict(acquisition_ms=acquire_ms,fit_ms=fit_ms),True)
    print(len(episodes),"episodes,",len(view["pairs"]),"paired forks,",len(view["rules"]),"rules",fit_ms,"ms fit")


if __name__=="__main__":
    main()
