"""Pack or independently verify the open stream. No CL4.2 engine imports."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from cl4_dialogue import facts
from check42 import check, verify


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(data):
    return sha256(data).hexdigest()


def pack(dev, rail, dest):
    """First run test42.py in dev and rail, each with a fresh directory."""
    package = {}
    for stage, folder in (("dev", dev), ("rail", rail)):
        summary = json.loads((folder / "summary.json").read_bytes())
        check(summary["source"]["stage"] == stage, "stage")
        for group, manifest in summary["streams"].items():
            data = package[group] = {}
            paths = [*manifest["inputs"].keys(), "events", "pass1/sessions", "pass1/predictions"]
            for item in paths:
                data[Path(item).name] = json.loads((folder / group / (item + ".json")).read_bytes())
    raw = encode(package) + b"\n"
    with dest.open("xb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as out:
        out.write(raw)
    print("stream", sha(raw), "gzip", sha(dest.read_bytes()))


def transcribe(texts, gold, query=False):
    if gold is None:
        return facts([s.removesuffix("?") if query else s for s in texts])
    result = []
    for s in texts:
        trees = gold[s]
        if len(trees) != 1 or trees[0]["body"]:
            return None
        result.append(trees[0]["head"])
    return result


def rebuild(course, book, gold):
    projected = []
    for i, (row, lesson) in enumerate(zip(book, course["lessons"], strict=True)):
        s = row["session"]
        check(sha(encode(s)) == row["pin"], "session pin")
        check(sha(encode({k: v for k, v in row.items() if k != "version"})) == row["version"], "version")
        check(all(row[k] == lesson[k] for k in ("source", "period")), "lesson scope")
        check(s["event"] == [course["id"], i] and s["source"]["quote"] == lesson["text"], "event")
        check(len(s["history"]) == s["cost"] <= 6, "budget")
        check(s["episode"] == sha(encode([s["event"], lesson["text"]])), "episode")
        samples, tickets, seen = {}, {}, set()
        for j, turn in enumerate(s["history"]):
            q, reply = turn["question"], turn["reply"]
            kind = q["kind"]
            check(kind not in seen and reply["value"] == lesson[kind], "observation")
            seen.add(kind)
            prompt = {k: v for k, v in q.items() if k != "ticket"}
            check(sha(encode([s["episode"], j + 1, s["history"][:j], prompt]))
                  == q["ticket"] == reply["ticket"], "ticket")
            check(sha(encode(q["choices"])) == q["proposal"] == reply["proposal"], "proposal")
            if kind in ("positive", "negative", "probe"):
                samples[kind] = transcribe(reply["value"], gold)
                tickets[kind] = q["ticket"]
        if s["usable"]:
            check(s["saved"] and lesson["consent"] and "consent" in seen, "consent")
            check(s["status"] in ("supported", "revised"), "usable")
            if s["status"] == "revised":
                check("approve" in seen and lesson["approve"], "approval")
        projected.append(dict(pin=row["pin"], source=row["source"], period=row["period"], version=row["version"],
                              tree=s["tree"], usable=s["usable"], samples=samples, tickets=tickets))
    return projected


def recount(directory):
    raw = gzip.decompress((directory / "stream42.json.gz").read_bytes())
    package = json.loads(raw)
    manifests = {}
    for name in ("dev", "rail"):
        report = json.loads((directory / f"{name}.json").read_bytes())
        check(report["source"]["stage"] == name, "stage")
        for label, item in report["streams"].items():
            check(label not in manifests, "duplicate group")
            check(report["results"][label]["issues"] == [], "issue")
            manifests[label] = item
    check(package.keys() == manifests.keys(), "groups")
    total = Counter()
    for label, data in package.items():
        manifest = manifests[label]
        run, repeat = manifest["runs"]
        check(run == repeat, "runs")
        pins = dict(manifest["inputs"], sessions=run[0], predictions=run[1], events=manifest["events"])
        check(data.keys() == pins.keys(), "files")
        for key, pin in pins.items():
            check(sha(encode(data[key]) + b"\n") == pin, "file hash")
        events = iter(data["events"])
        gold = data["key"]["gold"]
        for course, tests, key, sessions, results in zip(
                data["teacher"]["courses"], data["questions"]["review"], data["key"]["cases"],
                data["sessions"]["rows"], data["predictions"]["rows"], strict=True):
            check(course["id"] == sessions["id"] == results["id"] == tests["id"], "course")
            for mode in ("narrow", "adaptive", "full"):
                book = sessions["books"][mode]
                rows = rebuild(course, book, gold)
                for i, (q, pred, y) in enumerate(zip(tests["questions"], results["modes"][mode],
                                                     key["expected"][mode], strict=True)):
                    goal = transcribe([q["query"]], gold, query=True)
                    parsed = dict(q, context=transcribe(q["context"], gold), goal=goal[0] if goal else None)
                    check(all(pred[k] == parsed[k] for k in ("source", "period", "at", "withdraw", "retract",
                                                             "context", "goal")), "query")
                    truth = verify(rows, parsed, pred)
                    event = next(events)
                    check(event["mode"] == mode and event["index"] == i and event["course"] == course["id"],
                          "event identity")
                    check(pred["memory"] is truth["answer"] is event["answers"]["memory"] is event["expected"] is y,
                          "answer")
                    total["questions"] += 1
                    total["answered"] += y is not None
                    total["independent"] += i in key.get("independent", [])
                    total["suspended"] += len(truth["blocked"])
                    total["causes"] += sum(map(len, truth["blocked"].values()))
                    total["conflicts"] += pred["reason"] == "conflict"
                    total["multiple"] += any(len(x) > 1 for x in truth["supports"].values())
        check(next(events, None) is None, "event count")
    print("stream", sha(raw), dict(total))
    check(total["questions"] == 2082 and total["answered"] == 996, "frozen sample")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "pack":
        pack(*map(Path, sys.argv[2:]))
    elif len(sys.argv) == 2:
        recount(Path(sys.argv[1]))
    else:
        raise SystemExit("recount42.py DOCS | pack DEV RAIL DEST")
