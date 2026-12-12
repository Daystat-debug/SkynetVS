"""Two deterministic sparse averaged perceptrons. Integer totals, no inference library."""
from collections import Counter


def head_features(atoms,i):
    a = atoms[i]
    word = "^"+a.word+"$"
    domain = "clock" if any(t.kind in ("timer","unit","fixed") for t in atoms) else "other"
    return [a.kind,"w="+word,"domain="+domain,domain+word,
            "left="+(atoms[i-1].kind if i else "^"),
            "right="+(atoms[i+1].kind if i+1<len(atoms) else "$"),
            *("c="+word[j:j+n] for n in (2,3,4) for j in range(len(word)-n+1))]


def relation(atoms,h,arg):
    left = [a.kind for a in atoms[:arg.start] if a.kind not in ("prep","noun","punct","courtesy")]
    return [arg.kind,"before="+str(arg.start<h),"distance="+str(min(abs(arg.start-h),5)),
            "last="+("/".join(left[-1:])), "pair="+"/".join(left[-2:]),
            "after_contrast="+str("contrast" in left)]


def score(weights,features):
    return sum(weights.get(k,0) for k in features)


def fit(rows,passes):
    labels = sorted({y for x,y in rows})
    weights = {y:Counter() for y in labels}
    totals = {y:Counter() for y in labels}
    steps = len(rows)*passes
    for features,y in rows*passes:
        guess = max(labels,key=lambda k:score(weights[k],features))
        if guess!=y:
            for k,sign in ((guess,-1),(y,1)):
                for f in features:
                    weights[k][f] += sign
                    totals[k][f] += steps*sign
        steps -= 1
    return {y:dict(v) for y,v in totals.items()}


def learned(atoms,weights):
    for i in range(len(atoms)):
        features = head_features(atoms,i)
        votes = {k:score(w,features) for k,w in weights.items()}
        for k in sorted(votes):
            if k!="NONE" and votes[k]>votes["NONE"]:
                yield i,k,votes[k]-votes["NONE"]


def edge(model,atoms,h,s):
    features = relation(atoms,h,s)
    return score(model.get("goal",{}),features)-score(model.get("avoid",{}),features)
