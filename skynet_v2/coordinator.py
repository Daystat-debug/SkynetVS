"""Exclusive text entry for the isolated v2 timer. There is no chain of handlers."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import re
import sqlite3
from threading import RLock

from modules.action_contract import ActionRequest, ActionResult, ActionStatus, EffectState, VerificationStatus

from .journal import Journal, encode
from .language import parse, resolve
from .timer import POLICY, SPECS, Observer, Writer, dispatch, matches, plan


@dataclass(frozen=True)
class Turn:
    event: str
    session: str
    epoch: int
    expires: int
    text: str
    reply_to: str = ""
    channel: str = "local_text"
    mode: str = "command"


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def valid(turn):
    return (type(turn) is Turn and type(turn.event) is str
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", turn.event)
            and type(turn.session) is str and type(turn.text) is str and len(turn.text) <= 256
            and type(turn.epoch) is int and type(turn.expires) is int
            and type(turn.reply_to) is str and len(turn.reply_to) <= 64
            and type(turn.channel) is str and turn.channel == "local_text"
            and type(turn.mode) is str and turn.mode == "command")


def denied(code):
    return {"status": "DENIED", "code": code, "result": ActionResult(ActionStatus.DENIED, code).document()}


def receipt(request, result, observed, now):
    return dict(status=result.status.value, code=result.code, result=result.document(),
                operation=request.request_id, action=request.action, at=now,
                target=dict(request.parameters)["target"], deadline=dict(request.parameters)["deadline"],
                observed=asdict(observed) if observed is not None else None)


def message(reply):
    if reply["status"] == "SUCCEEDED":
        if reply["action"] == "CANCEL_TIMER":
            return "Таймер отменён."
        return "Таймер установлен."
    if reply["status"] == "ASK":
        if reply["code"] == "replace":
            return f"Заменить текущий таймер на {reply['seconds']} секунд?"
        if reply["code"] == "ask_unit":
            return f"В каких единицах задано число {reply['number']}?"
        return "На какое время поставить таймер?"
    if reply["status"] == "WITHDRAWN":
        return "Запрос отменён."
    if reply["status"] == "UNKNOWN":
        return "Не удалось подтвердить результат."
    if reply["code"] == "nothing_pending":
        return "Нет ожидающего запроса. Для остановки скажите «отмени таймер»."
    return "Запрос отклонён."


class Coordinator:
    """Trusted composition binds the profile, input session, ports and clocks once."""

    def __init__(self, journal: Journal, session: str, writer: Writer, witness: Observer,
                 clock, speak, *, step=lambda name: None):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", session) or not re.fullmatch(r"[0-9a-f]{32}", journal.state()["scope"]):
            raise ValueError("invalid_host_identity")
        self.gate = RLock()
        self.journal = journal
        self.session = session
        self.writer, self.witness = writer, witness
        self.clock, self.speak, self.step = clock, speak, step
        self.scope = journal.state()["scope"]
        self.faulted = False

    @property
    def epoch(self):
        return self.journal.state()["epoch"]

    def key(self, event):
        return digest([self.scope, event])[:32]

    def _active(self, state):
        return not self.faulted and state["boot"] == self.journal.boot

    def _advance(self, pending=None):
        self.journal.db.execute("UPDATE host SET epoch=epoch+1, pending=?",
                                (encode(pending) if pending else None,))

    def set_enabled(self, enabled: bool):
        """Administrative cutover. Fence pending answers and preserve unresolved operations."""
        with self.journal.transaction() as db:
            if type(enabled) is not bool or not self._active(self.journal.state()):
                raise ValueError("invalid_host")
            db.execute("UPDATE host SET enabled=?", (int(enabled),))
            self._advance()
            self.step("switch_before_commit")
        self.step("switched")

    def _decide(self, turn, state, now):
        if not state["enabled"]:
            return denied("disabled")
        if not now < turn.expires <= now + 60:
            return denied("expired")
        unresolved = self.journal.unresolved()
        if unresolved:
            if (unresolved["phase"] == "armed" and turn.reply_to == unresolved["key"]
                    and parse(turn.text).act == "withdraw"):
                self.journal.finish(unresolved["key"], denied("withdrawn_before_call"))
                return {"status": "WITHDRAWN", "code": "withdrawn_before_call"}
            return denied("reconcile_first")
        pending = json.loads(state["pending"]) if state["pending"] else None
        meaning = parse(turn.text)
        if turn.reply_to:
            if not pending or pending["question"] != turn.reply_to:
                return denied("stale_answer")
            if pending["session"] != turn.session or pending["policy"] != POLICY or now >= pending["until"]:
                return denied("expired_answer")
        else:
            pending = None
        meaning = resolve(meaning, pending)
        if meaning.act == "withdraw":
            if not state["pending"]:
                return denied("nothing_pending")
            return {"status": "WITHDRAWN", "code": "withdrawn"}
        if meaning.act == "reject":
            return denied("unsupported")
        if meaning.act in ("ask_unit", "ask_duration"):
            return dict(status="ASK", code=meaning.act, number=meaning.number)
        before = self.witness.read()
        if meaning.act == "replace" and (not before.active(now) or asdict(before) != pending["before"]):
            return denied("changed_target")
        try:
            request = plan(self.key(turn.event), self.scope, before, meaning.seconds, now,
                           min(turn.expires, now + 5, pending["until"] if pending else turn.expires))
        except ValueError as error:
            if str(error) not in {"duration_range", "no_target"}:
                raise
            return denied(str(error))
        if meaning.act == "set" and before.active(now):
            return dict(status="ASK", code="replace", seconds=meaning.seconds, before=asdict(before))
        return request

    def _reserve(self, turn, key):
        binding = digest(asdict(turn))
        with self.journal.transaction() as db:
            state = self.journal.state()
            if not self._active(state):
                return denied("inactive_host"), False
            row = self.journal.lookup(key)
            if row:
                if row["binding"] != binding:
                    return denied("key_conflict"), False
                prior = json.loads(row["receipt"]) if row["receipt"] else {"status": "UNKNOWN", "code": "armed"}
                return {**prior, "replayed": True}, False
            now = self.clock()
            fresh = turn.epoch == state["epoch"]
            if not fresh:
                answer = denied("stale_epoch")
            elif now < state["watermark"]:
                answer = denied("clock_reversed")
            else:
                db.execute("UPDATE host SET watermark=?", (now,))
                answer = self._decide(turn, state, now)
            if fresh and not (isinstance(answer, dict) and answer.get("code") == "reconcile_first"):
                pending = None
                if isinstance(answer, dict) and answer["status"] == "ASK":
                    pending = {**answer, "question": key, "kind": answer["code"], "session": turn.session,
                               "until": min(turn.expires, now + 15), "policy": POLICY}
                    answer = {**answer, "question": key, "until": pending["until"]}
                self._advance(pending)
            if type(answer) is ActionRequest:
                db.execute("INSERT INTO operations VALUES(?,?,'armed',?,NULL)",
                           (key, binding, answer.to_bytes()))
            else:
                db.execute("INSERT INTO operations VALUES(?,?,'done',NULL,?)", (key, binding, encode(answer)))
            self.step("reserve_before_commit")
        return answer, fresh

    def _perform(self, turn, request):
        key = request.request_id
        with self.journal.transaction():
            state = self.journal.state()
            row = self.journal.lookup(key)
            if row["phase"] != "armed":
                return {**json.loads(row["receipt"]), "replayed": True}
            p = dict(request.parameters)
            if (not self._active(state) or not state["enabled"] or state["epoch"] != turn.epoch + 1
                    or row["request"] != request.to_bytes()):
                reply = denied("revoked")
            else:
                current = self.witness.read()
                now = self.clock()
                if not state["watermark"] <= now < p["permit_until"]:
                    reply = denied("permit_expired")
                elif (current.generation != p["generation"] or current.timer_id != p["prior_id"]
                      or (request.action == "CANCEL_TIMER" and not current.active(now))):
                    reply = denied("changed_target")
                else:
                    self.step("before_call")
                    result, observed = dispatch(request, self.writer, self.witness, self.clock, self.step)
                    reply = receipt(request, result, observed, self.clock())
            self.journal.finish(key, reply)
            self.step("receipt_before_commit")
        return reply

    def handle(self, turn: Turn) -> dict:
        if not valid(turn) or turn.session != self.session:
            return denied("invalid_turn")
        key = self.key(turn.event)
        try:
            self.step("received")
            with self.gate:
                answer, fresh = self._reserve(turn, key)
            if not fresh:
                return answer
            if type(answer) is ActionRequest:
                self.step("armed")
                with self.gate:
                    answer = self._perform(turn, answer)
            self.step("committed")
            if not answer.get("replayed"):
                self.step("before_speech")
                with self.gate:
                    return self._notify(turn, answer)
            return answer
        except (sqlite3.Error, OSError):
            # A commit can itself be uncertain. Only a new host may inspect the journal.
            self.faulted = True
            return {"status": "UNKNOWN", "code": "storage_or_read", "operation": key}

    def _notify(self, turn, answer):
        state = self.journal.state()
        if not self._active(state) or not state["enabled"] or state["epoch"] != turn.epoch + 1:
            return answer
        if answer["status"] == "SUCCEEDED":
            try:
                actual = self.witness.read()
                if (asdict(actual) != answer["observed"]
                        or (answer["action"] == "SET_TIMER" and not actual.active(self.clock()))):
                    return {**answer, "speech": "stale"}
            except (OSError, sqlite3.Error):
                return {**answer, "speech": "unavailable"}
        try:
            self.speak(message(answer))
        except Exception:
            return {**answer, "speech": "failed"}
        self.step("spoken")
        return answer

    def reconcile(self):
        """Observation only. No path from recovery to issuance, dispatch or speech."""
        with self.journal.transaction():
            state = self.journal.state()
            if not self._active(state):
                return denied("inactive_host")
            row = self.journal.unresolved()
            if row is None:
                return None
            request = ActionRequest.from_bytes(row["request"])
            spec = SPECS[request.action]
            spec.check_request(request)
            if request.scope_id != self.scope or request.request_id != row["key"]:
                raise ValueError("journal_binding")
            try:
                observed = self.witness.read()
            except (OSError, sqlite3.Error):
                observed = None
            self.step("recovery_observed")
            now = self.clock()
            verified = now >= state["watermark"] and matches(request, observed, now)
            result = ActionResult(
                ActionStatus.SUCCEEDED if verified else ActionStatus.UNKNOWN,
                "reconciled" if verified else "insufficient_evidence",
                request.fingerprint(), spec.fingerprint(),
                VerificationStatus.VERIFIED if verified else VerificationStatus.UNKNOWN,
                EffectState.VERIFIED if verified else EffectState.MAY_HAVE_OCCURRED)
            answer = receipt(request, result, observed, now)
            self.journal.finish(row["key"], answer)
            self.step("recovery_before_commit")
        self.step("recovered")
        return answer
