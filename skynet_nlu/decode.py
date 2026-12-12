"""Generate, rank, abstain. No reference answer, interpreter, executor or reply input."""
from dataclasses import dataclass

from .arguments import Proof, alternatives, parts
from .surface import FORMS, OPEN, CLOSE, SET, STOP, Frame, boundary, lex, fixed
from .model import learned, edge
from .policy import verify, Decision


def rules(atoms):
    heads = [(i,k,1) for i,a in enumerate(atoms) for k in FORMS.get(a.word,((),))[0]]
    if not heads and atoms[0].kind=="timer":
        return [(0,SET,1)]
    return heads


def negated(atoms,i):
    while i and atoms[i-1].kind in ("prep","noun","punct","courtesy"):
        i -= 1
    return i>0 and atoms[i-1].kind=="neg"


def rank(p,atoms,prior,weights):
    f = p.frame
    denied = negated(atoms,p.head) or any(t.word in ("надо","нужно") for t in atoms)
    value = prior if weights is not None else 1
    if p.avoid:
        if weights is not None:
            value += edge(weights,atoms,p.head,p.goal)-edge(weights,atoms,p.head,p.avoid)
        else:
            value += int(negated(atoms,p.avoid.start))-int(negated(atoms,p.goal.start))
    return value if (f.act=="deny")==denied else -10**12


@dataclass(frozen=True)
class Result:
    options: tuple
    scores: tuple
    decision: Decision
    bucket: str = ""


def analyze(x,method="rules",model=None,label=None):
    def single(f,reason):
        p = Proof(f)
        d = verify(x,p) if reason=="fixed" else Decision(reason)
        return Result((p,),(0,),d)

    try:
        atoms = lex(x.text,x.catalog)
        stop = boundary(x,atoms)
        if stop:
            return single(Frame(stop),stop)
        aux = fixed([a.word for a in atoms])
        if aux:
            return single(aux,"fixed")
        args = list(parts(atoms))
    except ValueError:
        return single(Frame("unsupported"),"input")
    heads = {}
    if method in ("rules","union","rerank","classifier"):
        for i,k,v in rules(atoms):
            if method!="classifier" or label==k:
                heads[i,k] = v
    if method in ("learned","union","rerank","uncalibrated"):
        for i,k,v in learned(atoms,model["heads"]):
            heads[i,k] = v
    if len({i for i,k in heads})>1 and any(a.kind=="join" for a in atoms):
        return single(Frame("compound"),"compound")
    options = {}
    weights = model["edges"] if method in ("learned","rerank","uncalibrated") else None
    for (h,k),prior in heads.items():
        for p in alternatives(atoms,h,k,args):
            if p.avoid and p.frame.target is not None and p.frame.target==p.frame.exclude:
                return single(Frame("conflict",k,p.frame.target,p.frame.exclude),"identity")
            options[p] = rank(p,atoms,prior,weights)
    if len(options)>7:
        return single(Frame("unsupported"),"budget")
    if not options:
        return single(Frame("unsupported"),"absent")
    # Retain a null reading even for a uniquely ranked affirmative.
    unknown = any(a.kind=="word" and a.word not in FORMS and
                  a.word not in {"надо","нужно"} and all(i!=j for j,k in heads)
                  for i,a in enumerate(atoms))
    options[Proof(Frame("unsupported"))] = 10**13 if unknown else -10**13
    ordered = tuple(sorted(options,key=options.get,reverse=True))
    scores = tuple(options[p] for p in ordered)
    p = ordered[0]
    f = p.frame
    domain = "clock" if f.skill in (SET,STOP) else "app"
    bucket = domain+("/question" if f.hole else "/contrast" if p.avoid else "/single")
    d = Decision("tie") if scores[0]==scores[1] else verify(x,p)
    if method in ("learned","rerank") and (d.effect or d.question):
        if model["confidence"].get(bucket,0)<model["threshold"]:
            d = Decision("uncalibrated")
    return Result(ordered,scores,d,bucket)
