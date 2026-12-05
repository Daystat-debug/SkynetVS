"""Propose a synthetic scoped term. Only an explicit confirmation can call admission."""
from dataclasses import asdict, dataclass
import re

import skynet_context_memory as policy
from skynet_natural_revision import has, mentions, words

mem = policy.mem


@dataclass(frozen=True)
class Offer:
    project: str
    scope: tuple
    alias: str
    meaning: str
    label: str
    question: str
    snapshot: str
    correction: bool
    origin: str = "inferred_from_user_words"

    def view(self):
        return asdict(self)


def delta(left, right):
    """Align a single contiguous substitution while retaining all shared words."""
    while left and right and left[0] == right[0]:
        left, right = left[1:], right[1:]
    while left and right and left[-1] == right[-1]:
        left, right = left[:-1], right[:-1]
    return " ".join(left), " ".join(right)


def propose(session, ctx, utterance):
    if not isinstance(utterance, str) or len(utterance) > 300 or not ctx.project:
        return None, "invalid_submission"
    pending = session.pending
    if not pending or pending["axis"] != "object":
        return None, "no_live_choices"
    text = utterance.casefold().replace("ё","е")
    if has(text, r"сегодня|сейчас|этот раз|этой задач|пока|может|кажется|возможно|наверно|не уверен|не запоминай"):
        return None, "temporary_or_hypothesis"
    scoped = tuple(sorted((k,v) for k,v in ctx.facets.items() if mentions(text,[v])))
    correction = has(text, r"исправ|поправ|ошиб|переимен|отныне")
    local = has(text, r"только|лишь|на стенде|в режиме")
    if local and not scoped:
        return None, "unobserved_scope"
    if not (local or scoped or has(text, r"проект|договор|запомни|всегда|впредь|постоян|принято")):
        return None, "episode_only"
    _, subject = mem.subject(session.first["parts"][pending["part"]]["text"])
    candidates = []
    for label in pending["options"]:
        alias, meaning = delta(subject, words(label))
        if alias and meaning and mentions(text, [alias]) and mentions(text, [meaning]):
            candidates.append((alias, meaning, label))
    if len(candidates) != 1:
        return None, "no_unique_alignment"
    alias, meaning, label = candidates[0]
    return Offer(ctx.project, scoped, alias, meaning, label, session.original,
                 session.first["snapshot"], correction), "proposed"


def admit(store, ctx, session, episode, offered, confirmed):
    """The host passes the offer displayed and the exact read-back explicitly accepted."""
    if offered is None or confirmed != offered or session.used:
        return "no_user_confirmation", None
    if (ctx.project != offered.project or any(ctx.facets.get(k)!=v for k,v in offered.scope)
            or session.original != offered.question or session.first["snapshot"] != offered.snapshot):
        return "context_changed", None
    src,_ = mem.dialog.loop.read_head(session.root)
    if src.commit != offered.snapshot:
        return "stale_snapshot", None
    mem.dialog.loop.head_current(src)
    if not session.pending or offered.label not in session.pending["options"]:
        return "no_live_choice", None
    prior = policy.relevant(store.records(),ctx.project)
    active = [(val,e) for key,val,e in policy.active(prior,words(offered.alias))
              if key == words(offered.alias) and e["scope"] == dict(offered.scope)]
    if active and all(val == words(offered.meaning) for val,_ in active):
        return "already_confirmed", None
    if active and not offered.correction:
        return "conflicting_agreement", None
    # The existing acquisition boundary checks full translation, live source and site.
    class ScopedWriter:
        def records(self):
            return [e for e in prior if e["scope"] == dict(offered.scope)]

        def append(self, e):
            store.append(dict(e, project=ctx.project, scope=dict(offered.scope),
                              proposal=offered.view(), origin="explicit_user_confirmation"))

    reply = "#" + str(1 + session.pending["options"].index(offered.label))
    event,answer = mem.acquire(ScopedWriter(),episode,session,reply,terms=[(offered.alias,offered.meaning)],
                          correct=[(e["id"],offered.alias) for val,e in active])
    return event["admission"], dict(id=event["id"],steps=answer["steps"])
