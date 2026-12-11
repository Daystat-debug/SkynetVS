"""Validate only the executor's delivery envelope, independently of any semantic verdict."""
import hashlib
import json
from pathlib import PurePosixPath
import re
import subprocess

from teacher import validate as validate_bank
from acquisition import replay
from wire import fields, journal_shape, require, subject_events, text


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load_json(path):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj)==len(pairs), "duplicate JSON field")
        return obj
    return json.loads(path.read_bytes(),object_pairs_hook=unique)


def validate(plan, bank, public=False):
    fields(plan,"format","series")
    require(plan["format"]=="core55-experiment-v1","unknown experiment format")
    validate_bank(bank)
    require(isinstance(plan["series"],list),"series list required")
    theories = []
    familiar = special = 0
    snapshots = {}
    exposed = {d["question"] for row in bank["lessons"] for k in ("positive","negative") for d in row[k]}
    for series in plan["series"]:
        fields(series,"theory","lessons","transfers","familiar","special","provided")
        theories.append(series["theory"])
        require(series["theory"] in ("text","integer"),"unknown theory")
        transfers = series["transfers"]
        fields(transfers,"usage","concept","composition")
        for group in [series[k] for k in ("lessons","familiar","special","provided")]+list(transfers.values()):
            require(isinstance(group,list),"task list required")
        if not public:
            require(len(series["lessons"])==2 and [len(transfers[k]) for k in
                    ("usage","concept","composition")]==[2,2,4],"contract series size")
        require(series["lessons"] and any(transfers.values()), "series needs lessons and transfers")
        journal_shape(series["provided"])
        require(all(e["step"] in ("propose","confirm") for e in series["provided"]), "invalid provided lesson")
        active = replay(series["provided"])
        require(len(active)==len(series["lessons"]) and all(v["rule"] is not None for v in active.values()),
                "one executable provided lesson per original")
        demos = exposed | {d["question"] for e in series["provided"] if e["step"]=="propose"
                           for d in [*e["examples"],e["counterexample"]]}
        for task in [*series["lessons"],*series["familiar"],*series["special"],
                     *(t for group in transfers.values() for t in group)]:
            flag = "knowledge" if "knowledge" in task else "arithmetic"
            fields(task,"question","events","commit","manifest",flag,*(["type_policy"] if "type_policy" in task else []))
            require(type(task[flag]) is bool and task.get("type_policy","conditional") in ("conditional","proved"),
                    "invalid proof configuration")
            text(task["question"],4096)
            subject_events(task["events"])
            require(re.fullmatch("[0-9a-f]{40}",task["commit"]) and isinstance(task["manifest"],dict)
                    and task["manifest"], "invalid snapshot")
            for path, oid in task["manifest"].items():
                require(re.fullmatch(r"[a-zA-Z0-9_./-]+\.py",path) and not path.startswith(("/","-"))
                        and ".." not in PurePosixPath(path).parts and re.fullmatch("[0-9a-f]{40}",oid),"invalid module")
                key = (task["commit"],path)
                require(snapshots.setdefault(key,oid)==oid,"inconsistent blob")
        originals = {t["question"] for t in series["lessons"]}
        require(not originals & demos, "training demonstration repeats original")
        for group in transfers.values():
            require(all(t["question"] not in originals|demos for t in group),"transfer repeats exposed question")
        familiar += len(series["familiar"])
        special += len(series["special"])
    require(theories and (public or (sorted(theories)==["integer","integer","text","text"]
            and familiar==24 and special==16)), "contract experiment size")
    return snapshots


def verify_objects(snapshots, db, env):
    sources = []
    def git(*args):
        return subprocess.check_output(["git","--no-replace-objects","--git-dir",str(db),*args],env=env)
    require(git("rev-parse","--is-bare-repository").strip()==b"true","bare database required")
    for (commit,path),oid in sorted(snapshots.items()):
        require(git("ls-tree","-z",commit,"--",path)==f"100644 blob {oid}\t{path}\0".encode(),
                "snapshot tree mismatch")
        raw = git("cat-file","blob",oid)
        require(hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()==oid,"snapshot bytes mismatch")
        sources.append(dict(commit=commit,path=path,oid=oid,sha256=sha(raw)))
    return sources
