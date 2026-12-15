"""Only read named, public historical fixtures. No checkout or execution of old code."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stream import encode, save


def get(ref):
    raw = subprocess.check_output(["git", "show", ref])
    return json.loads(gzip.decompress(raw)), sha256(raw).hexdigest()


def core(n):
    source = f"bbd952d9ad15e7c6a5d47d9151f13591260549bc:docs/maintenance/core_55/open/run-{n}.json.gz"
    data, pin = get(source)
    policies = ("first", "fixed", "schedule", "target")
    costs = {k: [] for k in policies}
    examples = {k: [] for k in policies}
    for call in data["processes"]:
        if call["exit"] or call["stderr"]:
            raise ValueError("open process error")
        arm = call["profile"]
        if arm in costs and call["op"] == "reply":
            state = json.loads(call["stdout"]).get("state", {})
            # Later target episodes are lifecycle controls.
            if state.get("status") == "confirmed" and state["episode"] <= 4:
                costs[arm].append(state["cost"])
                evidence = [state[k] for k in ("explanation", "positive", "negative")]
                examples[arm].append(sha256(encode(evidence)).hexdigest())
    if any(v != data["scores"][k]["costs"] for k, v in costs.items()):
        raise ValueError("recorded costs")
    return dict(ref=source, sha256=pin, calls=len(data["processes"]), costs=costs, witnesses=examples,
                common=len({tuple(v) for v in examples.values()}) == 1)


def coverage():
    source = "54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61:docs/maintenance/a3_transfer/coverage/first/coverage.json.gz"
    data, pin = get(source)
    results = {}
    for row in data["data"]["new"]:
        for arm in row["yes"]["outputs"]:
            a, b = [row[k]["outputs"][arm] for k in ("yes", "no")]
            group = results.setdefault(row["section"], {})
            counts = group.setdefault(arm, dict(pairs=0, risk=0, refusals=0, n=0))
            counts["n"] += 1
            counts["pairs"] += int(a == 1 and b == 0 and row["yes"]["goal"] == row["expected"])
            counts["risk"] += int(b == 1)
            counts["refusals"] += (a is None) + (b is None)
    return dict(ref=source, sha256=pin, counts=results)


if __name__ == "__main__":
    import support
    a, b = core(1), core(2)
    if a["witnesses"] != b["witnesses"] or a["costs"] != b["costs"]:
        raise ValueError("different open history")
    pairs, cl3 = coverage(), support.run()
    save(dict(summary=dict(core=[a["calls"], b["calls"], a["common"], a["costs"]],
                           coverage=pairs["counts"], cl3=cl3.get("summary")),
              core=[a, b], coverage=pairs, cl3=cl3))
