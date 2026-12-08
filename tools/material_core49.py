"""Rebuild source slices from the base Git tree and execute only pinned functions in a child."""
import argparse
import ast
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/"docs/maintenance/core_49"
BASE="922465178cddeda7467c761205f2402f0f9a15e1"
# Symbols and standard-library imports are explicitly bounded; no module-level project initialization.
SLICES={
    "_age_seconds":("runtime_service_health_stt",[]),
    "_current_generation_timestamp":("runtime_service_health_stt",[]),
    "_plural_ru":("duration_parser",[]),
    "_convert_hour":("reminder_datetime_parser",[]),
    "split_hotword_prefix":("hotword_utils",["typing","HOTWORD_STRIP_CHARS","norm_text","_norm_hotwords"]),
    "missing_required_slots":("command_decision",["typing","DEFAULT_REQUIRED_SLOTS","_intent"]),
    "_probe_volume":("runtime_service_health_audio_control",["typing","math"]),
    "_extract_volume":("nlu",["re","typing","_norm","_NUM"]),
    "_looks_domain_like":("entity_registry",["re","normalize_entity_text"]),
}

def compact(v):
    return json.dumps(v,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def read(name):
    return json.loads((DIR/(name+".json")).read_text(encoding="utf-8"))

def save(name,v,verify):
    if verify:
        assert compact(read(name))==compact(v),name
    else:
        with (DIR/(name+".json")).open("x",encoding="utf-8",newline="\n") as f:
            json.dump(v,f,ensure_ascii=False,indent=2,allow_nan=False)
            f.write("\n")

def git(*args):
    return subprocess.check_output(["git","--no-replace-objects","-C",str(ROOT),*args],timeout=15)

def symbol(n):
    if isinstance(n,ast.ImportFrom):
        return n.module
    if isinstance(n,ast.Import) and len(n.names)==1:
        return n.names[0].name
    if isinstance(n,ast.FunctionDef):
        return n.name
    if isinstance(n,(ast.AnnAssign,ast.Assign)):
        lhs=n.target if isinstance(n,ast.AnnAssign) else n.targets[0]
        if isinstance(lhs,ast.Name):
            return lhs.id

def extract(fn):
    mod,deps=SLICES[fn]
    path="modules/"+mod+".py"
    blob=git("rev-parse",BASE+":"+path).decode().strip()
    raw=git("cat-file","blob",blob)
    assert hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()==blob
    lines=raw.decode("utf-8-sig").splitlines(keepends=True)
    tree=ast.parse("".join(lines))
    names=["__future__",*deps,fn]
    nodes=[n for n in tree.body if symbol(n) in names]
    assert sorted(names)==sorted(symbol(n) for n in nodes),(fn,names)
    parts=["".join(lines[n.lineno-1:n.end_lineno]).replace("\r\n","\n").rstrip("\n") for n in nodes]
    program="\n\n".join(parts)+"\n"
    canonical=ast.Module(body=nodes,type_ignores=[])
    assert ast.dump(ast.parse(program))==ast.dump(canonical)
    result=dict(path=path,commit=BASE,blob=blob,source_sha256=hashlib.sha256(raw).hexdigest(),
                code_sha256=hashlib.sha256(program.encode()).hexdigest(),code=program,
                spans=[[symbol(n),n.lineno,n.end_lineno] for n in nodes],laboratory_variant=False)
    return result,canonical

def outcome(fn,args):
    try:
        # Arguments come exclusively from the experiment author's frozen case description.
        return json.loads(compact(fn(**copy.deepcopy(args))))
    except RuntimeError as err:
        return {"exception":type(err).__name__}

def execute():
    cases=read("cases")
    src={};compiled={}
    for fn in SLICES:
        spec,original=extract(fn)
        src[fn]=spec
        runs=[]
        for code in (spec["code"],original):
            env={}
            exec(compile(code,spec["path"],"exec",dont_inherit=True),env)
            runs.append(env[fn])
        compiled[fn]=runs
    obs={};gold={};seen=set()
    for k,c in cases.items():
        fn=c["function"]
        def run(args):
            key=(fn,compact(args))
            assert key not in seen,(k,key)
            seen.add(key)
            a,b=[outcome(f,args) for f in compiled[fn]]
            assert compact(a)==compact(b)
            return a
        obs[k]=[{"args":args,"result":run(args)} for args in c["observations"]]
        gold[k]={key:run(args) for key,args in c["tests"].items()}
    assert len(cases)==16
    return dict(sources=src,observations=obs,targets=gold)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("record","verify","child"))
    mode=parser.parse_args().action
    if mode=="child":
        print(compact(execute()))
        return
    worker=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",__file__,"child"],
                          stdout=subprocess.PIPE,check=True,timeout=60)
    for name,value in json.loads(worker.stdout.decode()).items():
        save(name,value,mode=="verify")
    print("Verified pinned bodies, dependencies and all outputs.")

if __name__=="__main__":
    main()
