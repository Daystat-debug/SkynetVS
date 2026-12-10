"""Historical diagnostics only. Compare the published 0.53 reading and proof with A and empty C."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import probe

ARCHIVE = HERE.parents[1]/"docs/maintenance/core_53/independent"
ARCHIVE_SHA = "5cbcb1bde9d3f8aa291213dd6cff43b71cb06a0b94c8b4ead5937ebf6b77f138"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stand", type=Path)
    root = parser.parse_args().stand.resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in root.parents:
        raise ValueError("stand on D:")
    root.mkdir(parents=True, exist_ok=False)
    tmp = root/"tmp"
    tmp.mkdir()
    os.environ.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), LOCALAPPDATA=str(tmp))
    path = ARCHIVE/"Core53-independent-input.zip"
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVE_SHA:
        raise ValueError("archive mismatch")
    db = root/"corpus.git"
    subprocess.run(["git","init","-q","--bare",str(db)], check=True)
    records = {}
    def compare(label, task, reply, old):
        expected = {key:old[key] for key in ("reading","proof")}
        for mode in ("A","C0"):
            output = probe.execute(task,mode,[],reply)
            actual = {key:output[key] for key in expected}
            if expected != actual:
                raise ValueError((label,mode))
            records[label+"/"+mode] = hashlib.sha256(probe.core53.encode(actual)).hexdigest()

    with zipfile.ZipFile(path) as z:
        bundle = root/"snapshot.bundle"
        bundle.write_bytes(z.read("snapshot.bundle"))
        subprocess.run(["git","-C",str(db),"bundle","unbundle",str(bundle)], check=True, capture_output=True)
        os.environ["GIT_DIR"] = str(db)
        for n in range(1,33):
            ident = f"Q{n:02}"
            task = json.loads(z.read(f"tasks/{ident}.json"))
            trials = [("independent", None)]
            if ident in ("Q11","Q24"):
                trials.append(("reply",z.read(f"replies/{ident}.txt").decode()))
            for suffix, reply in trials:
                label = ident+"-"+suffix
                old = probe.read(ARCHIVE/f"results/run-1/{label}.stdout")
                compare(label, task, reply, old)
    historical = json.loads(gzip.decompress((ARCHIVE.parent/"open.json.gz").read_bytes()))
    for label, item in historical["regression"].items():
        compare(label, item["task"], None, item["independent"])
    (root/"regression.json").write_bytes(probe.core53.encode(dict(
        archive_sha256=ARCHIVE_SHA, matched_reading_and_proof=records))+b"\n")
    print(len(records),"matched historical reading/proof pairs")


if __name__ == "__main__":
    main()
