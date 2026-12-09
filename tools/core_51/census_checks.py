"""Replay the reviewer's open counterexample and its neighbours through run.py."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from open_checks import ARCHIVE, ONES, QUESTION, expect, fixture, lesson, local_objects


SOURCE = """def route(x):
    a = abs(int(x)) % 10
    if 2 <= a <= 4:
        return 'first'
    return 'outside'


def another(x, flag):
    b = opaque(x)
    if 2 <= b <= 4 and flag:
        return 'second'
    return 'outside'
"""
ORIGINAL = "2 <= b <= 4 and flag"


def invoke(stand, task, cli):
    task_path = stand / "census-task.json"
    task_path.write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
    with local_objects(stand / "fixture.git"):
        raw = subprocess.check_output([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(cli), str(task_path)])
    return json.loads(raw)


def replay(stand, baseline_cli):
    archive = json.loads((ARCHIVE / "census-evidence.json").read_bytes())
    inputs = dict(question=QUESTION, events=lesson("before", ONES), arithmetic=True)
    route = ["arithmetic.py", "route", 3]
    another = ["arithmetic.py", "another", 10]
    # Each row specifies the whole second predicate and the expected reason at its exact site.
    cases = (
        ("review", ORIGINAL, "opaque_predicate"),
        ("opaque_call_first", "opaque(flag) and 2 <= b <= 4", "opaque_predicate"),
        ("split_bounds", "b >= 2 and 4 >= b", "modulo_not_established"),
        ("split_with_call", "b >= 2 and (opaque(flag) and 4 >= b)", "opaque_predicate"),
        ("negative_bound", "-1 <= b <= 4", "nonliteral_or_indirect_bound"),
        ("disjunction", "flag or 2 <= b <= 4", "opaque_predicate"),
        ("negation", "not (2 <= b <= 4)", "opaque_predicate"),
        ("relevant_equality", "b == 3 and flag", "opaque_predicate"),
        ("sole_disjoint_indirect_equality", "opaque(x) == 1", "nonliteral_or_indirect_bound"),
        ("mixed_disjoint_name_equality", "b == 1 and flag", "opaque_predicate"),
        ("mixed_indirect_equality", "opaque(x) == 3 and flag", "nonliteral_or_indirect_bound"),
        ("mixed_disjoint_indirect_equality", "opaque(x) == 1 and flag", None),
        ("hidden_in_call", "opaque(2 <= b <= 4)", None),
    )
    for name, predicate, reason in cases:
        src = fixture(stand, SOURCE.replace(ORIGINAL, predicate))
        task = dict(inputs, commit=src.commit, manifest=dict(src.manifest))
        record = invoke(stand, task, HERE / "run.py")
        rows = record["application"]["candidates"]
        expected = [(route, "proved", None)]
        if reason is not None:
            expected.append((another, "unresolved", reason))
            expect(record["state"] == "insufficient" and record["reason"] == "unresolved_competitor"
                   and record["application"]["selected"] is None and record["proof"]["selected"] is None
                   and not record["proof"]["claims"] and "public" not in record, name)
        else:
            expect(record["state"] == "answered" and record["application"]["selected"] == route
                   and record["public"]["results"][0]["fact"]["effect"] == "return 'first'", name)
        expect([(c["subject"], c["state"], c.get("reason")) for c in rows] == expected, name)
        if name == "review":
            expect(task == archive["task"] and record == archive["after"], "review archive")
            if baseline_cli:
                before = invoke(stand, task, baseline_cli)
                expect(before == archive["before"], "original checkpoint")
        print(name, len(rows), record["state"], reason or "outside discovery scope")

    source = SOURCE.replace("b = opaque(x)", "b = abs(int(x)) % 10").replace(ORIGINAL, "5 <= b <= 7")
    src = fixture(stand, source)
    record = invoke(stand, dict(inputs, commit=src.commit, manifest=dict(src.manifest)), HERE / "run.py")
    first, second = record["application"]["candidates"]
    expect(first["subject"] == route and first["state"] == "proved" and second["subject"] == another
           and second["state"] == "incompatible" and second["differences"][0]["rule"] == "different_written_integer_constraint"
           and record["application"]["selected"] == route and record["public"]["state"] == "answered"
           and record["public"]["results"][0]["fact"]["effect"] == "return 'first'", "proved_difference")
    print("proved_difference", 2, record["state"], second["differences"][0]["rule"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    parser.add_argument("--baseline-cli", type=Path)
    args = parser.parse_args()
    stand = args.stand.resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in stand.parents:
        parser.error("use a dedicated stand under D:/SkynetVS-Lab")
    temp = stand / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    os.environ.update(dict(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp)))
    replay(stand, args.baseline_cli)
