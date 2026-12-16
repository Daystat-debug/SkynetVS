"""Opt-in text-only laboratory Host and Console. No entry point from Desktop."""
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace

from skynet import profile
from skynet.host import Event, Host, refuse
from skynet.intents import Intent
from skynet.interface import Console
from skynet.language import Understanding
from skynet.profile import check, token

from .control import ZONE
from .reminder import Plan, future, initial, revise


@dataclass(frozen=True)
class _Revision:
    offer: tuple
    origin: Event
    context: str
    scope: str
    generation: int
    plan: Plan
    literal: str
    number: int = 1
    offset: int | None = None


@dataclass(frozen=True)
class _Input:
    event: Event
    version: int
    spoken: int


def _intent(plan):
    return Intent("CREATE_REMINDER", f"@{int(plan.due.timestamp())} {plan.topic}")


def _clarify(text, reason):
    return dict(status="CLARIFY", code=reason, utterance=text)


class ReminderHost(Host):
    """Only direct, matching CREATE_REMINDER actions can acquire this edit binding."""

    def __init__(self, name, create, *, clock, step):
        check(profile.LAB.parent.name == "tmp" and Path("D:/SkynetVS-Lab") in profile.LAB.parents
              and re.fullmatch("i06-[a-f0-9]{32}", name), "disposable laboratory only")
        self._revision = None
        self._inputs = {}
        port = SimpleNamespace(language=Understanding(), skills=set(), reads=set(), generation=0,
                               dictation=None, attach=lambda _: None, uncertain=lambda: False)
        super().__init__(name, create, platform=port, clock=clock, step=step)

    def cancel(self):
        with self.lock:
            self._revision = None
            self._inputs.clear()
            super().cancel()

    def _current(self, nonce, version):
        r = self._revision
        if (r and not self.closed and self.pending is r.offer and type(nonce) is str
                and nonce == r.offer[0] and type(version) is int and version == r.number):
            return r

    def _valid(self, r, now):
        _, until, kind, payload, revision, stamp = r.offer
        event, intent, fact, question = payload
        return (self.pending is r.offer and kind == "action" and event is r.origin
                and event.session == self.session and event.epoch + 1 == self.epoch
                and not event.reply and not fact and not question and intent == _intent(r.plan)
                and event.expires - 15 <= now < until == event.expires and self.context == r.context
                and self.platform.generation == r.generation and not self.dictating()
                and self.profile.scope == r.scope and self.profile.version == revision
                and self.stamp() == stamp and not self.blocked("CREATE_REMINDER"))

    def _checked(self, r):
        """Retire an invalid current offer, never a different offer."""
        try:
            now = self.ready()
            if self._valid(r, now):
                return now
        except ValueError:
            pass
        except (OSError, sqlite3.Error):
            self.close()
            return None
        if self.pending is r.offer:
            self.cancel()
        return None

    def begin_reminder(self, text, uid=None):
        with self.lock:
            # No click is required to expire our own abandoned offer. Never take
            # another client's current proposal, even if its deadline has passed.
            r = self._revision
            if (not self.closed and r is not None and self.pending is r.offer
                    and self.ready() >= r.offer[1]):
                self.decline(r.offer[0], question=False)
            if self.closed or self.pending or self.dictating() or self.blocked("CREATE_REMINDER"):
                return refuse("busy")
            if (type(text) is not str or len(text) > 256 or not text.isprintable()
                    or uid is not None and (type(uid) is not str or not re.fullmatch("[a-z0-9_-]{1,64}", uid))):
                return refuse("invalid")
            origin = self.event(text, uid=uid)
            at = origin.expires - 15
            parsed = initial(text, datetime.fromtimestamp(at, ZONE))
            if datetime.fromtimestamp(at) != datetime.fromtimestamp(at, ZONE).replace(tzinfo=None):
                return refuse("timezone")
            if not parsed.plan:
                return _clarify(text, "full_input")
            # The stock topic is authoritative. Keep the original spelling for display only.
            literal = parsed.plan.topic
            plan = replace(parsed.plan, topic=literal.lower().replace("ё", "е"))
            stock = self.platform.language.read(text, at)
            if stock.skill != "CREATE_REMINDER":
                return _clarify(text, "unsupported")
            if stock != _intent(plan):
                return _clarify(text, "no_agreement")
            result = self.submit(origin)
            if result["status"] != "ASK":
                return result
            pending = self.pending
            if (not pending or pending[0] != result["nonce"] or pending[2] != "action"
                    or result["until"] != pending[1] or pending[3][0] is not origin
                    or pending[3][1] != _intent(plan) or result["preview"]["skill"] != stock.skill
                    or result["preview"]["context"] != self.context
                    or result["preview"]["target"]["body"] != plan.topic
                    or result["preview"]["target"]["deadline"] != int(plan.due.timestamp())):
                self.decline(result["nonce"], question=result["code"] != "action")
                return _clarify(text, "changed")
            r = _Revision(pending, origin, self.context, self.profile.scope,
                          self.platform.generation, plan, literal)
            if self._checked(r) is None:
                return refuse("changed")
            self._revision = r
            return dict(result, version=1, literal=literal)

    def capture_edit(self, nonce, version, text):
        """Issue an opaque, one-use input id. Never accept caller-supplied time or targets."""
        with self.lock:
            r = self._current(nonce, version)
            if not r:
                return refuse("stale")
            if type(text) is not str or not text.isprintable() or not 1 <= len(text) <= 256:
                return refuse("invalid")
            now = self._checked(r)
            if now is None:
                return refuse("changed")
            event = Event(self.session, self.epoch, token(), r.offer[1], text, nonce)
            self._inputs[event.id] = _Input(event, version, now)
            return dict(status="CAPTURED", ticket=event.id)

    def apply_edit(self, ticket):
        with self.lock:
            item = self._inputs.pop(ticket, None) if type(ticket) is str else None
            if item is None:
                return refuse("stale")
            event = item.event
            r = self._current(event.reply, item.version)
            if (not r or event.session != self.session or event.epoch != self.epoch
                    or event.expires != r.offer[1]):
                return refuse("stale")
            now = self._checked(r)
            if now is None or now < item.spoken:
                return refuse("changed")
            result = revise(r.plan, event.text, datetime.fromtimestamp(item.spoken, ZONE))
            if result.status in ("switch", "cancel"):
                return dict(self.decline(event.reply, question=False), reason=result.status)
            if result.status == "clarify":
                return _clarify(event.text, "calendar")
            if not result.plan or result.plan.topic != r.plan.topic:
                return dict(refuse("not_edit"), utterance=event.text)
            offset = result.change.offset_minutes
            if result.plan == r.plan or offset is not None and offset == r.offset:
                return dict(status="SAME", version=r.number)
            # Derive the entire new payload here. No submit, cancel, approval or new source event.
            due = result.plan.due
            at = self._checked(r)
            if at is None or at < now:
                return refuse("changed")
            if not future(result.plan, datetime.fromtimestamp(at, ZONE)):
                return _clarify(event.text, "past")
            payload = (r.origin, _intent(result.plan), None, "")
            target = dict(deadline=int(due.timestamp()), body=r.plan.topic,
                          local=due.strftime("%d.%m.%Y %H:%M:%S"))
            preview = dict(skill="CREATE_REMINDER", target=target, context=r.context, evidence=())
            try:
                offer = self.ask("action", payload, preview, r.offer[1], r.offer[5])
            except (OSError, sqlite3.Error):
                self.close()
                return refuse("storage")
            self._inputs.clear()
            current = replace(r, offer=self.pending, plan=result.plan, number=r.number + 1, offset=offset)
            if self._checked(current) is None:
                return refuse("changed")
            self._revision = current
            return dict(offer, version=current.number, literal=current.literal)

    def confirm(self, nonce):
        with self.lock:
            r = self._revision
            if r and self._current(nonce, r.number) and self._checked(r) is None:
                return refuse("changed")
            return super().confirm(nonce)


class ReminderConsole(Console):
    """Extra controls belong only to this laboratory client. Approval stays in Console."""

    def invoke(self, verb, *args):
        if verb == "begin_reminder" and len(args) in (1, 2):
            return self.host.begin_reminder(*args)
        if verb == "capture_edit" and len(args) == 3:
            return self.host.capture_edit(*args)
        if verb == "apply_edit" and len(args) == 1:
            return self.host.apply_edit(*args)
        return super().invoke(verb, *args)


@contextmanager
def session(now, name=None, step=lambda point: None):
    """Use only inside i06.control.sandbox with synthetic profiles and a controlled clock."""
    with closing(ReminderHost(name or "i06-" + token(), name is None, clock=lambda: now[0], step=step)) as host:
        yield ReminderConsole(host)
