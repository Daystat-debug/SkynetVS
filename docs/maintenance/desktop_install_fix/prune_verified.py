"""Audit only Desktop delivery duplicates and disposable PyInstaller caches on the acceptance host."""
import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
import shutil
import stat
import zipfile

BUILD_ROOTS = ("sky-desktop-e25a2186","sky-d02-bd897f7a","sky-d03-1796227329093",
               "sky-d04-1796229483534","sky-d05-1796232914701","sky06-1796235013930","stab-1796237189290")
DOWNLOADS=Path.home()/"Downloads"
TEMP=Path(os.environ["TEMP"]).resolve()
CACHE={"Analysis-00.toc","base_library.zip","COLLECT-00.toc","EXE-00.toc","PKG-00.toc",
       "PYZ-00.pyz","PYZ-00.toc","SkynetVS.exe","SkynetVS.pkg","warn-SkynetVS.txt","xref-SkynetVS.html"}
PYCS={"pyimod01_archive.pyc","pyimod02_importers.pyc","pyimod03_ctypes.pyc","pyimod04_pywin32.pyc","struct.pyc"}

def sha(f):
    with f.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def safe(p,root):
    if p==root or not p.is_relative_to(root) or p.resolve(strict=True)!=p:
        raise ValueError(f"Outside named workspace: {p.name}")
    for parent in (p,*p.parents):
        if parent.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Reparse point: {parent.name}")
        if parent==root:
            break

def plain_files(p, root):
    safe(p,root)
    if p.is_file():
        return [p]
    files=[]
    for base,dirs,names in os.walk(p):
        for name in dirs+names:
            item=Path(base)/name
            safe(item,root)
            if name in names:
                files.append(item)
    return files

def zip_matches(folder, archive):
    real={p.relative_to(folder).as_posix():p for p in plain_files(folder,DOWNLOADS)}
    with zipfile.ZipFile(archive) as z:
        prefix=folder.name+"/"
        entries=[i for i in z.infolist() if not i.is_dir()]
        if any(not i.filename.startswith(prefix) for i in entries) or len(entries)!=len(real):
            return False
        for i in entries:
            p=real.get(i.filename[len(prefix):])
            if not p or p.stat().st_size!=i.file_size:
                return False
            with z.open(i) as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest()!=sha(p):
                    return False
    return True

def candidates():
    canonical={}
    for kit in ("SkynetVS-Desktop-06","SkynetVS-Desktop-06-Stability"):
        root=DOWNLOADS/kit
        for f in [*root.glob("*.msi"),root/"LabServer/catalog/lab/package.zip"]:
            if f.is_file():
                canonical.setdefault(f.stat().st_size,[]).append((f,sha(f)))
    for i in range(1,6):
        expanded=DOWNLOADS/f"SkynetVS-DesktopPreview-{i:02}"
        archive=expanded.with_suffix(".zip")
        if archive.is_file():
            canonical.setdefault(archive.stat().st_size,[]).append((archive,sha(archive)))
            if i!=4 and expanded.is_dir() and zip_matches(expanded,archive):
                yield expanded,DOWNLOADS,"all files verified against "+archive.name
    # Browser duplicate copies of project ZIP downloads. Keep both names if the extra
    # name occurs in tracked project sources or scripts next to the downloads.
    scripts=[p for p in DOWNLOADS.glob("SkynetVS*") if p.is_file()
             and p.suffix.lower() in {".ps1",".cmd",".bat",".py"} and p.stat().st_size<4*1024**2]
    script_text="\n".join(p.read_bytes().decode("utf8","ignore")+"\n"+p.read_bytes().decode("utf-16le","ignore") for p in scripts).casefold()
    for path in DOWNLOADS.glob("SkynetVS*.zip"):
        simple=re.sub(r" \(\d+\)\.zip$",".zip",path.name,flags=re.I)
        kept=path.with_name(simple)
        if kept==path or not kept.is_file() or kept.stat().st_size!=path.stat().st_size or path.name.casefold() in script_text:
            continue
        if sha(kept)!=sha(path):
            continue
        used=subprocess.run(["git","grep","-ilF","-e",path.name,"HEAD","--"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if used.returncode==1:
            yield path,DOWNLOADS,"duplicate of Downloads/"+kept.name
    for name in BUILD_ROOTS:
        root=TEMP/name
        if not root.is_dir():
            continue
        direct=list(root.iterdir())
        for stage in direct:
            spec=stage/"SkynetVS.spec"
            cache=stage/"work"
            if not (spec.is_file() and (stage/"dist/SkynetVS/SkynetVS.exe").is_file() and (cache/"SkynetVS/Analysis-00.toc").is_file()):
                continue
            files=plain_files(cache,root)
            if all(p.parent==cache/"SkynetVS" and p.name in CACHE or
                   p.parent==cache/"SkynetVS/localpycs" and p.name in PYCS for p in files):
                yield cache,root,"regenerable PyInstaller work only"
        packages=[p for p in direct if p.is_file() and p.suffix.lower() in (".msi",".zip")]
        for stage in direct:
            if stage.is_dir() and (stage/"desktop.wxs").is_file() and (stage/"desktop.wixobj").is_file():
                packages.extend(stage.glob("*.msi"))
                if list(stage.glob("*.msi")):
                    yield stage/"desktop.wixobj",root,"WiX object regenerable from adjacent desktop.wxs"
        for p in packages:
            for kept,digest in canonical.get(p.stat().st_size,[]):
                if sha(p)==digest:
                    yield p,root,"duplicate of Downloads/"+str(kept.relative_to(DOWNLOADS).as_posix())
                    break

def execute(output,apply):
    selected=list(candidates())
    result={"applied":apply,"entries":[]}
    def save():
        output.write_text(json.dumps(result,indent=2)+"\n","utf8")
    initial=shutil.disk_usage(DOWNLOADS).free
    for path,owner,why in selected:
        files=plain_files(path,owner)
        count=sum(p.stat().st_size for p in files)
        entry=dict(root="Downloads" if owner==DOWNLOADS else "TEMP/"+owner.name,
                   path=path.relative_to(owner).as_posix(),reason=why,files=len(files),logical_bytes=count)
        if apply:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            assert not path.exists()
        result["entries"].append(entry)
        save()
    result["logical_bytes"]=sum(r["logical_bytes"] for r in result["entries"])
    result["volume_free_delta_bytes"]=shutil.disk_usage(DOWNLOADS).free-initial
    save()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("output",type=Path)
    p.add_argument("--apply",action="store_true")
    args=p.parse_args()
    execute(args.output,args.apply)
