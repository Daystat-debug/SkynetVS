"""Tests across real legacy edges in a separate process. No Desktop, devices or TTS."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import threading
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
from bench import Rig, Turn, SCOPE
from cases import SET, STOP
from check import require
from skynet_v2.host import RetiredTimer
from skynet_v2.journal import Journal


def legacy(rig, state):
    from modules.actions import Actions
    from modules.router import Router
    from modules.command_runtime import handle_command_runtime
    from modules.command_outcome import classify_command_outcome
    from modules.command_decision import build_command_decision
    from modules.confirmation_runtime import handle_pending_confirmation_phrase
    from modules.runtime.mode_manager import ModeManager
    from modules.timer_action_runtime import compose_timer_action_runtime
    from modules.action_error import ActionExecutionError

    retired = RetiredTimer()
    actions = Actions(audio=None, timer_service=retired)
    router = Router(actions)
    owner, port = compose_timer_action_runtime(start_timer=retired.start, cancel_timer=retired.cancel)
    probes = []
    before = rig.snapshot()
    try:
        for intent in ("SET_TIMER", "CANCEL_TIMER"):
            slots = {"duration_seconds": 300} if intent == "SET_TIMER" else {}
            meta = dict(intent=intent, slots=slots, confidence=1.0, _text="не ставь таймер на пять минут")
            mode = ModeManager()
            mode.set_pending_confirmation({"meta": meta})
            decision = build_command_decision(meta, accept_conf=.35)
            require(decision.accepted, "probe must reach the old execution boundary")
            args = dict(mode_manager=mode, learning_memory=Mock(), stt=None, tts=None,
                        current_mode_name_func=lambda: "test", router=router, say_func=lambda *args: 0.)
            prepared = port.prepare(intent=intent, slots=slots)
            for entry, attempt in (
                    ("actions", lambda: actions.execute(meta)),
                    ("router", lambda: router.execute(meta)),
                    ("old_hwa", lambda: port.execute(prepared)),
                    ("pending", lambda: handle_pending_confirmation_phrase(
                        "да", **args, pick_named_response_func=lambda *a: "", accept_conf=.35,
                        is_confirmation_yes_func=lambda t: True, is_confirmation_no_func=lambda t: False,
                        extend_cmd_window_func=lambda: None))):
                try:
                    attempt()
                except PermissionError as error:
                    require(str(error) == "timer_route_retired", entry)
                except ActionExecutionError as error:
                    require(entry == "old_hwa" and error.error_code == "timer_action_unknown", entry)
                else:
                    raise AssertionError(entry)
                probes.append([state, intent, entry, "blocked"])
            for name, old_port in (("fallback", None), ("retired", retired)):
                result = handle_command_runtime(
                    **args, raw_text=meta["_text"], final_text=meta["_text"], meta=meta, decision=decision,
                    outcome=classify_command_outcome(meta, decision), logger=Mock(), reply_text_func=lambda m: "",
                    say_interruptible_func=lambda *a: 0., cancel_cmd_timer_func=lambda: None,
                    timer_actions=old_port)
                require(result.reason == "action_failed", name)
                probes.append([state, intent, name, result.reason])
            require(rig.input.submit(meta)["status"] == "DENIED", "legacy payload")
            require(rig.input.submit(prepared)["status"] == "DENIED", "legacy request")
    finally:
        owner.close()
    require(before == rig.snapshot(), "changed device or journal")
    return probes


def main(path):
    if (not sys.flags.isolated or not sys.dont_write_bytecode or not
            path.is_relative_to(Path("D:/SkynetVS-Lab").resolve(strict=True))):
        raise ValueError("isolated lab required")
    path.mkdir()
    rig = Rig(path, create=True)
    probes = legacy(rig, "enabled")
    # Pause the submitter after the durable reservation. A separate input may
    # withdraw that specific operation while it still has no external effect.
    armed = threading.Event()
    release = threading.Event()
    original_emit = rig.step

    def pause(point):
        original_emit(point)
        if point == "armed":
            armed.set()
            require(release.wait(10), "withdrawal timeout")

    rig.app.close()
    rig.step = pause
    rig.open()
    first = Turn("withdraw", "local", rig.input.epoch(), 1030, SET)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(rig.input.submit, first)
        try:
            require(armed.wait(10), "missing reservation")
            key = rig.input.operation_key(first.event)
            stop = Turn("takeback", "local", rig.input.epoch(), 1030, "не ставь", reply_to=key)
            stopped = rig.input.submit(stop)
        finally:
            release.set()
        result = future.result()
    withdrawal = rig.snapshot()
    require(stopped["status"] == "WITHDRAWN" and result["code"] == "withdrawn_before_call"
            and not withdrawal["calls"], "pre-dispatch withdrawal")
    rig.app.close()
    rig.step = original_emit
    rig.open()
    rig.events = []
    rig.app.set_enabled(False)
    probes += legacy(rig, "disabled")
    rig.app.set_enabled(True)
    event = Turn("race", "local", rig.input.epoch(), 1030, SET)
    barrier = threading.Barrier(8)

    def send(_):
        barrier.wait(timeout=10)
        return rig.input.submit(event)

    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(send, range(8)))
    before = rig.snapshot()
    require(len(before["calls"]) == len(before["effects"]) == 1, "double dispatch")
    require(sum(bool(r.get("replayed")) for r in replies) == 7, "duplicate receipts")
    require(all(r["status"] == "SUCCEEDED" and r["operation"] == replies[0]["operation"]
                for r in replies), "different outcomes")
    require(sum(isinstance(ev, dict) for ev in rig.events) == 1, "repeated speech")
    rig.device.fault = "silent"
    cancel = Turn("cancel", "local", rig.input.epoch(), 1030, STOP)
    require(rig.input.submit(cancel)["status"] == "UNKNOWN", "silent cancellation")
    probes += legacy(rig, "unknown")
    old = rig.input
    other = Rig(path, create=False)
    require(old.submit(event)["code"] == "inactive_host", "old host resurrected")
    require(other.app.reconcile()["status"] == "UNKNOWN", "no evidence")
    require(len(other.snapshot()["calls"]) == 2, "unknown retried")
    for profile, scope in ((path/"missing.db", SCOPE), (path/"journal.db", "2"*32)):
        import sqlite3
        try:
            Journal(profile, scope)
        except (sqlite3.OperationalError, ValueError):
            pass
        else:
            raise AssertionError("invalid scope or missing journal accepted")
    other.app.close()
    rig.app.close()
    print(json.dumps(dict(legacy=probes, parallel=sorted(replies, key=lambda x: bool(x.get("replayed"))),
                          withdrawal=withdrawal, observed=before, fenced=True, missing_and_wrong_scope_blocked=True),
                     sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
