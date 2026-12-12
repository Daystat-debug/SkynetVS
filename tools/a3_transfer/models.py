"""Shadow-only semantic proposals. No reply, family, markup, port or session input."""
from collections import Counter
from dataclasses import dataclass
from math import sqrt
from random import Random

from skynet_nlu.arguments import parts
from skynet_nlu.model import fit, score
from skynet_nlu.surface import FORMS, OPEN, CLOSE, SET, STOP, lex


@dataclass(frozen=True)
class Edge:
    frame: tuple
    head: int
    start: int
    end: int

    def distance(self):
        return max(self.start-self.head, self.head-self.end+1, 0)


def candidates(tokens):
    """Typed links, independent of global sentence eligibility. No inferred ID."""
    try:
        args = list(parts(tokens))
    except ValueError:
        return []
    edges = []
    for h, t in enumerate(tokens):
        for skill in FORMS.get(t.word, ((),))[0]:
            app = skill in (OPEN, CLOSE)
            if not app and not any(a.kind=="timer" for a in tokens):
                continue
            matches = [a for a in args if (a.kind=="app")==app] if skill!=STOP else []
            if app and not matches and any(a.kind=="timer" for a in tokens):
                continue
            for arg in matches or [None]:
                value = arg.scalar() if arg else None
                hole = ""
                if app and value is None:
                    hole = "app"
                if skill==SET:
                    hole = "unit" if arg and arg.kind=="number" else "duration" if not arg else ""
                edges.append(Edge(("request", skill, value, None, hole), h,
                                  arg.start if arg else h, arg.end if arg else h+1))
    return sorted(edges, key=lambda e:(e.distance(), e.head, e.start))


def relation(tokens, e):
    """Position features for the learned pointer, no identity/value feature."""
    i, j = sorted((e.head, e.start))
    between = tokens[i+1:j]
    return ["bias", "distance="+str(min(5,e.distance())),
            "order="+str(e.head<e.start),
            "break="+str(any(t.kind=="punct" for t in between)),
            "other_predicate="+str(any(t.word in FORMS for t in between)),
            "left="+(tokens[e.start-1].kind if e.start else "^"),
            "right="+(tokens[e.end].kind if e.end<len(tokens) else "$"),
            "type="+tokens[e.start].kind, "skill="+e.frame[1]]


def sequence(tokens, edge):
    # Mark source positions, regardless of permission. Never use annotated core bounds.
    seq = []
    for i,t in enumerate(tokens):
        if edge and (i==edge.head or edge.start<=i<edge.end or
                     t.kind in ("timer","noun","object_of","prep") and
                     min(abs(i-edge.start),abs(i-edge.head))<=2):
            word = "$"
        elif t.word in FORMS:
            word = "V"
        elif t.kind in ("number","fixed","unit","app","timer"):
            word = "#"+t.kind
        else:
            word = t.word
        if word!="$" or not seq or seq[-1]!="$":
            seq.append(word)
    return ["^",*seq,"~"]


def features(tokens, edge, ordered):
    seq = sequence(tokens, edge)
    out = ["w="+w for w in seq]
    if ordered:
        for n in (2,3):
            out.extend("g="+" ".join(seq[j:j+n]) for j in range(len(seq)-n+1))
        for w in seq:
            if len(w)>4 and not w.startswith("#"):
                out.extend(("stem="+w[:4], "end="+w[-3:]))
    return out


def nearest(bank, xs):
    a = Counter(xs)
    totals = {}
    for y,b in bank:
        # Unnormalized query norm is common to all examples.
        value = sum(n*b.get(x,0) for x,n in a.items())/sqrt(sum(v*v for v in b.values()))
        totals[y] = max(totals.get(y,0), value)
    return {y:round(v,10) for y,v in totals.items()}


def model_votes(w, xs):
    return {y:score(v,xs) for y,v in w.items()}


def rank(tokens, edges, pointer):
    def margin(e):
        v = model_votes(pointer, relation(tokens,e))
        return v["goal"]-v["other"]
    return sorted(edges,key=lambda e:-margin(e))


def train(lessons, catalog, pointer_lessons):
    """Only supervised requests train goal selection. Eight fixed online passes."""
    data, links = [], []
    shuffled = list(zip(lessons,pointer_lessons,strict=True))
    Random(3051).shuffle(shuffled)
    for (text, act_frame), (same, frame) in shuffled:
        if text != same:
            raise ValueError("unmatched pointer intervention")
        tokens = lex(text,catalog)
        edges = candidates(tokens)
        data.append((tokens,edges,act_frame[0]))
        if frame[0]=="request":
            if not any(list(e.frame)==frame for e in edges):
                raise ValueError("unreachable training goal: "+text)
            for e in edges:
                links.append((relation(tokens,e),"goal" if list(e.frame)==frame else "other"))
    pointer = fit(links,8)
    bag, order = [], []
    for tokens,edges,act in data:
        best = next(iter(rank(tokens,edges,pointer)),None)
        bag.append((features(tokens,best,False),act))
        order.append((features(tokens,best,True),act))
    return dict(pointer=pointer, bag=fit(bag,8), order=fit(order,8),
                bank=[(y,dict(Counter(xs))) for xs,y in order])


def proposals(text, catalog, model):
    tokens = lex(text,catalog)
    edges = candidates(tokens)
    ranked = rank(tokens,edges,model["pointer"])
    best = next(iter(ranked), None)
    ordered = features(tokens,best,True)
    bag = features(tokens,best,False)
    readings = {}
    for name,votes in (("local",{"request":1}),
                       ("nearest",nearest(model["bank"],ordered)),
                       ("bag",model_votes(model["bag"],bag)),
                       ("order",model_votes(model["order"],ordered))):
        pool = edges if name=="local" else ranked
        options = list(dict.fromkeys(e.frame for e in pool))
        top = [a for a,v in votes.items() if v==max(votes.values())]
        act = top[0] if len(top)==1 else "unsupported"
        null = ("unsupported","",None,None,"")
        if not options or act!="request":
            f = ("deny",*options[0][1:]) if act=="deny" and options else (
                (act,"",None,None,"") if act!="request" else null)
            options.insert(0,f)
        if len(options)>8:
            options = [null]
        readings[name] = dict(options=list(map(list,options)),votes=votes,
                              ties=len(top),order=[(e.head,e.start,e.end) for e in pool])
    return dict(views=readings, words=sequence(tokens,best))
