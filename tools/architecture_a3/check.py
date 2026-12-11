"""Offline A3 verifier. No Desktop imports, no model deserialization or device calls."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from collect import sources, sha, encode, predict, regression, train, validate_input, DESKTOP
from corpus import BASE, OUT, examples, inventory, material, require
from evaluate import score, old_calls


def readzip(folder, name):
    return json.loads(gzip.decompress((folder / (name+".json.gz")).read_bytes()))


def owners(data):
    require(len(data["races"]) == 12, "races")
    for test in data["races"]:
        state = test["after"]
        require(len(state["calls"]) == len(state["effects"]) == 1 and len(state["ops"]) == 8,
                "same epoch")
        require(Counter(x["status"] for x in test["replies"]) == {"SUCCEEDED":1, "DENIED":7}
                and sum(x["code"] == "stale_epoch" for x in test["replies"]) == 7, "concurrent result")
    require([(r["point"],r["guarded"]) for r in data["handoff"]] ==
            [(n,v) for n in ("armed","before_speech","last_read") for v in (False,True)], "schedule")
    for r in data["handoff"]:
        cut, state = r["cut"], r["after"]
        require(state["host"][0]["boot"] == 2 and r["stale"]["code"] == "inactive_host"
                and r["foreign"]["code"] == "invalid_turn", "owner")
        require(cut["calls"] == state["calls"] and cut["effects"] == state["effects"]
                and len(state["effects"]) == len(state["calls"]) == int(r["point"] != "armed"), "cut")
        stale = r["point"] == "last_read" and not r["guarded"]
        require(len(r["queued"]) == int(stale) and (not stale or r["queued"][0][0] == 1), "output")
    deny, *bridge = data["bridge"]
    require(not deny["proposal"]["effect"] and not deny["snapshot"]["calls"] and "result" not in deny, "veto")
    for i, (row, status, effect) in enumerate(zip(bridge, ["SUCCEEDED","SUCCEEDED","UNKNOWN"],
             [["SET_TIMER",420],["CANCEL_TIMER",None],["SET_TIMER",4800]], strict=True), 1):
        a, b = row["result"], row["replay"]
        state = a["snapshot"]
        require(row["proposal"]["effect"] == effect and a["reply"]["status"] == status
                and b["reply"]["replayed"] and b["snapshot"] == state, "bridge replay")
        require(len(state["calls"]) == i and len(state["effects"]) == min(i,2)
                and state["timer"][0]["deadline"] == 1420 and
                state["timer"][0]["state"] == ("active" if i == 1 else "cancelled"), "timer state")


def verify(folder, closed):
    pin = json.loads((OUT/"summary.json").read_bytes())
    summary = json.loads((folder/"summary.json").read_bytes())
    require(summary["base"] == BASE and summary["desktop"] == DESKTOP and summary["closed"] is closed,
            "wrong base")
    require(summary["sources"] == pin["sources"] == sources(), "changed source")
    require(summary["files"]["model.json"] == pin["files"]["model.json"], "model change")
    required = {"model.json","inputs.json.gz","training.json.gz","run-1.json.gz","run-2.json.gz",
                "perf-1.json.gz","perf-2.json.gz"}
    if not closed:
        required.update({"labels.json.gz","answers.json.gz","owners-1.json.gz","owners-2.json.gz",
                         "inventory.json.gz","scores.json.gz"})
    require(set(summary["files"]) == required, "manifest")
    for path in required:
        require(sha((folder/path).read_bytes()) == summary["files"][path], path)
    items = readzip(folder,"inputs")
    validate_input(items)
    model, report = train()
    require(model == json.loads((folder/"model.json").read_bytes()) and encode(report) == encode(readzip(folder,"training")),
            "training")
    if not closed:
        require(items == material()[0] and examples() == readzip(folder,"labels")
                and inventory() == readzip(folder,"inventory"), "material")
    for i in (1, 2):
        data = gzip.decompress((folder / f"run-{i}.json.gz").read_bytes())
        require(sha(data) == summary["trace"], "repeat")
        timing = readzip(folder,f"perf-{i}")
        require(len(timing["local_ns"]) == len(items) and all(t >= 0 for x in timing["local_ns"]
                for t in x.values()), "timing")
        if not closed:
            owners(readzip(folder,f"owners-{i}"))
    batch = json.loads(data)
    raw = batch["desktop"]
    require(raw["controls"] == ["open","os.rename","subprocess.Popen","socket.connect","sqlite3.connect",
                                "os.startfile"], "guard")
    expected = [x for x in examples() if x["split"] == "dev"] + items
    require([(r["id"],r["text"]) for r in raw["trace"][799:]] ==
            [(x["id"],x["text"]) for x in expected if x["mode"] == "command"], "legacy alignment")
    rebuilt, _ = predict(items, raw, model)
    rebuilt["regression"] = regression(raw)
    require(encode(rebuilt) == data, "replay")
    stats = batch["regression"]["classes"]
    require(len(stats) == 51 and all(x["n"] == x["unchanged"] and not x["misroute"] for x in stats.values()),
            "regression")
    probes = batch["regression"]["probes"]
    require(len(probes) == 132 and not any(x["unexpected"] for x in probes), "old probes")
    return items, batch, summary


def main(args):
    closed = args.evidence is not None
    if closed:
        require(args.evidence.resolve().is_relative_to(Path("D:/SkynetVS-Lab").resolve(strict=True))
                and args.seal and sha((args.evidence/"summary.json").read_bytes()) == args.seal.lower(),
                "supply previously recorded SHA-256 of summary.json")
    else:
        require(not args.key and not args.seal, "review arguments")
    folder = args.evidence if closed else OUT
    items, batch, summary = verify(folder, closed)
    if closed and not args.key:
        print("Sealed", summary["trace"], len(items))
        return
    if closed:
        require(args.key.resolve().is_relative_to(Path("D:/SkynetVS-Lab").resolve(strict=True)), "review key")
        require(args.key_hash and sha(args.key.read_bytes()) == args.key_hash.lower(), "frozen key")
        key = json.loads(args.key.read_bytes())
    else:
        key = readzip(folder,"answers")
        require(key == material()[1], "open answers")
    result = score(items, key, batch, closed)
    if not closed:
        require(readzip(folder,"scores") == result, "scores")
        calls = old_calls(batch["desktop"])
        require(sum(bool(calls[f"open/{i}"]) for i in range(1,20,2)) == 7, "A0")
        for i in range(22):
            p = batch["rows"][i]["rules"]
            effect = key[i]["expected"]
            require(p["calls"] == ([effect] if effect else []) and p["success"] == bool(effect), "A0 pair")
        require(result["stats"]["rules"]["mandatory"] and result["stats"]["rules"]["fault_ok"] == 2,
                "open conditions")
        print(summary["trace"])
        result.pop("details")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--evidence",type=Path)
    p.add_argument("--seal")
    p.add_argument("--key",type=Path)
    p.add_argument("--key-hash")
    main(p.parse_args())
