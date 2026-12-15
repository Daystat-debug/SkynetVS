"""New public Russian contrasts. Marked spans and keys are fixed independently
of CL4's tokenizer, lexicon, reading order and tree builder.
"""
import json
import re

from cl4_language import readings
from cl4_dialogue import parse


def tree(head, *body, unless=None):
    """Space-delimited signed atoms in the annotations, in source order."""
    return dict(body=[a.split() for a in body], head=head.split(),
                unless=unless.split() if unless else None)


def material():
    cases = []

    def add(group, marked, *gold):
        pieces = re.split(r"\[([^\[\]]+)\]", marked)
        text, spans = "", []
        for i, part in enumerate(pieces):
            if i % 2:
                spans.append(dict(from_="clause", span=[len(text), len(text) + len(part)], quote=part))
            text += part
        if not spans or any(len(spans) != 1 + len(t["body"]) + bool(t["unless"]) for t in gold):
            raise ValueError(marked)
        rule = "conditional" if len(spans) > 1 else "assertion"
        cases.append(dict(group=group, text=text, gold=list(gold),
                          citations=spans + [dict(from_="contract", rule=rule)]))

    # Distinct spellings, identical names across types, negated containment and
    # inverted locatives. No substitution through the CL4 vocabulary.
    add("fact", "[Папка Мёд проверена].", tree("+ проверена папка:мёд"))
    add("fact", "[Папка Мед не проверена].", tree("- проверена папка:мед"))
    add("fact", "[Теплица Крона не тёплая].", tree("- теплая теплица:крона"))
    add("fact", "[Саженец Крона привит].", tree("+ привит саженец:крона"))
    add("fact", "[Папка Риф не лежит в витрине Риф].", tree("- в папка:риф витрина:риф"))
    add("fact", "[Витрина Риф не содержит папку Риф].", tree("- в папка:риф витрина:риф"))
    add("fact", "[В витрине Риф не лежит папка Риф].", tree("- в папка:риф витрина:риф"))
    add("fact", "[В теплице Клён растёт саженец Яр].", tree("+ в саженец:яр теплица:клён"))
    add("fact", "[Саженец Клён не растёт в теплице Яр].", tree("- в саженец:клён теплица:яр"))
    add("fact", "[Саженец Яр не считается «янтарь»].", tree("- янтарь саженец:яр"))
    add("fact", "[Папка Риф — не «венок»].", tree("- венок папка:риф"))
    add("fact", "[Папка Риф — «венок»].", tree("+ венок папка:риф"))

    folder = "+ в ?папка ?витрина"
    seed = "+ в ?саженец ?теплица"
    add("rule", "Если [папка не опечатана], то [она проверена].",
        tree("+ проверена ?папка", "- опечатана ?папка"))
    add("rule", "Если [папка опечатана], то [она не проверена].",
        tree("- проверена ?папка", "+ опечатана ?папка"))
    add("rule", "Когда [саженец не растёт в теплице], [он не привит].",
        tree("- привит ?саженец", "- в ?саженец ?теплица"))
    add("rule", "Когда [саженец растёт в теплице], [она не закрыта].",
        tree("- закрыта ?теплица", seed))
    add("rule", "Если [в теплице растёт саженец] и [она не освещена], то [он болен].",
        tree("+ болен ?саженец", seed, "- освещена ?теплица"))
    add("rule", "Если [теплица не освещена] и [в теплице растёт саженец], то [он болен].",
        tree("+ болен ?саженец", "- освещена ?теплица", seed))
    add("rule", "Если [витрина не содержит папку], то [папка не считается «венок»].",
        tree("- венок ?папка", "- в ?папка ?витрина"))
    add("rule", "Если [папка проверена], то [она опечатана], кроме случая, когда [она сухая].",
        tree("+ опечатана ?папка", "+ проверена ?папка", unless="+ сухая ?папка"))
    add("rule", "Если [папка проверена], то [она опечатана], кроме случая, когда [она не сухая].",
        tree("+ опечатана ?папка", "+ проверена ?папка", unless="- сухая ?папка"))
    add("rule", "Если [саженец привит] и [он не болен], то [он — «янтарь»], кроме случая, когда [он сух].",
        tree("+ янтарь ?саженец", "+ привит ?саженец", "- болен ?саженец", unless="+ сухая ?саженец"))

    nouns = ("?папка", "?витрина")
    senses = ("отперта", "доступна")
    add("ambiguous", "[Теплица Клён не открыта].",
        *(tree(f"- {p} теплица:клён") for p in senses))
    add("ambiguous", "Когда [в витрине лежит папка], [она не проверена].",
        *(tree(f"- проверена {n}", folder) for n in nouns))
    add("ambiguous", "Если [витрина содержит папку], то [она не открыта].",
        *(tree(f"- {p} {n}", folder) for p in senses for n in nouns))
    add("ambiguous", "Если [папка лежит в витрине] и [она не открыта], то [витрина освещена].",
        *(tree("+ освещена ?витрина", folder, f"- {p} {n}") for p in senses for n in nouns))
    add("ambiguous", "Когда [папка лежит в витрине], [папка сухая], кроме случая, когда [она открыта].",
        *(tree("+ сухая ?папка", folder, unless=f"+ {p} {n}") for p in senses for n in nouns))
    add("ambiguous", "Когда [теплица не открыта], [она не освещена].",
        *(tree("- освещена ?теплица", f"- {p} ?теплица") for p in senses))

    # Strict rejection policy beyond the registered language. In particular,
    # agreement, reserved terms, malformed negation and case are scored apart.
    add("boundary", "[Папка Риф не не сухая].")
    add("boundary", "[Не всякая теплица освещена].")
    add("boundary", "[Неверно, что саженец Яр привит].")
    add("boundary", "[Витрина Риф содержит саженец Яр].")
    add("boundary", "[Папка риф сухая].")
    add("boundary", "[Она не опечатана].")
    add("boundary", "Если [папка сухая], то [он проверен].")
    add("boundary", "[Папка Риф сух].")
    add("boundary", "[Саженец Яр больна].")
    add("boundary", "[Витрина Риф — «теплая»].")
    add("boundary", "[Витрина Риф — «тёплая»].")
    add("boundary", "[Папка Риф не считается не].")
    return cases


def compare(gold, actual):
    def key(t):
        return json.dumps(t, ensure_ascii=False, sort_keys=True)

    expected, found = set(map(key, gold)), set(map(key, actual))
    return dict(exact=expected == found, first=expected == set(map(key, actual[:1])),
                extra=len(found - expected), missing=len(expected - found),
                false_unique=len(found) == 1 and found != expected)


def run():
    cases = material()
    if len({c["text"] for c in cases}) != len(cases):
        raise ValueError("duplicate language item")
    rows = []
    for case in cases:
        text = case["text"]
        options = readings(text)
        parsed = parse(text, False)
        raw = [o["obligation"] for o in options]
        bad = sum(o["wording"] != text or o["grounds"] != case["citations"] for o in options)
        rows.append(dict(**case, options=options, parsed=parsed, bad_citations=bad,
                         raw_score=compare(case["gold"], raw), parse_score=compare(case["gold"], parsed)))

    def totals(group):
        result = dict(texts=len(group), candidates=sum(len(r["options"]) for r in group),
                      bad_citations=sum(r["bad_citations"] for r in group))
        for score in ("raw_score", "parse_score"):
            result[score] = {k: sum(r[score][k] for r in group) for k in group[0][score]}
        return result

    summary = {k: totals([r for r in rows if r["group"] == k])
               for k in ("fact", "rule", "ambiguous", "boundary")}
    summary["in_scope"] = totals([r for r in rows if r["group"] != "boundary"])
    errors = [dict(index=i, text=r["text"], group=r["group"])
              for i, r in enumerate(rows)
              if r["bad_citations"] or not r["raw_score"]["exact"] or not r["parse_score"]["exact"]]
    return dict(summary=summary, rows=rows, counterexamples=errors)
