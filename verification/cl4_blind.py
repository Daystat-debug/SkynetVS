"""Separate pinned text runs and a post-freeze structural control. No bundled courses."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cognitive_core import digest, encode
from cognitive_trials import HERE, batch, digest as file_hash
from frame_trials import local, require, unique

MODES = ("narrow", "adaptive", "full")
FILES = ("cl4_blind.py", "cl4_guard.py", "cl4_worker.py", "cl4_reason.py", "cl4_dialogue.py", "cl4_expand.py",
         "cl4_language.py", "cl4_static.py", "cognitive_language.py", "frames.py", "cognitive_core.py",
         "cognitive_trials.py", "frame_trials.py", "../src/skynet/targets.py", "../src/skynet/temporal.py")
LIMIT = 32_000_000


def pins():
    return {f: file_hash(HERE/f) for f in FILES}


def load(path, pin):
    p = local(Path(path))
    require(p.suffix == ".json" and p.is_file() and ":" not in str(p)[2:] and p.stat().st_size <= LIMIT)
    raw = p.read_bytes()
    require(sha256(raw).hexdigest() == pin)
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique)


def fields(obj, *names):
    require(type(obj) is dict and set(obj) == set(names))


def array(xs, low, high):
    require(type(xs) is list and low <= len(xs) <= high)
    return xs


def utterance(text):
    require(type(text) is str and 0 < len(text) <= 400 and text.isprintable())


def keyed(rows, *names):
    result = {}
    for c in array(rows, 1, 24):
        fields(c, "id", *names)
        k = c["id"]
        require(type(k) is str and re.fullmatch("[a-zA-Z0-9_-]{1,32}", k) and k not in result)
        result[k] = c
    return result


def teach(data):
    fields(data, "courses")
    courses = keyed(data["courses"], "lessons")
    total = 0
    for c in courses.values():
        for x in array(c["lessons"], 1, 16):
            total += 1
            fields(x, "text", "clarify", "consent", "positive", "negative",
                   *(("probe", "approve") if "probe" in x else ()))
            x.setdefault("probe", [])
            x.setdefault("approve", False)
            utterance(x["text"])
            if x["clarify"] is not None:
                utterance(x["clarify"])
            require(type(x["consent"]) is bool and type(x.get("approve", False)) is bool)
            for key in ("positive", "negative", "probe"):
                for s in array(x.get(key, []), 0, 10):
                    utterance(s)
    require(total <= 96)
    books = iter(batch("cl4_worker.py", [dict(teach=c, mode=m) for c in courses.values() for m in MODES]))
    return [dict(id=k, books={m: next(books) for m in MODES}) for k in courses]


def verify(data, stage):
    fields(data, "stage", "files", "inputs", "rows", "pin")
    require(data["stage"] == stage and data["files"] == pins() and
            data["pin"] == digest({k:v for k,v in data.items() if k != "pin"}))


def withdrawal(q, length):
    indexes = array(q["withdraw"], 0, length)
    require(all(type(i) is int and 0 <= i < length for i in indexes) and len(set(indexes)) == len(indexes))


def review(data, sessions):
    verify(sessions, "teach")
    fields(data, "review")
    courses = keyed(data["review"], "questions")
    taught = keyed(sessions["rows"], "books")
    require(courses.keys() == taught.keys())
    jobs = []
    total = 0
    for k, item in taught.items():
        books = item["books"]
        fields(books, *MODES)
        n = len(books["adaptive"])
        questions = array(courses[k]["questions"], 1, 48)
        total += len(questions)
        for q in questions:
            fields(q, "query", "context", "withdraw")
            utterance(q["query"])
            withdrawal(q, n)
            for s in array(q["context"], 0, 16):
                utterance(s)
        for m in MODES:
            for i, row in enumerate(array(books[m], n, n)):
                fields(row, "session", "pin")
                s = row["session"]
                require(row["pin"] == digest(s) and s["event"] == [k, i] and s["cost"] == len(s["history"]) <= 6)
            jobs.append(dict(book=books[m], questions=questions))
    require(total <= 384)
    output = iter(batch("cl4_guard.py", jobs))
    return [dict(id=k, lessons=len(c["books"]["adaptive"]), modes={m:next(output) for m in MODES})
            for k,c in taught.items()]


def atom(a):
    array(a, 3, 4)
    require(a[0] in ("+", "-") and re.fullmatch("[а-яё]{1,28}", a[1]))
    for x in a[2:]:
        require(re.fullmatch(r"(?:\?(?:папка|саженец|витрина|теплица)|(?:папка|саженец|витрина|теплица):[а-яё]{1,28})", x))


def check_tree(t):
    fields(t, "head", "body", "unless")
    atom(t["head"])
    body = array(t["body"], 0, 5)
    for a in body:
        atom(a)
    if t["unless"] is not None:
        atom(t["unless"])
    variables = {x for a in body for x in a[2:]}
    rest = [t["head"]] + ([t["unless"]] if t["unless"] else [])
    if body:
        require(all(x.startswith("?") for x in variables) and
                all(x in variables for a in rest for x in a[2:]))
    else:
        require(t["unless"] is None and all(":" in x for x in t["head"][2:]))


def observed(values):
    for a in array(values, 0, 16):
        atom(a)
        require(all(":" in x for x in a[2:]))


def reference(data, predictions):
    """Separate structured teacher and direct knowledge. Never read assessment labels."""
    verify(predictions, "review")
    fields(data, "reference")
    courses = keyed(data["reference"], "lessons", "knowledge", "questions")
    prior = keyed(predictions["rows"], "lessons", "modes")
    require(courses.keys() == prior.keys())
    jobs = []
    for k,c in courses.items():
        n = prior[k]["lessons"]
        for i,x in enumerate(array(c["lessons"], n, n)):
            fields(x, "text", "clarify", "positive", "negative", "consent")
            require(type(x["consent"]) is bool)
            for t in array(x["text"], 0, 32) + array(x["clarify"] if x["clarify"] is not None else [], 0, 32):
                check_tree(t)
            observed(x["positive"])
            observed(x["negative"])
            jobs.append(dict(event=[k,i], lesson=x, structured=True))
        for t in array(c["knowledge"], n, n):
            if t is not None:
                check_tree(t)
    learned = iter(batch("cl4_dialogue.py", jobs))
    result, tasks = [], []
    for k,c in courses.items():
        sessions = [next(learned) for _ in c["lessons"]]
        count = len(prior[k]["modes"]["adaptive"])
        for q in array(c["questions"], count, count):
            fields(q, "goal", "atoms", "withdraw")
            withdrawal(q, len(sessions))
            observed([q["goal"]])
            observed(q["atoms"])
            for pool in ([s["tree"] if s["usable"] else None for s in sessions], c["knowledge"]):
                source = {str(i):t for i,t in enumerate(pool) if t and i not in q["withdraw"]}
                tasks.append(dict(knowledge=source, context=q["atoms"], goal=q["goal"]))
        result.append(dict(id=k, sessions=sessions, answers=[]))
    outputs = iter(batch("cl4_worker.py", tasks))
    for row in result:
        for _ in courses[row["id"]]["questions"]:
            row["answers"].append(dict(structured=next(outputs), oracle=next(outputs)))
    return result


def main():
    _, root, uid, mode, path, pin, *args = sys.argv
    stand = local(Path(root))
    require(re.fullmatch("[a-f0-9]{12}", uid))
    data = load(path, pin)
    require(len(args) == (0 if mode == "teach" else 2))
    if mode == "teach":
        rows = teach(data)
    elif mode == "review":
        rows = review(data, load(*args))
    elif mode == "reference":
        rows = reference(data, load(*args))
    else:
        raise ValueError("mode")
    result = dict(stage=mode, files=pins(), inputs=[pin, *args[1:]], rows=rows)
    result["pin"] = digest(result)
    raw = encode(result)+b"\n"
    require(len(raw) <= LIMIT)
    dest = stand/f"cl4-{mode}-{uid}.json"
    with dest.open("xb") as f:
        f.write(raw)
    print(file_hash(dest), dest)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, RecursionError):
        raise SystemExit("Invalid CL4 file, role or pin")
