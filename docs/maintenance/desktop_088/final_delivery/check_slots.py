"""Independently verify both installed slots against their exact delivery archives."""
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

bench, old, target, out = map(Path, sys.argv[1:])
receipt=json.loads((out/"delivery.json").read_bytes())
results=json.loads((bench/"results.json").read_bytes())
store=bench/"SkynetVS-Packages/lab"
root=next(store.glob("*/manager.jsonl")).parent
events=[json.loads(line) for line in (root/"manager.jsonl").read_bytes().splitlines()]


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


state={"active":receipt["sha256"], "previous":receipt["base_sha256"]}
assert results["activation"]==state
report={}
for archive, key in [(old,"previous"), (target,"active")]:
    digest=sha(archive)
    assert digest==state[key]
    app=root/digest[:20]/"app"
    with ZipFile(archive) as z:
        assert sha(app/"SkynetVS.exe")==hashlib.sha256(z.read("SkynetVS/SkynetVS.exe")).hexdigest()
    assert any(e.get("slot")==digest and e["event"]=="runtime_ready" for e in events)
    report[key]=dict(package=digest,exe_sha256=sha(app/"SkynetVS.exe"),slot=app.parent.name,ready=True)
rows=results["087_to_088"]["response_bodies"]
assert rows[-1]=={"path":receipt["delta"],"bytes":receipt["delta_bytes"]}
assert all(x["path"]=="release.json" for x in rows[:-1])
rebuilt=next(p for p in (store/"downloads").glob("*.zip") if sha(p)==state["active"])
report["reconstructed_zip"]=dict(bytes=rebuilt.stat().st_size,sha256=sha(rebuilt))
report["http_body_bytes"]=sum(x["bytes"] for x in rows)
(out/"slots.json").write_text(json.dumps(report,indent=2),"utf8")
