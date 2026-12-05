"""Exercise the bit-identical installed manager and already signed active worker in a new profile."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import psutil


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def wait_worker(manager, root, previous=None):
    until=time.monotonic()+70
    while time.monotonic()<until:
        if manager.poll() is not None:
            raise RuntimeError(f"Manager exited: {manager.returncode}")
        for child in psutil.Process(manager.pid).children():
            try:
                args=child.cmdline()
                if "--desktop-worker" not in args or "--preflight" in args:
                    continue
                link=Path(args[args.index("--desktop-worker")+1])
                if link!=previous and link.resolve().is_relative_to(root) and (link/"ready").exists():
                    return child,link
            except psutil.NoSuchProcess:
                pass
        time.sleep(.1)
    raise TimeoutError("Worker did not become ready")


def exact(source,root,output):
    live=Path(os.environ["LOCALAPPDATA"])
    exe=live/"SkynetVS Desktop Lab/SkynetVS.exe"
    assert sha(exe)=="5d3e36a0646f68681ca6357ca29fd1ad6ee083b71634b05bec94ab2c97d8c43c"
    digest="c9219504700c8b7e17e3fa57fb5db96136dc3271332be0c27079262b86c4700d"
    entries=[p for p in (live/"SkynetVS-Packages/lab").glob("*/active.json")
             if json.loads(p.read_bytes())=={"active":digest,"previous":"base"}]
    if len(entries)!=1:
        raise ValueError("Expected one installed active 0.6.3 slot")
    old=entries[0].parent/digest[:20]
    root.mkdir(exist_ok=False)
    os.environ["LOCALAPPDATA"]=str(root)
    sys.path.insert(0,str(source))
    from modules.desktop_slots import Slots
    profile=root/"SkynetVS-Profiles/lab/qa"
    state=Slots(exe,profile,"lab")
    shutil.copytree(old,state.root/digest[:20])
    state.commit(digest,"base")
    program,version=state.resolve(digest)
    assert version=="0.6.3" and sha(program)==sha(old/"app/SkynetVS.exe")
    events=[]
    env=dict(os.environ,SKYNETVS_DIAGNOSTIC_SYNC="0")
    for index in range(3):
        m=subprocess.Popen([exe,"--profile",profile,"--update-lab"],env=env)
        worker,link=wait_worker(m,root)
        assert Path(worker.exe())==program
        duplicate=subprocess.run([exe,"--profile",profile,"--update-lab"],env=env,timeout=12)
        time.sleep(2)
        assert duplicate.returncode==0 and worker.is_running() and m.poll() is None
        (link/"stop").touch()
        assert m.wait(15)==0
        rows=[json.loads(line) for line in (state.root/"manager.jsonl").read_bytes().splitlines()]
        events.append(dict(cycle=index+1,second_launch_revealed_existing=True,
                           worker_exit=rows[-1]["code"],manager_exit=m.returncode,active=state.state()["active"]))
        assert rows[-1]["event"]=="worker_exited" and state.state()["active"]==digest
        output.write_text(json.dumps(dict(msi_version="0.6.5",manager_sha256=sha(exe),worker_sha256=sha(program),
            package_sha256=sha(old/"source.zip"),active_tree=json.loads((program.parent/"_internal/desktop-build.json").read_bytes())["tree"],
            cycles=events),indent=2)+"\n","utf8")


if __name__=="__main__":
    exact(*(Path(v).resolve() for v in sys.argv[1:]))
