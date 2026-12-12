"""Install two real signed lab deliveries in a disposable stand. No desktop devices."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"ops"))
import package
from slots import exclusive,state,local
from vault import freeze,sha
from skynet.profile import check

OLD = "1737935e6396c1728fde6e7c298da502761a38eda73febb649d6f28e4164180b"
NEW = "8af2295814c3a20875292d93b4c9db748835f492b1ec8d03ae761a3a2b475d40"
REV = "d6f8a94360a9b86a13fdcd1e8d1ee6b753d79b1e"
PY = [sys.executable,"-I","-B","-X","utf8"]

# Kill only this disposable installer, with no exception unwinding or cleanup.
FAULT = """
import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import package
lab = Path(sys.argv[2])
phase = sys.argv[3]
replace = os.replace
def cut(src,dst):
    if dst==lab/"active":
        if phase=="before":
            os._exit(81)
        replace(src,dst)
        os._exit(82)
    return replace(src,dst)
os.replace = cut
package.install(lab,lab/"build7",sys.argv[4])
"""


def exercise(stand,lab):
    for name in ("build6","build7"):
        (lab/name).mkdir()
        for filename in ("manifest.json","manifest.sig","test.pub","SkynetVS.zip"):
            shutil.copyfile(local(stand/name/filename),lab/name/filename)
    old,new = lab/"build6",lab/"build7"
    log = []
    def record(event,result):
        log.append(dict(event=event,result=result,pair=list(state(lab))))

    def run(*args,deny=None):
        pair = state(lab)
        p = subprocess.run(PY+[ROOT/"sv.py","--stand",lab,*args],capture_output=True,timeout=140)
        if deny:
            check(p.returncode!=0 and deny.encode() in p.stderr and state(lab)==pair,
                  str(args[0])+" expected "+deny+" "+p.stderr[-300:].decode(errors="replace"))
        else:
            p.check_returncode()

    def fault(phase,expected):
        result = subprocess.run(PY+["-c",FAULT,ROOT/"ops",lab,phase,NEW],timeout=90)
        check(result.returncode==expected,"installer crash boundary")
        record(phase,expected)

    run("restore","build6","--pin",OLD)
    first,previous = state(lab)
    check(first and not previous,"empty lab")
    record("initial",sha(lab/first/"SkynetVS.exe"))
    marker = lab/"active"
    marker.write_text(first,encoding="ascii")
    with exclusive(lab):
        run("restore","build7","--pin",NEW,deny="deployment busy")
        record("concurrent","deployment busy")
    fault("before",81)
    check(state(lab)==(first,None) and marker.read_text("ascii")==first,"legacy pointer changed")
    package.checked_slot(lab,first,package.verify(old,OLD))
    fault("after",82)
    second,previous = state(lab)
    check(previous==first and second!=first,"lost previous")
    package.checked_slot(lab,second,package.verify(new,NEW))
    record("installed",sha(lab/second/"SkynetVS.exe"))
    cmd = ["rollback","build6","--pin",OLD,"--from-slot",second]
    run(*cmd[:-1],first,deny="stale rollback")
    record("stale","stale rollback")
    run("rollback","build6","--pin",NEW,"--from-slot",second,deny="untrusted test key")
    record("wrong_key","untrusted test key")
    extra = lab/first/"__pycache__"
    extra.mkdir()
    (extra/"foreign.pyc").write_bytes(b"unexpected")
    run(*cmd,deny="slot changed")
    record("extra_file","slot changed")
    (extra/"foreign.pyc").unlink()
    extra.rmdir()
    saved = marker.read_bytes()
    marker.write_bytes(freeze(dict(active=second,previous="..")))
    try:
        state(lab)
    except ValueError as exc:
        check(str(exc)=="invalid active marker","pointer")
        log.append(dict(event="invalid",result=str(exc),pair=None))
    else:
        raise AssertionError("unvalidated pointer")
    marker.write_bytes(saved)
    resource = lab/second/"_internal/skynet/resources.json"
    original = sha(resource)
    resource.write_bytes(b"{}")
    run("cycle","build7","--pin",NEW,deny="slot changed")
    check(not list(lab.glob("desk-cycle-*")),"launched changed slot")
    record("damaged_active","slot changed")
    run(*cmd)
    check(state(lab)==(first,second),"rollback")
    record("rollback",sha(lab/first/"SkynetVS.exe"))
    run(*cmd,deny="stale rollback")
    record("replay","stale rollback")
    run("rollback","build7","--pin",NEW,"--from-slot",first,deny="slot changed")
    record("damaged_previous","slot changed")
    run("cycle","build6","--pin",OLD,"--revision","68d8a2bdbff65c574a42aa4e52e73c471b6e52f6",deny="source mismatch")
    record("different_sources","source mismatch")
    run("cycle","build6","--pin",OLD,"--revision",REV)
    [result] = [p for p in lab.glob("desk-cycle-*.json") if p.stem.count("-")==2]
    cycle = json.loads(result.read_bytes())
    check(cycle["process_exit"]==0 and state(lab)==(first,second),"old executable")
    record("recovered",sha(lab/first/"SkynetVS.exe"))
    return dict(revision=REV,archives=[sha(v/"SkynetVS.zip") for v in (old,new)],
                events=log,cycle=cycle,damage=[original,sha(resource)])


if __name__=="__main__":
    stand = local(Path(sys.argv[1]))
    check(shutil.disk_usage(stand).free>=4*1024**3,"need 4 GiB on D:")
    before = state(stand)
    with tempfile.TemporaryDirectory(prefix="recovery-",dir=stand) as folder:
        result = exercise(stand,Path(folder))
    check(not Path(folder).exists() and before==state(stand),"disposable stand")
    out = stand/("recovery-"+sys.argv[2]+".json")
    with out.open("xb") as f:
        f.write(freeze(result))
    print(out)
