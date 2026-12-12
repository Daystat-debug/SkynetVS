"""Offline test delivery with pinned identity. No connection to the Lab updater."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile

from nacl.signing import SigningKey,VerifyKey

sys.path.insert(0,str(Path(__file__).resolve().parent))
from vault import ROOT,LAB,freeze,sha,verified
from skynet.profile import check,token


def inventory(root):
    result = {}
    for p in sorted(root.rglob("*")):
        check(p.resolve()==p and not p.is_junction(),"linked input")
        if p.is_file() and "__pycache__" not in p.parts:
            result[p.relative_to(root).as_posix()]=sha(p)
    return result


def build(stand,work):
    check(work.resolve()==work and work.is_relative_to(LAB) and not work.exists(),"new build folder")
    check(shutil.disk_usage(stand).free>=4*1024**3,"need 4 GiB on D:")
    work.mkdir()
    folder = work/"staging"
    folder.mkdir()
    src = folder/"src"
    shutil.copytree(ROOT/"src/skynet",src/"skynet",ignore=shutil.ignore_patterns("__pycache__"))
    sources = inventory(src)
    check(all(k.endswith((".py",".json")) for k in sources),"unexpected source")
    dep = stand/"deps"
    args = [sys.executable,"-I","-B","-X","utf8","-c",
            "import sys;sys.path.insert(0,sys.argv.pop(1));import PyInstaller.__main__ as p;p.run()",
            str(dep),"--onedir","--windowed","--noupx","--name","SkynetVS","--paths",str(src),
            "--paths",str(dep),"--collect-all","vosk","--collect-all","winrt",
            "--collect-all","_sounddevice_data","--hidden-import","winrt.windows.foundation",
            "--hidden-import","winrt.windows.foundation.collections","--hidden-import","winrt.windows.media",
            "--hidden-import","winrt.windows.storage.streams","--hidden-import","winrt.runtime._internals",
            "--exclude-module","scipy","--exclude-module","sklearn","--exclude-module","torch",
            "--exclude-module","numpy","--exclude-module","tkinter","--exclude-module","PyQt6"]
    for f in (src/"skynet").glob("*.json"):
        args.extend(["--add-data",str(f)+";skynet"])
    with (work/"build.log").open("xb") as log:
        subprocess.run(args+[str(src/"skynet/main.py")],cwd=folder,stdout=log,stderr=log,timeout=420,check=True)
    dist = folder/"dist/SkynetVS"
    assets = dist/"assets"
    assets.mkdir()
    for name,meta in json.loads((src/"skynet/resources.json").read_bytes()).items():
        if name=="large":
            continue
        origin = verified(stand/"assets",meta)
        dest = assets/meta["path"]
        if origin.is_dir():
            shutil.copytree(origin,dest)
        else:
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(origin,dest)
        verified(assets,meta)
    check(sources==inventory(src)==inventory(ROOT/"src"),"source changed")
    files = inventory(dist)
    check(not any(k.endswith((".joblib",".env",".sqlite3",".db")) for k in files),"private artifacts")
    archive = work/"SkynetVS.zip"
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(dist/path,path)
    key = SigningKey.generate()
    raw = freeze(dict(channel="local-test",schema=1,files=files,sources=sources,zip=sha(archive)))
    (work/"manifest.json").write_bytes(raw)
    (work/"test.pub").write_bytes(bytes(key.verify_key))
    (work/"manifest.sig").write_bytes(key.sign(raw).signature)
    print("fingerprint",sha(work/"test.pub"))
    print("archive",sha(archive),"files",len(files))


def verify(work,pin,unpack=None):
    check(sha(work/"test.pub")==pin,"untrusted test key")
    data = (work/"manifest.json").read_bytes()
    VerifyKey((work/"test.pub").read_bytes()).verify(data,(work/"manifest.sig").read_bytes())
    doc = json.loads(data)
    check(doc["channel"]=="local-test" and doc["schema"]==1,"wrong format")
    archive = work/"SkynetVS.zip"
    check(sha(archive)==doc["zip"],"archive modified")
    if unpack:
        check(unpack.resolve()==unpack and unpack.is_relative_to(LAB),"destination")
        unpack.mkdir()
    with zipfile.ZipFile(archive) as z:
        check(sorted(z.namelist())==sorted(doc["files"]),"members")
        for path,expected in doc["files"].items():
            data = z.read(path)
            check(hashlib.sha256(data).hexdigest()==expected,"member modified")
            if unpack:
                target = unpack/path
                check(target.resolve()==target and target.is_relative_to(unpack) and ":" not in path,"member path")
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open("xb") as f:
                    f.write(data)
    if unpack:
        check(inventory(unpack)==doc["files"],"deployment drift")
    print("verified",len(doc["files"]),doc["zip"])
    return doc


def install(stand,work,pin):
    directory = stand/("slot-"+token()[:12])
    verify(work,pin,directory)
    pending = stand/("switch-"+token())
    with pending.open("x") as f:
        f.write(directory.name)
        f.flush()
        os.fsync(f.fileno())
    os.replace(pending,stand/"active")
    return directory


if __name__=="__main__":
    cmd = sys.argv[1]
    stand,work = map(Path,sys.argv[2:4])
    if cmd=="build":
        build(stand,work)
    elif cmd=="verify":
        verify(work,sys.argv[4])
    elif cmd=="restore":
        print(install(stand,work,sys.argv[4]))
    elif cmd in ("probe","launch","cycle"):
        doc = verify(work,sys.argv[4])
        check(doc["sources"]==inventory(ROOT/"src"),"source mismatch")
        slot = (stand/"active").read_text()
        path = stand/slot
        check(path.parent==stand and path.resolve()==path and inventory(path)==doc["files"],"slot changed")
        if cmd=="launch":
            subprocess.run([path/"SkynetVS.exe",*sys.argv[5:]],check=True)
            sys.exit(0)
        if cmd=="cycle":
            name = "desk-cycle-"+token()[:24]
            subprocess.run([path/"SkynetVS.exe","--profile",name,"--probe",stand,"--cycle","first"],
                           timeout=100,check=True)
            rows = [json.loads((stand/(name+"-"+phase+".json")).read_bytes())
                    for phase in ("first","successor")]
            check([r["skill"] for r in rows]==["RESTART_SKYNETVS","EXIT_SKYNETVS"]
                  and all(not r["visible"] and r["speed"]==103 for r in rows),"lifecycle")
            from contextlib import closing
            from skynet.profile import connect,home
            with closing(connect(home(name)/"control.db")) as db:
                history = [list(r) for r in db.execute("SELECT skill,state FROM external ORDER BY rowid")]
            check(history==[[r["skill"],"SUBMITTED"] for r in rows],"cycle replay")
            out = stand/(name+".json")
            with out.open("xb") as f:
                f.write(freeze(dict(process_exit=0,rows=rows,history=history)))
            print(out)
            sys.exit(0)
        name = "desk-probe-"+token()[:10]
        subprocess.run([path/"SkynetVS.exe","--profile",name,"--probe",stand],timeout=120,check=True)
        print(stand/(name+".json"))
    else:
        raise ValueError("command")
