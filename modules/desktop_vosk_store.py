"""Versioned Lab-only STT data; model updates never enter application slots."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from nacl.signing import VerifyKey

from modules.desktop_release import CHANNEL, KEYS
from modules.desktop_slots import bounded, plain, write_json
from modules.desktop_vosk_pins import FILES


def store():
    if CHANNEL != "lab":
        raise ValueError("Lab models only")
    base = plain(Path(os.environ["LOCALAPPDATA"]))
    return plain(plain(base / "SkynetVS-Models") / "lab")


def inventory(record):
    if record == {"builtin": "ru-0.42"}:
        return FILES
    if not isinstance(record, dict) or set(record) != {"payload", "signature"}:
        raise ValueError("Unknown model descriptor")
    raw = base64.b64decode(record["payload"], validate=True)
    VerifyKey(bytes.fromhex(KEYS["lab"])).verify(b"SkynetVS/Lab/Vosk/v1\0" + raw,
                                               bytes.fromhex(record["signature"]))
    files = json.loads(raw)
    if not isinstance(files, dict) or set(files) != set(FILES):
        raise ValueError("Unsupported model layout")
    for size, digest in files.values():
        if type(size) != int or not 0 <= size <= 2**31 or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Invalid model asset")
    if sum(size for size, _ in files.values()) > 6 * 1024**3:
        raise ValueError("Model exceeds disk budget")
    return files


def version(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def verify(folder, files, check=lambda: None):
    plain(folder)
    seen = set()
    for root, dirs, names in folder.walk(on_error=raise_io):
        for name in dirs:
            plain(root / name)
        for name in names:
            path = plain(root / name)
            rel = path.relative_to(folder).as_posix()
            if rel not in files or path.stat().st_size != files[rel][0]:
                raise ValueError("Unexpected model data: " + rel)
            with path.open("rb") as stream:
                digest = hashlib.sha256()
                while block := stream.read(1024*1024):
                    check()
                    digest.update(block)
                if digest.hexdigest() != files[rel][1]:
                    raise ValueError("Modified model data: " + rel)
            seen.add(rel)
    if seen != set(files):
        raise ValueError("Incomplete model")


def raise_io(error):
    raise error


def selected():
    root = store()
    files = inventory(json.loads(bounded(root / "active.json", 32768)))
    folder = root / version(files)
    verify(folder, files)
    return folder


def install(source, descriptor=None, check=lambda: None):
    files_record = {"builtin": "ru-0.42"} if descriptor is None else json.loads(bounded(descriptor, 32768))
    files = inventory(files_record)
    root = store()
    root.mkdir(exist_ok=True, parents=True)
    target = plain(root / version(files))
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=root) as temp:
            stage = Path(temp) / "model"
            for rel, (size, _) in files.items():
                path = plain(source)
                for part in Path(rel).parts:
                    path = plain(path / part)
                if path.stat().st_size != size:
                    raise ValueError("Unexpected source size: " + rel)
                dest = stage / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with path.open("rb") as inp, dest.open("xb") as out:
                    while block := inp.read(1024*1024):
                        check()
                        out.write(block)
            verify(stage, files, check)
            check()
            stage.rename(target)
    else:
        verify(target, files, check)
    check()
    write_json(root / "active.json", files_record)
    return target
