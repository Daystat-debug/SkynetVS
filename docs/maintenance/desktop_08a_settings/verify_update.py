"""Normal desktop update on loopback with an ephemeral, separately pinned test authority."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from nacl.signing import SigningKey
import psutil

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"desktop_04"))
from gui_driver import desktop


def execute(host, archive, secret, evidence, work):
    delivery=json.loads((HERE/"delivery.json").read_bytes())
    key=SigningKey(secret.read_bytes())
    if key.verify_key.encode().hex() in ("dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97",
                                         "8cf719e7ca1d7acdc82cda359a6ec9741482b45b62b80855ba35c946599282d6"):
        raise ValueError("Isolated test authority required")
    issued=int(time.time())
    payload=json.dumps(dict(schema=1,product="SkynetVS-Desktop",channel="lab",status="accepted",
        platform="windows-x64",format="onedir-zip",version=delivery["version"],tree=delivery["source_tree"],
        size=delivery["bytes"],sha256=delivery["sha256"],issued=issued-20,expires=issued+3600)).encode()
    envelope=json.dumps(dict(payload=base64.b64encode(payload).decode(),signature=key.sign(payload).signature.hex())).encode()
    requests=[]
    sys.path.insert(0,str(HERE.parents[2]/"server/desktop_updates"))
    from serve import Handler, CatalogServer
    class Feed(Handler):
        def do_GET(self):
            requests.append(self.path)
            super().do_GET()
    catalog=work/"catalog"
    lane=catalog/"lab"
    lane.mkdir(parents=True)
    (lane/"release.json").write_bytes(envelope)
    shutil.copyfile(archive,lane/"package.zip")
    server=CatalogServer(("127.0.0.1",41791),Feed)
    server.catalog=catalog
    thread=threading.Thread(target=server.serve_forever)
    thread.start()
    os.environ["LOCALAPPDATA"]=str(work)
    profile=work/"SkynetVS-Profiles/lab/qa"
    env=dict(os.environ,SKYNETVS_DIAGNOSTIC_SYNC="0")
    stages=[]
    def record(label,**kw):
        stages.append(dict(stage=label,**kw))
        evidence.write_text(json.dumps(dict(stages=stages,requests=requests),ensure_ascii=False,indent=2)+"\n","utf8")
        print(label,flush=True)
    def start():
        return subprocess.Popen([host,"--profile",profile,"--update-lab","--probe","gui"],env=env)
    manager=None
    def ready(version):
        def match():
            for child in psutil.Process(manager.pid).children():
                try:
                    if "--preflight" in child.cmdline():
                        continue
                    w=desktop.window(child)
                    for title in ("Desktop Preview "+version+" · Lab","Готов к команде"):
                        if not w.child_window(title=title,control_type="Text").exists(timeout=.12):
                            break
                    else:
                        return child,w
                except psutil.NoSuchProcess:
                    pass
        return desktop.wait(match,100)
    def button(w,title):
        w.child_window(title=title,control_type="Button").invoke()
    def approve(child,title):
        def choose():
            for top in desktop.UI.windows(process=child.pid):
                for b in top.descendants(title=title,control_type="Button"):
                    if b.is_visible():
                        return b
        desktop.wait(choose,12).invoke()
    def stop(child):
        args=child.cmdline()
        link=Path(args[args.index("--desktop-worker")+1])
        assert link.resolve().is_relative_to(work) and child.ppid()==manager.pid
        (link/"stop").touch()
        assert manager.wait(12)==0
    try:
        # Seed the disposable profile with a reminder from the existing accepted diagnostic probe.
        subprocess.run([host,"--profile",profile,"--probe","reminder"],env=env,check=True,timeout=60)
        reminder=profile/"data/reminders.json"
        original=reminder.read_bytes()
        manager=start()
        old,w=ready("0.6.3")
        record("0.6.3_ready")
        button(w,"Проверить обновления")
        w.child_window(title_re=r"Доступна версия 0\.8\.2.*",control_type="Text").wait("visible",timeout=12)
        button(w,"Скачать пакет")
        w.child_window(title_re=r"Пакет 0\.8\.2 проверен.*",control_type="Text").wait("visible",timeout=70)
        button(w,"Установить обновление")
        approve(old,"Установить")
        child,w=ready("0.8.2")
        assert not old.is_running() and reminder.read_bytes()==original
        record("0.8.2_ready",same_manager=True,reminder_preserved=True)
        button(w,"Настройки голоса")
        dlg=w.child_window(title="Озвучивание",control_type="Window")
        dlg.wait("visible",timeout=5)
        combo=dlg.child_window(title="Голос",control_type="ComboBox")
        combo.type_keys("{HOME}{DOWN}",set_foreground=True)
        for title,num in (("100 %",115),("85 %",65)):
            field=dlg.child_window(title=title,control_type="Spinner").wrapper_object()
            field.iface_range_value.SetValue(num)
        button(dlg,"Прослушать пример")
        dlg.child_window(title="Пример завершён.",control_type="Text").wait("visible",timeout=24)
        settings=profile/"desktop-voice.json"
        assert not settings.exists()
        button(dlg,"Сохранить")
        desktop.wait(settings.is_file,5)
        selection={"voice":"irina","speed":115,"volume":65}
        assert json.loads(settings.read_bytes())==selection
        log=profile/"data/logs/runtime.jsonl"
        before=desktop.rows(log)
        def used(rows):
            return any(row.get("kind")=="local_voice_rendered" and all(row.get(k)==v for k,v in selection.items()) for row in rows)
        assert used(before)
        record("unsaved_preview_then_profile_save",configuration=selection)
        stop(child)
        manager=start()
        child,w=ready("0.8.2")
        assert json.loads(settings.read_bytes())==selection
        offset=len(desktop.rows(log))
        desktop.submit(profile,1)
        desktop.wait(lambda:any(row.get("event")=="COMMAND_RETURNED" for row in desktop.rows(log)[offset:]),25)
        assert used(desktop.rows(log)[offset:])
        returns=sum(row.get("event")=="COMMAND_RETURNED" for row in desktop.rows(log)[offset:])
        assert returns==1
        record("saved_voice_used_after_restart",commands_submitted=1,commands_returned=returns)
        button(w,"Откатить обновление")
        approve(child,"Откатить")
        old,w=ready("0.6.3")
        assert reminder.read_bytes()==original and json.loads(settings.read_bytes())==selection
        record("rollback_to_0.6.3",reminder_preserved=True,voice_settings_preserved=True)
        stop(old)
        events=[{k:v for k,v in r.items() if k not in ("pid","time","timestamp")} for f in work.rglob("manager.jsonl") for r in desktop.rows(f)]
        record("finished",manager_events=events)
    finally:
        if manager and manager.poll() is None:
            owned=psutil.Process(manager.pid)
            for child in reversed(owned.children(recursive=True)):
                try: child.terminate()
                except psutil.NoSuchProcess: pass
            if owned.is_running():owned.terminate()
            manager.wait(10)
        server.shutdown()
        thread.join()
        server.server_close()


if __name__=="__main__":
    host, archive, secret, evidence, work=map(Path,sys.argv[1:])
    work.mkdir(parents=True,exist_ok=False)
    execute(host.resolve(),archive.resolve(),secret.resolve(),evidence.resolve(),work.resolve())
