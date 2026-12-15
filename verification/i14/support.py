"""Reconstruct CL3 target coverage from the two public streams, without its learner."""
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2] / "docs/desktop/evidence"
SOURCES = {
    "cognitive-v3-2.json": "d72041fe4f5e5547a94d8e18c12ff23b71676e8a5925375786f03247cb93fea3",
    "cognitive-v3-3.json": "8f714e5bd0f1720473a75c9e01e0ef0e7540155936244f1b7f9189b318bba298",
}


def stream(name):
    data = (ROOT / name).read_bytes()
    if sha256(data).hexdigest() != SOURCES[name]:
        raise ValueError(f"Different CL3 source: {name}")
    return json.loads(data)


def variables(table):
    """Bit i matters iff changing it can alter the output for some input."""
    return {i for i in range(6) if any(
        ((table >> k) ^ (table >> (k ^ (1 << i)))) & 1 for k in range(64))}


def space(tables):
    # One local step, at most four distinct input bits after inlining.
    atoms = {sum(1 << k for k in range(64) if k & (1 << i)) for i in range(6)}
    atoms.update(tables)
    result = set(atoms)
    for (a, x), (b, y) in combinations([(t, variables(t)) for t in atoms], 2):
        if x.isdisjoint(y) and len(x | y) <= 4:
            result.update((a & b, a | b, a ^ b))
    return result


def audit(session, target, cards):
    options = space(cards[pin] for pin in session["prefix"] if pin in cards)
    if len(options) != session["end"]["cost"]["functions"]:
        raise ValueError("CL3 hypothesis count")
    live = {t for t in options if all(bool((t >> k) & 1) == y for k, y in session["seeds"])}
    initial = len(live)
    for step in [*session["turns"], session["end"]]:
        # Verify the full survivor set, not just its cardinality.
        data = json.dumps(sorted(live), separators=(",", ":")).encode()
        if len(live) != step["n"] or sha256(data).hexdigest() != step["live"]:
            raise ValueError("CL3 version space")
        if "k" in step:
            live = {t for t in live if bool((t >> step["k"]) & 1) == step["reply"]}
    return dict(pin=session["pin"], size=len(options), after_seeds=initial,
                represented=target in options, questions=len(session["turns"]),
                correct=session["card"] is not None and session["card"]["value"] == target)


def run():
    rows = stream("cognitive-v3-2.json")["rows"]
    rotations = stream("cognitive-v3-3.json")["rotation"]
    cards = {s["pin"]: s["card"]["value"] for row in rows
             for s in row["sessions"] if s["card"] is not None}
    linked = [row for row in rows if row["group"] == "linked"]
    paired, unrelated = [], []
    for row, swap in zip(linked, rotations, strict=True):
        original, other = row["sessions"][0], swap["other"]
        if (original["pin"] != swap["restored"] or
                any(original[k] != other[k] for k in ("course", "name", "mode", "limit", "seeds"))):
            raise ValueError("CL3 unpaired rotation")
        target = row["target"]["value"]
        paired.append(dict(course=original["course"], name=original["name"], target=target,
                           memory=audit(original, target, cards), rotated=audit(other, target, cards)))
    for row in rows:
        if row["group"] == "other":
            s, target = row["sessions"][0], row["target"]["value"]
            unrelated.append(dict(course=s["course"], name=s["name"], target=target,
                                  memory=audit(s, target, cards)))
    summary = dict(pairs=len(paired), unrelated=len(unrelated))
    for subset, key, label in ((paired, "memory", "original"), (paired, "rotated", "rotated"),
                               (unrelated, "memory", "other")):
        summary[label] = {field: sum(r[key][field] for r in subset)
                          for field in ("represented", "correct", "questions")}
    for k in ("size", "after_seeds", "represented"):
        summary["equal_" + k] = sum(r["memory"][k] == r["rotated"][k] for r in paired)
    return dict(sources=SOURCES, paired=paired, unrelated=unrelated, summary=summary)
