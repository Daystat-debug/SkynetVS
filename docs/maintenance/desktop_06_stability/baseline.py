"""Run against the original installed Lab 0.6.0 on an unoccupied test machine."""
import os,sys,time,json,subprocess
from pathlib import Path
import psutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop_06"))
from verify_installer import wait,desktop

def run(root,spy):
    exe=Path(os.environ["LOCALAPPDATA"])/"SkynetVS Desktop Lab/SkynetVS.exe"
    profile=Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Profiles/lab"/root.name
    assert not profile.exists()
    env=dict(os.environ,SKYNETVS_DIAGNOSTIC_SYNC="0",TTS_VOICE="ru-RU-SvetlanaNeural")
    win=Path(os.environ["SystemRoot"])
    env["PATH"]=os.pathsep.join(map(str,(win/"System32",win)))
    for key in ("VIRTUAL_ENV","PYTHONPATH","PYTHONHOME"): env.pop(key,None)
    p=subprocess.Popen([exe,"--profile",profile,"--probe","gui"],env=env)
    child=wait(lambda:next(iter(psutil.Process(p.pid).children()),None))
    w=desktop.window(child)
    w.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=60)
    start=time.monotonic()
    desktop.submit(profile,1)
    for sec in (3,12,60):
        time.sleep(max(0,start+sec-time.monotonic()))
        dump=subprocess.run([spy,"dump","--pid",str(child.pid)],capture_output=True,timeout=10)
        (root/f"stack-{sec}.txt").write_bytes(dump.stdout+dump.stderr)
        print(sec, desktop.rows(profile/"desktop-qa.jsonl")[-1]["state"],flush=True)
        if desktop.rows(profile/"desktop-qa.jsonl")[-1]["state"]=="Готов к команде":break
    desktop.tray_menu(child,"Выйти")
    now=time.monotonic()
    try:
        p.wait(42)
    except subprocess.TimeoutExpired:
        dump=subprocess.run([spy,"dump","--pid",str(child.pid)],capture_output=True,timeout=10)
        (root/"stack-exit.txt").write_bytes(dump.stdout+dump.stderr)
        assert Path(child.exe())==exe and child.ppid()==p.pid
        child.terminate();child.wait(8);p.wait(10)
    print("exit observation",time.monotonic()-now,flush=True)

if __name__=="__main__":
    run(Path(sys.argv[1]),Path(sys.argv[2]))
