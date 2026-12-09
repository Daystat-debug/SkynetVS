"""Compare ordinary results, local proof witnesses and the actual host packets."""
import copy
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chains
import open_checks as old
import census_checks as census
from probe import execute
from meaning import Undetermined

ROOT = old.ROOT
OUT = ROOT / "docs/maintenance/core_52"


def equal(a, b, label):
    if not chains.base.identical(a, b):
        raise ValueError(f"{label}: {str(a)[:300]} != {str(b)[:300]}")


def pins(obj):
    if isinstance(obj, dict):
        if set(obj) == {"ref", "syntax", "columns"}:
            yield json.dumps(obj, sort_keys=True)
        for v in obj.values():
            yield from pins(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from pins(v)


def compare(prior, new):
    equal(new["state"], prior["state"], "state")
    equal(new.get("reason"), prior.get("reason"), "reason")
    if "application" in prior:
        a, b = prior["application"], new["application"]
        equal(a["selected"], b["selected"], "address")
        equal(len(a["candidates"]), len(b["candidates"]), "census length")
        for prev, now in zip(a["candidates"], b["candidates"]):
            for key in ("subject","state","reason","differences"):
                equal(prev.get(key, [] if key=="differences" else None),
                      now.get(key, [] if key=="differences" else None), key)
            if prev["state"] == "proved":
                missing = set(pins(prev)) - set(pins(list(now["nodes"].values())))
                if missing:
                    raise ValueError("missing baseline witnesses: " + str(missing)[:500])
        equal(new["proof"], prior["proof"], "executor packet and refs")
    if "meaning" in prior:
        equal({k:new["meaning"][k] for k in prior["meaning"]}, prior["meaning"], "confirmed sense")
    if "public" in prior:
        equal({k:new["public"][k] for k in prior["public"]}, prior["public"], "public facts and refs")


def damage(src, events, question, record, domain):
    tests = []
    for kind in ("origin", "remove_consumer", "foreign_witness", "operand_syntax", "application_reference",
                 "executor_reference", "remove_public_consumer_ref", "foreign_public_consumer_ref"):
        obj = copy.deepcopy(record)
        row, = [r for r in obj["application"]["candidates"] if r["state"] == "proved"]
        if kind == "origin":
            row["origin"] = row["consumer"]
        elif kind == "remove_consumer":
            row["edges"] = [e for e in row["edges"] if not e[1].startswith(row["role"]+"[")]
        elif kind == "foreign_witness":
            witness = next(r["nodes"][r["consumer"]] for r in obj["application"]["candidates"] if r is not row)
            row["nodes"][row["origin"]] = copy.deepcopy(witness)
        elif kind == "operand_syntax":
            operand = next(e[0] for e in row["edges"] if e[1].startswith(row["role"]+"["))
            row["nodes"][operand]["syntax"] = "other_operand"
        elif kind == "application_reference":
            row["nodes"][row["origin"]]["ref"]["excerpt_sha256"] = "0"*64
        elif kind == "executor_reference":
            obj["proof"]["claims"][0]["refs"][0]["excerpt_sha256"] = "0"*64
        else:
            refs = obj["public"]["application_fact"]["refs"]
            index = refs.index(row["nodes"][row["consumer"]]["ref"])
            if kind == "remove_public_consumer_ref":
                refs.pop(index)
            else:
                other = next(r for r in obj["application"]["candidates"] if r is not row)
                foreign = other["nodes"][other["consumer"]]["ref"]
                assert foreign not in refs
                refs[index] = foreign
        try:
            chains.admit(src, events, question, True, obj)
        except Undetermined as exc:
            expected = {"origin":"unbound_origin", "remove_consumer":"unbound_consumer",
                        "executor_reference":"closure_refusal", "remove_public_consumer_ref":"public_view_mismatch",
                        "foreign_public_consumer_ref":"public_view_mismatch"}.get(kind, "application_certificate_mismatch")
            equal(str(exc), expected, kind)
            tests.append(dict(theory=domain, mutation=kind, rejection=str(exc)))
        else:
            raise ValueError("admitted " + kind)
    return tests


def compare_baseline_files(stand):
    package = old.ARCHIVE / "independent"
    inventory = json.loads((package / "sha256.json").read_bytes())
    for name, digest in inventory.items():
        equal(hashlib.sha256((package/name).read_bytes()).hexdigest(), digest, name)
        if name.startswith("results/") and name != "results/processes.json":
            equal(hashlib.sha256((stand/"baseline"/name).read_bytes()).hexdigest(), digest, name)
    return package


def arithmetic(stand):
    package = compare_baseline_files(stand)
    output, changes = {}, []
    # Instrument the fixture harness, never the old implementation. The oracle receives
    # the original record; the new engine gets only the original public inputs.
    class Compare:
        relations = chains.base.relations
        admit = staticmethod(chains.base.admit)
        @staticmethod
        def apply(src, events, question, arithmetic=True):
            prior = chains.base.apply(src, events, question, arithmetic)
            result = chains.apply(src, events, question, arithmetic)
            compare(prior, result)
            key = "C06" if not output else f"open-{len(output):02}"
            output[key] = result
            if key == "open-01":
                changes.extend(damage(src, events, question, result, "integer"))
            return prior

    with patch.object(old, "app", Compare):
        original = old.run(stand)
    for name, data in original.items():
        equal(data, json.loads((old.ARCHIVE/name).read_bytes()), name)
    original_invoke = census.invoke
    count = 0
    def both(where, task, cli):
        nonlocal count
        prior = original_invoke(where, task, cli)
        with old.local_objects(where/"fixture.git"):
            new = execute(task)
        compare(prior, new)
        count += 1
        output[f"census-{count:02}"] = new
        return prior
    with patch.object(census, "invoke", both):
        census.replay(stand, None)
    equal(count, 14, "census checks")

    rubric = json.loads((package/"Core51-independent-rubric.json").read_bytes())
    repeats, hashes = [], []
    for repeat in (1, 2):
        run, digests = {}, {}
        repo = stand/"baseline/corpus.git"
        cli = [sys.executable,"-I","-S","-B","-X","utf8",str(Path(__file__).with_name("probe.py"))]
        for i in range(1,20):
            ident = f"T{i:02}"
            task_file = stand/"baseline/input/tasks"/(ident+".json")
            raw = subprocess.check_output([*cli, str(task_file)], env=os.environ | {"GIT_DIR":str(repo)})
            digests[ident] = hashlib.sha256(raw).hexdigest()
            new = json.loads(raw)
            prior = json.loads((package/f"results/run-{repeat}"/(ident+".stdout")).read_bytes())
            compare(prior, new)
            rule = rubric["tasks"][ident]
            equal(new["state"],rule["expected_state"],ident)
            if new["state"] == "answered":
                equal(new["application"]["selected"],rule["selected"],ident)
                equal(new["public"]["results"][0]["fact"],rule["fact"],ident)
            else:
                equal(new["reason"],rule["expected_reason"],ident)
            run[ident] = new
        forged = dict(run["T19"], proof=run["T02"]["proof"], public=run["T02"]["public"])
        swapped = stand/"tmp"/f"T20-{repeat}.json"
        swapped.write_bytes(json.dumps(forged).encode())
        raw = subprocess.check_output([*cli,str(stand/"baseline/input/tasks/T19.json"),"--verify-record",str(swapped)],
                                      env=os.environ | {"GIT_DIR":str(repo)})
        run["T20"] = json.loads(raw)
        equal(run["T20"],dict(state="rejected",reason="executor_incomplete"),"T20")
        digests["T20"] = hashlib.sha256(raw).hexdigest()
        repeats.append(run)
        hashes.append(digests)
    equal(*repeats, "two repeats")
    equal(*hashes, "repeated stdout bytes")
    for left,right in rubric["pairs"]:
        assert repeats[0][left]["application"]["selected"] != repeats[0][right]["application"]["selected"]
    return dict(open=output, mutations=changes, control=repeats[0], stdout_sha256=hashes, identical_repeats=len(repeats[0]))


def archive(name, result, stand, verify):
    raw = (json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(",",":"))+"\n").encode()
    if verify:
        equal(hashlib.sha256(gzip.decompress((OUT/name).read_bytes())).hexdigest(), hashlib.sha256(raw).hexdigest(),name)
    else:
        (stand/name).write_bytes(gzip.compress(raw,mtime=0))
    print(name, "verified" if verify else "recorded", hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    stand = args.stand.resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in stand.parents:
        parser.error("dedicated stand required")
    os.environ.update(dict(TEMP=str(stand/"tmp"), TMP=str(stand/"tmp"), TMPDIR=str(stand/"tmp")))
    archive("arithmetic.json.gz", arithmetic(stand), stand, args.verify)
