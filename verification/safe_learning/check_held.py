"""Audit previously committed answers. Never call language.run in the scorer."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "memory42")]
from pack import save
from check42 import verify
from engine42 import project
from cognitive_core import digest

CONTROLS = ("static", "scratch", "exact", "stripped", "empty")


def stream(folder, name, pin):
    raw = gzip.decompress((folder / ("held-"+name+".json.gz")).read_bytes())
    assert sha256(raw).hexdigest() == pin
    return json.loads(raw)


def assess(run, key, events, structured):
    metrics = {k: dict(gain=0, loss=0, correct=0, false=0) for k in CONTROLS}
    total = hit = abstain = scratch = alternative = 0
    history, sources, withdraw, retract = [], [], [], []
    rows = project(run["book"], structured)
    for obs, target, step in zip(events, key, run["steps"], strict=True):
        act, num, cost = obs["action"], obs.get("target"), target["cost"]
        for field in ("action", "target", "kind", "destination"):
            assert step[field] == obs.get(field), field
        total += cost
        assert step["cost"] == cost and step["total"] == total
        assert step["period"] == target["period"] and step["origin"] == obs.get("origin", "teacher")
        if act in ("replace", "withdraw", "rescope"):
            withdraw.append(num-1)
        if act == "retract":
            retract.append([num-1, obs["kind"]])
        assert step["withdraw"] == withdraw and step["retract"] == retract
        if cost:
            j = len(history)
            assert step["index"] == j
            tree = history[num-1] if act == "rescope" else obs["text"][0]
            history.append(tree)
            sources.append(step["origin"])
            row = rows[j]
            assert row["tree"] == tree and row["period"] == obs.get("destination", target["period"])
            assert row["samples"] == {k: obs[k] for k in ("positive", "negative")}
            session = run["book"][j]["session"]
            turns = session["history"]
            assert len(turns) == session["cost"] == cost
            for n, (turn, name) in enumerate(zip(turns, ("consent", "positive", "negative"), strict=True)):
                ask = turn["question"].copy()
                ticket = ask.pop("ticket")
                assert name == ask["kind"] and ticket == turn["reply"]["ticket"]
                assert ticket == digest([session["episode"], n+1, turns[:n], ask])
        else:
            assert step["index"] is None
        answer = step["answer"]
        query = dict(goal=obs["query"], context=obs["context"], at=len(history),
                     source="class", period=target["period"], withdraw=withdraw, retract=retract)
        assert all(answer[k] == value for k, value in query.items())
        assert all(answer[k] == value for k, value in step["admit"].items())
        verify(rows[:len(history)], query, answer)
        allowed = answer["admitted"]
        assert step["origins"] == {str(j): sources[j] for j in allowed}
        assert step["corroboration"] == {
            str(j): sorted({sources[i] for i in allowed if history[i] == history[j]}) for j in allowed}
        state = target["state"]
        assert answer["state"] == state and answer["alternative"] == target["alternative"]
        alternative += int(answer["alternative"])
        expected = {"yes": True, "no": False}.get(state)
        assert answer["memory"] is expected
        support = {"+": [], "-": []}
        if target["versions"]:
            sign = history[target["versions"][0]-1]["head"][0]
            support[sign] = [[i-1] for i in target["versions"]]
        if state == "conflict":
            support["+"] = [[]]
        assert answer["supports"] == support
        hit += int(expected is not None)
        abstain += int(expected is None)
        last = [r for r in run["book"][:len(history)] if r["period"] == query["period"]]
        scratch += last[-1]["session"]["cost"] if last else 0
        for mode, counts in metrics.items():
            value = answer[mode]
            counts["gain"] += int(expected is not None and value is not expected)
            counts["loss"] += int(value is not None and value is expected and answer["memory"] is not value)
            counts["correct"] += int(value is not None and value is expected)
            counts["false"] += int(value is not None and value is not expected)
    assert len(history) == len(rows)
    return dict(correct=hit, abstained=abstain, alternatives=alternative, cost=total,
                scratch_per_probe_sum=scratch, controls=metrics)


def main(folder, dest):
    if not __debug__:
        raise SystemExit("Run without -O")
    raw = (folder / "held-expected.json").read_bytes().replace(b"\r\n", b"\n")
    assert sha256(raw).hexdigest() == "93362b3ed9e770b1fafd86efd55576bb9615b9fbddd005da8d78ef8a429efb0d"
    key = json.loads(raw)
    events = json.loads((folder / "held-structures.json").read_bytes())
    actual = stream(dest, "events", "15c4f3e7df9bafd56ab151dc11d866297edeffd4188686ad35ec3ecb91e1f10a")
    direct = stream(dest, "structures", "3a0a8f87ef3d77764b91cfeb7646588367d180c064c36a4fd9c7d48fc9060d64")
    assert events.keys() == actual.keys() == direct.keys() == key.keys()
    summary = {}
    for family, spec in key.items():
        summary[family] = assess(actual[family], spec, events[family], False)
        control = assess(direct[family], spec, events[family], True)
        for k in ("correct", "abstained", "alternatives", "cost"):
            assert summary[family][k] == control[k]
        for mode in ("scratch", "empty", "static"):
            assert summary[family]["controls"][mode] == control["controls"][mode]
    save(dest / "held.json", summary)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
