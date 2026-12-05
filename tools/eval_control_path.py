"""Reproduce the known-subject comparison. Rubrics never enter planner calls."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as real
import skynet_control_path as lab

DIR=real.DIR.parent/"core_31"


def path(alias):
    return real.PREFIX+real.FILES[alias]


def grade(out, case, src):
    """Ground the privately specified Boolean expressions in the original predicates."""
    goal=case["subject"]
    expected={}
    for alias,line,kind,label,pins in case["facts"]:
        filename=path(alias)
        if kind in ("pass","loop_all","loop_previous"):
            tests={n.lineno:ast.unparse(n.test) for n in ast.walk(ast.parse(src.snapshot.sources[filename]))
                   if isinstance(n,ast.If)}
            label=re.sub(r"~(\d+)",lambda m:"НЕ ("+tests[int(m[1])]+")",label)
        expected[(filename,line,kind,label)]={(path(p),num) for p,num in pins}
    assert len(expected)==len(case["facts"])
    hits=set()
    errors=[]
    endpoint_seen=False
    for claim in out["claims"]:
        key=tuple(claim["key"])
        def covers(p,n):
            return any(r["path"]==p and r["start"]<=n<=r["end"] for r in claim["refs"])
        if key[2]=="target":
            endpoint_seen=(key==(path(goal[0]),goal[1],"target",goal[1]) and covers(key[0],goal[1]))
            if not endpoint_seen:
                errors.append(key)
        elif key in expected and all(covers(p,n) for p,n in expected[key]):
            hits.add(key)
        else:
            errors.append(key)
    content=bool(expected and hits==set(expected) and not errors and case["closable"])
    full=bool(content and endpoint_seen and out["state"]=="answered")
    return dict(full=full,content=content,partial=bool(hits and not full and not errors),
                false_full=out["state"]=="answered" and not full, unexpected=errors,
                hits=len(hits),required=len(expected),no_claims=not out["claims"],
                steps=out["steps"],gaps=out["gaps"])


def read_cases():
    cases=json.loads((DIR/"panel.json").read_bytes())
    assert len(cases)==len({c["id"] for c in cases})==len({tuple(c["subject"]) for c in cases})==16
    return cases


def compare(record):
    cases=read_cases()
    archive=real.old.fixtures.artifact
    trace={}; scores={}; times={}; blind={}
    with real.workspace() as (root,src):
        for i,c in enumerate(cases):
            k=c["id"]
            f,line,entry=c["subject"]
            subject=lab.Subject(path(f),line,entry)
            trace[k]={}; scores[k]={}; times[k]={}; blind[k]={}
            modes=lab.MODES[i%4:]+lab.MODES[:i%4]
            for mode in modes:
                tick=perf_counter()
                out=lab.investigate(root,subject,mode)
                times[k][mode]=round(1000*(perf_counter()-tick))
                real.check(out,src)
                trace[k][mode]=out
                scores[k][mode]=grade(out,c,src)
                code=sha256(f"31/{k}/{mode}".encode()).hexdigest()[:10]
                blind[k][code]=dict(state=out["state"],gaps=out["gaps"],
                    claims=[dict(text=r["text"],urls=[a["url"] for a in r["refs"]]) for r in out["claims"]])
    for filename,body in (("trace.json.gz",trace),("scores.json",scores),("answers.json",blind)):
        archive(DIR/filename,body,record)
    if record:
        archive(DIR/"latency.json",times,True)
    for mode in lab.MODES:
        rows=[s[mode] for s in scores.values()]
        print(mode,{key:sum(r[key] for r in rows) for key in
                    ("full","content","partial","false_full","hits","required","no_claims","steps")},
              "unexpected",sum(bool(r["unexpected"]) for r in rows))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=("record","verify","ask"))
    cli.add_argument("file",nargs="?",choices=tuple(real.FILES))
    cli.add_argument("line",type=int,nargs="?")
    cli.add_argument("--entry",default="")
    args=cli.parse_args()
    if args.mode=="ask":
        if args.file is None or args.line is None:
            cli.error("ask needs file code and statement line")
        with real.workspace() as (root,src):
            result=lab.investigate(root,lab.Subject(path(args.file),args.line,args.entry))
            real.check(result,src)
            print(result["state"],*", ".join(result["gaps"]).splitlines())
            for claim in result["claims"]:
                print(claim["text"])
                for ref in claim["refs"]:
                    print(ref["url"])
    else:
        compare(args.mode=="record")
