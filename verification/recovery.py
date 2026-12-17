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

OLD = "9a12f0bd5e72bddfb5c9827e2bd501fbd0abf4347ddd30323274c1357864743e"
NEW = "b614f3bc62a90ebc5279e1d1cf17d797e5bd2451848f205a3d26412eb7061b69"
REV = "84a19d90796722a84bea589e1b9da230b3b2c15d"
NEW_REV = "64024fe9ceee547e942d748726ef01a347fa9bac"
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
package.install(lab,lab/"build49",sys.argv[4])
"""


def false_container(lab,work):
    """Fail the normal EXE diagnostic before it can report a result. No live capture."""
    from skynet.profile import token
    scratch = lab/"invalid-media"
    fixture = scratch/"generated-media/tone.m4a"
    fixture.parent.mkdir(parents=True)
    fake = b"".join((12).to_bytes(4,"big")+t+b"test" for t in (b"ftyp",b"moov",b"mdat"))
    with fixture.open("xb") as f:
        f.write(fake)
    profile = "desk-probe-"+token()[:12]
    with exclusive(lab):
        signed = package.verify(work,NEW)
        check(signed["sources"]==package.sources(NEW_REV),"wrong sources")
        path = package.checked_slot(lab,state(lab)[0],signed)
        p = subprocess.run([path/"SkynetVS.exe","--profile",profile,"--probe",scratch],timeout=120)
    [fault] = list(scratch.glob("fault-*.txt"))
    message = fault.read_text("utf8").splitlines()[-1]
    result = (scratch/(profile+".json")).exists()
    # TemporaryDirectory removes the trace on exit. Keep safe diagnostics for a failed negative probe.
    if p.returncode!=1 or result or message!="ValueError: recording_decode":
        import re
        detail = message if re.fullmatch(r"[A-Za-z]+Error: [a-z_ ]{1,48}",message) else "other fault"
        raise ValueError(f"media failure (exit={p.returncode}, report={result}, fault={detail})")
    return dict(code=p.returncode,error=message,result=result,sha256=sha(fixture))


def exercise(stand,lab):
    for name in ("build48","build49"):
        (lab/name).mkdir()
        for filename in ("manifest.json","manifest.sig","test.pub","SkynetVS.zip"):
            shutil.copyfile(local(stand/name/filename),lab/name/filename)
    old,new = lab/"build48",lab/"build49"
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

    run("restore","build48","--pin",OLD)
    first,previous = state(lab)
    check(first and not previous,"empty lab")
    record("initial",sha(lab/first/"SkynetVS.exe"))
    marker = lab/"active"
    marker.write_text(first,encoding="ascii")
    with exclusive(lab):
        run("restore","build49","--pin",NEW,deny="deployment busy")
        record("concurrent","deployment busy")
    fault("before",81)
    check(state(lab)==(first,None) and marker.read_text("ascii")==first,"legacy pointer changed")
    package.checked_slot(lab,first,package.verify(old,OLD))
    fault("after",82)
    second,previous = state(lab)
    check(previous==first and second!=first,"lost previous")
    # A disposable copy of the signed older slot. No active installation is changed.
    from skynet.profile import token
    spare = "slot-"+token()[:12]
    shutil.copytree(lab/first,lab/spare)
    args = ["retire",old.name,"--pin",OLD,"--revision",REV,"--slot"]
    retired = []
    for target,reason in [(second,"protected slot"),(first,"protected slot"),("../escape","invalid retirement path")]:
        run(*args,target,deny=reason)
        retired.append(reason)
    extra = lab/spare/"extra.txt"
    extra.write_bytes(b"fixture")
    run(*args,spare,deny="slot changed")
    check(extra.read_bytes()==b"fixture","foreign file")
    retired.append("slot changed")
    extra.unlink()
    run(*args,spare)
    check(not (lab/spare).exists() and state(lab)==(second,first) and
          package.checked_slot(lab,first,package.verify(old,OLD))==lab/first,"retirement")
    retired.append("removed verified copy")
    rejected = false_container(lab,new)
    record("installed",sha(lab/second/"SkynetVS.exe"))
    cmd = ["rollback","build48","--pin",OLD,"--from-slot",second]
    run(*cmd[:-1],first,deny="stale rollback")
    record("stale","stale rollback")
    run("rollback","build48","--pin",NEW,"--from-slot",second,deny="untrusted test key")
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
    run("cycle","build49","--pin",NEW,"--revision",NEW_REV,deny="slot changed")
    check(not list(lab.glob("desk-cycle-*")),"launched changed slot")
    record("damaged_active","slot changed")
    run(*cmd)
    check(state(lab)==(first,second),"rollback")
    record("rollback",sha(lab/first/"SkynetVS.exe"))
    run(*cmd,deny="stale rollback")
    record("replay","stale rollback")
    run("rollback","build49","--pin",NEW,"--from-slot",first,deny="slot changed")
    record("damaged_previous","slot changed")
    run("cycle","build48","--pin",OLD,"--revision","current",deny="source mismatch")
    record("different_sources","source mismatch")
    run("cycle","build48","--pin",OLD,"--revision",REV)
    [result] = [p for p in lab.glob("desk-cycle-*.json") if p.stem.count("-")==2]
    cycle = json.loads(result.read_bytes())
    check(cycle["process_exit"]==0 and state(lab)==(first,second),"old executable")
    record("recovered",sha(lab/first/"SkynetVS.exe"))
    return dict(revision=REV,archives=[sha(v/"SkynetVS.zip") for v in (old,new)],
                events=log,retirement=retired,cycle=cycle,false_container=rejected,damage=[original,sha(resource)])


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
