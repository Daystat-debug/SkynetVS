"""Exercise the actual Vosk switches and report only states observed in the frozen runtime."""
import os, json, subprocess, sys, time
from pathlib import Path
import psutil, win32gui, win32api
from screen_test import UI,wait

def run(exe,root,out):
    assert (root/"SkynetVS-Models/lab/active.json").is_file()
    profile=root/"SkynetVS-Profiles/lab"/out.stem
    profile.mkdir(exist_ok=False,parents=True)
    env=dict(os.environ,LOCALAPPDATA=str(root))
    process=subprocess.Popen([exe,"--profile",profile,"--probe","gui"],env=env)
    worker=wait(lambda:next(iter(psutil.Process(process.pid).children()),None))
    probe=profile/"desktop-qa.jsonl"
    def latest():
        with probe.open("rb") as f:
            return [json.loads(line) for line in f if line.endswith(b"\n")][-1]
    try:
        home=UI.window(process=worker.pid,title="SkynetVS Desktop")
        home.child_window(title="Готов к команде").wait("visible",timeout=40)
        initial=latest()
        assert initial["large_stt"]=="off" and not initial["model_choice"]
        home.child_window(title="Настройки",control_type="Button").invoke()
        dlg=home.child_window(title="Настройки SkynetVS",control_type="Window")
        def select_model(name):
            button=dlg.child_window(title=name).wrapper_object()
            point=button.rectangle().mid_point()
            pos=win32gui.ScreenToClient(dlg.handle,(point.x,point.y))
            print(name,pos,win32gui.GetClientRect(dlg.handle),flush=True)
            param=win32api.MAKELONG(*pos)
            win32gui.SendMessage(dlg.handle,0x201,1,param)
            win32gui.SendMessage(dlg.handle,0x202,0,param)
            expected=int(name=="Большая")
            big=dlg.child_window(title="Большая").wrapper_object().iface_toggle
            small=dlg.child_window(title="Малая").wrapper_object().iface_toggle
            wait(lambda:big.CurrentToggleState==expected and small.CurrentToggleState!=expected,5)
        select_model("Большая")
        dlg.child_window(title="Применить").invoke()
        start=time.monotonic()
        wait(lambda: latest()["large_stt"] in ("ready","small:low_memory"),145)
        state=latest()["large_stt"]
        path=profile/"desktop-input.json"
        assert json.loads(path.read_bytes())["large"]
        def model_label():
            return next((e.window_text() for e in dlg.descendants(control_type="Text")
                         if ("большой требуется" in e.window_text() or "Большая активна" in e.window_text() or "Большая готова" in e.window_text())),None)
        label=wait(model_label)
        elapsed=time.monotonic()-start
        select_model("Малая")
        dlg.child_window(title="Применить").invoke()
        wait(lambda:latest()["large_stt"]=="off" and not worker.children())
        assert not json.loads(path.read_bytes())["large"] and latest()["active_input"]
        out.write_text(json.dumps(dict(default="off",enabled=state,display=label,seconds=round(elapsed,2),
            disabled="off",active_mic=True,decoder_children=len(worker.children()),states=list(dict.fromkeys(json.loads(l)["large_stt"] for l in probe.read_bytes().splitlines()))),ensure_ascii=False,indent=2),"utf8")
    finally:
        if worker.is_running():
            args=worker.cmdline()
            link=Path(args[args.index("--desktop-worker")+1])
            assert link.resolve().is_relative_to(root.resolve())
            (link/"stop").touch()
        assert process.wait(12)==0
if __name__=="__main__":
    run(*[Path(p).resolve() for p in sys.argv[1:]])