"""CLI separation, session identity, baseline, adversarial replay and negative cases."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cl4_blind import FILES, HERE, MODES, digest, encode, file_hash, local, require
from cognitive_trials import save
from cl4_transfer import review, training, work

BASE = "../docs/desktop/evidence/cognitive-v4-3.json"


def replay():
    def lesson(text, contrast):
        return dict(text=text, consent=True, clarify=None,
                    positive=["Папка Юг сухая.", "Папка Юг проверена.", "Папка Юг — резерв."],
                    negative=[contrast, "Папка Мир проверена.", "Папка Мир не считается «резерв»."])
    phrase = "Если папка сухая и папка проверена, то папка называется «резерв»."
    swap = "Когда папка проверена и папка сухая, папка считается «резерв»."
    accepted = lesson(phrase, "Папка Мир не сухая.")
    failed = "Папка Мир сухая."
    q = dict(query="Папка Ива — резерв.", context=["Папка Ива сухая.", "Папка Ива проверена."], withdraw=[])
    return [(dict(id="swap", lessons=[accepted, lesson(swap, failed)]), [q]),
            (dict(id="replay", lessons=[accepted, lesson(phrase, failed), accepted]), [q])]


def main():
    root = local(Path(sys.argv[1]))
    folder = root/("cl4-open-"+sys.argv[2])
    folder.mkdir()

    def write(name, obj):
        path = folder/(name+".json")
        with path.open("xb") as f:
            f.write(obj if type(obj) is bytes else encode(obj)+b"\n")
        return path

    def run(mode, path, prior=None, bad="", fail=False):
        first = {"teach":"teacher", "review":"review", "reference":"reference"}[mode]
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(HERE.parent/"sv.py"), "--stand", str(root),
               "cognitive-v4-"+mode, "--"+first, str(path), "--sha256", "0"*64 if bad=="file" else file_hash(path)]
        if prior:
            key = "--sessions" if mode == "review" else "--predictions"
            cmd.extend([key, str(prior), key+"-sha256", "0"*64 if bad=="prior" else file_hash(prior)])
        p = subprocess.run(cmd, capture_output=True, timeout=100)
        if fail:
            require(p.returncode and b"Invalid CL4" in p.stderr)
            return p.returncode
        if p.returncode:
            raise RuntimeError(p.stderr.decode("utf8"))
        pin, out = p.stdout.decode("utf8").strip().split(" ", 1)
        result = local(Path(out))
        require(pin == file_hash(result))
        return result

    base = json.loads((HERE/BASE).read_bytes())
    cases = [r["course"] for r in base["rows"]]
    teacher = dict(courses=[training(c) for c in cases])
    tests = dict(review=[dict(id=c["id"], questions=review(c)) for c in reversed(cases)])
    structured = dict(reference=[dict(id=c["id"], lessons=[x["structured"] for x in c["lessons"]],
                                      knowledge=[x["expected"]["tree"] for x in c["lessons"]],
                                      questions=[dict(atoms=q["atoms"], goal=q["goal"], withdraw=q["withdraw"])
                                                 for q in c["queries"]]) for c in cases])
    t, q, g = (write(k,v) for k,v in (("teacher",teacher), ("tests",tests), ("structures",structured)))
    book = run("teach", t)
    out = run("review", q, book)
    comparison = run("reference", g, out)
    require(run("teach", t).read_bytes() == book.read_bytes() and
            run("review", q, book).read_bytes() == out.read_bytes() and
            run("reference", g, out).read_bytes() == comparison.read_bytes())
    sessions, result, control = [json.loads(p.read_bytes()) for p in (book, out, comparison)]
    matched = 0
    for row, learned, answer, gold in zip(base["rows"], sessions["rows"], result["rows"], control["rows"], strict=True):
        require(row["course"]["id"] == answer["id"] == learned["id"] == gold["id"])
        for m in MODES:
            # A larger initial search changes session hashes. Align exact lesson versions by index.
            mapping = {old["pin"]:new["pin"] for old,new in zip(row["book"], learned["books"][m], strict=True)}
            for a, b, d in zip(row["answers"], answer["modes"][m], gold["answers"], strict=True):
                normalized = encode(a)
                for previous,current in mapping.items():
                    normalized = normalized.replace(previous.encode(), current.encode())
                expected = json.loads(normalized)
                require(all(b[k] == expected[k] for k in b) and
                        all(a[k] == d[k]["answer"] for k in ("structured", "oracle")))
                matched += 1

    extra = replay()
    old = work([dict(teach=c, mode="adaptive") for c, qs in extra])
    old_results = work([dict(book=b, questions=qs) for b, (_,qs) in zip(old, extra, strict=True)])
    additions = [(r["course"], r["questions"]) for r in base["changes"]] + extra
    deny = deepcopy(teacher["courses"][0])
    deny["id"] = "denied"
    for x in deny["lessons"]:
        x["consent"] = False
    additions.append((deny, review(cases[0])))
    # Add an explicit fact opposing a derived intermediate conclusion.
    conflict = deepcopy(teacher["courses"][0])
    conflict["id"] = "intermediate"
    questions = deepcopy(review(cases[0])[2:3])
    questions[0]["context"].append("Витрина Венера не считается «сейф».")
    additions.append((conflict, questions))
    t2 = write("more", dict(courses=[c for c, qs in additions]))
    q2 = write("more-queries", dict(review=[dict(id=c["id"], questions=qs) for c, qs in additions]))
    more = run("teach", t2)
    more_out = run("review", q2, more)
    extended = json.loads(more_out.read_bytes())
    for r, ref in zip(extended["rows"][:-4], base["changes"], strict=True):
        for m in MODES:
            require([a["memory"] for a in r["modes"][m]] ==
                    [a["memory"] for a in ref["runs"][m]["after"]])
    for r in extended["rows"][-4:]:
        require(all(a["memory"] is None and a["static"] is None for xs in r["modes"].values() for a in xs))

    altered = deepcopy(sessions)
    altered["rows"][0]["books"]["adaptive"][0]["session"]["usable"] = False
    altered["pin"] = digest({k:v for k,v in altered.items() if k != "pin"})
    leak = deepcopy(tests)
    leak["review"][0]["questions"][0]["answer"] = True
    failures = dict(teacher=run("teach", t, bad="file", fail=True),
                    review=run("review", q, book, bad="file", fail=True),
                    sessions=run("review", q, book, bad="prior", fail=True),
                    reference=run("reference", g, out, bad="file", fail=True),
                    predictions=run("reference", g, out, bad="prior", fail=True),
                    mixed=run("teach", write("mixed", dict(**teacher, **tests)), fail=True),
                    duplicate=run("teach", write("duplicate", b'{"courses":[],"courses":[]}'), fail=True),
                    repeat=run("teach", write("repeat", dict(courses=teacher["courses"]*2)), fail=True),
                    changed=run("review", q, write("changed", altered), fail=True),
                    gold=run("review", write("leak", leak), book, fail=True),
                    role=run("reference", g, book, fail=True))
    summary = dict(matched=matched, negative=len(failures), revisions=len(base["changes"]),
                   original_wrong=sum(a[0]["memory"] is True for a in old_results),
                   blocked=sum(len(x) for x in extended["rows"][-2]["modes"].values()))
    save("v4-4", list(FILES)+[BASE,"cl4_transfer.py","cl4_blind_trials.py","cl4_courses.py","cl4_lessons.py",
                             "cl4_read_trials.py"],
         dict(sessions=sessions, result=result, control=control, old=old_results, replay=extra,
              extra_sessions=json.loads(more.read_bytes()), extended=extended, failures=failures, summary=summary))


if __name__ == "__main__":
    main()
