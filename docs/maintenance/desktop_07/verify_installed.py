"""Destructive service operations are restricted to the named QA Compose project."""
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from contextlib import closing

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "desktop_06_stability"))
from verify_speech import EXE, Run, wait

ROOT = HERE.parents[2]
QA = "skynetvs-qa07"
CONFIG = ROOT / "server/local/compose.yaml"
DELIVERY = json.loads((HERE.parent / "desktop_06_stability/delivery.json").read_bytes())
PACKAGE = DELIVERY["lab_package_sha256"]


def compose(*args):
    return subprocess.check_output(["docker", "compose", "-p", QA, "-f", str(CONFIG), *args], text=True).strip()


def request(port, path, *, hash_body=False, method="GET"):
    with closing(HTTPConnection("127.0.0.1", port, timeout=12)) as conn:
        conn.request(method, path)
        with conn.getresponse() as reply:
            data = hashlib.file_digest(reply, "sha256").hexdigest() if hash_body else reply.read()
            return reply.status, data


def events():
    status, body = request(38741, "/v1/events")
    assert status == 200
    return {row["event_id"]: row for row in json.loads(body)["events"]}


def status():
    code, raw = request(38741, "/v1/status")
    assert code == 200
    return json.loads(raw)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def queued(profile):
    db = profile / "sync/outbox.sqlite3"
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        return {key: json.loads(raw) for key, raw in conn.execute("select id,body from pending")}


def state():
    ids = {s: compose("ps", "-q", s) for s in ("diagnostics", "updates")}
    for service, cid in ids.items():
        doc, = json.loads(subprocess.check_output(["docker", "inspect", cid]))
        assert doc["Config"]["Labels"]["com.docker.compose.project"] == QA
        assert doc["State"]["Health"]["Status"] == "healthy"
        port = 38741 if service == "diagnostics" else 38742
        assert doc["NetworkSettings"]["Ports"] == {"8080/tcp": [dict(HostIp="127.0.0.1", HostPort=str(port))]}
    stats = status()
    bodies = events()
    assert len(bodies) == stats["stored"] < 100
    code, manifest = request(38742, "/v1/lab/release.json")
    assert code == 200
    assert manifest == (HERE.parent / "desktop_06_stability/feeds/lab.json").read_bytes()
    code, archive = request(38742, "/v1/lab/" + PACKAGE + ".zip", hash_body=True)
    assert code == 200 and archive == PACKAGE
    fingerprint = hashlib.sha256(json.dumps(bodies, sort_keys=True).encode()).hexdigest()
    return dict(containers=ids, stats=stats, events_sha256=fingerprint,
                manifest_sha256=hashlib.sha256(manifest).hexdigest(), archive_sha256=archive)


def run():
    assert not sys.flags.optimize
    if not os.environ.get("SKYNETVS_CATALOG"):
        raise ValueError("Set the isolated QA catalog path used to start the QA stack")
    assert digest(EXE) == DELIVERY["lab_exe_sha256"]
    assert status()["stored"] == 0, "Start with a fresh QA volume"
    initial = state()
    paths = [(38741, "/v1/lab/release.json", "GET", 404),
             (38742, "/v1/events", "POST", 501),
             (38742, "/v1/preview/release.json", "GET", 404)]
    for port, path, method, expected in paths:
        assert request(port, path, method=method)[0] == expected
    compose("stop", "diagnostics")
    try:
        try:
            request(38741, "/v1/status")
        except OSError:
            pass
        else:
            raise AssertionError("Receiver still reachable")
        r = Run(dict(SKYNETVS_DIAGNOSTIC_SYNC="1", TTS_VOICE="offline-test"))
        try:
            r.submit(1)
            r.returned(1)
            w = r.window
            w.child_window(title="Проверить обновления", control_type="Button").invoke()
            w.child_window(title_re=r"Доступна версия 0\.6\.3.*", control_type="Text").wait("visible", timeout=20)
            cache = Path(os.environ["LOCALAPPDATA"]) / "SkynetVS-Packages/lab/downloads"
            target = cache / ("SkynetVS-0.6.3-" + PACKAGE[:16] + ".zip")
            previous = target.stat().st_mtime_ns if target.exists() else None
            w.child_window(title="Скачать пакет", control_type="Button").invoke()
            w.child_window(title_re=r"Пакет 0\.6\.3 проверен.*", control_type="Text").wait("visible", timeout=100)
            assert target.stat().st_mtime_ns != previous
            downloaded = digest(target)
            assert downloaded == PACKAGE
            backlog = queued(r.profile)
            assert any(row["event"] == "COMMAND_RETURNED" for row in backlog.values())
            start = time.monotonic()
            compose("up", "-d", "diagnostics")
            wait(lambda: not queued(r.profile), 45)
            drain = round(time.monotonic() - start, 3)
            received = events()
            assert all(received.get(key) == row for key, row in backlog.items())
            compose("stop", "updates")
            before = len(received)
            r.submit(2)
            r.returned(2)
            wait(lambda: not queued(r.profile) and len(events()) > before, 40)
            extra_events = len(events()) - before
            assert len(r.reminders()) == 1
            r.exit()
        finally:
            r.cleanup()
    finally:
        compose("up", "-d", "--wait")
    before = state()
    compose("restart")
    compose("up", "-d", "--wait")
    restarted = state()
    assert restarted == before
    compose("up", "-d", "--force-recreate", "--wait")
    recreated = state()
    assert all(before["containers"][s] != recreated["containers"][s] for s in before["containers"])
    assert all(recreated[k] == v for k, v in before.items() if k != "containers")
    return dict(installed_exe_sha256=digest(EXE), verified_lab_download_sha256=downloaded,
                offline_events=len(backlog), exact_ids_and_bodies_recovered=len(backlog),
                drain_from_start_request_s=drain, pending_after_ack=0,
                diagnostic_events_with_updates_stopped=extra_events,
                created_reminders=1, initial=initial, before_restart=before,
                restarted=restarted, recreated=recreated,
                negative_http=[[p, path, method, code] for p, path, method, code in paths])


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(run(), indent=2) + "\n", "utf8")
