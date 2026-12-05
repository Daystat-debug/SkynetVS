"""Reproduce the coverage of the post-run author review of static causal statements."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_real_inquiry as ev

# Author's comparison of the full claim with its source lines and each original question.
REVIEW={
    "R11":"wrong_subject: display of expansion tokens does not trace rank input or the original hash",
    "R22":"wrong_subject: display footer does not establish directory filtering",
    "R23":"grounded: disjunction of all four input checks in expand_query",
    "R25":"conditional: rank line 113 explains the empty input; format_context line 217 is a different subject",
    "R26":"grounded: preceding dictionary check plus aggregate encoding-size condition",
    "R28":"grounded: path checks on the current iteration and prior exits, including earlier iterations",
    "R29":"limited: structural call with unresolved bindings; no execution or feasibility asserted",
    "R50":"grounded: current source check after the path check in the same loop",
    "R53":"incomplete: local guard is correct; how additions produce the checked value is missing",
}


def review(logs):
    groups={}
    for cid,arms in logs.items():
        for arm,sequence in arms.items():
            for phase in ("first","after"):
                if phase not in sequence:
                    continue
                out=sequence[phase]
                claims=[c for c in out.get("claims",[]) if c.get("kind")!="excerpt"]
                if arm=="oracle":
                    claims=[dict(text=" ".join(f["texts"]),refs=[out["references"][k] for k in f["refs"]])
                            for f in out["facts"]]
                for claim in claims:
                    body=claim["text"]
                    markers=("достижения строки","локальные условия","противоречие с условием",
                             "условий перехода","хотя бы одного условия")
                    if not any(s in body for s in markers):
                        continue
                    verdict=REVIEW[cid]
                    if cid=="R25":
                        verdict=("grounded: rank rejects an empty dictionary" if "В rank " in body
                                 else "wrong_subject: displaying partial scan results is unrelated to input validation")
                    key=sha256(body.encode()).hexdigest()
                    entry=groups.setdefault(key,dict(text=body,refs=[r["id"] for r in claim["refs"]],
                                                     review=verdict,appearances=[]))
                    assert entry["review"]==verdict
                    entry["appearances"].append([cid,arm,phase])
    return groups


if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=("record","verify"))
    opts=ap.parse_args()
    logs=json.loads(gzip.decompress((ev.DIR/"final_trace.json.gz").read_bytes()))
    groups=review(logs)
    ev.archive("causal_review.json",groups,opts.mode=="record")
    print(len(groups),"distinct causal texts,",sum(len(g["appearances"]) for g in groups.values()),"appearances")
