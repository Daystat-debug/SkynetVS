"""Prepare a fresh catalog only after receiving an independent, signed Lab decision."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE=Path(__file__).resolve().parent


def stage(source, archive, decision, destination):
    sys.path.insert(0,str(source.resolve()))
    from modules.desktop_release import CHANNEL, KEYS
    from modules.desktop_updates import verify
    if CHANNEL != "lab" or KEYS["lab"] != "dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97":
        raise ValueError("Expected accepted Lab verifier")
    raw=decision.read_bytes()
    rel=verify(raw,"lab")
    delivery=json.loads((HERE/"delivery.json").read_bytes())
    if (rel.version,rel.digest,rel.size,rel.tree) != (
            delivery["version"],delivery["sha256"],delivery["bytes"],delivery["source_tree"]):
        raise ValueError("Independent decision covers a different package")
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        catalog=Path(tmp)/"catalog"
        lane=catalog/"lab"
        lane.mkdir(parents=True)
        package=lane/"package.zip"
        shutil.copyfile(archive,package)
        with package.open("rb") as f:
            if package.stat().st_size!=rel.size or hashlib.file_digest(f,"sha256").hexdigest()!=rel.digest:
                raise ValueError("Package integrity failure")
        (lane/"release.json").write_bytes(raw)
        catalog.rename(destination)


if __name__=="__main__":
    stage(*(Path(p).resolve() for p in sys.argv[1:]))
