"""Second pass over staging copies. Requires retained active model inputs and exact reference bytes."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

from prune_verified import BUILD_ROOTS, DOWNLOADS, TEMP, plain_files, sha


def run(output,apply):
    models=DOWNLOADS/"SkynetVS-DesktopPreview-04/_internal/models"
    archives=list(DOWNLOADS.glob("SkynetVS-DesktopPreview-*.zip"))
    archives += [DOWNLOADS/name/"LabServer/catalog/lab/package.zip" for name in
                 ("SkynetVS-Desktop-06","SkynetVS-Desktop-06-Stability")]
    binaries={}
    for archive in archives:
        with zipfile.ZipFile(archive) as z:
            records=[r for r in z.infolist() if not r.is_dir() and r.filename.split("/")[1:]==["SkynetVS.exe"]]
            if len(records)==1:
                with z.open(records[0]) as f:
                    binaries[hashlib.file_digest(f,"sha256").hexdigest()]=archive
    plan=[]
    start=shutil.disk_usage(DOWNLOADS).free
    for name in BUILD_ROOTS:
        root=TEMP/name
        for stage in root.iterdir():
            if not (stage/"SkynetVS.spec").is_file() or stage.name.startswith("ship-"):
                continue
            dist=stage/"dist/SkynetVS"
            assets=stage/"assets"
            exe=dist/"SkynetVS.exe"
            if not exe.is_file():
                continue
            if (assets/"desktop-build.json").is_file():
                files=plain_files(assets,root)
                receipt=json.loads((assets/"desktop-build.json").read_bytes())
                known=set(receipt.get("sha256",{}))|{"desktop-build.json"}
                def redundant(path):
                    rel=path.relative_to(assets)
                    if rel.as_posix() not in known:
                        return False
                    other=dist/"_internal"/rel
                    if not other.is_file() or sha(path)!=sha(other):
                        return False
                    if rel.parts[0]=="models":
                        reference=models/rel.relative_to("models")
                        return reference.is_file() and sha(path)==sha(reference)
                    return True
                if all(redundant(p) for p in files):
                    plan.append((assets,root,"verified staging duplicates; canonical build models retained"))
            archive=binaries.get(sha(exe))
            if not archive:
                continue
            with zipfile.ZipFile(archive) as z:
                entries={i.filename.partition("/")[2]:i for i in z.infolist() if not i.is_dir()}
                files=plain_files(dist,root)
                if set(entries)!={p.relative_to(dist).as_posix() for p in files}:
                    continue
                for path in files:
                    with z.open(entries[path.relative_to(dist).as_posix()]) as f:
                        if hashlib.file_digest(f,"sha256").hexdigest()!=sha(path):
                            break
                else:
                    plan.append((dist,root,"all files verified against Downloads/"+archive.relative_to(DOWNLOADS).as_posix()))
    rows=[]
    for path,owner,why in plan:
        files=plain_files(path,owner)
        rows.append(dict(root="TEMP/"+owner.name,path=path.relative_to(owner).as_posix(),reason=why,
                         logical_bytes=sum(p.stat().st_size for p in files),files=len(files)))
        if apply:
            shutil.rmtree(path)
            assert not path.exists()
        output.write_text(json.dumps(dict(entries=rows,applied=apply),indent=2)+"\n","utf8")
    summary=dict(entries=rows,applied=apply,logical_bytes=sum(r["logical_bytes"] for r in rows),
                 volume_free_delta_bytes=shutil.disk_usage(DOWNLOADS).free-start)
    output.write_text(json.dumps(summary,indent=2)+"\n","utf8")


if __name__=="__main__":
    run(Path(sys.argv[1]),sys.argv[2:]==["--apply"])
