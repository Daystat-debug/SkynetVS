"""Open paired courses. Each worker receives just one projection."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cognitive_trials import batch, require, save
from cl4_read_trials import LANGUAGE
from cl4_courses import P, S, courses, example, invert
from cl4_lessons import tree

ENGINE = LANGUAGE + ["cl4_dialogue.py", "cl4_expand.py", "cl4_reason.py", "cl4_static.py", "cl4_worker.py"]
ARMS = ("memory", "exact", "scratch", "empty", "static", "structured", "oracle")
MODES = ("narrow", "adaptive", "full")


def work(rows):
    return batch("cl4_worker.py", rows)


def training(course):
    return dict(id=course["id"], lessons=[x["input"] for x in course["lessons"]])


def review(course):
    return [dict(context=q["context"], query=q["query"], withdraw=q["withdraw"]) for q in course["queries"]]


def compare(cases):
    books = work([dict(teach=training(c), mode="adaptive") for c in cases])
    singles = work([dict(teach=dict(id=c["id"], lessons=[c["lessons"][-1]["input"]]), mode="adaptive")
                    for c in cases])
    texts = work([dict(book=b, questions=review(c)) for c, b in zip(cases, books, strict=True)])
    references = iter(batch("cl4_dialogue.py", [
        dict(event=[c["id"], i], lesson=x["structured"], structured=True)
        for c in cases for i, x in enumerate(c["lessons"])]))
    rows = []
    gold_tasks = []
    for c, book, answers in zip(cases, books, texts, strict=True):
        reference = [next(references) for _ in book]
        single = singles[len(rows)][0]
        require(all(single["session"][k] == book[-1]["session"][k] for k in ("tree", "usable", "cost")))
        rows.append(dict(course=c, book=book, scratch=single, reference=reference, answers=answers))
        for q in c["queries"]:
            for pool in (reference, [x["expected"] for x in c["lessons"]]):
                source = {str(i): s["tree"] for i, s in enumerate(pool) if s["usable"] and i not in q["withdraw"]}
                gold_tasks.append(dict(knowledge=source, context=q["atoms"], goal=q["goal"]))
    answers = iter(work(gold_tasks))
    for row in rows:
        for a in row["answers"]:
            a.update(structured=next(answers)["answer"], oracle=next(answers)["answer"])
    return rows


def refinement(kind, n):
    if kind == P:
        phrase = "Если папка сухая, то она считается «раритет»."
        props = ["сухая", "опечатана", "проверена", "раритет"]
    else:
        phrase = "Когда саженец привит, он называется «отбор»."
        props = ["привит", "болен", "проверена", "отбор"]
    base, a, b, head = [["+", p, kind] for p in props]
    if kind == S:
        a = invert(a)
    if n % 2:
        a, b = b, a

    def world(name, atoms):
        utterances = [example(x, (name, "Юг"), int(name == "Река"))[0] for x in atoms]
        return [t.replace("проверена", "проверен") for t in utterances] if kind == S else utterances

    yes = world("Луна", [base, a, b, head])
    old = dict(text=phrase, clarify=None, consent=True, positive=yes,
               negative=world("Ива", [invert(base), invert(head)]))
    no = world("Заря", [base, invert(a), invert(b), invert(head)])
    # Same two explanations, different distinguishing evidence or no information.
    probe = [base, invert(a), b, invert(head)]
    if n == 4:
        probe = []
    if n == 5:
        probe = [base, invert(a), invert(b), invert(head)]
    if n in (2, 3):
        yes = yes[::-1]
    revision = dict(old, positive=yes, negative=no, probe=world("Река", probe), approve=n != 6)
    claim = example(head, ("Ветер", "Сад"), 1)[0]
    questions = [dict(context=world("Ветер", attrs), query=claim, withdraw=[])
                 for attrs in ([base, a, b], [base, a, invert(b)], [base, invert(a), b])]
    return dict(course=dict(id="c"+str(n)+("a" if kind == P else "s"), lessons=[old, revision]),
                questions=questions, expected=tree(head, base, a) if n < 4 else None,
                group="solvable" if n < 4 else "refused" if n == 6 else "tie")


def revisions():
    rows = [refinement(kind, n) for kind in (P, S) for n in range(7)]
    books = iter(work([dict(teach=r["course"], mode=m) for r in rows for m in MODES]))
    requests = []
    for row in rows:
        row["runs"] = {}
        for mode in MODES:
            book = next(books)
            row["runs"][mode] = dict(book=book)
            requests.extend(dict(book=b, questions=row["questions"]) for b in (book[:1], book))
    outputs = iter(work(requests))
    for row in rows:
        for run in row["runs"].values():
            run.update(before=next(outputs), after=next(outputs))
    return rows


def score(rows, changes):
    stats = dict(lesson_language=0, question_language=0, acquisition=0, reasoning=0, disagreements=0)
    # correct positive/negative decisions, wrong claims, omissions, correct abstentions, transfer hits
    arms = {k: [0]*5 for k in ARMS}
    for r in rows:
        for x, b, s in zip(r["course"]["lessons"], r["book"], r["reference"], strict=True):
            actual = b["session"]
            stats["lesson_language"] += any(actual.get(k) != s.get(k) for k in ("options", "tree", "yes", "no"))
            stats["acquisition"] += any(s[k] != v for k, v in x["expected"].items())
        for q, a in zip(r["course"]["queries"], r["answers"], strict=True):
            y = q["answer"]
            stats["question_language"] += a["context"] != q["atoms"] or a["goal"] != q["goal"]
            stats["reasoning"] += a["oracle"] != y
            stats["disagreements"] += a["memory"] != a["static"]
            for k, counts in arms.items():
                z = a[k]
                counts[(3 if y is None else 0) if z == y else (2 if z is None else 1)] += 1
                counts[4] += q["group"] == "transfer" and z == y
    growth = {m: dict(solved=0, wrong=0, retained=0, questions=0) for m in MODES}
    for r in changes:
        for mode, run in r["runs"].items():
            session = run["book"][-1]["session"]
            out = growth[mode]
            out["questions"] += session["cost"]
            out["wrong"] += session["usable"] and session["tree"] != r["expected"]
            before, after = [[x["memory"] for x in run[k]] for k in ("before", "after")]
            require(before == [True]*3)
            if r["expected"]:
                out["retained"] += after[0] is True
                out["solved"] += session["usable"] and session["tree"] == r["expected"] and after == [True, True, None]
            else:
                require(after == [None]*3)
    return dict(errors=stats, arms=arms, growth=growth)


def main():
    rows, changes = compare(courses()), revisions()
    save("v4-3", ENGINE + ["cl4_transfer.py", "cl4_lessons.py", "cl4_courses.py", "cl4_read_trials.py",
                          "cognitive_trials.py"], dict(rows=rows, changes=changes, summary=score(rows, changes)))


if __name__ == "__main__":
    main()
