"""Canonical byte encoding for I14. Outputs must be fresh."""
import gzip
import json
from hashlib import sha256
from pathlib import Path


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


def save(path, value):
    data = encode(value)
    with Path(path).open("xb") as out:
        out.write(data)
    return sha256(data).hexdigest()


def write_gz(path, raw):
    path = Path(path)
    with path.open("xb") as out:
        with gzip.GzipFile(filename="", fileobj=out, mode="wb",
                           mtime=0, compresslevel=6) as stream:
            stream.write(raw)
    return dict(name=path.name, bytes=path.stat().st_size, raw_bytes=len(raw),
                sha256=sha256(path.read_bytes()).hexdigest(),
                raw_sha256=sha256(raw).hexdigest())
