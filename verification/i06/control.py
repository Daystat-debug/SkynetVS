"""Shared fixtures and two controls. The Host never receives an unbound reply."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from skynet import profile
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding

HERE = Path(__file__).resolve().parent
ZONE = timezone(timedelta(hours=3))
PINS = {
    "open": "d829b4743993657a1f7c927e42e2be7bb0f9fc754df223757dc4de2edd8c3624",
    "held": "dc32ccba873876ecb28711202bdc660f0570002410f61f838f78884bc047a5c0",
}


def cases(split):
    raw = (HERE / (split + ".json")).read_bytes()
    profile.check(sha256(raw).hexdigest() == PINS[split], "changed test set")
    return json.loads(raw)


def instant(case):
    local = datetime.fromisoformat(case.get("now", "2026-12-16 14:00:00"))
    stamp = int(local.replace(tzinfo=ZONE).timestamp())
    for delta in (0, 15, 86400, 172800):
        at = stamp + delta
        profile.check(datetime.fromtimestamp(at) == datetime.fromtimestamp(at, ZONE).replace(tzinfo=None),
                      "Host needs local UTC+03")
    return stamp


def target(epoch, body):
    return dict(local=datetime.fromtimestamp(epoch, ZONE).strftime("%Y-%m-%d %H:%M"), topic=body)


@contextmanager
def sandbox(stand):
    root = Path(stand).resolve(strict=True)
    profile.check(profile.LAB in root.parents and (root / "tmp").resolve() == root / "tmp", "stand")
    (root / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root / "tmp") as work, patch.object(profile, "LAB", Path(work)):
        yield


@contextmanager
def client(now, name=None):
    port = SimpleNamespace(language=Understanding(), skills=set(), reads=set(), generation=0,
                           dictation=None, attach=lambda _: None, uncertain=lambda: False)
    with closing(Host(name or "i06-" + profile.token(), name is None,
                      platform=port, clock=lambda: now[0])) as host:
        yield Console(host)


def observation(c):
    host = c.host
    return dict(writes=host.world.snapshot()[0], rows=len(host.read("LIST_REMINDERS")["value"]),
                permits=host.profile.db.execute("SELECT COUNT(*) FROM certainty").fetchone()[0],
                timer=host.world.reader.read().generation, pending=bool(host.pending))


def baseline(case):
    now = [instant(case)]
    nonce = ""
    rows = []
    with client(now) as c:
        for index, (text, *_) in enumerate(case["steps"]):
            if index and not nonce:
                rows.append(dict(status="inactive", reason="no initial action"))
            else:
                r = c.invoke("text", text, nonce)
                row = dict(status="reject", reason=r.get("code", r["status"]))
                if r.get("code") == "action":
                    nonce = r["nonce"]
                    t = r["preview"]["target"]
                    row.update(status="preview", until=r["until"], slot=c.host.answer_slot(nonce),
                               **target(t["deadline"], t["body"]))
                row.update(observation(c))
                rows.append(row)
            now[0] += 1
        c.invoke("cancel")
    return rows


def last_only(case):
    rows = []
    for i, (text, *_) in enumerate(case["steps"]):
        intent = Understanding().read(text, instant(case) + i)
        row = dict(status="reject" if intent.skill == "DENY" else "other", reason=intent.skill)
        if intent.skill == "CREATE_REMINDER":
            when, body = intent.value.split(" ", 1)
            row.update(status="preview", **target(int(when[1:]), body))
        rows.append(row)
    return rows
