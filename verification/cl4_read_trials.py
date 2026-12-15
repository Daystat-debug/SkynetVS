"""Open semantic sets, with a second pass in a different order."""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cognitive_trials import HERE, batch, require, save
from cognitive_core import digest

LANGUAGE = ["cl4_language.py", "cognitive_language.py", "frames.py", "cognitive_core.py",
            "../src/skynet/temporal.py", "../src/skynet/targets.py"]


def main():
    items = json.loads((HERE / "cl4_open.json").read_bytes())
    texts = [x["text"] for x in items]
    rows = batch("cl4_language.py", texts)
    reverse = batch("cl4_language.py", texts[::-1])
    require(rows == reverse[::-1])
    summary = dict(exact=0, greedy=0, extra=0, missing=0, false_unique=0)
    for x, row in zip(items, rows, strict=True):
        expected = set(map(digest, x["gold"]))
        actual = [digest(c["obligation"]) for c in row]
        summary["exact"] += set(actual) == expected
        summary["greedy"] += set(actual[:1]) == expected
        summary["extra"] += len(set(actual) - expected)
        summary["missing"] += len(expected - set(actual))
        summary["false_unique"] += len(actual) == 1 and set(actual) != expected
    save("v4-1", LANGUAGE + ["cl4_open.json", "cl4_read_trials.py", "cognitive_trials.py"],
         dict(rows=rows, reverse=digest(reverse), summary=summary))


if __name__ == "__main__":
    main()
