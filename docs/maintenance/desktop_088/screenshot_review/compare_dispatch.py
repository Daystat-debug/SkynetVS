"""Check dispatch equivalence of the existing corpus and expected changes for the new cases."""
import json
from pathlib import Path
import sys

before,after,output=map(Path,sys.argv[1:])
old,new=[json.loads(path.read_bytes()) for path in (before,after)]
keys=("text","intent","reason","dispatch","mode")
def signature(row):
    return {key:row[key] for key in keys}
assert [signature(r) for r in old["regression"]]==[signature(r) for r in new["regression"]]
assert all(r["dispatch"]==["SCREENSHOT"] and r["reason"]=="executed" and not r["mode"] for r in new["screenshot"])
for r in new["refuse"]+new["review"][:-1]:
    assert not r["dispatch"] and not r["mode"] and r["reason"]=="not_accepted",r
assert new["review"][-1]["dispatch"]==["SCREENSHOT"]
report={"existing_phrases":len(new["regression"]),"existing_dispatched":sum(bool(r["dispatch"]) for r in new["regression"]),
        "changed_existing_results":0}
for group in ("screenshot","refuse","review"):
    report[group]=[]
    for b,a in zip(old[group],new[group],strict=True):
        assert a["text"]==b["text"]
        report[group].append(dict(**signature(a),before_dispatch=b["dispatch"],before_reason=b["reason"]))
output.write_text(json.dumps(report,indent=2,ensure_ascii=False),"utf8")
