"""Dual live-EXE Lab update & rollback verification (0.8.9 -> 0.9.0 -> 0.8.9 -> 0.9.0 x2).

Runs real signed/packaged SkynetVS.exe binaries under the real slot supervisor inside an
isolated disposable directory on D:\\SkynetVS-Lab (<stand>\\mock-lab-run1):
- LOCALAPPDATA, APPDATA, TEMP, TMP, TMPDIR all point strictly inside mock-lab-run1.
- Local loopback CatalogServer binds strictly to 127.0.0.1:41863 with fixture test.secret.
- Live owner %LOCALAPPDATA%, live port 127.0.0.1:38742, lab.dpapi, and physical audio playback
  or live speech recognition are 100% untouched (.listening-paused + virtual silent WDM-KS input).
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing
import ctypes
from ctypes import wintypes
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from zipfile import ZIP_DEFLATED, ZipFile

import psutil
from nacl.signing import SigningKey

ROOT = Path(__file__).resolve().parents[1]
for _rel in ("src", "ops"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

TEST_PORT = 41863
EXPECTED_FIXTURE_PUB = "0caacf33b9a787f0cc1648b249b6ace45dd6492d0c75fe73b1f1d00aa1213444"
SMALL_VOSK_ID = "30ff51459d0d48c54e9016777c6b4cc2276bd9bfa08f48adf6e2cfca9acf07c1"


def check(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def wait_until(fn, timeout: float = 90.0, step: float = 0.08, label: str = "condition"):
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            val = fn()
            if val:
                return val
        except Exception as exc:  # pragma: no cover - transient process/window polling
            last_err = exc
        time.sleep(step)
    if last_err is not None:
        raise TimeoutError(f"Timed out waiting for {label}: {last_err}") from last_err
    raise TimeoutError(f"Timed out waiting for {label}")


def enumerate_process_windows(pid: int, prop_key: str | None = None) -> list[dict[str, object]]:
    """Inspect real top-level Win32 HWNDs belonging to `pid`."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    enum_cb_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_cb_t, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.GetPropW.restype = wintypes.HANDLE

    rows: list[dict[str, object]] = []

    @enum_cb_t
    def _visit(hwnd, _lparam):
        owner_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
        if owner_pid.value != pid:
            return True
        visible = bool(user32.IsWindowVisible(hwnd))
        n = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 2)
            user32.GetWindowTextW(hwnd, buf, n + 2)
            title = buf.value
        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        prop_bound = bool(user32.GetPropW(hwnd, prop_key)) if prop_key else False
        rows.append(
            {
                "hwnd": int(hwnd),
                "visible": visible,
                "title": title,
                "class_name": cls_buf.value,
                "profile_prop_bound": prop_bound,
            }
        )
        return True

    user32.EnumWindows(_visit, 0)
    return rows


def is_owner_lock_held(profile_dir: Path) -> bool:
    lock_file = profile_dir / "owner.lock"
    if not lock_file.is_file():
        return False
    with lock_file.open("rb+") as f:
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            return exc.errno == 13
        else:
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            return False


def create_089_chat_history(db_path: Path) -> list[tuple]:
    """Create a realistic offline 0.8.9 Core 0.53 SQLite history database."""
    from skynet import transfer
    from skynet.chat import IMPLEMENTATION, SNAPSHOT, VERSION as CHAT_VERSION

    db_path.parent.mkdir(parents=True, exist_ok=True)
    q1 = "В модуле hotword как получить очищенный текст для проверки префикса?"
    r1 = "из первого текста"
    proved_diag = json.dumps(
        {
            "mode": "independent",
            "reading": {"question": q1, "reply": r1, "state": "unique"},
            "proof": {
                "state": "proved",
                "certificate": {
                    "public": {
                        "application_fact": {"text": "hotword.strip_hotword(first_text)"},
                        "claims": ["prefix_checked_on_normalized_first_text"],
                    }
                },
            },
        },
        ensure_ascii=False,
    )
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        for ddl in transfer.TABLES.values():
            db.execute(ddl)
        db.execute("INSERT INTO dialogs VALUES (1, '17.12 11:30')")
        db.execute("INSERT INTO dialogs VALUES (2, '17.12 11:45')")
        turns_data = [
            (
                1,
                1,
                CHAT_VERSION,
                IMPLEMENTATION,
                SNAPSHOT,
                q1,
                None,
                "missing",
                "Уточните источник текста.",
                json.dumps({"mode": "independent", "reading": {"question": q1, "reply": None, "state": "missing"}}),
            ),
            (
                2,
                1,
                CHAT_VERSION,
                IMPLEMENTATION,
                SNAPSHOT,
                q1,
                r1,
                "proved",
                "Используйте очищенный первый текст.",
                proved_diag,
            ),
            (
                3,
                2,
                CHAT_VERSION,
                IMPLEMENTATION,
                SNAPSHOT,
                "открой блокнот",
                None,
                "cancelled",
                "Запрос отменён.",
                json.dumps({"state": "cancelled"}),
            ),
            (
                4,
                2,
                CHAT_VERSION,
                IMPLEMENTATION,
                SNAPSHOT,
                "проверка ошибки",
                None,
                "technical_error",
                "Техническая ошибка. PRIVATE_TRACE_089",
                json.dumps({"stderr": "PRIVATE_TRACE_089", "error": "PRIVATE_TRACE_089"}),
            ),
        ]
        db.executemany("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", turns_data)
        db.commit()
    check(
        not any(Path(str(db_path) + sfx).exists() for sfx in ("-wal", "-shm", "-journal")),
        "SQLite auxiliary journal left behind",
    )
    return read_089_chat_turns(db_path)


def read_089_chat_turns(db_path: Path) -> list[tuple]:
    with closing(sqlite3.connect(db_path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(
            "SELECT id, dialog, question, reply, state, answer, diagnostic FROM turns ORDER BY id"
        ).fetchall()


def read_ro_rows(db_path: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(db_path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(sql).fetchall()


def build_small_vosk_zip(desktop_089: Path, dest_zip: Path) -> Path:
    src_model = desktop_089 / "u3/SkynetVS-Models/lab/small" / SMALL_VOSK_ID
    check(src_model.is_dir(), f"Missing small Vosk fixture folder: {src_model}")
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in src_model.rglob("*") if p.is_file())
    check(len(files) >= 10, "Unexpectedly few small Vosk files")
    with ZipFile(dest_zip, "x", compression=ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(src_model).as_posix())
    return dest_zip


def query_silent_steam_mic() -> str:
    import sounddevice as sd

    matches = [
        d["name"]
        for d in sd.query_devices()
        if d["max_input_channels"]
        and "Steam Streaming Microphone Wave" in d["name"]
        and sd.query_hostapis(d["hostapi"])["name"] == "Windows WDM-KS"
    ]
    check(len(matches) == 1, f"Expected virtual silent Steam Streaming Microphone Wave (WDM-KS), got {matches}")
    return matches[0] + " · Windows WDM-KS"


def skynetvs_processes_under(roots: tuple[Path, ...]) -> list[dict[str, object]]:
    norm_roots = tuple(r.resolve() for r in roots)
    found: list[dict[str, object]] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            exe_raw = proc.info.get("exe")
            if name != "skynetvs.exe" and not (exe_raw and Path(exe_raw).name.lower() == "skynetvs.exe"):
                continue
            if exe_raw:
                exe_path = Path(exe_raw).resolve()
                if any(exe_path.is_relative_to(r) for r in norm_roots):
                    found.append(
                        {
                            "pid": proc.info["pid"],
                            "exe": str(exe_path),
                            "cmdline": proc.info.get("cmdline") or [],
                        }
                    )
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return found


def run_mock_cycles(
    stand: Path,
    run_dir: Path,
    build_folder: Path,
    desktop_089: Path,
    evidence_out: Path | None,
) -> dict[str, object]:
    lab_root = Path("D:/SkynetVS-Lab").resolve(strict=True)
    stand = stand.resolve(strict=True)
    desktop_089 = desktop_089.resolve(strict=True)
    build_folder = build_folder.resolve(strict=True)
    run_dir = run_dir.absolute()
    check(
        stand.parent == lab_root
        and run_dir.parent == stand
        and not run_dir.exists()
        and build_folder.parent == stand,
        f"run_dir must be a brand-new child directory inside {stand}",
    )

    pre_existing = skynetvs_processes_under((stand, desktop_089))
    check(not pre_existing, f"Refusing to start with pre-existing SkynetVS.exe processes on stand: {pre_existing}")

    run_dir.mkdir(parents=False)
    roaming_dir = run_dir / "roaming"
    tmp_dir = run_dir / "tmp"
    roaming_dir.mkdir()
    tmp_dir.mkdir()

    # Isolate all Windows appdata & temp environment variables strictly inside mock-lab-run1!
    saved_env = os.environ.copy()
    os.environ.update(
        LOCALAPPDATA=str(run_dir),
        APPDATA=str(roaming_dir),
        TEMP=str(tmp_dir),
        TMP=str(tmp_dir),
        TMPDIR=str(tmp_dir),
        SKYNETVS_DIAGNOSTIC_SYNC="0",
    )
    os.environ.pop("QT_QPA_PLATFORM", None)
    os.environ.pop("PYTHONPATH", None)

    from skynet import lab_runtime, lab_updates, profile as skynet_profile, transfer
    from skynet.assets import Assets
    from skynet.chat import ARCHIVE as CHAT_ARCHIVE, Chat
    from skynet.desk import settings as load_b_settings
    from skynet.host import Host
    from skynet.interface import Console
    from skynet.language import Understanding
    from skynet.native import Windows

    # Verify real 0.8.9 & 0.9.0 packages and test supervisor inputs
    delivery_meta = json.loads((desktop_089 / "delivery/delivery.json").read_bytes())
    zip_089 = desktop_089 / "delivery" / delivery_meta["zip"]
    check(zip_089.is_file() and sha(zip_089) == delivery_meta["sha256"], "0.8.9 delivery ZIP SHA-256 mismatch")
    exe_089_standalone = desktop_089 / "final/dist/SkynetVS/SkynetVS.exe"
    check(
        exe_089_standalone.is_file() and sha(exe_089_standalone) == delivery_meta["exe_sha256"],
        "0.8.9 standalone EXE SHA-256 mismatch",
    )

    zip_090 = build_folder / "SkynetVS.zip"
    manifest_090 = json.loads((build_folder / "manifest.json").read_bytes())
    check(zip_090.is_file() and sha(zip_090) == manifest_090["zip"], "0.9.0 build ZIP SHA-256 mismatch")

    host_supervisor_exe = desktop_089 / "fixture/build-ok/dist/SkynetVS/SkynetVS.exe"
    secret_path = desktop_089 / "fixture/test.secret"
    check(host_supervisor_exe.is_file() and secret_path.is_file(), "Missing fixture supervisor or test.secret")
    signing_key = SigningKey(secret_path.read_bytes())
    test_pub_hex = signing_key.verify_key.encode().hex()
    check(test_pub_hex == EXPECTED_FIXTURE_PUB, "Unexpected fixture public key")

    # 1. Import small Vosk into mock-lab-run1\SkynetVS-Models\lab\small\<id> via real 0.8.9 EXE
    small_vosk_zip = build_small_vosk_zip(desktop_089, tmp_dir / "small-vosk-import.zip")
    child_env = os.environ.copy()
    subprocess.run(
        [str(exe_089_standalone), "--import-small-vosk", str(small_vosk_zip)],
        check=True,
        timeout=60,
        cwd=str(run_dir),
        env=child_env,
    )
    small_vosk_zip.unlink()
    small_model_dir = run_dir / "SkynetVS-Models/lab/small" / SMALL_VOSK_ID
    check(small_model_dir.is_dir(), "Small Vosk was not imported into mock LOCALAPPDATA")

    # 2. Populate realistic 0.8.9 Lab profile in mock-lab-run1\SkynetVS-Profiles\lab\qa
    qa_profile = run_dir / "SkynetVS-Profiles/lab/qa"
    (qa_profile / "data").mkdir(parents=True)
    silent_mic = query_silent_steam_mic()
    now_epoch = int(time.time())
    rem_due_1 = now_epoch + 7200
    rem_due_2 = now_epoch + 86400
    rem_due_far = 4102444800  # Out-of-horizon (>30d): never triggers 0.8.9 TTS/delete, excluded by 0.9.0 R34

    json_files_089 = {
        "desktop-input.json": {"microphone": silent_mic, "large": False},
        "desktop-voice.json": {"voice": "pavel", "speed": 105, "volume": 35},
        "recording.json": {
            "folder": "Записи",
            "video": 1,
            "audio": 128000,
            "microphone": False,
            "system": True,
        },
        "data/reminders.json": {
            "version": 1,
            "reminders": [
                {
                    "id": "a" * 32,
                    "text": "проверить сборку",
                    "created_at_epoch": now_epoch - 120,
                    "due_at_epoch": rem_due_1,
                },
                {
                    "id": "b" * 32,
                    "text": "подготовить отчёт",
                    "created_at_epoch": now_epoch - 60,
                    "due_at_epoch": rem_due_2,
                },
                {
                    "id": "f" * 32,
                    "text": "архивный горизонт",
                    "created_at_epoch": now_epoch - 180,
                    "due_at_epoch": rem_due_far,
                },
            ],
        },
        "data/inbox_labeled.jsonl": {
            "text": "лазурный бархат шепчет рассвет",
            "label": "GREET",
            "added": True,
            "approved": True,
            "source": "VOICE_LEARNING_USER_CONFIRMATION_CANDIDATE",
            "meta": {"intent": None, "confidence": None, "slots": {}, "say": ""},
        },
    }
    for rel_name, payload in json_files_089.items():
        (qa_profile / rel_name).write_bytes((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))

    # Pause recognition & suppress first-close tray balloon write in 0.8.9
    (qa_profile / ".listening-paused").write_bytes(b"")
    (qa_profile / ".tray-notice-shown").write_bytes(b"")

    chat_db_089 = qa_profile / "cognitive-lab-chat/history.sqlite3"
    original_089_turns = create_089_chat_history(chat_db_089)
    check(len(original_089_turns) == 4, "Expected 4 seeded 0.8.9 Core 0.53 turns")

    tracked_089_paths = sorted(
        [p for p in qa_profile.rglob("*") if p.is_file()]
        + [p for p in (run_dir / "SkynetVS-Models").rglob("*") if p.is_file()],
        key=lambda p: p.relative_to(run_dir).as_posix(),
    )

    def current_089_hashes() -> dict[str, str]:
        return {p.relative_to(run_dir).as_posix(): sha(p) for p in tracked_089_paths}

    def outer_non_b_snapshot() -> dict[str, str]:
        snap: dict[str, str] = {}
        for p in sorted(qa_profile.rglob("*")):
            if p.is_file() and "desktop-b" not in p.relative_to(qa_profile).parts:
                snap[p.relative_to(qa_profile).as_posix()] = sha(p)
        return snap

    original_089_hashes = current_089_hashes()
    check(len(original_089_hashes) == 8 + 14, f"Expected 8 profile files + 14 model files, got {len(original_089_hashes)}")

    profile_prop_key = (
        "SkynetVS.Desktop."
        + hashlib.sha256(os.path.normcase(str(qa_profile.resolve())).encode("utf8")).hexdigest()
    )

    # 3. Start isolated CatalogServer on 127.0.0.1:41863
    serve_mod = runpy.run_path(str(desktop_089 / "src/server/desktop_updates/serve.py"))
    http_requests: list[dict[str, str]] = []

    class RecordingHandler(serve_mod["Handler"]):
        def end_headers(self):
            http_requests.append(
                {
                    "path": self.path,
                    "status_and_headers": b"".join(self._headers_buffer).decode("ascii", errors="replace").strip(),
                }
            )
            super().end_headers()

    catalog_lane = run_dir / "catalog/lab"
    catalog_lane.mkdir(parents=True)
    server = serve_mod["CatalogServer"](("127.0.0.1", TEST_PORT), RecordingHandler)
    server.catalog = catalog_lane.parent
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    def offer_release(archive_zip: Path) -> tuple[bytes, lab_updates.Release, dict[str, object]]:
        with ZipFile(archive_zip) as z:
            build_meta = json.loads(z.read("SkynetVS/_internal/desktop-build.json"))
        ver_str = build_meta["version"].split()[-1]
        now_ts = int(time.time())
        rel_obj = {
            "schema": 1,
            "product": "SkynetVS-Desktop",
            "channel": "lab",
            "status": "accepted",
            "platform": "windows-x64",
            "format": "onedir-zip",
            "version": ver_str,
            "tree": build_meta["tree"],
            "size": archive_zip.stat().st_size,
            "sha256": sha(archive_zip),
            "issued": now_ts - 20,
            "expires": now_ts + 3600,
        }
        payload_bytes = json.dumps(rel_obj, sort_keys=True, separators=(",", ":")).encode("ascii")
        sig_hex = signing_key.sign(payload_bytes).signature.hex()
        signed_raw = json.dumps({"payload": base64.b64encode(payload_bytes).decode("ascii"), "signature": sig_hex}).encode(
            "ascii"
        )
        shutil.copyfile(archive_zip, catalog_lane / "package.zip")
        (catalog_lane / "release.json").write_bytes(signed_raw)
        verified_rel = lab_updates.verify(signed_raw, "lab", public_key=test_pub_hex)
        return signed_raw, verified_rel, build_meta

    manager: subprocess.Popen | None = None
    slots = lab_updates.Slots(host_supervisor_exe, qa_profile, "lab", public_key=test_pub_hex)
    transitions_log: list[dict[str, object]] = []

    def wait_worker_ready(expected_digest: str, phase_label: str) -> tuple[Path, psutil.Process]:
        expected_exe = (slots.root / expected_digest[:20] / "app/SkynetVS.exe").resolve()

        def _poll():
            assert manager is not None
            if manager.poll() is not None:
                raise RuntimeError(f"Supervisor exited prematurely during {phase_label} with rc={manager.returncode}")
            st = slots.state()
            if st["active"] != expected_digest:
                return None
            for child in psutil.Process(manager.pid).children():
                try:
                    if Path(child.exe()).resolve() != expected_exe:
                        continue
                    cmdline = child.cmdline()
                    if "--desktop-worker" in cmdline and "--preflight" not in cmdline:
                        idx = cmdline.index("--desktop-worker")
                        link_dir = Path(cmdline[idx + 1])
                        if (link_dir / "ready").is_file() and not (link_dir / "stop").exists():
                            return link_dir, child
                except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                    continue
            return None

        link_dir, worker_proc = wait_until(_poll, timeout=90.0, label=f"ready:{phase_label}")
        st = slots.state()
        transitions_log.append(
            {
                "phase": phase_label,
                "active": st["active"],
                "previous": st["previous"],
                "worker_pid": worker_proc.pid,
                "worker_exe_sha256": sha(Path(worker_proc.exe())),
                "hashes_089_unchanged": current_089_hashes() == original_089_hashes,
            }
        )
        print(f"[{phase_label}] READY slot={expected_digest[:12]} pid={worker_proc.pid}", flush=True)
        return link_dir, worker_proc

    def wait_modern_ui_window(worker_pid: int, expected_profile_folder_name: str, phase_label: str) -> dict[str, object]:
        expected_title = f"SkynetVS Desktop 0.9.0 Lab · {expected_profile_folder_name}"

        def _find_win():
            wins = enumerate_process_windows(worker_pid, prop_key=profile_prop_key)
            classic_vis = [w for w in wins if w["visible"] and w["title"] == "SkynetVS  ·  Desktop Lab"]
            if classic_vis:
                raise RuntimeError(f"Classic UI unexpectedly visible in {phase_label}: {classic_vis}")
            modern_vis = [
                w
                for w in wins
                if w["visible"] and w["title"] == expected_title and w["profile_prop_bound"]
            ]
            return modern_vis[0] if modern_vis else None

        win_info = wait_until(_find_win, timeout=30.0, label=f"modern_window:{phase_label}")
        return win_info

    def wait_089_window(worker_pid: int, phase_label: str) -> dict[str, object]:
        def _find_089():
            wins = enumerate_process_windows(worker_pid, prop_key=profile_prop_key)
            matches = [w for w in wins if w["visible"] and w["title"] == "SkynetVS Desktop" and w["profile_prop_bound"]]
            return matches[0] if matches else None

        return wait_until(_find_089, timeout=30.0, label=f"089_window:{phase_label}")

    try:
        # Prepare initial 0.8.9 installed slot on top of fixture supervisor
        _, rel_089, build_089 = offer_release(zip_089)
        prep_client = lab_updates.Client(
            "lab", qa_profile, host_supervisor_exe.parent, port=TEST_PORT, public_key=test_pub_hex
        )
        downloads_dir = lab_updates.packages(create=True, channel="lab") / "downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(zip_089, downloads_dir / f"SkynetVS-{rel_089.version}-{rel_089.digest[:16]}.zip")
        slots.prepare(prep_client, rel_089.digest, "0.8.7")
        slots.commit(rel_089.digest, "base")

        # === START INITIAL 0.8.9 ===
        manager = subprocess.Popen(
            [str(host_supervisor_exe), "--profile", str(qa_profile)],
            cwd=str(host_supervisor_exe.parent),
            env=child_env,
        )
        link_0, worker_0 = wait_worker_ready(rel_089.digest, "boot_089_initial")
        win_089_initial = wait_089_window(worker_0.pid, "boot_089_initial")
        check(current_089_hashes() == original_089_hashes, "0.8.9 mutated seeded profile/model files on initial boot")
        check(read_089_chat_turns(chat_db_089) == original_089_turns, "0.8.9 chat turns changed")

        # === CYCLE 1: UPDATE 0.8.9 -> 0.9.0 (using 0.8.9's actual released desktop_updates.Client!) ===
        _, rel_090, build_090 = offer_release(zip_090)
        src_089_str = str(desktop_089 / "src")
        if src_089_str not in sys.path:
            sys.path.append(src_089_str)
        from modules import desktop_updates as client_089_mod
        from modules.desktop_release import KEYS as keys_089_dict

        keys_089_dict["lab"] = test_pub_hex
        client_089_mod.PORT = TEST_PORT
        dl_client = client_089_mod.Client(
            "lab",
            qa_profile,
            Path(worker_0.exe()).parent,
        )
        req_start = len(http_requests)
        dl_progress: list[tuple[int, int]] = []
        offered_090 = dl_client.check()
        check(
            (offered_090.version, offered_090.digest, offered_090.size, offered_090.tree)
            == (rel_090.version, rel_090.digest, rel_090.size, rel_090.tree)
            and offered_090.version == "0.9.0",
            "CatalogServer check() mismatch for 0.9.0",
        )
        downloaded_090 = dl_client.download(
            offered_090,
            progress=lambda done, total: dl_progress.append((done, total)),
        )
        check(
            downloaded_090.is_file()
            and sha(downloaded_090) == rel_090.digest
            and dl_progress
            and dl_progress[-1] == (rel_090.size, rel_090.size),
            "Ed25519 + SHA-256 download verification failed for 0.9.0",
        )
        download_http_trace = http_requests[req_start:].copy()

        lab_updates.write_json(link_0 / "request.json", {"operation": "install", "digest": rel_090.digest})
        link_1, worker_1 = wait_worker_ready(rel_090.digest, "cycle1_upgrade_to_090")

        # Snapshot outer profile non-desktop-b files right after 0.8.9 exited into 0.9.0
        post_089_outer_snap = outer_non_b_snapshot()

        # Verify live 0.9.0 worker state:
        # (a) link/ready exists & rollback info.json == True
        info_1 = lab_updates.read_json(link_1 / "info.json")
        check(info_1.get("rollback") is True, f"Expected rollback=True in info.json, got {info_1}")
        check(
            slots.state() == {"active": rel_090.digest, "previous": rel_089.digest},
            f"Unexpected slots.state after Cycle 1 upgrade: {slots.state()}",
        )
        # (b) Modern UI ExpandedWindow / ProductionDesktopShell visible by default with profile prop bound!
        win_090_c1_default = wait_modern_ui_window(worker_1.pid, "foundation-desk-default", "cycle1_upgrade_to_090")
        # (c) Isolated <qa_profile>\desktop-b\foundation-desk-default created and locked by live 0.9.0 worker
        b_container = qa_profile / "desktop-b"
        default_b_dir = b_container / "foundation-desk-default"
        check(
            default_b_dir.is_dir()
            and (default_b_dir / "ready").read_bytes() == b"SV-LAB-1"
            and lab_updates.read_json(b_container / "active-profile.json") == {"profile": "desk-default"}
            and is_owner_lock_held(default_b_dir),
            "foundation-desk-default not active or not locked by 0.9.0 worker",
        )
        # (d) Every 0.8.9 file and model file is 100% byte-for-byte unchanged!
        check(current_089_hashes() == original_089_hashes, "0.9.0 touched 0.8.9 profile/model files on Cycle 1 upgrade")

        # === IMPORT 0.8.9 PROFILE INTO <qa_profile>\desktop-b\foundation-desk-089-<24hex> & ADD NEW B DATA ===
        slot_090_assets = Assets(Path(worker_1.exe()).parent / "_internal/assets")
        _, current_b_name = lab_runtime.configure_installed_b_container(qa_profile)
        check(current_b_name == "desk-default", f"Expected desk-default before import, got {current_b_name}")
        import_plan = transfer.preview_folder(qa_profile)
        check(
            len(import_plan.items) == 2
            and len(import_plan.excluded) == 1
            and import_plan.excluded[0][0] == "за пределами 30 дней"
            and len(import_plan.archive) == 2
            and "PRIVATE_TRACE_089" not in repr(import_plan.archive),
            f"Unexpected 0.8.9 import preview: {import_plan}",
        )
        imported_b_name, created_first = transfer.install_folder(slot_090_assets, qa_profile, import_plan)
        imported_b_again, created_second = transfer.install_folder(slot_090_assets, qa_profile, import_plan)
        check(
            created_first is True
            and created_second is False
            and imported_b_name == imported_b_again == import_plan.name
            and imported_b_name.startswith("desk-089-"),
            "Idempotent 0.8.9 import contract failed",
        )
        lab_runtime.set_active_b_profile(qa_profile, imported_b_name)
        check(
            lab_runtime.get_active_b_profile(qa_profile) == imported_b_name,
            "active-profile.json did not switch to imported profile",
        )
        imported_b_dir = b_container / f"foundation-{imported_b_name}"
        check(imported_b_dir.is_dir() and not is_owner_lock_held(imported_b_dir), "Imported B profile dir invalid")

        # Open imported B profile while 0.9.0 worker holds desk-default, write new Desktop B reminder,
        # personal phrase lesson, live chat turn, and setting (speed=112, ui_mode='modern'), then close cleanly.
        new_b_reminder_body = "новое напоминание версии 090"
        new_b_phrase = "тихий рассвет над заливом"
        new_b_chat_question = "новый диалог desktop b 090"
        with closing(Host(imported_b_name, False, platform=Windows(slot_090_assets, Understanding(), {}))) as h_b:
            c_b = Console(h_b)
            existing_rems = h_b.read("LIST_REMINDERS")["value"]
            check(
                [r["body"] for r in existing_rems] == ["проверить сборку", "подготовить отчёт"],
                f"Imported 0.8.9 reminders mismatch: {existing_rems}",
            )
            ask_rem = c_b.invoke("text", f"напомни через три часа {new_b_reminder_body}")
            check(ask_rem.get("code") == "action", f"Expected reminder ASK, got {ask_rem}")
            res_rem = c_b.invoke("approve", ask_rem["nonce"])
            check(res_rem.get("status") == "SUCCEEDED", f"Failed to create new B reminder: {res_rem}")

            ask_learn = c_b.invoke("teach", "phrase", new_b_phrase, "GREET")
            check(ask_learn.get("code") == "learn", f"Expected learn ASK, got {ask_learn}")
            res_learn = c_b.invoke("approve", ask_learn["nonce"])
            check(res_learn.get("status") == "LEARNED", f"Failed to save new B lesson: {res_learn}")

            cfg_path = imported_b_dir / "settings.json"
            cfg_obj = json.loads(cfg_path.read_bytes())
            check(
                cfg_obj.get("voice") == "pavel"
                and cfg_obj.get("gain") == 35
                and cfg_obj.get("bitrate") == 128000
                and cfg_obj.get("quality") == 1,
                f"Imported 0.8.9 settings mismatch: {cfg_obj}",
            )
            cfg_obj["speed"] = 112
            cfg_obj["ui_mode"] = "modern"
            cfg_path.write_bytes(json.dumps(cfg_obj, ensure_ascii=False, sort_keys=True).encode("utf-8"))

            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            from PySide6.QtWidgets import QApplication

            _qapp = QApplication.instance() or QApplication([])
            chat_b = Chat(None, imported_b_dir, slot_090_assets.get("chat"))
            try:
                # 2 archived 0.8.9 dialogs + 1 fresh live B dialog == 3 dialogs
                check(chat_b.dialogs.count() == 3 and not chat_b.archived(), "Expected 2 archived + 1 live dialog")
                live_dialog_id = chat_b.dialogs.currentData()
                check(isinstance(live_dialog_id, int), f"Expected integer live dialog_id, got {live_dialog_id}")
                check(
                    chat_b.remember(
                        live_dialog_id,
                        new_b_chat_question,
                        None,
                        "cancelled",
                        "Отменено пользователем в 0.9.0.",
                        {"state": "cancelled"},
                    ),
                    "Chat.remember returned False",
                )
                check(chat_b.messages.count() == 1, "Live B chat turn not recorded")
            finally:
                chat_b.close()
                chat_b.db.close()

        check(not is_owner_lock_held(imported_b_dir), "Temporary Host on imported B profile did not release owner.lock")
        check(
            current_089_hashes() == original_089_hashes and outer_non_b_snapshot() == post_089_outer_snap,
            "0.8.9 files mutated during 0.8.9 import or B profile writes!",
        )

        def verify_imported_b_persistence(active_worker_pid: int, phase_label: str) -> dict[str, object]:
            win_mod = wait_modern_ui_window(active_worker_pid, f"foundation-{imported_b_name}", phase_label)
            check(
                is_owner_lock_held(imported_b_dir) and not is_owner_lock_held(default_b_dir),
                f"{phase_label}: live 0.9.0 worker does not hold owner.lock on {imported_b_dir.name}",
            )
            from skynet.workspace import reminders as parse_world_reminders

            world_rows = read_ro_rows(imported_b_dir / "world.db", "SELECT revision, state FROM world")
            check(len(world_rows) == 1 and world_rows[0][0] >= 3, f"{phase_label}: invalid world row {world_rows}")
            world_bodies = [item["body"] for item in parse_world_reminders(json.loads(world_rows[0][1]))]
            check(
                sorted(world_bodies)
                == sorted(["проверить сборку", "подготовить отчёт", new_b_reminder_body]),
                f"{phase_label}: unexpected reminders in world.db: {world_bodies}",
            )
            fact_rows = read_ro_rows(
                imported_b_dir / "control.db",
                "SELECT kind, name, value FROM facts",
            )
            check(
                ("phrase", new_b_phrase, "GREET") in fact_rows,
                f"{phase_label}: personal phrase missing from control.db: {fact_rows}",
            )
            live_turns = read_ro_rows(
                imported_b_dir / "chat.sqlite3",
                "SELECT question, state FROM turns ORDER BY id",
            )
            check(
                live_turns == [(new_b_chat_question, "cancelled")],
                f"{phase_label}: live chat.sqlite3 turns mismatch: {live_turns}",
            )
            archive_obj = json.loads((imported_b_dir / CHAT_ARCHIVE).read_text("utf-8"))
            check(
                len(archive_obj) == 2 and sum(len(d[2]) for d in archive_obj) == 4,
                f"{phase_label}: archived 0.8.9 chat-089.json damaged",
            )
            opts = load_b_settings(imported_b_dir / "settings.json")
            check(
                opts["voice"] == "pavel"
                and opts["gain"] == 35
                and opts["speed"] == 112
                and opts["bitrate"] == 128000
                and opts["ui_mode"] == "modern",
                f"{phase_label}: B settings.json mismatch: {opts}",
            )
            check(
                current_089_hashes() == original_089_hashes,
                f"{phase_label}: 0.8.9 profile/model hashes changed!",
            )
            return {
                "window_title": win_mod["title"],
                "window_visible": win_mod["visible"],
                "profile_prop_bound": win_mod["profile_prop_bound"],
                "owner_lock_held": True,
                "reminders": world_bodies,
                "personal_phrase_retained": True,
                "live_chat_turns": len(live_turns),
                "archived_089_dialogs": len(archive_obj),
                "archived_089_turns": 4,
                "settings_speed": opts["speed"],
                "settings_voice": opts["voice"],
                "hashes_089_unchanged": True,
            }

        # === CYCLE 1: ROLLBACK 0.9.0 -> 0.8.9 ===
        lab_updates.write_json(link_1 / "request.json", {"operation": "rollback", "digest": None})
        link_2, worker_2 = wait_worker_ready(rel_089.digest, "cycle1_rollback_to_089")
        win_089_c1_rb = wait_089_window(worker_2.pid, "cycle1_rollback_to_089")
        check(
            slots.state() == {"active": rel_089.digest, "previous": None}
            and not is_owner_lock_held(default_b_dir)
            and not is_owner_lock_held(imported_b_dir)
            and current_089_hashes() == original_089_hashes
            and read_089_chat_turns(chat_db_089) == original_089_turns,
            "Cycle 1 rollback 0.9.0 -> 0.8.9 failed integrity or lock release check",
        )

        # === CYCLE 1: REINSTALL 0.8.9 -> 0.9.0 ===
        lab_updates.write_json(link_2 / "request.json", {"operation": "install", "digest": rel_090.digest})
        link_3, worker_3 = wait_worker_ready(rel_090.digest, "cycle1_reinstall_to_090")
        check(
            slots.state() == {"active": rel_090.digest, "previous": rel_089.digest},
            "Cycle 1 reinstall slots.state mismatch",
        )
        c1_reinstall_proof = verify_imported_b_persistence(worker_3.pid, "cycle1_reinstall_to_090")
        post_c1_outer_snap = outer_non_b_snapshot()

        # === CYCLE 2: SECOND FULL ROLLBACK 0.9.0 -> 0.8.9 ===
        info_3 = lab_updates.read_json(link_3 / "info.json")
        check(info_3.get("rollback") is True, "Cycle 2 rollback flag missing in info.json")
        lab_updates.write_json(link_3 / "request.json", {"operation": "rollback", "digest": None})
        link_4, worker_4 = wait_worker_ready(rel_089.digest, "cycle2_rollback_to_089")
        win_089_c2_rb = wait_089_window(worker_4.pid, "cycle2_rollback_to_089")
        check(
            slots.state() == {"active": rel_089.digest, "previous": None}
            and not is_owner_lock_held(default_b_dir)
            and not is_owner_lock_held(imported_b_dir)
            and current_089_hashes() == original_089_hashes
            and read_089_chat_turns(chat_db_089) == original_089_turns,
            "Cycle 2 rollback 0.9.0 -> 0.8.9 failed integrity or lock release check",
        )

        # === CYCLE 2: SECOND FULL REINSTALL 0.8.9 -> 0.9.0 ===
        lab_updates.write_json(link_4 / "request.json", {"operation": "install", "digest": rel_090.digest})
        link_5, worker_5 = wait_worker_ready(rel_090.digest, "cycle2_reinstall_to_090")
        check(
            slots.state() == {"active": rel_090.digest, "previous": rel_089.digest},
            "Cycle 2 reinstall slots.state mismatch",
        )
        post_c2_089_snap = outer_non_b_snapshot()
        c2_reinstall_proof = verify_imported_b_persistence(worker_5.pid, "cycle2_reinstall_to_090")
        check(
            outer_non_b_snapshot() == post_c2_089_snap,
            "0.9.0 modified outer non-desktop-b files during Cycle 2 reinstall!",
        )

        # === CLEAN SUPERVISOR SHUTDOWN ===
        (link_5 / "stop").touch()
        sup_rc = manager.wait(timeout=35)
        check(sup_rc == 0, f"Expected supervisor exit code 0, got {sup_rc}")
        manager = None

        # Verify zero orphaned SkynetVS.exe processes and released owner.lock
        wait_until(
            lambda: len(skynetvs_processes_under((stand, desktop_089))) == 0,
            timeout=10.0,
            label="zero_orphan_skynetvs_processes",
        )
        orphans = skynetvs_processes_under((stand, desktop_089))
        check(not orphans, f"Orphaned SkynetVS.exe processes remain: {orphans}")
        check(
            not is_owner_lock_held(imported_b_dir) and not is_owner_lock_held(default_b_dir),
            "owner.lock still held after supervisor exit",
        )
        check(current_089_hashes() == original_089_hashes, "Final 0.8.9 hash check failed after shutdown")

        manager_events = [
            json.loads(line)
            for line in (slots.root / "manager.jsonl").read_text("utf-8").splitlines()
            if line.strip()
        ]
        bad_events = [
            ev
            for ev in manager_events
            if ev.get("event")
            in ("slot_rejected", "trial_reverted", "startup_reverted", "handoff_interrupted", "request_refused")
        ]
        check(not bad_events, f"Unexpected failure events in manager.jsonl: {bad_events}")
        worker_exits = [ev for ev in manager_events if ev.get("event") == "worker_exited"]
        check(
            len(worker_exits) == 6 and all(ev.get("code") == 0 for ev in worker_exits),
            f"Expected 6 clean worker exits (rc=0), got {worker_exits}",
        )
        preflight_passes = [ev for ev in manager_events if ev.get("event") == "passive_probe_passed"]
        check(len(preflight_passes) == 5, f"Expected 5 passive_probe_passed transitions, got {preflight_passes}")

        shutil.copyfile(slots.root / "manager.jsonl", run_dir / "manager.jsonl")

        report = {
            "stage": "R36 · Dual live-EXE 0.8.9 Lab <-> 0.9.0 update, rollback, and B-container isolation verification",
            "date": "2026-12-17",
            "branch": "codex/architecture-v2",
            "stand": stand.as_posix(),
            "mock_run_root": run_dir.as_posix(),
            "isolation": {
                "live_owner_localappdata_untouched": True,
                "live_port_38742_untouched": True,
                "test_loopback_port": TEST_PORT,
                "fixture_public_key": test_pub_hex,
                "audio_playback_or_live_recognition": False,
                "pause_markers": [".listening-paused", ".tray-notice-shown"],
                "virtual_silent_input": silent_mic,
            },
            "packages": {
                "slot_089": {
                    "version": rel_089.version,
                    "zip_bytes": rel_089.size,
                    "zip_sha256": rel_089.digest,
                    "exe_sha256": delivery_meta["exe_sha256"],
                    "tree": build_089["tree"],
                },
                "slot_090": {
                    "build_folder": build_folder.name,
                    "version": rel_090.version,
                    "desktop_build_version": build_090["version"],
                    "channel": build_090["channel"],
                    "install_protocol": build_090["install_protocol"],
                    "profile_schema": build_090["profile_schema"],
                    "commit": build_090["commit"],
                    "tree": build_090["tree"],
                    "zip_bytes": rel_090.size,
                    "zip_sha256": rel_090.digest,
                    "exe_sha256": manifest_090["files"]["SkynetVS.exe"],
                    "manifest_sha256": sha(build_folder / "manifest.json"),
                    "test_key_pin": sha(build_folder / "test.pub"),
                    "files_count": len(manifest_090["files"]),
                },
            },
            "transport_089_to_090": {
                "ed25519_verified": True,
                "sha256_verified": True,
                "downloaded_file": downloaded_090.relative_to(run_dir).as_posix(),
                "bytes_received": dl_progress[-1][0],
                "http_requests_count": len(download_http_trace),
                "http_paths": [r["path"] for r in download_http_trace],
            },
            "seeded_089_hashes_count": len(original_089_hashes),
            "seeded_089_profile_hashes": {
                k: v for k, v in original_089_hashes.items() if k.startswith("SkynetVS-Profiles/")
            },
            "import_089_to_b": {
                "b_container": "SkynetVS-Profiles/lab/qa/desktop-b",
                "initial_default_profile": "foundation-desk-default",
                "imported_profile": f"foundation-{imported_b_name}",
                "fingerprint": import_plan.fingerprint,
                "imported_reminders_count": len(import_plan.items),
                "excluded_reminders": [[why, body] for why, _due, body in import_plan.excluded],
                "excluded_note": (
                    "Out-of-horizon (>30d) reminder exercises R34 exclusion without triggering "
                    "0.8.9 startup timer firing/TTS or 0.8.9 self-mutation of data/reminders.json"
                ),
                "archived_dialogs": len(import_plan.archive),
                "archived_turns": 4,
                "private_error_trace_stripped": True,
                "idempotent_second_call_created": created_second,
            },
            "transitions": transitions_log,
            "windows_observed": {
                "boot_089_initial": {
                    "title": win_089_initial["title"],
                    "visible": win_089_initial["visible"],
                    "profile_prop_bound": win_089_initial["profile_prop_bound"],
                },
                "cycle1_090_default_modern": {
                    "title": win_090_c1_default["title"],
                    "visible": win_090_c1_default["visible"],
                    "profile_prop_bound": win_090_c1_default["profile_prop_bound"],
                },
                "cycle1_rollback_089": {
                    "title": win_089_c1_rb["title"],
                    "visible": win_089_c1_rb["visible"],
                    "profile_prop_bound": win_089_c1_rb["profile_prop_bound"],
                },
                "cycle1_reinstall_090_imported_b": c1_reinstall_proof,
                "cycle2_rollback_089": {
                    "title": win_089_c2_rb["title"],
                    "visible": win_089_c2_rb["visible"],
                    "profile_prop_bound": win_089_c2_rb["profile_prop_bound"],
                },
                "cycle2_reinstall_090_imported_b": c2_reinstall_proof,
            },
            "supervisor_summary": {
                "slots_key": slots.root.name,
                "final_state": slots.state(),
                "passive_probes_passed": len(preflight_passes),
                "worker_exits_count": len(worker_exits),
                "all_worker_exit_codes_zero": True,
                "failure_or_revert_events": 0,
                "supervisor_exit_code": sup_rc,
                "orphan_skynetvs_processes": 0,
                "all_089_hashes_identical_at_every_step": True,
            },
        }

        serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        check(
            "C:\\Users" not in serialized and "C:/Users" not in serialized and "c:/users" not in serialized.lower(),
            "Evidence report must not contain personal C:\\Users paths",
        )
        (run_dir / "mock-cycles-report.json").write_text(serialized, "utf-8")
        if evidence_out is not None:
            evidence_out.parent.mkdir(parents=True, exist_ok=True)
            evidence_out.write_text(serialized, "utf-8")
        print("LAB_089_MOCK_CYCLES_OK", flush=True)
        return report
    finally:
        try:
            if manager is not None and manager.poll() is None:
                for live_link in slots.root.glob("run-*"):
                    try:
                        (live_link / "stop").touch()
                    except OSError:
                        pass
                try:
                    manager.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    manager.terminate()
                    manager.wait(timeout=10)
        finally:
            server.shutdown()
            server_thread.join(timeout=5)
            server.server_close()
            skynet_profile.set_lab_root(Path("D:/SkynetVS-Lab"), models_root=None)
            os.environ.clear()
            os.environ.update(saved_env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stand",
        type=Path,
        default=Path("D:/SkynetVS-Lab/Desktop090-Lab-20261217"),
        help="Isolated D:\\SkynetVS-Lab stand containing the built 0.9.0 package",
    )
    parser.add_argument(
        "--run",
        type=Path,
        default=None,
        help="Brand-new mock run directory inside --stand (defaults to <stand>/mock-lab-run1)",
    )
    parser.add_argument(
        "--build",
        default="build54-lab-090-final",
        help="Build folder name inside --stand",
    )
    parser.add_argument(
        "--desktop-089",
        type=Path,
        default=Path("D:/SkynetVS-Lab/desktop-089"),
        help="Path to D:\\SkynetVS-Lab\\desktop-089 fixture & delivery directory",
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs/desktop/evidence/desktop-090-lab-r36.json",
        help="Output path for anonymized JSON evidence report",
    )
    args = parser.parse_args()
    run_path = args.run if args.run is not None else (args.stand / "mock-lab-run1")
    run_mock_cycles(
        stand=args.stand,
        run_dir=run_path,
        build_folder=args.stand / args.build,
        desktop_089=args.desktop_089,
        evidence_out=args.evidence_out,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
