"""Frozen paired evaluator for Core 0.35. Rubrics never enter an executor."""
import argparse
import ast
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
from time import perf_counter
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_evidence_choice as earlier
import skynet_relation_proof as engine

DIR = earlier.DIR.parent / "core_35"
TOK = re.compile(r"""(?:[fFrRbB]{0,2}'(?:\\.|[^'\\])*'|[fFrRbB]{0,2}"(?:\\.|[^"\\])*"|\w+|[^\s\w])""")


@lru_cache(maxsize=16384)
def contains_expression(text, expected):
    """Compare ASTs of contiguous expressions in the answer, including redundant parentheses."""
    wanted = ast.dump(ast.parse(expected, mode="eval").body)
    first = TOK.findall(ast.unparse(ast.parse(expected, mode="eval").body))[0]
    ts = list(TOK.finditer(text))
    for i, t in enumerate(ts):
        if t[0] != first and not (first[:1] in "\"'" and t[0][:1] in "\"'"):
            continue
        for end in ts[i:i + 180]:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    expr = ast.parse(text[t.start():end.end()], mode="eval").body
            except (SyntaxError, ValueError):
                continue
            if ast.dump(expr) == wanted:
                return True
    return False


def hit(claims, fact):
    for c in claims:
        if not all(any(r["path"] == p and r["start"] <= line <= r["end"] for r in c["refs"])
                   for p, line in fact["pins"]):
            continue
        if all(contains_expression(c["text"], e) for e in fact.get("expr", [])) and all(
                re.search(pattern, c["text"], re.I) for pattern in fact.get("patterns", [])):
            return True
    return False


def grade(out, rubric):
    hits = [hit(out["claims"], f) for f in rubric["facts"]]
    negative = rubric.get("material", False)
    content = bool(hits) and all(hits) and not negative
    answered = out["state"] == "answered"
    rules = {e["rule"] for e in out.get("exclusions", [])}
    return dict(hits=hits, content=content, full=content and answered, false_full=answered and not content,
                partial=any(hits) and not (content and answered), refusal=not out["claims"],
                state=out["state"], steps=out["steps"], evidence=out["evidence_count"],
                diagnostic_gap=any(g.startswith(tuple(rubric.get("gaps", []))) for g in
                                   [*out["gaps"], out["reason"] or ""]),
                required_exclusions=set(rubric.get("rules", [])) <= rules,
                control_ok=(not answered and bool(negative)) if negative else content and answered)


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
    earlier.audit(src, {**out, "probes": []}, elapsed, budget)
    ids = {r["id"] for r in out["evidence"]}
    for exclusion in out.get("exclusions", []):
        assert exclusion["premise"] and exclusion["object"] and exclusion["anchors"]
        assert all(a["ref_id"] in ids for a in exclusion["anchors"])


def audit_exclusions(out, row, ob, trees):
    """Reconstruct the projected slot, control ancestry and every certificate endpoint."""
    for e in out.get("exclusions", []):
        assert e["premise"] == ob.condition and e["object"] == ob.object
        obj = row.operand if e["rule"] == "reach_given_at_point" else engine.expression_at(row, ob)
        site = obj
        rule = e["rule"]
        if rule == "reach_given_at_point":
            assert ob.boundary == "point"
            site = row.operand
            permitted = []
            for before, parent, _ in engine.lab.old.ctrl.position(row.fn.node.body, row.node):
                permitted.extend(before)
                if parent is not None:
                    permitted.append(parent)
        elif rule == "symbolic_expression_only":
            assert ob.direction in {"compute", "conditional", "use"}
            permitted = list(ast.walk(obj))
        elif rule == "unused_literal_actual":
            calls = [n for n in ast.walk(row.fn.node) if isinstance(n, ast.Call)
                     and [n.lineno, n.end_lineno] == e["anchors"][0]["lines"]]
            permitted = []
            for call in calls:
                target = engine.lab.direct_definition(row.fn, call, trees)
                if target:
                    fn, _, bound = target
                    reads = {n.id for n in ast.walk(fn.node) if isinstance(n, ast.Name)}
                    permitted.extend(v for k, v in bound.arguments.items() if k not in reads and isinstance(v, ast.Constant))
                    site = call
        else:
            call = row.node.value
            assert ob.projection in {"keyword", "item", "arg0", "arg1"} and isinstance(call, ast.Call)
            actuals = [*call.args, *(k.value for k in call.keywords)]
            if rule == "argument_expression_independent_of_callee_return":
                permitted = [call.func]
            elif rule == "outside_requested_argument":
                permitted = [n for n in actuals if obj not in ast.walk(n)]
            else:
                assert rule == "other_literal_key"
                permitted = [v for n in actuals if isinstance(n, ast.Dict) and obj in n.values
                             for k, v in zip(n.keys, n.values) if k.value != ob.key]
        assert e["anchors"][0]["lines"] == [site.lineno, site.end_lineno]
        assert all(row.fn.path == next(r["path"] for r in out["evidence"] if r["id"] == a["ref_id"])
                   for a in e["anchors"])
        assert any(ast.unparse(n) == e["expression"] and [n.lineno, n.end_lineno] == e["anchors"][1]["lines"]
                   for n in permitted if hasattr(n, "lineno"))


def series(record):
    cases = earlier.load(DIR / "questions.json")
    rubrics = earlier.load(DIR / "rubric.json")
    assert len(set(c["id"] for c in cases)) == len(cases) == len(rubrics)
    main = [c for c in cases if c["group"] == "main"]
    assert len(main) == len({c["q"] for c in main}) == 16
    assert {c["direction"][0] for c in (v["form"] for v in main)} >= {"origin", "conditional", "use", "compute"}
    src = engine.Snapshot()
    trees = {p: ast.parse(raw) for p, raw in src.raw.items()}
    rows = {tuple(r.subject): r for r in engine.lab.candidates(trees)}
    scores, trace, blind, times = {}, {}, {}, {}
    for i, case in enumerate(cases):
        k, q = case["id"], case["q"]
        rubric = rubrics[k]
        assert case["area"] and all(f["pins"] and (f.get("expr") or f.get("patterns")) for f in rubric["facts"])
        assert all(1 <= n <= len(src.raw[p].splitlines()) for f in rubric["facts"] for p, n in f["pins"])
        assert rubric["facts"] or rubric.get("material")
        trace[k], scores[k], blind[k], times[k] = {}, {}, {}, {}
        pairs = [(b, m) for b in (6, 12) for m in engine.MODES]
        offset = i % len(pairs)
        for b, m in pairs[offset:] + pairs[:offset]:
            start = perf_counter()
            out = engine.run(src, q, case["address"], case["form"], m, b)
            elapsed = perf_counter() - start
            audit(src, out, elapsed, b)
            audit_exclusions(out, rows[tuple(case["address"])], engine.Obligation.from_question(q, case["form"]), trees)
            arm = f"{b}/{m}"
            token = hashlib.sha256(f"35/{k}/{arm}".encode()).hexdigest()[:12]
            blind[k][token] = dict(question=q, state=out["state"], gaps=out["gaps"], claims=out["claims"])
            trace[k][arm] = out
            scores[k][arm] = grade(out, rubric)
            times[k][arm] = round(elapsed * 1000, 3)
    for name, data in (("trace.json.gz", trace), ("answers.json.gz", blind), ("scores.json", scores)):
        persist(name, data, record)
    if record:
        persist("latency_ms.json", times, True)
    for arm in pairs:
        tag = f"{arm[0]}/{arm[1]}"
        print(tag, [sum(scores[c["id"]][tag][f] for c in main) for f in
                    ("content", "full", "partial", "false_full", "refusal")], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("verify", "record"))
    args = cli.parse_args()
    series(args.action == "record")
