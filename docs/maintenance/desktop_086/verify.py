"""Isolated Windows acceptance. Only a disposable fixture authority may sign these offers."""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import psutil
from nacl.signing import SigningKey


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run(args):
    work = args.run.resolve()
    work.mkdir(parents=True, exist_ok=False)
    os.environ.update(LOCALAPPDATA=str(work), SKYNETVS_DIAGNOSTIC_SYNC="0")
    src = args.src.resolve()
    sys.path.insert(0, str(src))
    from modules import desktop_updates as new, desktop_vosk_store as models
    from modules.desktop_slots import Slots, write_json
    from modules.desktop_installation import packages
    from modules.desktop_release import KEYS
    from modules.desktop_delta import MAGIC
    from modules import desktop_small_vosk as small
    from zipfile import ZipFile
    old = load("prior_client", args.prior_src / "modules/desktop_updates.py")
    old.VERSION = "0.8.5"
    old.PORT = new.PORT = 41863
    key = SigningKey((args.stand / "test.secret").read_bytes())
    fixture = key.verify_key.encode().hex()
    assert fixture != KEYS["lab"] and fixture in (args.stand / "manager/modules/desktop_release.py").read_text()
    KEYS["lab"] = fixture  # in this driver only; packaged executables stay byte-identical
    handler = load("feed", src / "server/desktop_updates/serve.py")
    encoder = load("encoder", src / "server/desktop_updates/make_delta.py")
    lane = work / "catalog/lab"
    lane.mkdir(parents=True)
    bodies = []
    fault = None

    class Measured(handler.Handler):
        def end_headers(self):
            super().end_headers()
            transport = self.wfile
            row = {"path": self.path.rsplit("/", 1)[-1], "bytes": 0}
            bodies.append(row)

            class Counter:
                def write(self, data):
                    n = transport.write(data)
                    row["bytes"] += n
                    return n

                def __getattr__(self, attr):
                    return getattr(transport, attr)

            self.wfile = Counter()

        def do_GET(self):
            if fault == "truncate" and self.path.endswith(".delta"):
                self.send_response(200)
                self.send_header("Content-Length", "200")
                self.end_headers()
                self.wfile.write(MAGIC)
                return
            super().do_GET()

    server = handler.CatalogServer(("127.0.0.1", new.PORT), Measured)
    server.catalog = lane.parent
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    results = {}
    def record(name, value):
        results[name] = value
        (work / "results.json").write_text(json.dumps(results, indent=2), "utf8")
        print(name, flush=True)

    def offer(archive):
        with ZipFile(archive) as z:
            build = json.loads(z.read("SkynetVS/_internal/desktop-build.json"))
        ver = build["version"].split()[-1]
        now = int(time.time())
        payload = json.dumps(dict(schema=1, product="SkynetVS-Desktop", status="accepted", channel="lab",
                             platform="windows-x64", format="onedir-zip", version=ver, tree=build["tree"],
                             size=archive.stat().st_size, sha256=sha(archive), issued=now-20, expires=now+3600)).encode()
        raw = json.dumps(dict(payload=base64.b64encode(payload).decode(), signature=key.sign(payload).signature.hex())).encode()
        shutil.copyfile(archive, lane / "package.zip")
        (lane / "release.json").write_bytes(raw)
        return new.verify(raw, "lab")

    def get(label, client):
        start = len(bodies)
        release = client.check()
        last = []
        def progress(done, total):
            last[:] = [done, total]
        path = client.download(release, progress)
        assert sha(path) == release.digest
        rows = bodies[start:]
        record(label, {"response_bodies": rows, "ui_progress_final": last,
                       "verified_sha256": release.digest})
        assert last[0] == last[1] == rows[-1]["bytes"]
        return path

    def rejected(label, call):
        try:
            call()
        except (new.Refused, old.Refused) as exc:
            assert not list((packages() / "downloads").glob("*.part"))
            record(label, {"reason": str(exc), "partial_files": 0})
        else:
            raise AssertionError(label)

    def wait_ready(digest):
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            if manager.poll() is not None:
                raise RuntimeError(f"manager exited {manager.returncode}")
            if slots.state()["active"] == digest:
                for link in slots.root.glob("run-*"):
                    if (link / "ready").exists() and not (link / "stop").exists():
                        for child in psutil.Process(manager.pid).children():
                            if Path(child.exe()) == slots.root / digest[:20] / "app/SkynetVS.exe":
                                return link
            time.sleep(.15)
        raise TimeoutError((digest, slots.state()))

    manager = None
    try:
        # Keep the application, model store, and all test data on the lab drive.
        host_folder = work / "manager"
        shutil.copytree(args.stand / "manager-build/dist/SkynetVS", host_folder)
        host = host_folder / "SkynetVS.exe"
        profile = work / "SkynetVS-Profiles/lab/qa"
        slots = Slots(host, profile, "lab")
        client = new.Client("lab", profile, host_folder)
        prior = offer(args.prior)
        assert prior.digest == "872926d4fbda03ee1798cd77e79c73ed667050196821e2b27d20c4f7dca4115f"
        place = packages() / "downloads"
        place.mkdir()
        shutil.copyfile(args.prior, place / f"SkynetVS-{prior.version}-{prior.digest[:16]}.zip")
        slots.prepare(client, prior.digest, "0.6.2")
        slots.commit(prior.digest, "base")
        old_app = slots.root / prior.digest[:20] / "app"
        for probe in ("teach", "reminder"):
            subprocess.run([old_app / "SkynetVS.exe", "--profile", profile, "--probe", probe], check=True, timeout=100)
        prefs = profile / "desktop-voice.json"
        prefs.write_bytes(b'{"voice":"pavel","volume":65,"speed":115}')
        subprocess.run([old_app / "SkynetVS.exe", "--import-vosk", args.large], check=True, timeout=180)
        model_dir = models.selected()
        model_stamp = {p.relative_to(model_dir): p.stat().st_mtime_ns for p in model_dir.rglob("*") if p.is_file()}
        memory = profile/"data/inbox_labeled.jsonl"
        tracked = [prefs, profile/"data/reminders.json", memory]
        assert any(json.loads(line).get("approved") for line in memory.read_text("utf8").splitlines())
        fingerprints = {p: sha(p) for p in tracked}
        def preserved():
            assert all(sha(p) == digest for p, digest in fingerprints.items())
            assert models.selected() == model_dir and all((model_dir / p).stat().st_mtime_ns == stamp for p, stamp in model_stamp.items())

        manager = subprocess.Popen([host, "--profile", profile, "--probe", "gui"])
        link = wait_ready(prior.digest)
        assert not small.location().exists()
        target = offer(args.target)
        with ZipFile(args.target) as z:
            assert not any("/model_small/" in n or "/model_large/" in n for n in z.namelist())
        get("085_to_086_legacy_full", old.Client("lab", profile, old_app))
        write_json(link/"request.json", dict(operation="install", digest=target.digest))
        link = wait_ready(target.digest)
        assert slots.state()["previous"] == prior.digest
        preserved()
        small.verify(small.location())
        assert not any(r["path"].startswith("model-") for r in bodies)
        record("model_migration", {"verified_pinned_files":len(small.FILES), "model_requests":0,
                                   "vosk_models_in_app_zip":0})
        record("086_activated", {"slot":slots.state(), "profile_files": [p.name for p in tracked],
                                  "model_files_verified":len(model_stamp), "manager_exe_sha256":sha(host)})
        client = new.Client("lab", profile, slots.root / target.digest[:20] / "app")
        successor = offer(args.next)
        sidecar = lane / f"{successor.digest}-{target.digest}.delta"
        get("missing_delta_full_fallback", client)
        reused = encoder.generate(args.target, args.next, sidecar)
        get("086_to_test_successor_delta", client)
        # Drive the actual Qt controls against the same isolated catalog and installed slot.
        from PySide6.QtWidgets import QApplication
        from modules.desktop_update_panel import UpdatePanel
        from types import SimpleNamespace
        app = QApplication.instance() or QApplication([])
        panel = UpdatePanel(SimpleNamespace(profile=profile), True, None)
        panel.client = client
        readings = []
        panel.progressed.connect(lambda done, total: readings.append([done,total]))
        for button in (panel.check_button, panel.download_button):
            button.click()
            deadline = time.monotonic() + 90
            while not panel.check_button.isEnabled() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.005)
            assert panel.check_button.isEnabled(), panel.message.text()
        assert panel.verified == successor and readings[-1] == [sidecar.stat().st_size]*2
        record("qt_bytes", {"message":panel.message.text().splitlines()[0],
                            "final":readings[-1], "progress_signals":len(readings)})
        panel.close()
        assert sidecar.stat().st_size < successor.size and reused > 0
        record("delta", {"copied_bytes":reused, "wire_bytes":sidecar.stat().st_size, "sha256":sha(sidecar)})
        good = place / f"SkynetVS-{successor.version}-{successor.digest[:16]}.zip"
        good.unlink()
        fault = "truncate"
        rejected("interrupted", lambda: client.download(successor))
        assert not good.exists()
        fault = None
        client = new.Client("lab", profile, client.install)
        with sidecar.open("r+b") as f:
            f.seek(-1, 2)
            v = f.read(1)[0]
            f.seek(-1, 2)
            f.write(bytes([v ^ 1]))
        rejected("corrupt_delta", lambda: client.download(successor))
        assert not good.exists()
        get("explicit_retry_full", client)
        envelope = json.loads((lane/"release.json").read_bytes())
        envelope["signature"] = "00"*64
        (lane/"release.json").write_text(json.dumps(envelope))
        before = len(bodies)
        rejected("invalid_signature", lambda: client.download(successor))
        assert [r["path"] for r in bodies[before:]] == ["release.json"]
        assert slots.state()["active"] == target.digest
        write_json(link/"request.json", dict(operation="rollback", digest=None))
        link = wait_ready(prior.digest)
        preserved()
        record("rollback", {"slot":slots.state(), "profile_and_model_preserved":True})
        (link / "stop").touch()
        assert manager.wait(30) == 0
        manager = None
        # The channel's transport cache is disposable; the two immutable slots remain.
        stale = place / ".download-abcd1234.part"
        stale.touch()
        stamp = time.time() - 32*86400
        old_cache = place / f"SkynetVS-{prior.version}-{prior.digest[:16]}.zip"
        fresh = place / ".download-xyz98765.part"
        fresh.touch()
        foreign = place / "personal.zip"
        foreign.touch()
        for p in (stale, old_cache):
            os.utime(p, (stamp, stamp))
        new.prune_downloads(place, successor)
        assert fresh.exists() and foreign.exists() and good.exists() and not (stale.exists() or old_cache.exists())
        assert all((slots.root / d[:20] / "source.zip").is_file() for d in (prior.digest, target.digest))
        if args.ui_fixture:
            from packaged_ui import exercise
            fixture = offer(args.ui_fixture)
            get("seed_ui_fixture", old.Client("lab", profile, host_folder))
            slots.prepare(client, fixture.digest, prior.version)
            slots.commit(fixture.digest, prior.digest)
            successor = offer(args.next)
            ui_delta = lane / f"{successor.digest}-{fixture.digest}.delta"
            encoder.generate(args.ui_fixture, args.next, ui_delta)
            manager = subprocess.Popen([host, "--profile", profile, "--probe", "gui"])
            start = len(bodies)
            link, ui_result = exercise(manager, slots, fixture, successor, wait_ready, ui_delta.stat().st_size)
            rows = bodies[start:]
            assert not any(row["path"].endswith(".zip") for row in rows)
            assert [row["bytes"] for row in rows if row["path"].endswith(".delta")] == [ui_delta.stat().st_size]
            record("packaged_ui", dict(ui_result, response_bodies=rows))
            (link / "stop").touch()
            assert manager.wait(30) == 0
            manager = None
            preserved()
        # Empty model store on a second profile root. Obtain small data separately once.
        os.environ["LOCALAPPDATA"] = str(work / "fresh")
        shutil.copyfile(args.model, lane / small.RESOURCE)
        model_client = new.Client("lab", work/"fresh/profile", host_folder)
        start = len(bodies)
        dest = small.ensure([], lambda p: small.fetch_model(model_client, p))
        small.ensure([], lambda _: (_ for _ in ()).throw(AssertionError("second fetch")))
        small.verify(dest)
        assert [r["path"] for r in bodies[start:]] == [small.RESOURCE]
        record("independent_model", {"bytes_once":bodies[-1]["bytes"],"second_fetch":0,
                                     "large_absent":not (models.store()/"active.json").exists()})
        record("cache_cleanup", {"expired_files_removed":2,"slots_preserved":2,"unknown_and_recent_preserved":True})
    finally:
        if manager and manager.poll() is None:
            for child in psutil.Process(manager.pid).children(recursive=True)[::-1]:
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            manager.terminate()
            manager.wait(10)
        server.shutdown()
        thread.join()
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("src", "prior-src", "stand", "prior", "target", "next", "large", "model", "run"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--ui-fixture", type=Path)
    run(parser.parse_args())

