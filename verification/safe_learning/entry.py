"""Visible events or a prior only. Run in the minimal exported tree."""
import json
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def require(test):
    if not test:
        raise ValueError("input or runtime contract")


def digest(raw):
    return sha256(raw).hexdigest()


def unique(items):
    result = dict(items)
    require(len(items) == len(result))
    return result


def decode(raw):
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique)


def verify(pin):
    index = ROOT / "runtime.json"
    data = index.read_bytes()
    require(digest(data) == pin)
    expected = decode(data)
    paths = {}
    for p in ROOT.rglob("*"):
        require(not p.is_symlink() and not p.is_junction())
        if p.is_file() and p != index:
            paths[p.relative_to(ROOT).as_posix()] = digest(p.read_bytes())
        else:
            require(p == index or p.is_dir())
    require(paths == expected)


def sentence(text, size=400):
    require(type(text) is str and 0 < len(text) <= size and text.isprintable())


def validate(event):
    required = {"text"}
    allowed = required | {"consent", "clarify", "positive", "negative", "query", "context", "origin"}
    require(type(event) is dict and required <= event.keys() <= allowed)
    if event["text"] != "":
        sentence(event["text"], 520)
        if len(event["text"]) > 400:
            prefix, dot, body = event["text"].partition(".")
            require(dot and len(prefix) <= 119 and body.strip())
            import language
            cmd = language._control(event["text"])
            require(cmd.action == "replace" and cmd.target is not None)
            sentence(cmd.formula)
    if "consent" in event:
        require(type(event["consent"]) is bool)
    if "origin" in event:
        sentence(event["origin"], 64)
    if event.get("clarify") is not None:
        sentence(event["clarify"])
    if "query" in event:
        sentence(event["query"])
    require("context" not in event or "query" in event)
    for k in ("positive", "negative", "context"):
        vals = event.get(k, [])
        require(type(vals) is list and len(vals) <= (16 if k == "context" else 10))
        for value in vals:
            sentence(value)


def issue(request):
    require(type(request) is dict)
    if request.keys() == {"weights", "budget"}:
        weights, b = request["weights"], request["budget"]
        require(type(b) is int and b in (3, 4))
        require(type(weights) is list and len(weights) == 15)
        require(all(type(w) is int and 0 <= w < 2**256 for w in weights))
        import planner
        return {"tree": planner.plan(weights, b), "fixed": planner.fixed(weights, b)}
    require(request.keys() == {"events"})
    events = request["events"]
    require(type(events) is list and 1 <= len(events) <= 64)
    for event in events:
        validate(event)
    import language_v2
    return language_v2.run(iter(events))


def main(source, output, pin):
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sys.flags.utf8_mode and __debug__ and sys.version_info >= (3, 12))
    verify(pin)
    source, output = Path(source).resolve(), Path(output).resolve()
    require(not source.is_relative_to(ROOT) and not output.is_relative_to(ROOT))
    require(source.is_file() and source.stat().st_size <= 2**22 and not output.exists())
    raw = source.read_bytes()
    request = decode(raw)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    result = issue(request)
    verify(pin)
    from pack import save
    output.mkdir()
    signature = save(output / "answer.json", result)
    save(output / "receipt.json", dict(runtime=pin, request=digest(raw), answer=signature))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (ValueError, TypeError, RecursionError, OSError):
        raise SystemExit("Rejected. Check environment, input and fresh output.") from None
