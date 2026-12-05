"""Exercise normal workers without UI Automation, STT injection or touching the user's profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import psutil

def run(binary,root):
    profile=root/"SkynetVS-Profiles/lab/Default"
    env=dict(os.environ,LOCALAPPDATA=str(root),SKYNETVS_DIAGNOSTIC_SYNC="0")
    manager=subprocess.Popen([binary,"--profile",profile],env=env)
    try:
        until=time.monotonic()+60
        while time.monotonic()<until:
            for child in psutil.Process(manager.pid).children():
                args=child.cmdline()
                if "--desktop-worker" in args:
                    link=Path(args[args.index("--desktop-worker")+1])
                    if (link/"ready").exists():
                        assert link.resolve().is_relative_to(root.resolve())
                        (link/"stop").touch()
                        manager.wait(30)
                        logs=[json.loads(line) for line in (link.parent/"manager.jsonl").read_bytes().splitlines()]
                        return next(r["code"] for r in reversed(logs) if r["event"]=="worker_exited")
            time.sleep(.1)
        raise TimeoutError("Ready")
    finally:
        if manager.poll() is None:
            manager.terminate()
            manager.wait(10)

if __name__=="__main__":
    old,new,out=map(Path,sys.argv[1:])
    rows=[]
    for i in range(2):
        for label,exe in (("original",old),("fixed",new)):
            with tempfile.TemporaryDirectory() as name:
                code=run(exe,Path(name))
            rows.append(dict(build=label,repeat=i+1,worker_exit=code))
            out.write_text(json.dumps(rows,indent=2)+"\n","utf8")
            print(label,code,flush=True)
