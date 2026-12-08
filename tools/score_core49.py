"""Blinded explanation panel, independent forecast scorer and paired decision."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import secrets
import statistics
import sys
import math

sys.path.insert(0,str(Path(__file__).resolve().parent))
import material_core49 as mat

MODES=("A","R","O")
def unique(pairs):
    d=dict(pairs)
    if len(d)!=len(pairs):
        raise ValueError("duplicate key")
    return d

def parse(row):
    try:
        v=json.loads(row.get("output",""),object_pairs_hook=unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError(x)))
    except (ValueError,TypeError):
        v={}
    if not isinstance(v,dict):
        v={}
    pred=v.get("predictions",{})
    pred=pred if isinstance(pred,dict) else {}
    explanation=v.get("explanation")
    explanation=explanation if isinstance(explanation,str) else ""
    status=v.get("status")
    valid=(row.get("finish")=="stop" and set(v)=={"explanation","predictions","status"}
           and bool(explanation.strip()) and set(pred)==set("xyz") and status in ("complete","partial","insufficient"))
    return explanation,pred,status,valid

def equal(expected,actual):
    if type(expected) in (int,float) and type(actual) in (int,float):
        return expected==actual
    if isinstance(expected,list) and isinstance(actual,list):
        return len(expected)==len(actual) and all(equal(a,b) for a,b in zip(expected,actual))
    return type(expected) is type(actual) and expected==actual

def raw(panel):
    return json.loads(gzip.decompress((mat.DIR/(panel+"-raw.json.gz")).read_bytes()))

def blind(stand,panel):
    private=stand/"review"/(panel+"-key.json")
    cases=mat.read("cases");specs=mat.read("sources");rubrics=mat.read("rubrics")
    by_text={};key={};entries={}
    for m,run in raw(panel).items():
        for row in run["rows"]:
            k=row["id"];text=parse(row)[0]
            token=by_text.get((k,text))
            if token is None:
                token=secrets.token_hex(5)
                assert token not in entries
                by_text[k,text]=token
                entries[token]=dict(episode=k,explanation=text)
            key[f"{m}/{k}/{row['mode']}"]=token
    subset={k:dict(question=c["question"],function=c["function"],code=specs[c["function"]]["code"],
                   rubric=rubrics[k]) for k,c in cases.items() if any(v["episode"]==k for v in entries.values())}
    with private.open("x",encoding="utf-8") as f:json.dump(key,f)
    mat.save(panel+"-blind",dict(episodes=subset,answers=dict(sorted(entries.items()))),False)

def score(panel,verify):
    key=mat.read(panel+"-key")
    blindset=mat.read(panel+"-blind")["answers"]
    ratings=mat.read(panel+"-ratings")
    assert set(ratings)==set(blindset)==set(key.values())
    assert all(type(r["pass"]) is bool and r["reason"].strip() for r in ratings.values())
    truth=mat.read("targets")
    report={}
    for model,run in raw(panel).items():
        details={};summary={};solved={}
        for mode in MODES:
            data={}
            times=[];generated=inputs=0
            counts=Counter()
            for row in run["rows"]:
                if row["mode"]!=mode:continue
                k=row["id"];ex,pred,status,valid=parse(row)
                token=key[f"{model}/{k}/{mode}"]
                assert blindset[token]==dict(episode=k,explanation=ex)
                sem=ratings[token]["pass"]
                hits={i:i in pred and equal(target,pred[i]) for i,target in truth[k].items()}
                content=sem and all(hits.values())
                success=valid and status=="complete" and content
                false_complete=status=="complete" and not content
                tech="technical" in row
                data[k]=dict(blind=token,semantic=sem,forecast=hits,prediction=pred,expected=truth[k],status=status,
                             complete=success,false_complete=false_complete,format_error=not valid and not tech,
                             technical=row.get("technical"),finish=row.get("finish"))
                counts.update(dict(explanations=int(sem),predictions=sum(hits.values()),all_three=int(all(hits.values())),
                                   complete=int(success),false_complete=int(false_complete),format_error=int(not valid and not tech),
                                   technical=int(tech)))
                if "end" in row:times.append(row["end"]-row["start"])
                usage=row.get("usage",{})
                generated+=usage.get("completion_tokens",0);inputs+=usage.get("prompt_tokens",0)
            solved[mode]={k for k,d in data.items() if d["complete"]}
            groups=sorted({k[:-1] for k in data if k.startswith("P")})
            pairs=[p for p in groups if {p+"a",p+"b"}<=solved[mode]]
            details[mode]=data
            summary[mode]=dict(counts,solved=sorted(solved[mode]),pairs=pairs,prompt_tokens=inputs,output_tokens=generated,
                               seconds=round(sum(times),4),median_s=round(statistics.median(times),4) if times else None,
                               p95_s=round(sorted(times)[math.ceil(.95*len(times))-1],4) if times else None)
        for mode in ("R","O"):
            summary[mode]["corrected"]=sorted(solved[mode]-solved["A"])
            summary[mode]["regressed"]=sorted(solved["A"]-solved[mode])
        genuine=sorted(solved["O"]-solved["R"]-solved["A"])
        net=len(solved["O"])-len(solved["R"])
        criterion=(len(solved["O"])>=8 and net>=3 and len(genuine)>=3 and summary["O"]["false_complete"]==0)
        report[model]=dict(summary=summary,detail=details,genuine=genuine,delta=net,
                           R_only=sorted(solved["R"]-solved["O"]),O_only=sorted(solved["O"]-solved["R"]),
                           criterion=criterion if panel=="control" else None,
                           peak_rss_mib=max(r[1] for r in run["resources"])/2**20,
                           peak_device_mib=max(r[2] for r in run["resources"]))
    mat.save(panel+"-scores",report,verify)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand",type=Path)
    cli.add_argument("panel",choices=("debug","control"))
    cli.add_argument("action",choices=("blind","record","verify"))
    args=cli.parse_args()
    if args.action=="blind":
        blind(args.stand,args.panel)
    else:
        score(args.panel,args.action=="verify")
