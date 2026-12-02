"""Frozen manager and worker, isolated LOCALAPPDATA, manager-owned stop and frozen child PID."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

import psutil


def until(fn, timeout):
    end = time.monotonic()+timeout
    while time.monotonic()<end:
        value = fn()
        if value:
            return value
        time.sleep(.06)
    raise AssertionError("timeout at "+str(fn.__code__.co_firstlineno))


def run(exe, local, model, report):
    # This harness mutates its own catalog pointer in the last two negative cases.
    # Require exclusive ownership of a brand new lab root.
    local.mkdir(parents=True,exist_ok=False)
    env = dict(os.environ,LOCALAPPDATA=str(local), SKYNETVS_DIAGNOSTIC_SYNC="0")
    profile = local/"SkynetVS-Profiles/lab"/("stt-"+uuid.uuid4().hex)
    profile.mkdir(parents=True)
    voice = profile/"desktop-voice.json"
    seed = b'{"voice":"pavel","speed":115,"volume":65}'
    voice.write_bytes(seed)
    rows=[]
    start=time.monotonic()
    imported=subprocess.run([exe,"--import-vosk",model],env=env,timeout=140)
    assert imported.returncode==0
    rows.append(dict(case="native_import",seconds=time.monotonic()-start))
    for mode in ("cancel_load","ready_restart","missing","damaged"):
        pointer=local/"SkynetVS-Models/lab/active.json"
        if mode=="missing":
            pointer.rename(pointer.with_suffix(".saved"))
        if mode=="damaged":
            pointer.write_bytes(b'{}')
        probe=profile/"desktop-qa.jsonl"
        offset=probe.stat().st_size if probe.exists() else 0
        def states():
            if not probe.exists():
                return []
            with probe.open("rb") as f:
                f.seek(offset)
                return [json.loads(line) for line in f.read().splitlines(keepends=True) if line.endswith(b"\n")]
        start=time.monotonic()
        manager=subprocess.Popen([exe,"--profile",profile,"--probe","gui"],env=env)
        process=psutil.Process(manager.pid)
        try:
            def worker_link():
                for p in process.children():
                    args=p.cmdline()
                    if "--desktop-worker" in args:
                        return p,Path(args[args.index("--desktop-worker")+1])
            worker,link=until(worker_link,20)
            ready=lambda:any(row["state"]=="Готов к команде" and row["active_input"] for row in states())
            until(ready,45)
            small_ready=time.monotonic()-start
            decoder=None
            elapsed_large=None
            if mode in {"cancel_load","ready_restart"}:
                decoder=until(lambda:next((p for p in worker.children() if "--multiprocessing-fork" in p.cmdline()),None),10)
                if mode=="cancel_load":
                    # Locate live native allocation during verification/loading.
                    until(lambda:decoder.memory_info().rss>250*1024**2,45)
                    assert states()[-1]["large_stt"]=="loading"
                else:
                    until(lambda:any(row["large_stt"]=="ready" for row in states()),130)
                    elapsed_large=time.monotonic()-start
            elif mode=="missing":
                until(lambda:any(row["large_stt"]=="absent" for row in states()),10)
            else:
                until(lambda:any(row["large_stt"].startswith("failed:") for row in states()),10)
            assert link.resolve().parent.parent==(local/"SkynetVS-Packages/lab").resolve()
            started=time.monotonic()
            (link/"stop").touch(exist_ok=False)
            rc=manager.wait(10)
            assert rc==0 and not worker.is_running() and not (decoder and decoder.is_running())
            assert voice.read_bytes()==seed
            rows.append(dict(case=mode, ready_input_s=small_ready, large_ready_s=elapsed_large,
                exit_s=time.monotonic()-started, manager_code=rc,settings_sha256=hashlib.sha256(seed).hexdigest(),
                states=list(dict.fromkeys(r.get("large_stt") for r in states()))))
            report.write_text(json.dumps(rows,indent=2),"utf8")
        finally:
            if manager.poll() is None:
                for p in reversed(process.children(recursive=True)):
                    if p.is_running():p.terminate()
                if manager.poll() is None:manager.terminate()
                manager.wait(8)
            if mode == "damaged" and pointer.with_suffix(".saved").exists():
                pointer.with_suffix(".saved").replace(pointer)


if __name__=="__main__":
    run(*[Path(p).resolve() for p in sys.argv[1:]])
