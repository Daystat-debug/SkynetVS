"""Paired lab replay on an unmodified real Git HEAD; rubrics never enter autonomous runs."""
import argparse
from contextlib import contextmanager
import gzip
import json
from pathlib import Path
import re
import sys
import tempfile
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import skynet_real_inquiry as lab
import build_research_experience as old

DIR=old.DIR.parent/"core_28"
ARMS=("core16","core25","sequential","discriminate","pooled","literal","lexical","joint_no_memory","joint")
FILES={"C":"context_search.py","G":"git_source.py","R":"retrieval/m130_rank.py",
       "F":"retrieval/m126_rank.py","S":"retrieval/m127_symbol.py"}
PREFIX="modules/developer_task_ui/app/"
read=old.fixtures.read


@contextmanager
def workspace():
    with tempfile.TemporaryDirectory() as tmp:
        root=old.fixtures.clone(tmp)
        old.fixtures.ev.pilot.git("-C",str(root),"update-ref","--no-deref","HEAD",lab.BASE)
        src,_=lab.loop.read_head(root)
        assert src.commit==lab.BASE and set(src.pages)=={PREFIX+p for p in FILES.values()}
        yield root,src


def archive(name, data, write):
    old.fixtures.artifact(DIR/name,data,write)


def check(out,src):
    assert 0<=out["steps"]<=6
    refs={r["id"]:r for c in out["claims"] for r in c["refs"]}
    assert len(refs)<=96 and (not refs or out["snapshot"]==src.commit)
    for r in refs.values():
        lab.host.checked_item(src,r)
    lab.loop.head_current(src)


def assess(out, rubric,src):
    check(out,src)
    hit=[]; supported=[]; foreign=[]; causal_review=[]; retrieved=[]
    for i,r in enumerate(rubric):
        path=PREFIX+FILES[r["file"]]
        lines=src.snapshot.sources[path].splitlines()
        allowed=r["range"]
        assert all(1<=a<=b<=len(lines) for a,b in allowed)
        def pins(claim,ns):
            return all(any(ref["path"]==path and ref["start"]<=n<=ref["end"] for ref in claim["refs"]) for n in ns)
        pool=[c for c in out["claims"] if c.get("slot") in (None,r.get("slot",i))]
        for a in r["atoms"]:
            assert a["pins"] and all(1<=n<=len(lines) for n in a["pins"])
            candidates=[c for c in pool if pins(c,a["pins"])]
            if candidates:
                retrieved.append([i,a["name"]])
            if any((c.get("kind")!="excerpt" or a.get("location")) and
                   all(re.search(p,c["text"],re.I) for p in a["terms"]) for c in candidates):
                hit.append([i,a["name"]])
        for c in pool:
            if (any(pins(c,[n]) for n in r.get("support",[])) and
                (c.get("kind")=="excerpt" or c["text"].strip())):
                supported.append(i)
    for c in out["claims"]:
        subjects=[r for i,r in enumerate(rubric) if c.get("slot") in (None,r.get("slot",i))]
        on_subject=any(ref["path"]==PREFIX+FILES[r["file"]] and
                       any(lo<=ref["start"]<=hi for lo,hi in r["range"])
                       for r in subjects for ref in c["refs"])
        if not on_subject and c.get("kind")!="excerpt":
            foreign.append(c["text"])
        if (c.get("kind") in ("condition","excluded","compatible") or c.get("control") or
            "услови" in c["text"].casefold() and c.get("kind")!="excerpt"):
            causal_review.append(c["text"])
    n=sum(len(r["atoms"]) for r in rubric)
    limitation=any(r.get("limit") for r in rubric)
    gaps=set(out.get("gaps",[]))|{out.get("reason")}
    required={r["limit"] for r in rubric if r.get("limit")}
    reasons={"runtime":{"runtime","requires_execution_observation","observation_required","unavailable_information"},
             "unknown_edit":{"intent_under_revision","clarify_revision"},
             "scope":{"out_of_scope","external"},"ambiguous":{"which_occurrence","clarification","clarify_revision"},
             "static_unknown":{"unknown_predicate_value"}}
    if any(c.get("kind")=="chain" and "неизвест" in c["text"].casefold() for c in out["claims"]):
        gaps.add("unknown_predicate_value")
    limit_ok=bool(required) and not foreign and all(gaps & reasons.get(k,set()) for k in required)
    full=bool(n and len(hit)==n and not limitation and not foreign and out["state"]=="answered")
    false_full=out["state"]=="answered" and not full
    partial=bool((hit or supported) and out["state"]=="partial" and not foreign)
    return dict(hit=hit,available=n,retrieved=retrieved,full=full,partial=partial,false_full=false_full,
                foreign=foreign,causal_review=causal_review,limit_ok=limit_ok,asked=bool(out.get("asked")),
                state=out["state"],steps=out["steps"])


def run_round(root,src,case,arm,policy,history):
    public=case["public"]
    context=(public.get("project","lab"),public.get("area","index"))
    tick=perf_counter()
    out,plan=lab.run(root,public["q"],arm,policy,context,history)
    ms=[round((perf_counter()-tick)*1000)]
    log=dict(first=out)
    grades=dict(first=assess(out,case["before"],src))
    if "reply" in public:
        tick=perf_counter()
        if plan is not None:
            plan.receive(public["reply"])
            final=lab.conversation_output(plan,plan.finish(),plan.second_steps)
            log["edits"]=plan.decisions
            log["bank_claims"]=sum(len(v) for v in plan.bank.values())
        elif public.get("restated"):
            final,_=lab.run(root,public["restated"],arm,policy,context,history)
        else:
            final=dict(state="insufficient",claims=[],steps=0,reason="clarify_revision",snapshot=src.commit,asked=True)
        ms.append(round((perf_counter()-tick)*1000))
        grades["after"]=assess(final,case["after"],src)
        log["after"]=final
    return log,grades,ms


def evaluate(panel,write):
    cases=read(DIR/(panel+".json"))
    history=read(DIR/"public_memory.json")
    policy=dict(view=read(old.DIR/"policy.json"),margin=read(old.DIR/"calibrated.json")["margin"])
    logs={}; grades={}; times={}
    with workspace() as (root,src):
        for i,c in enumerate(cases):
            key=c["id"]
            assert key not in logs
            logs[key],grades[key],times[key]={},{},{}
            for arm in ARMS[i%len(ARMS):]+ARMS[:i%len(ARMS)]:
                logs[key][arm],grades[key][arm],times[key][arm]=run_round(root,src,c,arm,policy,history)
            public=c["public"]
            if public.get("restated"):
                t=perf_counter()
                out,_=lab.run(root,public["restated"],"joint",policy,(public.get("project","lab"),public.get("area","index")),history)
                times[key]["restart"]=[round((perf_counter()-t)*1000)]
                logs[key]["restart"]={"after":out}
                grades[key]["restart"]={"after":assess(out,c["after"],src)}
            if c.get("oracle"):
                t=perf_counter()
                o=lab.core.research(public["q"],root,"discriminate",hints={"links":c["oracle"]})
                result=dict(state=o["state"],snapshot=o["snapshot"],steps=len(o["actions"]),reason=o["reason"],
                            gaps=[g["reason"] for g in o["gaps"]],claims=[dict(kind=f["kind"],text=" ".join(f["texts"]),
                            refs=[o["references"][j] for j in f["refs"]],slot=f["slot"]) for f in o["facts"]])
                logs[key]["oracle"]={"first":o}
                grades[key]["oracle"]={"first":assess(result,c["before"],src)}
                times[key]["oracle"]=[round((perf_counter()-t)*1000)]
        manifest={p:src.reader._run("ls-tree","-z","--full-tree",src.commit,"--",p).decode().split()[2]
                  for p in sorted(src.pages)}
    archive(panel+"_blobs.json",manifest,write)
    archive(panel+"_trace.json.gz",logs,write)
    archive(panel+"_scores.json",grades,write)
    if write:
        archive(panel+"_ms.json",times,True)
    print(panel,len(cases),"questions",sum(len(v) for v in grades.values()),"arms; snapshot",lab.BASE)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("panel",choices=("calibration","final"))
    parser.add_argument("mode",choices=("record","verify"))
    opts=parser.parse_args()
    evaluate(opts.panel,opts.mode=="record")
