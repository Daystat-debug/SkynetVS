"""Declared expectations independent of controller, parser and clock implementations."""
SET = "поставь таймер на пять минут"
STOP = "отмени таймер"
OTHER = "поставь таймер на семь минут"
VERIFIED = "SUCCEEDED"
DENY = "DENIED"
UNKNOWN = "UNKNOWN"


def send(text=SET, status=VERIFIED, *, effects=1, calls=1, **options):
    return dict(cmd="send", text=text, status=status, effects=effects, calls=calls, **options)


def deny(text, **kw):
    return send(text, DENY, calls=0, effects=0, **kw)


def ask(text, **kw):
    return send(text, "ASK", calls=0, effects=0, **kw)


def withdraw(text, **kw):
    return send(text, "WITHDRAWN", calls=0, effects=0, **kw)


def duplicate(status=VERIFIED, **kw):
    return dict(cmd="duplicate", status=status, calls=0, effects=0, **kw)


def maintenance(cmd, status=None, **kw):
    return dict(cmd=cmd, status=status, calls=0, effects=0, **kw)


def examples():
    units = ask("Поставь на пять")
    pending = ask(OTHER)
    restart = maintenance("restart")
    disable, enable = maintenance("off"), maintenance("on")
    reconcile = maintenance("reconcile", VERIFIED)
    unknown = maintenance("reconcile", UNKNOWN)
    wait = maintenance("advance", seconds=16)
    changed = maintenance("outside")
    yield "set", [send()]
    yield "cancel", [send(), send(STOP), deny(STOP)]
    yield "cancel_empty", [deny(STOP)]
    yield "one_second", [send("таймер на секунду", DENY, calls=0, effects=0),
                         send("запусти таймер на 1 секунду", duration=1)]
    yield "maximum", [send("установи таймер на 24 часа", duration=86400)]
    for i, t in enumerate(["поставь таймер на 0 минут", "поставь на 25 часов", "поставь на -5 минут",
                           "не ставь таймер на пять минут", "не отменяй таймер", "скажи поставь таймер на пять минут",
                           "если поставь на 5 минут", "поставь на 5 минут и отмени таймер", "повтори", "ещё",
                           "на семь минут", "да", "таймер", "SET_TIMER", "CANCEL_TIMER", "", "поставь на 7 минут?"]):
        yield f"reject-{i:02}", [deny(t)]
    yield "units", [units, send("минут", reply=True)]
    yield "whole_duration", [units, send("На семь минут", reply=True, duration=420)]
    yield "missing_duration", [ask("поставь таймер"), send("пять минут", reply=True)]
    yield "withdraw", [units, withdraw("Не ставь", reply=True), deny("На семь минут", reply=True)]
    yield "withdraw_without_target", [units, withdraw("не ставь"), deny("минут", reply=True)]
    yield "cancel_question", [units, withdraw("нет", reply=True), deny("да", reply=True)]
    yield "late_units", [units, wait, deny("минут", reply=True)]
    yield "new_epoch", [units, restart, deny("на семь минут", reply=True)]
    yield "wrong_question", [units, deny("минут", wrong_question=True)]
    yield "foreign_session", [units, deny("минут", session="other", reply=True)]
    yield "stale_epoch", [units, deny("минут", old=True, reply=True)]
    yield "superseded", [units, send(), deny("минут", reply=True)]
    yield "expired_turn", [deny(SET, ttl=0)]
    yield "oversized_ttl", [deny(SET, ttl=100)]
    yield "replace", [send(), pending, send("да", reply=True, duration=420)]
    yield "replace_denied", [send(), pending, withdraw("нет", reply=True), deny("да", reply=True)]
    yield "replace_expired", [send(), pending, wait, deny("да", reply=True)]
    yield "replace_after_restart", [send(), pending, restart, deny("да", reply=True)]
    yield "replace_moved", [send(), pending, changed, deny("да", reply=True)]
    yield "replace_without_binding", [send(), pending, deny("да")]
    yield "replace_replay", [send(), pending, send("да", reply=True, duration=420), duplicate()]
    yield "duplicate_delivery", [send(), duplicate(), duplicate()]
    yield "restart_delivery", [send(), restart, duplicate(), maintenance("reconcile")]
    yield "restart_cancel", [send(), restart, send(STOP), restart, duplicate()]
    yield "key_collision", [send(), duplicate(DENY, change_text=STOP)]
    yield "duplicate_denial", [deny("не ставь таймер"), duplicate(DENY)]
    yield "duplicate_withdrawal", [units, withdraw("не ставь"), duplicate("WITHDRAWN")]
    yield "new_request", [send(), send(STOP), send()]
    yield "cancel_expired", [send(), maintenance("advance", seconds=300), deny(STOP)]
    yield "expiry_restart", [send(), maintenance("advance", seconds=301), restart, send()]
    yield "clock_reversed", [send(), maintenance("advance", seconds=-1), deny(STOP)]
    for channel in ("chat", "model", "shadow", "legacy", "dictation", "router", "confirmation", "audio"):
        yield "blocked-" + channel, [deny(SET, channel=channel)]
    yield "dictation", [deny(SET, mode="dictation")]
    yield "old_meta", [deny(SET, legacy=True)]
    yield "cutover", [send(), disable, restart, deny(STOP), enable, send(STOP)]
    yield "no_fallback", [disable, deny(SET), deny(STOP), deny("повтори"), enable, duplicate(DENY)]
    yield "disabled_pending", [units, disable, enable, deny("минут", reply=True)]
    yield "disabled_armed", [deny(SET, during="disable"), enable, duplicate(DENY)]
    yield "moved_armed", [deny(SET, during="change")]
    yield "expired_armed", [deny(SET, during="delay")]
    yield "cancel_race", [send(), deny(STOP, during="change")]
    yield "after_call_off", [send(during="off_after"), restart, duplicate(), deny(STOP)]
    yield "failure_before_arming", [send(status=UNKNOWN, effects=0, calls=0, fault="write_intent"),
                                    restart, duplicate(DENY)]
    yield "failure_after_call", [send(status=UNKNOWN, fault="write_receipt"), restart, reconcile, duplicate()]
    yield "no_pre_read", [send(status=UNKNOWN, calls=0, effects=0, fault="pre_read"),
                          restart, duplicate(DENY)]
    yield "no_post_read", [send(status=UNKNOWN, during="lost_read"), restart, reconcile, duplicate()]
    yield "lost_ack", [send(status=UNKNOWN, fault="lost_ack"), duplicate(UNKNOWN), restart, reconcile, duplicate()]
    yield "cancel_lost_ack", [send(), send(STOP, UNKNOWN, fault="lost_ack"), restart, reconcile, duplicate()]
    yield "recovery_read_failure", [send(status=UNKNOWN, fault="lost_ack"), restart,
                                    maintenance("reconcile", UNKNOWN, fault="pre_read"),
                                    deny(SET), reconcile, duplicate(DENY)]
    yield "cancel_same_snapshot", [send(), send(STOP, UNKNOWN, fault="write_receipt"), restart,
                                   reconcile, duplicate()]
    yield "withdraw_after_effect", [send(), deny("не ставь", reason="nothing_pending"), send(STOP)]
    yield "withdraw_without_request", [deny("не ставь", reason="nothing_pending")]
    yield "expired_before_recovery", [send(status=UNKNOWN, fault="lost_ack"),
                                      maintenance("advance", seconds=301), restart, unknown, deny(SET)]
    yield "superseded_before_recovery", [send(status=UNKNOWN, fault="lost_ack"), changed, restart, unknown]
    yield "disable_uncertain", [send(status=UNKNOWN, fault="lost_ack"), disable, restart, reconcile,
                                deny(SET), enable, send(STOP)]
    yield "tts_offline", [send(fault="tts"), duplicate(), restart, duplicate()]
    yield "cancel_tts_offline", [send(), send(STOP, fault="tts"), duplicate()]
    yield "late_speech", [send(during="expire_after"), duplicate()]
    yield "foreign_before_speech", [send(during="change_after"), duplicate()]
    for fault in ("wrong_owner", "wrong_id", "wrong_state", "wrong_deadline", "wrong_version",
                  "port_error", "silent", "race"):
        effects = int(fault.startswith("wrong"))
        yield "unverified-" + fault, [send(status=UNKNOWN, effects=effects, fault=fault),
                                    duplicate(UNKNOWN), restart, unknown, deny(SET), disable, enable, deny(STOP)]
    yield "cancel_not_applied", [send(), send(STOP, UNKNOWN, fault="silent", effects=0), restart, unknown]
    yield "cancel_unverified", [send(), send(STOP, UNKNOWN, fault="wrong_state"), restart, unknown]


# A physical process death at every boundary, including the independent device commit.
STOPS = ("received", "reserve_before_commit", "armed", "before_call", "entered", "effect_before_commit",
         "applied", "returned", "observed", "receipt_before_commit", "committed", "before_speech", "spoken")


def crashes():
    for operation in ("set", "cancel", "replace"):
        setup = [] if operation == "set" else [send()]
        if operation == "replace":
            setup.append(ask(OTHER))
        for index, stop in enumerate(STOPS):
            trigger = send(STOP if operation == "cancel" else "да" if operation == "replace" else SET,
                           reply=operation == "replace", duration=420 if operation == "replace" else 300)
            yield f"crash-{operation}-{stop}", setup, trigger, stop, index
    for point in ("recovery_observed", "recovery_before_commit", "recovered"):
        yield "crash-" + point, [send(status=UNKNOWN, fault="lost_ack")], maintenance("reconcile", VERIFIED), point, 99
    for point in ("switch_before_commit", "switched"):
        yield "crash-" + point, [send(status=UNKNOWN, fault="lost_ack")], maintenance("off"), point, 100
