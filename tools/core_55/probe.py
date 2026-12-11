"""Local research CLI: a transactional teaching profile and a separate proof command."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from wire import fields, require, text, subject_events, journal_shape, teacher_shape


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def subject_input(events):
    """Project historical 0.41 annotation columns out before crossing the worker boundary."""
    require(isinstance(events,list),"invalid_subject_journal")
    projected=[]
    for event in events:
        require(isinstance(event,dict),"invalid_subject_event")
        item={k:v for k,v in event.items() if k not in ("speaker","status","q","term","prediction","request")}
        if "entry" in item:
            require(isinstance(item["entry"],dict),"invalid_subject_entry")
            item["entry"]={k:v for k,v in item["entry"].items() if k not in ("speaker","example")}
        projected.append(item)
    subject_events(projected)
    return projected


def language(message, trace):
    env = {k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP","TMPDIR") if k in os.environ}
    data = encode(message)
    argv = [sys.executable,"-I","-S","-B","-X","utf8",str(HERE/"worker.py")]
    proc = subprocess.run(argv,input=data,env=env,cwd=HERE,capture_output=True)
    if trace is not None:
        trace.mkdir(parents=True,exist_ok=False)
        for name, stream in (("stdin",data),("stdout",proc.stdout),("stderr",proc.stderr)):
            (trace/name).write_bytes(stream)
        (trace/"process.json").write_bytes(encode(dict(argv=argv,env=env,cwd=str(HERE),exit=proc.returncode)))
    proc.check_returncode()
    row = json.loads(proc.stdout)
    require("error" not in row,row.get("error"))
    return row


def transfer(task, reading):
    if reading["state"] != "unique":
        return dict(state="not_attempted")
    # Loaded by the host only, after the immutable language receipt has committed.
    path = HERE.parent/"core_53/probe.py"
    spec = importlib.util.spec_from_file_location("core53_transfer",path)
    frozen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frozen)
    candidate, = reading["candidates"]
    original = task["question"] if reading.get("route") == "frozen_language" else None
    return frozen.transfer(task,candidate,original)


def invoke(db, op, data, trace):
    def worker(message):
        return language(message, trace)
    db.execute("CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY, data BLOB NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS receipts (hash TEXT PRIMARY KEY, data BLOB NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS turns (seq INTEGER PRIMARY KEY, episode INTEGER, data BLOB NOT NULL)")
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT data FROM profile WHERE id=1").fetchone()
    profile = json.loads(row[0]) if row else dict(journal=[],state=None,serial=0)
    state, journal = profile["state"], profile["journal"]
    if op in ("prove","read","compare-read","compare-prove"):
        comparative = op.startswith("compare-")
        prove = op in ("prove","compare-prove")
        base = {"mode","reply"} | ({"task"} if prove else {"question","events"})
        if comparative:
            base.add("journal")
        fields(data,*base)
        if comparative:
            journal = data["journal"]
            journal_shape(journal)
        source = data["task"] if prove else data
        if prove:
            keys = {"question","events","commit","manifest","knowledge" if "knowledge" in source else "arithmetic"}
            fields(source,*(keys | ({"type_policy"} if "type_policy" in source else set())))
        text(source["question"],4096)
        require(data["mode"] in ("C","B","C0"),"invalid_mode")
        if data["reply"] is not None:
            text(data["reply"],128)
        msg = dict(op="read",question=source["question"],events=subject_input(source["events"]),journal=journal,
                   reply=data["reply"],mode=data["mode"])
        reading = worker(msg)
        raw = encode(dict(input=msg,reading=reading))
        receipt = sha(raw)
        db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?)",(receipt,raw))
        db.commit()
        result = dict(reading=reading,reading_sha256=sha(encode(reading)),receipt=receipt)
        if prove:
            result["proof"] = transfer(source,reading)
        return result
    if op == "history":
        fields(data,"episode")
        rows=db.execute("SELECT data FROM turns WHERE episode=? ORDER BY seq",(data["episode"],))
        return [json.loads(row[0]) for row in rows]
    if op == "show":
        fields(data)
        return profile
    if op in ("start","correct"):
        require(not state or state["status"]!="pending","pending_dialogue")
        if op=="start":
            fields(data,"question","events","policy")
            text(data["question"],4096)
            item=dict(data,events=subject_input(data["events"]),correction=None)
        else:
            fields(data,"id","policy")
            previous = next((e for e in journal if e["step"]=="propose" and e["id"]==data["id"]),None)
            require(previous is not None,"unknown_version")
            demo=previous["examples"][0]
            item=dict(question=demo["question"],events=demo["events"],correction=data["id"],policy=data["policy"])
        require(item["policy"] in ("target","fixed","schedule","first"),"unknown_policy")
        profile["serial"] += 1
        updated=worker(dict(item,op="start",journal=journal,episode=profile["serial"]))
    elif op=="reply":
        require(state and state["status"]=="pending","no_pending_request")
        require(isinstance(data,dict) and data.get("ticket")==state["request"]["ticket"],"stale_request")
        try:
            teacher_shape(data)
            answer=data
        except (ValueError,KeyError,TypeError):
            # Charge the delivered turn. The rejected material stays on the host.
            answer=dict(ticket=data["ticket"],action="invalid")
        updated=worker(dict(op=op,journal=journal,state=state,answer=answer))
    elif op=="revoke":
        fields(data,"id")
        text(data["id"],128)
        updated=worker(dict(op=op,journal=journal,id=data["id"]))
        if state and state["status"]=="pending":
            state.update(status="journal_changed",request=None)
    else:
        raise ValueError("unknown_operation")
    profile.update(updated)
    db.execute("INSERT OR REPLACE INTO profile VALUES (1,?)",(encode(profile),))
    audit=dict(operation=op,input=data,state=profile["state"],journal_sha256=sha(encode(profile["journal"])))
    db.execute("INSERT INTO turns(episode,data) VALUES (?,?)",(profile["serial"],encode(audit)))
    db.commit()
    return profile


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",type=Path)
    parser.add_argument("operation",choices=("start","correct","reply","read","prove","compare-read","compare-prove","revoke","show","history"))
    parser.add_argument("--trace",type=Path,help="new directory for the raw language exchange")
    args=parser.parse_args()
    with sqlite3.connect(args.profile) as db:
        try:
            result=invoke(db,args.operation,json.loads(sys.stdin.buffer.read()),args.trace)
        except (ValueError,TypeError,KeyError,IndexError) as err:
            db.rollback()
            result=dict(error=str(err))
    sys.stdout.buffer.write(encode(result)+b"\n")


if __name__=="__main__":
    main()
