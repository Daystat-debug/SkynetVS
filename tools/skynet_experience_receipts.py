"""Independent admission of a narrow class of synthetic Git witnesses. No grading cards."""
import ast
import json

import skynet_hypothesis_lab as core


class Unsupported(ValueError):
    pass


def require(value):
    if not value:
        raise Unsupported("witness_outside_admission_subset")


def guards(fn, target):
    """Support flat, early-return conditionals; reject control we cannot account for."""
    preceding=[]
    for stmt in fn.body:
        if stmt is target:
            return preceding
        if isinstance(stmt,ast.If):
            require(len(stmt.body)==1 and isinstance(stmt.body[0],ast.Return) and not stmt.orelse)
            if stmt.body[0] is target:
                return [*preceding,(stmt,True)]
            preceding.append((stmt,False))
        else:
            require(isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Call))
    raise Unsupported("statement_unreachable_or_unmodelled")


UNKNOWN=object()


def scalar(node,env):
    if isinstance(node,ast.Name):
        return env.get(node.id,UNKNOWN)
    if isinstance(node,ast.Constant) and type(node.value) in (bool,int,str):
        return node.value
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.Not):
        v=scalar(node.operand,env)
        return UNKNOWN if v is UNKNOWN else not v
    if isinstance(node,ast.Compare) and len(node.ops)==1 and isinstance(node.ops[0],ast.Gt):
        a,b=scalar(node.left,env),scalar(node.comparators[0],env)
        return a>b if type(a) is type(b) is int else UNKNOWN
    return UNKNOWN


class Auditor:
    def __init__(self,src):
        self.src=src
        self.trees={p:ast.parse(src.snapshot.sources[p]) for p in src.pages}

    def verify(self,f,slot,refs):
        path,name,line,col=f["site"]
        require(slot["labels"]==[f["label"]] and name==f["owner"] and slot["origin"]==f["origin"])
        nodes=self.trees[path].body
        def function(owner):
            matches=[n for n in nodes if isinstance(n,ast.FunctionDef) and n.name==owner]
            require(len(matches)==1 and not matches[0].decorator_list)
            return matches[0]
        def anchored(n):
            require(any(refs[k]["path"]==path and refs[k]["start"]<=n.lineno<=refs[k]["end"] for k in f["refs"]))
        leaf=function(name)
        require(f["refs"])
        anchored(leaf)
        ends=[n for n in ast.walk(leaf) if isinstance(n,ast.Return) and isinstance(n.value,ast.Constant)
              and (n.value.value,n.value.lineno,n.value.col_offset)==(f["label"],line,col)]
        require(len(ends)==1)
        end=ends[0]
        anchored(end)
        kind=f["kind"]
        if kind=="site":
            require(not f["edges"])
            return
        path_guards=[]
        env={}
        names=[]
        expressions=[]
        actual_rows=[]
        for caller,callee,at in f["edges"]:
            fn,dest=function(caller),function(callee)
            require(not names or names[-1]==caller)
            names.append(callee)
            sites=[n for n in ast.walk(fn) if isinstance(n,(ast.Expr,ast.Return)) and isinstance(n.value,ast.Call)
                   and n.value.lineno==at and isinstance(n.value.func,ast.Name) and n.value.func.id==callee]
            require(len(sites)==1 and not sites[0].value.keywords)
            site=sites[0]
            anchored(fn); anchored(dest); anchored(site)
            require(not any(isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store) or
                            isinstance(n,(ast.Import,ast.ImportFrom,ast.Global,ast.Nonlocal)) for n in ast.walk(fn)))
            require(callee not in {a.arg for a in ast.walk(fn.args) if isinstance(a,ast.arg)})
            formals=[a.arg for a in dest.args.args]
            require(not(dest.args.vararg or dest.args.kwarg or dest.args.kwonlyargs or dest.args.posonlyargs)
                    and len(formals)==len(site.value.args))
            if kind in ("excluded","compatible","chain"):
                path_guards.extend((g,b,env) for g,b in guards(fn,site))
            expressions.append(dict(zip(formals,site.value.args)))
            actual_rows.append([[k,ast.unparse(v),False] for k,v in expressions[-1].items()])
            env={k:scalar(v,env) for k,v in expressions[-1].items()}
        if names:
            require(names[-1]==name and (f["origin"] is None or f["edges"][0][0]==f["origin"]))
        if kind=="caller":
            require(len(names)==1)
        elif kind=="transfer":
            param=slot["formal"]
            require(names and param==f["detail"])
            for j in reversed(range(len(names))):
                require(param in expressions[j])
                expr=expressions[j][param]
                require(j==0 or isinstance(expr,ast.Name))
                param=expr.id if isinstance(expr,ast.Name) else None
        elif kind=="condition":
            chain=guards(leaf,end)
            require(not names and len(chain)<=1)
            term=True
            if chain:
                g,sign=chain[0]
                anchored(g)
                term=["test",g.lineno,ast.unparse(g.test)]
                if not sign:
                    term=["not",term]
            require(json.loads(json.dumps(f["detail"]))==term)
        else:
            require(names and kind in ("excluded","compatible","chain") and
                    json.loads(json.dumps(f["detail"]))==actual_rows)
            path_guards.extend((g,b,env) for g,b in guards(leaf,end))
            outcomes=[]
            for g,positive,mapping in path_guards:
                anchored(g)
                value=scalar(g.test,mapping)
                outcomes.append(None if value is UNKNOWN else bool(value)==positive)
            derived="excluded" if False in outcomes else "chain" if None in outcomes else "compatible"
            require(derived==kind)

    def admit(self,out):
        if out["state"] in ("failed","cancelled") or out["snapshot"]!=self.src.commit:
            return dict(technical=True,accepted=[],unverified=[],direct=[],support=[],utility=None,
                        reason=out.get("reason") or "snapshot_mismatch")
        core.loop.head_current(self.src)
        refs=out["references"]
        for key,ref in refs.items():
            if key!=core.host.checked_item(self.src,ref)["ref_id"]:
                raise core.host.Rejected("invalid_reference")
        good,bad,direct,support=[],[],set(),set()
        for j,f in enumerate(out["facts"]):
            s=out["slots"][f["slot"]]
            try:
                self.verify(f,s,refs)
            except (Unsupported,KeyError,IndexError,TypeError):
                bad.append(j)
                continue
            good.append(j)
            if s["kind"]==f["kind"]:
                direct.add(f["slot"])
            else:
                support.add(f["slot"])
        core.loop.head_current(self.src)
        return dict(technical=False,accepted=good,unverified=bad,direct=sorted(direct),support=sorted(support-direct),
                    utility=8*len(direct)+2*len(support-direct),reason=out.get("reason"))
