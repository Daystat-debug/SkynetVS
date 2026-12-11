"""Neutral Core 0.55 recorder. Each CLI/teacher invocation is a fresh interpreter."""
import argparse
import base64
import collections
import gzip
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from inputs import encode, load_json, sha, validate, verify_objects
from wire import require

BASE = "7a79dcb3812b2eaec56cb0f6c001e8049cd5057f"
FLAGS = [sys.executable,"-I","-S","-B","-X","utf8"]
PROBE = HERE.parent/"core_55/probe.py"
POLICIES = ("target","fixed","first","schedule")


def save(path, obj):
    path.write_bytes(encode(obj)+b"\n")


def stream(raw):
    try:
        return raw.decode("utf8")
    except UnicodeDecodeError:
        return {"base64":base64.b64encode(raw).decode("ascii")}


class Recorder:
    def __init__(self, root, bank, db, env, archive):
        root.mkdir()
        (root/"tmp").mkdir()
        self.root, self.bank, self.archive = root, bank, archive
        self.env = dict(env,GIT_DIR=str(db))
        self.env.update({k:str(root/"tmp") for k in ("TEMP","TMP","TMPDIR","LOCALAPPDATA")})
        self.index = []
        self.episodes = []

    def invoke(self, profile, label, op, data):
        number = len(self.index)+1
        trace = self.root/f"worker-{number}"
        teacher = op=="teacher"
        if teacher:
            argv = FLAGS+[str(HERE/"teacher.py"),str(self.bank)]
            env = {k:self.env[k] for k in ("SystemRoot","WINDIR") if k in self.env}
            cwd = HERE
        else:
            argv = FLAGS+[str(PROBE),str(self.root/(profile+".sqlite")),op,"--trace",str(trace)]
            env, cwd = self.env, self.root
        raw = encode(data)
        proc = subprocess.run(argv,input=raw,cwd=cwd,env=env,capture_output=True)
        record = dict(n=number,profile=profile,label=label,op=op,argv=argv,cwd=str(cwd),env=env,
                      exit=proc.returncode,stdin=stream(raw),stdout=stream(proc.stdout),stderr=stream(proc.stderr))
        signature = dict(n=number,profile=profile,label=label,op=op,exit=proc.returncode,
                         stdin=sha(raw),stdout=sha(proc.stdout),stderr=sha(proc.stderr))
        if trace.is_dir():
            worker = {p.name:p.read_bytes() for p in trace.iterdir()}
            record["worker"] = {k:stream(v) for k,v in worker.items()}
            signature["worker"] = {k:sha(worker[k]) for k in ("stdin","stdout","stderr")}
        def normalized(meta):
            return json.loads(encode(meta).decode().replace(json.dumps(str(self.root))[1:-1],"$REPEAT"))
        signature["process"] = normalized(dict(argv=argv,cwd=str(cwd),env=env))
        if "worker" in record:
            signature["worker_process"] = normalized(json.loads(worker["process.json"]))
        self.archive.write(encode(record)+b"\n")
        self.index.append(signature)
        require(proc.returncode==0 and not proc.stderr, f"process failure at {number}: {op}")
        row = json.loads(proc.stdout)
        require("error" not in row, f"Core rejected call {number}: {row.get('error')}")
        if op in ("prove","compare-prove"):
            require(row["proof"]["state"]!="technical_error",f"proof infrastructure failure at {number}")
            reading_input = json.loads(worker["stdin"])
            require(row["reading_sha256"]==sha(encode(row["reading"])) and
                    row["receipt"]==sha(encode(dict(input=reading_input,reading=row["reading"]))),
                    "language receipt mismatch")
        return row

    def prove(self, profile, label, task, journal=None, mode="C", reply=None):
        data = dict(task=task,mode=mode,reply=reply)
        if journal is not None:
            data["journal"] = journal
        return self.invoke(profile,label,"compare-prove" if journal is not None else "prove",data)

    def dialogue(self, profile, label, task, policy):
        row = self.invoke(profile,label,"start",dict(question=task["question"],events=task["events"],policy=policy))
        first = len(self.index)
        before = row["journal"]
        history = []
        while req := row["state"]["request"]:
            require(row["state"]["cost"]==len(history)+1<=6 and before==row["journal"],"premature activation or cost")
            if req["kind"]=="confirm":
                self.prove(profile,label+"/before-confirm",task)
            answer = self.invoke(profile,label,"teacher",dict(request=req,history=history))
            history.append(dict(request=req,answer=answer))
            row = self.invoke(profile,label,"reply",answer)
        cost = row["state"]["cost"]
        require(cost==len(history),"delivered request count")
        journal = row["journal"]
        version = None
        if row["state"]["status"]=="confirmed":
            offer = history[-1]["request"]["proposal"]
            require(history[-1]["answer"]==dict(action="confirm",ticket=history[-1]["request"]["ticket"],
                    token=offer["token"],fingerprint=offer["confirm"]["fingerprint"]) and
                    journal==before+[offer["event"],offer["confirm"]],"confirmation mismatch")
            version = offer["confirm"]["id"]
        else:
            require(before==journal,"unconfirmed change")
        clarification = next((t["answer"]["value"] for t in history if t["answer"]["action"]=="clarify"),None)
        final = self.prove(profile,label+"/original-after",task,reply=clarification)
        self.episodes.append(dict(profile=profile,label=label,start=first,last=len(self.index),units=cost,
            turns=dict(collections.Counter(t["request"]["kind"] for t in history)),version=version,
            status=row["state"]["status"],journal_sha256=sha(encode(journal)),receipt=final["receipt"]))
        return journal,version

    def fork(self, profile, name):
        target = profile+"-"+name
        # All host subprocesses have exited. SQLite backup includes committed receipts and ledger.
        with sqlite3.connect(self.root/(profile+".sqlite")) as src, sqlite3.connect(self.root/(target+".sqlite")) as dst:
            src.backup(dst)
        return target

    def series(self, index, suite, policy):
        profile = f"s{index}-{policy}"
        versions = []
        transfers = [(f"{kind}-{i}",t) for kind in ("usage","concept","composition")
                     for i,t in enumerate(suite["transfers"][kind],1)]
        for i,task in enumerate(suite["lessons"],1):
            label = f"lesson-{i}"
            self.prove(profile,label+"/original-before",task)
            journal,version = self.dialogue(profile,label,task,policy)
            if version:
                versions.append((label,task,version))
            self.comparisons(profile,label,task,journal,suite["provided"])
        for label,task in transfers:
            self.prove(profile,label+"/own",task)
            self.comparisons(profile,label,task,journal,suite["provided"])
            for lesson,_,version in versions:
                self.prove(profile,label+"/disable-"+lesson,task,journal+[dict(step="revoke",id=version)])
        for group in ("familiar","special"):
            for i,task in enumerate(suite[group],1):
                label = f"{group}-{i}"
                fork = self.fork(profile,label)
                self.prove(fork,label+"/empty",task,[])
                self.prove(fork,label+"/before",task)
                self.dialogue(fork,label,task,policy)
        for lesson,original,version in versions:
            fork = self.fork(profile,"manage-"+lesson)
            self.invoke(fork,lesson+"/live-revoke","revoke",dict(id=version))
            for label,task in transfers:
                self.prove(fork,label+"/revoked",task)
            self.dialogue(fork,lesson+"/restore",original,policy)
            for label,task in transfers:
                self.prove(fork,label+"/restored",task)

    def comparisons(self, profile, label, task, journal, provided):
        for name,mode,ledger in [("empty","C",[]),("same-B","B",journal),("same-C","C",journal),
                                 ("same-C0","C0",journal),("provided","C",provided)]:
            self.prove(profile,label+"/"+name,task,ledger,mode)


def run(args):
    root = args.output.resolve()
    require(Path("D:/SkynetVS-Lab").resolve() in root.parents, "output requires D: lab")
    root.mkdir(exist_ok=False)
    env = {k:os.environ[k] for k in ("PATH","SystemRoot","WINDIR","COMSPEC","PATHEXT") if k in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0",GIT_NO_REPLACE_OBJECTS="1")
    files = {}
    for key,path in (("plan",args.plan),("bank",args.bank)):
        frozen = root/(key+".json")
        shutil.copyfile(path,frozen)
        files[key] = sha(frozen.read_bytes())
    plan,bank = [load_json(root/(key+".json")) for key in ("plan","bank")]
    snapshots = validate(plan,bank,args.public_smoke)
    db = args.objects.resolve()
    sources = verify_objects(snapshots,db,env)
    repo = HERE.parents[1]
    frozen_paths = list(load_json(repo/"docs/maintenance/core_55/sha256.json")["files"])
    subprocess.run(["git","diff","--quiet",BASE,"--",*frozen_paths,"docs/maintenance/core_55/sha256.json"],
                   cwd=repo,check=True)
    save(root/"inputs.json",dict(files=files,sources=sources,base=BASE,public_smoke=args.public_smoke,
         executor={name:sha((HERE/name).read_bytes()) for name in
                   ("runner.py","inputs.py","teacher.py","experiment.py","guards.py")},python=sys.version,objects=str(db)))
    first = None
    repeats = []
    for n in (1,2):
        folder = root/f"run-{n}"
        path = root/f"run-{n}.jsonl.gz"
        with gzip.open(path,"wb") as archive:
            recorder = Recorder(folder,root/"bank.json",db,env,archive)
            for i,suite in enumerate(plan["series"],1):
                for policy in POLICIES:
                    recorder.series(i,suite,policy)
        require(all(sha((root/(k+".json")).read_bytes())==v for k,v in files.items()),"input changed")
        for name,value in load_json(root/"inputs.json")["executor"].items():
            require(sha((HERE/name).read_bytes())==value,"executor changed during measurement")
        save(root/f"episodes-{n}.json",recorder.episodes)
        save(root/f"index-{n}.json",recorder.index)
        if first is None:
            first = (recorder.index,recorder.episodes)
        else:
            require(first==(recorder.index,recorder.episodes),"repeat mismatch; inspect both indexes")
        repeats.append(dict(archive=path.name,sha256=sha(path.read_bytes()),
                            index_sha256=sha((root/f"index-{n}.json").read_bytes()),
                            episodes_sha256=sha((root/f"episodes-{n}.json").read_bytes())))
        print("repeat",n,len(recorder.index),flush=True)
    save(root/"comparison.json",dict(pairs=len(first[0]),operations=dict(collections.Counter(
         row["op"] for row in first[0])),public_smoke=args.public_smoke,repeats=repeats))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan","bank","objects","output"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--public-smoke",action="store_true",help="allow reduced public dimensions")
    run(parser.parse_args())
