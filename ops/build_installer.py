"""Build deterministic single-file native installer SkynetVS-Setup-<VERSION>.exe from verified SkynetVS.zip."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
for _rel in ("ops", "src"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from media import INSTALLER_STUB_SHA256, compile_installer_host
import package as ops_package
from skynet.lab_release import CHANNEL as RELEASE_CHANNEL, VERSION as RELEASE_VERSION
from skynet.profile import check
from slots import local
from vault import LAB, freeze, sha

COMPRESS_ALGORITHM_LZMS = 5
BLOCK_RAW_SIZE = 8 * 1024 * 1024  # 8 MiB raw blocks -> smooth progress and < 48 MiB RAM
PAYLOAD_MAGIC = 0x31505950  # "PYP1"
TRAILER_MAGIC = b"SKYNSETUP1"
TRAILER_END = b"ENDSETUP"
TRAILER_FORMAT_VERSION = 1

PAYLOAD_HEADER_STRUCT = struct.Struct("<IIII")
BLOCK_HEADER_STRUCT = struct.Struct("<II")
FILE_ENTRY_STRUCT = struct.Struct("<HQ")
TRAILER_STRUCT = struct.Struct("<10sHIQQQ32s32s16s8s")
assert TRAILER_STRUCT.size == 128


class _CabinetLzmsCompressor:
    """Thin ctypes wrapper over Windows Cabinet.dll CreateCompressor/Compress (LZMS)."""

    def __init__(self) -> None:
        self._cab = ctypes.WinDLL("Cabinet", use_last_error=True)
        self._cab.CreateCompressor.argtypes = [wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        self._cab.CreateCompressor.restype = wintypes.BOOL
        self._cab.Compress.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        self._cab.Compress.restype = wintypes.BOOL
        self._cab.CloseCompressor.argtypes = [ctypes.c_void_p]
        self._cab.CloseCompressor.restype = wintypes.BOOL
        self._handle = ctypes.c_void_p()
        if not self._cab.CreateCompressor(COMPRESS_ALGORITHM_LZMS, None, ctypes.byref(self._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def compress(self, raw: bytes | bytearray | memoryview) -> bytes:
        mv = memoryview(raw)
        src_len = len(mv)
        check(src_len > 0, "empty block")
        src_buf = (ctypes.c_char * src_len).from_buffer_copy(mv)
        out_cap = ctypes.c_size_t(0)
        # First query required output buffer size (ERROR_INSUFFICIENT_BUFFER = 122).
        ctypes.set_last_error(0)
        ok = self._cab.Compress(self._handle, src_buf, src_len, None, 0, ctypes.byref(out_cap))
        if not ok:
            err = ctypes.get_last_error()
            if err != 122 or out_cap.value == 0:
                raise ctypes.WinError(err)
        dst_buf = ctypes.create_string_buffer(out_cap.value)
        written = ctypes.c_size_t(0)
        if not self._cab.Compress(self._handle, src_buf, src_len, dst_buf, out_cap.value, ctypes.byref(written)):
            raise ctypes.WinError(ctypes.get_last_error())
        check(written.value > 0, "empty compressed output")
        return dst_buf.raw[: written.value]

    def close(self) -> None:
        if self._handle:
            self._cab.CloseCompressor(self._handle)
            self._handle = ctypes.c_void_p()

    def __enter__(self) -> _CabinetLzmsCompressor:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def build_installer(stand: Path, build_dir: str, pin: str) -> dict:
    stand = Path(stand).resolve(strict=True)
    check(stand.is_relative_to(LAB) and local(stand) == stand, "stand must be inside D:/SkynetVS-Lab")
    work = local(stand / build_dir)
    check(work.is_dir() and work.parent == stand, "build directory not found")

    # 1. Cryptographically verify SkynetVS.zip and manifest against the external pin FIRST.
    doc = ops_package.verify(work, pin)
    zip_path = local(work / "SkynetVS.zip")
    zip_size = zip_path.stat().st_size
    zip_sha = doc["zip"]
    check(sha(zip_path) == zip_sha, "zip digest mismatch")

    # 2. Extract and validate release version from _internal/desktop-build.json inside verified ZIP.
    with zipfile.ZipFile(zip_path, "r") as z:
        names = z.namelist()
        prefix = "SkynetVS/" if names and all(n.startswith("SkynetVS/") for n in names) else ""
        receipt_bytes = z.read(prefix + "_internal/desktop-build.json")
        receipt = json.loads(receipt_bytes)
        expected_ver = f"Desktop Preview {RELEASE_VERSION}"
        check(
            receipt.get("version") == expected_ver and receipt.get("channel") == RELEASE_CHANNEL,
            f"zip receipt mismatch: {receipt.get('version')} / {receipt.get('channel')}",
        )
        rel_paths = sorted(doc["files"].keys())
        file_count = len(rel_paths)
        check(2 <= file_count <= 4096, "invalid file count")
        unpacked_bytes = 4
        for rel in rel_paths:
            rel_utf8 = rel.encode("utf-8")
            info = z.getinfo(prefix + rel)
            unpacked_bytes += FILE_ENTRY_STRUCT.size + len(rel_utf8) + info.file_size
        block_count = (unpacked_bytes + BLOCK_RAW_SIZE - 1) // BLOCK_RAW_SIZE
        check(1 <= block_count <= 4096, "invalid block count")

    # 3. Compile & verify deterministic native C++17 stub (installer_host.exe).
    tmp_parent = stand / "tmp"
    tmp_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmp_parent, prefix="inst-stub-") as stub_tmp:
        stub_exe = compile_installer_host(Path(stub_tmp))
        stub_bytes = stub_exe.read_bytes()
        stub_sha = hashlib.sha256(stub_bytes).hexdigest()
        check(
            stub_sha == INSTALLER_STUB_SHA256,
            f"installer stub sha256 drift: got {stub_sha}, expected {INSTALLER_STUB_SHA256}",
        )
    stub_size = len(stub_bytes)

    # 4. Pack verified ZIP members into LZMS-compressed SKYNSETUP1 single-file executable.
    exe_name = f"SkynetVS-Setup-{RELEASE_VERSION}.exe"
    final_exe = work / exe_name
    tmp_exe = work / f".{exe_name}.{os.getpid()}.tmp"
    payload_hasher = hashlib.sha256()
    payload_size = 0
    written_blocks = 0
    raw_accum = bytearray()

    def _flush_block(comp: _CabinetLzmsCompressor, out_f) -> None:
        nonlocal payload_size, written_blocks
        if not raw_accum:
            return
        raw_len = len(raw_accum)
        comp_bytes = comp.compress(raw_accum)
        blk_hdr = BLOCK_HEADER_STRUCT.pack(raw_len, len(comp_bytes))
        out_f.write(blk_hdr)
        out_f.write(comp_bytes)
        payload_hasher.update(blk_hdr)
        payload_hasher.update(comp_bytes)
        payload_size += len(blk_hdr) + len(comp_bytes)
        written_blocks += 1
        raw_accum.clear()

    def _feed_bytes(chunk: bytes, comp: _CabinetLzmsCompressor, out_f) -> None:
        view = memoryview(chunk)
        pos = 0
        total = len(view)
        while pos < total:
            space = BLOCK_RAW_SIZE - len(raw_accum)
            take = min(space, total - pos)
            raw_accum.extend(view[pos : pos + take])
            pos += take
            if len(raw_accum) == BLOCK_RAW_SIZE:
                _flush_block(comp, out_f)

    try:
        with tmp_exe.open("wb") as out_f, _CabinetLzmsCompressor() as comp, zipfile.ZipFile(zip_path, "r") as z:
            out_f.write(stub_bytes)
            p_hdr = PAYLOAD_HEADER_STRUCT.pack(PAYLOAD_MAGIC, block_count, BLOCK_RAW_SIZE, 0)
            out_f.write(p_hdr)
            payload_hasher.update(p_hdr)
            payload_size += len(p_hdr)

            _feed_bytes(struct.pack("<I", file_count), comp, out_f)
            for rel in rel_paths:
                rel_utf8 = rel.encode("utf-8")
                member_data = z.read(prefix + rel)
                check(
                    hashlib.sha256(member_data).hexdigest() == doc["files"][rel],
                    f"member hash drift during packing: {rel}",
                )
                _feed_bytes(FILE_ENTRY_STRUCT.pack(len(rel_utf8), len(member_data)), comp, out_f)
                _feed_bytes(rel_utf8, comp, out_f)
                _feed_bytes(member_data, comp, out_f)
            _flush_block(comp, out_f)
            check(written_blocks == block_count, f"block count mismatch: {written_blocks} != {block_count}")

            ver_bytes = RELEASE_VERSION.encode("ascii")
            check(len(ver_bytes) < 32, "version too long")
            ver_padded = ver_bytes + b"\x00" * (32 - len(ver_bytes))
            payload_digest = payload_hasher.digest()
            trailer = TRAILER_STRUCT.pack(
                TRAILER_MAGIC,
                TRAILER_FORMAT_VERSION,
                file_count,
                stub_size,
                payload_size,
                unpacked_bytes,
                ver_padded,
                payload_digest,
                b"\x00" * 16,
                TRAILER_END,
            )
            out_f.write(trailer)
            out_f.flush()
            os.fsync(out_f.fileno())

        os.replace(tmp_exe, final_exe)
    finally:
        tmp_exe.unlink(missing_ok=True)

    # 5. Mandatory self-verification via native --verify-payload (bcrypt SHA-256 + LZMS dry run).
    proc = subprocess.run(
        [str(final_exe), "--verify-payload"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    check(
        proc.returncode == 0 and "VERIFY_OK" in proc.stdout,
        f"self-verify failed rc={proc.returncode} stdout={proc.stdout!r} stderr={proc.stderr!r}",
    )

    exe_size = final_exe.stat().st_size
    exe_sha = sha(final_exe)
    receipt_doc = {
        "schema": 1,
        "format": "SKYNSETUP1",
        "channel": RELEASE_CHANNEL,
        "version": RELEASE_VERSION,
        "exe_name": exe_name,
        "exe_size": exe_size,
        "exe_sha256": exe_sha,
        "stub_sha256": stub_sha,
        "stub_size": stub_size,
        "payload_sha256": payload_hasher.hexdigest(),
        "payload_size": payload_size,
        "unpacked_bytes": unpacked_bytes,
        "block_count": written_blocks,
        "block_raw_size": BLOCK_RAW_SIZE,
        "file_count": file_count,
        "compression_ratio": round(payload_size / max(1, unpacked_bytes), 4),
        "vs_zip_ratio": round(exe_size / max(1, zip_size), 4),
        "source_zip_sha256": zip_sha,
        "source_zip_size": zip_size,
        "verify_payload_rc": proc.returncode,
        "verify_payload_stdout": proc.stdout.strip(),
    }
    receipt_path = work / "installer-receipt.json"
    receipt_path.write_bytes(freeze(receipt_doc))
    print("installer", exe_name, "size", exe_size, "sha256", exe_sha)
    print("receipt", receipt_path)
    return receipt_doc


def main() -> None:
    parser = argparse.ArgumentParser(description="Build SkynetVS-Setup-<VERSION>.exe single-file native installer")
    parser.add_argument("--stand", type=Path, required=True, help="Stand directory under D:/SkynetVS-Lab")
    parser.add_argument("--build-dir", required=True, help="Build folder name inside stand containing SkynetVS.zip")
    parser.add_argument("--pin", required=True, help="SHA-256 fingerprint of test.pub")
    args = parser.parse_args()
    build_installer(args.stand, args.build_dir, args.pin)


if __name__ == "__main__":
    main()
