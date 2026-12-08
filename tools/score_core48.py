"""Audit blinded semantic readings and count machine-issued facts independently of proposals."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import core48_context as lab

def load(panel):
    return json.loads(gzip.decompress((lab.DIR/(panel+"-records.json.gz")).read_bytes()))

def blind_id(panel,k,arm):
    return hashlib.sha256(f"reading48:{panel}:{arm}:{k}".encode()).hexdigest()[:9]

def blind_rows(panel,rows):
    for k,item in sorted(rows.items()):
        group=[]
        for arm,p in item["proposals"].items():
            proof=item["proofs"][arm]
            group.append((blind_id(panel,k,arm),arm,p,proof))
        for token,arm,p,proof in sorted(group):
            yield k,token,arm,p,proof

def labels(panel,rows):
    table={}
    for line in (lab.DIR/(panel+"-ratings.txt")).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        k,token,flags,judgment,note=line.split("|",4)
        assert len(flags)==3 and set(flags)<={"0","1"} and (flags=="111" or note)
        assert judgment in ("none","partial","full","foreign")
        assert (k,token) not in table
        table[k,token]=(flags,judgment,note)
    assert set(table)=={(k,t) for k,t,_,_,_ in blind_rows(panel,rows)}
    return table

def score(panel,verify):
    rows=load(panel)
    gold=lab.read("rubrics.json")
    marks=labels(panel,rows)
    summary={}
    details={}
    for k,t,arm,p,proof in blind_rows(panel,rows):
        flags,judgment,note=marks[k,t]
        c=gold[k]
        pos=c["status"]=="supported"
        refs=p.get("refs",[])
        # Automatic windows have different keys. Judge coverage by checked source intervals.
        if panel=="context":
            ev=isinstance(refs,list) and all(isinstance(s,str) for s in refs) and sorted(refs)==sorted(c["need"])
        else:
            assert "auto_evidence" in c or (lab.DIR/"automatic-evidence.json").is_file()
            ev=lab.read("automatic-evidence.json")[k][t]
        semantic=flags=="111"
        full=pos and ev and semantic and p.get("status")=="supported"
        assert (judgment!="none")==bool(proof["accepted"])
        foreign=judgment=="foreign"
        wrong=proof["accepted"] and not full
        detail=dict(bits=flags,evidence=ev,semantic=semantic,correct=full,accepted=proof["accepted"],
                    incorrect_accept=wrong,proof=judgment,status=p.get("status"),reason=note)
        details.setdefault(arm,{})[k]=detail
        a=summary.setdefault(arm,Counter())
        if pos:
            for n,bit in zip(("object","relation","conditions"),flags):
                a[n]+=bit=="1"
            a["semantic"]+=semantic
            a["evidence"]+=ev
            a["correct"]+=full
        else:
            a["negative_status"]+=p.get("status")==c["status"]
            a["negative_supported"]+=p.get("status")=="supported"
            a["negative_"+c["status"]]+=p.get("status")==c["status"]
        a["accepted"]+=proof["accepted"]
        a["incorrect_accept"]+=wrong
        a["foreign_answers"]+=foreign
        a["partial_proof"]+=judgment=="partial"
        a["full_proof"]+=judgment=="full"
        a["foreign_claims"]+=int(note.split("foreign=")[1].split()[0]) if foreign else 0
    best=max(summary[a]["correct"] for a in ("text","structural"))
    gate={}
    for m in ("qwen","nemotron"):
        arm=m+"-"+panel
        v=summary[arm]
        others=[a for a in ("text","structural") if summary[a]["correct"]==best]
        delta=v["correct"]-best
        sem_delta=v["semantic"]-summary[m+"-initial"]["semantic"]
        gate[m]=dict(delta=delta,semantic_gain=sem_delta,best_simple=others,
                     pass_criteria=v["correct"]>=16 and delta>=3 and
                     not (v["incorrect_accept"] or v["foreign_claims"]),
                     context_benefit=v["correct"]>=16 and delta>=3 and sem_delta>0 and
                     not (v["incorrect_accept"] or v["foreign_claims"]))
    raw=json.loads(gzip.decompress((lab.DIR/(panel+"-raw.json.gz")).read_bytes()))
    costs={}
    for arm,run in raw.items():
        times=sorted(r["end"]-r["start"] for r in run["rows"].values())
        costs[arm]=dict(n=len(times),median_s=statistics.median(times),p95_s=times[30],
                         peak_rss_mib=max(r[1] for r in run["resources"])/2**20,
                         peak_device_mib=max(r[2] for r in run["resources"]))
    out=dict(arms=summary,gate=gate,costs=costs,detail=details)
    path=lab.DIR/(panel+"-summary.json")
    if verify:
        assert json.loads(path.read_text(encoding="utf-8"))==out
    else:
        with path.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(out,f,ensure_ascii=False,indent=2)
            f.write("\n")

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel",choices=("context","automatic"))
    cli.add_argument("action",choices=("blind","record","verify"))
    args=cli.parse_args()
    if args.action=="blind":
        for k,t,_,proposal,proof in blind_rows(args.panel,load(args.panel)):
            print(lab.compact(dict(id=k,token=t,proposal=proposal,visible_claims=proof["claims"])))
    else:
        score(args.panel,args.action=="verify")
