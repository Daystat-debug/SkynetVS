"""Paired regressions for I06. The reviewer driver and its assertions remain separate."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(ROOT / "src")]

from i06.adapter import Preview
from i06.control import ZONE, client, instant, observation, sandbox, target
from skynet.profile import check


PIN = "38512b4df618b963211fa226e216cebb2eb67ce3066408d50222573f96339531"


def observe(c, p, r):
    state = observation(c)
    check(not any(state.values()), "unrequested authority or effect")
    plan = target(r.plan.due.timestamp(), r.plan.topic) if r.plan else None
    if r.plan:
        check(p.draft and p.draft.plan == r.plan, "display differs from state")
    return dict(status=r.status, plan=plan, version=p.draft.version.number if p.draft else None, db=state)


def run(data, family, example):
    text, status, *fields = example
    expected = dict(status=status, plan=None)
    first = family == "boundary"
    if fields:
        expected["plan"] = dict(local=fields[0], topic=fields[1] if first else data["topic"])
    now = [instant(data)]
    with client(now) as c:
        p = Preview(c, ZONE)
        source = text if first else data["first"]
        r = p.start(source, "source")
        if not first:
            before = p.draft
            check(r.status == "preview" and before.plan.topic == data["topic"], "fixture")
            check(not any(observation(c).values()), "fixture effect")
            now[0] += 1
            delayed = p.reply("В 16:22", "earlier")
            now[0] += 1
            event = p.reply(text, "edit")
            r = p.apply(event)
        actual = observe(c, p, r)
        matches = (actual["status"], actual["plan"]) == (status, expected["plan"])
        row = dict(text=text, expected=expected, actual=actual)
        if p.draft:
            d = p.draft
            check(d.original.text == source and d.original.id == "source"
                  and d.until == d.original.expires == instant(data) + 15 and d.context == c.host.context,
                  "origin or limit changed")
            if not first:
                check(d.original == before.original and d.version.proposal == before.version.proposal
                      and d.version.number == before.version.number + int(r.status == "preview"), "version")
                if r.status != "preview":
                    check(d == before, "silent edit")
        if first and r.status == "clarify":
            row["kept_input"] = getattr(r, "utterance", None) == text
            matches &= row["kept_input"] and not p.draft
        if status in {"cancel", "switch"}:
            now[0] += 1
            row["delayed"] = observe(c, p, p.apply(delayed))
            row["next"] = observe(c, p, p.apply(p.reply("В 19:45", "next")))
            matches &= not p.draft and row["delayed"]["status"] == row["next"]["status"] == "inactive"
        elif not first:
            after = p.draft
            row["replay"] = observe(c, p, p.apply(event))
            check(after == p.draft and not row["replay"]["plan"], "event replay")
            matches &= bool(p.draft)
        return dict(row, ok=matches)


def sequence():
    now = [instant({"now": "2026-12-30 14:00:00"})]
    with client(now) as c:
        p = Preview(c, ZONE)
        r = p.start("Напомни завтра в 23:40 сдать отчёт", "first")
        expected = ["2026-12-31 23:40", "2027-01-01 00:10", "2026-12-31 00:10", "2026-12-31 01:10"]
        frames = [observe(c, p, r)]
        origin = p.draft
        for i, words in enumerate(("На полчаса позже", "Завтра", "Перенеси на час")):
            now[0] += 1
            reply = p.reply(words, "step-" + str(i))
            frames.append(dict(observe(c, p, p.apply(reply)), text=words))
            check(p.draft.original == origin.original and p.draft.until == origin.until
                  and p.draft.version.proposal == origin.version.proposal, "lost binding")
            check(p.apply(reply).status == "reject", "replay")
        exact = all(f["plan"] == dict(local=t, topic="сдать отчёт") and f["version"] == i
                    for i, (f, t) in enumerate(zip(frames, expected, strict=True), 1))
        now[0] = origin.until
        check(p.apply(p.reply("На час позже")).status == "inactive" and not p.draft, "deadline")
        check(not any(observation(c).values()), "effect")
        return dict(frames=frames, expected=expected, exact=exact, expired=True)


def evaluate():
    raw = (HERE / "pairs.json").read_bytes()
    check(sha256(raw).hexdigest() == PIN, "inputs changed")
    data = json.loads(raw)
    rows = [dict(id=f"{family}-{n}", **run(data, family, item))
            for family in ("cancel", "switch", "shift", "boundary")
            for n, item in enumerate(data[family], 1)]
    counts = Counter(row["actual"]["status"] for row in rows)
    right = Counter(row["actual"]["status"] for row in rows if row["ok"])
    wrong = [row["id"] for row in rows if row["actual"]["plan"] and not row["ok"]]
    return dict(inputs=PIN, total=len(rows), passed=sum(right.values()), statuses=counts,
                correct=right, wrong_previews=wrong, sequence=sequence(), rows=rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stand", type=Path)
    parser.add_argument("--save", action="store_true", help="Record a measurement, including any errors")
    args = parser.parse_args()
    with sandbox(args.stand):
        report = evaluate()
    raw = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode()
    print(sha256(raw).hexdigest(), {k: v for k, v in report.items() if k not in ("rows", "sequence")})
    print("sequence exact", report["sequence"]["exact"])
    if args.save:
        with (args.stand / "pairs.json").open("xb") as f:
            f.write(raw)
    else:
        check(raw == (ROOT / "docs/desktop/i06/recheck/pairs.json").read_bytes(), "drift")
        check(report["passed"] == report["total"] and report["sequence"]["exact"], "mismatch")
    check(not {"PySide6", "vosk", "sounddevice", "skynet.native"}.intersection(sys.modules), "isolation")


if __name__ == "__main__":
    main()
