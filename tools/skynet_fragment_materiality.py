"""Question-only fragment observations and a small supervised four-class gate."""
from collections import Counter
import math
from random import Random
import re

import skynet_gap_detection as prior

CLASSES=("entity","context","detail","style")
ESSENTIAL=CLASSES[:2]


def words(q):
    return [t for t,_,_ in prior.tokens(q) if t.isalnum()]


def features(q,c):
    start,end=c["offset"],c["offset"]+len(c["span"])
    left,right=words(q[:start]),words(q[end:])
    ws=words(c["span"])
    f={"bias","governor="+c["left"],"next="+c["right"],"type="+c["kind"],
       "len="+str(min(4,len(ws))),"in_quote="+str(c["quotes"]),
       "proposal="+str(c["proposal"]),"overlap="+c["overlap"],
       "clause="+str(len(re.findall(r"[?!.]",q[:start]))),
       "deletion="+c["deletion"],"lhs="+str(start<len(q)/2)}
    for side,ctx in (("l",left[-4:][::-1]),("r",right[:4])):
        for i,w in enumerate(ctx):
            f.add(side+str(i)+"="+w[:5])
        if len(ctx)>=2:
            f.add(side+"pair="+ctx[0][:4]+"/"+ctx[1][:4])
    for w in ws:
        f.add("stem="+w[:4])
        f.add("suffix="+w[-3:])
    f.add("attach="+c["left"]+"/"+c["overlap"])
    return sorted(f)


def measure(ins,q,parsed,span,start,left,right,kind,old,hard):
    end=start+len(span)
    h=parsed["hint"] if parsed else {}
    quotes=[x[1].casefold() for x in h.values()]
    fragment=span.casefold()
    overlap=("exact" if fragment in quotes else "part" if any(prior.acquisition.contains(fragment,s)
             or prior.acquisition.contains(s,fragment) for s in quotes) else "none")
    other,_=ins.decode(q[:start]+q[end:])
    def labels(p):
        return [v[0] for _,v in sorted(p["hint"].items())] if p else []
    deletion="same" if labels(parsed)==labels(other) else "changed"
    return dict(span=span,offset=start,left=left,right=right,kind=kind,legacy=old,hard=hard,
                overlap=overlap,deletion=deletion,proposal=bool(h),quotes=q[max(0,start-1):start]=="«")


def observation(ins,q):
    original=ins.inspect(q,"targeted")
    parsed=original["proposal"]
    _,domain=ins.decode(q)
    chunks=ins.chunks(q)
    candidates=[]
    for span,left,right,start,end in chunks:
        s=span.casefold()
        old=span==original["span"]
        if not old and (len(words(span))>6 or not words(span)):
            continue
        present=parsed and (any(v[1].casefold()==s for v in parsed["hint"].values()) or
                            parsed["context"] and parsed["context"][1].casefold()==s)
        licensed=ins.ledger.senses(s,domain)
        # A temporal use requires its own context even when its noun is familiar.
        if not old and (present and (licensed or ins.lexical(s)) or
                        left not in prior.TEMPORAL and ins.lexical(s)):
            continue
        kind=original["kind"] if old else "context" if left in prior.TEMPORAL else "entity"
        hard=old and original["reason"] in ("explicit alternative","multiple senses","no confirmed sense in domain")
        candidates.append(measure(ins,q,parsed,span,start,left,right,kind,old,hard))
    if original["span"] and not any(c["legacy"] for c in candidates):
        span=original["span"]
        candidates.append(measure(ins,q,parsed,span,q.index(span),"other","other",original["kind"],True,
                                  original["reason"] in ("explicit alternative","multiple senses","no confirmed sense in domain")))
    return dict(q=q,original=original,candidates=candidates)


def training_fragment(ins,q,span):
    start=q.index(span)
    parsed,_=ins.decode(q)
    chunks=ins.chunks(q)
    around=[x for x in chunks if x[3]<=start and x[4]>=start+len(span)]
    if around:
        _,left,right,_,_=around[0]
    else:
        left="other"
        right="other"
    return measure(ins,q,parsed,span,start,left,right,"context" if left in prior.TEMPORAL else "entity",False,False)


def probabilities(weights,x):
    logits=[sum(weights[k].get(f,0) for f in x) for k in CLASSES]
    ex=[math.exp(v-max(logits)) for v in logits]
    return {k:n/sum(ex) for k,n in zip(CLASSES,ex)}


def fit(samples):
    weights={k:Counter() for k in CLASSES}
    rng=Random(43)
    data=list(samples)
    for epoch in range(32):
        rng.shuffle(data)
        rate=0.12/(1+epoch/8)
        for x,y in data:
            p=probabilities(weights,x)
            for k in CLASSES:
                for f in x:
                    weights[k][f]+=rate*((k==y)-p[k]-0.002*weights[k][f])
    return {k:{f:round(v,8) for f,v in w.items()} for k,w in weights.items()}


def decide(obs,arm,weights,cut,manual=None):
    original=obs["original"]
    if arm=="old":
        return dict(**original,reviews=[])
    reviews=[]
    for i,c in enumerate(obs["candidates"]):
        if arm=="simple":
            score=float(c["left"] in prior.TEMPORAL or c["left"] in ("из","от","kind")
                        or c["right"]=="kind" or not c["proposal"] and c["legacy"])
            reason="governor or predicate attachment"
        elif arm=="manual":
            score=float(manual(c))
            reason="annotated materiality"
        else:
            p=probabilities(weights,features(obs["q"],c))
            score=sum(p[k] for k in ESSENTIAL)
            reason=p
        if c["hard"]:
            score=2.0
        reviews.append(dict(index=i,score=score,reason=reason))
    limit=cut if arm=="learned" else 0.5
    positive=[r for r in reviews if r["score"]>=limit]
    if positive:
        best=max(positive,key=lambda r:(r["score"],obs["candidates"][r["index"]]["legacy"],-r["index"]))
        c=obs["candidates"][best["index"]]
        answer=prior.response(original["proposal"],c["span"],c["kind"],"materiality: "+arm)
    else:
        answer=prior.response(original["proposal"])
    return dict(**answer,reviews=reviews)
