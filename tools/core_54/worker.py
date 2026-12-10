"""Trusted language-only subprocess. Load the frozen language reader before sealing I/O."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"core_53")]
from semantic_process import seal
from acquisition import encode, fields, proposal, require
from constructions import decide


def main():
    sys.addaudithook(seal)
    request = json.loads(sys.stdin.buffer.read())
    try:
        if request.get("mode") == "proposal":
            fields(request, "mode", "event")
            result = proposal(request["event"])
        else:
            fields(request, "question", "events", "reply", "journal", "mode")
            require(request["mode"] in ("C", "C0", "B"), "unknown_mode")
            result = decide(**request)
            result.update(question=request["question"], reply=request["reply"])
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        result = dict(state="invalid_input", reason=str(exc), candidates=[])
    sys.stdout.buffer.write(encode(result))


if __name__ == "__main__":
    main()
