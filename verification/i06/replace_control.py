"""What the two existing entry points actually do with the reference chain."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "src")]

from i06.adapter import Preview
from i06.control import ZONE, client, instant, observation, sandbox, target
from skynet.profile import check


FIRST = "Напомни завтра в девять утра позвонить Сергею"
EDITS = ("Нет, давай в десять", "И лучше послезавтра")


def measure(local):
    now = [instant({})]
    with client(now) as c:
        name = c.host.profile.path.name.removeprefix("foundation-")
        preview = Preview(c, ZONE)
        rows = []
        for i, words in enumerate((FIRST, *EDITS)):
            if local:
                r = preview.apply(preview.reply(words)) if i else preview.start(words)
                nonce = preview.base["nonce"]
                plan = target(r.plan.due.timestamp(), r.plan.topic)
                status, reason = r.status, preview.source if not i else r.reason
            else:
                result = c.invoke("text", words, nonce if i else "")
                status, reason = result["status"], result["code"]
                plan = None
                if not i:
                    nonce = result["nonce"]
                    shown = result["preview"]["target"]
                    plan = target(shown["deadline"], shown["body"])
            rows.append(dict(text=words, status=status, code=reason, plan=plan, state=observation(c)))
            now[0] += 1
        check(not c.host.pending, "no executable revision")
        old = c.invoke("approve", nonce)
        check(old["code"] == "stale" and not any(observation(c).values()), "stale approval")
    with client(now, name) as reopened:
        state = observation(reopened)
        check(not any(state.values()), "unexpected write")
    return dict(steps=rows, approval=old["code"], reopened=state)


if __name__ == "__main__":
    with sandbox(sys.argv[1]):
        print(json.dumps(dict(preview=measure(True), text=measure(False)), ensure_ascii=False, indent=2))
