"""Build, sign and stage two isolated local slots. Test keys only, no updater API."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

from nacl.signing import SigningKey, VerifyKey

ROOT = Path(__file__).resolve().parents[1]
LAB = Path("D:/SkynetVS-Lab")


def check(ok,why):
    if not ok:
        raise ValueError(why)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def inventory(root):
    return {f.relative_to(root).as_posix():sha(f) for f in sorted(root.rglob("*")) if f.is_file()}


def build(work,version,key):
    folder = work/("build-"+str(version))
    folder.mkdir()
    src = folder/"src"
    shutil.copytree(ROOT/"src/skynet",src/"skynet",ignore=shutil.ignore_patterns("__pycache__"))
    if version==1:
        f = src/"skynet/profile.py"
        body = f.read_bytes()
        check(body.count(b"SCHEMA = 2")==1,"schema")
        f.write_bytes(body.replace(b"SCHEMA = 2",b"SCHEMA = 1"))
    inputs = inventory(src)
    check(all(path.endswith(".py") for path in inputs),"source_files")
    name = "SkynetLab"
    with (work/f"build-{version}.log").open("xb") as log:
        subprocess.run([sys.executable,"-I","-B","-m","PyInstaller","--onedir","--console",
                        "--noupx","--name",name,"--paths",str(src),
                        "--exclude-module","numpy","--exclude-module","vosk",
                        "--exclude-module","PyQt6","--exclude-module","torch",
                        str(src/"skynet/main.py")],cwd=folder,stdout=log,stderr=log,
                       timeout=360,check=True)
    check(all(sha(src/path)==value for path,value in inputs.items()),"source_changed")
    dist = folder/"dist"/name
    data = inventory(dist)
    archive = work/f"slot-{version}.zip"
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED) as z:
        for path in sorted(data):
            z.write(dist/path,path)
    manifest = json.dumps(dict(version=version,files=data,archive=sha(archive),
                           inputs=inputs),sort_keys=True,indent=2).encode()
    (work/f"slot-{version}.json").write_bytes(manifest)
    (work/f"slot-{version}.sig").write_bytes(key.sign(manifest).signature)


def manifest(work,version,public):
    name = "slot-"+str(version)
    raw = (work/(name+".json")).read_bytes()
    VerifyKey(public).verify(raw,(work/(name+".sig")).read_bytes())
    data = json.loads(raw)
    check(data["version"]==version and data["archive"]==sha(work/(name+".zip")),"package")
    return data


def install(work,slots,version,public):
    check(version in (1,2) and slots.resolve().is_relative_to(LAB.resolve(strict=True)),"lab")
    data = manifest(work,version,public)
    dst = slots/str(version)
    if not dst.exists():
        staging = slots/("ready-"+os.urandom(8).hex())
        staging.mkdir(parents=True)
        with zipfile.ZipFile(work/f"slot-{version}.zip") as z:
            check(sorted(z.namelist())==sorted(data["files"]),"members")
            for path in z.namelist():
                f = staging/path
                check(f.resolve().is_relative_to(staging.resolve()) and ":" not in path,"path")
                f.parent.mkdir(parents=True,exist_ok=True)
                with f.open("xb") as stream:
                    stream.write(z.read(path))
        check(inventory(staging)==data["files"],"staged_bytes")
        staging.rename(dst)
    check(inventory(dst)==data["files"],"slot_bytes")
    return dst/"SkynetLab.exe"


def switch(work,slots,version,public):
    exe = install(work,slots,version,public)
    marker = slots/("candidate-"+os.urandom(8).hex())
    with marker.open("xb") as f:
        f.write(str(version).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(marker,slots/"active")
    return exe


def main():
    work = Path(sys.argv[1]).resolve()
    check(work.is_relative_to(LAB.resolve(strict=True)) and not work.exists(),"new lab")
    work.mkdir()
    key = SigningKey.generate()
    (work/"test.pub").write_bytes(bytes(key.verify_key))
    for version in (1,2):
        build(work,version,key)
        print(version,sha(work/f"slot-{version}.zip"),flush=True)
    # No private key file. Trust the public fingerprint transmitted separately.
    print("test key",sha(work/"test.pub"))


if __name__=="__main__":
    main()
