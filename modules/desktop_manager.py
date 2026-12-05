"""Stable base process. Only it can select or commit an installed release."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import psutil

from modules.desktop_session import ProfileInstance
from modules.desktop_slots import Slots, read_json, write_json
from modules.desktop_updates import Client, Refused


class WorkerLink:
    def __init__(self, path):
        self.path=path
        self.parent=psutil.Process(os.getppid())
        self.informed=False
        self.waiting=False

    def send(self, operation, digest=None):
        write_json(self.path/"request.json",dict(operation=operation,digest=digest))
        self.waiting=True

    def receive(self):
        message=self.path/"reply.json"
        if not message.exists():
            return None
        obj=read_json(message)
        message.unlink()
        self.waiting=False
        return obj["message"]

    def stop_reason(self):
        if (self.path/"stop").exists():
            return "manager_stop_marker"
        if not self.parent.is_running():
            return "manager_gone"
        return None

    def should_stop(self):
        return self.stop_reason() is not None

    def ready(self):
        if not self.informed:
            (self.path/"ready").touch()
            self.informed=True


def record(slots,event,**details):
    with (slots.root/"manager.jsonl").open("a",encoding="utf8") as f:
        f.write(json.dumps(dict(event=event,**details),ensure_ascii=True)+"\n")


def reveal(profile):
    live=ProfileInstance(profile)
    try:
        if not live.owner:
            live.request_show()
            return True
        return False
    finally:
        live.close()


def run_manager(profile, channel, qa, recover=False):
    owner=ProfileInstance(profile,"SkynetVS.Desktop.Manager.")
    try:
        if not owner.owner:
            owner.request_show()
            reveal(profile)
            return
        slots=Slots(Path(sys.executable),profile,channel)
        try:
            state=slots.state()
        except (ValueError, KeyError, TypeError, OSError):
            slots.commit("base",None)
            state=slots.state()
            record(slots,"invalid_pointer_base")
        current=state["active"]
        trial=None
        notice=""
        if recover and current!="base":
            import ctypes
            choice=ctypes.windll.user32.MessageBoxW(None,
                "Запустить базовую версию с тем же профилем и закрепить её после проверки готовности?",
                "Восстановление SkynetVS", 0x124)
            if choice!=6:
                return
            current,trial="base","rollback"
        while True:
            try:
                program,version=slots.resolve(current)
                if trial=="install":
                    approved=Client(channel,profile,slots.base.parent).check()
                    if approved.digest!=current or approved.version!=version:
                        raise Refused("Выпуск отозван перед пробным запуском.")
            except Exception:
                record(slots,"slot_rejected",slot=current)
                if trial:
                    current,trial=state["active"],None
                elif current!="base":
                    current=state["previous"] or "base"
                    slots.commit(current,None)
                    state=slots.state()
                else:
                    raise
                notice="Установленная версия не прошла проверку. Восстановлена предыдущая версия."
                continue
            # A recently interrupted supervisor may still have a child finishing its shutdown.
            live=ProfileInstance(profile)
            occupied=not live.owner
            live.close()
            if occupied:
                deadline=time.monotonic()+12
                while time.monotonic()<deadline:
                    time.sleep(.15)
                    live=ProfileInstance(profile)
                    vacant=live.owner
                    live.close()
                    if vacant:
                        break
                else:
                    reveal(profile)
                    return
            with tempfile.TemporaryDirectory(prefix="run-",dir=slots.root,ignore_cleanup_errors=True) as temp:
                link=Path(temp)
                args=[program,"--desktop-worker",str(link),"--profile",str(profile)]
                if channel=="lab":
                    args.append("--update-lab")
                if qa:
                    args.extend(["--probe","gui"])
                env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1")
                if trial:
                    try:
                        # No GUI, scheduler, command loop or microphone transcription in this process.
                        record(slots,"passive_probe_started",slot=current)
                        checked = subprocess.run([*args,"--preflight"],cwd=program.parent,env=env,timeout=45)
                        if checked.returncode or not (link/"probe-ok").is_file():
                            raise Refused("Пассивная проверка выпуска не пройдена.")
                        record(slots,"passive_probe_passed",slot=current)
                        if trial=="install" and Client(channel,profile,slots.base.parent).check()!=approved:
                            raise Refused("Решение издателя изменилось до активации.")
                        slots.commit(current,state["active"] if trial=="install" else None)
                        state=slots.state()
                        record(slots,"activation_committed",slot=current)
                    except (OSError,ValueError,subprocess.TimeoutExpired) as error:
                        current=state["active"]
                        notice="Переход отменён. Восстановлена рабочая версия."
                        record(slots,"trial_reverted",slot=current,reason=type(error).__name__)
                        trial=None
                        continue
                    trial=None
                write_json(link/"info.json",dict(rollback=state["previous"] is not None,notice=notice))
                notice=""
                try:
                    process=subprocess.Popen(args,cwd=program.parent,env=env)
                except OSError:
                    if current=="base":
                        raise
                    slots.commit(state["previous"] or "base",None)
                    state=slots.state()
                    current=state["active"]
                    trial=None
                    notice="Не удалось запустить версию. Восстановлена предыдущая версия."
                    continue
                client=Client(channel,profile,program.parent)
                pending=None
                ready=False
                show=False
                deadline=time.monotonic()+60
                record(slots,"worker_started",slot=current,pid=process.pid,trial=bool(trial))
                try:
                    while process.poll() is None:
                        if owner.poll():
                            show=True
                        if show:
                            show=not reveal(profile)
                        if not ready and (link/"ready").exists():
                            ready=True
                            record(slots,"runtime_ready",slot=current)
                        if current!="base" and not ready and (time.monotonic()>=deadline or (link/"failed").exists()):
                            (link/"stop").touch()
                            try:
                                process.wait(12)
                            except subprocess.TimeoutExpired:
                                process.terminate()
                            break
                        request=link/"request.json"
                        if ready and not pending and request.exists():
                            try:
                                req=read_json(request)
                                request.unlink()
                                action=req["operation"]
                                if action=="install":
                                    rel=slots.prepare(client,req["digest"],version)
                                    # A withdrawn or expired decision cannot authorize handoff.
                                    if client.check()!=rel:
                                        raise Refused("Подтверждение выпуска изменилось.")
                                    target=rel.digest
                                elif action=="rollback" and state["previous"] is not None:
                                    target=state["previous"]
                                    slots.resolve(target)
                                else:
                                    raise Refused("Переход недоступен.")
                                # A user exiting during preparation cancels the handoff.
                                if process.poll() is None and not (link/"closing").exists():
                                    pending=(action,target)
                                    record(slots,"prepared",operation=action,target=target)
                                    (link/"stop").touch()
                            except Exception as error:
                                record(slots,"request_refused",error=type(error).__name__)
                                write_json(link/"reply.json",dict(message=str(error) if isinstance(error,Refused)
                                           else "Переход отклонён. Проверьте пакет, место на диске и права записи."))
                        time.sleep(.1)
                finally:
                    client.stop()
                    if process.poll() is None:
                        (link/"stop").touch()
                        try:
                            process.wait(20)
                        except subprocess.TimeoutExpired:
                            process.terminate()
                            process.wait(10)
                record(slots,"worker_exited",slot=current,code=process.returncode)
                if not ready and current!="base" and not (link/"closing").is_file():
                    current=state["previous"] or "base"
                    slots.commit(current,None)
                    state=slots.state()
                    notice="Установленная версия не запустилась. Восстановлена рабочая версия."
                    record(slots,"startup_reverted",slot=current)
                elif pending and process.returncode==0 and (link/"handoff").is_file() and not (link/"closing").exists():
                    trial,current=pending
                elif (pending == ("rollback", state["previous"]) and current != "base"
                      and process.returncode == 0xC0000005 and (link/"handoff").is_file()
                      and not (link/"closing").exists()):
                    # Older signed workers can crash in Qt teardown. A fault never authorizes
                    # an install. The independent manager can offer recovery to the previously
                    # committed version, with fresh consent and the usual passive probe.
                    import ctypes
                    record(slots,"rollback_recovery_offered",code=process.returncode)
                    decision=ctypes.windll.user32.MessageBoxW(None,
                        "Приложение аварийно завершилось при откате. Восстановить предыдущую версию с тем же профилем?",
                        "Восстановление SkynetVS", 0x124)
                    if decision==6:
                        trial,current=pending
                        notice="Предыдущая версия восстановлена после сбоя завершения."
                    else:
                        notice="Восстановление отменено. Сохранена текущая версия."
                elif pending and not (link/"closing").exists():
                    record(slots,"handoff_interrupted",operation=pending[0],code=process.returncode)
                    notice="Переход прерван при завершении приложения. Сохранена текущая версия."
                    continue
                else:
                    return
    finally:
        owner.close()
