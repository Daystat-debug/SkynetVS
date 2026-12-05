"""Paired Core 0.30 lab, Git evidence replay and blinded semantic scoring."""
import argparse
from contextlib import ExitStack
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import sys
import tempfile
from time import monotonic, perf_counter
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as real
import skynet_behavior_witness as solver

DIR=real.DIR.parent/"core_30"
ARMS=("0.28","0.29","witness","translated")
TRANSLATE=("Translate the user's software question into concise natural English. Preserve polarity, "
           "participants and quantities. Do not solve it, add keywords or guess identifiers. "
           'Return JSON with a single string field "translation".')


def write(name,obj,record):
    real.old.fixtures.artifact(DIR/name,obj,record)


def load(name):
    raw=(DIR/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def check_panel(src,cases):
    old=real.read(real.DIR/"final.json")
    old_questions={c["public"]["q"].casefold() for c in old}
    old_questions.update(c["q"].casefold() for c in real.read(real.DIR.parent/"core_29/final.json"))
    assert len(cases)==len({c["q"] for c in cases})==len({c["id"] for c in cases})==16
    for c in cases:
        assert c["q"].casefold() not in old_questions and "_" not in c["q"]
        for code,num,needle,meaning in c["atoms"]:
            path=real.PREFIX+real.FILES[code]
            line=src.snapshot.sources[path].splitlines()[num-1]
            if needle not in line or not meaning:
                raise ValueError((c["id"],num,needle,line))


def model_input(question):
    return sha256(json.dumps([TRANSLATE,question],ensure_ascii=False).encode()).hexdigest()


def translate(provider,cache,question,deadline):
    digest=model_input(question)
    if provider:
        original=provider._request
        def capped(method,path,*args,**kw):
            available=deadline-monotonic()-1.8
            if available<=0:
                raise TimeoutError()
            kw["timeout"]=min(available,kw.get("timeout",15))
            return original(method,path,*args,**kw)
        try:
            with patch.object(provider,"_request",capped):
                raw,usage=provider.complete(TRANSLATE,question)
            cache[digest]=dict(raw=raw,usage=usage)
        except Exception as exc:
            cache[digest]=dict(error=type(exc).__name__)
    item=cache.get(digest, {"error":"provider_unavailable"})
    if "error" in item:
        raise solver.host.Rejected("translation_provider_error")
    try:
        obj=json.loads(item["raw"])
        val=obj["translation"]
        if set(obj)!={"translation"} or not isinstance(val,str) or not 1<=len(val)<=600 or not val.isascii():
            raise ValueError()
    except (ValueError,KeyError,TypeError):
        raise solver.host.Rejected("translation_format") from None
    return val


def run(record):
    cases=load("panel.json")
    history=real.read(real.DIR/"public_memory.json")
    times={}; trace={}; review={}
    cache={} if record else load("translations.json")["calls"]
    with ExitStack() as stack:
        root,src=stack.enter_context(real.workspace())
        check_panel(src,cases)
        provider=None
        if record:
            model_sha=runtime_sha=None
            tick=perf_counter()
            startup_error=None
            try:
                import m289_diagnostic
                m289_diagnostic.verify_package()
                import runtime289
                model_sha,runtime_sha=runtime289.MODEL_SHA256,runtime289.RUNTIME_SHA256
                profile=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="cw30-")))
                provider=stack.enter_context(runtime289.LocalProvider(profile))
            except Exception as exc:
                startup_error=type(exc).__name__
            model=dict(startup_ms=round(1000*(perf_counter()-tick)),model=model_sha,
                       runtime=runtime_sha,startup_error=startup_error,calls=cache)
        for idx,c in enumerate(cases):
            k=c["id"]; q=c["q"]
            trace[k]={}; times[k]={}; review[k]={}
            shift=idx%len(ARMS)
            for arm in ARMS[shift:]+ARMS[:shift]:
                tick=perf_counter()
                if arm=="0.28":
                    out=real.lab.run(root,q,"joint",None,("lab","index"),history)[0]
                elif arm=="0.29":
                    out=solver.prior.investigate(root,q)
                else:
                    callback=(lambda text,dl:translate(provider,cache,text,dl)) if arm=="translated" else None
                    out=solver.investigate(root,q,callback)
                times[k][arm]=round(1000*(perf_counter()-tick))
                real.check(out,src)
                trace[k][arm]=out
                code=blind_id(k,arm)
                review[k][code]=dict(state=out["state"],reason=out.get("reason"),claims=[
                    dict(text=x["text"],kind=x.get("kind"),urls=[r["url"] for r in x["refs"]]) for x in out["claims"]])
            print(k,flush=True)
    write("trace.json.gz",trace,record)
    write("blind.json",review,record)
    if record:
        write("translations.json",model,True)
        write("latency.json",times,True)


def blind_id(case,arm):
    return sha256(("behavior-probe/"+case+"/"+arm).encode()).hexdigest()[:10]


def score():
    logs=load("trace.json.gz"); judgement=load("review.json"); ms=load("latency.json")
    rows={}
    for c in load("panel.json"):
        k=c["id"]; rows[k]={}
        for arm in ARMS:
            out=logs[k][arm]
            code=blind_id(k,arm)
            decision=judgement[k][code]
            hit=decision["hit"]
            assert len(set(hit))==len(hit)
            for i in hit:
                file,line,_,_=c["atoms"][i]
                assert 0<=i<len(c["atoms"]) and any(
                    x.get("kind")!="excerpt" and any(
                        r["path"]==real.PREFIX+real.FILES[file] and r["start"]<=line<=r["end"] for r in x["refs"])
                    for x in out["claims"]), (k,arm,i)
            full=bool(c["atoms"] and len(hit)==len(c["atoms"]) and out["state"]=="answered"
                      and not (decision["foreign"] or decision["error"] or c.get("limit")))
            rows[k][arm]=dict(full=full,partial=bool(hit and not full and not decision["foreign"]),
                              false_full=out["state"]=="answered" and not full,foreign=decision["foreign"],
                              facts=len(hit),required=len(c["atoms"]),steps=out["steps"],ms=ms[k][arm],
                              no_claims=not out["claims"],reason=out.get("reason"),code=code)
    for arm in ARMS:
        rr=[v[arm] for v in rows.values()]
        print(arm,{k:sum(r[k] for r in rr) for k in ("full","partial","false_full","foreign","facts","required","steps","no_claims")},
              "median_ms",median(r["ms"] for r in rr))
    return rows


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify","pins","scores","check-scores","ask"))
    ap.add_argument("question",nargs="?")
    args=ap.parse_args()
    if args.mode in ("scores","check-scores"):
        write("scores.json",score(),args.mode=="scores")
    elif args.mode=="pins":
        with real.workspace() as (_,src):
            check_panel(src,load("panel.json"))
    elif args.mode=="ask":
        if not args.question:
            ap.error("expected a question")
        with real.workspace() as (root,src):
            out=solver.investigate(root,args.question)
            real.check(out,src)
            print(out["state"],out["reason"] or "")
            for claim in out["claims"]:
                print(claim["text"])
                for ref in claim["refs"]:
                    print(ref["url"])
    else:
        run(args.mode=="record")
