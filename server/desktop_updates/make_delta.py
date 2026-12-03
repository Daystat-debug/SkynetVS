"""Produce an optional sidecar from two exact ZIPs, preserving target bytes verbatim."""
import argparse
import hashlib
from pathlib import Path
import struct
from zipfile import ZipFile

MAGIC = b"SKYZIP1\0"
RECORD = struct.Struct("<BII")
LIMIT = 256 << 20


def segments(stream):
    result = {}
    with ZipFile(stream) as archive:
        infos = archive.infolist()
        if len(infos) > 4096:
            raise ValueError("Too many files")
        for info in infos:
            stream.seek(info.header_offset)
            header = stream.read(30)
            if header[:4] != b"PK\x03\x04":
                raise ValueError("Unsupported ZIP header")
            name, extra = struct.unpack_from("<HH", header, 26)
            start = info.header_offset + 30 + name + extra
            stream.seek(start)
            remaining = info.compress_size
            digest = hashlib.sha256()
            while remaining:
                chunk = stream.read(min(remaining, 1 << 20))
                if not chunk:
                    raise ValueError("Truncated ZIP")
                digest.update(chunk)
                remaining -= len(chunk)
            result[info.filename] = start, info.compress_size, digest.digest()
    return result


def generate(old, new, dest):
    if max(old.stat().st_size, new.stat().st_size) > LIMIT:
        raise ValueError("Package exceeds desktop limit")
    with old.open("rb") as a, new.open("rb") as b:
        base = segments(a)
        target = segments(b)
        cursor = reused = 0
        with dest.open("xb") as out:
            out.write(MAGIC)
            def literal(end):
                nonlocal cursor
                if end > cursor:
                    out.write(RECORD.pack(0, 0, end - cursor))
                    b.seek(cursor)
                    while cursor < end:
                        chunk = b.read(min(end - cursor, 1 << 20))
                        if not chunk:
                            raise ValueError("Short target")
                        out.write(chunk)
                        cursor += len(chunk)
            for name, (start, size, digest) in sorted(target.items(), key=lambda item: item[1][0]):
                source = base.get(name)
                if size > 2 * RECORD.size and source and source[1:] == (size, digest):
                    literal(start)
                    out.write(RECORD.pack(1, source[0], size))
                    cursor += size
                    reused += size
            literal(new.stat().st_size)
    return reused


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "target", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(generate(args.base, args.target, args.output), "compressed bytes reused")

