"""Emit canonical, compressed, open observations only into a new file on the lab drive."""
import gzip
import json
import sys
from pathlib import Path
from hashlib import sha256


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8") + b"\n"


def save(data):
    dest = Path(sys.argv[1]).resolve()
    if not dest.is_relative_to(Path(r"D:\SkynetVS-Lab").resolve()) or not dest.name.endswith(".json.gz"):
        raise ValueError("use a new .json.gz file on the lab drive")
    raw = encode(data)
    with dest.open("xb") as f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as archive:
            archive.write(raw)
    print(sha256(raw).hexdigest(), "uncompressed", len(raw))
    print(json.dumps(data["summary"], ensure_ascii=False))
