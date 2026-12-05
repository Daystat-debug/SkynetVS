"""Explicit, fixed-input acceptance probes; never installed in the voice route."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4
import time

GREETING = "лазурный бархат шепчет рассвет"


def write_denied(directory):
    probe = directory / (".skynet-write-check-" + uuid4().hex)
    try:
        with probe.open("xb"):
            pass
    except PermissionError:
        return True
    probe.unlink()
    return False


def origins():
    import psutil
    files = [Path(m.__file__) for m in sys.modules.copy().values()
             if getattr(m, "__file__", None) and not str(m.__file__).startswith("<")]
    images = [Path(m.path).resolve() for m in psutil.Process().memory_maps()
              if Path(m.path).suffix.lower() in {".dll", ".pyd", ".exe"}]
    install = Path(sys.executable).resolve().parent
    os_root = Path(os.environ["SystemRoot"]).resolve()
    return dict(module_count=len(files),
                relative_bootstrap=sorted(str(p) for p in files if not p.is_absolute()),
                outside_modules=[str(p) for p in files if p.is_absolute() and not p.is_relative_to(install)],
                search_path=sys.path,
                bundled_images=sorted(str(p.relative_to(install)) for p in images if p.is_relative_to(install)),
                other_images=sorted(str(p) for p in images if not p.is_relative_to(install) and not p.is_relative_to(os_root)))


def inspect(paths):
    from modules import nlu
    from modules.developer_task_ui_launcher import DeveloperTaskUiLauncher, DeveloperTaskUiLaunchError
    from modules.runtime.voice_lifecycle import VoiceLifecycle
    from modules.diagnostic_sync.client import Outbox, profile
    from modules.learning.correction_evidence_runtime import read_learning_evidence_control, RuntimeRefused
    prediction = nlu.predict(GREETING)
    try:
        control = read_learning_evidence_control(paths.learning)["state"]
    except RuntimeRefused as exc:
        control = str(exc)
    children = {}
    if getattr(sys, "frozen", False):
        for name, call in (("developer_ui", DeveloperTaskUiLauncher().open),
                           ("restart", lambda: VoiceLifecycle().request("restart"))):
            try:
                call()
            except (DeveloperTaskUiLaunchError, RuntimeError) as error:
                children[name] = str(error)
    reminders = paths.data / "reminders.json"
    db = profile() / "outbox.sqlite3"
    install = Path(sys.executable).resolve().parent
    return dict(origins=origins(), executable=sys.executable, resources=str(paths.resources),
                model=str(paths.small_model), python_prefix=sys.prefix,
                root_write_denied=write_denied(install), resources_write_denied=write_denied(paths.resources),
                data=str(paths.data), learning=str(paths.learning), sync=str(profile()), state=control,
                reminders=len(json.loads(reminders.read_bytes())["reminders"]) if reminders.exists() else 0,
                recalled=prediction.get("_rule") == "user_confirmed_voice_example" and prediction["intent"] == "GREET",
                child_refusals=children, queue=Outbox.read_status(db) if db.exists() else None)


def await_state(read, predicate):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        result = read()
        if predicate(result):
            return result
        time.sleep(.025)
    raise RuntimeError("Время ожидания диагностического состояния истекло")


def sync_probe(paths):
    from modules.diagnostic_sync.client import Sender, profile
    from modules.runtime_observation_trace import RuntimeObservationTrace
    from modules.core.logger import JsonlLogger, LoggerConfig
    if os.environ.get("SKYNETVS_DIAGNOSTIC_SYNC") != "1":
        raise ValueError("Для проверки ACK включите диагностический канал")
    sender = Sender(profile())
    try:
        delivered = await_state(sender.queue.status, lambda s: s["pending"] == 0)
        trace = RuntimeObservationTrace(JsonlLogger(LoggerConfig(False)), project_root=paths.resources,
                                        history_base=str(paths.learning), sync_sink=sender.enqueue)
        with closing(sqlite3.connect(sender.queue.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            begin = time.perf_counter()
            with trace.command():
                value = 42
            elapsed = (time.perf_counter() - begin) * 1000
            held = db.in_transaction
            state = await_state(sender.session_status, lambda s: s["refused"].get("local_storage") == 2)
            db.rollback()
    finally:
        stopped = sender.stop()
    return dict(delivered=delivered, command_ms=elapsed, held_on_return=held, command_result=value,
                before_commit_refusals=state["rejected_before_commit"], stop=stopped)


def model_probe():
    from modules import nlu
    pipeline = nlu._load_model()
    if pipeline is None:
        raise RuntimeError("Модель интентов не загрузилась")
    # Observe the actual pipeline returns, without replacing the implementation.
    expected = pipeline.predict.__func__.__code__
    predictions = []
    def observe(frame, event, value):
        if event == "return" and frame.f_code is expected and frame.f_locals.get("self") is pipeline:
            predictions.append(str(value[0]))
    previous = sys.getprofile()
    try:
        sys.setprofile(observe)
        result = nlu.predict("открой блокнот")
    finally:
        sys.setprofile(previous)
    if predictions != ["OPEN_APP"] or result.get("_rule") or result["intent"] != "OPEN_APP":
        raise RuntimeError("Предсказание модели не подтверждено")
    return dict(pipeline=type(pipeline).__name__, predict_returns=predictions,
                confidence=result["confidence"], slots=result["slots"], rule=result.get("_rule"))


def exercise(mode, paths):
    if mode == "model":
        return model_probe()
    if mode == "inspect":
        return inspect(paths)
    if mode == "sync":
        return sync_probe(paths)
    os.environ.update(HOTWORDS="скайнет", IGNORE_AFTER_TTS_SEC="0", ACK_IGNORE_SEC="0")
    from main import main, EdgeTTS
    if mode == "spoken-sequence":
        # Ordinary synthesis/playback and ordinary actions. Only STT input is supplied.
        phrases = ("скайнет напомни через двадцать минут проверить озвучку",
                   "скайнет открой блокнот", "скайнет покажи напоминания")
        main(probe_phrases=phrases)
        return dict(mode=mode, phrase_count=len(phrases))
    # The supplied phrases enter the ordinary event queue after LOOP_READY.
    EdgeTTS.speak_blocking = lambda self, text: None
    EdgeTTS.speak_interruptible = lambda self, text: None
    phrases = ("скайнет напомни через 20 минут проверить сборку",) if mode == "reminder" else (
        "скайнет начни обучение", GREETING, "да")
    main(probe_phrases=phrases)
    return dict(mode=mode, phrase_count=len(phrases), origins=origins())
