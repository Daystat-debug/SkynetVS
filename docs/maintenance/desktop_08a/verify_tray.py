"""Exercise the actual tray command during suspended playback on an isolated profile."""
import json
import os
from pathlib import Path
import sys
import tempfile

import psutil
from verify_candidate import qa


def run():
    r = qa.Run({})
    try:
        r.skip(1)
        menu = qa.desktop.UI.window(process=r.worker.pid, class_name="QMenu")
        qa.desktop.tray_item().click_input(button="right")
        menu.wait("visible",timeout=6)
        item = menu.child_window(title="Выйти",control_type="MenuItem").wrapper_object()
        r.submit(2)
        children = r.mark("piper_playback")
        player = next(p for p in children if "--play-wave" in p.cmdline())
        player.suspend()
        seconds = r.exit(item)
        assert any(p.get("phase")=="piper_playback" and p.get("outcome")=="cancelled" for p in r.phases())
        assert len(r.reminders())==1 and not player.is_running()
        return dict(tray_exit_s=seconds,preopened_menu=True,reminders=1,phases=r.phases())
    finally:
        r.cleanup()


if __name__=="__main__":
    exe, out = map(Path,sys.argv[1:])
    qa.EXE = exe.resolve(strict=True)
    if any(p.info["name"]=="SkynetVS.exe" for p in psutil.process_iter(["name"])):
        raise RuntimeError("Another Desktop instance is open")
    with tempfile.TemporaryDirectory() as root:
        os.environ["LOCALAPPDATA"]=root
        out.write_text(json.dumps(run(),indent=2)+"\n","utf8")
