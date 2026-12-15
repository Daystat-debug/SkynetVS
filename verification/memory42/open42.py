"""Build the open inputs and assessment keys. Not imported by the candidate."""
from copy import deepcopy
import json

import cl41_archive
import cl41_garden
from entry42 import MODES, ROOT, digest, require
from courses42 import development


def normalize(row):
    """Add explicit course scope to a CL4 example. Keep all existing strings."""
    result = deepcopy(row)
    lessons = result["course"]["lessons"]
    for lesson in lessons:
        lesson.setdefault("source", "original")
        lesson.setdefault("period", "initial")
        lesson.setdefault("probe", [])
        lesson.setdefault("approve", False)
    for q in result["questions"]:
        q.setdefault("at", len(lessons))
        q.setdefault("period", "initial")
        q.setdefault("source", "original")
        q.setdefault("retract", [])
    result.setdefault("independent", [])
    return result


def matrix():
    path = ROOT / "docs/desktop/memory42/before42.json"
    raw = path.read_bytes()
    require(digest(raw) == "6314388725a717d37e2c71dc89b49aeea3f97a5bf2da2dfc57786a0055bcd65d")
    data = json.loads(raw)
    for lesson, test in zip(data["teacher"]["courses"], data["review"]["review"], strict=True):
        name = lesson["id"]
        require(test["id"] == name)
        expected = {}
        for mode in MODES:
            expected[mode] = [r["strengthened"] for r in data["positions"]
                              if r["course"] == name and r["mode"] == mode]
        yield dict(course=lesson, questions=test["questions"], expected=expected)


def historical():
    path = ROOT / "docs/desktop/evidence"
    third = (path / "cognitive-v4-3.json").read_bytes()
    fourth = (path / "cognitive-v4-4.json").read_bytes()
    require(digest(third) == "0b4b05bc5a8b09813dce5df6cc4ef95247361c363eb25f63eedbb17218b897c1")
    require(digest(fourth) == "61b18e9bc10e70f3bf2ecb1d50a8a0a1e82926eaf414d8a74485e8a054e30225")
    old, blind = json.loads(third), json.loads(fourth)
    main, extras, prefixes = [], [], []
    for row in old["rows"]:
        c = row["course"]
        course = dict(id=c["id"], lessons=[x["input"] for x in c["lessons"]])
        questions = [{k: q[k] for k in ("context", "query", "withdraw")} for q in c["queries"]]
        expected = {mode: [q["answer"] for q in c["queries"]] for mode in MODES}
        main.append(dict(course=course, questions=questions, expected=expected))
    for row in old["changes"]:
        course, questions = row["course"], row["questions"]
        extras.append((course, questions))
        prefixes.append(dict(course=course, questions=[dict(q, at=1) for q in questions],
                             expected={m: [a["memory"] for a in row["runs"][m]["before"]] for m in MODES}))
    extras.extend(blind["replay"])
    denied = deepcopy(main[0]["course"])
    denied["id"] = "denied"
    for lesson in denied["lessons"]:
        lesson["consent"] = False
    extras.append((denied, main[0]["questions"]))
    conflict = deepcopy(main[0]["questions"][2:3])
    conflict[0]["context"].append("Витрина Венера не считается «сейф».")
    extras.append((dict(main[0]["course"], id="intermediate"), conflict))
    extension = []
    for (course, questions), forecasts in zip(extras, blind["extended"]["rows"], strict=True):
        require(course["id"] == forecasts["id"])
        expected = {m: [a["memory"] for a in forecasts["modes"][m]] for m in MODES}
        extension.append(dict(course=course, questions=questions, expected=expected))
    return main, extension, prefixes


def revised(rows):
    for case in rows:
        key = case["course"]["id"]
        case["old"] = deepcopy(case["expected"])
        if key == "a08":
            for vector in case["expected"].values():
                for j in (4, 5, 8, 11):
                    vector[j] = None
        if key == "g11":
            case["independent"] = []
            for mode in MODES:
                values = [None] * 14
                if mode != "narrow":
                    for j in (3, 5, 8):
                        values[j] = False
                    for j in (4, 6, 9):
                        values[j] = True
                case["expected"][mode] = values
        yield case


def bank(rail=False):
    if rail:
        import rail42
        return {"rail": (rail42.cases(), rail42.gold())}
    main, extension, prefix = historical()
    dev, gold = development()
    return {
        "matrix": (list(matrix()), None),
        "cl4": (main, None),
        "extra": (extension, None),
        "prefix": (prefix, None),
        "archive": (list(revised(cl41_archive.cases())), None),
        "garden": (list(revised(cl41_garden.cases())), None),
        "folio": (dev[:1], gold),
        "seed": (dev[1:], gold),
    }
