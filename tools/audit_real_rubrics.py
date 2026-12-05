"""Source-coordinate erratum after measurement. Regrade saved answers, never rerun a policy."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as ev


# Checked against the pinned Git bytes, independently of which strategy benefits.
ERRATA={"R28":{"before":{51:50,50:49}},"R35":{"before":{93:95,94:96,95:97,96:98}},
        "R50":{"before":{53:52},"after":{52:51,53:52}}}


def corrected(panel):
    cases=deepcopy(panel)
    for c in cases:
        for phase,changes in ERRATA.get(c["id"],{}).items():
            for r in c[phase]:
                r["support"]=[changes.get(n,n) for n in r["support"]]
                for a in r["atoms"]:
                    a["pins"]=[changes.get(n,n) for n in a["pins"]]
    return cases


def score_archive(src):
    logs=json.loads(gzip.decompress((ev.DIR/"final_trace.json.gz").read_bytes()))
    original=ev.read(ev.DIR/"final_scores.json")
    updated=deepcopy(original)
    changes=[]
    for c in corrected(ev.read(ev.DIR/"final.json")):
        for phase in ERRATA.get(c["id"],{}):
            turn="first" if phase=="before" else "after"
            for arm,l in logs[c["id"]].items():
                if turn not in l:
                    continue
                o=l[turn]
                if arm=="oracle":
                    o=dict(state=o["state"],snapshot=o["snapshot"],steps=len(o["actions"]),reason=o["reason"],
                           gaps=[g["reason"] for g in o["gaps"]],claims=[dict(kind=f["kind"],text=" ".join(f["texts"]),
                           refs=[o["references"][j] for j in f["refs"]],slot=f["slot"]) for f in o["facts"]])
                g=ev.assess(o,c[phase],src)
                prior=original[c["id"]][arm][turn]
                if prior!=g:
                    changes.append(dict(case=c["id"],arm=arm,turn=turn,
                                        fields={k:[prior[k],v] for k,v in g.items() if v!=prior[k]}))
                updated[c["id"]][arm][turn]=g
    return updated,changes


if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify"))
    write=ap.parse_args().mode=="record"
    with ev.workspace() as (_,src):
        grades,changes=score_archive(src)
    ev.archive("coordinate_errata.json",changes,write)
    ev.archive("audited_scores.json",grades,write)
    print(len(changes),"affected individual grades; sealed answers retained")
