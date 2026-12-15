"""Two pinned stages only. Frozen CL4 teaching and a separate CL4.1 review."""
from pathlib import Path
import re
from subprocess import CalledProcessError
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cl4_blind import (FILES, HERE, LIMIT, MODES, array, batch, digest, encode, fields,
                       file_hash, keyed, load, local, require, teach, utterance, withdrawal)

RUNTIME = FILES + (
    "cl41_blind.py", "cl41_guard.py", "../src/skynet/__init__.py",
    "../src/skynet/entities.json", "../src/skynet/intents.py", "../src/skynet/civil.py",
    "../src/skynet/knowledge.py", "../src/skynet/kernel/__init__.py", "../src/skynet/kernel/language.py",
)


def pins():
    return {f: file_hash(HERE / f) for f in RUNTIME}


def review(data, sessions, files):
    fields(sessions, "stage", "files", "inputs", "rows", "pin")
    require(sessions["stage"] == "teach" and sessions["files"] == files)
    require(sessions["pin"] == digest({k: v for k, v in sessions.items() if k != "pin"}))
    require(re.fullmatch("[a-f0-9]{64}", array(sessions["inputs"], 1, 1)[0]))
    fields(data, "review")
    courses = keyed(data["review"], "questions")
    taught = keyed(sessions["rows"], "books")
    require(courses.keys() == taught.keys())
    jobs, sizes = [], {}
    for course, item in taught.items():
        books = item["books"]
        fields(books, *MODES)
        n = sizes[course] = len(array(books["adaptive"], 1, 16))
        questions = array(courses[course]["questions"], 1, 48)
        for q in questions:
            fields(q, "query", "context", "withdraw")
            utterance(q["query"])
            withdrawal(q, n)
            for s in array(q["context"], 0, 16):
                utterance(s)
        for mode in MODES:
            for i, row in enumerate(array(books[mode], n, n)):
                fields(row, "session", "pin")
                s = row["session"]
                require(row["pin"] == digest(s) and s["event"] == [course, i])
                require(s["cost"] == len(s["history"]) <= 6)
            jobs.append(dict(mode=mode, book=books[mode], questions=questions))
    require(sum(sizes.values()) <= 96 and sum(len(c["questions"]) for c in courses.values()) <= 384)
    output = iter(batch("cl41_guard.py", jobs))
    return [dict(id=k, lessons=n, modes={m: next(output) for m in MODES}) for k, n in sizes.items()]


def main():
    _, root, uid, stage, path, pin, *prior = sys.argv
    stand = local(Path(root))
    require(stand.is_dir() and re.fullmatch("[a-f0-9]{12}", uid))
    require((stage == "teach" and not prior) or (stage == "review" and len(prior) == 2))
    files = pins()
    data = load(path, pin)
    rows = teach(data) if stage == "teach" else review(data, load(*prior), files)
    require(files == pins())
    result = dict(stage=stage, files=files, inputs=[pin, *prior[1:]], rows=rows)
    result["pin"] = digest(result)
    raw = encode(result) + b"\n"
    require(len(raw) <= LIMIT)
    dest = stand / f"cl41-{stage}-{uid}.json"
    with dest.open("xb") as f:
        f.write(raw)
    print(file_hash(dest), dest)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, RecursionError, CalledProcessError):
        raise SystemExit("Invalid CL4.1 file, role or pin")
