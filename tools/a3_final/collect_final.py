"""The collector accepts observations only. Two clean children, one sealed directory."""
import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from study import HERE, ROOT, OUT, train, small, old, material, require
from guards import attacks, bridge, verify_bridge
from benchmarks import dev, playback

LAB = Path("D:/SkynetVS-Lab")
PACKAGE = "8659daefff1c6e74e1969688bc50adc8920cbcccbb016a4e81dd3cb64e3d4d93"
BASE = "506b841645d33660d3fd19faa81dcd551b0d5efa"
FILES = ["inputs.json","weights.json.gz","study.json.gz","run-1.json.gz","run-2.json.gz",
         "time-1.json.gz","time-2.json.gz"]


def sources():
    files = [*HERE.glob("*.py"),*HERE.glob("*.tsv"),*(ROOT/"skynet_nlu").glob("*.py"),
             *(ROOT/"skynet_v2").rglob("*.py"),OUT/"protocol.md",OUT/"freeze.md",
             ROOT/"data/intents.json",*(HERE.parent/"architecture_a3r").glob("*.py"),
             *(HERE.parent/"architecture_a3r").glob("*.tsv"),
             *(ROOT/"modules"/f for f in ("action_contract.py","action_authority.py","action_broker.py"))]
    files.append(OUT/"revision.md")
    first = {p.relative_to(ROOT).as_posix():old.sha(p.read_bytes()) for p in (OUT/"first").glob("*")}
    return {**old.sources(),**first,**{p.relative_to(ROOT).as_posix():old.sha(
        p.read_bytes().replace(b"\r\n",b"\n")) for p in files}}


def valid(items):
    old.validate_input(items)
    require(not any(t["id"].startswith("open/") for t in items),"reserved IDs")


def load(path):
    b = path.read_bytes()
    return json.loads(gzip.decompress(b) if path.suffix==".gz" else b)


def development():
    w,log = train()
    require(log["size"]==28 and log["passes"]==4 and w["threshold"]==.8,"development choice")
    tests = dict(training=log,small=small(w),attacks=attacks(w))
    # Regression only. Preserve the earlier primary stream and its own historical comparator.
    from benchmarks import score
    first = OUT/"first"
    raw = load(first/"run-1.json.gz")["desktop"]
    inputs,key = load(first/"inputs.json"),load(first/"key.json")
    data,_ = playback(raw,inputs,w)
    regression = score(inputs,key,data["rows"],raw,data["simple"])
    a = regression["stats"]["rules"]
    require(a["mandatory"] and a["direct_ok"]==210 and a["clarify_ok"]==24
            and not a["extra_question"],"first extension regression")
    return w,dict(**tests,earlier=dict(rows=data["rows"],result=regression))


def child(stand,archive,i):
    work = stand/("work-"+i)
    out = stand/"evidence"
    w,study = development()
    if i=="1":
        old.save(out/"weights.json.gz",w)
        old.save(out/"study.json.gz",study)
    else:
        for name,value in (("weights",w),("study",study)):
            require(old.encode(load(out/(name+".json.gz")))==old.encode(value),"training repeat")
    fixture = bridge(work/"timer")
    verify_bridge(json.loads(old.encode(fixture)))
    items = load(out/"inputs.json")
    valid(items)
    folder = work/"historical"
    folder.mkdir()
    raw = old.launch(folder,archive,dev()+material()[0]+items)
    historic_time = raw.pop("timing")
    data,times = playback(raw,items,w)
    require(data["dev_exact"]=={"rules":15,"classifier":10} and data["simple"]=="rules","selection")
    old.save(out/("run-"+i+".json.gz"),dict(**data,desktop=raw,bridge=fixture))
    old.save(out/("time-"+i+".json.gz"),dict(ns=times,desktop=historic_time))


def collect(stand,archive,inputs,digest):
    require(not stand.exists() and stand.parent==LAB.resolve(strict=True)
            and shutil.disk_usage(LAB).free>=2**30,"fresh D stand, 1 GiB")
    require(old.sha(archive.read_bytes())==PACKAGE,"archive")
    raw = inputs.read_bytes()
    require(old.sha(raw)==digest,"input hash")
    valid(json.loads(raw))
    src = sources()
    out = stand/"evidence"
    out.mkdir(parents=True)
    (out/"inputs.json").write_bytes(raw)
    for i in ("1","2"):
        work = stand/("work-"+i)
        work.mkdir()
        env = os.environ.copy()
        for names,part in (("USERPROFILE APPDATA HOME LOCALAPPDATA","local"),("TEMP TMP TMPDIR","tmp"),
                           ("XDG_CACHE_HOME PIP_CACHE_DIR PYINSTALLER_CONFIG_DIR","cache")):
            (work/part).mkdir()
            env.update({k:str(work/part) for k in names.split()})
        env.update(SKYNETVS_DESKTOP_PROFILE=str(work/"profile"),PYTHON_DOTENV_DISABLED="1")
        args = [sys.executable,"-I","-S","-B","-X","utf8",__file__,"--child",i,str(stand),str(archive)]
        subprocess.run(args,env=env,check=True,timeout=1800)
        require(not (work/"profile").exists(),"profile")
    hashes = {f:old.sha((out/f).read_bytes()) for f in FILES}
    require(hashes["inputs.json"]==digest and sources()==src,"changed")
    require(hashes["run-1.json.gz"]==hashes["run-2.json.gz"],"nonrepeatable")
    old.save(out/"seal.json",dict(files=hashes,base=BASE,sources=src,desktop=PACKAGE,
                                   python=sys.version.split()[0],selection="rules"))
    print(old.sha((out/"seal.json").read_bytes()))


if __name__=="__main__":
    require(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sys.version_info[:2]==(3,12),"isolated 3.12")
    cli = argparse.ArgumentParser()
    cli.add_argument("stand",type=Path)
    cli.add_argument("archive",type=Path)
    cli.add_argument("--inputs",type=Path)
    cli.add_argument("--sha256")
    cli.add_argument("--child",choices=["1","2"],help=argparse.SUPPRESS)
    a = cli.parse_args()
    stand,archive = a.stand.resolve(),a.archive.resolve(strict=True)
    if a.child:
        require(stand.parent==LAB.resolve(strict=True) and old.sha(archive.read_bytes())==PACKAGE,"child")
        child(stand,archive,a.child)
    else:
        require(a.inputs and a.sha256,"inputs and SHA-256")
        collect(stand,archive,a.inputs,a.sha256)
