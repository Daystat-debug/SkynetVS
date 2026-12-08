"""Reproduce the exact requests, frozen knowledge witnesses, and question-only selection surface."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_core47 as exp
from run_core47 import messages
from run_core46_local import HASHES

BASE="ef1be396621631c698309572f9daf60a17d230dc"


def lineage(gen,cat):
    learned=gen.p.ins.ledger.active
    frozen=exp.P.lab.read(exp.P.lab.DIR/"model.json.gz")["bank"]
    index={}
    for r in cat:
        for h,v,scope,key in r["facts"]:
            s=key.split(":",1)[1]
            if key.startswith("ledger:"):
                item=learned[s]
                assert (h,v,scope)==(item["head"],item["value"],item["scope"])
                index[key]={"record":s,"forms":item["forms"],"scope":scope}
            elif key.startswith("lex:"):
                assert h+"/"+v in gen.entries[s]
                index[key]={"frozen_bank_form":s}
            else:
                if s in frozen:
                    index[key]={"core44_bank_form":s}
                else:
                    matches=[ident for ident,item in learned.items() if item["head"]=="context" and
                             any(s==prep+" "+form for prep in exp.P.sm.TEMP for form in item["forms"])
                             and item["value"].replace(" ","_")==v]
                    assert matches,key
                    index[key]={"derived_from_active_records":sorted(matches)}
    return index


def main(action):
    gen=exp.P.generator()
    active=exp.lab.digest(sorted(gen.p.ins.ledger.active.items()))
    report={"origin":BASE,"models":{k:HASHES[k] for k in exp.MODELS},
            "active_records_sha256":active,"active_records":len(gen.p.ins.ledger.active),"panels":{}}
    old=exp.P.old
    controls=list(exp.cases("control").values())
    report["corpus"]=old.audit(controls)
    forms=sorted(set(gen.p.ins.frozen.bank["entries"]) | gen.p.ins.forms,key=lambda s:(-len(s),s))
    vocab=re.compile(r"(?<!\w)(?:"+"|".join(re.escape(s) for s in forms)+r")(?!\w)")
    for label,prior in (("45",old.control()),("46",exp.P.inputs.rows())):
        shared={old.skeleton(c,vocab) for c in controls}&{old.skeleton(c,vocab) for c in prior}
        assert not shared,label
        report["corpus"]["shared_masked_with_"+label]=len(shared)
    index={}
    for panel in ("diagnostic","calibration","control"):
        data=exp.cases(panel)
        raw=exp.read(exp.DIR/(panel+"-raw.json.gz"))
        scores=exp.read(exp.DIR/(panel+"-scores.json.gz"))
        results={}
        for ident,c in data.items():
            cat=exp.lab.catalogue(gen,c["q"])
            assert cat==scores[ident]["catalogue"]
            assert all(c["q"][r["start"]:r["end"]]==r["quote"] for r in cat)
            index.update(lineage(gen,cat))
            for arm,run in raw.items():
                model,variant=arm.split("-",1)
                row=run["rows"][ident]
                if panel=="diagnostic" and variant=="literal46":
                    continue
                req=dict(messages=messages(variant,c["q"],cat),temperature=0,seed=46,
                         max_tokens=512 if variant=="literal46" else 1024,cache_prompt=True,
                         chat_template_kwargs={"enable_thinking":variant=="thinking"})
                if variant!="prose":
                    req["response_format"]={"type":"json_object"}
                assert exp.lab.digest(req)==row["request_sha256"]
                results[arm]=results.get(arm,0)+1
        report["panels"][panel]=results
    manifest=exp.read(exp.P.DIR/"sha256.json")
    for path,spec in manifest["git_blobs"].items():
        b=subprocess.check_output(["git","show",BASE+":"+path])
        assert hashlib.sha256(b).hexdigest()==spec["sha256"]
    assert subprocess.check_output(["git","diff",BASE,"--","docs/maintenance/core_46","tools/*core46*.py"])==b""
    assert exp.lab.digest(sorted(gen.p.ins.ledger.active.items()))==active
    report["lineage"]=index
    exp.save(exp.DIR/"input-audit.json",report,action=="verify")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("record","verify"))
    main(cli.parse_args().action)
