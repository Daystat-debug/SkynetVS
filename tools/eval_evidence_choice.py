"""Replay the Core 0.34 paired trials. Only the evaluator reads addresses and rubrics."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_semantic_binding as prior
import skynet_evidence_choice as engine

DIR = prior.DIR.parent / "core_34"


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def persist(name, data, record):
    path = DIR / name
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if record:
        with path.open("xb") as f:
            f.write(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw + b"\n")
    else:
        stored = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes().strip()
        if raw != stored:
            raise ValueError(f"replay differs: {name}")


def audit(src, out, elapsed, budget):
    assert elapsed <= 25 and out["steps"] == len(out["actions"]) <= budget
    assert out["state"] in {"answered", "partial", "insufficient"}, out["reason"]
    assert out["evidence_count"] == len(out["evidence"]) <= 96
    refs = {engine.lab.host.checked_item(src, r)["ref_id"] for r in out["evidence"]}
    for claim in out["claims"]:
        assert claim["refs"] and all(engine.lab.host.checked_item(src, r)["ref_id"] in refs for r in claim["refs"])
    for probe in out["probes"]:
        for fact in probe.get("roles", {}).values():
            assert bool(fact["anchors"]) == (fact["status"] != "unknown")
            assert all(a["ref_id"] in refs for a in fact["anchors"])


def score(out, gold, mode):
    g = prior.grade(out, gold)
    targets = [gold["subject"], *gold.get("equivalent", [])]
    g["rank"] = next((i for i, c in enumerate(out["candidates"], 1) if c["subject"] in targets), None)
    probes = [p for p in out["probes"] if p["subject"] in targets]
    g["verified_target"] = bool(probes)
    g["target_roles"] = {}
    if probes:
        last = probes[-1]
        if mode == "roles":
            viable = last["valid"]
            g["target_roles"] = last["obligations"]
        else:
            viable = engine.eligible(last)
            g["target_roles"] = {k: v["status"] for k, v in last["roles"].items()}
    else:
        viable = None
    if mode != "known" and not g["rank"]:
        loss = "nomination"
    elif viable is False and not g["correct"]:
        loss = "obligations"
    elif not g["correct"]:
        loss = "selection"
    elif not g["full"]:
        loss = "answer"
    else:
        loss = "full"
    g["stage"] = loss
    return g


def regressions():
    src = engine.Snapshot()
    prior.save("d04.json", prior.regression(src), False)
    prior.previous.artifact("correction.json", prior.previous.correction(), False)
    case = next(c for c in prior.previous.json.loads((prior.previous.DIR / "panel.json").read_bytes()) if c["id"] == "D04")
    historical = prior.read("d04.json")["revised"]
    for budget in (6, 12):
        out = engine.run(src, case["q"], None, budget, "known", case["subject"])
        assert (out["state"], out["claims"]) == (historical["state"], historical["claims"])


def series(historical, record):
    src = engine.Snapshot() if historical else engine.ExpandedSnapshot()
    base = prior.DIR if historical else DIR
    questions, annotations, rubric = [load(base / name) for name in ("questions.json", "meanings.json", "rubric.json")]
    assert len(questions) == len({c["q"] for c in questions}) == len(rubric) == 16
    assert {c["id"] for c in questions} == set(annotations) == set(rubric)
    old_trace = load(prior.DIR / "trace.json.gz") if historical else {}
    if not historical:
        assert not {c["q"] for c in questions} & {c["q"] for c in prior.read("questions.json")}
        assert len({tuple(g["subject"]) for g in rubric.values()}) == 16
    trace, scores, blind, times = {}, {}, {}, {}
    for i, case in enumerate(questions):
        key, q = case["id"], case["q"]
        meaning = engine.lab.Meaning.from_spans(q, annotations[key])
        gold = rubric[key]
        assert gold["facts"] and all(p in src.raw and 1 <= n <= len(src.raw[p].splitlines())
                                     for pins, pats in gold["facts"] for p, n in pins)
        shared = None
        trace[key], scores[key], blind[key], times[key] = {}, {}, {}, {}
        pairs = [(b, m) for b in (6, 12) for m in engine.MODES]
        offset = i % len(pairs)
        for budget, mode in pairs[offset:] + pairs[:offset]:
            start = perf_counter()
            out = (engine.run(src, q, meaning, budget, mode) if mode != "known" else
                   engine.run(src, q, None, budget, mode, gold["subject"]))
            elapsed = perf_counter() - start
            audit(src, out, elapsed, budget)
            if mode != "known":
                if shared is None:
                    shared = out["candidates"]
                assert len(shared) == 3 and out["candidates"] == shared
            if historical and budget == 6 and mode in {"roles", "known"}:
                previous = old_trace[key][mode]
                assert all(out[k] == previous[k] for k in
                           ("state", "selected", "claims", "actions", "gaps", "evidence", "reason"))
                if mode == "roles":
                    assert out["probes"] == previous["candidates"]
            arm = f"{budget}/{mode}"
            token = hashlib.sha256(f"34/{key}/{arm}".encode()).hexdigest()[:12]
            blind[key][token] = dict(question=q, state=out["state"], claims=out["claims"], gaps=out["gaps"])
            trace[key][arm] = out
            scores[key][arm] = score(out, gold, mode)
            times[key][arm] = round(elapsed * 1000, 3)
    prefix = "historical_" if historical else ""
    for name, data in (("trace.json.gz", trace), ("scores.json", scores), ("answers.json.gz", blind)):
        persist(prefix + name, data, record)
    if record:
        persist(prefix + "latency_ms.json", times, True)
    for arm in pairs:
        tag = f"{arm[0]}/{arm[1]}"
        print(tag, [sum(v[tag][k] for v in scores.values()) for k in
                    ("correct", "full", "partial", "refusal", "false_full", "foreign")])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("verify", "record", "regressions"))
    cli.add_argument("--historical", action="store_true")
    args = cli.parse_args()
    regressions()
    if args.action != "regressions":
        series(args.historical, args.action == "record")
