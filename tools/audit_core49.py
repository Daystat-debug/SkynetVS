"""Audit corpus overlap, the model environment and the blind measurement archive."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import material_core49 as mat
import score_core49 as score
import core47_fragments as memory

def familiarity():
    base=mat.DIR.parent
    cases=mat.read("cases");sources=mat.read("sources")
    hist={}
    for path in sorted((base/"core_47").glob("*-questions.json")):
        hist.update({path.stem+"/"+k:q for k,q in json.loads(path.read_bytes()).items()})
    prior=json.loads((base/"core_48/packets.json").read_bytes())
    hist.update({"core48/"+k:v["question"] for k,v in prior.items()})
    tokens=lambda q:set(re.findall(r"\w+",q.casefold()))
    report={}
    for k,c in cases.items():
        words=tokens(c["question"])
        assert not any(words==tokens(q) for q in hist.values())
        similarity,key=max((len(words&tokens(q))/len(words|tokens(q)),h) for h,q in hist.items())
        src=sources[c["function"]]
        _,a,b=next(r for r in src["spans"] if r[0]==c["function"])
        overlaps=[k0 for k0,p in prior.items() if any(path==src["path"] and lo<=b and a<=hi
                                                     for path,lo,hi in p["cards"].values())]
        report[k]=dict(closest_word_set=key,jaccard=round(similarity,4),same_function_lines_core48=overlaps)
    devs={sources[c["function"]]["path"] for k,c in cases.items() if k.startswith("D")}
    checks={sources[c["function"]]["path"] for k,c in cases.items() if k.startswith("P")}
    assert not devs&checks and len(checks)==6
    return dict(reference_questions=len(hist),debug_files=sorted(devs),control_files=sorted(checks),episodes=report)

def runtime(stand):
    from run_core46_local import HASHES
    old=memory.prior.generator().p.ins.ledger.active
    previous=json.loads((mat.DIR.parent/"core_47/input-audit.json").read_bytes())
    state=memory.digest(sorted(old.items()))
    assert state==previous["active_records_sha256"]
    files=json.loads((mat.DIR.parent/"core_46/runtime-files.json").read_bytes())
    for item in files:
        with (stand/"runtime"/item["file"]).open("rb") as f:
            assert hashlib.file_digest(f,"sha256").hexdigest()==item["sha256"]
    models={}
    for m in ("qwen","nemotron"):
        with (stand/"models"/(m+".gguf")).open("rb") as f:
            models[m]=hashlib.file_digest(f,"sha256").hexdigest()
        assert models[m]==HASHES[m]
    return dict(models=models,runtime_files=len(files),active_records=len(old),active_records_sha256=state)

def check_panel(panel):
    report={}
    for m,data in score.raw(panel).items():
        rows=data["rows"]
        valid=sum(score.parse(r)[3] for r in rows)
        report[m]=dict(requests=sum("request" in r for r in rows),expected=len(rows),schema_valid=valid,
                       technical=sum("technical" in r for r in rows),
                       reasoning_content=sum(bool(r.get("reasoning_chars")) for r in rows),
                       template_sha256=hashlib.sha256(data["template"]["chat_template"].encode()).hexdigest(),
                       max_completion=max((r.get("usage",{}).get("completion_tokens",0) for r in rows)),
                       stops=dict(Counter(r.get("finish","technical") for r in rows)))
    return report

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand",type=Path)
    cli.add_argument("what",choices=("novelty","runtime","debug","control"))
    cli.add_argument("action",choices=("record","verify"))
    args=cli.parse_args()
    result=familiarity() if args.what=="novelty" else runtime(args.stand) if args.what=="runtime" else check_panel(args.what)
    mat.save(args.what+"-audit",result,args.action=="verify")
