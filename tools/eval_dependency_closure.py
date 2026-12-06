"""Record/replay frozen Core 0.36 series, corrected history and proof-removal controls."""
import argparse
import ast
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_relation_proof as prev
import skynet_dependency_closure as engine
from skynet_closure_check import check

DIR = prev.DIR.parent / "core_36"


def save(name, value, record):
    path = DIR / name
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if record:
        with path.open("xb") as f:
            f.write(gzip.compress(raw, mtime=0) if name.endswith(".gz") else raw + b"\n")
    else:
        stored = gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes().strip()
        if raw != stored:
            raise ValueError(f"replay differs: {name}")


def run_series(historical, record):
    folder = prev.DIR if historical else DIR
    src = engine.old.Snapshot() if historical else engine.Snapshot()
    cases, rubric = [prev.earlier.load(folder / f) for f in ("questions.json", "rubric.json")]
    if not historical:
        assert len(cases) == len(set(c["q"] for c in cases)) == 16
        assert not {c["q"] for c in cases} & {c["q"] for c in prev.earlier.load(prev.DIR / "questions.json")}
    assert {c["id"] for c in cases} == set(rubric)
    trees = {p: ast.parse(raw) for p, raw in src.raw.items()}
    rows = {tuple(r.subject): r for r in engine.lab.candidates(trees)}
    archived = prev.earlier.load(prev.DIR / "trace.json.gz") if historical else {}
    trace, scores, blind, times = {}, {}, {}, {}
    for i, c in enumerate(cases):
        k, q = c["id"], c["q"]
        row = rows[tuple(c["address"])]
        ob = engine.old.Obligation.from_question(q, c["form"])
        trace[k], scores[k], blind[k], times[k] = {}, {}, {}, {}
        pairs = [(b, m) for b in (6, 12) for m in engine.MODES]
        offset = i % len(pairs)
        for b, m in pairs[offset:] + pairs[:offset]:
            start = perf_counter()
            out = engine.run(src, q, c["address"], c["form"], m, b)
            elapsed = perf_counter() - start
            prev.audit(src, out, elapsed, b)
            prev.audit_exclusions(out, row, ob, trees)
            if historical and m == "original35":
                assert out == archived[k][f"{b}/obligation"]
            if m != "original35" and out["state"] == "answered":
                assert check(src, c["address"], ob, out) == out["closure"] and out["closure"]["closed"]
            tag = f"{b}/{m}"
            token = hashlib.sha256(f"36/{k}/{tag}".encode()).hexdigest()[:12]
            times[k][tag] = round(elapsed * 1000, 3)
            scores[k][tag] = prev.grade(out, rubric[k])
            if historical and c["group"] == "control" and m == "obligation":
                g = scores[k][tag]
                assert g["control_ok"] and g["required_exclusions"]
                if rubric[k].get("material"):
                    assert g["diagnostic_gap"]
            if historical and k == "S01" and m != "original35":
                assert scores[k][tag]["full"] and not scores[k][tag]["false_full"]
            trace[k][tag] = out
            blind[k][token] = dict(question=q, state=out["state"], claims=out["claims"], gaps=out["gaps"])
    prefix = "historical_" if historical else ""
    for name, result in (("trace.json.gz", trace), ("scores.json", scores), ("answers.json.gz", blind)):
        save(prefix + name, result, record)
    if record:
        save(prefix + "latency_ms.json", times, True)
    main = [c["id"] for c in cases if c["group"] == "main"]
    for b, m in pairs:
        print(b, m, [sum(scores[k][f"{b}/{m}"][f] for k in main) for f in ("content","full","false_full","refusal")])


def controls():
    src = engine.ControlSnapshot()
    q = "В достигнутом возврате как получается итог из исходных параметров?"
    form = dict(condition=["reached","достигнутом возврате"], object=["value","итог"],
                direction=["origin","из исходных параметров"], effect=["source","как получается"],
                boundary=["point","достигнутом возврате"])
    ob = engine.old.Obligation.from_question(q, form)
    report = {}
    for fn, line in (("collision",10), ("chain",17), ("repeated",21), ("both",42), ("missing",26)):
        address = [engine.FIXTURE, fn, line]
        report[fn] = {}
        for mode in engine.MODES:
            for budget in (6,12):
                out = engine.run(src, q, address, form, mode, budget)
                report[fn][f"{budget}/{mode}"] = out
                if mode == "original35":
                    continue
                want = (fn in {"collision","repeated"} or fn in {"chain","both"} and mode=="obligation" and budget==12)
                assert (out["state"] == "answered") == want, (fn, mode, budget, out["gaps"])
                if want:
                    assert check(src, address, ob, out)["closed"]
                else:
                    # An attacker changing just the log/status may not create a proof.
                    forged = copy.deepcopy(out)
                    forged.update(gaps=[], state="answered", exclusions=[])
                    for node in forged["nodes"].values():
                        node["state"] = "proved"
                    result = check(src, address, ob, forged)
                    if fn == "chain" and mode == "obligation" and budget == 6:
                        assert "step_budget" in out["gaps"]
                    assert not result["closed"], (fn, mode, budget)
    cuts = []
    for fn, line in (("collision",10), ("chain",17), ("repeated",21), ("both",42)):
        original = report[fn]["12/obligation"]
        address = [engine.FIXTURE, fn, line]
        def cut(kind, location, mutate):
            packet = copy.deepcopy(original)
            mutate(packet)
            decision = check(src, address, ob, packet)
            assert not decision["closed"], (fn, kind, location)
            cuts.append(dict(case=fn, kind=kind, location=location, decision=decision))
        for key, node in original["nodes"].items():
            cut("node", key, lambda p: p["nodes"].pop(key))
            for child in set(node["needs"]):
                cut("edge", [key,child], lambda p: p["nodes"][key].update(needs=[x for x in node["needs"] if x!=child]))
            for index in node["facts"]:
                cut("context_claim", [key,index], lambda p: p["nodes"][key]["facts"].remove(index))
        for index in range(len(original["claims"])):
            cut("claim", index, lambda p: p["claims"][index].update(text=""))
        for index in range(len(original["evidence"])):
            cut("source_span", index, lambda p: p["evidence"].pop(index))
        if fn in {"repeated","both"}:
            formals = [(key, node) for key,node in original["nodes"].items() if node["scope"]=="scale"
                       and node["expression"]=="value"]
            assert len(formals)==2 and len({key.split(">")[0] for key,_ in formals})==2
            left, right = formals
            cut("wrong_call_context", left[0], lambda p: p["nodes"].update({right[0]:p["nodes"].pop(left[0])}))
            parents = [(key, node) for key,node in original["nodes"].items() if node["scope"]==fn
                       and node["syntax"]=="Call"]
            assert len(parents)==2
            x,y = parents
            cut("other_calls_operands", x[0], lambda p: p["nodes"][x[0]].update(needs=y[1]["needs"]))
            cut("other_calls_binding", x[0], lambda p: p["nodes"][x[0]].update(facts=y[1]["facts"]))
    return dict(runs=report, removals=sorted(cuts,key=lambda c:(c["case"],c["kind"],str(c["location"]))))


def regressions():
    prev.earlier.regressions()
    base = prev.earlier.prior.previous
    c = next(c for c in prev.earlier.load(base.DIR/"panel.json") if c["id"]=="D04")
    q = c["q"]
    premise = q[q.index("если"):].rstrip("?")
    form = dict(condition=["first_text_second_spaces",premise],object=["branch","Что останется"],
                direction=["conditional","если"],effect=["concrete_consequence","Что останется"],boundary=["entry",premise])
    src = engine.old.Snapshot()
    result = {}
    for m in engine.MODES:
        for b in (6,12):
            out = engine.run(src,q,c["subject"],form,m,b)
            assert out["state"]=="answered"
            if m != "original35":
                damaged = copy.deepcopy(out)
                damaged["evidence"] = [r for r in out["evidence"] if not r["path"].endswith("hotword_utils.py")]
                assert not check(src,c["subject"],engine.old.Obligation.from_question(q,form),damaged)["closed"]
            result[f"{b}/{m}"] = out
    fixture = engine.ControlSnapshot()
    q = "При проверке каково условие и что возвращает ветвь?"
    for boundary, condition in (("point","reached"),("entry","invoked")):
        frame = dict(condition=[condition,"При проверке"],object=["branch","ветвь"],direction=["conditional","условие"],
                     effect=["consequence","возвращает"],boundary=[boundary,"При проверке"])
        for m in ("local","obligation"):
            out = engine.run(fixture,q,[engine.FIXTURE,"nested",33],frame,m,6)
            assert (out["state"]=="answered") == (boundary=="point")
            result[boundary+"/"+m] = out
    assert prev.contains_expression("sum((part.seconds for part in parts))","sum(part.seconds for part in parts)")
    assert not prev.contains_expression("sum(part.minutes for part in parts)","sum(part.seconds for part in parts)")
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("verify","record"))
    cli.add_argument("series", choices=("historical","final","controls"))
    args = cli.parse_args()
    record = args.action == "record"
    if args.series == "controls":
        save("controls.json.gz", controls(), record)
        save("regressions.json.gz", regressions(), record)
    else:
        run_series(args.series=="historical", record)
