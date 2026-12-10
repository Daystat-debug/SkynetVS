"""Package a clean onedir build and verify ZIP members against the actual distribution."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import sys
from zipfile import ZipFile, ZIP_DEFLATED

def sha(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()

def digest(path):
    with path.open("rb") as stream:
        return sha(stream)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("src", "app", "prior", "delivery"):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    sys.path.insert(0, str(a.src.resolve()))
    from modules.desktop_slots import members
    from modules.desktop_updates import LIMIT
    prior_digest = digest(a.prior)
    assert prior_digest == "2a803a9f2385f116161caa9b2361c25c6932fded825fec5010876a0c06009923"
    archive = a.delivery / "SkynetVS-Desktop-Lab-0.8.9.zip"
    table = {}
    with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(a.app.rglob("*")):
            if path.is_file():
                name = path.relative_to(a.app).as_posix()
                z.write(path, "SkynetVS/" + name)
                table[name] = dict(size=path.stat().st_size, sha256=digest(path))
    with ZipFile(archive) as z:
        verified = members(z)
        assert set(verified) == set(table)
        for name, info in verified.items():
            with z.open(info) as stream:
                assert (info.file_size, sha(stream)) == (table[name]["size"], table[name]["sha256"])
    assert archive.stat().st_size <= LIMIT
    target = digest(archive)
    sidecar = a.delivery / f"{target}-{prior_digest}.delta"
    generate = runpy.run_path(str(a.src/"server/desktop_updates/make_delta.py"))["generate"]
    reused = generate(a.prior, archive, sidecar)
    inventory = gzip.compress(json.dumps(table,sort_keys=True,indent=2).encode(),mtime=0)
    (a.delivery/"files.json.gz").write_bytes(inventory)
    report = dict(zip=archive.name, bytes=archive.stat().st_size, sha256=target, members=len(table),
                  uncompressed=sum(row["size"] for row in table.values()),
                  exe_sha256=table["SkynetVS.exe"]["sha256"], base_sha256=prior_digest,
                  delta=sidecar.name, delta_bytes=sidecar.stat().st_size, delta_sha256=digest(sidecar),
                  reused_compressed_bytes=reused, files_sha256=hashlib.sha256(inventory).hexdigest(),
                  build=json.loads((a.app/"_internal/desktop-build.json").read_bytes()))
    (a.delivery/"delivery.json").write_text(json.dumps(report,indent=2), "utf8")
    print(json.dumps(report,indent=2))
