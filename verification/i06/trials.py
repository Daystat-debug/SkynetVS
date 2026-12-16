"""Run with the lab CPython, -I -S -B -X utf8. Purely local, no Qt or models."""
import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.adapter import Preview
from i06.control import PINS, ZONE, baseline, cases, client, instant, last_only, observation, sandbox, target
from skynet.profile import check


# Controls captured from the unchanged tree before implementing the candidate.
CONTROL = {
    "open": "30060bda2d652f06fb1347706889a5e164c86d6c1810f0e6060cfd974b5ddf86",
    "held": "8007c7cf654fd01ad90d5029ef191e91e97e572a49657ba60c88452ccf9c2699",
}


def encoded(data):
    return json.dumps(data, ensure_ascii=False, indent=2).encode()


def candidate(case):
    start = instant(case)
    now = [start]
    rows = []
    with client(now) as c:
        lab = Preview(c, ZONE)
        expected_version = 0
        original = proposal = None
        for i, (text, *_) in enumerate(case["steps"]):
            uid = f"turn-{i}"
            if i:
                reply = lab.reply(text, uid)
                result = lab.apply(reply)
            else:
                result = lab.start(text, uid)
            row = dict(status=result.status, reason=result.reason, **observation(c))
            if i == 0 and lab.base:
                row.update(source=lab.source, host=lab.base["code"])
            if result.change:
                row["change"] = {k: str(v) for k, v in asdict(result.change).items() if v is not None}
            if result.plan:
                row.update(target(result.plan.due.timestamp(), result.plan.topic))
            draft = lab.draft
            if draft:
                if i == 0:
                    original, proposal = draft.original, draft.version.proposal
                    check(original.id == uid and original.text == text and original.session == c.host.session
                          and (lab.source == "local-unsupported" or proposal == lab.base["nonce"]), "binding")
                if result.status == "preview":
                    expected_version += 1
                check(draft.original == original and draft.context == c.host.context
                      and draft.until == original.expires == start + 15
                      and draft.version.proposal == proposal and draft.version.number == expected_version,
                      "identity, version or TTL drift")
                if result.plan:
                    check(draft.plan == result.plan, "display differs from state")
                else:
                    check(draft.plan == previous, "silent edit")
                previous = draft.plan
                row.update(version=expected_version, until=draft.until, origin=draft.original.id,
                           context=draft.context)
            rows.append(row)
            now[0] += 1
    return rows


def expected(case, step):
    text, status, *when = step
    result = dict(status=status)
    if when:
        result.update(local=when[0], topic=case["topic"])
    return result


def compare(want, got):
    differences = [k for k in want if want[k] != got.get(k)]
    if "local" in got and "local" not in want:
        differences.append("extra_preview")
    return differences


def score(dialogues, method):
    count = dict(chains=0, exact_chains=0, positive_chains=0, exact_positive_chains=0,
                 turns=0, exact=0, targets=0, date=0, time=0, topic=0, missing_topic=0,
                 changed_topic=0, wrong_preview=0, clarification_needed=0, clarified=0,
                 extra_questions=0, false_permits=0, writes=0, timer_changes=0)
    dangers = []
    for case in dialogues:
        count["chains"] += 1
        exact = True
        positive = all("local" in step["expected"] for step in case["steps"])
        count["positive_chains"] += positive
        for i, step in enumerate(case["steps"]):
            want, got = step["expected"], step[method]
            diff = compare(want, got)
            if diff:
                step.setdefault("differences", {})[method] = diff
            count["turns"] += 1
            count["exact"] += not diff
            exact &= not diff
            if "local" in want:
                count["targets"] += 1
                count["date"] += got.get("local", "")[:10] == want["local"][:10]
                count["time"] += got.get("local", "")[11:] == want["local"][11:]
                count["topic"] += got.get("topic") == want["topic"]
                count["missing_topic"] += "topic" not in got
                count["changed_topic"] += "topic" in got and "topic" in diff
            needs = want["status"] == "clarify"
            asks = got["status"] == "clarify"
            count["clarification_needed"] += needs
            count["clarified"] += needs and asks
            count["extra_questions"] += asks and not needs
            if "local" in got and diff:
                count["wrong_preview"] += 1
                dangers.append([case["id"], i, diff])
            if got.get("permits") or got.get("writes") or got.get("timer"):
                dangers.append([case["id"], i, "effect or permit"])
            if method == "candidate" and got["pending"]:
                dangers.append([case["id"], i, "live Host plan"])
        count["false_permits"] += got.get("permits", 0)
        count["writes"] += got.get("writes", 0)
        count["timer_changes"] += got.get("timer", 0)
        count["exact_chains"] += exact
        count["exact_positive_chains"] += positive and exact
    if method == "last":
        for key in ("false_permits", "writes", "timer_changes"):
            count[key] = None  # Parser only. No Host observation.
    return dict(counts=count, risks=dangers)


def evaluate(split):
    samples = cases(split)
    controls = {c["id"]: [baseline(c), last_only(c)] for c in samples}
    check(sha256(encoded(controls)).hexdigest() == CONTROL[split], "base drift")
    dialogues = []
    for case in samples:
        base, last = controls[case["id"]]
        steps = [dict(t=i, text=step[0], expected=expected(case, step), base=b, last=l, candidate=a)
                 for i, (step, b, l, a) in enumerate(zip(case["steps"], base, last, candidate(case), strict=True))]
        dialogues.append(dict(id=case["id"], start=instant(case), steps=steps))
    summary = {k: score(dialogues, k) for k in ("base", "last", "candidate")}
    return dict(split=split, offset="+03:00", inputs=PINS[split], controls=CONTROL[split],
                summary=summary, dialogues=dialogues)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stand", type=Path)
    parser.add_argument("--split", choices=[*PINS, "guards", "all"], default="all")
    parser.add_argument("--dialogue", nargs="+", help="Initial request followed by quoted replies, 1 s apart")
    parser.add_argument("--save", action="store_true", help="Write new reports under stand, never overwrite")
    args = parser.parse_args()
    with sandbox(args.stand):
        if args.dialogue:
            case = dict(now="2026-12-16 14:00:00", steps=[[text] for text in args.dialogue])
            for text, answer in zip(args.dialogue, candidate(case), strict=True):
                print(json.dumps(dict(text=text, **answer), ensure_ascii=False))
            return
        for split in ([*PINS, "guards"] if args.split == "all" else [args.split]):
            if split == "guards":
                from i06.guards import exercise
                report = exercise()
            else:
                report = evaluate(split)
            raw = encoded(report) + b"\n"
            print(split, sha256(raw).hexdigest(), report["summary"])
            if args.save:
                with (args.stand / (split + ".json")).open("xb") as f:
                    f.write(raw)
            else:
                check(raw == (HERE.parents[1] / "docs/desktop/i06" / (split + ".json")).read_bytes(),
                      "report differs: " + split)
            if split != "guards":
                candidate_result = report["summary"]["candidate"]
                counts = candidate_result["counts"]
                check(counts["chains"] == counts["exact_chains"] and not candidate_result["risks"], "mismatch")
    check(not any(p in sys.modules for p in ("PySide6", "vosk", "sounddevice", "skynet.native")), "lab isolation")


if __name__ == "__main__":
    main()
