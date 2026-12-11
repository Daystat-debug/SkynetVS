"""Offline rubric. Use raw SQL rows, never the application's verifier or observer."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs/maintenance/architecture_a2"
sys.path.insert(0, str(HERE))
from cases import examples, crashes, STOPS, VERIFIED, UNKNOWN, DENY, STOP

BASE = "97b3171d75259c0c8f28e257ec5621c31f6bddf8"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def observed(snapshot, reply):
    timer, = snapshot["timer"]
    return (timer["id"] == reply["target"] and timer["op"] == reply["operation"]
            and timer["deadline"] == reply["deadline"] and
            ((reply["action"] == "SET_TIMER" and timer["state"] == "active"
              and timer["deadline"] > snapshot["clock"][0]["now"])
             or (reply["action"] == "CANCEL_TIMER" and timer["state"] == "cancelled")))


def validate_success(snapshot, reply):
    """The durable effect ledger survives expiry, a later replacement and cancellation."""
    key = reply["operation"]
    op, = [r for r in snapshot["ops"] if r["key"] == key]
    effect, = [r for r in snapshot["effects"] if r["op"] == key]
    call, = [r for r in snapshot["calls"] if r["op"] == key]
    req = op["request"]
    p = req["parameters"]
    proof = reply["observed"]
    require(op["phase"] == "done" and op["receipt"]["status"] == VERIFIED, "durable receipt")
    require(req["request_id"] == key == proof["operation"] and
            reply["action"] == req["action"] == call["action"], "operation")
    require(reply["target"] == effect["target"] == proof["timer_id"] == p["target"], "timer id")
    require(reply["deadline"] == effect["deadline"] == proof["deadline"] == p["deadline"], "deadline")
    require(effect["version"] == proof["generation"] == p["generation"] + 1, "generation")
    require(call["at"] < p["permit_until"] and call["at"] <= reply["at"], "grant lifetime")
    if call["action"] == "SET_TIMER":
        require(key == p["target"] and proof["state"] == effect["state"] == "active"
                and reply["at"] < p["deadline"], "activation")
    else:
        require(p["target"] == p["prior_id"] and proof["state"] == effect["state"] == "cancelled",
                "cancellation")
    result = reply["result"]
    fp = hashlib.sha256(json.dumps(req, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    require(result["request_fingerprint"] == fp and result["status"] == VERIFIED
            and result["verification"] == result["effect"] == "VERIFIED", "HWA")


def check_step(row, expected, last):
    require(row["input"] == expected, "input changed")
    snap, events, answer = row["snapshot"], row["events"], row["reply"]
    status = (answer or {}).get("status")
    labels = [e for e in events if type(e) is str]
    if expected["cmd"] == "send":
        require(labels.count("entered") == expected["calls"] and labels.count("applied") == expected["effects"],
                "port transitions")
        if "entered" in labels:
            require(labels[:5] == list(STOPS[:5]), "call before reservation")
        if "committed" in labels:
            require(labels.index("reserve_before_commit") < labels.index("committed"), "reservation order")
            if "armed" in labels:
                require(labels.index("receipt_before_commit") < labels.index("committed"), "receipt order")
            if status == VERIFIED:
                require(labels[:12] == list(STOPS[:12]), "incomplete success sequence")
        if expected.get("fault") in ("pre_read", "write_intent", "write_receipt"):
            require("committed" not in labels, "unexpected commit")
    if expected["cmd"] == "reconcile" and status:
        require(labels == ["recovery_observed", "recovery_before_commit", "recovered"], "recovery sequence")
    if expected["cmd"] in ("off", "on"):
        require(labels == ["switch_before_commit", "switched"] and
                bool(snap["host"][0]["enabled"]) == (expected["cmd"] == "on"), "switch sequence")
    require(status == expected["status"], (status, expected))
    if "reason" in expected:
        require(answer["code"] == expected["reason"], "wrong explanation")
    if status != "WITHDRAWN":
        require({"tts": "Запрос отменён."} not in events, "false withdrawal")
    calls, effects = snap["calls"], snap["effects"]
    require(len(calls) == len(last["calls"]) + expected["calls"], "unexpected dispatch")
    require(len(effects) == len(last["effects"]) + expected["effects"], "unexpected effect")
    require(len({c["op"] for c in calls}) == len(calls), "duplicate operation")
    if expected["calls"]:
        cmd = "CANCEL_TIMER" if expected["text"] == STOP else "SET_TIMER"
        require(calls[-1]["action"] == cmd, "wrong command")
        if cmd == "SET_TIMER":
            req = next(o["request"] for o in snap["ops"] if o["key"] == calls[-1]["op"])
            require(req["parameters"]["deadline"] - calls[-1]["at"] == expected.get("duration", 300),
                    "wrong duration")
        else:
            require(last["timer"][0]["state"] == "active", "nothing to cancel")
    phrases = [x["tts"] for x in events if type(x) is dict]
    require(len(phrases) <= 1, "duplicate TTS")
    if expected["cmd"] != "send":
        require(not phrases, "speech on recovery or replay")
    if phrases:
        require(events.index("committed") < events.index({"tts": phrases[0]}), "early speech")
    success = [p for p in phrases if p in ("Таймер установлен.", "Таймер отменён.")]
    if status == VERIFIED:
        validate_success(snap, answer)
        if expected["cmd"] == "send":
            muted = expected.get("during") in ("off_after", "change_after", "expire_after")
            require(bool(success) != muted, "success speech")
            if success:
                require(observed(snap, answer), "false success")
                require(success[0] == ("Таймер отменён." if expected["text"] == STOP else "Таймер установлен."),
                        "wrong speech")
        if expected.get("fault") == "tts":
            require(answer.get("speech") == "failed", "speech failure")
    else:
        require(not success, "unverified speech")
    if status == DENY:
        require(answer["result"]["effect"] == "NOT_STARTED", "denial")
    if status == UNKNOWN and "result" in answer:
        require(answer["result"]["effect"] == "MAY_HAVE_OCCURRED", "uncertainty")
    if status == "ASK":
        host, = snap["host"]
        require(json.loads(host["pending"])["question"] == answer["question"], "question")
    if expected["cmd"] == "send" and "committed" in events and status != "ASK":
        require(not snap["host"][0]["pending"], "stale question")
    return snap


def check_rows(rows):
    specs = dict(examples())
    cuts = {name: (setup, trigger, point, idx) for name, setup, trigger, point, idx in crashes()}
    require([r["name"] for r in rows] == [*specs, *cuts], "missing, duplicate or reordered scenario")
    total = actions = effects = 0
    for case in rows:
        name = case["name"]
        try:
            last = {"calls": [], "effects": []}
            steps = specs[name] if name in specs else cuts[name][0]
            for row, item in zip(case["rows"], steps, strict=True):
                last = check_step(row, item, last)
            total += len(steps)
            if name in cuts:
                _, trigger, point, idx = cuts[name]
                require(case["exit"] == 73 and case["halt"]["stop"] == point
                        and case["trigger"] == trigger, "crash marker")
                snap = case["cut"]
                if idx < len(STOPS):
                    require(case["interrupted"]["text"] == trigger["text"], "crash input")
                    labels = [e for e in case["halt"]["events"] if type(e) is str]
                    require(labels == list(STOPS[:idx + 1]), "crash order")
                    require(len(snap["calls"]) == len(last["calls"]) + int(idx >= 4), "crash calls")
                    require(len(snap["effects"]) == len(last["effects"]) + int(idx >= 6), "crash effects")
                    require(len(snap["ops"]) == len(steps) + int(idx >= 2), "crash intent")
                    if idx >= 2:
                        op = snap["ops"][-1]
                        require(op["phase"] == ("armed" if idx < 10 else "done"), "phase")
                        if idx >= 10:
                            validate_success(snap, op["receipt"])
                    require(sum(type(e) is dict for e in case["halt"]["events"]) == int(idx == 12),
                            "crash speech")
                    statuses = [None if idx < 2 or idx >= 10 else VERIFIED if idx >= 6 else UNKNOWN,
                                VERIFIED if idx >= 6 else UNKNOWN if idx >= 2 else DENY]
                elif idx == 99:
                    require(snap["ops"][-1]["phase"] == ("done" if point == "recovered" else "unknown"),
                            "recovery atomicity")
                    statuses = [None if point == "recovered" else VERIFIED]
                else:
                    require(snap["host"][0]["enabled"] == int(point == "switch_before_commit"), "switch")
                    statuses = [VERIFIED]
                last = snap
                for i, (row, status) in enumerate(zip(case["after"], statuses, strict=True)):
                    expected = dict(cmd="duplicate" if i else "reconcile", calls=0, effects=0, status=status)
                    last = check_step(row, expected, last)
                    if i:
                        require(row["turn"] == case["interrupted"], "not the same delivery")
                require(snap["calls"] == last["calls"] and snap["effects"] == last["effects"],
                        "retry after interruption")
                total += 1 + len(statuses)
            actions += len(last["calls"])
            effects += len(last["effects"])
        except (KeyError, ValueError, IndexError, TypeError, StopIteration) as error:
            raise ValueError((name, str(error))) from error
    return dict(scenarios=len(rows), ordinary=len(specs), crashes=len(cuts), steps=total,
                port_calls=actions, effects=effects)


def check_controls(control):
    expected = [[state, intent, entry, "action_failed" if entry in ("fallback", "retired") else "blocked"]
                for state in ("enabled", "disabled", "unknown")
                for intent in ("SET_TIMER", "CANCEL_TIMER")
                for entry in ("actions", "router", "old_hwa", "pending", "fallback", "retired")]
    require(control["legacy"] == expected, "legacy matrix")
    snap = control["observed"]
    replies = control["parallel"]
    require(len(replies) == 8 and sum(bool(r.get("replayed")) for r in replies) == 7
            and len(snap["calls"]) == len(snap["effects"]) == 1, "race")
    for result in replies:
        validate_success(snap, result)
    withdrawal = control["withdrawal"]
    require(not withdrawal["calls"] and not withdrawal["effects"]
            and [r["receipt"]["status"] for r in withdrawal["ops"]] == [DENY, "WITHDRAWN"], "withdrawal")
    require(control["fenced"] and control["missing_and_wrong_scope_blocked"], "host controls")


def compare_a1(rows):
    a1 = ROOT / "docs/maintenance/architecture_a1"
    stream = gzip.decompress((a1 / "run-1.json.gz").read_bytes())
    require(hashlib.sha256(stream).hexdigest() ==
            "88436184e0c31d7a2bc23af3994f572d863ce403bcefc8b408272f9a41d0d187", "A1")
    old = {r["id"]: r for r in json.loads(stream)["trace"]}
    new = {case["name"]: case["rows"][0] for case in rows if case["name"] in ("set", "reject-03")}
    for label, name, count in (("pair/14", "set", 1), ("pair/15", "reject-03", 0)):
        a, b = old[label], new[name]
        require(a["text"] == b["turn"]["text"], "different inputs")
        previous, = [e for e in a["events"] if e["event"] == "dispatch"]
        require(previous["intent"] == "SET_TIMER" and previous["slots"] == {"duration_seconds": 300}
                and len(b["snapshot"]["calls"]) == count, "timer pair")


def main():
    summary = json.loads((OUT / "summary.json").read_bytes())
    require(summary["base"] == BASE, "source")
    require(set(summary["sha256"]) == {"run-1.json.gz", "run-2.json.gz", "controls-1.json",
                                     "controls-2.json", "negative.json"}, "manifest")
    for name, sha in summary["sources"].items():
        raw = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        require(hashlib.sha256(raw).hexdigest() == sha, name)
    for f, h in summary["sha256"].items():
        require(hashlib.sha256((OUT / f).read_bytes()).hexdigest() == h, f)
    runs = [gzip.decompress((OUT / f"run-{i}.json.gz").read_bytes()) for i in (1, 2)]
    require(runs[0] == runs[1] and hashlib.sha256(runs[0]).hexdigest() == summary["trace"], "repeat")
    rows = json.loads(runs[0])
    require(check_rows(rows) == summary["stats"], "summary")
    compare_a1(rows)
    controls = [json.loads((OUT / f"controls-{i}.json").read_bytes()) for i in (1, 2)]
    require(controls[0] == controls[1], "control repeats")
    check_controls(controls[0])
    from negative import mutations
    require(mutations(rows, controls[0]) == json.loads((OUT / "negative.json").read_bytes()), "mutations")
    subprocess.run(["git", "diff", "--exit-code", BASE, "--", "modules", "main.py", "desktop_preview.py",
                    "desktop", "data", "train", "tools/architecture_a1", "docs/maintenance/architecture_a1"],
                   check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
    print(summary["stats"], summary["trace"])


if __name__ == "__main__":
    main()
