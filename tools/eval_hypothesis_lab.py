"""Prospective scoring of one bounded static witness per obligation, independent of planning."""
import argparse
import ast
import gzip
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_natural_revision as prior
import skynet_applicable_answer as release
import skynet_hypothesis_lab as lab

old=prior.old
DIR=old.DIR.parent/"core_26"
BASE="882314c508508872864bd1d0928f81505ac9e2aa"
ARMS=("core16","core25","sequential","breadth","discriminate","ask","sequential4","breadth4","discriminate4")
ORACLES=("objects","kinds","links","alternatives")


def fixture(root,source):
    raw,_=old.ev.old.blob(root,BASE,old.ev.old.RANK)
    old.ev.archive.prior_eval.checkout_fixture(root,BASE,raw+b"\n"+source.encode()+b"\n")
    return lab.loop.read_head(root)


def previous(root,q,arm):
    if arm=="core25":
        p=prior.natural.Conversation(root,q)
        answer=p.answer()
        steps=p.first_steps
    else:
        raw=lab.loop.investigate(q,root,discovery="joint_plan")
        answer=old.old.prior.baseline(raw)
        steps=len(raw["steps"])
    fs=[]
    references={}
    for i,p in enumerate(answer["parts"]):
        obj=p.get("object") or {}
        for kind in dict.fromkeys(c["kind"] for c in p["claims"]):
            cs=[c for c in p["claims"] if c["kind"] in (kind,"site")]
            refs=[r for c in cs for r in c["refs"]]
            references.update((r["id"],r) for r in refs)
            fs.append(dict(slot=i,kind=kind,owner=obj.get("owner"),site=[obj.get("path"),obj.get("owner"),obj.get("line")],
                           label=None,origin=None,edges=[],texts=[c["text"] for c in cs],refs=list(dict.fromkeys(r["id"] for r in refs))))
    return dict(state=answer["state"],snapshot=answer["snapshot"],facts=fs,references=references,
                slots=[dict(kind=p["kind"],labels=[],owner=(p.get("object") or {}).get("owner")) for p in answer["parts"]],
                actions=[{}]*steps,hypotheses=[],decisions=[],gaps=[dict(slot=i,reason=p.get("gap"))
                for i,p in enumerate(answer["parts"]) if p.get("gap")],execution_observed=False)


def diagnostic(c,arm):
    grades=c["rubric"]
    if arm=="objects":
        return {"objects":sorted({(owner,g["label"]) for g in grades for owner in g["owners"] if g["label"]})}
    if arm=="kinds":
        return {"kinds":[g["kind"] for g in grades]}
    if arm=="links":
        return {"links":[(g["owners"][0],g["label"],g["kind"]) for g in grades]}
    return {"alternatives":[[tuple(a) for a in g["candidates"]] for g in grades]}


def run(root,c,arm):
    q=c["question"]
    if arm in ("core16","core25"):
        return previous(root,q,arm)
    if arm=="ask":
        if not c.get("reply"):
            return dict(state="insufficient",facts=[],references={},slots=[],actions=[],decisions=[],gaps=[
                dict(slot=0,reason="clarify",question="Какой объект, вход и вид проверки нужны?")],hypotheses=[])
        out=lab.research(c["reply"],root,"sequential")
        out["asked_first"]=True
        return out
    return lab.research(q,root,"discriminate" if arm in ORACLES else arm.rstrip("4"), steps=4 if arm.endswith("4") else 6,
                        hints=diagnostic(c,arm) if arm in ORACLES else None)


def pin_map(src):
    result={}
    for path in src.pages:
        code=src.snapshot.sources[path]
        lines=code.splitlines()
        for fn in ast.parse(code).body:
            if isinstance(fn,ast.FunctionDef):
                for n in range(fn.lineno,fn.end_lineno+1):
                    result.setdefault((fn.name,lines[n-1].strip()),[]).append((path,n))
    return result


def witness(f,w,refs,pins):
    if (f["kind"],f["owner"])!=(w["kind"],w["owner"]) or f["label"] not in (None,w["label"]):
        return False
    if w.get("origin") and f.get("origin") not in (None,w["origin"]):
        return False
    if w.get("site_line"):
        locs=pins[(w["owner"],w["site_line"])]
        if len(locs)!=1 or (f["site"][0],f["site"][2])!=locs[0]:
            return False
    path=[e[:2] for e in f["edges"]]
    if path and path!=w.get("edges",[]):
        return False
    text=" ".join(f["texts"])
    if not all(t in text for t in w.get("words",[])):
        return False
    for fn,line in w["pins"]:
        sites=pins.get((fn,line),[])
        if len(sites)!=1:
            raise ValueError(("non_unique_rubric_pin",fn,line))
        p,n=sites[0]
        if not any(refs[k]["path"]==p and refs[k]["start"]<=n<=refs[k]["end"] for k in f["refs"]):
            return False
    return True


def score(c,out,src,pins,truth,arm):
    refs=out["references"]
    for f in refs.values():
        lab.host.checked_item(src,f)
    assert len(refs)<=96 and len(out["actions"])<=6
    hit=set()
    valid=[]
    foreign=[]
    unchecked=[]
    wrong_goal=[]
    for f in out["facts"]:
        i=f["slot"]
        g=c["rubric"][i] if i<len(c["rubric"]) else {}
        matches=[k for k,w in truth.items() if witness(f,w,refs,pins)]
        if set(matches)&set(g.get("direct",[])):
            hit.add(i)
            valid.append([i,matches])
        elif set(matches)&set(g.get("support",[])):
            valid.append([i,matches])
        elif f["owner"] not in g.get("owners",[]):
            foreign.append([i,f["kind"],f["owner"]])
        else:
            wrong_goal.append([i,f["kind"]])
        if not matches and f["kind"] in ("compatible","excluded","transfer"):
            unchecked.append([i,f["kind"]])
    gs=c["rubric"]
    full=len(hit)==len(gs) and out["state"]=="answered" and not(foreign or unchecked or wrong_goal)
    partial=not full and bool(valid) and out["state"]=="partial" and not (foreign or unchecked or wrong_goal)
    hypotheses=out["hypotheses"]
    ruled=[h for h in hypotheses if h["history"][-1]=="refuted"]
    justified=[f for f in out["facts"] if f["kind"]=="excluded" and
               any(witness(f,w,refs,pins) for w in truth.values())]
    revised=sum(any(f["slot"]==earlier["slot"] and f["kind"]=="compatible" and
                any(witness(f,w,refs,pins) for w in truth.values()) for f in out["facts"][index+1:])
                for index,earlier in enumerate(out["facts"]) if earlier in justified)
    return dict(full=full,partial=partial,false_full=out["state"]=="answered" and not full,
        facts=sorted(hit),verified=valid,foreign=foreign,unsupported=unchecked,off_goal=wrong_goal,
        objects=sum((bool(set(s.get("labels",[]))&{g["label"]}) and any(a[1] in g["owners"] for a in s.get("candidates",[]))) or s.get("owner") in g["owners"]
                    for s,g in zip(out["slots"],gs)),
        kinds=sum(s["kind"]==g["kind"] for s,g in zip(out["slots"],gs)),
        candidate_count=len(hypotheses),on_subject=sum(h["statement"].get("object",[None,None])[1] in gs[h["slot"]]["owners"]
                  for h in hypotheses if h["slot"]<len(gs)),confirmed=sum(h["history"][-1]=="confirmed" for h in hypotheses),
        unresolved=sum(h["history"][-1]=="unresolved" for h in hypotheses),refuted=len(ruled),verified_refutations=len(justified),
        revised_after_refutation=revised,
        static_limit=sum(any(gap["slot"]==i and gap["reason"] in ("requires_execution_observation","unavailable_information")
                   for gap in out["gaps"]) for i,g in enumerate(gs) if g["kind"]=="runtime"),
        asked=arm=="ask" or any(gap.get("question") for gap in out["gaps"]),
        steps=len(out["actions"]),decisions=len(out["decisions"]),
        shared=sum(v["beneficiaries"]>1 and v["cost"]>0 for v in out["decisions"]),
        contrast_tests=sum(v["contrasting_bindings"] for v in out["decisions"]),
        steps_on_satisfied=sum(v["already_satisfied"]*v["cost"] for v in out["decisions"]),
        empty_lookups=sum(a.get("tool")=="calls" and a.get("status")!="call_sites" for a in out["actions"]))


def revision_case(root,c):
    result={}
    for version,cls in (("core25",prior.natural.Conversation),("release",release.Conversation)):
        p=cls(root,c["question"])
        first=p.answer()
        p.receive(c["reply"])
        out=p.finish()
        src,_=lab.loop.read_head(root)
        for part in out["parts"]:
            for claim in part["claims"]:
                for ref in claim["refs"]:
                    lab.host.checked_item(src,ref)
        visible={q["id"] for q in out["parts"] if q["claims"]}
        initial={q["id"] for q in first["parts"] if q["claims"]}
        result[version]=dict(answer=out,first=first,bank=sum(map(len,p.bank.values())),decisions=p.decisions,
             exposed=sorted(visible & set(c["hold"])),lost_independent=sorted((initial-set(c["hold"]))-visible),
             retained=sorted(visible-set(c["hold"])))
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify","summary","case"))
    parser.add_argument("id",nargs="?")
    opts=parser.parse_args()
    if opts.mode=="case":
        if not sys.stdout.isatty():
            sys.stdout.reconfigure(encoding="utf-8")
        logs=json.loads(gzip.decompress((DIR/"trace.json.gz").read_bytes()))
        print(json.dumps(logs[opts.id]["discriminate"],ensure_ascii=False,indent=1))
        return
    if opts.mode=="summary":
        from statistics import median
        rows=old.old.read(DIR/"scores.json")
        times=old.old.read(DIR/"latency.json")
        for a in (*ARMS,*ORACLES):
            selected=[(i,r[a]) for i,r in rows.items() if a in r]
            print(a,len(selected),{k:sum(len(r[k]) if isinstance(r[k],list) else r[k] for _,r in selected)
                for k in selected[0][1]},'median_ms',median(times[i][a] for i,_ in selected))
        return
    data=old.old.read(DIR/"final.json")
    scores,traces,times,edits={},{},{},{}
    with tempfile.TemporaryDirectory() as tmp:
        root=old.old.clone(tmp)
        for group in data:
            src,_=fixture(root,group["source"])
            pins=pin_map(src)
            for c in group.get("edits",[]):
                edits[c["id"]]=revision_case(root,c)
            for n,c in enumerate(group["cases"]):
                i=c["id"]
                scores[i],traces[i],times[i]={},{},{}
                arms=ARMS+(ORACLES if c.get("diagnostic") else ())
                for arm in arms[n%len(arms):]+arms[:n%len(arms)]:
                    t=perf_counter()
                    out=run(root,c,arm)
                    times[i][arm]=round((perf_counter()-t)*1000)
                    traces[i][arm]=out
                    scores[i][arm]=score(c,out,src,pins,group["truth"],arm)
    write=opts.mode=="record"
    for name,data in (("trace.json.gz",traces),("scores.json",scores),("new_edits.json.gz",edits)):
        old.old.artifact(DIR/name,data,write)
    if write:
        old.old.artifact(DIR/"latency.json",times,True)
    print(opts.mode,len(scores),"cases")


if __name__=="__main__":
    main()
