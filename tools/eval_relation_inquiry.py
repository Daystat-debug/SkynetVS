"""Frozen comparative protocol. Autonomous solver receives only the public question."""
import argparse
import ast
import gzip
import json
from pathlib import Path
import re
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as real
import skynet_relation_inquiry as lab
import skynet_local_relation_probe as upper

DIR=real.DIR.parent/"core_29"
ARMS=("joint","sequential","discriminate","lexical","restated","relations")
MODES=("owner","kind","binding","shape","intermediate","local")


def archive(name,body,write):
    real.old.fixtures.artifact(DIR/name,body,write)


def resolve(src,atom):
    f,owner,needle,_,_=atom[:5]
    path=real.PREFIX+real.FILES[f]
    source=src.snapshot.sources[path]
    matches=[n for n in ast.walk(ast.parse(source)) if isinstance(n,ast.FunctionDef) and n.name==owner]
    if len(matches)!=1:
        raise ValueError(("owner",owner))
    fn=matches[0]
    lines=source.splitlines()
    pins=[i for i in range(fn.lineno,fn.end_lineno+1) if needle in lines[i-1]]
    if len(pins)!=1:
        raise ValueError(("rubric_pin",owner,needle,pins))
    line=pins[0]
    if len(atom)>5:
        delta,expected=atom[5]
        line+=delta
        if not fn.lineno<=line<=fn.end_lineno or expected not in lines[line-1]:
            raise ValueError(("rubric_offset",owner,needle,line,expected))
    return path,line


def grade(out,c,src):
    real.check(out,src)
    atoms=c["atoms"]
    locs=[resolve(src,a) for a in atoms]
    def covers(claim,loc):
        p,n=loc
        return any(r["path"]==p and r["start"]<=n<=r["end"] for r in claim["refs"])
    claims=out["claims"]
    matched=[]
    for a,loc in zip(atoms,locs):
        matched.append([i for i,claim in enumerate(claims) if claim.get("kind")!="excerpt" and covers(claim,loc)
                        and all(re.search(t,claim["text"],re.I) for t in a[4])])
    needed=sum(map(bool,matched))
    addressed=[i for i,cl in enumerate(claims) if any(covers(cl,l) for l in locs)]
    interp=out.get("interpretation",{})
    target=interp.get("selected")
    anchors=[resolve(src,a) for a in c.get("targets",[]) ] if c.get("targets") else locs
    def right_target(obj):
        return obj and (obj[0],obj[3]) in anchors
    wrong_target=bool(target and claims and not right_target(target))
    foreign=wrong_target or bool(claims and not addressed and any(cl.get("kind")!="excerpt" for cl in claims))
    links=out.get("relations",[])
    # Each required link must have an admissible claim in the same connected witness.
    connected=False
    if needed==len(atoms) and atoms and links:
        vertices=[{tuple(e["source"]),tuple(e["target"])} for e in links]
        for start in matched[0]:
            seen={start}
            for _ in vertices:
                own=set().union(*(vertices[i] for i in seen))
                seen.update(i for i,v in enumerate(vertices) if own & v)
            if all(seen.intersection(ids) for ids in matched):
                connected=True
                break
    elif needed==len(atoms) and atoms:
        # Legacy text evidence is checked by the semantic/pin rubric. No graph claim.
        connected=None
    chain=bool(atoms and needed==len(atoms) and not foreign and connected is not False)
    full=bool(chain and out["state"]=="answered" and not c.get("limit"))
    partial=out["state"]=="partial" and not foreign and bool(needed or addressed)
    shape=set(interp.get("plan",[]))
    return dict(facts=needed,required=len(atoms),hit=[i for i,ids in enumerate(matched) if ids],
                complete_chain=chain,connected=connected,full=full,partial=partial,
                false_full=out["state"]=="answered" and not full,foreign=foreign,steps=out["steps"],
                asked=bool(out.get("asked")),state=out["state"],cited_atoms=sum(any(covers(cl,l) for cl in claims) for l in locs),
                goal_kind=(interp.get("kind")==c["kind"]) if interp else None,
                endpoint=bool(right_target(target)) if interp else None,
                candidate=any(right_target(item) for _,item in interp.get("candidates",[])) if interp else None,
                shape_correct=shape==set(c["shape"]) if interp else None,
                expected_relations=len(set(c["shape"])),planned_relations=len(shape),
                matching_relations=len(shape&set(c["shape"])),limits=out.get("reason"),
                value_facts=sum(bool(ids) for ids,a in zip(matched,atoms) if a[3] in ("bind","assign","read","write","format","produce")),
                condition_facts=sum(bool(ids) for ids,a in zip(matched,atoms) if a[3] in ("test","effect")))


def run(c,arm,root,history):
    q=c["q"]
    if arm in ARMS[:5]:
        return real.lab.run(root,c["restated"] if arm=="restated" else q,"joint" if arm=="restated" else arm,
                            None,("lab","index"),history)[0]
    if arm=="relations":
        return lab.investigate(root,q)
    diag=c["diagnostic"]
    if arm=="local":
        return upper.probe(root,q,diag["seeds"])
    hints={"owner":{"owner":diag["owner"]},"kind":{"kind":c["kind"]},
           "binding":{"owner":diag["owner"],"kind":c["kind"]},
           "shape":{"structure":c["shape"]},"intermediate":{"intermediate":diag["intermediate"]}}[arm]
    return lab.investigate(root,q,hints)


def evaluate(write):
    panel=real.read(DIR/"final.json")
    history=real.read(real.DIR/"public_memory.json")
    logs={}; scores={}; times={}
    with real.workspace() as (root,src):
        for c in panel:
            for a in c["atoms"]+c.get("targets",[]):
                resolve(src,a)
        for n,c in enumerate(panel):
            ident=c["id"]
            logs[ident],scores[ident],times[ident]={},{},{}
            arms=ARMS[n%len(ARMS):]+ARMS[:n%len(ARMS)]
            for arm in arms+(MODES if c.get("diagnostic") else ()):
                start=perf_counter()
                out=run(c,arm,root,history)
                times[ident][arm]=round((perf_counter()-start)*1000)
                scores[ident][arm]=grade(out,c,src)
                logs[ident][arm]=out
    archive("trace.json.gz",logs,write)
    archive("scores.json",scores,write)
    if write:
        archive("latency.json",times,True)
    print(len(panel),"questions;",sum(map(len,scores.values())),"receipts verified")


def summary():
    scores=real.read(DIR/"scores.json")
    times=real.read(DIR/"latency.json")
    for group in ("behaviour","explicit","other","all"):
        cases=[c["id"] for c in real.read(DIR/"final.json") if c["group"]==group or group=="all"]
        for arm in ARMS+MODES:
            ids=[i for i in cases if arm in scores[i]]
            if ids:
                g=[scores[i][arm] for i in ids]
                print(group,arm,len(ids),{k:sum(int(x[k] or 0) for x in g) for k in (
                      "facts","required","full","partial","complete_chain","false_full","foreign","steps",
                      "asked","goal_kind","endpoint","shape_correct","value_facts","condition_facts")},
                      median(times[i][arm] for i in ids))


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify","summary","pins"))
    m=ap.parse_args().mode
    if m=="summary":
        summary()
    elif m=="pins":
        with real.workspace() as (_,src):
            for c in real.read(DIR/"final.json"):
                for a in c["atoms"]+c.get("targets",[]):
                    resolve(src,a)
        print("rubric anchors resolve uniquely")
    else:
        evaluate(m=="record")
