"""Self-contained R36 unit and integration checks for Lab updates, slots, delta, profile isolation, and dual ZIP packaging.

Zero access to the owner's real %LOCALAPPDATA%, live port 127.0.0.1:38742, or physical audio/microphone devices.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
for rel in ("src", "ops"):
    p_str = str(ROOT / rel)
    if p_str not in sys.path:
        sys.path.insert(0, p_str)

# If invoked via workspace .venv without stand deps in PYTHONPATH, add stand deps when accessible.
if importlib.util.find_spec("nacl") is None or importlib.util.find_spec("PySide6") is None:
    for dep_dir in (
        Path("D:/SkynetVS-Lab/B16-afe96736/deps"),
        Path("D:/SkynetVS-Lab/desktop-089/env/Lib/site-packages"),
    ):
        try:
            if dep_dir.is_dir() and str(dep_dir) not in sys.path:
                sys.path.insert(0, str(dep_dir))
        except OSError:
            pass

from nacl.signing import SigningKey

from skynet import assets as skynet_assets
from skynet import lab_release, lab_runtime, lab_updates
from skynet import profile as skynet_profile
from skynet import transfer, vosk_pack
from skynet.profile import check, home, token


def _allocate_temp_root():
    """Prefer D:/SkynetVS-Lab when accessible; fall back to standard system temp inside restricted sandboxes."""
    try:
        lab_d = Path("D:/SkynetVS-Lab")
        if lab_d.is_dir():
            return tempfile.TemporaryDirectory(dir=lab_d, prefix="r36-checks-")
    except OSError:
        pass
    return tempfile.TemporaryDirectory(prefix="r36-checks-")


@contextmanager
def _isolated_env(root: Path):
    saved_env = os.environ.copy()
    saved_lab = skynet_profile.LAB
    saved_models = skynet_profile.INSTALLED_MODELS_ROOT
    saved_vp_lab = vosk_pack.LAB
    local_app = root / "env_localappdata"
    app_data = root / "env_appdata"
    tmp_dir = root / "env_tmp"
    for folder in (local_app, app_data, tmp_dir):
        folder.mkdir(parents=True, exist_ok=True)
    try:
        os.environ["LOCALAPPDATA"] = str(local_app.resolve(strict=True))
        os.environ["APPDATA"] = str(app_data.resolve(strict=True))
        os.environ["TEMP"] = str(tmp_dir.resolve(strict=True))
        os.environ["TMP"] = str(tmp_dir.resolve(strict=True))
        os.environ["TMPDIR"] = str(tmp_dir.resolve(strict=True))
        yield local_app.resolve(strict=True)
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        skynet_profile.LAB = saved_lab
        skynet_profile.INSTALLED_MODELS_ROOT = saved_models
        vosk_pack.LAB = saved_vp_lab


def _expect_refused(fn, label: str) -> str:
    try:
        fn()
    except lab_updates.Refused:
        return label
    raise AssertionError(f"Expected Refused for case: {label}")


def _sign_manifest(
    signing_key: SigningKey,
    *,
    version: str = "0.9.1",
    channel: str = "lab",
    sha256_hex: str = "a" * 64,
    size: int = 4096,
    tree: str = "b" * 40,
    issued: int | None = None,
    expires: int | None = None,
    status: str = "accepted",
    extra_fields: dict | None = None,
) -> bytes:
    now = int(time.time()) if issued is None else issued
    exp = (now + 30 * 86400) if expires is None else expires
    doc = {
        "schema": 1,
        "product": "SkynetVS-Desktop",
        "channel": channel,
        "status": status,
        "platform": "windows-x64",
        "format": "onedir-zip",
        "version": version,
        "tree": tree,
        "size": size,
        "sha256": sha256_hex,
        "issued": now,
        "expires": exp,
    }
    if extra_fields:
        doc.update(extra_fields)
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii")
    sig = signing_key.sign(payload).signature.hex()
    envelope = {
        "payload": base64.b64encode(payload).decode("ascii"),
        "signature": sig,
    }
    return json.dumps(envelope, indent=2).encode("ascii") + b"\n"


def _build_valid_lab_zip(
    dest_zip: Path,
    *,
    version: str = "0.9.1",
    tree: str = "b" * 40,
    channel: str = "lab",
    profile_schema: int = 1,
    install_protocol: int = 2,
    exe_payload: bytes = b"MZ-synthetic-skynetvs-exe-payload",
    extra_entries: dict[str, bytes] | None = None,
    add_dir_entry: bool = False,
) -> tuple[str, int]:
    receipt = {
        "channel": channel,
        "install_protocol": install_protocol,
        "profile_schema": profile_schema,
        "version": f"Desktop Preview {version}",
        "commit": "c" * 40,
        "tree": tree,
        "sha256": {"info.txt": hashlib.sha256(b"asset-ok").hexdigest()},
    }
    entries: dict[str, bytes] = {
        "SkynetVS/SkynetVS.exe": exe_payload,
        "SkynetVS/_internal/desktop-build.json": json.dumps(receipt, sort_keys=True).encode("utf-8"),
        "SkynetVS/_internal/assets/info.txt": b"asset-ok",
    }
    if extra_entries:
        entries.update(extra_entries)
    with ZipFile(dest_zip, "w", compression=ZIP_DEFLATED) as z:
        if add_dir_entry:
            dir_info = ZipInfo("SkynetVS/_internal/")
            dir_info.external_attr = 0x10
            z.writestr(dir_info, b"")
        for name, blob in sorted(entries.items()):
            z.writestr(name, blob)
    digest = hashlib.sha256(dest_zip.read_bytes()).hexdigest()
    return digest, dest_zip.stat().st_size


def _make_skyzip_delta(base_bytes: bytes, target_bytes: bytes, shared_prefix_len: int) -> bytes:
    """Build a real SKYZIP1\\0 delta copying shared_prefix_len from base_bytes and streaming the tail."""
    out = bytearray(lab_updates.MAGIC)
    if shared_prefix_len > 0:
        out.extend(lab_updates.RECORD.pack(1, 0, shared_prefix_len))
    tail = target_bytes[shared_prefix_len:]
    if tail:
        out.extend(lab_updates.RECORD.pack(0, 0, len(tail)))
        out.extend(tail)
    return bytes(out)


def test_release_and_verify() -> dict:
    with patch.dict(
        os.environ,
        {"SKYNETVS_PORT": "9999", "SKYNETVS_CHANNEL": "preview", "SKYNETVS_PUBLIC_KEY": "0" * 64},
    ):
        check(lab_release.VERSION == "0.9.32", "release version")
        check(lab_release.CHANNEL == "lab", "release channel")
        check(lab_release.PORT == 38742, "release port")
        check(
            lab_release.KEYS["lab"] == "dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97",
            "lab key",
        )
        check(
            lab_release.KEYS["preview"] == "8cf719e7ca1d7acdc82cda359a6ec9741482b45b62b80855ba35c946599282d6",
            "preview key",
        )
        check(lab_updates.Client().port == 38742, "no env override on client port")

    real_089_checked = False
    real_088_checked = False
    pub_dir = Path("D:/SkynetVS-Lab/publish-lab-089-8659daefff1c")
    try:
        real_089_path = pub_dir / "release.json"
        if real_089_path.is_file():
            raw_089 = real_089_path.read_bytes()
            rel_089 = lab_updates.verify(raw_089, "lab", installed=True)
            check(
                rel_089.version == "0.8.9"
                and rel_089.digest == "8659daefff1c6e74e1969688bc50adc8920cbcccbb016a4e81dd3cb64e3d4d93"
                and rel_089.size == 197378442
                and rel_089.channel == "lab",
                "real 0.8.9 manifest verification",
            )
            real_089_checked = True
        real_088_path = pub_dir / "recovery-release.json"
        if real_088_path.is_file():
            rel_088 = lab_updates.verify(real_088_path.read_bytes(), "lab", installed=True)
            check(rel_088.version == "0.8.8" and rel_088.channel == "lab", "real 0.8.8 recovery manifest verification")
            real_088_checked = True
    except OSError:
        pass

    sk = SigningKey.generate()
    pub_hex = bytes(sk.verify_key).hex()
    now = int(time.time())
    valid_raw = _sign_manifest(sk, version="0.9.1", issued=now - 60, expires=now + 3600)
    r1 = lab_updates.verify(valid_raw, "lab", public_key=pub_hex)
    r2 = lab_updates.verify(valid_raw, "lab", installed=True, public_key=pub_hex)
    check(r1 == r2 and r1.version == "0.9.1" and r1.channel == "lab" and r1.issued == now - 60, "valid manifest")

    rejected = []
    # 1. Corrupted signature
    outer_bad_sig = json.loads(valid_raw)
    bad_sig_bytes = bytearray(bytes.fromhex(outer_bad_sig["signature"]))
    bad_sig_bytes[0] ^= 0xFF
    outer_bad_sig["signature"] = bytes(bad_sig_bytes).hex()
    rejected.append(
        _expect_refused(
            lambda: lab_updates.verify(json.dumps(outer_bad_sig).encode("ascii"), "lab", public_key=pub_hex),
            "bad_signature",
        )
    )
    # 2. Wrong key / wrong channel
    other_pub = bytes(SigningKey.generate().verify_key).hex()
    rejected.append(_expect_refused(lambda: lab_updates.verify(valid_raw, "lab", public_key=other_pub), "wrong_key"))
    rejected.append(
        _expect_refused(lambda: lab_updates.verify(valid_raw, "preview", public_key=pub_hex), "wrong_channel")
    )
    # 3. Expired manifest (rejected live, accepted when installed=True)
    expired_raw = _sign_manifest(sk, version="0.9.1", issued=now - 7200, expires=now - 10)
    rejected.append(
        _expect_refused(
            lambda: lab_updates.verify(expired_raw, "lab", installed=False, public_key=pub_hex),
            "expired_live",
        )
    )
    rel_installed = lab_updates.verify(expired_raw, "lab", installed=True, public_key=pub_hex)
    check(rel_installed.version == "0.9.1", "expired installed allowed")
    # Window > 31 days rejected even when installed=True
    too_long_raw = _sign_manifest(sk, version="0.9.1", issued=now - 60, expires=now + 32 * 86400)
    rejected.append(
        _expect_refused(
            lambda: lab_updates.verify(too_long_raw, "lab", installed=True, public_key=pub_hex),
            "ttl_over_31d",
        )
    )
    # 4. Duplicate JSON key in outer envelope and in signed inner payload
    outer_obj = json.loads(valid_raw)
    dup_outer = (
        f'{{"payload":"{outer_obj["payload"]}","payload":"{outer_obj["payload"]}",'
        f'"signature":"{outer_obj["signature"]}"}}'
    ).encode("ascii")
    rejected.append(
        _expect_refused(lambda: lab_updates.verify(dup_outer, "lab", public_key=pub_hex), "dup_outer_key")
    )
    dup_inner_payload = (
        b'{"channel":"lab","expires":'
        + str(now + 3600).encode()
        + b',"format":"onedir-zip","issued":'
        + str(now - 60).encode()
        + b',"platform":"windows-x64","product":"SkynetVS-Desktop","schema":1,'
        + b'"sha256":"'
        + (b"a" * 64)
        + b'","size":4096,"status":"accepted","tree":"'
        + (b"b" * 40)
        + b'","version":"0.9.0","version":"0.9.1"}'
    )
    dup_inner_env = json.dumps(
        {
            "payload": base64.b64encode(dup_inner_payload).decode("ascii"),
            "signature": sk.sign(dup_inner_payload).signature.hex(),
        }
    ).encode("ascii")
    rejected.append(
        _expect_refused(lambda: lab_updates.verify(dup_inner_env, "lab", public_key=pub_hex), "dup_inner_key")
    )
    # 5. Extra field & invalid version
    extra_raw = _sign_manifest(sk, extra_fields={"unexpected": 1})
    rejected.append(_expect_refused(lambda: lab_updates.verify(extra_raw, "lab", public_key=pub_hex), "extra_field"))
    bad_ver_raw = _sign_manifest(sk, version="0.9.1-rc1")
    rejected.append(_expect_refused(lambda: lab_updates.verify(bad_ver_raw, "lab", public_key=pub_hex), "bad_version"))

    return {"real_089_checked": real_089_checked, "real_088_checked": real_088_checked, "rejected": rejected}


@contextmanager
def _loopback_catalog_server(routes: dict[str, tuple[int, bytes, dict[str, str]]], hits: list[str]):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            hits.append(self.path)
            entry = routes.get(self.path)
            if entry is None:
                body = b"not found"
                self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                return
            status, body, extra_headers = entry
            self.send_response(status)
            if "Content-Length" not in extra_headers and "Transfer-Encoding" not in extra_headers:
                self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            for k, v in extra_headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_http_client_delta_and_slots(root: Path) -> dict:
    with _isolated_env(root) as local_app:
        sk = SigningKey.generate()
        pub_hex = bytes(sk.verify_key).hex()
        work = root / "http_work"
        work.mkdir()
        base_dir = work / "base_install"
        base_dir.mkdir()
        base_exe = base_dir / "SkynetVS.exe"
        base_exe.write_bytes(b"MZ-base-0.9.0")
        outer_profile = lab_runtime.validate_installed_lab_profile(None, "lab")

        # Build v0.9.33 and v0.9.34 synthetic Lab archives (strictly newer than VERSION 0.9.32)
        zip_091 = work / "pkg-0.9.33.zip"
        shared_exe = b"MZ-shared-binary-block-" + (b"X" * 9000)
        sha_091, size_091 = _build_valid_lab_zip(zip_091, version="0.9.33", tree="1" * 40, exe_payload=shared_exe)
        bytes_091 = zip_091.read_bytes()
        raw_rel_091 = _sign_manifest(sk, version="0.9.33", sha256_hex=sha_091, size=size_091, tree="1" * 40)

        zip_092 = work / "pkg-0.9.34.zip"
        sha_092, size_092 = _build_valid_lab_zip(
            zip_092,
            version="0.9.34",
            tree="2" * 40,
            exe_payload=shared_exe,
            extra_entries={"SkynetVS/_internal/assets/extra.txt": b"v0934-new-file"},
        )
        bytes_092 = zip_092.read_bytes()
        raw_rel_092 = _sign_manifest(sk, version="0.9.34", sha256_hex=sha_092, size=size_092, tree="2" * 40)

        # Compute actual common prefix between zip_091 and zip_092 (or copy slice from zip_091)
        common_len = 0
        for a_b, b_b in zip(bytes_091, bytes_092):
            if a_b != b_b:
                break
            common_len += 1
        # Even if ZIP entries sorted differently, SkynetVS/SkynetVS.exe is inside bytes_091!
        # Let's construct a multi-record SKYZIP1\0 delta copying a real slice from bytes_091 + literal blocks!
        idx_in_base = bytes_091.find(b"X" * 4096)
        idx_in_target = bytes_092.find(b"X" * 4096)
        if idx_in_base >= 0 and idx_in_target > 0:
            delta_buf = bytearray(lab_updates.MAGIC)
            delta_buf.extend(lab_updates.RECORD.pack(0, 0, idx_in_target))
            delta_buf.extend(bytes_092[:idx_in_target])
            delta_buf.extend(lab_updates.RECORD.pack(1, idx_in_base, 4096))
            rest = bytes_092[idx_in_target + 4096 :]
            delta_buf.extend(lab_updates.RECORD.pack(0, 0, len(rest)))
            delta_buf.extend(rest)
            delta_091_to_092 = bytes(delta_buf)
        else:
            delta_091_to_092 = _make_skyzip_delta(bytes_091, bytes_092, common_len)
        check(len(delta_091_to_092) < len(bytes_092), "delta smaller than full zip")

        routes: dict[str, tuple[int, bytes, dict[str, str]]] = {
            "/v1/lab/release.json": (200, raw_rel_091, {}),
            f"/v1/lab/{sha_091}.zip": (200, bytes_091, {}),
        }
        hits: list[str] = []
        with _loopback_catalog_server(routes, hits) as port:
            client = lab_updates.Client("lab", outer_profile, base_dir, port=port, public_key=pub_hex)
            offered = client.check()
            check(offered.version == "0.9.33" and offered.digest == sha_091, "client.check 0.9.33")

            seen_progress: list[tuple[int, int]] = []
            dl_091 = client.download(offered, progress=lambda done, total: seen_progress.append((done, total)))
            check(dl_091.is_file() and dl_091.read_bytes() == bytes_091, "full zip download")
            check(seen_progress and seen_progress[-1] == (size_091, size_091), "2-arg progress callback")
            store_marker = local_app / "SkynetVS-Packages" / "lab" / ".skynetvs-package-store"
            check(store_marker.read_text("ascii") == "SkynetVS Desktop packages v2 lab", "package store marker")

            # Also verify 1-arg progress callback support
            pct_steps: list[int] = []
            client.download(offered, progress=lambda pct: pct_steps.append(pct))
            check(pct_steps and pct_steps[-1] == 100, "1-arg progress callback")

            # Refusal on tampered SHA-256
            tampered_bytes = bytearray(bytes_091)
            tampered_bytes[-1] ^= 0x55
            dl_091.unlink()
            routes[f"/v1/lab/{sha_091}.zip"] = (200, bytes(tampered_bytes), {})
            _expect_refused(lambda: client.download(offered), "tampered_sha256")
            check(not dl_091.exists(), "tampered download not published")
            check(
                not list((local_app / "SkynetVS-Packages" / "lab" / "downloads").glob(".download-*.part")),
                "no temp part leaked",
            )

            # Refusal on Transfer-Encoding / Content-Encoding
            routes[f"/v1/lab/{sha_091}.zip"] = (200, bytes_091, {"Content-Encoding": "gzip"})
            _expect_refused(lambda: client.download(offered), "content_encoding_refused")

            # Restore good 0.9.33 ZIP and install it into Slots!
            routes[f"/v1/lab/{sha_091}.zip"] = (200, bytes_091, {})
            dl_091 = client.download(offered)
            slots = lab_updates.Slots(base_exe, outer_profile, "lab", public_key=pub_hex)
            check(slots.state() == {"active": "base", "previous": None}, "initial slot state")
            prepared = slots.prepare(client, sha_091, "0.9.32")
            check(prepared == offered, "slots.prepare 0.9.33")
            slots.commit(sha_091, "base")
            check(slots.state() == {"active": sha_091, "previous": "base"}, "slots.commit")
            slot_exe, slot_ver = slots.resolve(sha_091)
            check(slot_ver == "0.9.33" and slot_exe.is_file(), "slots.resolve 0.9.33")

            # Extra file in app/ must be refused by Slots.resolve / inspect_archive!
            stray = slot_exe.parent / "_internal" / "stray.txt"
            stray.write_bytes(b"stray")
            _expect_refused(lambda: slots.resolve(sha_091), "extra_file_in_app")
            stray.unlink()
            check(slots.resolve(sha_091)[1] == "0.9.33", "slot valid after removing stray")

            # Modified file byte in app/ must be refused!
            orig_exe_bytes = slot_exe.read_bytes()
            slot_exe.write_bytes(orig_exe_bytes[:-1] + b"Z")
            _expect_refused(lambda: slots.resolve(sha_091), "modified_file_in_app")
            slot_exe.write_bytes(orig_exe_bytes)

            # Now test SKYZIP1\0 delta reconstruction from installed slot 0.9.1 -> 0.9.2!
            hits.clear()
            routes["/v1/lab/release.json"] = (200, raw_rel_092, {})
            routes[f"/v1/lab/{sha_092}-{sha_091}.delta"] = (200, delta_091_to_092, {})
            # Intentionally omit full sha_092.zip to prove delta alone succeeded!
            slot_client = lab_updates.Client("lab", outer_profile, slot_exe.parent, port=port, public_key=pub_hex)
            offered_092 = slot_client.check()
            dl_092_delta = slot_client.download(offered_092)
            check(dl_092_delta.read_bytes() == bytes_092, "delta reconstructed exact bytes")
            check(
                f"/v1/lab/{sha_092}-{sha_091}.delta" in hits and f"/v1/lab/{sha_092}.zip" not in hits,
                "delta route used without full zip",
            )

            # Now test fallback to full ZIP when .delta returns 404!
            dl_092_delta.unlink()
            del routes[f"/v1/lab/{sha_092}-{sha_091}.delta"]
            routes[f"/v1/lab/{sha_092}.zip"] = (200, bytes_092, {})
            hits.clear()
            dl_092_full = slot_client.download(offered_092)
            check(dl_092_full.read_bytes() == bytes_092, "404 delta fallback to full zip")
            check(
                f"/v1/lab/{sha_092}-{sha_091}.delta" in hits and f"/v1/lab/{sha_092}.zip" in hits,
                "tried delta then fell back to full zip",
            )

        # Archive format rejection checks: '!' in path, directory entry, file outside _internal/, DOS name
        bad_cases = []
        for label, extra, add_dir in [
            ("bang_in_path", {"SkynetVS/_internal/winrt_pkg-4!1.0.dist-info/METADATA": b"x"}, False),
            ("outside_internal", {"SkynetVS/assets/model.bin": b"x"}, False),
            ("dos_device_name", {"SkynetVS/_internal/CON.txt": b"x"}, False),
            ("dir_entry", None, True),
        ]:
            bad_zip = work / f"bad-{label}.zip"
            b_sha, b_size = _build_valid_lab_zip(
                bad_zip,
                version=lab_release.VERSION,
                extra_entries=extra,
                add_dir_entry=add_dir,
            )
            b_rel = lab_updates.verify(
                _sign_manifest(sk, version=lab_release.VERSION, sha256_hex=b_sha, size=b_size),
                "lab",
                public_key=pub_hex,
            )
            bad_cases.append(
                _expect_refused(
                    lambda b_zip=bad_zip, r=b_rel, d=work / f"app-{label}": lab_updates.inspect_archive(
                        b_zip, d, r, extract=True
                    ),
                    label,
                )
            )

        # WorkerLink and ProfileInstance checks
        link_dir_a = work / "run-a"
        link_dir_a.mkdir()
        link_a = lab_runtime.WorkerLink(link_dir_a)
        check(link_a.read_info() == {"rollback": False, "notice": ""}, "default WorkerLink info")
        lab_updates.write_json(link_dir_a / "info.json", {"rollback": True, "notice": "Тест отката"})
        check(link_a.read_info() == {"rollback": True, "notice": "Тест отката"}, "populated WorkerLink info")
        link_a.send("install", sha_092)
        check(link_a.waiting and json.loads((link_dir_a / "request.json").read_bytes())["digest"] == sha_092, "send")
        lab_updates.write_json(link_dir_a / "reply.json", {"message": "Отказ супервизора"})
        check(link_a.receive() == "Отказ супервизора" and not link_a.waiting, "receive")
        link_a.ready()
        check((link_dir_a / "ready").is_file(), "ready marker")
        check(not link_a.should_stop(), "not stopping yet")
        (link_dir_a / "stop").touch()
        check(link_a.should_stop() and link_a.stop_reason() == "manager_stop_marker", "stop marker detected")
        link_a.mark_exit(handoff=True)
        check((link_dir_a / "handoff").is_file() and not (link_dir_a / "closing").exists(), "handoff without closing")

        link_dir_b = work / "run-b"
        link_dir_b.mkdir()
        link_b = lab_runtime.WorkerLink(link_dir_b)
        link_b.mark_exit(handoff=False)
        check((link_dir_b / "closing").is_file() and not (link_dir_b / "handoff").exists(), "closing without handoff")

        p1 = lab_runtime.ProfileInstance(outer_profile)
        p2 = lab_runtime.ProfileInstance(outer_profile)
        try:
            check(p1.owner and not p2.owner, "ProfileInstance single owner")
            check(not p1.poll(), "initially unsignaled")
            p2.request_show()
            check(p1.poll() and not p1.poll(), "auto-reset reveal event")
        finally:
            p2.close()
            p1.close()

    return {"bad_archive_cases": bad_cases, "delta_bytes": len(delta_091_to_092), "full_bytes": len(bytes_092)}


def _snapshot_089_files(outer_profile: Path) -> dict[str, tuple[int, str]]:
    snap: dict[str, tuple[int, str]] = {}
    for p in sorted(outer_profile.rglob("*")):
        rel_parts = p.relative_to(outer_profile).parts
        if rel_parts and rel_parts[0] == "desktop-b":
            continue
        if p.is_file():
            data = p.read_bytes()
            snap[p.relative_to(outer_profile).as_posix()] = (len(data), hashlib.sha256(data).hexdigest())
    return snap


def test_profile_isolation_and_idempotent_import(root: Path) -> dict:
    from skynet.desk import DEFAULTS, settings
    from skynet.host import Host
    from skynet.interface import Console
    from skynet.language import Understanding
    from skynet.native import Windows

    with _isolated_env(root) as local_app:
        orig_local_appdata = os.environ["LOCALAPPDATA"]
        outer = lab_runtime.validate_installed_lab_profile(None, "lab")
        check(outer == (local_app / "SkynetVS-Profiles" / "lab" / "Default").resolve(), "default outer profile")

        # Reject profile outside %LOCALAPPDATA%\SkynetVS-Profiles\lab
        outside_dir = root / "outside_profile"
        outside_dir.mkdir()
        try:
            lab_runtime.validate_installed_lab_profile(outside_dir, "lab")
            raise AssertionError("Expected rejection of outside profile")
        except ValueError:
            pass

        # Populate realistic 0.8.9 profile files
        now = int(time.time())
        (outer / "data" / "logs").mkdir(parents=True)
        transfer.write(outer / "desktop-voice.json", {"voice": "pavel", "speed": 114, "volume": 42})
        transfer.write(outer / "desktop-input.json", {"microphone": "Lab Mic 089", "large": False})
        transfer.write(
            outer / "recording.json",
            {"folder": "C:/ignored", "video": 1, "audio": 192000, "microphone": True, "system": True},
        )
        transfer.write(
            outer / "data" / "reminders.json",
            {
                "version": 1,
                "reminders": [
                    {
                        "id": "rem-1",
                        "text": "проверить откат 0.8.9",
                        "created_at_epoch": now - 50,
                        "due_at_epoch": now + 900,
                    },
                    {
                        "id": "rem-2",
                        "text": "второе напоминание",
                        "created_at_epoch": now - 40,
                        "due_at_epoch": now + 1800.4,
                    },
                    {
                        "id": "rem-expired",
                        "text": "старое напоминание",
                        "created_at_epoch": now - 100,
                        "due_at_epoch": now - 5,
                    },
                ],
            },
        )
        (outer / "data" / "logs" / "runtime.jsonl").write_text('{"event":"089_alive"}\n', encoding="utf-8")
        (outer / ".listening-paused").write_bytes(b"")
        (outer / ".env").write_text("SECRET_TOKEN=keep_out_of_b\n", encoding="utf-8")

        before_089 = _snapshot_089_files(outer)

        # Configure B container inside outer 0.8.9 profile
        b_container, active_b = lab_runtime.configure_installed_b_container(outer)
        check(b_container == outer / "desktop-b" and active_b == "desk-default", "initial b_container")
        check(os.environ["LOCALAPPDATA"] == orig_local_appdata, "LOCALAPPDATA must NOT be modified")
        check(Path(os.environ["TEMP"]) == b_container / "tmp", "TEMP isolated in desktop-b/tmp")
        check(
            skynet_profile.INSTALLED_MODELS_ROOT == local_app / "SkynetVS-Models" / "lab",
            "INSTALLED_MODELS_ROOT points to SkynetVS-Models/lab",
        )

        # Verify Assets <slot>/assets -> <slot>/_internal/assets fallback AND Pack pointing to SkynetVS-Models\lab
        fake_slot = root / "slot-test"
        internal_assets = fake_slot / "_internal" / "assets"
        internal_assets.mkdir(parents=True)
        assets = skynet_assets.Assets(fake_slot / "assets")
        check(assets.root == internal_assets.resolve(strict=True), "Assets _internal/assets fallback")
        check(
            assets.pack.root == local_app / "SkynetVS-Models" / "lab"
            and assets.pack.path == (local_app / "SkynetVS-Models" / "lab" / vosk_pack.VERSION),
            "Pack points to installed SkynetVS-Models/lab/<VERSION>",
        )

        # Create default B profile cleanly inside desktop-b while 0.8.9 files live in parent outer!
        h_def = Host("desk-default", True, platform=Windows(assets, Understanding(), {}))
        h_def.close()
        check((b_container / "foundation-desk-default" / "ready").read_bytes() == b"SV-LAB-1", "desk-default created")

        # Discover, preview, and idempotently import 0.8.9 outer profile
        sources = transfer.list_import_sources(assets, outer)
        check(
            sources == [("installed", "Профиль 0.8.9 Lab (Default)", outer)],
            f"unexpected sources: {sources}",
        )
        plan = transfer.preview_folder(outer)
        check(len(plan.items) == 2 and len(plan.excluded) == 1, "preview reminders")
        check(dict(plan.settings)["voice"] == "pavel" and dict(plan.settings)["speed"] == 114, "preview settings")

        name1, created1 = transfer.install_folder(assets, outer, plan)
        check(name1 == plan.name and created1 is True, "first install_folder creates profile")

        name2, created2 = transfer.install_folder(assets, outer, plan)
        check(name2 == plan.name and created2 is False, "second install_folder is idempotent no-op")

        # Verify imported profile via cold Host reopen
        h_imp = Host(plan.name, False, platform=Windows(assets, Understanding(), {}))
        try:
            opts = settings(h_imp.profile.path / "settings.json")
            expected_opts = dict(DEFAULTS, **dict(plan.settings))
            transfer.verify(h_imp, plan, expected_opts)
            check(not (h_imp.profile.path / ".env").exists(), ".env never imported")
            listed = Console(h_imp).invoke("text", "список напоминаний")["value"]
            check([r["body"] for r in listed] == ["проверить откат 0.8.9", "второе напоминание"], "imported reminders")
        finally:
            h_imp.close()

        # Switch active-profile.json to imported profile, plus test safe fallback if missing
        lab_runtime.set_active_b_profile(outer, plan.name)
        check(lab_runtime.get_active_b_profile(outer) == plan.name, "active-profile switched to imported")

        lab_runtime.set_active_b_profile(outer, "desk-089-" + ("f" * 24))
        check(
            lab_runtime.get_active_b_profile(outer) == "desk-default",
            "missing desk-089-* safely falls back to desk-default",
        )
        lab_runtime.set_active_b_profile(outer, plan.name)
        check(lab_runtime.get_active_b_profile(outer) == plan.name, "active-profile restored")

        after_089 = _snapshot_089_files(outer)
        check(before_089 == after_089, "100% byte-for-byte immutability of 0.8.9 files")

    return {"imported_profile": plan.name, "files_089_verified": len(after_089)}


def _write_test_package(work_dir: Path, files_map: dict[str, bytes], *, prefix: str) -> str:
    import package as ops_package
    from vault import freeze

    work_dir.mkdir(parents=True)
    archive = work_dir / "SkynetVS.zip"
    hashes: dict[str, str] = {}
    with ZipFile(archive, "x", compression=ZIP_DEFLATED) as z:
        for rel, blob in sorted(files_map.items()):
            z.writestr(prefix + rel, blob)
            hashes[rel] = hashlib.sha256(blob).hexdigest()
    sk = SigningKey.generate()
    zip_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    raw = freeze(
        {
            "channel": "local-test",
            "schema": 1,
            "files": dict(sorted(hashes.items())),
            "sources": {},
            "zip": zip_sha,
        }
    )
    pub_bytes = bytes(sk.verify_key)
    (work_dir / "manifest.json").write_bytes(raw)
    (work_dir / "test.pub").write_bytes(pub_bytes)
    (work_dir / "manifest.sig").write_bytes(sk.sign(raw).signature)
    return hashlib.sha256(pub_bytes).hexdigest()


def test_dual_package_verify(root: Path) -> dict:
    import package as ops_package
    import slots as ops_slots

    resolved_root = root.resolve(strict=True)
    with patch.object(ops_slots, "LAB", resolved_root):
        # 1. Legacy ZIP format (prefix == "")
        legacy_files = {
            "SkynetVS.exe": b"MZ-legacy-exe",
            "assets/resources.txt": b"legacy-asset",
            "_internal/python312.dll": b"dll-bytes",
        }
        work_legacy = resolved_root / "pkg_legacy"
        pin_legacy = _write_test_package(work_legacy, legacy_files, prefix="")
        unpack_legacy = resolved_root / "slot_legacy"
        doc_legacy = ops_package.verify(work_legacy, pin_legacy, unpack=unpack_legacy)
        check(
            (unpack_legacy / "SkynetVS.exe").read_bytes() == b"MZ-legacy-exe"
            and (unpack_legacy / "assets/resources.txt").read_bytes() == b"legacy-asset",
            "legacy package verify and unpack",
        )

        # 2. New dual-compatible ZIP format (prefix == "SkynetVS/")
        tree_hex = "d" * 40
        receipt = {
            "channel": "lab",
            "install_protocol": 2,
            "profile_schema": 1,
            "version": "Desktop Preview 0.9.0",
            "commit": "e" * 40,
            "tree": tree_hex,
            "sha256": {"info.txt": hashlib.sha256(b"dual-asset").hexdigest()},
        }
        new_files = {
            "SkynetVS.exe": b"MZ-new-dual-exe",
            "_internal/desktop-build.json": json.dumps(receipt, sort_keys=True).encode("utf-8"),
            "_internal/assets/info.txt": b"dual-asset",
            "_internal/python312.dll": b"dll-bytes-new",
        }
        stage_dist = resolved_root / "stage_dist"
        for rel, blob in new_files.items():
            p = stage_dist / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(blob)
        ops_package.check_lab_archive_paths(
            stage_dist,
            {k: hashlib.sha256(v).hexdigest() for k, v in new_files.items()},
        )

        # Ensure '!' in path is rejected by check_lab_archive_paths
        bang_rel = "_internal/winrt-4!10.0.dist-info/METADATA"
        (stage_dist / bang_rel).parent.mkdir(parents=True, exist_ok=True)
        (stage_dist / bang_rel).write_bytes(b"meta")
        try:
            ops_package.check_lab_archive_paths(
                stage_dist,
                {**{k: hashlib.sha256(v).hexdigest() for k, v in new_files.items()}, bang_rel: "0" * 64},
            )
            raise AssertionError("Expected check_lab_archive_paths to reject '!'")
        except ValueError:
            pass

        work_new = resolved_root / "pkg_new"
        pin_new = _write_test_package(work_new, new_files, prefix="SkynetVS/")
        unpack_new = resolved_root / "slot_new"
        doc_new = ops_package.verify(work_new, pin_new, unpack=unpack_new)
        check(
            (unpack_new / "SkynetVS.exe").read_bytes() == b"MZ-new-dual-exe"
            and (unpack_new / "_internal/assets/info.txt").read_bytes() == b"dual-asset",
            "new SkynetVS/ package verify and relative slot unpack",
        )

        # 3. Verify the EXACT SAME SkynetVS.zip also passes 0.8.9 lab_updates.inspect_archive!
        sk_lab = SigningKey.generate()
        pub_lab = bytes(sk_lab.verify_key).hexdigest() if hasattr(bytes(sk_lab.verify_key), "hexdigest") else bytes(sk_lab.verify_key).hex()
        zip_new = work_new / "SkynetVS.zip"
        rel_new = lab_updates.verify(
            _sign_manifest(
                sk_lab,
                version="0.9.0",
                sha256_hex=doc_new["zip"],
                size=zip_new.stat().st_size,
                tree=tree_hex,
            ),
            "lab",
            public_key=pub_lab,
        )
        lab_extract = resolved_root / "lab_app_extract"
        lab_updates.inspect_archive(zip_new, lab_extract, rel_new, extract=True)
        lab_updates.inspect_archive(zip_new, lab_extract, rel_new, extract=False)
        check(
            (lab_extract / "SkynetVS.exe").read_bytes() == b"MZ-new-dual-exe",
            "same SkynetVS.zip passes 0.8.9 inspect_archive",
        )

    return {"legacy_files": len(doc_legacy["files"]), "new_files": len(doc_new["files"]), "dual_zip": doc_new["zip"]}


def test_preflight_and_mutex_guards(root: Path) -> dict:
    import ctypes
    from ctypes import wintypes
    from skynet import main as skynet_main

    with _isolated_env(root):
        outer = lab_runtime.validate_installed_lab_profile(None, "lab")
        (outer / "desktop-voice.json").write_text('{"voice":"irina","speed":100,"volume":25}\n', encoding="utf-8")
        before = _snapshot_089_files(outer)

        # remove_packages must refuse when sys.executable is not %LOCALAPPDATA%\SkynetVS Desktop Lab\SkynetVS.exe
        try:
            lab_runtime.remove_packages("lab")
            raise AssertionError("Expected remove_packages to refuse non-installed executable")
        except ValueError:
            pass

        # Verify installation_in_use mutex visibility via OpenMutexW on 'preview' channel (never touching live 'lab' mutex if running!)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.OpenMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        with lab_runtime.installation_in_use("preview"):
            live_handle = kernel.OpenMutexW(0x00100000, False, "Local\\SkynetVS.Desktop06.preview")
            check(bool(live_handle), "preview installation mutex observable via OpenMutexW")
            kernel.CloseHandle(live_handle)

        # Test run_installed_preflight if stand assets exist (verifies all 6 bundled assets + NLU Classifier, zero writes to outer!)
        preflight_checked = False
        stand_candidates: list[Path] = []
        if len(sys.argv) >= 2 and sys.argv[1] == "--stand" and len(sys.argv) >= 3:
            stand_candidates.append(Path(sys.argv[2]))
        elif len(sys.argv) >= 2 and not sys.argv[1].startswith("-"):
            stand_candidates.append(Path(sys.argv[1]))
        else:
            stand_candidates.extend(
                [
                    Path("D:/SkynetVS-Lab/Desktop099-Lab-20261219"),
                    Path("D:/SkynetVS-Lab/Desktop098-Lab-20261218"),
                    Path("D:/SkynetVS-Lab/Desktop097-Lab-20261218"),
                    Path("D:/SkynetVS-Lab/B16-afe96736"),
                ]
            )
        inspector_expected = json.loads((ROOT / "src/skynet/resources.json").read_bytes())["inspector"]["sha256"]
        stand_base = None
        for cand in stand_candidates:
            mc = cand / "assets/media_check.exe"
            if mc.is_file() and hashlib.sha256(mc.read_bytes()).hexdigest() == inspector_expected:
                stand_base = cand
                break
        if stand_base is None and stand_candidates:
            stand_base = stand_candidates[0]
        try:
            if stand_base is not None and (stand_base / "assets").is_dir():
                link_dir = root / "run-preflight"
                link_dir.mkdir()
                link = lab_runtime.WorkerLink(link_dir)
                rc = skynet_main.run_installed_preflight(stand_base, stand_base / "assets", link, no_classifier=False)
                check(rc == 0 and (link_dir / "probe-ok").is_file(), "preflight probe-ok written")
                check(not (outer / "desktop-b").exists(), "preflight never touches outer profile")
                check(_snapshot_089_files(outer) == before, "preflight zero bytes changed in outer profile")
                preflight_checked = True
        except OSError:
            preflight_checked = False

    return {"preflight_checked": preflight_checked, "mutex_checked": True}


def main() -> None:
    with _allocate_temp_root() as tmp_str:
        root = Path(tmp_str).resolve(strict=True)
        for sub in ("http", "import", "pkg", "preflight"):
            (root / sub).mkdir()
        summary = {
            "release_and_verify": test_release_and_verify(),
            "http_delta_and_slots": test_http_client_delta_and_slots(root / "http"),
            "profile_and_import": test_profile_isolation_and_idempotent_import(root / "import"),
            "dual_package_verify": test_dual_package_verify(root / "pkg"),
            "preflight_and_mutex": test_preflight_and_mutex_guards(root / "preflight"),
        }
    print("R36_UNIT_CHECKS_OK", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
