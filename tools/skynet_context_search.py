"""Core 0.40 lab. Select among directed relations, using question context and Git syntax."""
import ast
from collections import Counter
from math import log
import re
from time import perf_counter

import skynet_relation_search as base


def words(text):
    return set(re.findall(r"[a-z]+|[0-9]+|[а-яё]+",re.sub(r"([a-z])([A-Z])",r"\1 \2",text).casefold()))


def subject_expr(node):
    if isinstance(node,ast.If):
        return node.test
    if isinstance(node,(ast.Assign,ast.Return)):
        return node.value
    return node


def shape(expr):
    nodes=list(ast.walk(expr))
    tags=set()
    if any(isinstance(n,ast.Eq) for n in nodes):
        tags.add("equality")
    if any(isinstance(n,ast.Gt) for n in nodes):
        tags.add("upper")
    if any(isinstance(n,ast.Lt) for n in nodes):
        tags.add("lower")
    if sum(isinstance(n,(ast.Gt,ast.Lt,ast.GtE,ast.LtE)) for n in nodes)>=2:
        tags.add("range")
    calls={ast.unparse(n.func).split(".")[-1] for n in nodes if isinstance(n,ast.Call)}
    if "isinstance" in calls:
        tags.add("type")
    if "isfinite" in calls:
        tags.add("finite")
    return tags


class Profile:
    def __init__(self,row):
        self.row=row
        self.expr=subject_expr(row.node)
        parents={child:parent for parent in ast.walk(row.fn.node) for child in ast.iter_child_nodes(parent)}
        chain=[]
        child=row.node
        while child in parents:
            chain.append(parents[child])
            child=parents[child]
        self.guards={}
        for node in chain:
            if isinstance(node,(ast.For,ast.While)):
                self.guards.setdefault("loop",node)
            if isinstance(node,ast.If):
                self.guards.setdefault("guard",node.test)
            if isinstance(node,ast.With):
                for item in node.items:
                    if "lock" in words(ast.unparse(item.context_expr)):
                        self.guards.setdefault("lock",item.context_expr)
        self.previous=None
        if chain:
            for _,body in ast.iter_fields(chain[0]):
                if isinstance(body,list) and row.node in body and body.index(row.node)>0:
                    self.previous=body[body.index(row.node)-1]
        self.stage="return" if isinstance(row.node,ast.Return) else "store" if isinstance(row.node,ast.Assign) else "branch"

    def witness(self,label):
        relation,atom=label.split(":")
        if relation=="focus" and atom in words(ast.unparse(self.expr)):
            return self.expr
        if relation=="shape" and atom in shape(self.expr):
            return self.expr
        if relation=="stage" and atom==self.stage:
            return self.row.node
        if relation=="inside":
            return self.guards.get(atom)
        if relation=="outside" and atom in ("lock","loop","guard") and atom not in self.guards:
            return self.row.fn.node
        if relation=="after" and self.previous and atom in words(ast.unparse(self.previous)):
            return self.previous
        return None

    def bag(self):
        # Deliberately unordered for the ablation. Presence across the function cannot
        # distinguish an earlier sibling from a later statement or a containing loop.
        fn=self.row.fn.node
        result=words(ast.unparse(fn))
        for node in ast.walk(fn):
            if isinstance(node,ast.If):
                result.update(shape(node.test))
            elif isinstance(node,(ast.While,ast.For)):
                result.add("loop")
            elif isinstance(node,ast.Return):
                result.add("return")
            elif isinstance(node,ast.Assign):
                result.add("store")
        return result


def search(src,q,form,hint,context,mode):
    if mode not in ("text","bag","checked"):
        raise ValueError(mode)
    ob=base.old.Obligation.from_question(q,form)
    if not hint:
        return dict(abstained="base")
    try:
        query=base.Query.read(q,hint,ob)
    except ValueError:
        return dict(abstained="incompatible base")
    if mode!="text" and not context:
        return dict(abstained="context")
    if context and (not context[1] or context[1] not in q):
        raise ValueError("unanchored context")
    trace=dict(top=[],binding=None)
    def select(rows,trees,planner):
        options=[]
        for r in rows:
            if not base.terms(query.domain) & base.lab.old.owner_terms(r):
                continue
            try:
                binding,expr=base.syntax_relation(r,query,ob)
            except base.old.Gap:
                continue
            if not base.covered(query.target,base.terms(binding["target"])):
                continue
            for distance,path,pins in base.expansions(r,expr,trees):
                if base.covered(query.source,base.terms(" ".join(path))):
                    profile=Profile(r)
                    lines=src.raw[r.fn.path].decode("utf-8-sig").splitlines()
                    # Include Russian comments/docstrings in a local lexical document.
                    local=" ".join(lines[max(r.fn.node.lineno-1,r.node.lineno-5):r.node.end_lineno])
                    doc=base.terms(local+" "+(ast.get_docstring(r.fn.node) or "")+" "+r.fn.node.name)
                    options.append((r,binding,expr,distance,pins,profile,doc))
                    break
        counts=Counter(w for *_,doc in options for w in doc)
        asked=base.terms(q)
        ranked=[]
        for r,binding,expr,distance,pins,profile,doc in options:
            witness=None
            hit=False
            if context:
                hit=context[0].split(":")[1] in profile.bag()
                if mode=="checked":
                    witness=profile.witness(context[0])
                    if witness is None:
                        continue
            lexical=sum(1+log((len(options)+1)/(counts[w]+1)) for w in sorted(asked & doc))
            rank=(distance,-int(hit),-round(lexical,6))
            ranked.append((rank,r,binding,expr,pins,witness))
        ranked.sort(key=lambda t:(t[0],t[1].subject))
        trace["eligible"]=len(options)
        trace["top"]=[dict(subject=r.subject,rank=list(rank)) for rank,r,*_ in ranked[:3]]
        if not ranked or len(ranked)>1 and ranked[0][0]==ranked[1][0]:
            raise base.old.Gap("no_unique_contextual_relation")
        _,r,binding,expr,pins,witness=ranked[0]
        spans=[(expr.lineno,expr.end_lineno),(r.node.lineno,r.node.end_lineno),*pins]
        if witness is not None:
            span=witness.lineno,witness.end_lineno
            spans.append(span)
            trace["context_check"]=dict(label=context[0],quote=context[1],lines=list(span))
        trace["witnesses"]=[planner.research.anchor(r.fn,lo,hi) for lo,hi in dict.fromkeys(spans)]
        trace["binding"]=binding
        return r.subject
    started=perf_counter()
    proof=base.core.run(src,q,None,form,"obligation",6,selector=select)
    view=base.public_view(src,proof["selected"],ob,proof,trace["binding"],query.kind)
    if perf_counter()-started>25:
        raise TimeoutError("series deadline")
    return dict(search=trace,proof=proof,public=view)
