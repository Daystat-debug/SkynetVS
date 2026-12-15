"""Freeze open sessions and forecasts twice, then grade. Run dev before rail."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from entry42 import FILES, ROOT, digest, encode, local, pins, require
from engine42 import interpret, project, review
from check42 import verify
from grade42 import score
from open42 import bank, normalize


def write(path, data):
    raw = data if type(data) is bytes else encode(data) + b"\n"
    with path.open("xb") as f:
        f.write(raw)
    return digest(raw)


def invoke(dest, runtime, lessons, questions, fail=False):
    cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", HERE / "entry42.py",
           runtime, dest, *lessons, *questions]
    output = subprocess.run(cmd, capture_output=True, timeout=300)
    if fail:
        require(output.returncode != 0 and b"Invalid CL4.2" in output.stderr)
        return
    if output.returncode:
        raise RuntimeError(output.stderr.decode())
    result = []
    for line, filename in zip(output.stdout.decode().splitlines(), ("sessions.json", "predictions.json"),
                              strict=True):
        raw = (dest / filename).read_bytes()
        require(line == digest(raw) + " " + filename)
        result.append(digest(raw))
    return result


def controls(root, runtime, lesson_input, question_input, pair):
    first = root / "pass1"
    bad = "0" * 64
    names = []

    def reject(k, t=lesson_input, q=question_input, code=runtime, where=None):
        target = root / k if where is None else where
        invoke(target, code, t, q, True)
        if where is None:
            require(not (target / "predictions.json").exists())
        names.append(k)

    reject("runtime", code=bad)
    # Mutate only a disposable copy. The altered code is never imported.
    altered = root / "changed"
    for filename in FILES:
        path = altered / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = (ROOT / filename).read_bytes()
        if path.name == "language42.py":
            raw += b"\n"
        write(path, raw)
    target = root / "runtime_bytes"
    cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", altered / FILES[0],
           runtime, target, *lesson_input, *question_input]
    res = subprocess.run(cmd, capture_output=True, timeout=30)
    require(res.returncode != 0 and b"Invalid CL4.2" in res.stderr and not target.exists())
    names.append("runtime_bytes")
    reject("teacher_pin", (lesson_input[0], bad))
    reject("questions_pin", q=(question_input[0], bad))
    require(digest((root / "questions_pin/sessions.json").read_bytes()) == pair[0])
    reject("repeat", where=first)
    reject("role", t=question_input)
    reject("session_instead_of_questions", q=(first / "sessions.json", pair[0]))

    def corrupt(k, obj, stage):
        path = root / (k + ".json")
        payload = path, write(path, obj)
        reject(k, **{stage: payload})

    teacher = json.loads(lesson_input[0].read_bytes())
    tests = json.loads(question_input[0].read_bytes())
    corrupt("duplicate", b'{"courses":[],' + lesson_input[0].read_bytes()[1:], "t")
    corrupt("mixed", dict(teacher, **tests), "t")
    corrupt("repeated_id", dict(courses=teacher["courses"] * 2), "t")
    for field, value in (("answer", True), ("withdraw", [False]), ("at", 999), ("retract", [[0, "consent"]])):
        broken = deepcopy(tests)
        broken["review"][0]["questions"][0][field] = value
        corrupt("field_" + field, broken, "q")
    book = json.loads((first / "sessions.json").read_bytes())["rows"][0]["books"]["adaptive"]
    q = tests["review"][0]["questions"][10]
    prediction = review(book, q)
    require(prediction["memory"] is True)
    for field, value in (("source", book[0]["pin"]), ("binding", {}), ("atom", []),
                         ("children", []), ("sign", "-"), ("ticket", bad), ("supports", [])):
        broken = deepcopy(prediction)
        child = broken["proof"]["children"][0]
        if field == "ticket":
            broken["evidence"]["0"][0]["ticket"] = bad
        elif field == "sign":
            child["atom"][0] = value
        elif field == "supports":
            broken["supports"]["+"] = value
        else:
            child[field] = value
        try:
            verify(project(book), interpret(q), broken)
        except ValueError:
            names.append("proof_" + field)
        else:
            raise ValueError("missed proof corruption")
    for item in ("session", "scope"):
        forged = deepcopy(book)
        if item == "session":
            forged[0]["session"]["usable"] = False
        else:
            forged[0]["source"] = "elsewhere"
        try:
            review(forged, q)
        except ValueError:
            names.append(item)
        else:
            raise ValueError("missed tampering")
    for filename, pin in zip(("sessions.json", "predictions.json"), pair, strict=True):
        require(digest((first / filename).read_bytes()) == pin)
    return names


def run(root, stage):
    require(stage in ("dev", "rail"))
    dest = local(Path(root))
    dest.mkdir()
    files = pins()
    runtime = digest(encode(files))
    sources = ["test42.py", "open42.py", "check42.py", "grade42.py", "audit42.py", "courses42.py"]
    sources += ["rail42.py"] if stage == "rail" else []
    scripts = {f: digest((HERE / f).read_bytes()) for f in sources}
    info = dict(runtime=runtime, files=files, scripts=scripts, stage=stage)
    write(dest / "source.json", info)
    prepared = {}
    packages = bank(stage == "rail")
    for label, (raw, gold) in packages.items():
        cases = list(map(normalize, raw))
        folder = dest / label
        folder.mkdir()
        teacher = dict(courses=[r["course"] for r in cases])
        questions = dict(review=[dict(id=r["course"]["id"], questions=r["questions"]) for r in cases])
        keys = dict(cases=[{k: v for k, v in r.items() if k not in ("course", "questions")} for r in cases],
                    gold=gold)
        hashes = {f: write(folder / (f + ".json"), obj)
                  for f, obj in (("teacher", teacher), ("questions", questions), ("key", keys))}
        prepared[label] = dict(cases=cases, gold=gold, hashes=hashes)
    write(dest / "inputs.json", {label: item["hashes"] for label, item in prepared.items()})
    results, streams = {}, {}
    for label, item in prepared.items():
        folder = dest / label
        inputs = [(folder / (k + ".json"), item["hashes"][k]) for k in ("teacher", "questions")]
        runs = [invoke(folder / f"pass{i}", runtime, *inputs) for i in (1, 2)]
        require(runs[0] == runs[1])
        for filename in ("sessions.json", "predictions.json"):
            require((folder / "pass1" / filename).read_bytes() == (folder / "pass2" / filename).read_bytes())
        streams[label] = dict(inputs=item["hashes"], runs=runs)
        print(label, runs[0], flush=True)
    write(dest / "predictions-fixed.json", streams)
    for label, item in prepared.items():
        folder = dest / label
        books, forecasts = [json.loads((folder / f"pass1/{f}.json").read_bytes())
                            for f in ("sessions", "predictions")]
        require(books["files"] == forecasts["files"] == files and books["stage"] == "teach"
                and forecasts["stage"] == "review" and books["inputs"] == [item["hashes"]["teacher"]]
                and forecasts["inputs"] == [item["hashes"]["questions"], streams[label]["runs"][0][0]])
        report, records = score(label, item["cases"], item["gold"], books["rows"], forecasts["rows"])
        if label == "folio":
            args = [(folder / (k + ".json"), item["hashes"][k]) for k in ("teacher", "questions")]
            report["rejections"] = controls(folder, runtime, *args, streams[label]["runs"][0])
        streams[label]["events"] = write(folder / "events.json", records)
        results[label] = report
        print(label, "issues", len(report["issues"]), report["issues"][:4], flush=True)
    require(pins() == files and all(digest((HERE / f).read_bytes()) == h for f, h in scripts.items()))
    summary = dict(source=info, streams=streams, results=results)
    print("summary", write(dest / "summary.json", summary))
    require(not any(report["issues"] for report in results.values()))


if __name__ == "__main__":
    run(*sys.argv[1:])
