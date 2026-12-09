"""Closed compositional query clauses and versioned operator definitions."""
import re
from meaning import QUESTIONS, Undetermined, interpret
from skynet_concept_acquisition import Ledger


ACTIONS = {"перед склейкой": "join", "для первой позиции склейки": "join.0",
           "для второй позиции склейки": "join.1", "на проверку префикса": "prefix.receiver",
           "для сравнения с репликами": "membership.needle"}
WORDS = {"нижний регистр": "lower", "верхний регистр": "upper", "сложение регистра": "casefold",
         "убрать крайние пробелы": "strip", "сжать пробельные серии": "collapse",
         "сохранить знаки": "identity"}
SOURCES = {"левый текст": 0, "правый текст": 1, "первого текста": 0, "второго текста": 1}
CONTEXTS = {"проверке эха": "membership", "сравнении с репликами": "membership",
            "склейке": "join", "проверке префикса": "prefix"}
SPEECH_INPUT = re.compile(r"(?:текст|строка) входной (?:голосовой |речевой )?фразы до (?:нормализации|преобразования)\.", re.I)
AREA = r"(?P<area>[^,?.]+?)"
WHERE = r"(?:при (?P<context>[^,?.]+?) в|в) " + AREA
ACTION = "(?P<action>" + "|".join(ACTIONS) + ")"
SOURCE = r"(?P<source>[^,?.]+?)"
TERM = r"(?P<term>[^,?.]+?)"
VERB = r"(?P<verb>преобразуют|нормализуют|получают)"
PATTERNS = [
    re.compile(p, re.I) for p in (
        "Как " + WHERE + " " + ACTION + " " + VERB + " " + SOURCE + " в " + TERM + r"\?",
        WHERE + " как " + VERB + " " + SOURCE + " и какой " + TERM + " пойдёт " + ACTION + r"\?",
        WHERE + " как из " + SOURCE + " " + VERB + " " + TERM + " " + ACTION + r"\?",
    )
]


def entries(ledger, head, form, domain):
    return [(k, e) for k, e in ledger.active.items() if e["head"] == head and
            (domain in e["scope"] or "*" in e["scope"]) and form.casefold() in
            [s.casefold() for s in e["forms"]]]


def program(explanation):
    prefix = "Последовательно: "
    if not explanation.startswith(prefix) or not explanation.endswith("."):
        raise Undetermined("outside_text_definition_grammar")
    steps = []
    offset = len(prefix)
    for phrase in explanation[len(prefix):-1].split(", затем "):
        operation = WORDS.get(phrase)
        sign = re.fullmatch(r"(удалить везде|сохранить) знак «([,.!?:;–—-])»", phrase)
        if sign:
            operation = ("delete:" if sign[1] == "удалить везде" else "keep:") + sign[2]
        if not operation:
            raise Undetermined("unknown_text_instruction")
        steps.append(dict(op=operation, quote=phrase, span=[offset, offset + len(phrase)]))
        offset += len(phrase) + len(", затем ")
    ops = {s["op"] for s in steps}
    for op in ops:
        if op.startswith("delete:") and ("keep:"+op[7:] in ops or "сохранить знаки" in explanation):
            raise Undetermined("conflicting_sign_definition")
    return steps


def read(events, question, knowledge):
    if any(p.fullmatch(question) for p in QUESTIONS):
        m = interpret(events, question, knowledge)
        return dict(**m, theory="integer", use="interval", source_event=None)
    q = next((m for p in PATTERNS if (m := p.fullmatch(question))), None)
    if not q:
        raise Undetermined("outside_question_grammar")
    ledger = Ledger(events)
    area = q["area"].casefold()
    place = entries(ledger, "domain", area, "*")
    if len(place) > 1:
        raise Undetermined("ambiguous_domain")
    if len(place) == 1:
        domain = place[0][1]["value"]
    elif area in ("детекторе обращения", "модуле обращения"):
        domain = "hotword"
    elif re.fullmatch("модуле [a-z]+", area):
        domain = area.split()[1]
    else:
        raise Undetermined("unknown_domain")
    source = q["source"].casefold()
    senses = entries(ledger, "entity", source, domain)
    source_event = None
    if source in SOURCES:
        slot = SOURCES[source]
    elif len(senses) == 1 and SPEECH_INPUT.fullmatch(senses[0][1]["explanation"]):
        source_event = senses[0][0]
        slot = 0  # Conditional interface convention: sole ordinary positional speech input.
    else:
        raise Undetermined("unknown_source_role")
    definitions = entries(ledger, "entity", q["term"], domain)
    if len(definitions) != 1:
        raise Undetermined("no_unique_confirmed_transformation")
    event, entry = definitions[0]
    steps = program(entry["explanation"])
    if not knowledge:
        raise Undetermined("text_foundation_unavailable")
    use = ACTIONS[q["action"].casefold()]
    if q["context"] and CONTEXTS.get(q["context"].casefold()) != use.partition(".")[0]:
        raise Undetermined("unbound_action_qualifier")
    if use == "join":
        use = f"join.{slot}"
    form = dict(condition=["reached", q["action"]], boundary=["point", q["action"]],
                direction=["compute", q["verb"]], effect=["expression", q["verb"]], object=["value", q["term"]])
    return dict(theory="text", use=use, question=question, domain=domain, origin_slot=slot,
                domain_event=place[0][0] if place else None, source_event=source_event, event=event,
                explanation=entry["explanation"], program=steps, form=form,
                citations={k:dict(quote=q[k], span=list(q.span(k))) for k in q.groupdict() if q[k]})
