"""CL4.2 single-pass entry for a trusted local reviewer. Standard library only."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MODES = ("narrow", "adaptive", "full")
FILES = (
    "verification/memory42/entry42.py", "verification/memory42/engine42.py",
    "verification/memory42/language42.py", "verification/cognitive_core.py",
    "verification/cognitive_language.py", "verification/frames.py", "verification/cl4_language.py",
    "verification/cl4_dialogue.py", "verification/cl4_expand.py", "verification/cl4_reason.py",
    "verification/cl4_static.py", "src/skynet/__init__.py", "src/skynet/entities.json",
    "src/skynet/targets.py", "src/skynet/temporal.py", "src/skynet/intents.py",
    "src/skynet/civil.py", "src/skynet/knowledge.py", "src/skynet/kernel/__init__.py",
    "src/skynet/kernel/language.py",
)


def require(ok):
    if not ok:
        raise ValueError("CL4.2 contract")


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(raw):
    return sha256(raw).hexdigest()


def pins():
    return {f: digest((ROOT / f).read_bytes()) for f in FILES}


def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def fields(obj, *names):
    require(type(obj) is dict and obj.keys() == set(names))


def array(value, lo, hi):
    require(type(value) is list and lo <= len(value) <= hi)
    return value


def name(s):
    require(type(s) is str and re.fullmatch("[a-zA-Z0-9_-]{1,32}", s))


def utterance(s):
    require(type(s) is str and 0 < len(s) <= 400 and s.isprintable())


def keyed(items, key, limit, total):
    rows = {}
    for item in array(items, 1, 24):
        fields(item, "id", key)
        name(item["id"])
        require(item["id"] not in rows)
        rows[item["id"]] = array(item[key], 1, limit)
        for obj in item[key]:
            name(obj["source"])
            name(obj["period"])
    require(sum(map(len, rows.values())) <= total)
    return rows


def worker(jobs):
    cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", HERE / "engine42.py"]
    p = subprocess.run(cmd, input=encode(jobs), capture_output=True, timeout=180, check=True)
    return array(json.loads(p.stdout), len(jobs), len(jobs))


def teach(data):
    fields(data, "courses")
    courses = keyed(data["courses"], "lessons", 16, 96)
    for lessons in courses.values():
        for x in lessons:
            fields(x, "source", "period", "text", "clarify", "consent", "positive", "negative",
                   *(("probe", "approve") if "probe" in x else ()))
            x.setdefault("probe", [])
            x.setdefault("approve", False)
            utterance(x["text"])
            if x["clarify"] is not None:
                utterance(x["clarify"])
            require(type(x["consent"]) is bool and type(x["approve"]) is bool)
            for k in ("positive", "negative", "probe"):
                for text in array(x[k], 0, 10):
                    utterance(text)
    result = iter(worker([dict(teach=course, mode=m) for course in data["courses"] for m in MODES]))
    return [dict(id=k, books={m: next(result) for m in MODES}) for k in courses]


def validate(q, length):
    fields(q, "query", "context", "withdraw", "retract", "at", "source", "period")
    n = q["at"]
    require(type(n) is int and 0 <= n <= length)
    utterance(q["query"])
    for s in array(q["context"], 0, 16):
        utterance(s)
    indices = array(q["withdraw"], 0, n)
    require(all(type(i) is int and 0 <= i < n for i in indices) and len(indices) == len(set(indices)))
    seen = set()
    for pair in array(q["retract"], 0, 3 * n):
        i, kind = array(pair, 2, 2)
        require(type(i) is int and 0 <= i < n and kind in ("positive", "negative", "probe"))
        require((i, kind) not in seen)
        seen.add((i, kind))


def review(data, sessions):
    fields(data, "review")
    tests = keyed(data["review"], "questions", 48, 384)
    require(tests.keys() == {r["id"] for r in sessions})
    jobs = []
    for row in sessions:
        questions = tests[row["id"]]
        for mode in MODES:
            book = row["books"][mode]
            for q in questions:
                validate(q, len(book))
            jobs.append(dict(book=book, questions=questions))
    answers = iter(worker(jobs))
    return [dict(id=r["id"], modes={m: next(answers) for m in MODES}) for r in sessions]


def local(value):
    path = Path(value)
    require(path.is_absolute() and ".." not in path.parts)
    if sys.platform == "win32":
        require(not path.drive.startswith("\\") and ":" not in str(path)[2:])
    require(path.resolve() == path)
    return path


def load(path, pin, limit=32_000_000):
    require(path.suffix == ".json" and path.is_file() and path.stat().st_size <= limit)
    raw = path.read_bytes()
    require(digest(raw) == pin)
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique)


def save(path, stage, files, inputs, rows):
    require(pins() == files)
    raw = encode(dict(stage=stage, files=files, inputs=inputs, rows=rows)) + b"\n"
    require(len(raw) <= 64_000_000)
    with path.open("xb") as stream:
        stream.write(raw)
    pin = digest(raw)
    print(pin, path.name, flush=True)
    return pin


def main(runtime, dest, teacher, teacher_hash, review_file, review_hash):
    files = pins()
    require(runtime == digest(encode(files)))
    out = local(dest)
    out.mkdir()  # Reserve this run even if a later check fails.
    sessions = out / "sessions.json"
    frozen = save(sessions, "teach", files, [teacher_hash], teach(load(local(teacher), teacher_hash)))
    # First access to questions follows the byte commitment to the book.
    tests = load(local(review_file), review_hash)
    book = load(sessions, frozen, 64_000_000)
    results = review(tests, book["rows"])
    require(digest(sessions.read_bytes()) == frozen)
    output = out / "predictions.json"
    final = save(output, "review", files, [review_hash, frozen], results)
    require(digest(output.read_bytes()) == final and digest(sessions.read_bytes()) == frozen and pins() == files)


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, RecursionError,
            subprocess.SubprocessError):
        raise SystemExit("Invalid CL4.2 data, stage, runtime or path")
