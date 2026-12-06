"""Bounded search for a directed relation; proof execution is supplied by Core 0.36."""
import ast
from collections import Counter
from dataclasses import dataclass
from math import log
import re
from time import perf_counter

import skynet_dependency_closure as core
from skynet_relation_view import public_view

lab, old = core.lab, core.old
MODES = ("previous", "structural", "directed", "known")
KINDS = {"produce":"compute", "transform":"compute", "origin":"origin", "pass":"use", "conditional":"conditional"}


@dataclass(frozen=True)
class Query:
    kind: str
    domain: str
    source: str
    target: str

    @classmethod
    def read(cls, q, data, ob):
        if set(data) != {"kind","domain","source","target"}:
            raise ValueError("relation fields")
        for value, quote in data.values():
            if not quote or quote not in q or not re.fullmatch(r"[a-z]+(?: [a-z]+)*", value):
                raise ValueError("question span")
        query = cls(*(data[k][0] for k in ("kind","domain","source","target")))
        if KINDS.get(query.kind) != ob.direction or (query.source==query.target=="unknown"):
            raise ValueError("unsupported direction or unbound endpoints")
        return query


def syntax_relation(r, query, ob):
    obj = old.expression_at(r, ob)
    if query.kind == "conditional":
        source, target = r.node.test, obj
        dest = ast.unparse(target)
    elif ob.projection != "value":
        source = obj
        slot = ob.key or str(int(ob.projection[-1])+1)
        dest = ast.unparse(r.node.value.func) + "[" + slot + "]"
    else:
        source = obj
        if query.kind == "transform" and not isinstance(obj, (ast.Call,ast.BinOp,ast.UnaryOp,ast.JoinedStr,ast.IfExp)):
            raise old.Gap("not_transformation")
        dest = ast.unparse(r.node.targets[0]) if isinstance(r.node, ast.Assign) else "return " + r.fn.node.name
    return dict(subject=r.subject, kind=query.kind, projection=ob.projection,
                source=ast.unparse(source), target=dest), source


def terms(text):
    return lab.tokens(text)


def expansions(r, source, trees):
    """Emit only names on one upstream route; never pool alternatives across routes."""
    layers = [(source, (ast.unparse(source),), ())]
    for depth in (0, 1, 2):
        upcoming = []
        for expr, path, pins in layers:
            yield depth, path, pins
            if depth == 2:
                continue
            for n in ast.walk(expr):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                    decl = lab.definition(r.fn, n, trees)
                    if decl is not None and ast.unparse(decl) not in path:
                        upcoming.append((decl.value, (*path, ast.unparse(decl)), (*pins, (decl.lineno, decl.end_lineno))))
        layers = upcoming


def covered(concept, words):
    required = terms(concept)
    return concept=="unknown" or bool(required) and required <= words


def find(rows, trees, q, ob, query, mode, trace):
    flat = " ".join((q, query.kind, query.domain, query.source, query.target, ob.projection))
    if mode == "previous":
        source = "" if query.source=="unknown" else query.source
        entity = source if query.target=="unknown" else query.target
        meaning = lab.Meaning(query.domain, entity, "any", source,
                              "effect" if query.kind=="conditional" else "derive","any")
        ranked = lab.nominees([lab.edge(r, trees) for r in rows], flat, "roles", meaning)
        trace["top"] = [dict(subject=e.row.subject, obligations=o, lexical=round(score,5))
                        for _,score,e,_,o in ranked]
        return ranked[0][2].row.subject

    candidates = []
    for r in rows:
        try:
            binding, source = syntax_relation(r, query, ob)
        except old.Gap:
            continue
        owner = lab.old.owner_terms(r)
        if not (terms(query.domain) & owner):
            continue
        candidates.append((r, binding, source, owner))
    if mode == "structural":
        documents = []
        for r, binding, _, owner in candidates:
            words = (owner | terms(binding["source"]) | terms(binding["target"])
                     | lab.old.local.signature([r.operand,*r.effects,*lab.old.origins(r)]))
            documents.append((r, words))
        freq = Counter(w for _,words in documents for w in words)
        weights = {w: 1+log((len(documents)+1)/(count+1)) for w,count in freq.items()}
        ranked = []
        for r, words in documents:
            score, matches = lab.old.hit(flat, words, weights)
            if matches:
                ranked.append((score, r.subject, matches))
        ranked.sort(key=lambda t:(-t[0],t[1]))
        trace["top"] = [dict(subject=s,score=round(v,5),terms=t) for v,s,t in ranked[:3]]
        if not ranked or len(ranked)>1 and ranked[0][0]-ranked[1][0]<1:
            raise old.Gap("structural_ambiguous")
        return ranked[0][1]

    matches = []
    for r, binding, source, _ in candidates:
        if not covered(query.target, terms(binding["target"])):
            continue
        for distance, path, pins in expansions(r, source, trees):
            if covered(query.source, terms(" ".join(path))):
                matches.append((distance, r.subject, binding, path, pins))
                break
    matches.sort(key=lambda m:(m[0],m[1]))
    trace["top"] = [dict(subject=s,distance=d,binding=e,path=list(p),definitions=[list(x) for x in pins])
                    for d,s,e,p,pins in matches[:3]]
    if not matches or len(matches)>1 and matches[0][0]==matches[1][0]:
        raise old.Gap("no_unique_directed_relation")
    return matches[0][1]


def run(src, question, form, hint, mode, budget, *, address=None):
    if mode not in MODES or (address is not None)!=(mode=="known"):
        raise ValueError("address boundary")
    ob = old.Obligation.from_question(question, form)
    query = Query.read(question,hint,ob)
    start = perf_counter()
    trace = dict(top=[],binding=None)
    def select(rows, trees, planner):
        target = address if mode=="known" else find(rows,trees,question,ob,query,mode,trace)
        row = next((r for r in rows if r.subject==target),None)
        if row is not None:
            try:
                trace["binding"], source = syntax_relation(row,query,ob)
            except old.Gap:
                # The nomination was made, but no matching relation exists in this operation.
                trace["rejected_subject"] = target
                raise old.Gap("incompatible_nomination")
            spans = [(source.lineno, source.end_lineno), (row.node.lineno, row.node.end_lineno)]
            if mode=="directed":
                spans.extend(tuple(pin) for pin in trace["top"][0]["definitions"])
            trace["witnesses"] = [planner.research.anchor(row.fn,lo,hi) for lo,hi in dict.fromkeys(spans)]
        return target
    proof = core.run(src,question,None,form,"obligation",budget,selector=select)
    view = public_view(src,proof["selected"],ob,proof,trace["binding"],query.kind)
    if perf_counter()-start > 25:
        raise TimeoutError("series deadline")
    return dict(search=trace,proof=proof,public=view)
