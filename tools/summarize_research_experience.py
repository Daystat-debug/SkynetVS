"""Descriptive analysis of sealed observations; never imported by the selector."""
from collections import Counter
import gzip
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from eval_research_experience import ARMS, DIR, build, read


def quality(row):
    g=row["grade"]
    return (not(g["false_full"] or g["foreign"] or g["unsupported"]),len(g["facts"]),g["full"],g["partial"])


def main():
    archive=json.loads(gzip.decompress((DIR/"episodes.json.gz").read_bytes()))
    es=[v["episode"] for v in archive.values()]
    view=read(DIR/"policy.json")
    scores=read(DIR/"scores.json")
    latency=read(DIR/"latency.json")
    trace=json.loads(gzip.decompress((DIR/"trace.json.gz").read_bytes()))
    result={"acquisition":{"episodes":len(es),"terminal_states":Counter(v["result"]["state"] for v in archive.values()),
            "receipts":sum(len(e["audit"]["accepted"]) for e in es),
            "unverified":sum(len(e["audit"]["unverified"]) for e in es),
            "technical":sum(e["audit"]["technical"] for e in es),"exact_keys":len(view["exact"]),
            "rules":len(view["rules"]),"paired_deltas":[p["delta"] for p in view["pairs"]]},
            "arms":{},"disagreements":{}}
    for cap in (4,6):
        ids=[t for t in scores if t.endswith("/"+str(cap))]
        result["disagreements"][cap]=[
            dict(task=t,seq=quality(scores[t]["sequential"]),disc=quality(scores[t]["discriminate"]),
                 memory=scores[t]["pooled"]["chosen"],selection=trace[t]["pooled"]["selection"]["selection"])
            for t in ids if quality(scores[t]["sequential"])!=quality(scores[t]["discriminate"])]
        result["arms"][cap]={}
        for arm in ARMS:
            results=[scores[t][arm]["grade"] for t in ids]
            counters={k:sum(len(g[k]) if isinstance(g[k],list) else g[k] for g in results) for k in (
                    "full","partial","facts","false_full","foreign","unsupported","off_goal","refuted",
                    "verified_refutations","steps","empty_lookups","steps_on_satisfied")}
            origins=Counter(scores[t][arm]["origin"] or "common_sequence" for t in ids)
            by_program={p:sum(scores[t][arm]["grade"]["full"] for t in ids if t.startswith(p))
                        for p in sorted({t[0] for t in ids})}
            better=sum(quality(scores[t][arm])==max(quality(scores[t][a]) for a in ARMS[:2])
                       for t in ids if quality(scores[t]["sequential"])!=quality(scores[t]["discriminate"]))
            counters.update(decisive_winners=better,origins=origins,full_by_program=by_program,
                            median_ms=median(latency[t][arm] for t in ids))
            result["arms"][cap][arm]=counters
    write=sys.argv[1:]==["record"]
    build.archive("findings.json",result,write)
    print("checked descriptive summary of",len(scores),"paired settings")


if __name__=="__main__":
    main()
