"""Research CLI. A frozen semantic decision precedes any call into the proof engine."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))


def encode(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()


def semantic(question, events, reply):
    allowed = ("SystemRoot","WINDIR","TEMP","TMP","TMPDIR")
    env = {k:os.environ[k] for k in allowed if k in os.environ}
    raw = subprocess.check_output([sys.executable,"-I","-S","-B","-X","utf8",
        str(HERE/"semantic_process.py")],input=encode(dict(question=question,events=events,reply=reply)),
        cwd=HERE,env=env)
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def frozen(task):
    # Load the frozen module by file so the two CLIs can coexist under any importer.
    import importlib.util
    path = HERE.parent/"core_52/probe.py"
    spec = importlib.util.spec_from_file_location("frozen_core52_probe",path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return json.loads(encode(mod.execute(task)))


def transfer(task, candidate, canonical=None, *, readback_only=False):
    from obligation import language, limits, projection, render
    ob = candidate["obligation"]
    trace = dict(canonical=None, readback=None, certificate=None)
    try:
        unsupported = limits(ob)
        if unsupported:
            return dict(**trace,state="inexpressible",fields=unsupported)
        phrase = canonical if canonical is not None else render(ob,candidate["wording"])
        trace["canonical"] = phrase
        # Meaning and expressibility are checked even when proof resources are disabled.
        actual = language.read(task["events"],phrase,True)
        trace["readback"] = actual
        recovered = projection(actual)
        trace["recovered"] = recovered
        if recovered != ob:
            return dict(**trace,state="transfer_loss",different_fields=sorted(
                k for k in set(ob)|set(recovered) if ob.get(k)!=recovered.get(k)))
    except (language.Undetermined,KeyError,ValueError,TypeError,IndexError) as exc:
        return dict(**trace,state="inexpressible",reason=str(exc))
    if readback_only:
        return dict(**trace,state="expressible")
    try:
        cert = frozen(dict(task,question=phrase))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        return dict(**trace,state="technical_error",reason=type(exc).__name__,detail=str(exc))
    trace["certificate"] = cert
    return dict(**trace,state="proved" if cert["state"]=="answered" else "unproved",
                reason=cert.get("reason"))


def execute(task, mode="independent", reply=None, reference=None, inspect_alternatives=False,
            readback_only=False):
    if readback_only and mode != "diagnostic":
        raise ValueError("readback-only requires diagnostic mode")
    if reference is not None and mode != "diagnostic":
        raise ValueError("reference belongs only to diagnostic mode")
    if mode == "baseline":
        return dict(mode=mode,question=task["question"],certificate=frozen(task))
    if mode == "diagnostic":
        if reference is None:
            raise ValueError("diagnostic requires a separate reference obligation")
        return dict(mode=mode,question=task["question"],reference=reference,
                    proof=transfer(task,reference,readback_only=readback_only))
    if mode != "independent":
        raise ValueError("unknown mode")
    reading, digest = semantic(task["question"],task["events"],reply)
    result = dict(mode=mode,reading=reading,reading_sha256=digest,proof=dict(state="not_attempted"))
    if reading["state"] == "unique":
        only, = reading["candidates"]
        canonical = task["question"] if reading.get("route")=="frozen_language" else None
        result["proof"] = transfer(task,only,canonical)
    elif inspect_alternatives and reading["state"]=="ambiguous":
        result["conditional_probes"] = [transfer(task,c) for c in reading["candidates"]]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task",type=Path)
    parser.add_argument("--mode",choices=("baseline","independent","diagnostic"),default="independent")
    parser.add_argument("--reference",type=Path)
    parser.add_argument("--reply")
    parser.add_argument("--inspect-alternatives",action="store_true")
    parser.add_argument("--readback-only",action="store_true")
    args = parser.parse_args()
    task = json.loads(args.task.read_bytes())
    ref = json.loads(args.reference.read_bytes()) if args.reference else None
    output = execute(task,args.mode,args.reply,ref,args.inspect_alternatives,args.readback_only)
    sys.stdout.buffer.write(encode(output)+b"\n")
