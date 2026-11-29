"""Experimental free reply over the existing two-Task, five-file research host."""
from copy import deepcopy
import re
from time import monotonic

import skynet_goal_revision as base

d, loop = base.d, base.loop
words = d.choice.words


def has(text, pattern):
    return bool(re.search(r"\b(?:" + pattern + r")", text, re.I))


def mentions(text, labels):
    return list(dict.fromkeys(l for l in labels if l and d.choice.contains(words(text), words(l))))


def kind_of(text):
    features = {"caller": r"вызывающ|кто вызыва|мест[оа] вызова",
                "condition": r"услови|когда|при как",
                "arguments": r"аргумент|параметр|что переда",
                "site": r"строк|мест[оа] (?:записи|в коде)|где"}
    hits = [k for k, p in features.items() if has(text, p)]
    return hits[0] if len(hits) == 1 else None


def reference(text):
    return has(text, r"так(?:им|ого|ое|ой|ом)\s+сообщ|эт(?:им|ого|ом)\s+сообщ|для него\b|для нее\b|это происходит|того же|этот же")


def address(plan, text, candidates, focus, contextual):
    active = [s for s in plan.slots if s["active"]]
    constraints = []
    for ix, stem in enumerate(("перв", "втор", "трет", "четверт")):
        if has(text, stem + r"(?:ый|ая|ое|ому|ом|ую|ого|ой)\b"):
            constraints.append({active[ix]["id"]} if ix < len(active) else set())
    if contextual and has(text, r"последн"):
        constraints.append({active[-1]["id"]} if active else set())
    if contextual and has(text, r"предыдущ|к нему|для него|для нее|там же"):
        if focus is not None:
            constraints.append({focus})
    if candidates:
        constraints.append({s["id"] for s in active if plan.target(s) in candidates})
    if constraints:
        ids = set.intersection(*constraints)
    elif contextual and plan.prompt():
        ids = {plan.prompt()["part"]}
    else:
        ids = {s["id"] for s in active}
    return next(iter(ids)) if len(ids) == 1 else None


def parse_edit(plan, sentence, focus=None, contextual=True):
    text = sentence.casefold().replace("ё", "е").strip()
    if not text or has(text, r"возможно|наверное|не уверен|может быть"):
        return None
    if has(text, r"не (?:добав|меня|замен|убир|сним|отмен|исключ|исправ)"):
        return None
    labels = mentions(text, [c[0] for c in plan.dialog.cards])
    # Preserve order of mentions when contrasting the old and new object.
    labels.sort(key=lambda l: text.find(l.casefold().replace("ё", "е")))
    quoted = d.goals.quoted(text)
    if any(not any(words(q) == words(l) for l in labels) for q in quoted):
        return None
    kind = kind_of(text)
    cancel = has(text, r"убер|сним[иа]|исключ|отмени|отменя|пропуст|больше не нуж|отброс")
    add = has(text, r"добав|дополни|также|заодно|еще")
    restrict = re.search(r"\b(только\s+.+)$", text)
    replace = has(text, r"замен|вместо|поменя|исправ|друг(?:ой|ое)|имел[аи]? в виду|переключ")
    if sum((cancel, add, bool(restrict))) > 1 or (cancel and kind and labels):
        return None
    if len(labels) > 2 or (len(labels) == 2 and not replace):
        return None
    new_object = bool(labels) and not (cancel or add or kind or restrict)
    pending = plan.prompt()
    if new_object and not replace and not (pending and pending["axis"] == "object"):
        return None
    anchors = labels[:-1] if new_object else labels
    # “вместо X ... Y” and “X на Y” specify the old referent first.
    if len(labels) == 2 and not contextual:
        return None
    i = address(plan, text, anchors, focus, contextual)
    if i is None:
        return None
    s = plan.slots[i]
    if cancel:
        return ["cancel", i, None]
    if add:
        return ["add", i, kind] if kind else None
    if restrict:
        return ["constraint", i, restrict[1]]
    if new_object:
        return ["change_object" if plan.target(s) else "clarify_object", i, labels[-1]]
    if kind:
        return ["change_kind" if s["kind"] else "clarify_kind", i, kind]
    return None


class Conversation(base.Investigation):
    def __init__(self, root, question, *, contextual=True):
        super().__init__(root, question)
        self.contextual = contextual
        self.decisions = []
        if contextual:
            for i, s in enumerate(self.slots):
                if i and not self.target(s) and not d.goals.quoted(s["text"]) and reference(s["text"]):
                    preceding = [p for p in self.slots[:i] if self.target(p)]
                    if len({self.target(p) for p in preceding}) == 1 and preceding:
                        s.update(parent=preceding[-1]["id"], object_origin="discourse_reference")
                        if not s["kind"] and kind_of(s["text"]):
                            s.update(kind=kind_of(s["text"]), kind_origin="explicit_result_on_reference")

    def edit(self, event):
        if event[0] == "constraint":
            _, i, value = event
            if not self.slots[i]["active"] or not isinstance(value,str) or not 0 < len(value) <= 160:
                raise ValueError("invalid_constraint")
            self.slots[i]["constraint"] = value
            self.history.append(list(event))
        else:
            self.change(event)

    def receive(self, reply):
        """One bounded user submission. Clauses edit the draft before one research call."""
        if self.used or self.decisions:
            raise ValueError("submission_consumed")
        focus = None
        segments = [p.strip() for p in re.split(r"[;.!?\n]+", reply) if p.strip()]
        if not (0 < len(reply) <= 300 and 0 < len(segments) <= 4):
            segments = [""]
        for part in segments:
            event = parse_edit(self, part, focus, self.contextual)
            if event:
                try:
                    self.edit(event)
                    focus = event[1]
                except ValueError:
                    event = None
            self.decisions.append(dict(text=part, event=event, origin="interpreted_user_text"))
            if not event:
                # Later anaphora must not refer through an unresolved change.
                break

    def finish(self):
        initially_valid = self.failure is None
        prior_bank = deepcopy(self.bank)
        prior_objects = deepcopy(self.objects)
        start = monotonic()
        out = self.continue_task()
        error = out.get("reason")
        if initially_valid and out["state"] == "failed" and error not in ("stale_snapshot","cancelled") and self.snapshot:
            # Republish only the first Task's receipts, verified again against current HEAD.
            # This is a publication check; it cannot issue a research Task or retry one.
            try:
                src, _ = loop.read_head(self.root)
                if src.commit != self.snapshot:
                    raise loop.host.Rejected("stale_snapshot")
                for facts in prior_bank.values():
                    for fact in facts:
                        for ref in fact["refs"]:
                            loop.host.checked_item(src, ref)
                loop.head_current(src)
                if monotonic() - start >= loop.TIME_LIMIT:
                    raise loop.host.Rejected("publication_deadline")
                self.bank, self.objects, self.failure = prior_bank, prior_objects, None
                out = self.answer()
                out["reason"] = "continuation_incomplete:" + str(error)
                out["state"] = "partial" if any(p["claims"] for p in out["parts"]) else "insufficient"
            except (loop.host.Rejected, OSError, ValueError):
                return dict(state="failed", parts=[], snapshot=None, reason="cannot_revalidate", steps=self.second_steps)
        if any(not entry["event"] for entry in self.decisions) and out["state"] != "failed":
            out.update(state="partial" if any(p["claims"] for p in out["parts"]) else "insufficient",
                       reason="clarify_revision", clarification="Какую часть вопроса и какое изменение вы имели в виду?")
        return out
