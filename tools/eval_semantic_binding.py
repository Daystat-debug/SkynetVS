"""Paired author evaluation. Hints, addresses and reference facts have separate entry points."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_subject_inquiry as previous
import skynet_semantic_binding as lab
from skynet_subject_snapshot import Snapshot

DIR = previous.DIR.parent / "core_33"


def read(name):
    return json.loads((DIR / name).read_bytes())


def save(name, value, record):
    path = DIR / name
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if record:
        with path.open("xb") as f:
            f.write(gzip.compress(raw, mtime=0) if name.endswith(".gz") else raw+b"\n")
    else:
        stored = gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes().strip()
        if raw != stored:
            raise ValueError(f"replay differs: {name}")


def grade(out, gold):
    targets = [gold["subject"], *gold.get("equivalent", [])]
    correct = out["selected"] in targets
    checked = [x["subject"] for x in out["candidates"]]
    hits = []
    for pinlist, patterns in gold["facts"]:
        hits.append(any(all(any(r["path"] == path and r["start"] <= line <= r["end"]
                                for r in c["refs"]) for path,line in pinlist)
                        and all(re.search(pat, c["text"], re.I) for pat in patterns)
                        for c in out["claims"]))
    foreign = bool(out["claims"] and not correct)
    content = all(hits) and bool(hits) and not foreign
    full = out["state"] == "answered" and content
    return dict(in_checked=any(x in targets for x in checked), candidates=len(checked),
                selected=out["selected"] is not None, correct=correct, hits=hits,
                content=content, full=full, partial=any(hits) and not full and not foreign,
                refusal=not out["claims"], false_full=out["state"] == "answered" and not full,
                foreign=foreign, steps=out["steps"], evidence=out["evidence_count"])


def regression(src):
    earlier = json.loads((previous.DIR / "panel.json").read_bytes())
    case = next(c for c in earlier if c["id"] == "D04")
    prior = lab.old.investigate(src, case["q"], "known", case["subject"])
    improved = lab.investigate(src, case["q"], "known", address=case["subject"])
    oldscore = previous.score(prior, case)
    assert oldscore["false_full"]
    proofs = []
    path = case["subject"][0]
    for name, line in (("left",31),("right",32)):
        proofs.append(any(previous.pins_in_claim(c, path, [5,line]) and
                          previous.pins_in_claim(c, "modules/hotword_utils.py", [9,10]) and
                          f"text = {name}" in c["text"] and ".lower().split()" in c["text"]
                          for c in improved["claims"]))
    assert all(proofs) and improved["state"] == "answered"
    assert any("not right_n" in c["text"] and "возвращает left_n" in c["text"] and
               previous.pins_in_claim(c, path, [37,38]) for c in improved["claims"])
    return dict(historical=prior, historical_grade=oldscore, revised=improved,
                verified_normalization=dict(zip(("left","right"),proofs)))


def series(record):
    questions, annotations, rubric = read("questions.json"), read("meanings.json"), read("rubric.json")
    assert len(questions) == 16 and len({c["q"] for c in questions}) == 16
    assert {c["id"] for c in questions} == set(annotations) == set(rubric)
    src = Snapshot()
    scores, trace, blind, times = {}, {}, {}, {}
    for i, case in enumerate(questions):
        k, q = case["id"], case["q"]
        meaning = lab.Meaning.from_spans(q, annotations[k])
        gold = rubric[k]
        assert gold["facts"] and all(1 <= n <= len(src.raw[p].splitlines())
                                      for pins,_ in gold["facts"] for p,n in pins)
        scores[k], trace[k], blind[k], times[k] = {}, {}, {}, {}
        offset = i % len(lab.MODES)
        for mode in lab.MODES[offset:] + lab.MODES[:offset]:
            kwargs = {}
            if mode in {"roles","flat"}:
                kwargs["meaning"] = meaning
            if mode == "known":
                kwargs["address"] = gold["subject"]
            start = perf_counter()
            out = lab.investigate(src, q, mode, **kwargs)
            elapsed = perf_counter()-start
            previous.check(src, out, elapsed)
            assert len(out["candidates"]) <= 3
            times[k][mode] = round(1000*elapsed, 3)
            key = hashlib.sha256(f"33/{k}/{mode}".encode()).hexdigest()[:12]
            blind[k][key] = dict(q=q, state=out["state"], gaps=out.get("gaps", []),
                                claims=[dict(text=c["text"], urls=[r["url"] for r in c["refs"]])
                                        for c in out["claims"]])
            scores[k][mode] = grade(out, gold)
            trace[k][mode] = out
    for name, data in (("answers.json", blind), ("trace.json.gz", trace), ("scores.json", scores)):
        save(name, data, record)
    if record:
        save("latency_ms.json", times, True)
    for mode in lab.MODES:
        rows = [v[mode] for v in scores.values()]
        print(mode, {k:sum(r[k] for r in rows) for k in
                    ("in_checked","correct","full","partial","refusal","false_full","foreign")},
              "median ms", round(median(v[mode] for v in times.values()), 2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("verify","record","regression"))
    args = cli.parse_args()
    if args.mode == "regression":
        save("d04.json", regression(Snapshot()), False)
        print("D04: both normalized operands and import/call/return evidence verified")
    else:
        series(args.mode == "record")
