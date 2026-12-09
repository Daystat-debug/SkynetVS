"""Closed read-only language and positional-arithmetic contract for Core 0.51."""
import re

from skynet_concept_acquisition import Ledger


class Undetermined(ValueError):
    """The available evidence does not establish a result."""


BASES = {"двоичный": 2, "восьмеричный": 8, "десятичный": 10, "шестнадцатеричный": 16}
POSITIONS = {"единиц": 0, "десятков": 1, "сотен": 2}
NUMBERS = {"нуля": 0, "одного": 1, "двух": 2, "трёх": 3, "четырёх": 4,
           "пяти": 5, "шести": 6, "семи": 7, "восьми": 8, "девяти": 9}
DOMAINS = {"парсере длительности": "duration", "модуле арифметики": "arithmetic"}
DOMAIN = r"В (?P<domain>[^.?!,:]+?)"
RANGE = r"(?:диапазон|интервал) от (?P<lo>\w+) до (?P<hi>\w+)"
REQUEST = r"(?P<direction>условие|проверка) для (?P<owner>[^.?!,:]+?) и (?P<effect>(?:исход|результат) ветви)"
QUESTIONS = [re.compile(pattern, re.I) for pattern in (
    DOMAIN + r" (?:интересует|рассматривается) " + RANGE + r"\. Каковы " + REQUEST + r"\?",
    DOMAIN + r": " + REQUEST + r", " + RANGE + r"\?",
)]
DEFINITION = re.compile(
    r"(?P<base>\w+) разряд (?P<position>единиц|десятков|сотен|номер [0-7]) "
    r"(?P<magnitude>абсолютного числа)"
    r"(?: в целом представлении (?P<arg>первого|второго) аргумента)?"
    r"(?:, используемый при (?P<usage>[а-яё]+))?\.", re.I)
AXIOM = "positional-v1: digit(b,k,n) = (abs(n) // b**k) % b; n integer"


def cited(match, key):
    return dict(quote=match[key], span=list(match.span(key)))


def numeral(word):
    key = word.casefold()
    if key in NUMBERS:
        return NUMBERS[key]
    if re.fullmatch(r"[0-9]{1,3}", key):
        return int(key)
    raise Undetermined("unknown_bound")


def interpret(events, question, arithmetic):
    q = next((m for pattern in QUESTIONS if (m := pattern.fullmatch(question))), None)
    if not q:
        raise Undetermined("outside_question_grammar")
    area = q["domain"].casefold()
    if area in DOMAINS:
        domain = DOMAINS[area]
    elif re.fullmatch(r"модуле [a-z]+", area):
        domain = area.split()[1]
    else:
        raise Undetermined("unknown_domain")
    lo, hi = numeral(q["lo"]), numeral(q["hi"])
    if lo > hi:
        raise Undetermined("reversed_interval")
    ledger = Ledger(events)
    senses = [(i, e) for i, e in ledger.active.items() if e["head"] == "entity"
              and domain in e["scope"] and q["owner"].casefold() in
              {s.casefold() for s in e["forms"]}]
    if len(senses) != 1:
        raise Undetermined("no_unique_confirmed_sense")
    ident, entry = senses[0]
    definition = entry["explanation"]
    m = DEFINITION.fullmatch(definition)
    if not m or m["base"].casefold() not in BASES:
        raise Undetermined("outside_definition_grammar")
    b = BASES[m["base"].casefold()]
    position = m["position"].casefold()
    if position in ("десятков", "сотен") and b != 10:
        raise Undetermined("decimal_position_word")
    k = int(position[-1]) if position.startswith("номер ") else POSITIONS[position]
    if not arithmetic:
        raise Undetermined("positional_foundation_unavailable")
    if lo >= b:
        raise Undetermined("interval_contains_no_digit")
    arg = {"первого": 0, "второго": 1}.get((m["arg"] or "").casefold())
    frame = dict(condition=["reached", q["effect"]], boundary=["point", q["effect"]],
                 direction=["conditional", q["direction"]], object=["branch", q["effect"]],
                 effect=["consequence", q["effect"]])
    return dict(question=question, domain=domain, citations={key: cited(q, key) for key in q.groupdict()},
                attachment="one interval; condition for the confirmed owner; closed integer endpoints",
                interval=[lo, hi], event=ident, explanation=definition,
                definition_citations={key: cited(m, key) for key in m.groupdict() if m[key]},
                arithmetic=AXIOM, base=b, position=k, divisor=b**k, origin_slot=arg, form=frame)
