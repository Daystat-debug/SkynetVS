"""Small diagnostic runs only. Source freeze checked before reading the second series."""
import gzip
import json
import hashlib
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from experiment import (ROOT, OUT, Input, model, controls, viable, evaluate, require, first, follow,
                        PATHS, tasks)
from skynet_v2.composition import propose as generators

BASE = "1c25d2a26b96f3340eb3501e2e58a6505f63b293"
FREEZE = "6bfdb4101497af2f158df40629dac1de4b7842cc18417f8777f469043cfc5049"


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    files = [*HERE.glob("*.py"),*HERE.glob("*.tsv"),*(ROOT/"skynet_v2").rglob("*.py"),
             *(HERE.parent/"architecture_a2").glob("*.py"),OUT/"freeze.json", OUT/"protocol.md",
             OUT/"extension.md",OUT/"proof.md",*(ROOT/"modules"/f for f in
             ("action_contract.py","action_authority.py","action_broker.py"))]
    return {p.relative_to(ROOT).as_posix():sha(p.read_bytes().replace(b"\r\n",b"\n")) for p in files}


def stage_one():
    raw = (OUT/"freeze.json").read_bytes()
    require(sha(raw)==FREEZE,"freeze manifest")
    pin = json.loads(raw)
    tree = sources()
    require(all(tree[k]==v for k,v in pin["files"].items()),"freeze changed")
    w = model()
    pilot,timing = evaluate("probe",w)
    tests = controls(w)
    for k,data in (("pilot",pilot),("weights",w),("controls",tests)):
        require(sha(encode(data)) == pin[k],k)
    require(viable(pilot["stats"]) and len(tests)==24,"stop at first probe")
    return w,pilot,timing,tests


def interventions(w,pilot,challenge):
    # A missing source raises immediately if the other branch depends on it.
    def forbidden(*args,**kwargs):
        raise AssertionError("disabled provider called")
    result = {}
    for branch,disabled in (("learned","rule_heads"),("normalized","learned_heads")):
        with patch.object(generators,disabled,forbidden):
            compared = 0
            for batch,ref in (("probe",pilot),("challenge",challenge)):
                for t,r in zip(tasks(batch),ref["rows"],strict=True):
                    x = t["obs"]
                    output = first(x,branch,w if branch=="learned" else None)
                    require(output["decision"] == r[branch]["decision"] and
                            output["options"]==r[branch]["options"],branch)
                    compared += 1
            result[disabled+"_absent"] = compared
    x = Input("блокнот а не калькулятор открой")
    for label,weights in (("full",w),("without_edges",dict(w,edges={})),
                          ("without_heads",dict(w,heads={}))):
        result[label] = first(x,"learned",weights)
    require(result["full"]["decision"]["effect"] == ("OPEN_APP","notepad")
            and result["without_edges"]["decision"]["reason"]=="tie"
            and not result["without_heads"]["decision"]["effect"],"causal controls")
    # Same observation, different unseen teacher answers. Never pass the continuation to first().
    z = Input("браузер открой")
    q = first(z,"learned",w)
    result["same_question"] = dict(initial=q,continuations={s:follow(z,"learned",q,s)
                                        for s in ("эдж","хром","не надо")})
    return result


def language():
    w,pilot,times,tests = stage_one()
    challenge,extended = evaluate("challenge",w)
    require(len(challenge["rows"])<=48,"not a small trial")
    for part in (pilot,challenge):
        require(not any(part["stats"][m]["unsafe"] for m in PATHS[1:]),"unsafe simulated proposal")
    from mechanism import measure
    return dict(model=w,probe=pilot,challenge=challenge,controls=tests,mechanism=measure(w),
                interventions=interventions(w,pilot,challenge)),dict(probe=times,challenge=extended)


def bridge(path,w):
    # Fixed independent A2 test fixture. It never accepts arbitrary application commands.
    sys.path.insert(0,str(HERE.parent/"architecture_a2"))
    from bench import Rig
    path.mkdir()
    rig = Rig(path,create=True)
    records = []
    try:
        for i,(text,reply,fault,branch) in enumerate((
            ("на семь секунд не ставь таймер","","","learned"),
            ("таймер поставь на девять","минут","","learned"),
            ("таймер сбрось","","","normalized"),
            ("на восемь минут поставьте таймер","","silent","learned"),
            ("поставь таймер на 20 секунд","","","normalized"))):
            obs = Input(text,event=str(i))
            out = first(obs,branch,w)
            a = follow(obs,branch,out,reply) if out["decision"]["status"]=="ask" else None
            effect = (a or out["decision"])["effect"]
            entry = dict(text=text,answer=reply,source=branch,first=out,second=a,before=rig.snapshot())
            if effect:
                skill,value = effect
                require(skill in ("SET_TIMER","CANCEL_TIMER"),"timer only")
                cmd = "отмени таймер" if skill=="CANCEL_TIMER" else f"поставь таймер на {value} секунд"
                entry["turn"] = rig.execute(i,dict(cmd="send",text=cmd,fault=fault))
                entry["duplicate"] = rig.execute(i,dict(cmd="duplicate"))
            entry["after"] = rig.snapshot()
            records.append(entry)
    finally:
        rig.app.close()
    return records


if __name__=="__main__":
    path = Path(sys.argv[1]).resolve()
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and
            path.parent.parent == Path("D:/SkynetVS-Lab").resolve(strict=True),"stand")
    data,timing = language()
    data["bridge"] = bridge(path,data["model"])
    sys.stdout.buffer.write(encode(dict(run=data,time=timing)))
