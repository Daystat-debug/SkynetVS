"""Separate archive/AST diagnostics. Does not modify research decisions or grades."""
import argparse
import ast
from hashlib import sha1, sha256
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as ev
from audit_real_rubrics import corrected


def expression(root,src):
    core=ev.lab.core
    historical=ev.DIR.parent/"core_26"
    public=ev.read(historical/"final.json")[2]["source"]
    archive=json.loads(gzip.decompress((historical/"trace.json.gz").read_bytes()))
    c04=archive["C04"]["discriminate"]
    tree=ast.parse(public)
    caller=next(f for f in tree.body if f.name=="contour_scale")
    arg=caller.body[0].value.args[0]
    assert ast.unparse(arg)=="raw + 1" and core.facts.value(arg,{"raw":3}) is core.facts.UNKNOWN
    assert any(f["kind"]=="chain" for f in c04["facts"])
    # Real expression and local threshold. AST inspection only, no execution or import.
    rank_path=ev.PREFIX+ev.FILES["R"]
    file_path=ev.PREFIX+ev.FILES["F"]
    rank_tree=ast.parse(src.snapshot.sources[rank_path])
    extract_tree=ast.parse(src.snapshot.sources[file_path])
    rank=next(f for f in rank_tree.body if getattr(f,"name",None)=="rank")
    kw=next(k for n in ast.walk(rank) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)
            and n.func.id=="rank_title_only" for k in n.keywords if k.arg=="top_n")
    check=next(n for n in ast.walk(extract_tree) if isinstance(n,ast.If) and n.lineno==44)
    assert core.facts.scalar(kw.value)==10 and ast.unparse(check.test)=="not isinstance(top_n, int) or top_n < 1 or top_n > 50"
    text="Найди исключённый путь из rank до «M126_TOP_N_INVALID»?"
    prior=core.research(text,root,"discriminate")
    opaque=next(n.value for n in ast.walk(rank) if isinstance(n,ast.Assign) and
                any(isinstance(t,ast.Name) and t.id=="selected" for t in n.targets))
    assert core.facts.value(opaque,{}) is core.facts.UNKNOWN
    return dict(historical=dict(id="C04",expression=ast.unparse(arg),caller_literal=3,
                result=c04["state"],derived_value_available=False,
                reasons=sorted({h["reason"] for h in c04["hypotheses"]})),
                real=dict(question=text,literal=core.facts.scalar(kw.value),test=ast.unparse(check.test),
                expected_local_guard=False,argument_line=kw.value.lineno,guard_line=check.lineno,result=prior,
                container_initialization=ast.unparse(opaque),container_value_supported=False))


def independent(src):
    panel=ev.read(ev.DIR/"final.json")
    logs=json.loads(gzip.decompress((ev.DIR/"final_trace.json.gz").read_bytes()))
    refs={}
    def walk(obj):
        if isinstance(obj,dict):
            if {"blob_oid","commit","path","start","end","id"}<=obj.keys():
                assert refs.get(obj["id"],obj)==obj
                refs[obj["id"]]=obj
            else:
                for v in obj.values():
                    walk(v)
        elif isinstance(obj,list):
            for v in obj:
                walk(v)
    walk(logs)
    assert refs
    blobs={}
    for path in sorted(src.pages):
        raw=src.raw[path]
        oid=sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        expected=src.reader._run("ls-tree","-z","--full-tree",src.commit,"--",path).decode().split()[2]
        assert oid==expected
        blobs[path]=oid
    for r in refs.values():
        assert r["commit"]==src.commit and blobs[r["path"]]==r["blob_oid"]
        assert 1<=r["start"]<=r["end"]<=len(src.snapshot.sources[r["path"]].splitlines())
        raw=src.raw[r["path"]]
        assert sha256(raw).hexdigest()==r["source_sha256"]
        assert sha256(b"".join(raw.splitlines(True)[r["start"]-1:r["end"]])).hexdigest()==r["excerpt_sha256"]
    # Confirm literal-location rubric pins independently by looking at concrete AST literals.
    total=0
    for case in corrected(panel):
        for r in case["before"]+case.get("after",[]):
            literals={(n.lineno,n.value) for n in ast.walk(ast.parse(src.snapshot.sources[ev.PREFIX+ev.FILES[r["file"]]]))
                      if isinstance(n,ast.Constant) and isinstance(n.value,str)}
            for atom in r["atoms"]:
                if atom.get("location"):
                    assert all((n,atom["terms"][0]) in literals for n in atom["pins"])
                    total+=1
    return dict(commit=src.commit,blobs=blobs,distinct_anchors=len(refs),literal_rubric_entries=total)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("probe",choices=("expression","anchors"))
    ap.add_argument("mode",choices=("record","verify"))
    args=ap.parse_args()
    with ev.workspace() as (root,src):
        result=expression(root,src) if args.probe=="expression" else independent(src)
    ev.archive(args.probe+".json",result,args.mode=="record")
    print(args.probe,"verified")
