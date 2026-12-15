"""Open paired B01 trials. Only this evaluator reads the keys."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cl41_archive
import cl41_garden
from cl41_proof import errors
from cl4_blind import HERE, MODES, digest, encode, file_hash, load, local, require


def store(path, data):
    with path.open("xb") as stream:
        stream.write(encode(data) + b"\n")
    return file_hash(path)


def inputs():
    teacher, review, labels = [], [], {}
    for family, module in (("archive", cl41_archive), ("garden", cl41_garden)):
        examples = module.cases()
        require(examples)
        for case in examples:
            course, questions = case["course"], case["questions"]
            key = course["id"]
            require(key not in labels and questions and case["independent"])
            teacher.append(course)
            review.append(dict(id=key, questions=questions))
            labels[key] = dict(family=family, expected=case["expected"],
                               blocked=case["blocked"], independent=case["independent"])
            for mode in MODES:
                expected = case["expected"][mode]
                require(len(expected) == len(questions) and
                        all(x is None or type(x) is bool for x in expected))
                require(all(expected[i] is not None for i in case["independent"]))
                require(all(0 <= i < len(course["lessons"]) for i in case["blocked"][mode]))
    return {"teacher": dict(courses=teacher), "review": dict(review=review[::-1]), "labels": labels}


def invoke(engine, dest, stage, path, pin, *prior, reject=False):
    # Both external drivers take paths and byte hashes. Neither sees labels.
    uid = "000000000001"
    cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", HERE / f"{engine}_blind.py",
           dest, uid, stage, path, pin, *prior]
    p = subprocess.run(cmd, capture_output=True, timeout=120)
    if reject:
        require(p.returncode != 0 and b"Invalid CL4" in p.stderr and not p.stdout)
        return p.returncode
    if p.returncode:
        raise RuntimeError(p.stderr.decode("utf8"))
    actual, out = p.stdout.decode("utf8").strip().split(" ", 1)
    result = local(Path(out))
    require(result == dest / f"{engine}-{stage}-{uid}.json" and actual == file_hash(result))
    return result, actual


def pair(engine, dest, teacher, review):
    dest.mkdir()
    book = invoke(engine, dest, "teach", *teacher)
    predictions = invoke(engine, dest, "review", *review, *book)
    return book, predictions


def metrics(values, expected, actual, independent):
    values["questions"] += 1
    values["expected"] += expected is not None
    values["independent"] += independent
    values["lost"] += independent and actual is not expected
    values["correct"] += actual is expected and expected is not None
    values["abstained"] += actual is expected is None
    values["missed"] += actual is None and expected is not None
    values["wrong_sign"] += actual is not None and expected is not None and actual is not expected
    values["unfounded"] += actual is not None and expected is None


def score(labels, review, books, predictions):
    questions = {r["id"]: r["questions"] for r in review["review"]}
    require(sorted(labels) == sorted(questions) == sorted(r["id"] for r in books["rows"]))
    totals, differences = {}, []
    for course, row in zip(books["rows"], predictions["rows"], strict=True):
        key = course["id"]
        require(key == row["id"])
        label = labels[key]
        family = totals.setdefault(label["family"], {})
        for mode in MODES:
            book = course["books"][mode]
            blocked = label["blocked"][mode]
            expected = label["expected"][mode]
            counts = family.setdefault(mode, dict(memory=Counter(), static=Counter(), audit=Counter()))
            audit = counts["audit"]
            audit["courses"] += 1
            audit["cost"] += sum(r["session"]["cost"] for r in book)
            for i, (q, y, result) in enumerate(zip(questions[key], expected, row["modes"][mode], strict=True)):
                independent = i in label["independent"]
                for arm in ("memory", "static"):
                    metrics(counts[arm], y, result[arm], independent)
                actual = [j for j, r in enumerate(book)
                          if r["session"]["usable"] and r["pin"] in result["suspended"]]
                faults = errors(book, q, result, blocked)
                audit["invalid"] += bool(faults)
                audit["invalid_correct"] += bool(faults) and result["memory"] is y and y is not None
                audit["disagree"] += result["memory"] is not result["static"]
                audit["unreadable"] += result["context"] is None or result["goal"] is None
                audit["block_errors"] += sorted(blocked) != actual
                revoked = [book[j]["pin"] for j in q["withdraw"]]
                audit["withdraw_errors"] += result["revoked"] != revoked
                if (faults or actual != sorted(blocked) or result["revoked"] != revoked or
                        result["memory"] is not y or result["static"] is not y or
                        result["context"] is None or result["goal"] is None):
                    differences.append(dict(course=key, mode=mode, index=i, expected=y,
                                            memory=result["memory"], static=result["static"],
                                            blocked=blocked, observed=actual, faults=faults,
                                            revoked=revoked, observed_revoked=result["revoked"]))
    return dict(totals=totals, differences=differences)


def main(root, engine):
    require(engine in ("cl4", "cl41"))
    root = local(Path(root))
    bank = inputs()
    if engine == "cl4":
        root.mkdir()
        hashes = {k: store(root / f"{k}.json", v) for k, v in bank.items()}
        print("inputs", store(root / "inputs.json", hashes), hashes, flush=True)
    else:
        hashes = json.loads((root / "inputs.json").read_bytes())
        require(all(encode(v) + b"\n" == (root / f"{k}.json").read_bytes() for k, v in bank.items()))
    args = [(root / f"{k}.json", hashes[k]) for k in ("teacher", "review")]
    runs = [pair(engine, root / f"{engine}-{i}", *args) for i in range(2)]
    require(all(a[0].read_bytes() == b[0].read_bytes() for a, b in zip(*runs, strict=True)))
    books, predictions = [load(*item) for item in runs[0]]
    for data, stage, pins in ((books, "teach", [hashes["teacher"]]),
                              (predictions, "review", [hashes["review"], runs[0][0][1]])):
        require(data["stage"] == stage and data["inputs"] == pins)
        require(data["pin"] == digest({k: v for k, v in data.items() if k != "pin"}))
    require(books["files"] == predictions["files"])
    if engine == "cl41":
        prior = json.loads((root / "cl4.json").read_bytes())
        baseline = load(root / "cl4-0/cl4-teach-000000000001.json", prior["runs"][0][0])
        require(books["rows"] == baseline["rows"] and hashes == prior["inputs"])
    report = score(load(root / "labels.json", hashes["labels"]), load(*args[1]), books, predictions)
    report.update(inputs=hashes, runs=[[pin for path, pin in run] for run in runs])
    print(engine, store(root / f"{engine}.json", report), "differences", len(report["differences"]))
    print(json.dumps(report["totals"], sort_keys=True))
    if engine == "cl41":
        require(not report["differences"])
    else:
        for family in report["totals"].values():
            for mode in ("adaptive", "full"):
                require(family[mode]["memory"]["unfounded"] and family[mode]["audit"]["invalid_correct"])


if __name__ == "__main__":
    main(*sys.argv[1:])
