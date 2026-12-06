"""Controlled vocabulary acquisition. Inference accepts only a question string."""
from collections import defaultdict
import re

import eval_context_ceiling as prior

old = prior.old
relation = old.new
FIELDS = dict(d="domain", k="kind", s="source", t="target")


def annotated(line):
    hint = {}

    def capture(match):
        field, value, quote = match.groups()
        key = FIELDS[field]
        if key in hint:
            raise ValueError("duplicate annotation")
        hint[key] = [value, quote]
        return quote

    q = re.sub(r"<([dkst]):([a-z ]+):([^<>]+)>", capture, line)
    if "<" in q or ">" in q or hint and set(hint) != set(FIELDS.values()):
        raise ValueError(line)
    return dict(q=q, hint=hint or None)


def contains(q, phrase):
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", q, re.I) is not None


class Ledger:
    """Ordered replay of operator proposals, confirmations and explicit revisions."""

    def __init__(self, events=()):
        self.log = []
        self.pending = {}
        self.active = {}
        self.seen = set()
        for event in events:
            self.apply(event)

    def apply(self, event):
        ident, step = event["id"], event["step"]
        if (ident, step) in self.seen:
            raise ValueError("duplicate event")
        if step == "explain":
            if (ident, "ask") not in self.seen:
                raise ValueError("unsolicited explanation")
            self.pending[ident] = event["entry"]
        elif step == "confirm":
            entry = self.pending[ident]
            previous = event["replaces"]
            if previous:
                obsolete = self.active[previous]
                if (obsolete["head"], obsolete["scope"], obsolete["forms"]) != (
                    entry["head"], entry["scope"], entry["forms"]
                ):
                    raise ValueError("revision must identify the same scoped term")
                del self.active[previous]
            self.active[ident] = self.pending.pop(ident)
        elif step != "ask":
            raise ValueError(step)
        self.seen.add((ident, step))
        self.log.append(event)

    def senses(self, phrase, domain=None):
        def applicable(row):
            return (domain is None or "*" in row["scope"] or domain in row["scope"])

        return sorted({(row["head"], row["value"]) for row in self.active.values()
                       if phrase in row["forms"] and applicable(row)})

    def examples(self):
        return [r["example"] for r in self.active.values()]


class AnchoredDecoder(relation.Decoder):
    """Reuse the old joint role decoder with exact confirmed mention candidates."""

    def __init__(self, bank, weights, ledger):
        forms = {s for r in ledger.active.values() for s in r["forms"]}
        width = max([bank["width"], *(len(s.split()) for s in forms)])
        super().__init__({**bank, "width": width}, weights)
        self.anchors = {s: ledger.senses(s) for s in forms}

    def candidates(self, words, windows):
        options = super().candidates(words, windows)
        for span in windows:
            for head, value in self.anchors.get(span.quote.casefold(), ()):
                options[head].insert(0, (6.0, value, span))
        return options


class Reader:
    def __init__(self, ledger, arm, frozen, batch=None):
        self.ledger, self.arm, self.frozen = ledger, arm, frozen
        self.forms = {s for row in [*ledger.active.values(), *ledger.pending.values()]
                      for s in row["forms"]}
        self.memory = None
        if arm == "frozen":
            return
        if arm == "batch":
            bank, weights = batch["bank"], batch["weights"]
        else:
            samples = old.examples(4) + ledger.examples()
            bank = relation.phrasebank(samples)
            weights = frozen.weights if arm == "sequential" else None
            if arm == "memory":
                self.memory = old.Memory(samples)
        self.decoder = AnchoredDecoder(bank, weights, ledger)

    def predict(self, q, cut):
        if self.arm == "frozen":
            return prior.core_hint(self.frozen, q)
        hits = {f for f in self.forms if contains(q, f)}
        if old.either(q) or any(t.casefold() not in self.forms and
                                t.casefold() not in self.frozen.bank["entries"]
                                for t in re.findall("«([^»]+)»", q)):
            return None
        if not hits and self.arm != "batch":
            return prior.core_hint(self.frozen, q)
        if cut is None or any(not self.ledger.senses(s) for s in hits):
            return None
        hint, margin = self.decoder.decode(q)
        if margin <= cut:
            hint = self.memory.nearest(q, 0.55) if self.memory else None
        if not hint:
            return None
        for s in hits:
            senses = self.ledger.senses(s, hint["domain"][0])
            actual = {("entity" if f in ("source", "target") else f, value)
                      for f, (value, quote) in hint.items() if quote.casefold() == s}
            if len(senses) != 1 or senses[0] not in actual:
                return None
        return hint
