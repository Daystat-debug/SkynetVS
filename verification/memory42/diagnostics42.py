"""Supplementary checks written after the registered run. Exclude from its counts."""
from copy import deepcopy
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine42 import interpret, project, review, train
from check42 import check, verify
from courses42 import development, lesson
from entry42 import MODES, digest, encode, local


def trace(mode):
    base = development()[0][0]
    lessons = base["course"]["lessons"]
    q = base["questions"][1]
    # The author named in the counterexample was incorrect. Retire that ticket,
    # then submit the same contrast in a new lesson under its actual source.
    course = dict(id="correction", lessons=[lessons[0], lessons[6], lessons[3], dict(lessons[3], source="beta")])
    book = train(course, mode)
    correction = [[2, "negative"]]
    questions = [
        dict(q, at=3), dict(q, at=3, source="beta"),
        dict(q, at=4, retract=correction), dict(q, at=4, source="beta", retract=correction),
        dict(q, at=4, withdraw=[2]), dict(q, at=4, source="beta", withdraw=[3]),
    ]
    expected = [None, True, True, None, None, None]
    decisions = []
    for query, answer in zip(questions, expected, strict=True):
        result = review(book, query)
        verify(project(book), interpret(query), result)
        check(result["memory"] is answer, "correction")
        decisions.append(result)
    # Changing a never-received reply must not change any field in this book.
    other = deepcopy(course)
    other["lessons"][0]["probe"] = ["Папка Ива не сухая."]
    check(train(other, mode) == book, "hidden answer")
    # Change every relevant identifier, retaining the same co-reference.
    renamed = deepcopy(course)
    renamed["id"] = "unused"
    for item in renamed["lessons"]:
        item["source"] = "other" if item["source"] == "alpha" else "new"
        item["period"] = "alternate"
        for field in ("positive", "negative"):
            item[field] = [s.replace("Ива", "Лёд").replace("Бук", "Ёж") for s in item[field]]
    new = train(renamed, mode)
    for query, previous in zip(questions, decisions, strict=True):
        query = dict(query, source="other" if query["source"] == "alpha" else "new", period="alternate",
                     context=[s.replace("Текст", "Рассвет") for s in query["context"]],
                     query=query["query"].replace("Текст", "Рассвет"))
        latest = review(new, query)
        verify(project(new), interpret(query), latest)
        check(all(previous[f] == latest[f] for f in ("admitted", "blocked", "supports", "memory")), "names")
    # Explicitly exercise the cycle refusal, even with an independent fact in context.
    inverse = lesson("Когда папка считается «копия», она называется «дублет».",
                     ["Папка Лист — копия.", "Папка Лист — дублет."],
                     ["Папка Нота не считается «копия».", "Папка Нота не считается «дублет»."])
    cycle_book = train(dict(id="cycle", lessons=[lessons[2], inverse]), mode)
    direct = dict(q, context=["Папка Текст — дублет."], at=2)
    for withdraw, reason in (([], "cycle"), ([1], "proved")):
        query = dict(direct, withdraw=withdraw)
        decision = review(cycle_book, query)
        verify(project(cycle_book), interpret(query), decision)
        check(decision["reason"] == reason, "cycle")
    return dict(book=book, questions=questions, decisions=decisions, hidden=True, rename=True, cycle=True)


if __name__ == "__main__":
    raw = encode({mode: trace(mode) for mode in MODES}) + b"\n"
    with local(sys.argv[1]).open("xb") as file:
        file.write(raw)
    print(digest(raw))
