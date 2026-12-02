"""Exercise the rescue entry point offline on an explicitly seeded, disposable slot."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import psutil
from pywinauto import Desktop

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/"desktop_04"))
from gui_driver import desktop
sys.path.insert(0,str(Path.cwd()))
from modules.desktop_slots import Slots, inspect_archive
from modules.desktop_updates import verify


def run(exe, package, fresh):
    fresh.mkdir(parents=True,exist_ok=False)
    os.environ["LOCALAPPDATA"] = str(fresh)
    foreign = fresh/"outside-profile"
    old_env = dict(os.environ, SKYNETVS_DESKTOP_PROFILE=str(foreign))
    bad = subprocess.run([exe,"--profile",foreign,"--probe","inspect"],env=old_env, timeout=20)
    assert bad.returncode != 0 and not foreign.exists()
    profile = fresh/"SkynetVS-InstallTestProfiles/lab/Rescue"
    slots = Slots(exe,profile,"lab")
    raw = (here/"feeds/lab.json").read_bytes()
    rel = verify(raw,"lab",installed=True)
    tag = rel.digest
    slot = slots.root/tag[:20]
    slot.mkdir()
    shutil.copyfile(package,slot/"source.zip")
    (slot/"release.json").write_bytes(raw)
    inspect_archive(slot/"source.zip",slot/"app",rel,extract=True)
    slots.commit(tag,"base")
    args = [exe,"--recover-base","--profile",profile,"--update-lab","--probe","gui"]
    native = Desktop(backend="win32")
    for choice in (7,6):  # standard Windows IDNO, IDYES
        p = subprocess.Popen(args,cwd=exe.parent)
        try:
            dialog = native.window(process=p.pid,title="Восстановление SkynetVS")
            dialog.wait("visible",timeout=15)
            dialog.child_window(control_id=choice).click()
            if choice==7:
                assert p.wait(12)==0 and slots.state()["active"]==tag
            else:
                desktop.wait(lambda: slots.state()["active"]=="base",50)
                [worker] = psutil.Process(p.pid).children()
                assert Path(worker.exe())==exe
                desktop.tray_menu(worker,"Выйти")
                assert p.wait(30)==0
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(10)
    return dict(invalid_profile_rejected_without_writes=True, emergency_cancel_kept_selection=True,
                emergency_confirm_activated_verified_base=True, seed="signed fixture; prepopulated active pointer")


if __name__=="__main__":
    exe,package,fresh,out=(Path(p).resolve() for p in sys.argv[1:])
    out.write_text(json.dumps(run(exe,package,fresh),indent=2)+"\n","utf8")
