"""Offline test delivery with pinned identity. No connection to the Lab updater."""
from pathlib import Path
import hashlib
import io
import re
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

from nacl.signing import SigningKey,VerifyKey

sys.path.insert(0,str(Path(__file__).resolve().parent))
from vault import ROOT,LAB,freeze,sha,verified
from media import (
    ENGINE_HOST_META,
    ENGINE_HOST_SHA256,
    RECORDER_V2_META,
    RECORDER_V2_SHA256,
    engine_host as ensure_engine_host,
    recorder_v2 as ensure_recorder_v2,
)
from skynet.lab_release import CHANNEL as RELEASE_CHANNEL,VERSION as RELEASE_VERSION
from skynet.profile import check,token
from slots import exclusive,local,state,switch


def check_lab_archive_paths(dist,files):
    check(2<=len(files)<=4096,"archive file count")
    check({"SkynetVS.exe","_internal/desktop-build.json"}<=set(files),"missing required lab files")
    used = set()
    total_size = 0
    for rel in files:
        check(rel=="SkynetVS.exe" or rel.startswith("_internal/"),"member root: "+rel)
        check(len(rel)<=220,"member path length: "+rel)
        zip_name = "SkynetVS/"+rel
        parts = zip_name.split("/")
        check(2<=len(parts)<=24 and len(zip_name)<=230,"member depth: "+rel)
        for part in parts:
            check(
                bool(re.fullmatch(r"[A-Za-z0-9_+(). -]+",part))
                and not part.endswith((".", " "))
                and not re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part),
                "invalid member name: "+rel,
            )
        check(rel.lower() not in used,"case collision: "+rel)
        used.add(rel.lower())
        fsize = (dist/rel).stat().st_size
        check(fsize<=268_435_456,"member oversize: "+rel)
        total_size += fsize
    check(total_size<=1024**3,"archive budget")


def inventory(root,*,deployment=False):
    result = {}
    def fail(error):
        raise error
    for parent,dirs,files in root.walk(on_error=fail):
        for name in dirs+files:
            p = parent/name
            check(not p.is_symlink() and not p.is_junction() and p.resolve()==p,"linked input")
            if deployment:
                local(p)
        for name in files:
            p = parent/name
            check(p.is_file(),"missing input")
            if deployment or "__pycache__" not in p.parts:
                result[p.relative_to(root).as_posix()]=sha(p)
    return dict(sorted(result.items()))


def build(stand,work):
    check(work.resolve()==work and work.is_relative_to(LAB) and not work.exists(),"new build folder")
    check(shutil.disk_usage(stand).free>=4*1024**3,"need 4 GiB on D:")
    work.mkdir()
    # Only the freshly allocated scratch directory belongs to this build.
    # Preserve it on failure, including verification failure, for diagnosis.
    with tempfile.TemporaryDirectory(dir=work,prefix="compile-",delete=False) as scratch:
        folder = Path(scratch)
        check(local(folder)==folder and folder.parent==work,"build path")
        assemble(stand,work,folder)
        check(verify(work,sha(work/"test.pub"))["sources"]==inventory(ROOT/"src"),"build changed")
        check(local(folder)==folder,"build path")
        shutil.rmtree(folder)


def assemble(stand,work,folder):
    src = folder/"src"
    shutil.copytree(ROOT/"src/skynet",src/"skynet",ignore=shutil.ignore_patterns("__pycache__"))
    sources = inventory(src)
    check(all(k.endswith((".py",".json",".cpp",".frag",".vert",".ico")) for k in sources),"unexpected source")
    dep = stand/"deps"
    import PySide6 as _pyside
    sw_gl = Path(_pyside.__file__).with_name("opengl32sw.dll")
    ico_path = src/"skynet/ui/skynetvs.ico"
    check(ico_path.is_file(),"missing skynetvs.ico")
    args = [sys.executable,"-I","-B","-X","utf8","-c",
            "import sys;sys.path.insert(0,sys.argv.pop(1));import PyInstaller.__main__ as p;p.run()",
            str(dep),"--onedir","--windowed","--noupx","--name","SkynetVS","--icon",str(ico_path),
            "--add-data",str(ico_path)+";skynet/ui","--paths",str(src),
            "--paths",str(dep),"--collect-all","vosk","--collect-all","winrt",
            "--collect-all","_sounddevice_data","--hidden-import","winrt.windows.foundation",
            "--hidden-import","winrt.windows.foundation.collections","--hidden-import","winrt.windows.media",
            "--hidden-import","winrt.windows.storage.streams","--hidden-import","winrt.runtime._internals",
            "--hidden-import","skynet.ui.desktop_shell","--hidden-import","skynet.ui.pages",
            "--collect-submodules","skynet.nlu",
            "--collect-submodules","nacl","--hidden-import","_cffi_backend",
            "--hidden-import","skynet.lab_release","--hidden-import","skynet.lab_updates",
            "--hidden-import","skynet.lab_runtime",
            "--exclude-module","skynet.ui_lab",
            "--exclude-module","scipy","--exclude-module","sklearn","--exclude-module","torch",
            "--exclude-module","numpy","--exclude-module","tkinter","--exclude-module","PyQt6"]
    for f in (src/"skynet").glob("*.json"):
        args.extend(["--add-data",str(f)+";skynet"])
    for f in (src/"skynet/nlu").glob("*.json"):
        args.extend(["--add-data",str(f)+";skynet/nlu"])
    for f in (src/"skynet/ui/orb").glob("*.frag"):
        args.extend(["--add-data",str(f)+";skynet/ui/orb"])
    if sw_gl.is_file():
        args.extend(["--add-binary",str(sw_gl)+";PySide6"])
    with (work/"build.log").open("xb") as log:
        subprocess.run(args+[str(src/"skynet/main.py")],cwd=folder,stdout=log,stderr=log,timeout=420,check=True)
    dist = folder/"dist/SkynetVS"
    assets = dist/"_internal/assets"
    assets.mkdir(parents=True,exist_ok=True)
    asset_hashes = {}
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
        asset_hashes[meta["path"]] = meta["sha256"]
    rec_v2_staged = stand/"assets"/RECORDER_V2_META["path"]
    if not rec_v2_staged.is_file() or sha(rec_v2_staged) != RECORDER_V2_SHA256:
        ensure_recorder_v2(stand/"assets")
    rec_v2_origin = verified(stand/"assets",RECORDER_V2_META)
    rec_v2_dest = assets/RECORDER_V2_META["path"]
    shutil.copyfile(rec_v2_origin,rec_v2_dest)
    verified(assets,RECORDER_V2_META)
    asset_hashes[RECORDER_V2_META["path"]] = RECORDER_V2_SHA256
    eh_staged = stand/"assets"/ENGINE_HOST_META["path"]
    if not eh_staged.is_file() or sha(eh_staged) != ENGINE_HOST_SHA256:
        ensure_engine_host(stand/"assets")
    eh_origin = verified(stand/"assets",ENGINE_HOST_META)
    eh_dest = assets/ENGINE_HOST_META["path"]
    shutil.copyfile(eh_origin,eh_dest)
    verified(assets,ENGINE_HOST_META)
    asset_hashes[ENGINE_HOST_META["path"]] = ENGINE_HOST_SHA256
    voice_bank_src = stand/"assets/vendor/skynet-voice-v1"
    check(
        voice_bank_src.is_dir()
        and (voice_bank_src/"voice_bank.json").is_file()
        and (voice_bank_src/"voice_bank_hall.bin").is_file(),
        "missing skynet-voice-v1",
    )
    voice_bank_dst = assets/"vendor/skynet-voice-v1"
    shutil.copytree(voice_bank_src,voice_bank_dst)
    from skynet.assets import tree as _asset_tree
    asset_hashes["vendor/skynet-voice-v1"] = _asset_tree(voice_bank_dst)
    seed_guide_src = ROOT/"docs/desktop/seed-lab-guide.md"
    check(seed_guide_src.is_file(),"missing seed-lab-guide.md")
    seed_guide_dst = assets/"seed-lab-guide.md"
    shutil.copyfile(seed_guide_src,seed_guide_dst)
    asset_hashes["seed-lab-guide.md"] = sha(seed_guide_dst)
    for info_dir in list((dist/"_internal").rglob("*.dist-info")):
        if "!" in info_dir.name and info_dir.is_dir():
            shutil.rmtree(info_dir)
    commit_sha = subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT).decode("ascii").strip()
    tree_sha = subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=ROOT).decode("ascii").strip()
    check(bool(re.fullmatch(r"[0-9a-f]{40}",commit_sha)) and bool(re.fullmatch(r"[0-9a-f]{40}",tree_sha)),"git identity")
    build_receipt = dict(
        channel=RELEASE_CHANNEL,
        install_protocol=2,
        profile_schema=1,
        version=f"Desktop Preview {RELEASE_VERSION}",
        commit=commit_sha,
        tree=tree_sha,
        sha256=dict(sorted(asset_hashes.items())),
    )
    (dist/"_internal/desktop-build.json").write_bytes(freeze(build_receipt))
    check(sources==inventory(src)==inventory(ROOT/"src"),"source changed")
    files = inventory(dist)
    check(not any(k.endswith((".joblib",".env",".sqlite3",".db")) for k in files),"private artifacts")
    check_lab_archive_paths(dist,files)
    archive = work/"SkynetVS.zip"
    with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED) as z:
        for path in files:
            z.write(dist/path,"SkynetVS/"+path)
    key = SigningKey.generate()
    raw = freeze(dict(channel="local-test",schema=1,files=files,sources=sources,zip=sha(archive)))
    (work/"manifest.json").write_bytes(raw)
    (work/"test.pub").write_bytes(bytes(key.verify_key))
    (work/"manifest.sig").write_bytes(key.sign(raw).signature)
    print("fingerprint",sha(work/"test.pub"))
    print("archive",sha(archive),"files",len(files))


def verify(work,pin,unpack=None):
    key = local(work/"test.pub").read_bytes()
    check(hashlib.sha256(key).hexdigest()==pin,"untrusted test key")
    data = local(work/"manifest.json").read_bytes()
    VerifyKey(key).verify(data,local(work/"manifest.sig").read_bytes())
    doc = json.loads(data)
    check(doc["channel"]=="local-test" and doc["schema"]==1,"wrong format")
    archive = local(work/"SkynetVS.zip")
    with archive.open("rb") as stream:
        check(hashlib.file_digest(stream,"sha256").hexdigest()==doc["zip"],"archive modified")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            names = z.namelist()
            prefix = "SkynetVS/" if names and all(n.startswith("SkynetVS/") for n in names) else ""
            check(sorted(names)==sorted(prefix+p for p in doc["files"]) and (prefix+"SkynetVS.exe") in names
                  and len(set(k.casefold() for k in names))==len(names),"members")
            for path in names:
                check(all(part not in ("",".","..") and part.rstrip(". ")==part
                          and not Path(part).is_reserved() and not re.search(r'[\\:<>"|?*\x00-\x1f]',part)
                          for part in path.split("/")),"member path")
            if unpack:
                check(shutil.disk_usage(unpack.parent).free>sum(i.file_size for i in z.infolist())+64*1024**2,
                      "insufficient space")
                local(unpack).mkdir()
            for path,expected in doc["files"].items():
                data = z.read(prefix+path)
                check(hashlib.sha256(data).hexdigest()==expected,"member modified")
                if unpack:
                    target = local(unpack/path)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with target.open("xb") as f:
                        f.write(data)
    if unpack:
        check(inventory(unpack,deployment=True)==doc["files"],"deployment drift")
    print("verified",len(doc["files"]),doc["zip"])
    return doc


def contents(stand,work,pin):
    """Compare code objects only after verifying the package, trusted source tree and active slot."""
    import marshal
    from PyInstaller.archive.readers import CArchiveReader
    with exclusive(stand):
        doc = verify(work,pin)
        check(doc["sources"]==sources("current"),"source mismatch")
        slot = checked_slot(stand,state(stand)[0],doc)
        exe = slot/"SkynetVS.exe"
        archive = CArchiveReader(str(exe))
        pyz = archive.open_embedded_archive("PYZ.pyz")
        modules = {f[:-3].replace("/",".").removesuffix(".__init__"):f
                   for f in doc["sources"] if f.endswith(".py") and f!="skynet/ui_lab.py"}
        embedded = {k for k in pyz.toc if k=="skynet" or k.startswith("skynet.")}
        check(embedded==set(modules)-{"skynet.main"} and "main" in archive.toc,"module list")
        check("skynet.ui_lab" not in embedded,"lab module in EXE")
        check(not any(k.partition(".")[0] in {"simulator","verification","scenarios","target_trials","application_trials"}
                      for k in [*pyz.toc,*archive.toc]),"test module in EXE")
        for key,path in modules.items():
            code = marshal.loads(archive.extract("main")) if key=="skynet.main" else pyz.extract(key)
            raw = (ROOT/"src"/path).read_bytes()
            check(hashlib.sha256(raw).hexdigest()==doc["sources"][path],"changed source")
            check(code==compile(raw,code.co_filename,"exec",dont_inherit=True,optimize=0),"code mismatch "+key)
        digest = sha(exe)
        check(digest==doc["files"]["SkynetVS.exe"],"changed binary")
        out = stand/("contents-"+token()[:12]+".json")
        with out.open("xb") as f:
            f.write(freeze(dict(exe=digest,archive=doc["zip"],checked=modules,
                                boot=sorted(archive.toc),pyz=sorted(pyz.toc))))
        print(out)


def install(stand,work,pin):
    with exclusive(stand):
        before = state(stand)
        directory = stand/("slot-"+token()[:12])
        verify(work,pin,directory)
        return switch(stand,before,directory.name)


def checked_slot(stand,name,doc):
    check(name is not None,"no slot")
    path = local(stand/name)
    check(path.is_dir() and inventory(path,deployment=True)==doc["files"],"slot changed")
    return path


def rollback(stand,work,pin,expected):
    with exclusive(stand):
        before = state(stand)
        check(before[0]==expected and before[1] is not None,"stale rollback")
        previous = checked_slot(stand,before[1],verify(work,pin))
        return switch(stand,before,previous.name)


def sources(revision):
    if revision=="current":
        return inventory(ROOT/"src")
    check(re.fullmatch("[0-9a-f]{40}",revision),"full source commit required")
    blob = subprocess.check_output(["git","archive","--format=zip",revision,"src"],cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return {p[4:]:hashlib.sha256(z.read(p)).hexdigest() for p in z.namelist()
                if p.startswith("src/") and not p.endswith("/")}


def retire(stand,work,pin,name,revision):
    """Remove only a verified extraction. Keep the ZIP, both pointers and all profiles."""
    import psutil
    from slots import valid
    check(valid(name) and work.parent==stand and work!=stand/name and local(stand)==stand,
          "invalid retirement path")
    check(re.fullmatch("[0-9a-f]{40}",revision),"full source commit required")
    with exclusive(stand):
        pair = state(stand)
        check(all(pair) and name not in pair and all(local(stand/x).is_dir() for x in pair),"protected slot")
        doc = verify(work,pin)
        trusted = subprocess.check_output(["git","show",revision+":docs/desktop/evidence/package/manifest.json"],
                                          cwd=ROOT)
        check(trusted==(work/"manifest.json").read_bytes() and doc["sources"]==sources(revision),"source mismatch")
        slot = checked_slot(stand,name,doc)
        paths = [slot/path for path in doc["files"]]
        folders = {d for path in paths for d in path.parents if d.is_relative_to(slot)}
        check(all(path in folders or path in paths for path in slot.rglob("*")),"extra directory")
        check(not any(p.info["exe"] and Path(p.info["exe"]).is_relative_to(slot)
                      for p in psutil.process_iter(["exe"])),"running slot")
        check(pair==state(stand) and local(slot)==slot,"changed state")
        # Never recursively remove a tree. Delete only the signed inventory.
        total = sum(p.stat().st_size for p in paths)
        for path in sorted(paths,key=lambda p:p.name!="SkynetVS.exe"):
            check(local(path).is_file() and path.is_relative_to(slot),"changed member")
            path.unlink()
        for d in sorted(folders,key=lambda d:-len(d.parts)):
            local(d).rmdir()
        check(state(stand)==pair and not slot.exists(),"retirement failed")
        print("retired",name,"files",len(paths),"bytes",total,"free",shutil.disk_usage(stand).free)


def operate(cmd,stand,work,pin,revision="current",args=()):
    check(cmd in ("launch","cycle","probe"),"command")
    with exclusive(stand):
        doc = verify(work,pin)
        check(doc["sources"]==sources(revision),"source mismatch")
        path = checked_slot(stand,state(stand)[0],doc)
        if cmd=="launch":
            if revision!="current":
                from skynet.profile import home
                check(len(args)>=2 and args[0]=="--profile" and not home(args[1]).exists(),
                      "use a fresh profile for an older revision")
            subprocess.run([path/"SkynetVS.exe",*args],check=True)
            return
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
            return
        name = "desk-probe-"+token()[:10]
        subprocess.run([path/"SkynetVS.exe","--profile",name,"--probe",stand],timeout=120,check=True)
        print(stand/(name+".json"))


if __name__=="__main__":
    cmd = sys.argv[1]
    stand = Path(sys.argv[2])
    if cmd=="slots":
        with exclusive(stand):
            active,previous = state(stand)
            print("active",active,"previous",previous)
            print("free bytes",shutil.disk_usage(stand).free)
            from slots import valid
            for slot in sorted(stand.glob("slot-*")):
                if valid(slot.name) and slot.name not in (active,previous):
                    print("inactive",slot.name)
    else:
        work = Path(sys.argv[3])
        if cmd=="build":
            build(stand,work)
        elif cmd=="verify":
            verify(work,sys.argv[4])
        elif cmd=="contents":
            contents(stand,work,sys.argv[4])
        elif cmd=="restore":
            print(install(stand,work,sys.argv[4]))
        elif cmd=="retire":
            retire(stand,work,sys.argv[4],sys.argv[5],sys.argv[6])
        elif cmd=="rollback":
            print(rollback(stand,work,sys.argv[4],sys.argv[5]))
        elif cmd in ("probe","launch","cycle"):
            operate(cmd,stand,work,sys.argv[4],sys.argv[5],sys.argv[6:])
        else:
            raise ValueError("command")
