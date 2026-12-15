"""Run from the checkout only. Open regressions, stage separation and evidence controls."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cl4_blind import HERE, MODES, digest, file_hash, load, local, require
from cl41_trials import errors, inputs, invoke, pair, store


def repeat_history(root):
    history = root / "history"
    saved = HERE.parent / "docs/desktop/evidence"
    matches = {}
    for i, stage in enumerate(("read", "dialogue", "transfer", "blind"), 1):
        subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", HERE.parent / "sv.py",
                        "--stand", history, "cognitive-v4-" + stage], timeout=180, check=True)
        old = saved / f"cognitive-v4-{i}.json"
        fresh, = history.glob(f"cognitive-v4-{i}-*.json")
        require(old.read_bytes() == fresh.read_bytes())
        matches[stage] = file_hash(old)

    # The frozen blind trials wrote teacher and question projections separately.
    # Compare every session and every field of each answer, not the changing file pins.
    base = load(fresh, matches["blind"])
    folder, = history.glob("cl4-open-*")
    for t, q, b, p in (("teacher", "tests", "sessions", "result"),
                       ("more", "more-queries", "extra_sessions", "extended")):
        training = (folder / f"{t}.json", base[b]["inputs"][0])
        review = (folder / f"{q}.json", base[p]["inputs"][0])
        runs = pair("cl41", root / t, training, review)
        for name, run in zip((b, p), runs, strict=True):
            require(load(*run)["rows"] == base[name]["rows"])
        matches[p] = dict(pins=[pin for path, pin in runs],
                          questions=sum(len(xs) for r in base[p]["rows"] for xs in r["modes"].values()))
    return matches


def controls(root):
    def write(name, obj):
        path = root / (name + ".json")
        return path, store(path, obj)

    data = inputs()
    course = data["teacher"]["courses"][0]
    test, = [r for r in data["review"]["review"] if r["id"] == course["id"]]
    teacher = write("lesson", dict(courses=[course]))
    review = write("questions", dict(review=[test]))
    book, forecast = pair("cl41", root / "intact", teacher, review)
    sessions = load(*book)
    answers = load(*forecast)["rows"][0]["modes"]["adaptive"]
    failures = {}

    def refuse(name, stage, source, *prior):
        target = root / name
        target.mkdir()
        failures[name] = invoke("cl41", target, stage, *source, *prior, reject=True)
        require(not list(target.iterdir()))

    bad = "0" * 64
    refuse("teacher-pin", "teach", (teacher[0], bad))
    refuse("review-pin", "review", (review[0], bad), *book)
    refuse("session-pin", "review", review, book[0], bad)
    refuse("role", "review", review, *forecast)
    refuse("mixed", "teach", write("roles", dict(courses=[course], review=[test])))
    leak = deepcopy(test)
    leak["questions"][0]["answer"] = True
    refuse("label", "review", write("leak", dict(review=[leak])), *book)
    duplicate = root / "duplicate.json"
    with duplicate.open("xb") as stream:
        stream.write(b'{"courses":[],' + teacher[0].read_bytes()[1:])
    refuse("duplicate-key", "teach", (duplicate, file_hash(duplicate)))
    refuse("duplicate-course", "teach", write("repeat", dict(courses=[course, course])))

    def resign(data):
        data["pin"] = digest({k: v for k, v in data.items() if k != "pin"})

    forged = deepcopy(sessions)
    row = forged["rows"][0]["books"]["adaptive"][2]
    row["session"]["search"]["trials"][0]["probe"]["tests"][0] = 0
    resign(forged)
    refuse("changed", "review", review, *write("altered", forged))
    row["pin"] = digest(row["session"])
    resign(forged)
    refuse("replay", "review", review, *write("rehash", forged))
    switched = deepcopy(sessions)
    books = switched["rows"][0]["books"]
    books["narrow"], books["full"] = books["full"], books["narrow"]
    resign(switched)
    refuse("switched", "review", review, *write("modes", switched))
    switched = deepcopy(sessions)
    switched["files"]["cl41_guard.py"] = bad
    resign(switched)
    refuse("runtime", "review", review, *write("runtime-pin", switched))

    original = sessions["rows"][0]["books"]
    # Remove the hidden probe. Narrow must see precisely the same dialogue.
    absent = deepcopy(course)
    absent["lessons"][2]["probe"] = []
    new, out = pair("cl41", root / "absent", write("without", dict(courses=[absent])), review)
    other = load(*new)["rows"][0]["books"]
    results = load(*out)["rows"][0]["modes"]
    require(other["narrow"] == original["narrow"])
    require(all(results[m][0]["memory"] is True for m in MODES))

    # Move the witness to the first contrast. Both expanded modes now test B
    # against negative, and neither needs to ask for a probe.
    early = deepcopy(course)
    revision = early["lessons"][2]
    revision["negative"] = revision["probe"]
    new, out = pair("cl41", root / "early", write("earlier", dict(courses=[early])), review)
    other = load(*new)["rows"][0]["books"]
    results = load(*out)["rows"][0]["modes"]
    for mode in ("adaptive", "full"):
        session = other[mode][2]["session"]
        require(all(t["question"]["kind"] != "probe" for t in session["history"]))
        require(results[mode][0]["memory"] is results[mode][0]["static"] is None)
        require(results[mode][2]["proof"]["source"] == other[mode][2]["pin"])

    # Check that a correct sign cannot hide corruption in the nested proof.
    faults = {}
    for field, value in (("source", original["adaptive"][0]["pin"]), ("binding", {}),
                         ("children", []), ("atom", [])):
        broken = deepcopy(answers[3])
        broken["proof"]["children"][0][field] = value
        faults[field] = errors(original["adaptive"], test["questions"][3], broken, [0, 1])
        require(faults[field])
    return dict(rejected=failures, proof_faults=faults, no_probe=True, early_contrast=True)


def main(root):
    stand = local(Path(root))
    stand.mkdir()
    report = dict(history=repeat_history(stand), controls=controls(stand))
    print(json.dumps(report, ensure_ascii=False))
    print(store(stand / "checks.json", report))


if __name__ == "__main__":
    main(sys.argv[1])
