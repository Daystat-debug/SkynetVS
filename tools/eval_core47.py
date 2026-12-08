"""Blind inference archive, calibration and scoring for Core 0.47."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import core47_fragments as lab
import diagnose_core46 as legacy_metrics

P=lab.prior
DIR=lab.DIR
MODELS=("qwen","nemotron")


def read(path):
    b=path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def save(path,obj,verify=False):
    if verify:
        assert read(path)==json.loads(lab.compact(obj)),path
        return
    if path.exists():
        raise FileExistsError(path)
    b=(lab.compact(obj) if path.suffix==".gz" else json.dumps(obj,ensure_ascii=False,indent=2)).encode()
    path.write_bytes(gzip.compress(b,mtime=0) if path.suffix==".gz" else b+b"\n")


def cases(panel):
    if panel=="control":
        pool=[P.lab.annotated(*line.split("|")) for line in (DIR/"control.txt").read_text(encoding="utf-8").splitlines() if line]
    else:
        pool=P.inputs.rows() if panel=="diagnostic" else P.old.control()
    qs=read(DIR/(panel+"-questions.json"))
    selected={c["id"]:c for c in pool if c["id"] in qs}
    assert {k:c["q"] for k,c in selected.items()}==qs
    return selected


def freeze_outputs(stand,panel):
    qs=read(DIR/(panel+"-questions.json"))
    archive={}
    for folder in sorted((stand/"runs").glob(panel+"-*")):
        arm=folder.name[len(panel)+1:]
        outputs=P.readlines(folder/"outputs.jsonl")
        assert len(outputs)==len(qs) and {r["id"] for r in outputs}==set(qs),folder
        archive[arm]=dict(rows={r["id"]:r for r in outputs},resources=P.readlines(folder/"memory.jsonl"))
    arms=["direct","thinking","fragments","prose"]+(["literal46"] if panel=="control" else [])
    assert set(archive)=={m+"-"+a for m in MODELS for a in arms}
    if panel=="diagnostic":
        inherited=read(P.DIR/"records.json.gz")
        for model in MODELS:
            history=inherited[model+"-primary"]
            archive[model+"-literal46"]=dict(rows={r["id"]:r for r in history["data"] if r["id"] in qs},
                         resources=history["memory"],resource_scope="entire historical primary session")
    return archive


def equal(g,h):
    return g is not None and h is not None and P.old.model.structure_key(g)==P.old.model.structure_key(h) and g["status"]==h["status"]


def source_ledger(cat):
    return sorted({origin for r in cat for _,_,_,origin in r["facts"]})


def language(case,cat,obj):
    """Read Russian roles and selected spans without consulting a concept dictionary."""
    by_id={r["id"]:r for r in cat}
    def at(ident):
        if type(ident) is int and ident in by_id:
            r=by_id[ident]
            return r["start"],r["end"]
    base=obj.get("основа") if isinstance(obj,dict) else None
    clauses=obj.get("условия") if isinstance(obj,dict) else None
    fields={}
    for i,f in enumerate(P.FIELDS):
        sp=at(base[i]) if isinstance(base,list) and len(base)==4 else None
        fields[f]=bool(sp and case["q"][slice(*sp)] in case.get("quotes",{}).get(f,[case["base"][f][1]]))
    got=[]
    bad=0
    if isinstance(clauses,list):
        for row in clauses:
            if not isinstance(row,list) or len(row)!=2 or not at(row[0]):
                bad+=1
                continue
            owner=lab.OWNERS.get(row[1]) if isinstance(row[1],str) else at(row[1])
            got.append((at(row[0]),owner))
    else:
        bad+=1
    want=[]
    refs={}
    for i,node in enumerate(case["nodes"],1):
        sp=node["start"],node["end"]
        refs["e"+str(i)]=sp
        if node["relation"]!="denotes":
            want.append((sp,refs.get(node["owner"],node["owner"])))
    hits=sum((Counter(got)&Counter(want)).values())
    spans=sum((Counter(v[0] for v in got)&Counter(v[0] for v in want)).values())
    return dict(fields=fields,span_hits=spans,owner_hits=hits,expected=len(want),proposed=len(got)+bad,
                exact=all(fields.values()) and not bad and Counter(got)==Counter(want))


def raw_obj(row):
    try:
        return json.loads(row["output"],object_pairs_hook=P.unique_keys)
    except (ValueError,TypeError):
        return None


def compute(panel,raw,verification=None):
    data=cases(panel)
    gen=P.generator()
    out={}
    include_timing=verification is None
    if include_timing:
        import psutil
        process=psutil.Process()
    for ident,c in data.items():
        q=c["q"]
        t=time.perf_counter()
        cat=lab.catalogue(gen,q)
        prep=time.perf_counter()-t
        row=dict(catalogue=cat,source_ids=source_ledger(cat),arms={})
        out[ident]=row
        for arm in ["joint45","rule",*sorted(a for a in raw if not a.endswith("-prose"))]:
            start=time.perf_counter()
            intermediate=None
            origin=[]
            lang=None
            mapped=None
            if arm=="joint45":
                g,reasons=P.text_only(gen,q)
                origin=["core45/joint"]
            elif arm=="rule" or arm.endswith("-fragments"):
                intermediate=lab.choose_rule(q,cat) if arm=="rule" else raw_obj(raw[arm]["rows"][ident])
                g,origin,reasons=lab.formalize(gen,q,cat,intermediate)
                if arm!="rule" and raw[arm]["rows"][ident]["finish"]!="stop":
                    g,reasons=None,["truncated"]
            else:
                reply=raw[arm]["rows"][ident]
                try:
                    if reply["finish"]!="stop":
                        raise ValueError("truncated")
                    g=P.decode(q,reply["output"])
                    reasons=P.gate(gen,q,g)
                except (ValueError,TypeError) as err:
                    g,reasons=None,["invalid: "+str(err)]
                intermediate=raw_obj(reply)
                origin=["core46/direct_decoder"]
            elapsed=time.perf_counter()-start+(prep if arm!="joint45" else 0)
            if arm=="rule" or arm.endswith("-fragments"):
                lang=language(c,cat,intermediate)
            if arm not in ("rule","joint45"):
                elapsed+=raw[arm]["rows"][ident]["end"]-raw[arm]["rows"][ident]["start"]
            # Equality before strict citation and shape checks is a separate diagnostic.
            if arm not in ("rule","joint45") and not arm.endswith("-fragments"):
                observed=intermediate
            else:
                observed=legacy_metrics.original({"graph":g},"baseline") if g else None
            gold=P.lab.gold(c)
            expected,paths=legacy_metrics.components(legacy_metrics.original({"graph":gold},"baseline"))
            actual,seen=legacy_metrics.components(observed)
            id_hits={f:actual.get(f)==expected[f] for f in expected}
            mapped=all(id_hits.values()) and Counter(x[0] for x in paths)==Counter(x[0] for x in seen)
            score=P.assess(c,g,reasons)
            timing={"seconds":elapsed,"host_rss":process.memory_info().rss} if include_timing else verification[ident]["arms"][arm]["cost"]
            row["arms"][arm]=dict(intermediate=intermediate,provenance=origin,language=lang,
                concept_fields=id_hits,canonical_exact=mapped,**score,cost=timing)
        for arm,v in row["arms"].items():
            corroborator="joint45" if arm=="rule" else "rule"
            v["corroborated"]=equal(v["graph"],row["arms"][corroborator]["graph"])
    return out


def accepted(v,policy):
    return not v["reasons"] and (policy=="witness" or v["corroborated"])


def select_policy(items):
    policies={}
    for arm in next(iter(items.values()))["arms"]:
        if arm=="joint45" or arm.endswith("-literal46"):
            policies[arm]="witness"
            continue
        def quality(policy):
            wrong=correct=0
            for k,row in items.items():
                v=row["arms"][arm]
                if accepted(v,policy):
                    if v["exact"] and not k.startswith("N"):
                        correct+=1
                    else:
                        wrong+=1
            return -wrong,correct,policy=="witness"
        policies[arm]=max(("witness","agreement"),key=quality)
    return policies


def summarize(panel,items,raw,policies):
    out={}
    for arm in next(iter(items.values()))["arms"]:
        policy=policies.get(arm,"witness")
        part={}
        for group,negative in (("positive",False),("negative",True)):
            rows={k:r["arms"][arm] for k,r in items.items() if k.startswith("N")==negative}
            def count(test):
                return sum(bool(test(v)) for v in rows.values())
            lang=[v["language"] for v in rows.values() if v["language"] is not None]
            part[group]=dict(n=len(rows),full=count(lambda v:v["exact"]),canonical=count(lambda v:v["canonical_exact"]),
                entities={f:count(lambda v:v["concept_fields"].get(f)) for f in P.FIELDS},
                grounded_base=count(lambda v:all(v["fields"].values())),decoded=count(lambda v:v["graph"] is not None),
                correct=count(lambda v:accepted(v,policy) and v["exact"] and not negative),
                wrong=count(lambda v:accepted(v,policy) and (not v["exact"] or negative)),
                lost_at_gate=count(lambda v:v["exact"] and not negative and not accepted(v,policy)),
                fields_to_canonical_loss=count(lambda v:v["language"] and v["language"]["exact"] and not v["canonical_exact"]),
                canonical_to_graph_loss=count(lambda v:v["canonical_exact"] and not v["exact"]),
                language=dict(n=len(lang),exact=sum(v["exact"] for v in lang),
                    field_hits={f:sum(v["fields"][f] for v in lang) for f in P.FIELDS},
                    **{k:sum(v[k] for v in lang) for k in ("span_hits","owner_hits","expected","proposed")}) if lang else None)
        pairs=sorted({k[:-1] for k in items if k.startswith("C") and k.endswith("a") and k[:-1]+"b" in items})
        part["pairs"]=[k for k in pairs if all(items[k+s]["arms"][arm]["exact"] for s in "ab")]
        part["accepted_pairs"]=[k for k in part["pairs"] if all(accepted(items[k+s]["arms"][arm],policy) for s in "ab")]
        times=sorted(r["arms"][arm]["cost"]["seconds"] for r in items.values())
        part["cost"]=dict(median_s=statistics.median(times),p95_s=times[(95*len(times)+99)//100-1],
                          host_rss_mib=max(r["arms"][arm]["cost"]["host_rss"] for r in items.values())/2**20)
        part["policy"]=policy
        out[arm]=part
    for arm,run in raw.items():
        seen=run["resources"]
        v=out.setdefault(arm,{})
        v["runtime"]=dict(peak_rss_mib=max(r[1] for r in seen)/2**20,device_mib=max(r[2] for r in seen),
            response_median_s=statistics.median(r["end"]-r["start"] for r in run["rows"].values()),
            reasoning_calls=sum(r.get("reasoning_chars",0)>0 for r in run["rows"].values()),
            truncated=sum(r["finish"]=="length" for r in run["rows"].values()))
    return out


def main():
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stand",type=Path)
    cli.add_argument("panel",choices=("diagnostic","calibration","control"))
    cli.add_argument("action",choices=("record","verify"))
    a=cli.parse_args()
    panel=a.panel
    verify=a.action=="verify"
    rawpath=DIR/(panel+"-raw.json.gz")
    raw=read(rawpath) if verify or rawpath.exists() else freeze_outputs(a.stand,panel)
    if not rawpath.exists():
        save(rawpath,raw)
    path=DIR/(panel+"-scores.json.gz")
    out=compute(panel,raw,read(path) if verify else None)
    if panel=="calibration":
        policies=select_policy(out)
        save(DIR/"policies.json",policies,verify)
    policies=read(DIR/"policies.json") if panel!="diagnostic" else {}
    for row in out.values():
        for arm,v in row["arms"].items():
            reasons=list(v["reasons"])
            if policies.get(arm)=="agreement" and not v["corroborated"]:
                reasons.append("no_independent_agreement")
            v["host_decision"]=dict(accepted=not reasons,reasons=reasons)
    save(path,out,verify)
    save(DIR/(panel+"-summary.json"),summarize(panel,out,raw,policies),verify)


if __name__=="__main__":
    main()
