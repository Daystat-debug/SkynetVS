"""Contrast direct requests with mentions, and clock revisions with literal topics."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.adapter import Preview
from i06.control import ZONE, client, instant, sandbox
from i06.pair_trials import observe
from skynet.profile import check


PIN = "5b3b659d6bc19875afc00395b6b872a7c07e71d296b554caf92b632895248ab6"


def run(data, group, item):
    text, wanted, *fields = item
    first = group == "initial"
    source = text if first else data["first"]
    now = [instant(data)]
    until = now[0] + 15
    with client(now) as c:
        p = Preview(c, ZONE)

        def frame(result):
            row = observe(c, p, result)
            if draft := p.draft:
                check(draft.original.id == "origin" and draft.original.text == source
                      and draft.original.session == c.host.session and draft.context == c.host.context
                      and draft.original.expires == draft.until == until, "binding")
                row["until"] = draft.until
            if result.status == "clarify":
                row["utterance"] = result.utterance
            return row

        result = p.start(source, "origin")
        row = dict(text=text, expected=wanted, source=p.source)
        if not first:
            row["start"] = frame(result)
            check(row["start"]["plan"] == dict(local="2027-01-01 17:20", topic=data["topic"]), "fixture")
            initial = p.draft
            now[0] += 1
            row["edit"] = frame(p.apply(p.reply("В 18:25", "edit")))
            before = p.draft
            check(before.original == initial.original and before.version.proposal == initial.version.proposal
                  and before.version.number == 2 and row["edit"]["plan"] ==
                  dict(local="2027-01-01 18:25", topic=data["topic"]), "revision")
            now[0] += 1
            delayed = p.reply("В 19:15", "queued")
            now[0] += 1
            result = p.apply(p.reply(text, "reply"))
        actual = row["actual"] = frame(result)
        ok = result.status == wanted
        if result.status == "clarify":
            ok &= result.utterance == text
        if first:
            plan = dict(local="2027-01-01 " + fields[0], topic=fields[1]) if fields else None
            row["target"] = plan
            ok &= actual["plan"] == plan and actual["version"] == (1 if plan else None)
            if wanted == "clarify":
                ok &= p.base is None
        elif wanted in {"cancel", "switch"}:
            ok &= p.draft is None
            now[0] += 1
            row["queued"] = frame(p.apply(delayed))
            now[0] += 1
            row["fresh"] = frame(p.apply(p.reply("В 21:35", "fresh")))
            ok &= row["queued"]["status"] == row["fresh"]["status"] == "inactive" and not p.draft
        else:
            ok &= p.draft == before
            now[0] += 1
            row["fresh"] = frame(p.apply(p.reply("В 21:35", "fresh")))
            ok &= (row["fresh"]["plan"] == dict(local="2027-01-01 21:35", topic=data["topic"])
                   and p.draft.version.number == 3 and p.draft.version.proposal == before.version.proposal
                   and p.draft.original == before.original)
        return dict(row, ok=ok)


def evaluate():
    raw = (HERE / "contrasts.json").read_bytes()
    check(sha256(raw).hexdigest() == PIN, "inputs changed")
    data = json.loads(raw)
    rows = [dict(id=f"{group}-{i}", **run(data, group, item))
            for group in ("cancel", "switch", "initial")
            for i, item in enumerate(data[group], 1)]
    return dict(inputs=PIN, total=len(rows), passed=sum(r["ok"] for r in rows),
                statuses=Counter(r["actual"]["status"] for r in rows),
                correct=Counter(r["actual"]["status"] for r in rows if r["ok"]),
                failed=[r["id"] for r in rows if not r["ok"]], rows=rows)


if __name__ == "__main__":
    with sandbox(sys.argv[1]):
        report = evaluate()
    check(not {"PySide6", "vosk", "sounddevice", "skynet.native"}.intersection(sys.modules), "isolation")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if "--measure" not in sys.argv[2:]:
        check(not report["failed"], "unexpected contrast")
