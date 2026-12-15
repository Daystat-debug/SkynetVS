"""Reproduce the two pre-registered a01 controls and pin historical CL4/4.1.
Run at the repository root, against a fresh cl41_trials + cl41_controls output.
This script uses the frozen implementations only, and never imports CL4.2.
"""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd() / "verification"))
from cl4_dialogue import facts, observe
from cl41_archive import cases
from cl41_blind import pins
from cl41_trials import MODES, errors, file_hash, load, local, pair, require, store

# docs/desktop/cl41/README.md
EXPECTED = {
    "open/inputs.json": "911018875348d0276341bd45336318aa04f920025f8a3fd3022041aa4ecadf53",
    "open/labels.json": "2ded8a1f7d5e68cb400dcb9122324dd8c06ec09f2f7c569f2430a2dcad7c468f",
    "open/cl4.json": "e16861a299e0af1c6bc334d84915624a7de0ce80400826bfc50735f94dcf5abd",
    "open/cl41.json": "6027aebce214565992f409174115dbf77e9e1bba5ec2a071eef27a1835974bcd",
    "checks/checks.json": "c2ef08945bace4574a71226803563c0c9619164755877421390837e2ff66f048",
}


def matrix():
    teacher, review = [], []
    for complete in (True, False):
        for sealed in (True, False):
            name = ("complete" if complete else "incomplete") + ("S" if sealed else "N")
            original = cases()[0]["course"]
            require(original["id"] == "a01")
            rule, change = [original["lessons"][i] for i in (0, 2)]
            change["negative"], change["probe"] = change["probe"], []
            if not complete:
                change["negative"].remove("Папка Корешок опечатана.")
            if not sealed:
                change["positive"].remove("Папка Свиток опечатана.")
            teacher.append(dict(id=name, lessons=[rule, change]))
            questions = []
            for item in ("Корешок", "Обрез"):
                context = [f"Папка {item} {p}." for p in ("суха", "опечатана", "не проверена")]
                questions.append(dict(context=context, query=f"Папка {item} — дублет?", withdraw=[]))
            review.append(dict(id=name, questions=questions))
    return dict(courses=teacher), dict(review=review)


def check(inputs, books, forecasts):
    totals = {"complete": Counter(), "incomplete": Counter()}
    positions = []
    for test, course, predictions in zip(inputs["review"], books["rows"], forecasts["rows"], strict=True):
        name = test["id"]
        require(course["id"] == predictions["id"] == name)
        group, variant = name[:-1], name[-1]
        complete = group == "complete"
        for mode in MODES:
            book = course["books"][mode]
            s = book[1]["session"]
            trials = s["search"].get("trials", [])
            require(len(trials) == (0 if mode == "narrow" else 2 if variant == "S" else 1))
            negative, = [h for h in s["history"] if h["question"]["kind"] == "negative"]
            test_b = observe(book[0]["session"]["tree"], facts(negative["reply"]["value"]), False)
            require(test_b["tests"] == [1, int(complete)])
            old_banned = complete and mode != "narrow" and variant == "S"
            old, new = (None if old_banned else True), (None if complete else True)
            for i, (q, p) in enumerate(zip(test["questions"], predictions["modes"][mode], strict=True)):
                require(p["memory"] is old and p["static"] is old)
                require(not errors(book, q, p, [0] if old_banned else []))
                require((book[0]["pin"] in p["suspended"]) == old_banned)
                if old is True:
                    require(p["proof"]["source"] == book[0]["pin"])
                kind = ("abstention" if old is None else "supported" if not complete else
                        "contradiction" if i == 0 else "unknown_label")
                totals[group][kind] += 1
                positions.append(dict(course=name, mode=mode, index=i, old=old, strengthened=new,
                                      kind=kind, status=s["status"], trials=len(trials), test_b=test_b,
                                      ticket=negative["question"]["ticket"], prediction=p))
    require(totals["complete"] == dict(abstention=4, contradiction=4, unknown_label=4))
    require(totals["incomplete"] == dict(supported=12))
    return dict(totals=totals, positions=positions)


def replay(root):
    root = local(Path(root))
    history = {p: file_hash(root / p) for p in EXPECTED}
    require(history == EXPECTED)
    for engine in ("cl4", "cl41"):
        report = load(root / f"open/{engine}.json", history[f"open/{engine}.json"])
        for i, run in enumerate(report["runs"]):
            for stage, pin in zip(("teach", "review"), run, strict=True):
                key = f"open/{engine}-{i}/{engine}-{stage}-000000000001.json"
                history[key] = file_hash(root / key)
                require(history[key] == pin)
    controls = load(root / "checks/checks.json", history["checks/checks.json"])
    for i, stage in enumerate(("read", "dialogue", "transfer", "blind"), 1):
        fresh, = (root / "checks/history").glob(f"cognitive-v4-{i}-*.json")
        old = Path(f"docs/desktop/evidence/cognitive-v4-{i}.json")
        require(old.read_bytes() == fresh.read_bytes() and file_hash(old) == controls["history"][stage])
        history[old.as_posix()] = file_hash(old)
    dest = root / "matrix"
    dest.mkdir()
    teacher, review = matrix()
    args = []
    for role, data in (("teacher", teacher), ("review", review)):
        path = dest / f"{role}.json"
        args.append((path, store(path, data)))
    runs = [pair("cl41", dest / f"pass-{i}", *args) for i in range(2)]
    require(all(a[0].read_bytes() == b[0].read_bytes() for a, b in zip(*runs, strict=True)))
    books, forecasts = [load(*entry) for entry in runs[0]]
    require(books["files"] == forecasts["files"] == pins())
    result = check(review, books, forecasts)
    result.update(history=history, inputs=[pin for path, pin in args], teacher=teacher,
                  review=review, sessions=books["rows"], runtime=pins(),
                  open_files={p.name: file_hash(p) for p in Path("verification").glob("cl4*.py")},
                  runs=[[pin for path, pin in r] for r in runs])
    print(json.dumps(result["totals"]), store(root / "before42.json", result))


if __name__ == "__main__":
    replay(*sys.argv[1:])
