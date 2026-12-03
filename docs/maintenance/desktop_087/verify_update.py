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


def run(args, before_successor=None, *, prior_version="0.8.6",
        prior_sha="608ca829e4773916e8c03e7d0ad53cf96b99117c63d95be96e27d16923b5559b",
        download_label="086_to_087", supplied_delta=None):
    work = args.run.resolve()
    work.mkdir(parents=True, exist_ok=False)
    os.environ.update(LOCALAPPDATA=str(work), SKYNETVS_DIAGNOSTIC_SYNC="0")
    src = args.src.resolve()
    sys.path.insert(0, str(src))
    from modules import desktop_updates as new
    from modules.desktop_slots import Slots, write_json
    from modules.desktop_installation import packages
    from modules.desktop_release import KEYS
    from zipfile import ZipFile
    old = load("prior_client", args.prior_src / "modules/desktop_updates.py")
    old.VERSION = prior_version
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

        assert prior.digest == prior_sha and prior.version == prior_version
        place = packages() / "downloads"
        place.mkdir()
        shutil.copyfile(args.prior, place / f"SkynetVS-{prior.version}-{prior.digest[:16]}.zip")
        slots.prepare(client, prior.digest, "0.6.2")
        slots.commit(prior.digest, "base")
        manager = subprocess.Popen([host,"--profile",profile,"--probe","gui"])
        link = wait_ready(prior.digest)
        target = offer(args.target)
        sidecar = lane / f"{target.digest}-{prior.digest}.delta"
        if supplied_delta is None:
            encoder.generate(args.prior,args.target,sidecar)
        else:
            assert supplied_delta.name == sidecar.name
            shutil.copyfile(supplied_delta, sidecar)
        prior_client = old.Client("lab",profile,slots.root/prior.digest[:20]/"app")
        get(download_label,prior_client)
        write_json(link/"request.json",dict(operation="install",digest=target.digest))
        link = wait_ready(target.digest)
        record("activation",slots.state())
        if before_successor:
            app = slots.root / target.digest[:20] / "app"
            successor = offer(args.successor)
            encoder.generate(args.target, args.successor, lane / f"{successor.digest}-{target.digest}.delta")
            get("successor_download", new.Client("lab", profile, app))
            verify_recording = before_successor(manager, app, profile)
            write_json(link/"request.json", dict(operation="install", digest=successor.digest))
            link = wait_ready(successor.digest)
            assert slots.state()["previous"] == target.digest
            record("active_recording_handoff", dict(slot=slots.state(), **verify_recording()))
        (link/"stop").touch()
        assert manager.wait(35)==0
    finally:
        if manager and manager.poll() is None:
            for live in slots.root.glob("run-*"):
                (live/"stop").touch()
            manager.wait(35)
        server.shutdown()
        thread.join()
        server.server_close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for name in ("run","src","prior-src","stand","prior","target"):
        parser.add_argument("--"+name,type=Path,required=True)
    run(parser.parse_args())
