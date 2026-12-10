"""Induce a typed local correspondence from aligned demonstrations, without proof I/O."""
import hashlib
import itertools
import json
import re
from dataclasses import dataclass

from obligation import language
from reader import interpret


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


class Invalid(ValueError):
    """Unusable lesson or journal transition."""


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def fields(obj, *keys):
    require(isinstance(obj, dict) and set(obj) == set(keys), "unexpected_fields")


TOKEN = re.compile(r"\w+|[^\w\s]", re.UNICODE)
SIDES = (("первый", "первого", "первой", "слева"), ("второй", "второго", "справа"))
PROTECTED = set("не ни кроме исключая только до после весь всего лишь включая без".split())
TERM_BOUNDARIES = PROTECTED | set("и или из для при если когда между от именно в на".split())


@dataclass(frozen=True)
class Atom:
    kind: str
    value: object
    start: int
    end: int


def atoms(text, events):
    """Each nonspace token survives. Only exact active entity forms can span words."""
    entries = language.Ledger(events).active.values()
    forms = {tuple(t.casefold() for t in TOKEN.findall(form))
             for entry in entries if entry["head"] == "entity" for form in entry["forms"]}
    forms.discard(())
    ordered = sorted(forms, key=lambda x: (-len(x), x))
    matches = list(TOKEN.finditer(text))
    words = [match[0].casefold() for match in matches]
    out = []
    i = 0
    while i < len(words):
        word = words[i]
        end = i + 1
        kind, value = "literal", word
        form = next((f for f in ordered
                     if tuple(words[i:i+len(f)]) == f), None)
        if form and len(form) <= 4 and not (set(form) & TERM_BOUNDARIES) and all(t.isalpha() for t in form):
            kind, value, end = "term", " ".join(form), i + len(form)
        elif word == "модуле" and end < len(words) and re.fullmatch("[a-z]+", words[end]):
            kind, value, end = "area", "модуле " + words[end], end + 1
        elif any(word in forms_for_side for forms_for_side in SIDES):
            kind, value = "side", next(i for i, forms_for_side in enumerate(SIDES) if word in forms_for_side)
        elif re.fullmatch(r"[0-9]{1,3}", word):
            kind, value = "number", int(word)
        out.append(Atom(kind, value, matches[i].start(), matches[end-1].end()))
        i = end
    return out


# A teacher explanation is a single ordinary clause in this explicit fragment of 0.53.
# The placeholder names below belong solely to the engine.
GRAMMAR = {
    "source": ("source", "из {side} текста"),
    "join": ("role", "для {side} позиции склейки"),
    "prefix": ("role", "для проверки префикса"),
    "membership": ("role", "для сравнения с репликами"),
    "interval": ("conditions", "от {number} до {number} включительно"),
    "branch": ("result", "что вернёт ветвь"),
    "value": ("concept", "получить {term}"),
    "quantity": ("concept", "проверка для {term}"),
    "scope": ("domain", "в {area}"),
}


def explanation(text, events):
    seq = atoms(text, events)
    signature = " ".join(a.value if a.kind == "literal" else "{"+a.kind+"}" for a in seq)
    for name, (_, grammar) in GRAMMAR.items():
        if signature == grammar:
            values = [a.value for a in seq if a.kind != "literal"]
            require(name != "interval" or values[0] <= values[1], "reversed_interval")
            return name, values
    raise Invalid("outside_explanation_grammar")


def render(name, values):
    words = GRAMMAR[name][1].split()
    it = iter(values)
    for i, word in enumerate(words):
        if word.startswith("{"):
            value = next(it)
            if word == "{side}":
                value = (("первого", "второго") if name == "source" else ("первой", "второй"))[value]
            words[i] = str(value)
    return " ".join(words)


def demonstration(data):
    fields(data, "question", "span", "explanation", "events")
    require(isinstance(data["question"], str) and isinstance(data["explanation"], str)
            and isinstance(data["events"], list), "invalid_demonstration")
    require(isinstance(data["span"], list) and len(data["span"]) == 2 and
            all(type(v) is int for v in data["span"]), "invalid_span")
    seq = atoms(data["question"], data["events"])
    lo, hi = data["span"]
    part = [i for i, a in enumerate(seq) if a.start >= lo and a.end <= hi]
    require(part and (seq[part[0]].start, seq[part[-1]].end) == (lo, hi), "bad_highlight")
    name, values = explanation(data["explanation"], data["events"])
    return seq, part, name, values


def pattern(seq):
    return [(a.kind, a.value if a.kind == "literal" else None) for a in seq]


def infer(shows, whole=False, counter=None):
    """Infer a unique correspondence by matching columns of typed observations."""
    rows = [demonstration(show) for show in shows]
    samples = [[seq[i] for i in part] for seq, part, _, _ in rows]
    signature = pattern(samples[0])
    name = rows[0][2]
    require(all(pattern(s) == signature for s in samples)
            and all(row[2] == name for row in rows), "incompatible_examples")
    require(any(k == "literal" and str(v).isalpha() for k, v in signature), "missing_anchor")
    require(not any(k == "literal" and v in PROTECTED for k, v in signature)
            or all(show["question"][slice(*show["span"])].casefold() == show["explanation"].casefold()
                   for show in shows), "protected_modifier")
    choices = []
    output_types = re.findall(r"\{(\w+)\}", GRAMMAR[name][1])
    inputs = {i for i, (k, _) in enumerate(signature) if k != "literal"}
    require(len(inputs) == len(output_types), "unaccounted_filler")
    for j, kind in enumerate(output_types):
        columns = [i for i, (k, _) in enumerate(signature) if k == kind
                   and all(sample[i].value == row[3][j] for sample, row in zip(samples, rows))]
        require(columns, "unbound_explanation_value")
        choices.append(columns)
    alternatives = [b for b in itertools.product(*choices) if set(b) == inputs]
    if counter is not None:
        seq, part, wrong_name, wrong_values = demonstration(counter)
        sample = [seq[i] for i in part]
        require(pattern(sample) == signature, "counterexample_outside_pattern")
        alternatives = [b for b in alternatives if (name, [sample[i].value for i in b])
                        != (wrong_name, wrong_values)]
        require(alternatives, "counterexample_accepted")
    require(len(alternatives) == 1, "underdetermined_binding")
    bindings, = alternatives
    if not whole:
        require(all(len({s[i].value for s in samples}) > 1 for i in bindings), "unvaried_filler")
    seq, part, _, _ = rows[0]
    return dict(name=name, pattern=pattern(seq) if whole else signature,
                offset=part[0] if whole else 0, width=len(signature), bindings=list(bindings))


def proposal(event):
    fields(event, "step", "id", "examples", "counterexample", "scope")
    require(event["step"] == "propose" and isinstance(event["id"], str) and event["id"], "invalid_proposal")
    require(isinstance(event["scope"], str) and
            re.fullmatch(r"\*|[a-z]+", event["scope"]), "invalid_scope")
    shows = event["examples"]
    require(isinstance(shows, list) and len(shows) == 2 and
            shows[0]["question"] != shows[1]["question"], "two_distinct_examples_required")
    reason = None
    try:
        rule = infer(shows, counter=event["counterexample"])
    except Invalid as exc:
        if str(exc) not in ("unvaried_filler", "underdetermined_binding"):
            raise
        rule, reason = None, str(exc)
    for show in shows:
        lo, hi = show["span"]
        explained = show["question"][:lo] + show["explanation"] + show["question"][hi:]
        reading = interpret(explained, show["events"])
        require(reading["state"] == "unique", "incomplete_demonstration")
        candidate, = reading["candidates"]
        name, _ = explanation(show["explanation"], show["events"])
        field = GRAMMAR[name][0]
        require(any(g.get("from_") == "question" and
                    max(lo, g["span"][0]) < min(lo+len(show["explanation"]), g["span"][1])
                    for g in candidate["grounds"][field]), "unbound_demonstration")
    seq, part, _, _ = demonstration(shows[0])
    return dict(id=event["id"], scope=event["scope"], rule=rule, reason=reason, examples=shows,
                counterexample=event["counterexample"], surface=pattern([seq[i] for i in part]),
                fingerprint=digest([event, rule, reason]))


def replay(events):
    require(isinstance(events, list), "journal_must_be_an_array")
    proposed, active, used = {}, {}, set()
    for event in events:
        ident = event["id"]
        require(isinstance(ident, str) and bool(ident), "invalid_id")
        if event["step"] == "propose":
            require(ident not in proposed, "duplicate_id")
            proposed[ident] = proposal(event)
        elif event["step"] == "confirm":
            fields(event, "step", "id", "fingerprint", "replaces")
            record = proposed.get(ident)
            require(record and ident not in used and event["fingerprint"] == record["fingerprint"],
                    "stale_confirmation")
            old = event["replaces"]
            if old is not None:
                require(old in active and active[old]["scope"] == record["scope"]
                        and active[old]["surface"] == record["surface"],
                        "invalid_replacement")
                del active[old]
            active[ident] = record
            used.add(ident)
        elif event["step"] == "revoke":
            fields(event, "step", "id")
            require(ident in active, "inactive_revocation")
            del active[ident]
        else:
            raise Invalid("unknown_event")
    return active
