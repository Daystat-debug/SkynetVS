"""Prepare question-only inputs and a shared glossary from frozen pre-control sources."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_competing_structures as old

DIR = old.DIR.parent / "core_46"
HISTORY = old.lab.history


def rows():
    return [old.lab.annotated(*line.split("|")) for line in
            (DIR / "control.txt").read_text(encoding="utf-8").splitlines() if line]


def write(name, obj):
    (DIR / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8", newline="\n")


def prepare():
    data = rows()
    old.audit(data)
    prior = old.control()
    assert not ({c["q"].casefold() for c in prior} & {c["q"].casefold() for c in data})
    questions = {c["id"]: c["q"] for c in data}
    questions.update({"H-" + c["id"]: c["q"] for c in HISTORY()})
    assert len(questions) == 103
    write("questions.json", questions)
    ins = old.lab.inspector()
    labels = {}
    for tags in ins.frozen.bank["entries"].values():
        for tag in tags:
            head, value = tag.split("/", 1)
            labels.setdefault(head, set()).add(value)
    ledger = []
    for item in ins.ledger.active.values():
        ledger.append([item["head"], item["value"], item["scope"], item["forms"]])
    concepts = {node["value"] for c in old.lab.panel("train") for node in c["nodes"]}
    write("glossary.json", dict(labels={k: sorted(v) for k,v in sorted(labels.items())},
          facets=sorted(concepts), confirmed=ledger))


if __name__ == "__main__":
    prepare()
