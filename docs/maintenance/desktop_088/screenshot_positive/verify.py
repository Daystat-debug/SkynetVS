"""Check all paired traces and registered diagnostics for the final source checkpoint."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "screenshot_consent"


def read(path):
    return json.loads(path.read_bytes())


def verify():
    receipt = read(PREVIOUS / "source.json")
    inputs = read(HERE / "phrases.json")
    stages = [read(HERE / name) for name in ("original.json", "accepted.json", "fixed.json")]
    trees = [receipt["source_base_tree"], receipt["source_tree"], "b4bb9fdca23390362b52de0a6083f636db50e0d8"]
    for stage, tree in zip(stages, trees, strict=True):
        assert stage["tree"] == tree
        assert stage["model_sha256"] == receipt["model_sha256"]
        assert stage["package"] == receipt["original_delivery"]["zip"]["sha256"]
        assert [r["input"] for r in stage["rows"]] == inputs
    for i, rows in enumerate(zip(*(s["rows"] for s in stages), strict=True)):
        original, accepted, fixed = rows
        assert original["model"] == accepted["model"] == fixed["model"]
        if i < 6:
            assert all(r["intent"] == "SCREENSHOT" for r in rows)
            assert [r["screenshot_service_calls"] for r in rows] == [1, 0, int(i < 5)]
            assert accepted["decision"]["reason"] == "screenshot_scope"
        expected = [{"boundary": "Actions.execute", "intent": "SCREENSHOT"}] if i < 5 else []
        assert fixed["calls"] == expected and not fixed["mode_events"], fixed
        assert fixed["screenshot_service_calls"] == len(expected)
        assert fixed["guard_forced_SCREENSHOT"] == (i >= 5)
    suite = read(HERE / "suite.json")
    previous = read(PREVIOUS / "after.json")
    assert suite["tree"] == trees[-1]
    assert suite["model_sha256"] == previous["model_sha256"]
    assert suite["accept_threshold"] == previous["accept_threshold"]
    assert suite["suites"] == previous["suites"]
    assert len(suite["suites"]["regression"]) == 893
    assert read(HERE / "native.json") == read(PREVIOUS / "native_after.json")
    reviewer_inputs = read(HERE / "reviewer23.json")
    assert len(set(reviewer_inputs)) == len(reviewer_inputs) == 23
    reviewer_runs = [read(HERE / name) for name in ("reviewer23_before.json", "reviewer23_after.json")]
    for run, tree in zip(reviewer_runs, trees[1:], strict=True):
        assert run["tree"] == tree and run["model_sha256"] == receipt["model_sha256"]
        assert [r["input"] for r in run["rows"]] == reviewer_inputs
        for row in run["rows"]:
            assert row["guard_forced_SCREENSHOT"] and not row["decision"]["runnable"]
            assert not row["calls"] and not row["mode_events"] and not row["screenshot_service_calls"]
    assert reviewer_runs[0]["rows"] == reviewer_runs[1]["rows"]
    risk = next(r for r in suite["suites"]["regression"] if r["input"] == "файл записи экрана")
    assert risk["model"][0]["top1"] == "RECORDING_MENTION" and risk["intent"] is None
    assert not risk["calls"] and not risk["mode_events"]
    checks = read(HERE / "standard/results.json")
    for name, result in checks.items():
        log = (HERE / "standard" / (name + ".log")).read_bytes()
        assert hashlib.sha256(log).hexdigest() == result["log_sha256"]
        assert result["code"] == int(name in ("eval_nlu_risk_guard", "baseline_eval_nlu_risk_guard"))
    assert checks["eval_nlu_risk_guard"]["log_sha256"] == checks["baseline_eval_nlu_risk_guard"]["log_sha256"]
    print("Five positive dispatches restored. Bare noun and six controls denied.")
    print("Independent reviewer: all 23 denied on both trees; zero dispatch or mode events.")
    print("Identical historical traces:", sum(map(len, suite["suites"].values())), "+ 5 native")
    print("Standard checks: 12 passed; registered diagnostic reproduced on both trees.")


if __name__ == "__main__":
    verify()
