"""Lab microchecks and three historical diagnostics, kept outside prospective scores."""
import ast
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_relation_inquiry as ev


def historical():
    lab=ev.lab
    groups=ev.real.read(ev.DIR.parent/"core_26/final.json")
    g=next(g for g in groups if any(c["id"]=="C04" for c in g["cases"]))
    original=json.loads(gzip.decompress((ev.DIR.parent/"core_26/trace.json.gz").read_bytes()))["C04"]["discriminate"]
    chain=next(f for f in original["facts"] if f["kind"]=="chain")
    funcs={n.name:n for n in ast.parse(g["source"]).body if isinstance(n,ast.FunctionDef)}
    env={}; rows=[]
    for caller,callee,_ in chain["edges"]:
        fn=funcs[caller]
        assert len(fn.body)==1 and isinstance(fn.body[0],ast.Return)
        call=fn.body[0].value
        assert isinstance(call,ast.Call) and call.func.id==callee and len(call.args)==1 and not call.keywords
        expr=call.args[0]
        value=lab.integer(expr,env)
        assert value is not lab.UNKNOWN
        param=funcs[callee].args.args[0].arg
        rows.append([caller,callee,param,ast.unparse(expr),value])
        env={param:value}
    test=funcs[chain["owner"]].body[0].test
    assert lab.comparison(test,env) is True
    # Unknown variables, dynamic operands, overflow and control-flow kills remain unknown.
    for expr in ("a + 1","operation()","2**256","True + 1","[1] + [2]","4294967295 * 3"):
        assert lab.integer(ast.parse(expr,mode="eval").body,{}) is lab.UNKNOWN
    tree=ast.parse("a=2\nb=a+3\nif b > 3: pass").body
    assert lab.comparison(tree[-1].test,lab.linear_environment(tree,tree[-1],{})) is True
    branch=ast.parse("a=1\nif flag: a=2\nif a > 0: pass").body
    assert lab.comparison(branch[-1].test,lab.linear_environment(branch,branch[-1],{})) is lab.UNKNOWN
    src28=ev.real.read(ev.real.DIR/"final.json")
    rows28={}
    with ev.real.workspace() as (root,src):
        for cid,owner in (("R09","rank_symbols"),("R53","expand_query")):
            c=next(c for c in src28 if c["id"]==cid)
            q=c["public"]["q"]
            hints=({"owner":owner,"object":"symbol_candidates","kind":"value"} if cid=="R09" else
                   {"owner":owner,"kind":"branch","object":"len(text) > 2048 or len(text.encode('utf-8')) > 4096",
                    "structure":["produce","test","effect"]})
            rows28[cid]={}
            for label,h in (("auto",{}),("concrete_historical",hints)):
                out=lab.investigate(root,q,h)
                ev.real.check(out,src)
                rows28[cid][label]=out
        denied=lab.investigate(root,"Прочитай private_override.py")
        assert not denied["claims"]
    return dict(C04=dict(original=original["state"],trace=rows,condition=ast.unparse(test),verdict=True,
                         scope="immutable historical direct calls; conditional on normal evaluation"),
                real=rows28,checks=["bounded_integer","sequential_assignment","control_join_unknown","scope_denied"])


if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify"))
    args=ap.parse_args()
    obj=historical()
    ev.archive("historical_verified.json.gz",obj,args.mode=="record")
    print("C04",obj["C04"]["trace"],obj["C04"]["verdict"],"R09/R53 snapshot verified")
