"""Manager 0.6.5 + installed 0.8.3 slot on loopback. Ship the exact unmodified target ZIP."""
import base64, json, os, shutil, subprocess, sys, threading, time
from pathlib import Path
import psutil
from nacl.signing import SigningKey
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"desktop_04"))
from gui_driver import desktop
sys.path.insert(0,str(HERE.parents[2]/"server/desktop_updates"))
from serve import CatalogServer,Handler

def run(stand,prior,receipt,zip085,work):
    work.mkdir(parents=True,exist_ok=False)
    host=stand/"manager-build/dist/SkynetVS/SkynetVS.exe"
    key=SigningKey((stand/"test.secret").read_bytes())
    assert key.verify_key.encode().hex() in (stand/"manager/modules/desktop_release.py").read_text()
    assert key.verify_key.encode().hex()!="dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97"
    old=json.loads(receipt.read_bytes())
    new=json.loads((HERE/"delivery.json").read_bytes())
    assert old["version"]=="0.8.3" and new["version"]=="0.8.5"
    catalog=work/"catalog"
    lane=catalog/"lab"
    lane.mkdir(parents=True)
    def offer(meta,archive):
        now=int(time.time())
        payload=json.dumps(dict(schema=1,product="SkynetVS-Desktop",channel="lab",status="accepted",platform="windows-x64",
            format="onedir-zip",version=meta["version"],tree=meta["source_tree"],size=meta["bytes"],sha256=meta["sha256"],
            issued=now-20,expires=now+3600)).encode()
        shutil.copyfile(archive,lane/"package.tmp")
        (lane/"release.tmp").write_text(json.dumps(dict(payload=base64.b64encode(payload).decode(),signature=key.sign(payload).signature.hex())))
        os.replace(lane/"package.tmp",lane/"package.zip")
        os.replace(lane/"release.tmp",lane/"release.json")
    offer(old,prior)
    server=CatalogServer(("127.0.0.1",41863),Handler)
    server.catalog=catalog
    thread=threading.Thread(target=server.serve_forever)
    thread.start()
    env=dict(os.environ,LOCALAPPDATA=str(work),SKYNETVS_DIAGNOSTIC_SYNC="0")
    profile=work/"SkynetVS-Profiles/lab/qa"
    evidence=[]
    def record(stage,**fields):
        evidence.append(dict(stage=stage,**fields))
        (HERE/"transition.json").write_text(json.dumps(evidence,indent=2),"utf8")
        print(stage,flush=True)
    manager=None
    def ready(ver):
        def match():
            for child in psutil.Process(manager.pid).children():
                try:
                    if "--preflight" in child.cmdline():continue
                    win=desktop.window(child)
                    title="Lab "+ver if ver=="0.8.5" else "Desktop Preview "+ver+" · Lab"
                    if win.child_window(title=title).exists(timeout=.12) and win.child_window(title="Готов к команде").exists(timeout=.12):
                        return child,win
                except psutil.NoSuchProcess:
                    pass
        return desktop.wait(match,80)
    def press(win,name):
        win.child_window(title=name,control_type="Button").invoke()
    def approve(child,name):
        def find():
            for top in desktop.UI.windows(process=child.pid):
                for b in top.descendants(title=name,control_type="Button"):
                    if b.is_visible():return b
        desktop.wait(find,10).invoke()
    def install(child,win,ver):
        press(win,"Проверить обновления")
        win.child_window(title_re="Доступна версия .*",control_type="Text").wait("visible",timeout=14)
        press(win,"Скачать пакет")
        win.child_window(title_re="Пакет .* проверен.*",control_type="Text").wait("visible",timeout=85)
        press(win,"Установить обновление")
        approve(child,"Установить")
        return ready(ver)
    def link(child):
        args=child.cmdline()
        path=Path(args[args.index("--desktop-worker")+1]).resolve()
        assert path.is_relative_to(work.resolve())
        return path
    def stop(child):
        (link(child)/"stop").touch()
        assert manager.wait(12)==0
    def start():
        return subprocess.Popen([host,"--profile",profile,"--probe","gui"],env=env)
    try:
        subprocess.run([host,"--profile",profile,"--probe","reminder"],env=env,check=True,timeout=60)
        reminder=profile/"data/reminders.json"
        original=reminder.read_bytes()
        prefs=profile/"desktop-voice.json"
        seed=b'{"voice":"pavel","volume":65,"speed":115}'
        prefs.write_bytes(seed)
        manager=start()
        base,win=ready("0.6.2")
        oldworker,win=install(base,win,"0.8.3")
        stop(oldworker)
        manager=start()
        oldworker,win=ready("0.8.3")
        record("installed_prior_after_restart",state=json.loads((link(oldworker).parent/"active.json").read_bytes()))
        offer(new,zip085)
        current,win=install(oldworker,win,"0.8.5")
        state=json.loads((link(current).parent/"active.json").read_bytes())
        assert state=={"active":new["sha256"],"previous":old["sha256"]} and not oldworker.is_running()
        assert prefs.read_bytes()==seed and reminder.read_bytes()==original
        record("updated",state=state,profile_preserved=True)
        stop(current)
        manager=start()
        current,win=ready("0.8.5")
        press(win,"Настройки")
        dlg=win.child_window(title="Настройки SkynetVS",control_type="Window")
        dlg.child_window(title="Обновления",control_type="TabItem").select()
        press(dlg,"Откатить обновление")
        approve(current,"Откатить")
        reverted,win=ready("0.8.3")
        state=json.loads((link(reverted).parent/"active.json").read_bytes())
        assert state["active"]==old["sha256"] and prefs.read_bytes()==seed and reminder.read_bytes()==original
        record("rollback",state=state,profile_preserved=True)
        stop(reverted)
    finally:
        if manager and manager.poll() is None:
            proc=psutil.Process(manager.pid)
            for child in reversed(proc.children(recursive=True)):
                try:child.terminate()
                except psutil.NoSuchProcess:pass
            if proc.is_running():proc.terminate()
            manager.wait(10)
        server.shutdown()
        thread.join()
        server.server_close()
if __name__=="__main__":
    run(*[Path(p).resolve() for p in sys.argv[1:]])
