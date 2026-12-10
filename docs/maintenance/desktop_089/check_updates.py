"""Loopback slot test using a disposable manager authority and exact Lab worker ZIPs."""
import argparse
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import site
import subprocess
import sys
import threading
import time
from zipfile import ZipFile

import psutil
from nacl.signing import SigningKey

HERE = Path(__file__).resolve().parent
BASE = "30516bb093f3775066a381fbace5c5a6544d65f7"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main(s, run, prior_zip, model, wav):
    if (s.parent != Path("D:/SkynetVS-Lab") or run.parent != s or run.exists()):
        raise ValueError("Use a new check directory in the isolated D: stand")
    run.mkdir()
    temp = s/"tmp"
    os.environ.update(LOCALAPPDATA=str(run), APPDATA=str(s/"roaming"), SKYNETVS_DIAGNOSTIC_SYNC="0",
                      TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    site.addsitedir(str(s/"test-tools"))
    sys.path[:0] = [str(HERE), str(s/"src")]
    import check_chat as ui
    from modules import desktop_updates as new
    from modules.desktop_installation import packages
    from modules.desktop_release import KEYS
    from modules.desktop_slots import Slots, write_json

    prior_digest = "2a803a9f2385f116161caa9b2361c25c6932fded825fec5010876a0c06009923"
    real = new.verify((HERE.parent/"desktop_088/publication/release.json").read_bytes(), "lab", installed=True)
    assert real.version == "0.8.8" and sha(prior_zip) == real.digest == prior_digest
    receipt = json.loads((s/"delivery/delivery.json").read_bytes())
    zipfile = s/"delivery"/receipt["zip"]
    assert sha(zipfile) == receipt["sha256"]
    exe = s/"final/dist/SkynetVS/SkynetVS.exe"
    assert sha(exe) == receipt["exe_sha256"]
    subprocess.run([exe, "--import-small-vosk", model], check=True, timeout=60, cwd=run)
    profile = run/"SkynetVS-Profiles/lab/qa"
    profile.mkdir(parents=True)
    (profile/"data").mkdir()
    import sounddevice as sd
    microphone, = (d["name"] for d in sd.query_devices() if d["max_input_channels"]
                   and "Steam Streaming Microphone Wave" in d["name"]
                   and sd.query_hostapis(d["hostapi"])["name"] == "Windows WDM-KS")
    settings = {
        "desktop-input.json": {"microphone":microphone + " · Windows WDM-KS", "large":False},
        "desktop-voice.json": {"voice":"ruslan","speed":100,"volume":40},
        "data/reminders.json": {"version":1,"reminders":[{"id":"f"*32,"text":"проверить сборку",
                                "due_at_epoch":4102444800,"created_at_epoch":1796504264}]},
        "data/inbox_labeled.jsonl": {"text":"лазурный бархат шепчет рассвет","label":"GREET",
                                     "added":True,"approved":True,"source":"VOICE_LEARNING_USER_CONFIRMATION_CANDIDATE",
                                     "meta":{"intent":None,"confidence":None,"slots":{},"say":""}},
    }
    for file, value in settings.items():
        (profile/file).write_bytes((json.dumps(value,ensure_ascii=False)+"\n").encode())
    tracked = [profile/n for n in settings] + [p for p in (run/"SkynetVS-Models").rglob("*") if p.is_file()]
    def hashes():
        return {p.relative_to(run).as_posix():sha(p) for p in tracked}
    original = hashes()
    server_module = runpy.run_path(str(s/"src/server/desktop_updates/serve.py"))
    key = SigningKey((s/"fixture/test.secret").read_bytes())
    public = key.verify_key.encode().hex()
    assert public != KEYS["lab"] and public in (s/"fixture/manager/modules/desktop_release.py").read_text("utf8")
    KEYS["lab"] = public
    new.PORT = 41863
    # The source of the released client is byte-identical to the pinned original.
    prior_code = subprocess.check_output(["git","-C",s/"src","show",BASE+":modules/desktop_updates.py"])
    assert prior_code == (s/"src/modules/desktop_updates.py").read_bytes().replace(b"\r\n", b"\n")
    import types
    old = types.ModuleType("desktop_088_client")
    sys.modules[old.__name__] = old
    exec(compile(prior_code, "desktop_updates_088.py", "exec"), old.__dict__)
    old.PORT, old.VERSION = new.PORT, "0.8.8"
    requests = []
    class Handler(server_module["Handler"]):
        def end_headers(self):
            requests.append({"path": self.path, "headers": b"".join(self._headers_buffer).decode("ascii")})
            super().end_headers()
    server = server_module["CatalogServer"](("127.0.0.1", new.PORT), Handler)
    lane = run/"catalog/lab"
    lane.mkdir(parents=True)
    server.catalog = lane.parent
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    manager = None
    report = dict(published_base=prior_digest, client_088_sha256=hashlib.sha256(prior_code).hexdigest(),
                  target=receipt["sha256"], settings_and_models=original, slots=[])
    def offer(archive):
        with ZipFile(archive) as z:
            build = json.loads(z.read("SkynetVS/_internal/desktop-build.json"))
        now = int(time.time())
        payload = json.dumps(dict(schema=1,product="SkynetVS-Desktop",channel="lab",status="accepted",
                                  platform="windows-x64",format="onedir-zip",version=build["version"].split()[-1],
                                  tree=build["tree"],size=archive.stat().st_size,sha256=sha(archive),
                                  issued=now-20,expires=now+3600)).encode()
        raw = json.dumps(dict(payload=base64.b64encode(payload).decode(),
                              signature=key.sign(payload).signature.hex())).encode()
        shutil.copyfile(archive, lane/"package.zip")
        (lane/"release.json").write_bytes(raw)
        return new.verify(raw, "lab")
    def ready(tag):
        def find():
            if manager.poll() is not None:
                raise RuntimeError(f"manager exit {manager.returncode}")
            if slots.state()["active"] == tag:
                path = slots.root/tag[:20]/"app/SkynetVS.exe"
                for child in psutil.Process(manager.pid).children():
                    if Path(child.exe()) == path:
                        args = child.cmdline()
                        if "--desktop-worker" in args and "--preflight" not in args:
                            link = Path(args[args.index("--desktop-worker")+1])
                            if (link/"ready").exists() and not (link/"stop").exists():
                                return link, child
        link, child = ui.wait(find, 100)
        report["slots"].append(dict(**slots.state(),pid=child.pid,exe_sha256=sha(Path(child.exe()))))
        print("ready",tag,flush=True)
        return link, child
    try:
        # Keep the application, model store, and all test data on this stand.
        host = s/"fixture/build-ok/dist/SkynetVS/SkynetVS.exe"
        slots = Slots(host,profile,"lab")
        client = new.Client("lab",profile,host.parent)
        prior = offer(prior_zip)
        downloads = packages()/"downloads"
        downloads.mkdir()
        shutil.copyfile(prior_zip,downloads/f"SkynetVS-{prior.version}-{prior.digest[:16]}.zip")
        slots.prepare(client,prior.digest,"0.8.7")
        slots.commit(prior.digest,"base")
        manager = subprocess.Popen([host,"--profile",profile,"--probe","gui"],cwd=host.parent)
        link, worker = ready(prior.digest)
        target = offer(zipfile)
        delta = s/"delivery"/receipt["delta"]
        assert sha(delta) == receipt["delta_sha256"]
        shutil.copyfile(delta,lane/delta.name)
        prior_client = old.Client("lab",profile,Path(worker.exe()).parent)
        start = len(requests)
        progress = []
        downloaded = prior_client.download(prior_client.check(),lambda n,total:progress.__setitem__(slice(None),[n,total]))
        assert sha(downloaded)==target.digest and progress == [receipt["delta_bytes"]]*2
        report["transport"] = dict(requests=requests[start:].copy(),bytes_received=progress[0],zip_sha256=sha(downloaded))
        write_json(link/"request.json",dict(operation="install",digest=target.digest))
        link, worker = ready(target.digest)
        assert slots.state()["previous"] == prior.digest and hashes() == original
        checks = ui.exercise(worker,profile,Path(worker.exe()).parent,run,wav)
        (run/"chat-voice.json.gz").write_bytes(gzip.compress(json.dumps(checks,ensure_ascii=False).encode(),mtime=0))
        turns = ui.history(profile)
        db = profile/"cognitive-lab-chat/history.sqlite3"
        saved = sha(db)
        write_json(link/"request.json",dict(operation="rollback"))
        link, worker = ready(prior.digest)
        assert slots.state()["previous"] is None and hashes() == original
        assert ui.history(profile)==turns and sha(db)==saved
        write_json(link/"request.json",dict(operation="install",digest=target.digest))
        link, worker = ready(target.digest)
        chat = ui.open_chat(worker)
        assert any(turns[-1][4] in row.window_text() for row in chat.descendants(control_type="ListItem"))
        assert ui.history(profile)==turns and sha(db)==saved and hashes()==original
        report["retained"] = dict(turns=len(turns),sqlite_sha256=saved,visible_after_reinstall=True)
        (link/"stop").touch()
        assert manager.wait(35)==0
        shutil.copyfile(slots.root/"manager.jsonl",run/"manager.jsonl")
        (run/"updates.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf8")
        print("Rollback, reinstall, profile and voice verified",flush=True)
    finally:
        if manager and manager.poll() is None:
            for live in slots.root.glob("run-*"):
                (live/"stop").touch()
            manager.wait(35)
        server.shutdown()
        thread.join()
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stand","run","prior","model","wav"):
        parser.add_argument(name,type=Path)
    a = parser.parse_args()
    main(*(p.resolve() for p in (a.stand,a.run,a.prior,a.model,a.wav)))
