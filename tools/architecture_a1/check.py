"""Check stored A1 evidence without loading sklearn, joblib or runtime modules."""
import ast
from collections import Counter
import gzip
import hashlib
import json
import math
import re
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from boundary import ROOT, require
from inventory import BASE, DESKTOP, git, inventory

REPORT = ROOT / "docs/maintenance/architecture_a1"
BASELINE = "docs/maintenance/architecture_v2_01/baseline.json"
PIN = "cb920c7ec2dd8495ab25aad9071a0ca6761d317c174f4dabb79b73e4c7705226"


def source(name):
    return git("show", BASE + ":" + name)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def matrix(index):
    skills = []
    count = 0
    for line in (REPORT / "routes.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("| ") or line.startswith("| Вход"):
            continue
        entry, names, risk, ports, obs, test = map(str.strip, line.strip("|").split("|"))
        require(all([entry, names, risk, ports, obs, test]), line)
        if not names.startswith("+"):
            skills.extend(names.split())
        for ref in ports.split():
            path, symbol = ref.split(".")
            path += ".py"
            if path not in index["symbols"]:
                path = "modules/" + path
            require(symbol in index["symbols"][path], ref)
        require("tools/" + test + ".py" in index["files"] or test == "architecture_a1/check", test)
        count += 1
    classes = [k["intent"] for k in json.loads(source("data/intents.json"))["intents"]]
    require(Counter(skills) == Counter(classes) and len(set(classes)) == 51, "skill coverage")
    registries = {}
    for node in ast.walk(ast.parse(source("modules/actions.py"))):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Attribute):
            if node.target.attr in ("_execute_handlers", "_reply_handlers"):
                keys = [ast.literal_eval(k) for k in node.value.keys]
                require(set(keys) <= set(skills) and len(set(keys)) == len(keys), keys)
                registries[node.target.attr] = len(keys)
    require(len(registries) == 2 and count >= 40, "route coverage")
    return dict(rows=count, skills=len(skills), **registries)


def validate(data):
    baseline = json.loads(source(BASELINE))
    require(data["reproduced"] == baseline and data["runtime_sha256"] == PIN, "A0 drift")
    require(data["guard_controls"] == ["open", "os.rename", "subprocess.Popen", "socket.connect",
                                       "sqlite3.connect", "os.startfile"], "guard controls")
    require(data["unexpected"] == [] and data["profile_created"] is False and not data["stdout"],
            "external effect / unsolicited output")
    train = [(r["intent"], s.strip().lower()) for r in json.loads(source("data/intents.json"))["intents"]
             for s in r["examples"]]
    corpus = {x for _, x in train}
    require(len(train) == len(corpus) == 799, "training set")
    weights = {r["normalized_text_sha256"]: r["fit_repeats"]
               for r in json.loads(source("data/nlu_training_recipe.json"))["weights"]}
    texts = [s for _, s in train]
    texts += [s for _, s in train for _ in range(weights.get(digest(s.encode()), 1) - 1)]
    require(len(texts) == 840, "weights")
    require(sorted(n for f in data["folds"] for n in f["calibration"]) == list(range(840)), "partition")
    for f, target in zip(data["folds"], baseline["folds"], strict=True):
        cal = f["calibration"]
        fit = {texts[i] for i in set(range(840)) - set(cal)}
        shared = [i for i in cal if texts[i] in fit]
        require(f["overlap"] == shared and len(shared) == target["repeated_rows"]
                and len(cal) == target["calibration"]
                and len({texts[i] for i in shared}) == target["distinct_repeats"], "overlap")
    cases = [ast.literal_eval(n) for n in ast.walk(ast.parse(source("tools/eval_nlu.py")))
             if isinstance(n, ast.Dict) and "text" in [getattr(k, "value", "") for k in n.keys]
             and all(not isinstance(k, ast.Name) for k in n.values)]
    require(len(cases) == 132, "eval size")
    # 2026-12-12 12:00 at UTC+03:00. Do not mask nondeterministic deadlines.
    from datetime import datetime
    origin = datetime.fromisoformat("2026-12-12T12:00:00+03:00").timestamp()
    for i, dt in ((112, 1200), (113, 20), (114, 60)):
        require(data["raw_nlu"][i]["slots"]["due_at_epoch"] == origin + dt, "reminder clock")
    stats = Counter()
    for raw, case in zip(data["raw_nlu"], cases, strict=True):
        require(raw["text"] == case["text"] and raw["intent"] == raw["expected"] == case["intent"]
                and raw["in_train"] == (case["text"] in corpus), "NLU")
        called = any(e["event"] == "model" for e in raw["events"])
        stats[bool(raw["intent"]), raw["in_train"], called] += 1
    require(all(stats[x["positive"], x["in_train"], x["model_called"]] == x["n"]
                for x in baseline["eval_counts"]), "NLU counts")
    cases_by_id = {r["id"]: r for r in data["trace"]}
    require(len(cases_by_id) == len(data["trace"]) == 958, "missing or duplicate rows")

    def events(key, kind):
        return [e for e in cases_by_id[key]["events"] if e["event"] == kind]

    def dispatch(key):
        return [e["intent"] for e in events(key, "dispatch")]

    for key in cases_by_id:
        require(len(events(key, "result")) == 1 and events(key, "decision"), key)
        require(all(e["observed_effect"] is None for e in events(key, "port_return")), key)
        require(all(e["port"] in ("timer", "volume", "actions", "screenshot")
                    for e in events(key, "dispatch")), key)
    for i, (_, t) in enumerate(train):
        require(cases_by_id[f"train/{i}"]["text"] == t, "training input")
    for i, case in enumerate(cases):
        require(cases_by_id[f"eval/{i}"]["text"] == case["text"], "eval input")
    for group, items in [("pair", [s for p in baseline["pairs"] for s in p]), ("swap", baseline["swaps"])]:
        for i, expected in enumerate(items):
            key = f"{group}/{i}"
            r, = events(key, "result")
            require(dict(text=cases_by_id[key]["text"], result=r["reason"], slots=r["slots"],
                         source=r["rule"] or "model", confidence=round(r["confidence"], 3),
                         dispatch=dispatch(key)) == expected, key)
    failure = [e["event"] for e in cases_by_id["fault"]["events"]]
    require(failure[-5:] == ["speech_request", "dispatch", "service_error", "error_log", "result"]
            and events("fault", "result")[0]["reason"] == "executed"
            and dispatch("fault") == ["SCREENSHOT"], "fault")
    require(dispatch("repeat/early") == ["MUSIC_PLAY"] * 2 and dispatch("repeat/late") == ["MUSIC_PLAY"],
            "virtual time")
    require(dispatch("confirm/yes") == ["EMPTY_RECYCLE_BIN"] and not dispatch("confirm/no")
            and all(not events("confirm/" + k, "follow_result")[0]["pending"] for k in ("yes", "no")),
            "confirmation")
    return dict(rows=len(cases_by_id), decisions=sum(len(events(k, "decision")) for k in cases_by_id),
                dispatches=sum(len(dispatch(k)) for k in cases_by_id), direct_nlu=len(cases))


def profile(data, times):
    require([k for k, _ in times] == [r["id"] for r in data["trace"]], "timing keys")
    require(all(type(t) is int and t > 0 for k, t in times), "timings")
    stats = {}
    for group in ("eval", "train", "pair", "all"):
        ns = sorted(t for k, t in times if group == "all" or k.startswith(group + "/"))
        stats[group] = {"n": len(ns), "p50_ns": ns[math.ceil(len(ns)*.5)-1],
                        "p95_ns": ns[math.ceil(len(ns)*.95)-1], "max_ns": max(ns)}
    return stats


def check(directory):
    meta = json.loads((directory / "summary.json").read_bytes())
    require(meta["base"] == BASE, "base")
    require(meta["exits"] == {"risk": 1, "timer_action_runtime": 1, "volume_action_runtime": 1,
                             "timer_action_runtime_lf": 1, "volume_action_runtime_lf": 1,
                             "run-1": 0, "run-2": 0}, "worker status")
    require(set(meta["sha256"]) == {"inventory.json.gz", "run-1.json.gz", "run-2.json.gz",
                                    "perf-1.json", "perf-2.json", "timer_action_runtime.txt.gz",
                                    "timer_action_runtime_lf.txt.gz", "volume_action_runtime_lf.txt.gz",
                                    "volume_action_runtime.txt.gz", "risk.txt"}, "manifest")
    for name, sha in meta["sha256"].items():
        require(digest((directory / name).read_bytes()) == sha, name)
    index = json.loads(gzip.decompress((directory / "inventory.json.gz").read_bytes()))
    require(index == json.loads(json.dumps(inventory())), "inventory")
    require(matrix(index) == meta["matrix"], "matrix")
    require("project_inventory.md" in index["equal_on_return"]
            and not (ROOT / "project_inventory.md").exists(), "cleanup")
    require(DESKTOP + "/project_inventory.md" in
            (ROOT / "docs/maintenance/documentation_01/inventory.md").read_text(encoding="utf-8"), "link")
    records = [gzip.decompress((directory / f"run-{n}.json.gz").read_bytes()) for n in (1, 2)]
    require(records[0] == records[1] and digest(records[0]) == meta["decisions_sha256"], "repeats")
    data = json.loads(records[0])
    require(validate(data) == meta["observations"], "observations")
    for n in (1, 2):
        times = json.loads((directory / f"perf-{n}.json").read_bytes())
        require(profile(data, times) == meta["profiles"][n-1], "performance")
    common = {"actions", "action_contract", "action_authority", "action_broker"}
    failures = {"timer_action_runtime": common, "volume_action_runtime": common | {"timer_action_runtime"},
                "timer_action_runtime_lf": {"actions", "timer_service"},
                "volume_action_runtime_lf": {"actions", "audio_control", "media_control", "dialog_state"}}
    for name, paths in failures.items():
        count = len(paths)
        log = gzip.decompress((directory / (name + ".txt.gz")).read_bytes()).decode()
        failed = re.findall(r"path='(modules/[a-z_]+\.py)'[\s\S]*?AssertionError: '([0-9a-f]{64})' != '([0-9a-f]{64})'", log)
        require(len(failed) == count and {Path(p).stem for p, _, _ in failed} == paths, "failure details")
        for path, actual, expected in failed:
            blob = source(path)
            crlf = blob.replace(b"\n", b"\r\n")
            checkout, alternate = (blob, crlf) if name.endswith("_lf") else (crlf, blob)
            require(digest(checkout) == actual and (digest(alternate) == expected) == (path != "modules/actions.py"),
                    "unexpected source drift " + path)
        require(log.count("FAIL: ") == count and log.count("AssertionError: ") == count
                and all("SourceTopologyTests" in line for line in log.splitlines() if line.startswith("FAIL: "))
                and json.loads(log.splitlines()[-1])["errors"] == 0, name)
    log = (directory / "risk.txt").read_text(encoding="utf-8")
    require("RECORDING_MENTION" in log and '"blocked_risk_count": 1' in log, "risk guard")
    print(json.dumps({"verified": meta["observations"], "matrix": meta["matrix"],
                      "sha256": meta["decisions_sha256"]}))


if __name__ == "__main__":
    check(REPORT)
