"""Verify the frozen corpora, paired traces, historical runs and action expectations."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_bytes())


def actions(row):
    return [call["intent"] for call in row["calls"]]


def expect(row, action=None):
    assert actions(row) == ([action] if action else []), row
    assert row["screenshot_service_calls"] == int(action == "SCREENSHOT"), row
    assert not row["mode_events"], row


def verify():
    before, after = read("before.json"), read("after.json")
    assert before["model_sha256"] == after["model_sha256"] == read("../screenshot_review/delivery.json")["nlu_sha256"]
    assert before["tree"] == "57bf8acf7e713b405237be08cf870a23b14e1873"
    assert after["tree"] == "e31781eceffcc7e1224b9e7687f3c7c047d3f638"
    assert before["accept_threshold"] == after["accept_threshold"]
    assert before["corpus_sha256"] == after["corpus_sha256"] == hashlib.sha256((HERE/"additional.json").read_bytes()).hexdigest()
    for name, digest in read("prior/manifest.json")["sha256"].items():
        assert hashlib.sha256((HERE/"prior"/name).read_bytes()).hexdigest() == digest
    old, new = before["suites"], after["suites"]
    assert old.keys() == new.keys()
    for name in old:
        assert [r["input"] for r in old[name]] == [r["input"] for r in new[name]]
    for name, action in [("screenshot", "SCREENSHOT"), ("refuse", None), ("new_refuse", None),
                         ("new_SCREENSHOT", "SCREENSHOT"), ("new_MUSIC_PREV", "MUSIC_PREV"),
                         ("new_MUSIC_NEXT", "MUSIC_NEXT")]:
        for row in new[name]:
            expect(row, action)
    for name in ("review7", "review7_plain"):
        for i, row in enumerate(new[name]):
            expect(row, "SCREENSHOT" if i == 6 else None)
            assert row["guard_forced_SCREENSHOT"] == (i != 6)
    for r, ref in zip(new["review13"], read("../final_review/ambiguity.json"), strict=True):
        expect(r, "SCREENSHOT" if ref["control"] else None)
    for name, cases in [("refinement", read("additional.json")["refinement"]),
                        ("transcripts", read("transcripts.json"))]:
        for row, case in zip(new[name], cases, strict=True):
            expect(row, "SCREENSHOT" if case[-1] else None)
            assert row["final_text"] == case[-2]
            if name == "transcripts":
                assert row["before_refinement"] == case[1]
    native = read("native_after.json")
    for row, action in zip(native, [None, None, None, "SCREENSHOT", "OPEN_APP"], strict=True):
        expect(row, action)
    assert all(native[i]["native_refinement"]["changed"] for i in (0, 2))
    assert native[-1]["before_refinement"] == "открой дискорд"
    historical = read("prior/after.json")["regression"]
    assert len(historical) == 893
    for b,a,ref in zip(old["regression"],new["regression"],historical,strict=True):
        assert {k for k in a if b[k] != a[k]} <= {"guard_forced_SCREENSHOT"}, a
        assert [a["input"],a["intent"],a["reason"],actions(a),a["mode_events"]] == [
            ref[k] for k in ("text","intent","reason","dispatch","mode")], a
    return {name: {"cases": len(rows),
                   "dispatch_before": sum(len(r["calls"]) for r in old[name]),
                   "dispatch_after": sum(len(r["calls"]) for r in rows),
                   "mode_events_after": sum(len(r["mode_events"]) for r in rows)}
            for name, rows in new.items()}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
