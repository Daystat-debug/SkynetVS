"""Run against the delivered, write-denied directory. Keep only synthetic outcomes."""
from contextlib import closing
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from uuid import uuid4

BASE = "69f5b37cacfe530a65905c13071a3367d3a7bac8"


def json_rows(path):
    if not path.exists():
        return []
    return [json.loads(v) for v in path.read_bytes().splitlines() if v]


def poll(check):
    end = time.monotonic() + 40
    while time.monotonic() < end:
        if check():
            return
        time.sleep(.1)
    raise AssertionError("waiting for " + check.__name__)


def test(exe, source, tmp):
    receipt = json.loads((exe.parent / "_internal/desktop-build.json").read_bytes())
    tree = subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=source,text=True).strip()
    assert tree == receipt["tree"]
    with socket.socket() as guard:
        guard.bind(("127.0.0.1",38741))
    foreign = tmp / "foreign"
    foreign.mkdir()
    (foreign / ".env").write_text("SKYNETVS_DIAGNOSTIC_SYNC=1\nLOG_PATH=unexpected.jsonl\n")
    system = Path(os.environ["SystemRoot"])
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","WINDIR","COMSPEC","SYSTEMDRIVE","NUMBER_OF_PROCESSORS","PROCESSOR_ARCHITECTURE","PATHEXT"}}
    user, scratch = tmp / "user", tmp / "tmp"
    user.mkdir()
    scratch.mkdir()
    env.update(PATH=os.pathsep.join(map(str,[system/"System32",system,system/"System32/WindowsPowerShell/v1.0"])),
               USERPROFILE=str(user), APPDATA=str(user), LOCALAPPDATA=str(user), TMP=str(scratch), TEMP=str(scratch),
               STT_MODEL_SMALL=str(foreign/"missing"), LOG_PATH=str(foreign/"unexpected.jsonl"),
               DOCKER_HOST="tcp://127.0.0.1:1")
    a, b = tmp / "first", tmp / "second"
    results = dict(base=BASE, source=receipt["commit"], tree=tree, version=receipt["version"],
                   executable="%USERPROFILE%/Downloads/"+exe.parent.name+"/"+exe.name,
                   exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest())

    def run(profile, mode, *, sync=False):
        proc = subprocess.run([exe,"--profile",profile,"--probe",mode],cwd=foreign,
                              env=dict(env, **({"SKYNETVS_DIAGNOSTIC_SYNC":"1"} if sync else {})),
                              capture_output=True,timeout=60)
        if proc.returncode:
            # Show only a bounded error; never store the raw application log.
            raise AssertionError((mode,proc.returncode,proc.stderr.decode("utf8","replace")[-600:]))
        line = next(v for v in proc.stdout.splitlines() if v.startswith(b"DESKTOP_RESULT="))
        return json.loads(line.split(b"=",1)[1])

    # Ordinary startup with no profile selector, no fixture and no Docker CLI or receiver.
    default = user / "SkynetVS/DesktopPreview"
    log = default / "data/logs/runtime.jsonl"
    process = subprocess.Popen([exe],cwd=foreign,env=dict(env,HOTWORDS=uuid4().hex),
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        poll(lambda: b'"LOOP_READY"' in (log.read_bytes() if log.exists() else b''))
        assert process.poll() is None and not (default/"sync").exists()
    finally:
        process.terminate()
        process.wait(timeout=10)
    results["default_start"] = dict(loop_ready=True, queue_created=False, profile="%LOCALAPPDATA%/SkynetVS/DesktopPreview")

    started = time.time()
    ordinary = run(a, "reminder")
    rows = json.loads((a/"data/reminders.json").read_bytes())["reminders"]
    assert len(rows)==1 and rows[0]["text"]=="проверить сборку" and abs(rows[0]["due_at_epoch"]-started-1200)<20
    initial = run(a, "inspect")
    assert initial["reminders"]==1 and initial["queue"] is None and initial["state"]=="LEGACY"
    assert initial["root_write_denied"] and initial["resources_write_denied"]
    for field in ("resources","model","python_prefix"):
        assert Path(initial[field]).is_relative_to(exe.parent)
    origins = ordinary["origins"]
    assert not origins["outside_modules"]
    assert all(Path(path).is_relative_to(exe.parent) for path in origins["search_path"])
    from PyInstaller.archive.readers import CArchiveReader
    embedded = CArchiveReader(str(exe)).toc
    for name in origins["relative_bootstrap"]:
        assert not (foreign/name).exists() and Path(name).stem in embedded
    driver_images = [Path(p).name for p in origins["other_images"]]
    if any(n.lower() != "mpoav.dll" for n in driver_images):
        raise AssertionError(("Unclassified loaded image", driver_images))
    bundled = [p.replace("\\","/") for p in origins["bundled_images"]]
    for part in ("python312.dll","libvosk.dll","_sqlite3.pyd"):
        assert any(p.lower().endswith(part) for p in bundled), part
    results["origins"] = dict(modules=origins["module_count"], bundled_images=bundled,
                              embedded_bootstrap=origins["relative_bootstrap"], additional_system_images=driver_images,
                              nonpackage_python_files=0, root_and_resources_deny_write=True)
    assert all("недоступ" in msg for msg in initial["child_refusals"].values()) and len(initial["child_refusals"])==2
    results["children"] = initial["child_refusals"]
    run(a, "teach")
    labels=json_rows(a/"data/inbox_labeled.jsonl")
    assert len(labels)==1 and labels[0]["label"]=="GREET" and labels[0]["approved"] is True
    restarted, separate = run(a,"inspect"), run(b,"inspect")
    assert restarted["recalled"] and restarted["reminders"]==1
    assert not separate["recalled"] and separate["reminders"]==0 and not (b/"data/inbox_labeled.jsonl").exists()
    results["profile_isolation"] = dict(reminders_after_restart=[1,0],approved_greet_recalled=[True,False],
                                        confirmed_rows=1,actual_due_and_text_verified=True)

    learn=a/"data/learning"
    history=learn/"command_history.jsonl"
    before=history.read_bytes()
    marker=learn/"correction_evidence_runtime.json"
    assert (learn/"correction_evidence_runtime.lock").exists() and not marker.exists()
    assert not (learn/"correction_evidence.sqlite3").exists()
    marker.write_bytes(b'{"synthetic_fixture":"invalid"}')
    run(a,"reminder")
    assert before == history.read_bytes() and marker.read_bytes()==b'{"synthetic_fixture":"invalid"}'
    assert any(x.get("event")=="OBSERVATION_REFUSED" and x.get("reason")=="CONTROL_INVALID"
               for x in json_rows(a/"data/logs/runtime.jsonl"))
    results["invalid_control"] = dict(refused="CONTROL_INVALID", history_unchanged=True, control_preserved=True)

    # Explicit setup on a third disposable profile, never on a real user profile.
    active=tmp/"activated"
    def maintenance(*args):
        return subprocess.check_output([sys.executable,"-B","-m","tools.build_correction_memory",*args],
                                       cwd=source,env=dict(env,SKYNETVS_DESKTOP_PROFILE=str(active)),text=True)
    run(active,"reminder")
    legacy_rows = json_rows(active/"data/learning/command_history.jsonl")
    assert len(legacy_rows) == 1 and "evidence_epoch" not in legacy_rows[0]
    maintenance("--activate-evidence")
    run(active,"reminder")
    learning=active/"data/learning"
    epoch=json.loads((learning/marker.name).read_bytes())["epoch"]
    after = json_rows(learning/history.name)
    assert after[:-1] == legacy_rows and after[-1]["evidence_epoch"] == epoch
    assert "REFUSED" not in maintenance()
    assert not (a/"data/learning/correction_evidence.sqlite3").exists()
    assert (learning/"correction_evidence.sqlite3").is_file()
    results["active_fixture"] = dict(same_epoch=True, explicit_ledger_and_projection_builder_succeeded=True)

    run(b,"reminder",sync=True)
    database=b/"sync/outbox.sqlite3"
    with closing(sqlite3.connect(database)) as db:
        originals=db.execute("SELECT id,body FROM pending ORDER BY rowid").fetchall()
    assert len(originals)>=8
    project="skynet-desktop-verify-"+uuid4().hex[:12]
    compose=["docker","compose","-p",project,"-f",str(source/"server/diagnostic_sync/compose.yaml")]
    def stack(*args):
        subprocess.run([*compose,*args],check=True,stdout=subprocess.DEVNULL,
                       env=dict(os.environ,SKYNETVS_SYNC_HOST_PORT="38741"))
    def available():
        try:
            with urlopen("http://127.0.0.1:38741/v1/status",timeout=1) as r:
                return json.load(r)["stored"]==0
        except OSError:
            return False
    try:
        stack("up","-d","--build")
        poll(available)
        sync=run(b,"sync",sync=True)
        assert sync["held_on_return"] and sync["command_result"]==42 and sync["before_commit_refusals"]==2
        assert sync["stop"]["stopped"] and sync["stop"]["admitted_memory"]==2 and sync["stop"]["durable_session"]==0
        assert sync["delivered"]["confirmed"]==len(originals) and sync["delivered"]["pending"]==0
        with urlopen("http://127.0.0.1:38741/v1/events",timeout=2) as r:
            events=json.load(r)["events"]
        received={e["event_id"]:e for e in events}
        assert len(received)==len(originals) and all(received[k]==json.loads(raw) for k,raw in originals)
        results["sync"]=dict(durable_offline=len(originals), exact_events_after_restart=len(received), **sync)
    finally:
        stack("down","--volumes","--rmi","local")
    assert sorted(x.name for x in foreign.iterdir())==[".env"]
    results["foreign_cwd_unchanged"]=True
    return results


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("exe",type=Path)
    parser.add_argument("source",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="desktop-verification-") as name:
        print(json.dumps(test(args.exe.resolve(),args.source.resolve(),Path(name)),indent=2))
