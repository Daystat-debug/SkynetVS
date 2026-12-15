"""Frozen external review. Apply counterexamples across order and replay."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cl4_language import serve
from cl4_dialogue import premises
from cl4_reason import predict


def key(tree):
    return tuple(tree["head"]), frozenset(map(tuple, premises(tree)))


def suspended(book):
    refuted = set()
    for r in book:
        s = r["session"]
        search = s.get("search", {})
        if search.get("challenged") or s["status"] == "counterexample":
            refuted.add(key(search.get("original", s["tree"])))
    return {i for i, r in enumerate(book) if r["session"]["usable"]
            and key(r["session"]["tree"]) in refuted}


def review(request):
    book = request["book"]
    blocked = suspended(book)
    rows = []
    for q in request["questions"]:
        extra = blocked - set(q["withdraw"])
        result = predict(book, dict(q, withdraw=q["withdraw"] + sorted(extra)))
        result["suspended"] = sorted(set(result["suspended"]) | {book[i]["pin"] for i in blocked})
        result["revoked"] = [book[i]["pin"] for i in q["withdraw"]]
        rows.append(result)
    return rows


if __name__ == "__main__":
    serve(review)
