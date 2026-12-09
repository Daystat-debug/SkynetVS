"""Meaning of the two frozen theories, independent of any inspected source tree."""
from pathlib import Path
import sys

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS / "core_52"), str(TOOLS / "core_51"), str(TOOLS)]
import language
import meaning as arithmetic

ACTIONS = {value: key for key, value in language.ACTIONS.items() if value != "join"}
RESULT = {"text": "expression", "integer": "branch_consequence"}


def interval(lo, hi):
    return dict(owner="confirmed_quantity", relation="closed_interval", sign="positive",
                bounds=[lo, hi])


def shape(theory, domain, event, explanation, transformation, source, role,
          conditions, domain_event=None):
    return dict(theory=theory, domain=domain, domain_event=domain_event,
                concept=event, definition=explanation, transformation=transformation,
                source=source, role=role, conditions=conditions, result=RESULT[theory],
                boundary="reached_point")


def source(slot, event=None):
    return dict(slot=slot, binding="unrestricted" if slot is None else "positional",
                event=event)


def projection(m):
    """What the frozen reader actually understood. Preserve defaults and owners."""
    numeric = m["theory"] == "integer"
    if numeric:
        transform = dict(base=m["base"], position=m["position"], divisor=m["divisor"],
                         axiom=m["arithmetic"])
        conditions = [interval(*m["interval"])]
    else:
        transform = [step["op"] for step in m["program"]]
        context = m["citations"].get("context")
        conditions = [] if context is None else [dict(owner="consumer", relation="context",
            sign="positive", value=language.CONTEXTS[context["quote"].casefold()])]
    expected = ({"condition":"reached","object":"branch","direction":"conditional",
                 "effect":"consequence","boundary":"point"} if numeric else
                {"condition":"reached","object":"value","direction":"compute",
                 "effect":"expression","boundary":"point"})
    if {k:v[0] for k,v in m["form"].items()} != expected:
        raise ValueError("unrecognized frozen executor obligation")
    return shape(m["theory"], m["domain"], m["event"], m["explanation"], transform,
                 source(m["origin_slot"], m["source_event"]), m["use"], conditions,
                 m.get("domain_event"))


def lesson(entry):
    explanation = entry["explanation"]
    if explanation.startswith("Последовательно: "):
        return "text", [s["op"] for s in language.program(explanation)], None
    match = arithmetic.DEFINITION.fullmatch(explanation)
    if not match or match["base"].lower() not in arithmetic.BASES:
        raise language.Undetermined("outside_definition_grammar")
    base = arithmetic.BASES[match["base"].lower()]
    word = match["position"].lower()
    if word in ("десятков", "сотен") and base != 10:
        raise language.Undetermined("decimal_position_word")
    pos = int(word[-1]) if word.startswith("номер ") else arithmetic.POSITIONS[word]
    slot = {"первого":0, "второго":1}.get((match["arg"] or "").lower())
    return "integer", dict(base=base, position=pos, divisor=base**pos,
                           axiom=arithmetic.AXIOM), slot


def hints(m):
    quotes = {k:v["quote"] for k,v in m["citations"].items()}
    if m["theory"] == "integer":
        return dict(area=quotes["domain"], term=quotes["owner"])
    return dict(area=quotes["area"], term=quotes["term"], source=quotes["source"],
                context=quotes.get("context"))


def limits(ob):
    """Preflight the carrier's expressive range before constructing a sentence."""
    problems = []
    theory = ob["theory"]
    if theory not in RESULT or ob["result"] != RESULT[theory]:
        problems.append("result")
    if ob["boundary"] != "reached_point":
        problems.append("boundary")
    constraints = ob["conditions"]
    if theory == "integer":
        if ob["role"] != "interval":
            problems.append("role")
        if len(constraints) != 1:
            problems.append("conditions")
        else:
            bounds = constraints[0].get("bounds")
            if (not isinstance(bounds,list) or len(bounds)!=2 or
                    not all(type(v) is int and 0<=v<=999 for v in bounds) or
                    bounds[0]>bounds[1] or constraints[0]!=interval(*bounds)):
                problems.append("conditions")
    elif theory == "text":
        if ob["role"] not in tuple(ACTIONS):
            problems.append("role")
        if ob["source"] not in [source(i,ob["source"]["event"]) for i in (0,1)]:
            problems.append("source")
        if constraints:
            context = str(ob["role"]).partition(".")[0]
            supported = dict(owner="consumer",relation="context",sign="positive",value=context)
            if constraints != [supported]:
                problems.append("conditions")
    return problems


def render(ob, words):
    area, term = words["area"], words["term"]
    if ob["theory"] == "integer":
        rule, = [c for c in ob["conditions"] if c["relation"] == "closed_interval"]
        lo, hi = rule["bounds"]
        return f"В {area}: проверка для {term} и результат ветви, интервал от {lo} до {hi}?"
    where = f"В {area}"
    if words.get("context"):
        where = f"При {words['context']} в {area}"
    origin = words.get("source")
    if origin is None:
        origin = ("первого текста", "второго текста")[ob["source"]["slot"]]
    return f"{where} как из {origin} получают {term} {ACTIONS[ob['role']]}?"
