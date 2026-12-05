"""Create the flat onedir-zip delivery, then re-read it with the unchanged slot verifier."""
import hashlib
import json
from pathlib import Path
import sys
import time
from zipfile import ZipFile, ZIP_DEFLATED

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

if __name__ == "__main__":
    source, app, target, output = map(Path, sys.argv[1:])
    sys.path.insert(0, str(source.resolve()))
    from modules.desktop_slots import inspect_archive
    from modules.desktop_updates import Release, LIMIT
    with ZipFile(target, "x", ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(app.rglob("*")):
            if path.is_file():
                archive.write(path, "SkynetVS/" + path.relative_to(app).as_posix())
    build=json.loads((app/"_internal/desktop-build.json").read_bytes())
    size=target.stat().st_size
    assert 0 < size <= LIMIT
    rel=Release(build["version"].removeprefix("Desktop Preview "),sha(target),size,int(time.time())+3600,build["tree"])
    inspect_archive(target,app,rel,extract=False)
    with ZipFile(target) as z:
        count=len(z.infolist())
    output.write_text(json.dumps(dict(channel="lab",version=rel.version,sha256=rel.digest,bytes=size,
        source_commit=build["commit"],source_tree=build["tree"],exe_sha256=sha(app/"SkynetVS.exe"),
        zip=target.name,files=count,limit=LIMIT),indent=2)+"\n","utf8")
