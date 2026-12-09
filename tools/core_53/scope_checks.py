"""Replay the disclosed C23 lookup defect and its neighbours through the CLI."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = "0cf7f767cabf6fc4cd1fe2393f71120fc59f66ca"
HISTORICAL = "детекторе обращения"
TERM = "очищенный текст"


def lesson(event, entry):
    return [dict(id=event, step="ask"), dict(id=event, step="explain", entry=entry),
            dict(id=event, step="confirm", replaces=None)]


def cases():
    history = json.loads(gzip.decompress((ROOT / "docs/maintenance/core_52/text.json.gz").read_bytes()))["historical"]
    original = history["cases"]["C23"]["question"]
    base = dict(commit=history["commit"], manifest=history["manifest"], knowledge=True)
    first = history["appended"]
    second_entry = dict(first[1]["entry"], explanation="Последовательно: верхний регистр.")
    second = lesson("other-text", second_entry)
    pair = first + second
    term_events = ["open-text", "other-text"]

    def text(area, events):
        return dict(**base, question=original.replace(HISTORICAL, area), events=history["events"] + events)

    def alias(event, form, domain):
        return lesson(event, dict(head="domain", scope=["*"], forms=[form], value=domain))

    alias_form = "приёмнике команд"
    places = alias("location-a", alias_form, "hotword")
    other_place = alias("location-b", alias_form, "other")
    ambiguous = "no_unique_confirmed_transformation"
    yield "review", text(HISTORICAL, pair), ambiguous, "ambiguous", term_events
    yield "historical_module", text("модуле обращения", pair), ambiguous, "ambiguous", term_events
    yield "literal", text("модуле hotword", pair), ambiguous, "ambiguous", term_events
    yield "confirmed", text(alias_form, places + pair), ambiguous, "ambiguous", term_events
    yield "override_literal", text("модуле spare", alias("override", "модуле spare", "hotword") + pair), ambiguous, "ambiguous", term_events
    # Match the source in either scope so the test specifically probes the requested term.
    speech = next(e["entry"] for e in history["events"] if e["id"]=="D13" and e["step"]=="explain")
    override = alias("override", HISTORICAL, "spare") + lesson("other-source", dict(speech, scope=["spare"]))
    yield "override_historical", text(HISTORICAL, override + pair), ambiguous, "unknown_concept", []
    yield "conflicting_domains", text(alias_form, places + other_place + pair), "ambiguous_domain", "ambiguous", ["location-a", "location-b"]
    foreign = lesson("foreign", dict(second_entry, scope=["other"]))
    yield "pending_and_foreign", text(HISTORICAL, first[:-1] + foreign), ambiguous, "unknown_concept", []
    yield "single_confirmed", text(alias_form, places + first + foreign), None, "unique", []
    unsupported = lesson("arithmetic-definition", dict(second_entry, explanation="Десятичный разряд единиц абсолютного числа."))
    yield "known_other_theory", text(HISTORICAL, unsupported), "outside_text_definition_grammar", "unsupported", []
    wildcard = lesson("wildcard", dict(second_entry, scope=["*"]))
    yield "text_wildcard", text(HISTORICAL, first + wildcard), ambiguous, "ambiguous", ["open-text","wildcard"]
    numeric = dict(head="entity", forms=["цифры"], scope=["*"], explanation="Десятичный разряд единиц абсолютного числа.")
    yield "integer_wildcard", dict(**base, question="В парсере длительности: проверка для цифры и результат ветви, интервал от 2 до 4?",
                                   events=lesson("global-digit", numeric)), "no_unique_confirmed_sense", "unknown_concept", []


def run(root, task_path, mode, env):
    command = [sys.executable, "-I", "-S", "-B", "-X", "utf8", "tools/core_53/probe.py",
               str(task_path), "--mode", mode]
    proc = subprocess.run(command, cwd=root, env=env, capture_output=True, check=True)
    if proc.stderr:
        raise ValueError(proc.stderr.decode())
    return dict(exit=proc.returncode, stderr=proc.stderr.decode(),
                stdout_sha256=hashlib.sha256(proc.stdout).hexdigest(), output=json.loads(proc.stdout))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    parser.add_argument("--before", required=True, type=Path, help="Clean checkout of reviewed checkpoint")
    args = parser.parse_args()
    stand = args.stand.resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in stand.parents:
        parser.error("D: stand required")
    before = args.before.resolve()
    revision = subprocess.check_output(["git","-C",before,"rev-parse","HEAD"]).decode().strip()
    if revision != ORIGINAL or subprocess.check_output(["git","-C",before,"status","--porcelain"]):
        parser.error("before checkout must be clean and pinned")
    tmp = stand / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), PIP_CACHE_DIR=str(tmp/"pip"))
    env.pop("GIT_DIR", None)
    records = {}
    for label, task, reason, state, ids in cases():
        task_path = tmp / (label + ".json")
        task_path.write_bytes((json.dumps(task, ensure_ascii=False, indent=2)+"\n").encode())
        baseline = run(before, task_path, "baseline", env)
        current = run(ROOT, task_path, "independent", env)
        certificate = baseline["output"]["certificate"]
        result = current["output"]
        reading = result["reading"]
        assert certificate.get("reason") == reason and reading["state"] == state, label
        assert [a["event"] for a in reading.get("alternatives", [])] == ids, label
        if state == "unique":
            assert result["proof"]["state"] == "proved" and result["proof"]["certificate"] == certificate
        else:
            assert reading["candidates"] == [] and result["proof"] == {"state":"not_attempted"}, label
            mention = reading.get("area") or reading["term"]
            expected = "приёмнике команд" if label == "conflicting_domains" else TERM
            if label == "integer_wildcard":
                expected = "цифры"
            start, end = mention["span"]
            assert mention["quote"] == task["question"][start:end] == expected, label
        if state == "unsupported":
            assert reading["reason"] == reason and reading["lesson"]["event"] == "arithmetic-definition"
        if label == "conflicting_domains":
            assert [v["domain"] for v in reading["alternatives"]] == ["hotword","other"]
        record = dict(task=task, baseline=baseline, corrected=current)
        if label == "review":
            record["original"] = run(before, task_path, "independent", env)
            assert record["original"]["output"]["reading"]["state"] == "unknown_concept"
        records[label] = record
    raw = json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",",":")).encode()
    (stand/"scope.json.gz").write_bytes(gzip.compress(raw, mtime=0))
    print(len(records), "CLI scope cases verified", hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
