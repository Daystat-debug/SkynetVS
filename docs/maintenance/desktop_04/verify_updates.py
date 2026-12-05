"""Exercise delivered Windows GUIs and local read-only server. Requires an interactive session."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from zipfile import ZipFile

QA = Path(__file__).resolve().parent
sys.path.insert(0,str(QA))
import gui_driver
from verify_desktop import finish, rows, submit, wait, window


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file,"sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def check(exe, supplied, tmp):
    def manifest(name):
        return (QA/"feeds"/(name+".json")).read_bytes()
    def payload(raw):
        return json.loads(base64.b64decode(json.loads(raw)["payload"]))
    approved = payload(manifest("lab"))
    installed = read(exe.parent/"_internal/desktop-build.json")
    results = dict(exe_sha256=digest(exe),source=installed["commit"],tree=installed["tree"],cases={})
    package = supplied/"catalog/lab/package.zip"
    assert digest(package) == approved["sha256"]
    root = tmp/"catalog"
    for channel in ("preview","lab"):
        dest = root/channel
        dest.mkdir(parents=True)
        (dest/"release.json").write_bytes(manifest(channel))
        shutil.copyfile(supplied/"catalog"/channel/"package.zip",dest/"package.zip")
    local = tmp/"local"
    local.mkdir()
    cache = local/"SkynetVS-Updates/lab"
    env = dict(os.environ, LOCALAPPDATA=str(local))
    @contextmanager
    def app(binary, folder, lab=False, spoken=False):
        args=[binary,"--profile",folder]
        if lab:
            args.append("--update-lab")
        if spoken:
            args.extend(["--probe","gui"])
        p=subprocess.Popen(args,cwd=binary.parent,env=env)
        try:
            w=window(p)
            w.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=60)
            yield w
        finally:
            finish(p)

    def shown(w, pattern):
        item=w.child_window(title_re=pattern,control_type="Text")
        item.wait("visible",timeout=35)
        return item.window_text()

    def press(w, name, pattern):
        w.child_window(title=name,control_type="Button").invoke()
        return shown(w,pattern)

    def check_button(w,pattern):
        return press(w,"Проверить обновления",pattern)

    def refused(w,pattern):
        message=check_button(w,pattern)
        assert not w.child_window(title="Скачать пакет",control_type="Button").exists(timeout=.15)
        return message

    # Reserve the actual loopback port without listening for the offline case.
    with socket.socket() as guard:
        guard.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        guard.bind(("127.0.0.1",38742))
        profile=tmp/"offline"
        with app(exe,profile,spoken=True) as w:
            results["cases"]["offline"]=refused(w,"Локальный сервер обновлений недоступен.*")
            submit(profile,1)
            runtime=profile/"data/logs/runtime.jsonl"
            wait(lambda:any(row.get("event")=="COMMAND_RETURNED" for row in rows(runtime)))
            assert any(row.get("kind")=="stt_diagnostic" and row["final_meta"]["intent"]=="GREET" for row in rows(runtime))
            results["cases"]["next_voice_command_returned"]="GREET"

    spec=importlib.util.spec_from_file_location("catalog_service",supplied/"serve.py")
    service=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(service)
    requests=[]
    class Recorded(service.Handler):
        def do_GET(self):
            requests.append(self.path)
            super().do_GET()
    server=service.CatalogServer(("127.0.0.1",38742),Recorded)
    server.catalog=root
    thread=threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        feed=root/"preview/release.json"
        with app(exe,tmp/"normal") as w:
            assert not requests
            results["cases"]["accepted_older"]=refused(w,"Более новой версии нет.*")
            feed.write_bytes(manifest("lab"))
            results["cases"]["lab_key_in_normal_client"]=refused(w,"Не удалось подтвердить подпись.*")
        feed=root/"lab/release.json"
        with app(exe,tmp/"lab",lab=True) as w:
            def offer():
                return check_button(w,r"Доступна версия 0\.4\.1 .*")
            for name,reason in (("pending","Выпуск не подтверждён.*"),("incompatible","Пакет несовместим.*"),
                                ("expired","Описание выпуска вне срока.*")):
                feed.write_bytes(manifest(name))
                results["cases"][name]=refused(w,reason)
            outer=json.loads(manifest("lab"))
            outer["signature"]="00"*64
            feed.write_text(json.dumps(outer),"ascii")
            results["cases"]["tampered_signature"]=refused(w,"Не удалось подтвердить подпись.*")
            assert not any(path.endswith(".zip") for path in requests)
            feed.write_bytes(manifest("lab"))
            results["cases"]["offered"]=offer()
            assert not cache.exists()
            feed.write_bytes(manifest("pending"))
            results["cases"]["approval_changed_between_clicks"]=press(w,"Скачать пакет","Выпуск не подтверждён.*")
            feed.write_bytes(manifest("lab"))
            offer()
            localzip=root/"lab/package.zip"
            with localzip.open("r+b") as f:
                byte=f.read(1)
                f.seek(0)
                f.write(bytes([byte[0]^1]))
            results["cases"]["changed_archive_same_size"]=press(w,"Скачать пакет","SHA-256 пакета отличается.*")
            assert not list(cache.iterdir())
            shutil.copyfile(package,localzip)
            offer()
            press(w,"Скачать пакет",r"Пакет 0\.4\.1 проверен и сохранён.*")
            archives=list(cache.iterdir())
            assert len(archives)==1
            received=archives[0]
            assert digest(received)==approved["sha256"] and received.stat().st_size==approved["size"]
            results["received_sha256"]=digest(received)
            assert w.child_window(title="Desktop Preview 0.4.0 · Lab",control_type="Text").exists()
            assert results["exe_sha256"]==digest(exe)
            results["cases"]["running_install_unchanged"]=True
        # The independent test operator starts an isolated copy of the exact verified ZIP.
        # The client's only artifact was the ZIP; no installation/extraction is done by the GUI.
        unpack=tmp/"received"
        with ZipFile(received) as archive:
            archive.extractall(unpack)
        [next_exe]=unpack.glob("*/SkynetVS.exe")
        receipt=read(next_exe.parent/"_internal/desktop-build.json")
        assert receipt["tree"]==approved["tree"] and receipt["version"]=="Desktop Preview 0.4.1"
        with app(next_exe,tmp/"next",lab=True) as w:
            w.child_window(title="Desktop Preview 0.4.1 · Lab",control_type="Text").wait("visible",timeout=5)
            results["cases"]["equal_version"]=refused(w,"Более новой версии нет.*0.4.1.*")
        results["received_exe"]={"sha256":digest(next_exe),"commit":receipt["commit"],"tree":receipt["tree"]}
        results["requests"]={"metadata":sum(p.endswith("release.json") for p in requests),
                             "packages":sum(p.endswith(".zip") for p in requests)}
        assert results["requests"]["packages"]==2
        results["cases"]["no_requests_before_click"]=True
        return results
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for arg in ("exe","server_directory","output"):
        parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result=check(args.exe.resolve(),args.server_directory.resolve(),Path(tmp))
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n","utf8")
