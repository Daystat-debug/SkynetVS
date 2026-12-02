"""Extract only the candidate recorded in delivery.json, through the actual slot installer."""
import hashlib
import json
from pathlib import Path
import sys
import time
from zipfile import ZipFile

if __name__=="__main__":
    src, archive, dest = (Path(s).resolve() for s in sys.argv[1:])
    sys.path.insert(0,str(src))
    from modules.desktop_slots import inspect_archive
    from modules.desktop_updates import Release
    meta=json.loads(Path(__file__).with_name("delivery.json").read_bytes())
    with archive.open("rb") as f:
        assert hashlib.file_digest(f,"sha256").hexdigest()==meta["sha256"]
    assert archive.stat().st_size==meta["bytes"]
    with ZipFile(archive) as z:
        assert len(z.infolist())==meta["files"]
        assert not any("model_large" in n or n.endswith("G.carpa") for n in z.namelist())
    dest.mkdir(parents=True,exist_ok=False)
    release=Release(meta["version"],meta["sha256"],meta["bytes"],int(time.time())+3600,meta["source_tree"])
    inspect_archive(archive,dest,release,extract=True)
    with (dest/"SkynetVS.exe").open("rb") as f:
        assert hashlib.file_digest(f,"sha256").hexdigest()==meta["exe_sha256"]
