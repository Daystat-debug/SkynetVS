"""Laboratory preview bound to a Console. There is deliberately no approve or resubmit."""
from dataclasses import dataclass, replace
from datetime import datetime
import re

from skynet.host import Event
from skynet.profile import check, token

from .reminder import Plan, Result, initial, revise


@dataclass(frozen=True)
class Version:
    proposal: str
    number: int


@dataclass(frozen=True)
class Draft:
    original: Event
    context: str
    until: int
    version: Version
    plan: Plan
    last_offset: int | None = None


@dataclass(frozen=True)
class Reply:
    event: Event
    version: Version
    spoken_at: int


class Preview:
    """One conversation on a dedicated text-only lab client. Serialize with Host."""

    def __init__(self, client, zone):
        self.client = client
        self.zone = zone
        self.draft = self.base = None
        self.source = None
        self._issued = {}
        self._seen = set()

    def _state(self):
        h = self.client.host
        return (h.session, h.context, h.epoch, h.profile.scope, h.profile.version,
                h.platform.generation, h.stamp())

    def start(self, text, uid=None):
        h = self.client.host
        with h.lock:
            if self.base is not None or h.closed or h.pending or h.dictating() or h.blocked("CREATE_REMINDER"):
                return Result("inactive", "busy")
            at = h.ready()
            result = initial(text, datetime.fromtimestamp(at, self.zone))
            if not result.plan:
                return result
            # This entry is only for a new typed create request. Never dispatch other intents.
            skill = h.platform.language.read(text, at).skill
            if skill not in {"CREATE_REMINDER", "DENY"}:
                return Result("reject", "route")
            if skill == "DENY" and h.personal(text).state != "missing":
                return Result("reject", "personal")
            if skill == "CREATE_REMINDER":
                response = self.client.invoke("text", text, "", uid)
            else:
                # A topic containing a second time can be outside the stock grammar.
                # Preserve the unsupported result and the exact submitted event.
                event = h.event(text, uid=uid)
                response = h.submit(event)
            self.base = response
            if response.get("code") == "action":
                try:
                    pending = h.pending
                    check(pending and pending[0] == response["nonce"] and pending[2] == "action"
                          and pending[3][0].text == text and pending[3][0].session == h.session
                          and (uid is None or uid == pending[3][0].id)
                          and response["preview"]["skill"] == "CREATE_REMINDER"
                          and response["preview"]["context"] == h.context, "unexpected offer")
                    event = pending[3][0]
                    until = min(event.expires, response["until"])
                    proposal = response["nonce"]
                    target = response["preview"]["target"]
                    due = datetime.fromtimestamp(target["deadline"], self.zone)
                    body = result.plan.topic.lower().replace("ё", "е")
                    if due == result.plan.due and target["body"] == body:
                        # Keep original capitalization in the display, never mutate Host's payload.
                        result = replace(result, plan=Plan(due, result.plan.topic))
                        self.source = "host"
                    else:
                        self.source = "local-disagreement"
                finally:
                    self.client.invoke("cancel")
            elif skill == "DENY" and response.get("code") == "unsupported" and not h.pending:
                self.source = "local-unsupported"
                proposal, until = token(), event.expires
            else:
                return Result("inactive", response.get("code", "unavailable"))
            if h.pending or h.ready() >= until:
                return Result("inactive", "expired")
            self._seen.add(event.id)
            self._guard = self._state()
            self.draft = Draft(event, h.context, until, Version(proposal, 1), result.plan)
            return result

    def reply(self, text, uid=None):
        """Capture the displayed revision at input time, before any delayed delivery."""
        h = self.client.host
        with h.lock:
            if not self.draft or h.closed or uid is not None and type(uid) is not str:
                return None
            version = self.draft.version
            reply = Reply(h.event(text, version.proposal, uid), version, h.ready())
            self._issued.setdefault(reply.event.id, reply)
            return reply

    def _retire(self):
        self.draft = None
        self._issued.clear()

    def apply(self, reply):
        h = self.client.host
        with h.lock:
            draft = self.draft
            if draft is None:
                return Result("inactive", "no project")
            if h.closed or h.pending or self._state() != self._guard or h.blocked("CREATE_REMINDER"):
                self._retire()
                return Result("inactive", "changed")
            at = h.ready()
            if at >= draft.until:
                self._retire()
                return Result("inactive", "expired")
            if type(reply) is not Reply or type(reply.event) is not Event:
                return Result("reject", "unbound")
            e = reply.event
            if (e.session != draft.original.session or e.epoch != h.epoch or
                    e.reply != draft.version.proposal or reply.version != draft.version or
                    type(e.id) is not str or not re.fullmatch("[a-z0-9_-]{1,64}", e.id) or
                    type(e.expires) is not int or not at < e.expires <= at + 15):
                return Result("reject", "stale")
            if e.id in self._seen:
                return Result("reject", "consumed")
            if self._issued.get(e.id) != reply or reply.spoken_at > at:
                return Result("reject", "unbound")
            del self._issued[e.id]
            self._seen.add(e.id)
            result = revise(draft.plan, e.text, datetime.fromtimestamp(reply.spoken_at, self.zone))
            if result.plan and result.plan.due.timestamp() <= at:
                return Result("clarify", "Время уже прошло.", utterance=e.text)
            if result.status in {"switch", "cancel"}:
                self._retire()
            elif result.status == "preview":
                offset = result.change.offset_minutes
                if offset is not None and offset == draft.last_offset:
                    return Result("same", "Этот сдвиг уже учтён.", draft.plan)
                version = Version(draft.version.proposal, draft.version.number + 1)
                self.draft = replace(draft, version=version, plan=result.plan, last_offset=offset)
                # A delayed ID cannot be rebound to the new revision through reply().
                self._seen.update(self._issued)
                self._issued.clear()
            return result
