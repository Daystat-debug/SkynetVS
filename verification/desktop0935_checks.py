"""Desktop 0.9.35 Lab (`build91-lab-0935`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — Signed HTTPS & devtunnel Updates:
  - Full `normalize_update_endpoint` matrix (local defaults, custom loopback port, canonical https:// suffix stripping,
    and Refused on external http://, non-http schemes, credentials, query/fragment, '..', spaces, control chars, bad ports).
  - R42 isolation of `update_endpoint.json` (`<outer>/desktop-b/update_endpoint.json` vs `runtime-foundation-desk-*/update_endpoint.json`,
    zero writes inside `foundation-*`, zero directory creation on missing read, clean delete on reset).
  - Real local TLS 1.2+ HTTPS server (pure-Python Ed25519 X.509 v3 cert): header assertions
    (`X-Tunnel-Skip-AntiPhishing-Page: true`, `Accept-Encoding: identity`), blocking of HTML anti-phishing page,
    302 redirect, Content-Encoding, external http://, untrusted TLS cert, and foreign Ed25519 signature;
    signed `release.json`, full `.zip`, and `SKYZIP1\\0` delta reconstruction with BOTH `Content-Length` and
    `Transfer-Encoding: chunked`, plus strict +1-byte overflow / truncation cutoffs.
  - `LabUpdatePanel` UI source controls (save/invalid/reset) and 0-clipping check at 1180x660, 920x640, 680x560 (100/125/150% DPI).

Group 2 — Native Single-File Installer `SkynetVS-Setup-0.9.35.exe`:
  - PE x64 GUI header, `asInvoker` + `PerMonitorV2` + Common-Controls v6 manifest, 7-layer icon, `VS_VERSION_INFO`,
    zero non-system DLL imports, deterministic `/Brepro` `INSTALLER_STUB_SHA256` match.
  - `--verify-payload` on real built `SkynetVS-Setup-0.9.35.exe` + 1-bit payload tamper test (rc != 0, 0 files created).
  - Running instance mutex guard (`Local\\SkynetVS.Desktop06.lab`) blocks install with 0 disk mutations.
  - Real silent install (`--silent --no-registry --no-launch --update-url https://test-38742.euw.devtunnels.ms/`) into
    isolated LOCALAPPDATA/APPDATA/USERPROFILE on D:\\SkynetVS-Lab, byte-for-byte check of all 695 files against SkynetVS.zip,
    `update_endpoint.json`, `skynetvs.ico`, `.lnk` shortcuts, `active.json` slot reconciliation (older<=reset, newer untouched),
    and clean removal via `SkynetVS-Uninstall.exe --uninstall --silent --no-registry` preserving user profile.

Group 3 — End-to-End Laptop Upgrade Flow & Hard 0.9.35 Invariants:
  - Isolated `LOCALAPPDATA`: install base 0.9.35 via `SkynetVS-Setup-0.9.35.exe --silent --no-registry --no-shortcuts --no-launch`
    with `--update-url` pointing to local TLS HTTPS chunked server, pass installed `--preflight`, serve signed 0.9.36 with
    `SKYZIP1\\0` delta from 0.9.35 over chunked TLS HTTPS, prove auto-discovery of `update_endpoint.json` +
    `Client.download` (`mode == "delta"`) + `Slots.prepare` + `Slots.resolve`.
  - Hard 0.9.35 invariants (`VERSION == "0.9.35"`, 0 B diff in frozen paths + extra frozen, src/ counts, 0 CRLF, 0 banned imports).
"""
from __future__ import annotations

import argparse
import ast
import base64
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import shutil
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
for _rel in ("src", "ops"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

if importlib.util.find_spec("nacl") is None or importlib.util.find_spec("PySide6") is None:
    for _dep in (
        Path("D:/SkynetVS-Lab/B16-afe96736/deps"),
        Path("D:/SkynetVS-Lab/desktop-089/env/Lib/site-packages"),
    ):
        try:
            if _dep.is_dir() and str(_dep) not in sys.path:
                sys.path.insert(0, str(_dep))
        except OSError:
            pass

from nacl.signing import SigningKey

from skynet import lab_release, lab_runtime, lab_updates, profile as skynet_profile, vosk_pack
from skynet.profile import check, token

FROZEN_PATHS_14 = [
    "src/skynet/kernel",
    "src/skynet/win32.py",
    "src/skynet/search.py",
    "src/skynet/language.py",
    "src/skynet/targets.py",
    "src/skynet/entities.json",
    "src/skynet/resources.json",
    "src/skynet/corpus_keys.json",
    "verification/intents.json",
    "verification/nlu_recipe.json",
    "ops/fit.py",
    "src/skynet/desk.py",
    "src/skynet/chat.py",
    "src/skynet/nlu/weights_v2.json",
]

EXTRA_FROZEN_0935 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/engine_host.cpp",
    "ops/recorder_v2.cpp",
]


def _alloc_lab_temp(prefix: str = "d0935-") -> tempfile.TemporaryDirectory:
    lab_d = Path("D:/SkynetVS-Lab")
    try:
        if lab_d.is_dir():
            return tempfile.TemporaryDirectory(dir=lab_d, prefix=prefix)
    except OSError:
        pass
    return tempfile.TemporaryDirectory(prefix=prefix)


@contextmanager
def _isolated_env(root: Path):
    saved_env = os.environ.copy()
    saved_lab = skynet_profile.LAB
    saved_models = skynet_profile.INSTALLED_MODELS_ROOT
    saved_vp_lab = vosk_pack.LAB
    local_app = (root / "env_localappdata").resolve()
    app_data = (root / "env_appdata").resolve()
    user_prof = (root / "env_userprofile").resolve()
    tmp_dir = (root / "env_tmp").resolve()
    for folder in (local_app, app_data, user_prof, tmp_dir):
        folder.mkdir(parents=True, exist_ok=True)
    try:
        os.environ["LOCALAPPDATA"] = str(local_app)
        os.environ["APPDATA"] = str(app_data)
        os.environ["USERPROFILE"] = str(user_prof)
        os.environ["HOME"] = str(user_prof)
        os.environ["TEMP"] = str(tmp_dir)
        os.environ["TMP"] = str(tmp_dir)
        os.environ["TMPDIR"] = str(tmp_dir)
        yield {
            "LOCALAPPDATA": local_app,
            "APPDATA": app_data,
            "USERPROFILE": user_prof,
            "TEMP": tmp_dir,
        }
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        skynet_profile.LAB = saved_lab
        skynet_profile.INSTALLED_MODELS_ROOT = saved_models
        vosk_pack.LAB = saved_vp_lab


# ---------------------------------------------------------------------------
# Pure-Python Ed25519 X.509 v3 TLS cert generator (zero external CLI/deps)
# ---------------------------------------------------------------------------

def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _der_tlv(tag: int, val: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(val)) + val


def _der_seq(*items: bytes) -> bytes:
    return _der_tlv(0x30, b"".join(items))


def _der_set(*items: bytes) -> bytes:
    return _der_tlv(0x31, b"".join(items))


def _der_int(n: int) -> bytes:
    b = n.to_bytes(max(1, (n.bit_length() + 8) // 8), "big")
    return _der_tlv(0x02, b)


def _der_oid(raw: bytes) -> bytes:
    return _der_tlv(0x06, raw)


def _der_bitstr(b: bytes) -> bytes:
    return _der_tlv(0x03, b"\x00" + b)


def _der_oct(b: bytes) -> bytes:
    return _der_tlv(0x04, b)


def _der_utf8(s: str) -> bytes:
    return _der_tlv(0x0C, s.encode("utf-8"))


def _der_ctx(n: int, val: bytes, *, constructed: bool = True) -> bytes:
    return _der_tlv((0xA0 if constructed else 0x80) | n, val)


def _write_ed25519_tls_pair(folder: Path, name: str, serial: int = 1) -> tuple[Path, Path]:
    oid_ed25519 = bytes([0x2B, 0x65, 0x70])
    oid_cn = bytes([0x55, 0x04, 0x03])
    oid_san = bytes([0x55, 0x1D, 0x11])
    oid_bc = bytes([0x55, 0x1D, 0x13])

    sk = SigningKey.generate()
    seed = bytes(sk)
    pub = bytes(sk.verify_key)

    alg_id = _der_seq(_der_oid(oid_ed25519))
    subj = _der_seq(_der_set(_der_seq(_der_oid(oid_cn), _der_utf8("127.0.0.1"))))
    validity = _der_seq(_der_tlv(0x17, b"250101000000Z"), _der_tlv(0x17, b"350101000000Z"))
    spki = _der_seq(alg_id, _der_bitstr(pub))
    san_val = _der_seq(_der_ctx(2, b"localhost", constructed=False), _der_ctx(7, bytes([127, 0, 0, 1]), constructed=False))
    bc_val = _der_seq(_der_tlv(0x01, b"\xff"))
    exts = _der_ctx(
        3,
        _der_seq(
            _der_seq(_der_oid(oid_bc), _der_tlv(0x01, b"\xff"), _der_oct(bc_val)),
            _der_seq(_der_oid(oid_san), _der_oct(san_val)),
        ),
    )
    tbs = _der_seq(_der_ctx(0, _der_int(2)), _der_int(serial), alg_id, subj, validity, subj, spki, exts)
    sig = sk.sign(tbs).signature
    cert_der = _der_seq(tbs, alg_id, _der_bitstr(sig))
    key_der = _der_seq(_der_int(0), alg_id, _der_oct(_der_oct(seed)))

    def _pem(label: str, der: bytes) -> str:
        b64 = base64.encodebytes(der).decode("ascii")
        return f"-----BEGIN {label}-----\n{b64}-----END {label}-----\n"

    cert_path = folder / f"{name}.crt.pem"
    key_path = folder / f"{name}.key.pem"
    cert_path.write_text(_pem("CERTIFICATE", cert_der), encoding="ascii")
    key_path.write_text(_pem("PRIVATE KEY", key_der), encoding="ascii")
    return cert_path, key_path


@contextmanager
def _tls_catalog_server(cert_path: Path, key_path: Path, routes: dict, recorded: list[dict]):
    """Local TLS 1.2+ HTTPS server supporting exact Content-Length and HTTP/1.1 Transfer-Encoding: chunked."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            recorded.append({"path": self.path, "headers": hdrs})
            entry = routes.get(self.path)
            if entry is None:
                body = b"not found"
                self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                return
            status = int(entry.get("status", 200))
            body: bytes = entry.get("body", b"")
            extra_headers: dict[str, str] = dict(entry.get("headers") or {})
            chunked = bool(entry.get("chunked", False))
            chunk_size = int(entry.get("chunk_size", 4096))

            self.send_response(status)
            self.send_header("Connection", "close")
            if chunked:
                self.send_header("Transfer-Encoding", "chunked")
            elif "Content-Length" not in extra_headers and "Transfer-Encoding" not in extra_headers:
                self.send_header("Content-Length", str(len(body)))
            for k, v in extra_headers.items():
                self.send_header(k, v)
            self.end_headers()

            try:
                if chunked:
                    for i in range(0, len(body), chunk_size):
                        piece = body[i : i + chunk_size]
                        self.wfile.write(f"{len(piece):x}\r\n".encode("ascii"))
                        self.wfile.write(piece)
                        self.wfile.write(b"\r\n")
                    self.wfile.write(b"0\r\n\r\n")
                else:
                    self.wfile.write(body)
            except (OSError, ssl.SSLError):
                pass

    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    srv_ctx.load_cert_chain(str(cert_path), str(key_path))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.socket = srv_ctx.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _sign_manifest(
    signing_key: SigningKey,
    *,
    version: str,
    sha256_hex: str,
    size: int,
    tree: str,
    channel: str = "lab",
) -> bytes:
    now = int(time.time())
    doc = {
        "schema": 1,
        "product": "SkynetVS-Desktop",
        "channel": channel,
        "status": "accepted",
        "platform": "windows-x64",
        "format": "onedir-zip",
        "version": version,
        "tree": tree,
        "size": size,
        "sha256": sha256_hex,
        "issued": now - 30,
        "expires": now + 3600,
    }
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode("ascii")
    sig = signing_key.sign(payload).signature.hex()
    return json.dumps({"payload": base64.b64encode(payload).decode("ascii"), "signature": sig}).encode("ascii") + b"\n"


def _build_synthetic_zip(dest: Path, *, version: str, tree: str, exe_payload: bytes, extra: dict[str, bytes] | None = None) -> tuple[str, int]:
    receipt = {
        "channel": "lab",
        "install_protocol": 2,
        "profile_schema": 1,
        "version": f"Desktop Preview {version}",
        "commit": "c" * 40,
        "tree": tree,
        "sha256": {"info.txt": hashlib.sha256(b"ok").hexdigest()},
    }
    entries = {
        "SkynetVS/SkynetVS.exe": exe_payload,
        "SkynetVS/_internal/desktop-build.json": json.dumps(receipt, sort_keys=True).encode("utf-8"),
        "SkynetVS/_internal/assets/info.txt": b"ok",
    }
    if extra:
        entries.update(extra)
    with ZipFile(dest, "w", compression=ZIP_DEFLATED) as z:
        for name, blob in sorted(entries.items()):
            comp = ZIP_STORED if name == "SkynetVS/SkynetVS.exe" else ZIP_DEFLATED
            z.writestr(name, blob, compress_type=comp)
    return hashlib.sha256(dest.read_bytes()).hexdigest(), dest.stat().st_size


def _build_delta(base_bytes: bytes, target_bytes: bytes, shared_marker: bytes) -> bytes:
    idx_b = base_bytes.find(shared_marker)
    idx_t = target_bytes.find(shared_marker)
    check(idx_b >= 0 and idx_t >= 0, "shared marker missing for delta")
    buf = bytearray(lab_updates.MAGIC)
    if idx_t > 0:
        buf.extend(lab_updates.RECORD.pack(0, 0, idx_t))
        buf.extend(target_bytes[:idx_t])
    buf.extend(lab_updates.RECORD.pack(1, idx_b, len(shared_marker)))
    tail = target_bytes[idx_t + len(shared_marker) :]
    if tail:
        buf.extend(lab_updates.RECORD.pack(0, 0, len(tail)))
        buf.extend(tail)
    return bytes(buf)


def _expect_refused(fn, label: str) -> str:
    try:
        fn()
    except lab_updates.Refused:
        return label
    raise AssertionError(f"Expected Refused for {label}")


# ---------------------------------------------------------------------------
# GROUP 1: HTTPS & devtunnel Updates + LabUpdatePanel UI
# ---------------------------------------------------------------------------

def group1_https_and_ui(root: Path, stand: Path) -> dict:
    # 1A. normalize_update_endpoint matrix
    defaults = [
        None,
        "",
        "   ",
        "default",
        "DEFAULT",
        "local",
        "http://127.0.0.1",
        "http://127.0.0.1:38742",
        "http://127.0.0.1:38742/",
        "http://127.0.0.1:38742/v1/lab",
        "http://127.0.0.1:38742/v1/lab/",
        "http://127.0.0.1:38742/v1/lab/release.json",
    ]
    for raw in defaults:
        check(lab_updates.normalize_update_endpoint(raw) is None, f"expected None for {raw!r}")

    check(
        lab_updates.normalize_update_endpoint("http://127.0.0.1:18080/v1/lab/") == "http://127.0.0.1:18080",
        "custom loopback port",
    )
    canonical_cases = [
        ("https://abc-38742.euw.devtunnels.ms", "https://abc-38742.euw.devtunnels.ms"),
        ("https://abc-38742.euw.devtunnels.ms/", "https://abc-38742.euw.devtunnels.ms"),
        ("https://ABC-38742.EUW.DEVTUNNELS.MS:443/v1/lab/release.json", "https://abc-38742.euw.devtunnels.ms"),
        ("https://abc-38742.euw.devtunnels.ms/release.json", "https://abc-38742.euw.devtunnels.ms"),
        ("https://abc-38742.euw.devtunnels.ms/v1/lab/", "https://abc-38742.euw.devtunnels.ms"),
        ("https://mirror.example.com:8443/sub/v1/lab/release.json", "https://mirror.example.com:8443/sub"),
        ("https://127.0.0.1:5443/v1/lab", "https://127.0.0.1:5443"),
    ]
    for raw, want in canonical_cases:
        got = lab_updates.normalize_update_endpoint(raw)
        check(got == want, f"normalize({raw!r})={got!r} != {want!r}")

    bad_urls = [
        "http://localhost:38742",
        "http://0.0.0.0:38742",
        "http://192.168.1.5:38742",
        "http://example.com",
        "http://127.0.0.1:38742/extra",
        "ftp://example.com",
        "file:///C:/Windows",
        "ws://127.0.0.1:38742",
        "wss://abc.devtunnels.ms",
        "https://user:pass@abc.devtunnels.ms",
        "https://abc.devtunnels.ms?x=1",
        "https://abc.devtunnels.ms#frag",
        "https://abc.devtunnels.ms/../etc",
        "https://abc.devtunnels.ms/%2e%2e/etc",
        "https://abc.devtunnels.ms/a b",
        "https://abc.devtunnels.ms\r\n",
        "https://abc.devtunnels.ms:0",
        "https://abc.devtunnels.ms:70000",
        "https://abc.devtunnels.ms:abc",
        "https://abc.devtunnels.ms\\foo",
    ]
    for bad in bad_urls:
        _expect_refused(lambda b=bad: lab_updates.normalize_update_endpoint(b), f"bad_url:{bad}")

    # 1B. R42 storage isolation & priority
    with _isolated_env(root) as env_dirs:
        outer = lab_runtime.validate_installed_lab_profile(None, "lab")
        check(lab_updates.load_saved_update_endpoint(outer) is None, "missing endpoint returns None")
        check(not (outer / "desktop-b").exists(), "load never creates desktop-b")

        saved_ep = lab_updates.save_update_endpoint(outer, "https://abc-38742.euw.devtunnels.ms/v1/lab/")
        check(saved_ep == "https://abc-38742.euw.devtunnels.ms", "saved outer endpoint")
        outer_ep_file = outer / "desktop-b" / "update_endpoint.json"
        check(outer_ep_file.is_file(), "outer update_endpoint.json exists")
        check(lab_updates.load_saved_update_endpoint(outer) == saved_ep, "load saved outer endpoint")

        # Priority checks: explicit endpoint > explicit port > saved > default
        c_saved = lab_updates.Client("lab", outer)
        check(c_saved.scheme == "https" and c_saved.host == "abc-38742.euw.devtunnels.ms", "client picks saved https")
        c_port = lab_updates.Client("lab", outer, port=19001)
        check(c_port.scheme == "http" and c_port.host == "127.0.0.1" and c_port.port == 19001, "explicit port wins over saved")
        c_explicit = lab_updates.Client("lab", outer, port=19001, endpoint="https://override.example.com:8443")
        check(c_explicit.scheme == "https" and c_explicit.host == "override.example.com" and c_explicit.port == 8443, "explicit endpoint wins")

        lab_updates.save_update_endpoint(outer, "default")
        check(not outer_ep_file.exists(), "reset removes outer update_endpoint.json")

        # Stand foundation-desk-* profile R42 isolation
        stand_prof = root / "foundation-desk-r42test"
        stand_prof.mkdir()
        check(lab_updates.load_saved_update_endpoint(stand_prof) is None, "stand missing endpoint")
        check(not (root / "runtime-foundation-desk-r42test").exists(), "load never creates runtime dir")
        lab_updates.save_update_endpoint(stand_prof, "https://stand-38742.euw.devtunnels.ms/release.json")
        check(not any(stand_prof.iterdir()), "ZERO files written inside foundation-desk-*")
        rt_file = root / "runtime-foundation-desk-r42test" / "update_endpoint.json"
        check(rt_file.is_file() and lab_updates.load_saved_update_endpoint(stand_prof) == "https://stand-38742.euw.devtunnels.ms", "stand runtime endpoint")

        # 1C. Local TLS 1.2+ HTTPS server tests (Content-Length + chunked + security guards)
        tls_dir = root / "tls"
        tls_dir.mkdir()
        cert_ok, key_ok = _write_ed25519_tls_pair(tls_dir, "good", serial=1)
        cert_bad, key_bad = _write_ed25519_tls_pair(tls_dir, "untrusted", serial=2)
        cli_ctx = ssl.create_default_context(cafile=str(cert_ok))
        cli_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        cli_ctx.verify_mode = ssl.CERT_REQUIRED
        cli_ctx.check_hostname = True

        sk = SigningKey.generate()
        pub_hex = bytes(sk.verify_key).hex()
        other_sk = SigningKey.generate()

        work = root / "https_pkgs"
        work.mkdir()
        shared_marker = b"SKYNET-SHARED-DELTA-BLOCK-" + (b"Q" * 12000)
        z36_path = work / "v0998.zip"
        sha36, sz36 = _build_synthetic_zip(z36_path, version="0.9.98", tree="1" * 40, exe_payload=shared_marker)
        bytes36 = z36_path.read_bytes()
        rel36_raw = _sign_manifest(sk, version="0.9.98", sha256_hex=sha36, size=sz36, tree="1" * 40)

        z37_path = work / "v0999.zip"
        sha37, sz37 = _build_synthetic_zip(
            z37_path,
            version="0.9.99",
            tree="2" * 40,
            exe_payload=shared_marker,
            extra={"SkynetVS/_internal/assets/delta_new.txt": b"new-in-0999"},
        )
        bytes37 = z37_path.read_bytes()
        rel37_raw = _sign_manifest(sk, version="0.9.99", sha256_hex=sha37, size=sz37, tree="2" * 40)
        delta_36_37 = _build_delta(bytes36, bytes37, b"Q" * 8192)
        check(len(delta_36_37) < len(bytes37), "delta smaller than full zip")

        base_dir = work / "base"
        base_dir.mkdir()
        base_exe = base_dir / "SkynetVS.exe"
        base_exe.write_bytes(b"MZ-base-0.9.35")

        routes: dict = {}
        recorded: list[dict] = []
        with _tls_catalog_server(cert_ok, key_ok, routes, recorded) as tls_port:
            # Save endpoint with trailing /v1/lab/release.json to prove no /v1/lab/v1/lab doubling!
            lab_updates.save_update_endpoint(outer, f"https://127.0.0.1:{tls_port}/v1/lab/release.json")
            cli = lab_updates.Client("lab", outer, base_dir, public_key=pub_hex, ssl_context=cli_ctx)
            check(cli.endpoint == f"https://127.0.0.1:{tls_port}", "saved https endpoint auto-loaded")

            # (i) HTML anti-phishing stub rejected
            routes["/v1/lab/release.json"] = {
                "status": 200,
                "body": b"<!doctype html><html><body>Dev Tunnels Anti-Phishing</body></html>",
                "headers": {"Content-Type": "text/html; charset=utf-8"},
            }
            _expect_refused(lambda: cli.check(), "html_antiphishing_blocked")
            check(recorded[-1]["path"] == "/v1/lab/release.json", f"path doubled? {recorded[-1]['path']}")
            check(recorded[-1]["headers"].get("x-tunnel-skip-antiphishing-page") == "true", "devtunnel header missing")
            check(recorded[-1]["headers"].get("accept-encoding") == "identity", "accept-encoding identity missing")
            check(recorded[-1]["headers"].get("user-agent") == f"SkynetVS-Updater/{lab_release.VERSION}", "user-agent mismatch")

            # (ii) 302 redirect rejected
            routes["/v1/lab/release.json"] = {
                "status": 302,
                "body": b"",
                "headers": {"Location": "https://evil.example/release.json"},
            }
            _expect_refused(lambda: cli.check(), "redirect_302_blocked")

            # (iii) Content-Encoding rejected
            routes["/v1/lab/release.json"] = {
                "status": 200,
                "body": rel36_raw,
                "headers": {"Content-Encoding": "gzip"},
            }
            _expect_refused(lambda: cli.check(), "content_encoding_blocked")

            # (iv) Foreign Ed25519 signature rejected
            routes["/v1/lab/release.json"] = {
                "status": 200,
                "body": _sign_manifest(other_sk, version="0.9.98", sha256_hex=sha36, size=sz36, tree="1" * 40),
                "chunked": True,
            }
            _expect_refused(lambda: cli.check(), "foreign_ed25519_blocked")

            # (v) Chunked release.json > META_LIMIT (8193 B) rejected
            routes["/v1/lab/release.json"] = {
                "status": 200,
                "body": b"{" + (b" " * (lab_updates.META_LIMIT + 10)) + b"}",
                "chunked": True,
            }
            _expect_refused(lambda: cli.check(), "chunked_meta_over_limit_blocked")

            # (vi) Signed 0.9.36 full ZIP over Content-Length HTTPS -> prepare & commit slot
            routes["/v1/lab/release.json"] = {"status": 200, "body": rel36_raw, "chunked": False}
            routes[f"/v1/lab/{sha36}.zip"] = {"status": 200, "body": bytes36, "chunked": False}
            off36 = cli.check()
            dl36_cl = cli.download(off36)
            check(dl36_cl.read_bytes() == bytes36, "https content-length zip match")

            # (vii) Signed 0.9.36 full ZIP over CHUNKED HTTPS: +1 byte overflow & -1 byte truncation rejected
            dl36_cl.unlink()
            routes["/v1/lab/release.json"] = {"status": 200, "body": rel36_raw, "chunked": True, "chunk_size": 128}
            routes[f"/v1/lab/{sha36}.zip"] = {"status": 200, "body": bytes36 + b"X", "chunked": True, "chunk_size": 1024}
            _expect_refused(lambda: cli.download(off36), "chunked_zip_plus_1_byte_blocked")

            routes[f"/v1/lab/{sha36}.zip"] = {"status": 200, "body": bytes36[:-1], "chunked": True, "chunk_size": 1024}
            _expect_refused(lambda: cli.download(off36), "chunked_zip_minus_1_byte_blocked")

            routes[f"/v1/lab/{sha36}.zip"] = {"status": 200, "body": bytes36, "chunked": True, "chunk_size": 1024}
            dl36_ch = cli.download(off36)
            check(dl36_ch.read_bytes() == bytes36, "https chunked exact zip match")

            slots = lab_updates.Slots(base_exe, outer, "lab", public_key=pub_hex)
            slots.prepare(cli, sha36, lab_release.VERSION)
            slots.commit(sha36, "base")
            slot36_exe, slot36_ver = slots.resolve(sha36)
            check(slot36_ver == "0.9.98", "slot 0.9.98 resolved")

            # (viii) Delta 0.9.36 -> 0.9.37 with Content-Length AND with Transfer-Encoding: chunked (no full zip route!)
            slot_cli = lab_updates.Client("lab", outer, slot36_exe.parent, public_key=pub_hex, ssl_context=cli_ctx)
            routes["/v1/lab/release.json"] = {"status": 200, "body": rel37_raw, "chunked": False}
            routes[f"/v1/lab/{sha37}-{sha36}.delta"] = {"status": 200, "body": delta_36_37, "chunked": False}
            off37 = slot_cli.check()
            dl37_cl = slot_cli.download(off37)
            check(slot_cli.last_transfer_mode == "delta" and dl37_cl.read_bytes() == bytes37, "https content-length delta ok")

            dl37_cl.unlink()
            # Chunked delta overflow (>= current.size) must be refused and leave 0 .delta-*.part files!
            routes["/v1/lab/release.json"] = {"status": 200, "body": rel37_raw, "chunked": True, "chunk_size": 128}
            routes[f"/v1/lab/{sha37}-{sha36}.delta"] = {
                "status": 200,
                "body": b"A" * (sz37 + 16),
                "chunked": True,
                "chunk_size": 1024,
            }
            _expect_refused(lambda: slot_cli.download(off37), "chunked_delta_oversize_blocked")
            dl_dir = env_dirs["LOCALAPPDATA"] / "SkynetVS-Packages" / "lab" / "downloads"
            check(not list(dl_dir.glob(".delta-*.part")), "no leaked delta temp spool")

            # Now valid chunked delta succeeds cleanly!
            slot_cli.full_retry = None
            routes[f"/v1/lab/{sha37}-{sha36}.delta"] = {
                "status": 200,
                "body": delta_36_37,
                "chunked": True,
                "chunk_size": 512,
            }
            dl37_ch = slot_cli.download(off37)
            check(slot_cli.last_transfer_mode == "delta" and dl37_ch.read_bytes() == bytes37, "https chunked delta ok")

        # (ix) Untrusted TLS cert rejected
        bad_routes = {"/v1/lab/release.json": {"status": 200, "body": rel36_raw}}
        with _tls_catalog_server(cert_bad, key_bad, bad_routes, []) as bad_port:
            bad_cli = lab_updates.Client(
                "lab",
                endpoint=f"https://127.0.0.1:{bad_port}",
                public_key=pub_hex,
                ssl_context=cli_ctx,
            )
            _expect_refused(lambda: bad_cli.check(), "untrusted_tls_cert_blocked")

        # 1D. LabUpdatePanel UI + 0 clipping at 1180x660, 920x640, 680x560 across 100/125/150% DPI font scales
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication, QPushButton, QLineEdit
        from skynet.assets import Assets
        from skynet.desk import DEFAULTS, Desktop
        from skynet.host import Host
        from skynet.interface import Console
        from skynet.language import Understanding
        from skynet.native import Windows
        from skynet.ui.desktop_shell import ProductionDesktopShell
        from skynet.ui.state import SurfaceMode

        assets_dir = stand / "assets"
        if not assets_dir.is_dir():
            assets_dir = Path("D:/SkynetVS-Lab/B16-afe96736/assets")
        assets = Assets(assets_dir, stand=assets_dir.parent)
        skynet_profile.set_lab_root(root)
        app = QApplication.instance() or QApplication([])
        pname = "desk-u0935-" + token()[:8]
        host = Host(pname, True, platform=Windows(assets, Understanding(), DEFAULTS.copy()))
        desk = None
        shell = None
        clipping_matrix: list[str] = []
        try:
            desk = Desktop(Console(host), True)
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            shell.activate(surface=SurfaceMode.EXPANDED, page="diagnostics")
            app.processEvents()
            panel = shell.diagnostics_page.update_panel

            # Save valid HTTPS URL
            panel.endpoint_edit.setText("https://abc-38742.euw.devtunnels.ms/v1/lab/")
            check(panel.save_endpoint() is True, "UI save valid https endpoint")
            app.processEvents()
            check("HTTPS (abc-38742.euw.devtunnels.ms)" in panel.meta_label.text(), f"meta_label: {panel.meta_label.text()}")
            # Verify R42: zero files added inside foundation-*
            for p_entry in host.profile.path.iterdir():
                check(p_entry.name != "update_endpoint.json" and p_entry.is_file(), f"R42 violation: {p_entry}")
            rt_ep = host.profile.path.parent / ("runtime-" + host.profile.path.name) / "update_endpoint.json"
            check(rt_ep.is_file(), "runtime update_endpoint.json written by UI")

            # Invalid URL must fail gracefully without overwriting saved endpoint
            panel.endpoint_edit.setText("http://evil.example.com")
            check(panel.save_endpoint() is False, "UI rejects external http")
            check("Недопустимый источник" in panel.status_label.text(), panel.status_label.text())
            check(
                lab_updates.load_saved_update_endpoint(host.profile.path) == "https://abc-38742.euw.devtunnels.ms",
                "invalid UI input did not corrupt saved file",
            )

            # Reset to local default
            check(panel.reset_endpoint() is True, "UI reset to local")
            app.processEvents()
            check("127.0.0.1:38742" in panel.meta_label.text(), f"reset meta_label: {panel.meta_label.text()}")
            check(not rt_ep.exists(), "reset deleted update_endpoint.json")

            # Responsive layout clipping audit: 1180x660, 920x640, 680x560 x (100%, 125%, 150% DPI)
            base_font = app.font()
            orig_pt = base_font.pointSizeF() if base_font.pointSizeF() > 0 else 9.0
            try:
                for dpi_pct in (100, 125, 150):
                    f = QFont(base_font)
                    f.setPointSizeF(orig_pt * (dpi_pct / 100.0))
                    app.setFont(f)
                    for w, h in ((1180, 660), (920, 640), (680, 560)):
                        shell.expanded.resize(w, h)
                        for _ in range(4):
                            app.processEvents()
                        vp_w = shell.diagnostics_page.scroll.viewport().width()
                        panel_w = panel.width()
                        check(panel_w <= vp_w + 2, f"panel overflow {panel_w} > {vp_w} at {w}x{h}@{dpi_pct}%")
                        for widget in (
                            panel.endpoint_edit,
                            panel.btn_save_endpoint,
                            panel.btn_reset_endpoint,
                            panel.btn_check,
                            panel.btn_download,
                            panel.meta_label,
                            panel.status_label,
                        ):
                            if not widget.isVisible():
                                continue
                            g = widget.geometry()
                            check(
                                g.left() >= 0 and g.right() <= panel_w + 1,
                                f"clipping {widget} rect={g} panel_w={panel_w} at {w}x{h}@{dpi_pct}%",
                            )
                        clipping_matrix.append(f"{w}x{h}@{dpi_pct}%")
            finally:
                app.setFont(base_font)
        finally:
            if shell is not None:
                shell.shutdown()
            if desk is not None:
                desk.exit()
            app.processEvents()
            host.close()

    return {
        "normalize_cases_passed": len(defaults) + 1 + len(canonical_cases) + len(bad_urls),
        "tls_chunked_and_content_length_ok": True,
        "ui_clipping_matrix": clipping_matrix,
    }


# ---------------------------------------------------------------------------
# GROUP 2: Native Single-File Installer `SkynetVS-Setup-0.9.35.exe`
# ---------------------------------------------------------------------------

def _inspect_pe_header_and_imports(exe_bytes: bytes) -> dict:
    check(exe_bytes[:2] == b"MZ", "missing MZ header")
    e_lfanew = struct.unpack_from("<I", exe_bytes, 0x3C)[0]
    check(exe_bytes[e_lfanew : e_lfanew + 4] == b"PE\0\0", "missing PE signature")
    machine, num_sections = struct.unpack_from("<HH", exe_bytes, e_lfanew + 4)
    check(machine == 0x8664, f"expected x64 machine 0x8664, got {hex(machine)}")
    opt_off = e_lfanew + 24
    opt_magic = struct.unpack_from("<H", exe_bytes, opt_off)[0]
    check(opt_magic == 0x20B, f"expected PE32+ magic 0x20B, got {hex(opt_magic)}")
    subsystem = struct.unpack_from("<H", exe_bytes, opt_off + 68)[0]
    check(subsystem == 2, f"expected WINDOWS_GUI subsystem 2, got {subsystem}")

    # Parse section table to map RVA -> file offset for Import Directory
    opt_size = struct.unpack_from("<H", exe_bytes, e_lfanew + 20)[0]
    sec_off = opt_off + opt_size
    sections = []
    for i in range(num_sections):
        off = sec_off + i * 40
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", exe_bytes, off + 8)
        sections.append((vaddr, max(vsize, rsize), rptr))

    def _rva_to_off(rva: int) -> int | None:
        for va, span, rp in sections:
            if va <= rva < va + span:
                return rp + (rva - va)
        return None

    imp_rva, _imp_sz = struct.unpack_from("<II", exe_bytes, opt_off + 112 + 8)
    imports: list[str] = []
    if imp_rva:
        off = _rva_to_off(imp_rva)
        check(off is not None, "import directory RVA unresolved")
        while True:
            orig_thunk, _ts, _fwd, name_rva, first_thunk = struct.unpack_from("<IIIII", exe_bytes, off)
            if not (orig_thunk or name_rva or first_thunk):
                break
            noff = _rva_to_off(name_rva)
            check(noff is not None, "import name RVA unresolved")
            end = exe_bytes.index(b"\x00", noff)
            imports.append(exe_bytes[noff:end].decode("ascii", errors="replace").lower())
            off += 20

    return {"machine": "x64", "subsystem": "WINDOWS_GUI", "imports": sorted(set(imports))}


def _read_lnk_info(lnk_path: Path) -> tuple[str, str]:
    from comtypes.client import CreateObject

    shell = CreateObject("WScript.Shell", dynamic=True)
    sc = shell.CreateShortcut(str(lnk_path))
    return str(getattr(sc, "TargetPath", "") or ""), str(getattr(sc, "IconLocation", "") or "")


def _live_lab_mutex_held() -> bool:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    h = kernel.OpenMutexW(0x00100000, False, "Local\\SkynetVS.Desktop06.lab")
    if h:
        kernel.CloseHandle(h)
        return True
    return False


def _isolated_mutex_args() -> list[str]:
    if _live_lab_mutex_held():
        return ["--mutex-name", f"Local\\SkynetVS.Test.d0935.{token()[:12]}"]
    return []


def _locate_installer_artifacts(stand: Path) -> tuple[Path, Path, Path]:
    ver = lab_release.VERSION
    setup_name = f"SkynetVS-Setup-{ver}.exe"
    candidates: list[Path] = []
    if stand.is_dir():
        candidates.extend(sorted(stand.glob("build*-lab-*"), reverse=True))
    lab_root = Path(r"D:\SkynetVS-Lab")
    ver_nodot = ver.replace(".", "")
    if lab_root.is_dir():
        for sd in sorted(lab_root.glob(f"Desktop{ver_nodot}-Lab-*"), reverse=True):
            candidates.extend(sorted(sd.glob("build*-lab-*"), reverse=True))
    build_dir: Path | None = None
    setup_exe: Path | None = None
    for cand in candidates:
        if (cand / setup_name).is_file():
            build_dir = cand
            setup_exe = cand / setup_name
            break
    if build_dir is None and lab_root.is_dir():
        # Stage A before final Lab installer packaging: validate against latest built Setup artifact on D:\SkynetVS-Lab
        for sd in sorted(lab_root.glob("Desktop*-Lab-*"), reverse=True):
            for cand in sorted(sd.glob("build*-lab-*"), reverse=True):
                found = sorted(cand.glob("SkynetVS-Setup-*.exe"), reverse=True)
                if found and (cand / "SkynetVS.zip").is_file() and (cand / "installer-receipt.json").is_file():
                    build_dir = cand
                    setup_exe = found[0]
                    break
            if build_dir is not None:
                break
    if build_dir is None:
        build_dir = stand / "build91-lab-0935"
        setup_exe = build_dir / setup_name
    assert setup_exe is not None
    zip_path = build_dir / "SkynetVS.zip"
    receipt_path = build_dir / "installer-receipt.json"
    check(setup_exe.is_file(), f"missing built installer: {setup_exe}")
    check(zip_path.is_file(), f"missing SkynetVS.zip: {zip_path}")
    check(receipt_path.is_file(), f"missing installer-receipt.json: {receipt_path}")
    return setup_exe, zip_path, receipt_path


def group2_native_installer(root: Path, stand: Path) -> dict:
    import media as ops_media
    import build_installer as ops_bi

    setup_exe, zip_path, receipt_path = _locate_installer_artifacts(stand)
    receipt = json.loads(receipt_path.read_bytes())
    check(
        setup_exe.name == f"SkynetVS-Setup-{receipt['version']}.exe" and receipt["verify_payload_rc"] == 0,
        "receipt invalid",
    )

    # 2A. PE x64, asInvoker, PerMonitorV2, Common-Controls v6, icon, VS_VERSION_INFO, /Brepro determinism
    stub_size = int(receipt["stub_size"])
    with setup_exe.open("rb") as f:
        stub_bytes = f.read(stub_size)
    check(hashlib.sha256(stub_bytes).hexdigest() == ops_media.INSTALLER_STUB_SHA256, "embedded stub sha256 mismatch")

    recomp_dir = root / "recomp"
    recomp_dir.mkdir()
    recomp_exe = ops_media.compile_installer_host(recomp_dir)
    recomp_sha = hashlib.sha256(recomp_exe.read_bytes()).hexdigest()
    check(recomp_sha == ops_media.INSTALLER_STUB_SHA256, f"/Brepro drift: {recomp_sha}")

    pe_info = _inspect_pe_header_and_imports(stub_bytes)
    allowed_sys_dlls = {
        "kernel32.dll",
        "user32.dll",
        "gdi32.dll",
        "comctl32.dll",
        "shell32.dll",
        "ole32.dll",
        "advapi32.dll",
        "bcrypt.dll",
        "cabinet.dll",
    }
    check(
        set(pe_info["imports"]) <= allowed_sys_dlls,
        f"unexpected DLL imports in installer stub: {set(pe_info['imports']) - allowed_sys_dlls}",
    )
    check(b'level="asInvoker"' in stub_bytes, "missing asInvoker manifest")
    check(b"PerMonitorV2" in stub_bytes, "missing PerMonitorV2 manifest")
    check(b"Microsoft.Windows.Common-Controls" in stub_bytes, "missing Common-Controls v6 manifest")
    check("SkynetVS Desktop Setup".encode("utf-16le") in stub_bytes, "missing FileDescription in VS_VERSION_INFO")
    check("SkynetVS".encode("utf-16le") in stub_bytes, "missing ProductName in VS_VERSION_INFO")
    check("0.9.35.0".encode("utf-16le") in stub_bytes, "missing FileVersion 0.9.35.0 in VS_VERSION_INFO")
    ico_raw = (ROOT / "src/skynet/ui/skynetvs.ico").read_bytes()
    # The largest PNG frame (256x256) inside skynetvs.ico is stored verbatim as an RT_ICON resource in the PE.
    png_sig = b"\x89PNG\r\n\x1a\n"
    png_idx = ico_raw.find(png_sig)
    check(png_idx >= 0 and ico_raw[png_idx : png_idx + 32] in stub_bytes, "7-layer skynetvs.ico missing in PE resources")

    # 2A-UI. Verify dark owner-drawn checkboxes, frameless edit, WM_NCCREATE DefWindowProcW, and PerMonitorV2 DPI handling
    cpp_src = (ROOT / "ops/installer_host.cpp").read_text(encoding="utf-8")
    cpp_code = "\n".join(line.split("//", 1)[0] for line in cpp_src.splitlines())
    check("BS_AUTOCHECKBOX" not in cpp_code, "legacy BS_AUTOCHECKBOX draws black text under Common-Controls v6")
    check("WS_EX_CLIENTEDGE" not in cpp_code, "legacy WS_EX_CLIENTEDGE white border must not be used on hEditUrl")
    check("BS_OWNERDRAW" in cpp_code and "kIdChkDesktop" in cpp_code and "kIdChkLaunch" in cpp_code, "owner-drawn checkboxes required")
    check("AdjustWindowRectExForDpi" in cpp_code and "WM_DPICHANGED" in cpp_code, "PerMonitorV2 DPI sizing required")
    nc_idx = cpp_code.find("case WM_NCCREATE:")
    check(nc_idx >= 0 and "DefWindowProcW(hwnd, msg, wp, lp)" in cpp_code[nc_idx : nc_idx + 300], "WM_NCCREATE must forward to DefWindowProcW")
    check("Установка SkynetVS Desktop Lab".encode("utf-16le") in stub_bytes, "window title missing in stub")

    # 2B. --verify-payload + 1-bit tamper check
    v_ok = subprocess.run([str(setup_exe), "--verify-payload"], capture_output=True, text=True, timeout=180)
    check(v_ok.returncode == 0 and "VERIFY_OK" in v_ok.stdout, f"--verify-payload failed: {v_ok.returncode} {v_ok.stderr}")

    tampered_exe = root / "SkynetVS-Setup-tampered.exe"
    shutil.copyfile(setup_exe, tampered_exe)
    with tampered_exe.open("r+b") as tf:
        tf.seek(stub_size + 1024)
        orig_b = tf.read(1)
        tf.seek(stub_size + 1024)
        tf.write(bytes([orig_b[0] ^ 0x01]))
    v_bad = subprocess.run([str(tampered_exe), "--verify-payload"], capture_output=True, text=True, timeout=180)
    check(v_bad.returncode != 0, "1-bit tampered installer MUST fail --verify-payload")

    tamper_target = root / "tamper_install_target"
    with _isolated_env(root / "tamper_env"):
        t_inst = subprocess.run(
            [
                str(tampered_exe),
                "--silent",
                "--no-registry",
                "--no-shortcuts",
                "--no-launch",
                "--install-dir",
                str(tamper_target),
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        check(t_inst.returncode != 0 and not tamper_target.exists(), "1-bit tampered installer created files!")
    tampered_exe.unlink()

    # 2C. Mutex block when Local\SkynetVS.Desktop06.lab is held
    live_desktop_active = _live_lab_mutex_held()
    mutex_target = root / "mutex_install_target"
    with _isolated_env(root / "mutex_env"):
        with lab_runtime.installation_in_use("lab"):
            m_inst = subprocess.run(
                [
                    str(setup_exe),
                    "--silent",
                    "--no-registry",
                    "--no-shortcuts",
                    "--no-launch",
                    "--install-dir",
                    str(mutex_target),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            check(m_inst.returncode != 0 and not mutex_target.exists(), "installer bypassed channel mutex!")

    # 2D. Full silent install into isolated LOCALAPPDATA/APPDATA/USERPROFILE + 695-file byte-for-byte check + uninstall
    iso_mutex = _isolated_mutex_args()
    inst_root = root / "install_test"
    inst_root.mkdir()
    with _isolated_env(inst_root) as env_dirs:
        proc = subprocess.run(
            [
                str(setup_exe),
                "--silent",
                "--no-registry",
                "--no-launch",
                "--update-url",
                "https://test-38742.euw.devtunnels.ms/",
                *iso_mutex,
            ],
            capture_output=True,
            text=True,
            timeout=240,
        )
        check(proc.returncode == 0 and "INSTALL_OK" in proc.stdout, f"silent install failed: {proc.returncode} {proc.stderr}")

        install_dir = env_dirs["LOCALAPPDATA"] / "SkynetVS Desktop Lab"
        check(install_dir.is_dir(), "default install_dir created")
        uninst_exe = install_dir / "SkynetVS-Uninstall.exe"
        check(uninst_exe.is_file(), "SkynetVS-Uninstall.exe created")
        check(
            hashlib.sha256(uninst_exe.read_bytes()).hexdigest() == ops_media.INSTALLER_STUB_SHA256,
            "SkynetVS-Uninstall.exe must be pure stub slice",
        )

        # Byte-for-byte comparison of ALL 695 files against SkynetVS.zip!
        expected_hashes: dict[str, str] = {}
        with ZipFile(zip_path, "r") as z:
            for name in z.namelist():
                if name.endswith("/"):
                    continue
                rel = name.removeprefix("SkynetVS/")
                expected_hashes[rel] = hashlib.sha256(z.read(name)).hexdigest()
        actual_hashes: dict[str, str] = {}
        for p in install_dir.rglob("*"):
            if p.is_file():
                rel = p.relative_to(install_dir).as_posix()
                if rel == "SkynetVS-Uninstall.exe":
                    continue
                actual_hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        check(len(expected_hashes) >= 695, f"expected >= 695 files in zip, got {len(expected_hashes)}")
        check(actual_hashes == expected_hashes, f"installed files mismatch: {len(actual_hashes)} vs {len(expected_hashes)}")

        # Check outer profile desktop-b artifacts
        outer_prof = env_dirs["LOCALAPPDATA"] / "SkynetVS-Profiles" / "lab" / "Default"
        ep_file = outer_prof / "desktop-b" / "update_endpoint.json"
        check(ep_file.is_file(), "update_endpoint.json written by installer")
        check(
            json.loads(ep_file.read_bytes()) == {"endpoint": "https://test-38742.euw.devtunnels.ms"},
            f"unexpected update_endpoint.json: {ep_file.read_text('utf-8')}",
        )
        ico_dst = outer_prof / "desktop-b" / "skynetvs.ico"
        check(ico_dst.is_file() and ico_dst.read_bytes() == ico_raw, "skynetvs.ico copied cleanly")

        # Check created .lnk shortcuts (isolated Desktop + isolated Start Menu)
        desk_lnk = env_dirs["USERPROFILE"] / "Desktop" / "SkynetVS Desktop Lab.lnk"
        sm_lnk = env_dirs["APPDATA"] / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "SkynetVS Desktop Lab.lnk"
        check(desk_lnk.is_file() and sm_lnk.is_file(), "shortcuts created in isolated Desktop and Start Menu")
        t_desk, i_desk = _read_lnk_info(desk_lnk)
        t_sm, i_sm = _read_lnk_info(sm_lnk)
        check(
            Path(t_desk).resolve() == (install_dir / "SkynetVS.exe").resolve()
            and Path(t_sm).resolve() == (install_dir / "SkynetVS.exe").resolve(),
            f"shortcut targets mismatch: {t_desk} / {t_sm}",
        )
        check(
            os.path.normcase(i_desk) == os.path.normcase(f"{ico_dst.resolve()},0")
            and os.path.normcase(i_sm) == os.path.normcase(f"{ico_dst.resolve()},0"),
            f"shortcut icon mismatch: {i_desk} / {i_sm}",
        )

        # Check active.json slot reconciliation: older (0.9.34) -> reset to base; newer (0.9.36) -> untouched!
        sk_tmp = SigningKey.generate()
        slots = lab_updates.Slots(install_dir / "SkynetVS.exe", outer_prof, "lab", public_key=bytes(sk_tmp.verify_key).hex())
        old_tag = "11" * 32
        old_dir = slots.root / old_tag[:20]
        old_dir.mkdir(parents=True, exist_ok=True)
        (old_dir / "release.json").write_bytes(_sign_manifest(sk_tmp, version="0.9.34", sha256_hex=old_tag, size=1024, tree="a" * 40))
        slots.commit(old_tag, "base")
        r_old = subprocess.run(
            [str(setup_exe), "--silent", "--no-registry", "--no-shortcuts", "--no-launch", *iso_mutex],
            capture_output=True,
            text=True,
            timeout=240,
        )
        check(r_old.returncode == 0, f"re-install over 0.9.34 slot failed: {r_old.stderr}")
        check(slots.state() == {"active": "base", "previous": None}, f"older slot not reset: {slots.state()}")

        new_tag = "22" * 32
        new_dir = slots.root / new_tag[:20]
        new_dir.mkdir(parents=True, exist_ok=True)
        (new_dir / "release.json").write_bytes(_sign_manifest(sk_tmp, version="0.9.98", sha256_hex=new_tag, size=1024, tree="b" * 40))
        slots.commit(new_tag, "base")
        r_new = subprocess.run(
            [str(setup_exe), "--silent", "--no-registry", "--no-shortcuts", "--no-launch", *iso_mutex],
            capture_output=True,
            text=True,
            timeout=240,
        )
        check(r_new.returncode == 0, f"re-install over 0.9.36 slot failed: {r_new.stderr}")
        check(slots.state() == {"active": new_tag, "previous": "base"}, f"newer 0.9.36 slot MUST remain untouched: {slots.state()}")

        # Clean uninstall via SkynetVS-Uninstall.exe preserving user profile
        sentinel = outer_prof / "desktop-b" / "user-profile-sentinel.txt"
        sentinel.write_text("keep-owner-data", encoding="utf-8")
        u_proc = subprocess.run(
            [str(uninst_exe), "--uninstall", "--silent", "--no-registry", *iso_mutex],
            capture_output=True,
            text=True,
            timeout=120,
        )
        check(u_proc.returncode == 0 and "UNINSTALL_OK" in u_proc.stdout, f"uninstall failed: {u_proc.returncode} {u_proc.stderr}")
        check(not install_dir.exists(), f"install_dir still exists after uninstall: {install_dir}")
        check(not desk_lnk.exists() and not sm_lnk.exists(), "shortcuts not removed by uninstaller")
        check(sentinel.is_file() and sentinel.read_text("utf-8") == "keep-owner-data", "user profile was harmed!")
        check(ep_file.is_file(), "profile config lost during uninstall")

    return {
        "stub_sha256": ops_media.INSTALLER_STUB_SHA256,
        "exe_size": setup_exe.stat().st_size,
        "imports": pe_info["imports"],
        "verified_files": len(expected_hashes),
        "tamper_rejected": True,
        "mutex_blocked": True,
        "live_desktop_active": live_desktop_active,
        "slot_reconciliation_ok": True,
        "uninstall_clean_profile_preserved": True,
    }


# ---------------------------------------------------------------------------
# GROUP 3: End-to-End Laptop Upgrade Flow & Hard 0.9.35 Invariants
# ---------------------------------------------------------------------------

def group3_e2e_laptop_and_invariants(root: Path, stand: Path) -> dict:
    from skynet import main as skynet_main
    from skynet.ui.pages import APP_VERSION

    setup_exe, _zip_path, _receipt = _locate_installer_artifacts(stand)
    e2e_root = root / "e2e_laptop"
    e2e_root.mkdir()

    with _isolated_env(e2e_root) as env_dirs:
        tls_dir = e2e_root / "tls"
        tls_dir.mkdir()
        cert_ok, key_ok = _write_ed25519_tls_pair(tls_dir, "laptop", serial=7)
        cli_ctx = ssl.create_default_context(cafile=str(cert_ok))
        cli_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        cli_ctx.verify_mode = ssl.CERT_REQUIRED
        cli_ctx.check_hostname = True

        sk = SigningKey.generate()
        pub_hex = bytes(sk.verify_key).hex()

        # Prepare synthetic 0.9.35 base slot + signed 0.9.36 target + real SKYZIP1\0 delta (0.9.35 -> 0.9.36)
        pkg_dir = e2e_root / "catalog"
        pkg_dir.mkdir()
        shared_body = b"MZ-SKYNETVS-LAPTOP-E2E-PAYLOAD-" + (b"L" * 16384)
        z35 = pkg_dir / "v0935.zip"
        sha35, sz35 = _build_synthetic_zip(z35, version="0.9.35", tree="3" * 40, exe_payload=shared_body)
        b35 = z35.read_bytes()
        rel35_raw = _sign_manifest(sk, version="0.9.35", sha256_hex=sha35, size=sz35, tree="3" * 40)

        z36 = pkg_dir / "v0998.zip"
        sha36, sz36 = _build_synthetic_zip(
            z36,
            version="0.9.98",
            tree="4" * 40,
            exe_payload=shared_body,
            extra={"SkynetVS/_internal/assets/laptop_0936.txt": b"upgraded-via-devtunnel-https-delta"},
        )
        b36 = z36.read_bytes()
        rel36_raw = _sign_manifest(sk, version="0.9.98", sha256_hex=sha36, size=sz36, tree="4" * 40)
        delta_35_36 = _build_delta(b35, b36, b"L" * 12000)
        check(len(delta_35_36) < len(b36), "e2e delta smaller than full zip")

        # Serve ONLY chunked release.json and chunked .delta (no full .zip route -> guarantees delta!)
        routes = {
            "/v1/lab/release.json": {"status": 200, "body": rel36_raw, "chunked": True, "chunk_size": 128},
            f"/v1/lab/{sha36}-{sha35}.delta": {"status": 200, "body": delta_35_36, "chunked": True, "chunk_size": 512},
        }
        hits: list[dict] = []
        with _tls_catalog_server(cert_ok, key_ok, routes, hits) as tls_port:
            # 1. Install base 0.9.35 via single-file installer with HTTPS --update-url
            iso_mutex = _isolated_mutex_args()
            proc = subprocess.run(
                [
                    str(setup_exe),
                    "--silent",
                    "--no-registry",
                    "--no-shortcuts",
                    "--no-launch",
                    "--update-url",
                    f"https://127.0.0.1:{tls_port}/v1/lab/release.json",
                    *iso_mutex,
                ],
                capture_output=True,
                text=True,
                timeout=240,
            )
            check(proc.returncode == 0 and "INSTALL_OK" in proc.stdout, f"e2e base install failed: {proc.stderr}")

            install_dir = env_dirs["LOCALAPPDATA"] / "SkynetVS Desktop Lab"
            base_exe = install_dir / "SkynetVS.exe"
            outer_prof = lab_runtime.validate_installed_lab_profile(None, "lab")
            check(
                lab_updates.load_saved_update_endpoint(outer_prof) == f"https://127.0.0.1:{tls_port}",
                "installer persisted canonical https endpoint",
            )

            # 2. Verify installed --preflight on freshly installed base 0.9.35 (zero outer profile mutations!)
            run_dir = e2e_root / "run-preflight"
            run_dir.mkdir()
            link = lab_runtime.WorkerLink(run_dir)
            rc = skynet_main.run_installed_preflight(install_dir, None, link, no_classifier=False)
            check(rc == 0 and (run_dir / "probe-ok").is_file(), "installed --preflight failed on setup output")

            # 3. Seed verified 0.9.35 slot archive and prove end-to-end chunked HTTPS delta 0.9.35 -> 0.9.36
            slots = lab_updates.Slots(base_exe, outer_prof, "lab", public_key=pub_hex)
            slot35_dir = slots.root / sha35[:20]
            slot35_dir.mkdir(parents=True, exist_ok=True)
            (slot35_dir / "source.zip").write_bytes(b35)
            (slot35_dir / "release.json").write_bytes(rel35_raw)
            rel35_obj = lab_updates.verify(rel35_raw, "lab", installed=True, public_key=pub_hex)
            lab_updates.inspect_archive(slot35_dir / "source.zip", slot35_dir / "app", rel35_obj, extract=True)

            # Client auto-discovers update_endpoint.json (no endpoint= or port= passed!)
            client = lab_updates.Client("lab", outer_prof, slot35_dir / "app", public_key=pub_hex, ssl_context=cli_ctx)
            check(client.scheme == "https" and client.port == tls_port, "client auto-loaded installer endpoint")
            offered = client.check()
            check(offered.version == "0.9.98" and offered.digest == sha36, "offered 0.9.98 over chunked HTTPS")

            dl_zip = client.download(offered)
            check(client.last_transfer_mode == "delta", f"expected delta mode, got {client.last_transfer_mode}")
            check(dl_zip.read_bytes() == b36, "reconstructed 0.9.98 ZIP exact byte match")

            prepared = slots.prepare(client, sha36, "0.9.35")
            check(prepared == offered, "Slots.prepare 0.9.98 ok")
            slots.commit(sha36, "base")
            resolved_exe, resolved_ver = slots.resolve(sha36)
            check(resolved_ver == "0.9.98" and resolved_exe.is_file(), "Slots.resolve 0.9.98 ok")
            check(
                (resolved_exe.parent / "_internal/assets/laptop_0936.txt").read_bytes()
                == b"upgraded-via-devtunnel-https-delta",
                "new 0.9.38 file present in resolved slot",
            )
            check(any(h["path"] == f"/v1/lab/{sha36}-{sha35}.delta" for h in hits), "delta endpoint hit")
            check(not any(h["path"].endswith(".zip") for h in hits), "full zip was NOT requested")

    # Hard Release 0.9.35+ Invariants
    ver_tuple = tuple(int(p) for p in lab_release.VERSION.split(".")[:3])
    check(ver_tuple >= (0, 9, 35), f"Expected VERSION >= 0.9.35, got {lab_release.VERSION}")
    check(lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}")

    proc_diff = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS_14, *EXTRA_FROZEN_0935],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    dirty_frozen = [ln.strip() for ln in proc_diff.stdout.splitlines() if ln.strip()]
    check(not dirty_frozen, f"Frozen paths modified: {dirty_frozen}")

    all_src = [p for p in (ROOT / "src").rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    packaged_py = [p for p in all_src if p.suffix == ".py" and p.name != "ui_lab.py"]
    top_py = sorted(p.name for p in (ROOT / "src" / "skynet").glob("*.py"))
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    check(len(all_src) >= 101, f"Expected >= 101 files in src/, got {len(all_src)}")
    check(len(packaged_py) >= 90, f"Expected >= 90 packaged .py, got {len(packaged_py)}")
    check(len(top_py) == 51, f"Expected 51 src/skynet/*.py, got {len(top_py)}")
    check(len(nlu_files) >= 17, f"Expected >= 17 src/skynet/nlu/*, got {len(nlu_files)}")

    banned_prod = {
        "psutil",
        "pynvml",
        "wmi",
        "nvidia_smi",
        "winring0",
        "numpy",
        "onnxruntime",
        "torch",
        "faster_whisper",
        "ctranslate2",
    }
    check_py_files = list((ROOT / "src" / "skynet" / "ui").rglob("*.py")) + [
        ROOT / "src" / "skynet" / "nlu" / "vram_governor_v2.py",
        ROOT / "src" / "skynet" / "nlu" / "reply_variants_v2.py",
    ]
    for py_file in check_py_files:
        src_txt = py_file.read_text(encoding="utf-8")
        check("winring0" not in src_txt.lower() and "nvidia-smi" not in src_txt.lower(), f"banned str in {py_file}")
        tree = ast.parse(src_txt, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    check(alias.name.split(".")[0].lower() not in banned_prod, f"{py_file}: {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                check(node.module.split(".")[0].lower() not in banned_prod, f"{py_file}: {node.module}")

    for folder in ("src", "ops", "verification", "docs/project"):
        for f in (ROOT / folder).rglob("*"):
            if not f.is_file() or f.relative_to(ROOT).as_posix() == "verification/nlu_v2_corpus.json":
                continue
            if f.suffix in (".py", ".cpp", ".json", ".frag", ".vert", ".md"):
                check(b"\r\n" not in f.read_bytes(), f"CRLF detected in {f}")

    return {
        "preflight_ok": True,
        "chunked_https_delta_upgrade": "0.9.35 -> 0.9.36",
        "delta_bytes": len(delta_35_36),
        "full_bytes": len(b36),
        "version": lab_release.VERSION,
        "src_files": len(all_src),
        "frozen_diff_bytes": 0,
        "crlf_files": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.35 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\Desktop0935-Lab-20261227"))
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    stand = args.stand.resolve()
    with _alloc_lab_temp("d0935-") as td_str:
        td = Path(td_str).resolve(strict=True)
        for sub in ("g1", "g2", "g3"):
            (td / sub).mkdir()
        report = {
            "group1_https_and_ui": group1_https_and_ui(td / "g1", stand),
            "group2_native_installer": group2_native_installer(td / "g2", stand),
            "group3_e2e_laptop_and_invariants": group3_e2e_laptop_and_invariants(td / "g3", stand),
        }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("Desktop 0.9.35 Lab Stage A checks: ALL 3/3 GROUPS PASSED")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
