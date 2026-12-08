"""Replay archived prediction calls. Strict scores and diagnostic representation slices."""
import argparse
import ast
from collections import Counter
import gzip
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_core50 as lab
from score_core49 import equal, unique


def invalid(value):
    raise ValueError(value)


def extract(text):
    text = text.strip()
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*\n(.*?)\n\s*\x60{3}", text, re.S | re.I)
    if fence:
        text = fence[1].strip()
    try:
        value = json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    except ValueError:
        return {}, "invalid_json"
    if not isinstance(value, dict):
        return {}, "not_object"
    return value, None if set(value) == set("xyz") else "keys"


def same_form(a, b):
    if isinstance(a, bool):
        return isinstance(b, bool)
    if type(a) in (float, int):
        return type(b) in (float, int)
    if isinstance(a, list) and isinstance(b, list):
        return all(same_form(x,y) for x,y in zip(a,b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(same_form(a[k],b[k]) for k in a)
    return type(a) is type(b)


def alternate(expected, value):
    if isinstance(value, dict) and len(value) == 1 and next(iter(value)) in ("value", "result"):
        value = next(iter(value.values()))
    if isinstance(expected, dict) and isinstance(value, str):
        return expected.get("exception") == value
    if isinstance(value, str) and not isinstance(expected, str):
        try:
            value = json.loads(value)
        except ValueError:
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                return False
    if isinstance(value, tuple):
        value = list(value)
    return equal(expected, value)


def score(profile, panel, run, targets):
    cases = lab.material(panel)
    assert [r["id"] for r in run["rows"]] == list(cases)
    assert run["meta"]["defaults"]["n_ctx"] == 8192
    stats = Counter()
    details = {}
    solved = set()
    for row in run["rows"]:
        ident = row["id"]
        assert row["request"] == lab.wire(lab.request(profile, cases[ident]))
        assert lab.sha(row["request"]) == row["request_sha256"]
        if "response" in row:
            assert lab.sha(row["response"]) == row["response_sha256"]
        stats["calls"] += 1
        stats["wall_s"] += row["end"]-row["start"]
        if "error" in row:
            stats["technical"] += 1
            details[ident] = {"technical":row["error"]}
            continue
        resp = json.loads(row["response"])
        choice = resp["choices"][0]
        msg = choice["message"]
        final = msg.get("content") or ""
        reasoning = msg.get("reasoning_content") or ""
        stop = choice["finish_reason"]
        stats["length"] += stop == "length"
        usage = resp["usage"]
        assert usage["prompt_tokens"] + 4096 <= 8192 and usage["completion_tokens"] <= 4096
        stats["max_input"] = max(stats["max_input"], usage["prompt_tokens"])
        stats["input_tokens"] += usage["prompt_tokens"]
        stats["output_tokens"] += usage["completion_tokens"]
        stats["with_reasoning"] += bool(reasoning.strip())
        values, error = extract(final)
        stats["bad_object"] += error is not None
        stats["empty_final"] += not final.strip()
        status = {}
        recoverable = []
        # A separate, non-scoring diagnostic can recognize a single Python literal object.
        diagnostic = values
        if error == "invalid_json":
            try:
                candidate = final.strip()
                fence = re.fullmatch(r"\x60{3}(?:python|json)?\s*\n(.*?)\n\s*\x60{3}", candidate, re.S | re.I)
                literal = ast.literal_eval(fence[1] if fence else candidate)
                if isinstance(literal, dict):
                    diagnostic = literal
            except (SyntaxError, ValueError):
                pass
        for key, expected in targets[ident].items():
            if key not in values:
                result = "missing"
            elif equal(expected,values[key]):
                result = "correct"
            else:
                result = "wrong_value" if same_form(expected,values[key]) else "wrong_form"
            status[key] = result
            stats[result] += 1
            if result != "correct" and key in diagnostic and alternate(expected, diagnostic[key]):
                recoverable.append(key)
        stats["representation_only"] += len(recoverable)
        if error is None and stop == "stop" and all(v=="correct" for v in status.values()):
            solved.add(ident)
        details[ident] = dict(results=status, final=final, finish=stop, object_error=error,
                              representation_only=recoverable, reasoning_chars=len(reasoning),
                              usage=usage, wall_s=round(row["end"]-row["start"],4))
    pairs = sorted(k[:-1] for k in solved if k.endswith("a") and k[:-1]+"b" in solved)
    stats["wall_s"] = round(stats["wall_s"],4)
    for k in ("technical","correct","length","missing","wrong_form","wrong_value","bad_object","representation_only"):
        stats.setdefault(k,0)
    return dict(counts=dict(stats), solved=sorted(solved), pairs=pairs, passed=len(solved)>=10, episodes=details,
                max_rss_mib=round(max(v[1] for v in run["resources"])/2**20,1),
                max_card_mib=max(v[2] for v in run["resources"]))


def replay(panel):
    archive = json.loads(gzip.decompress((lab.DIR/(panel+"-raw.json.gz")).read_bytes()))
    targets = json.loads((lab.OLD/"targets.json").read_bytes()) if panel=="main" else {
        "T1":{"x":2,"y":4,"z":1}, "T2":{"x":"Б","y":"","z":"д"}}
    return {p:score(p,panel,run,targets) for p,run in archive.items()}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("panel",choices=("smoke","main"))
    cli.add_argument("action",choices=("record","verify"))
    args = cli.parse_args()
    result = replay(args.panel)
    path = lab.DIR/(args.panel+"-scores.json")
    if args.action == "verify":
        assert json.loads(path.read_bytes()) == result
    else:
        with path.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(result,out,ensure_ascii=False,indent=2)
            out.write("\n")
