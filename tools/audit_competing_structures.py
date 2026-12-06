"""Recount archived pools using the independent 0.44 path expansion."""
import argparse
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_linked_obligations as paths
import eval_competing_structures as exp


def recount(rows, archive):
    counts = Counter()
    errors = {}
    assert {c["id"] for c in rows} == set(archive)
    for c in rows:
        rec = archive[c["id"]]
        assert c["q"] == rec["q"]
        target = exp.lab.gold(c)
        r = rec["modes"]["text"]
        pool = r["pool"]
        assert 1 <= r["size"] == len(pool) <= 64
        counts["graphs_checked"] += len(pool)
        for h in pool:
            g = h["graph"]
            assert all(quote in c["q"] for _,quote in g["base"].values())
        differences = [paths.explain(h["graph"],target,c) for h in pool]
        exact = [i for i,d in enumerate(differences) if not d["missing"] and not d["extra"]
                 and not d["missing_base"] and d["status"] == target["status"]]
        assert exact == r["exact_indices"]
        for arm, choice in r["arms"].items():
            top = sorted(range(len(pool)), key=lambda i:(-pool[i][arm],i))[:5]
            assert top == choice["top"]
            assert choice["in_five"] == bool(set(top) & set(exact))
            assert choice["exact"] == (top[0] in exact)
            assert choice["accepted"] == (choice["reasons"] == [])
            assert choice["wrong"] == (choice["accepted"] and (top[0] not in exact or target["status"] == "partial"))
            g = pool[top[0]]["graph"]
            if arm == "joint":
                if choice["wrong"]:
                    errors[c["id"]] = differences[top[0]]
                source = rec["original"]
                counts["identical_raw_base"] += bool(source and source["hint"] == g["base"])
                observed = {(u["start"],u["end"]) for u in g["unresolved"]}
                expected = {(u["start"],u["end"]) for u in target["unresolved"]}
                counts["expected_open_spans"] += len(expected)
                counts["open_span_matches"] += len(observed & expected)
    return dict(counts=counts, wrong_joint=errors)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("verify","record"))
    cli.add_argument("folder", type=Path, nargs="?", default=exp.DIR)
    args = cli.parse_args()
    control = exp.lab.read(args.folder/"proposals.json.gz")
    report = {name:recount([c for c in exp.control() if c["id"] in subset], subset)
              for name,subset in exp.groups(control).items()}
    report["historical"] = recount(exp.lab.history(), exp.lab.read(args.folder/"history.json.gz"))
    exp.lab.save(args.folder,"audit.json",report,args.action=="record")
