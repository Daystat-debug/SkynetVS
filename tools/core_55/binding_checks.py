"""Public paired-column review fixture. The teacher never receives the policy label."""
import argparse
import gzip
import json
from pathlib import Path
import runpy

POLICIES = ("target", "first", "fixed", "schedule")


def interval(low, high):
    return f"от {low} до {high} включительно"


def demo(left, right, gloss, term):
    phrase = f"рамки {left} рядом {right}"
    question = f"В модуле scale проверка для {term}, {phrase}, что вернёт ветвь?"
    start = question.index(phrase)
    events = [
        dict(step="ask", id="number"),
        dict(step="explain", id="number", entry=dict(head="entity", forms=[term], scope=["scale"],
             explanation="Восьмеричный разряд номер 2 абсолютного числа.")),
        dict(step="confirm", id="number", replaces=None),
    ]
    return dict(question=question, span=[start, start+len(phrase)], explanation=gloss, events=events)


def exercise(run, policy, case):
    """Fixed bank offered to every arm, including a separating third positive if requested."""
    original = demo(7, 7, interval(7, 7), "отметки")
    positives = [demo(10, 10, interval(10, 10), "меры"),
                 demo(20, 20, interval(20, 20), "категории"),
                 demo(30, 45, interval(30, 45), "ступени")]
    if case == "distinct-from-start":
        positives[:2] = [demo(10, 11, interval(10, 11), "меры"), demo(20, 21, interval(20, 21), "категории")]
    # The first negative excludes neither ordering. The alternate one rules out a swapped binding.
    negative = (demo(45, 30, interval(30, 45), "шкалы") if case == "separating-negative" else
                demo(15, 15, interval(15, 16), "шкалы"))
    profile = f"paired-{policy}-{case}"
    row = run.start(profile, original["question"], original["events"], policy)
    requests = []
    shown = 0
    while req := row["state"]["request"]:
        kind = req["kind"]
        requests.append(req)
        if kind == "explain" and req["quote"] == "рамки 7 рядом 7":
            row = run.reply(profile, req, kind, explanation=original["explanation"], scope="*")
        elif kind == "positive" and shown < len(positives):
            row = run.reply(profile, req, kind, demo=positives[shown])
            shown += 1
        elif kind == "negative":
            row = run.reply(profile, req, kind, demo=negative)
        elif kind == "confirm" and req["proposal"]["rule"]["name"] == "interval" and req["proposal"]["rule"]["bindings"] == [1,3]:
            offer = req["proposal"]
            row = run.reply(profile, req, kind, token=offer["token"], fingerprint=offer["confirm"]["fingerprint"])
        else:
            row = run.reply(profile, req, "decline")
    assert row["state"]["status"] == "confirmed"
    transfer = demo(2, 5, interval(2, 5), "отметки")
    proof = run.prove(profile, transfer["question"], transfer["events"])["proof"]
    assert proof["state"] == "proved" and proof["recovered"]["conditions"][0]["bounds"] == [2,5]
    return dict(requests=requests, cost=row["state"]["cost"], positives=shown, transfer=proof["state"])


def boundary(episode_metrics):
    rows = [dict(episode=i, units=5, version=f"v{i}", correct_acquisition=True, original_full=True,
                 attributed_full_transfers=[dict(version=f"v{i}", normal=f"on{i}", disabled=f"off{i}")] if i<=7 else [])
            for i in range(1,9)]
    actual = episode_metrics(rows)
    assert actual["joint"] == list(range(1,8)) and actual["unattributed"] == [8]
    assert not actual["passes_joint_and_attribution"]
    # Same seven successes when the eighth has no confirmed version.
    rows[-1] = dict(rows[-1], version=None, correct_acquisition=False)
    control = episode_metrics(rows)
    assert control["joint"] == actual["joint"] and not control["unattributed"]
    assert control["passes_joint_and_attribution"]
    return dict(eight_confirmed=actual, seven_confirmed=control)



def verify_requests(row, policy, case, before):
    requests = row["requests"]
    kinds = [req["kind"] for req in requests]
    repair = case == "weak-negative"
    assert kinds == ["explain", "positive", "positive", "negative"] + (["positive"] if repair else []) + ["confirm"]
    assert row["cost"] == len(kinds) <= 6 and row["positives"] == 2 + repair
    indices = ([3, 4] if repair else [3]) if case != "distinct-from-start" else []
    for i, req in enumerate(requests):
        if not before and policy in ("target", "first") and i in indices:
            assert req["distinct_positions"] == [[1, 3]]
            assert "разные значения на позициях 2 и 4" in req["prompt"]
        else:
            assert "distinct_positions" not in req
    if before and repair and policy in ("target", "first"):
        assert not requests[4]["vary"] and "иным предметом" in requests[4]["prompt"]


def streams(record):
    return ([record[key] for key in ("profile", "op", "stdin", "stdout", "stderr", "exit")],
            [record.get("worker", {}).get(key) for key in ("stdin", "stdout", "stderr")])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    parser.add_argument("--implementation", type=Path, default=Path(__file__).resolve().parents[2])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--before", action="store_true")
    mode.add_argument("--compare-before", type=Path, help="first run of the original implementation (.json.gz)")
    args = parser.parse_args()
    root = args.stand.resolve()
    assert Path("D:/SkynetVS-Lab").resolve() in root.parents
    root.mkdir(exist_ok=False)
    directory = args.implementation.resolve()/"tools/core_55"
    api = runpy.run_path(str(directory/"open_checks.py"))
    metrics = runpy.run_path(str(directory/"metrics.py"))
    # Keep the fixture assertions active during measurement.
    if not __debug__:
        raise RuntimeError("run without -O")
    raw_hashes = []
    first = None
    for repeat in (1, 2):
        run = api["Run"](root/f"run-{repeat}")
        cases = {}
        for case in ("weak-negative", "separating-negative", "distinct-from-start"):
            cases[case] = {}
            for policy in POLICIES:
                row = exercise(run, policy, case)
                verify_requests(row, policy, case, args.before)
                cases[case][policy] = row
        report = dict(cases=cases, metric=boundary(metrics["episode_metrics"]), processes=run.records)
        raw = api["enc"](report)
        raw_hashes.append(api["sha"](raw))
        (root/f"run-{repeat}.json.gz").write_bytes(gzip.compress(raw, mtime=0))
        if first is None:
            first = report
        else:
            assert report["metric"] == first["metric"] and cases == first["cases"]
            assert list(map(streams, run.records)) == list(map(streams, first["processes"]))
    controls = 0
    if args.compare_before:
        baseline = json.loads(gzip.decompress(args.compare_before.read_bytes()))
        def unchanged(report):
            return [streams(p) for p in report["processes"] if p["profile"].startswith(("paired-fixed-", "paired-schedule-"))]
        original, revised = unchanged(baseline), unchanged(first)
        assert original and original == revised
        controls = len(original)
    summary = dict(pairs=len(first["processes"]), raw_sha256=raw_hashes, unchanged_control_pairs=controls,
                   source_sha256={f:api["sha"]((directory/f).read_bytes()) for f in ("dialogue.py","metrics.py")},
                   cases=cases, metric=first["metric"])
    (root/"summary.json").write_bytes(api["enc"](summary)+b"\n")
    print(summary["pairs"], controls, raw_hashes)


if __name__ == "__main__":
    main()
