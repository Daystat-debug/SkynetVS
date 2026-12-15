"""CL4 texts plus a separate two-role rail relation. No course data."""
from itertools import product
import re

from cl4_language import PROPS, consume, original, parts
from cl4_dialogue import assess, observe, parse, question, receive, respond
from cl4_expand import extensions
from cognitive_core import digest, learned, stop


def _entity(text, tokens, role, variables):
    if variables:
        return "?" + role
    if not tokens or not re.fullmatch("[а-я]{1,28}", tokens[0][0]) or not text[tokens[0][1]].isupper():
        return None
    return role + ":" + original(text, tokens.pop(0))


def _rail_clause(text, group, variables, seen):
    tokens = group.copy()
    role = tokens.pop(0)[0]
    if role in ("он", "она") and variables:
        role = "поезд" if role == "он" else "станция"
        if "?" + role not in seen:
            return []
    if role not in ("поезд", "станция"):
        return []
    subject = _entity(text, tokens, role, variables)
    sign = "-" if consume(tokens, "не") else "+"
    if not subject or not tokens:
        return []
    direct = role == "поезд"
    pair = ("обслуживает", "станцию") if direct else ("принимает", "поезд")
    if consume(tokens, *pair):
        obj = _entity(text, tokens, "станция" if direct else "поезд", variables)
        args = (subject, obj) if direct else (obj, subject)
        return [[sign, "обслуживает", *args]] if obj and not tokens else []
    if tokens[0][0] in ("это", "считается", "называется", "—"):
        tokens.pop(0)
        if sign == "+" and consume(tokens, "не"):
            sign = "-"
        if len(tokens) == 3 and tokens[0][0] == "«" and tokens[-1][0] == "»":
            tokens = tokens[1:2]
        if len(tokens) != 1 or not re.fullmatch("[а-я]{2,28}", tokens[0][0]):
            return []
        if any(tokens[0][0] in forms for forms in PROPS.values()):
            return []
        return [[sign, original(text, tokens[0]), subject]]
    return [[sign, p, subject] for p, forms in PROPS.items()
            if len(tokens) == 1 and tokens[0][0] in forms]


def readings(text):
    legacy = parse(text, False)
    if legacy:
        return legacy
    for body, head, guard in parts(text):
        seen = set()
        groups = [*body, head] + ([guard] if guard else [])
        alternatives = []
        for i, group in enumerate(groups):
            choices = _rail_clause(text, group, bool(body), seen)
            if not choices:
                return []
            roles = set(choices[0][2:])
            if body and i >= len(body) and not roles <= seen:
                return []
            seen.update(roles)
            alternatives.append(choices)
        trees = [dict(body=list(path[:len(body)]), head=path[len(body)], unless=path[-1] if guard else None)
                 for path in product(*alternatives)]
        return trees if len(trees) <= 32 else []
    return []


def atoms(values):
    result = []
    for text in values:
        choices = readings(text)
        if len(choices) != 1 or choices[0]["body"]:
            return None
        result.append(choices[0]["head"])
    return result


def acquire(event, lesson, mode, structured=False):
    """Same questions, refinement and order as cl4_dialogue + cl4_expand.

    Keep the raw texts in the Core transcript. The evaluator alone uses the
    alternative structured channel and only after freezing text predictions.
    """
    if mode not in ("narrow", "adaptive", "full"):
        raise ValueError("mode")
    text = lesson["text"]
    choices = text if structured else readings(text)
    state = dict(episode=digest([event, text]), cost=0, history=[], event=event,
                 source=text if structured else learned(event, text), options=choices,
                 tree=None, saved=False, usable=False)

    def query(kind, prompt, proposal):
        q = question(state, kind, prompt, proposal)
        return receive(state, respond(q, lesson[kind]))

    def sample(kind, prompt, proposal):
        value = query(kind, prompt, proposal)
        return value if structured else atoms(value)

    if not choices:
        return stop(state, "unsupported")
    if len(choices) > 1:
        reply = query("clarify", "Уточните смысл, повторив фразу без неоднозначности.", choices)
        picked = (reply if structured else readings(reply)) if reply else []
        if len(picked) != 1 or picked[0] not in choices:
            return stop(state, "ambiguous")
        choices = picked
    base = state["tree"] = choices[0]
    if query("consent", "Сохранить это чтение для проверки?", base) is not True:
        return stop(state, "declined")
    state["saved"] = True
    is_rule = bool(base["body"])
    yes = sample("positive", "Приведите пример с условиями и выводом." if is_rule else
                 "Каким вторым наблюдением подтверждается факт?", base)
    options = extensions(base, yes) if mode == "full" else []
    no = sample("negative", "Приведите контрастный случай с противоположным исходом.", base) if is_rule else []
    status = assess(base, yes, no)
    state.update(yes=yes, no=no, usable=status == "supported")
    stop(state, status)
    if not is_rule or "probe" not in lesson:
        return state
    challenged = status == "counterexample"
    if mode == "adaptive" and challenged:
        options = extensions(base, yes)
    search = state["search"] = dict(initial=[base] + (options if mode == "full" else []),
                                    original=base, challenged=challenged, alternatives=options)
    if not challenged or not options:
        return state
    trials = search["trials"] = [dict(tree=t, assessment=assess(t, yes, no)) for t in options]
    rest = [trial for trial in trials if trial["assessment"] != "counterexample"]
    if len(rest) > 1:
        probe = sample("probe", "Покажите отказ при разных значениях спорных признаков.",
                       [trial["tree"]["body"][-1] for trial in rest])
        for trial in rest:
            trial["probe"] = observe(trial["tree"], probe, False)
        if not probe or any(not r["probe"] or 0 in r["probe"]["tests"] for r in rest):
            return stop(state, "unresolved")
        rest = [trial for trial in rest if -1 in trial["probe"]["tests"]]
    if len(rest) != 1 or rest[0]["assessment"] != "supported":
        return stop(state, "unresolved")
    chosen = rest[0]["tree"]
    if query("approve", "Сохранить проверенное уточнение отдельно?", chosen) is not True:
        return stop(state, "revision_declined")
    state.update(tree=chosen, usable=True)
    return stop(state, "revised")
