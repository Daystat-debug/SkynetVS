"""Opt-in real app test. Never close an existing editor or inspect user text."""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from skynet import win32
from skynet.assets import Assets
from skynet.host import Host
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check,LAB


def main():
    directory = Path(sys.argv[1]).resolve()
    check(directory.is_relative_to(LAB),"stand")
    name = sys.argv[2]
    action = sys.argv[3]
    port = Windows(Assets(directory/"assets"),Understanding(),{})
    host = Host(name,action=="--allow-one-editor",platform=port)
    def do(text):
        proposal = host.submit(host.event(text))
        check(proposal.get("code")=="windows","not permitted: "+proposal.get("code",""))
        result = host.confirm(proposal["nonce"])
        row = dict(skill=proposal["preview"]["skill"],status=result["status"],code=result["code"])
        print(row,flush=True)
        return row
    def editors():
        return [r for r in win32.windows() if r[4]=="notepad.exe"]
    def blank_title(t):
        return win32.title(t[0]).lower().strip() in ("без имени — блокнот","без имени - блокнот",
            "untitled - notepad","untitled — notepad","без названия — блокнот","без названия - блокнот")
    try:
        private = directory/(name+".identity")
        if action=="--allow-one-editor":
            import psutil
            check(not editors() and not any(p.name().lower()=="notepad.exe" for p in psutil.process_iter()),
                  "existing app")
            row = do("открой блокнот")
            time.sleep(1.5)
            row["new_windows"] = len(editors())
            if row["new_windows"]==1:
                target, = editors()
                row["empty_title"] = blank_title(target)
                with private.open("x") as f:
                    json.dump(target,f)
            rows = [row]
        elif action=="--confirmed-empty-close":
            target = json.loads(private.read_bytes())
            check(editors()==[target] and blank_title(target),"changed editor")
            port.target = target
            rows = [do("закрой блокнот")]
        elif action=="--allow-folder-sound-taskmgr":
            rows = [do("открой папку стенда"),do("открой настройки звука")]
            time.sleep(1.8)
            rows[-1]["settings_window"] = any(t[4]=="systemsettings.exe" for t in win32.windows())
            check(not any(t[4]=="taskmgr.exe" for t in win32.windows()),"task manager open")
            rows.append(do("открой диспетчер задач"))
        else:
            raise ValueError("explicit permission required")
        with (directory/(name+action+".json")).open("x") as f:
            json.dump(rows,f)
    finally:
        host.close()


if __name__=="__main__":
    main()
