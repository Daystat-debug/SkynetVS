"""Sealed Core 0.32 replay. Only the diagnostic arm receives the target coordinate."""
import argparse
import ast
import gzip
import hashlib
import json
from pathlib import Path
import re
from statistics import median
import sys
from time import perf_counter
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skynet_subject_inquiry as lab
from skynet_subject_snapshot import Snapshot, ROOT, BLOBS

DIR = ROOT / "docs/maintenance/core_32"


def artifact(name, data, record):
    path = DIR / name
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if record:
        with path.open("xb") as f:
            f.write(gzip.compress(raw, mtime=0) if name.endswith(".gz") else raw + b"\n")
    else:
        saved = gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes().strip()
        if raw != saved:
            raise ValueError(f"replay differs: {name}")


FIXTURES = {
    "nested_prefix": ("def f(a,b):\n if a:\n  while b: tick()\n if b: return 5", 4),
    "nested_survival": ("def f(xs,a,b):\n for x in xs:\n  if a:\n   while b: tick()\n  if x: return 0\n if a: return 1", 6),
    "plain_conditional": ("def f(a,b):\n if a: tick()\n if b: return 7", 3),
    "other_scope": ("def f(a,b):\n def g():\n  while a: tick()\n if b: return 7", 4),
}


def correction():
    result = {}
    for case, (code, line) in FIXTURES.items():
        result[case] = {}
        for cls in (lab.ctrl.Planner, lab.CheckedPlanner):
            fn, node = lab.ctrl.locate(ast.parse(code), line, "fixture.py")
            planner = cls(Mock(), "path")
            planner.step = lambda *a: None
            planner.research.anchor = lambda f, a, b: dict(ref_id=str((a, b)), lines=[a,b])
            planner.segment(fn, node)
            result[case][cls.__name__] = dict(gaps=planner.gaps, claims=[r["key"] for r in planner.rows])
        assert bool(result[case]["CheckedPlanner"]["gaps"]) == case.startswith("nested")
        assert not result[case]["Planner"]["gaps"]
    return result


def pins_in_claim(claim, path, pins):
    return all(any(ref["path"] == path and ref["start"] <= line <= ref["end"]
                   for ref in claim["refs"]) for line in pins)


def score(out, case):
    claimset = out["claims"]
    path = case["subject"][0] if case["subject"] else ""
    target = out["selected"]
    subjects = [case["subject"], *case.get("equivalent", [])] if case["subject"] else []
    correct = target in subjects
    hits = []
    for pins, patterns in case["facts"]:
        hits.append(any(pins_in_claim(c, path, pins) and all(re.search(p, c["text"], re.I) for p in patterns)
                        for c in claimset))
    foreign = bool(claimset and not correct)
    content = bool(hits and all(hits) and not foreign and case["group"] == "main")
    full = content and out["state"] == "answered"
    frame = out.get("frame", {}).get("direction")
    reason = out.get("reason")
    gaps = out.get("gaps", [])
    published = len({r["id"] for c in claimset for r in c["refs"]})
    if full:
        stage = "complete"
    elif frame and frame not in case["frames"]:
        stage = "interpretation"
    elif not correct:
        stage = "selection"
    elif not all(hits) or gaps:
        stage = "relations"
    else:
        stage = "answer"
    return dict(correct=correct, selected=target is not None, frame=frame, hits=hits,
                full=full, content=content, partial=any(hits) and not full and not foreign,
                refusal=not claimset, false_full=out["state"] == "answered" and not full,
                foreign=foreign, stage=stage, reason=reason, gaps=gaps, steps=out["steps"],
                evidence=out.get("evidence_count", published), published=published,
                control_ok=case["group"] != "main" and not foreign and out["state"] != "answered"
                and bool(set([reason, *gaps]) & set(case.get("limits", []))))


def check(src, out, elapsed):
    refs = [r for c in out["claims"] for r in c["refs"]]
    for ref in [*refs, *out.get("evidence", [])]:
        lab.host.checked_item(src, ref)
    count = out.get("evidence_count", len({r["id"] for r in refs}))
    assert count <= 96 and out["steps"] <= 6 and elapsed <= 25
    assert out["state"] in {"answered", "partial", "insufficient"}, out


def series(record):
    cases = json.loads((DIR / "panel.json").read_bytes())
    main = [c for c in cases if c["group"] == "main"]
    assert len(main) == 16 and len({c["id"] for c in cases}) == len(cases)
    assert len({c["q"] for c in cases}) == len(cases)
    src = Snapshot()
    scores, trace, blind, times = {}, {}, {}, {}
    for i, c in enumerate(cases):
        key = c["id"]
        scores[key], trace[key], blind[key], times[key] = {}, {}, {}, {}
        order = lab.MODES[i % len(lab.MODES):] + lab.MODES[:i % len(lab.MODES)]
        for mode in order:
            start = perf_counter()
            out = (lab.investigate(src, c["q"], mode, c["subject"]) if mode == "known"
                   else lab.investigate(src, c["q"], mode))
            elapsed = perf_counter() - start
            times[key][mode] = round(elapsed * 1000, 3)
            check(src, out, elapsed)
            trace[key][mode] = out
            scores[key][mode] = score(out, c)
            code = hashlib.sha256(f"32/{key}/{mode}".encode()).hexdigest()[:10]
            blind[key][code] = dict(state=out["state"], question=c["q"], reason=out.get("reason"),
                gaps=out.get("gaps", []), claims=[dict(text=r["text"], urls=[p["url"] for p in r["refs"]])
                                                  for r in out["claims"]])
    for name, body in (("trace.json.gz", trace), ("answers.json", blind), ("scores.json", scores)):
        artifact(name, body, record)
    if record:
        artifact("latency_ms.json", times, True)
    for mode in lab.MODES:
        rows = [scores[c["id"]][mode] for c in main]
        print(mode, {k:sum(r[k] for r in rows) for k in ("correct","full","partial","refusal","false_full","foreign")},
              "median ms", median(times[c["id"]][mode] for c in main))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("record", "verify", "correction", "ask"))
    cli.add_argument("question", nargs="?")
    args = cli.parse_args()
    if args.action == "correction":
        print(json.dumps(correction(), indent=2))
    elif args.action == "ask":
        if not args.question:
            cli.error("ask needs a question")
        print(json.dumps(lab.investigate(Snapshot(), args.question, "relations"), ensure_ascii=False, indent=2))
    else:
        series(args.action == "record")
