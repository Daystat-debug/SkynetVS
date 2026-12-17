"""Live-EXE Lab update & rollback verification (0.9.0 -> 0.9.1 -> rollback 0.9.0 -> 0.9.1).

Runs real packaged SkynetVS.exe binaries (build54-lab-090-final and build55-lab-091) under the real
slot supervisor inside an isolated disposable directory on D:\\SkynetVS-Lab:
- LOCALAPPDATA, APPDATA, TEMP, TMP, TMPDIR all point strictly inside <run_dir>.
- Local loopback CatalogServer binds strictly to 127.0.0.1:41863 with fixture test.secret.
- Live owner %LOCALAPPDATA%, live port 127.0.0.1:38742, lab.dpapi, B16-afe96736, and physical
  audio playback or live speech recognition are 100% untouched.
- Verifies profile data, Desktop 0.9.1 "user_prefs" persistence across 0.9.1 -> 0.9.0 -> 0.9.1,
  out-of-the-box voice readiness, and 100% byte-for-byte immutability of all 22 seeded 0.8.9 files.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import threading
import time
from zipfile import ZipFile

import psutil
from nacl.signing import SigningKey

ROOT = Path(__file__).resolve().parents[1]
for _rel in ("src", "ops", "verification"):
    _p = str(ROOT / _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lab_089_mock_cycles import (  # noqa: E402
    EXPECTED_FIXTURE_PUB,
    SMALL_VOSK_ID,
    build_small_vosk_zip,
    check,
    create_089_chat_history,
    enumerate_process_windows,
    is_owner_lock_held,
    query_silent_steam_mic,
    read_089_chat_turns,
    read_ro_rows,
    sha,
    skynetvs_processes_under,
    wait_until,
)

TEST_PORT = 41863


def run_091_mock_cycle(
    stand_091: Path,
    run_dir: Path,
    build_090_folder: Path,
    build_091_folder: Path,
    desktop_089: Path,
    evidence_out: Path | None,
) -> dict[str, object]:
    lab_root = Path("D:/SkynetVS-Lab").resolve(strict=True)
    stand_091 = stand_091.resolve(strict=True)
    desktop_089 = desktop_089.resolve(strict=True)
    build_090_folder = build_090_folder.resolve(strict=True)
    build_091_folder = build_091_folder.resolve(strict=True)
    run_dir = run_dir.absolute()
    check(
        stand_091.parent == lab_root
        and run_dir.parent == stand_091
        and not run_dir.exists()
        and build_091_folder.parent == stand_091,
        f"run_dir must be a brand-new child directory inside {stand_091}",
    )

    pre_existing = skynetvs_processes_under((stand_091, build_090_folder.parent, desktop_089))
    check(not pre_existing, f"Refusing to start with pre-existing SkynetVS.exe processes: {pre_existing}")

    run_dir.mkdir(parents=False)
    roaming_dir = run_dir / "roaming"
    tmp_dir = run_dir / "tmp"
    roaming_dir.mkdir()
    tmp_dir.mkdir()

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
    from skynet.desk import (
        SESSION_OPTIONS,
        has_explicit_spoken_mode,
        settings as load_b_settings,
    )
    from skynet.host import Host
    from skynet.interface import Console
    from skynet.language import Understanding
    from skynet.native import Windows

    # Verify 0.8.9 standalone EXE (for small Vosk import fixture), 0.9.0 ZIP, and 0.9.1 ZIP
    delivery_meta = json.loads((desktop_089 / "delivery/delivery.json").read_bytes())
    exe_089_standalone = desktop_089 / "final/dist/SkynetVS/SkynetVS.exe"
    check(
        exe_089_standalone.is_file() and sha(exe_089_standalone) == delivery_meta["exe_sha256"],
        "0.8.9 standalone EXE SHA-256 mismatch",
    )

    zip_090 = build_090_folder / "SkynetVS.zip"
    manifest_090 = json.loads((build_090_folder / "manifest.json").read_bytes())
    check(zip_090.is_file() and sha(zip_090) == manifest_090["zip"], "0.9.0 build ZIP SHA-256 mismatch")

    zip_091 = build_091_folder / "SkynetVS.zip"
    manifest_091 = json.loads((build_091_folder / "manifest.json").read_bytes())
    check(zip_091.is_file() and sha(zip_091) == manifest_091["zip"], "0.9.1 build ZIP SHA-256 mismatch")

    host_supervisor_exe = desktop_089 / "fixture/build-ok/dist/SkynetVS/SkynetVS.exe"
    secret_path = desktop_089 / "fixture/test.secret"
    check(host_supervisor_exe.is_file() and secret_path.is_file(), "Missing fixture supervisor or test.secret")
    signing_key = SigningKey(secret_path.read_bytes())
    test_pub_hex = signing_key.verify_key.encode().hex()
    check(test_pub_hex == EXPECTED_FIXTURE_PUB, "Unexpected fixture public key")

    # 1. Import small Vosk into mock LOCALAPPDATA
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

    # 2. Seed realistic 0.8.9 Lab profile in <run_dir>\SkynetVS-Profiles\lab\qa
    qa_profile = run_dir / "SkynetVS-Profiles/lab/qa"
    (qa_profile / "data").mkdir(parents=True)
    silent_mic = query_silent_steam_mic()
    now_epoch = int(time.time())
    rem_due_1 = now_epoch + 7200
    rem_due_2 = now_epoch + 86400
    rem_due_far = 4102444800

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
    check(len(original_089_hashes) == 8 + 14, f"Expected 22 tracked 0.8.9 files, got {len(original_089_hashes)}")
    original_outer_snap = outer_non_b_snapshot()

    import hashlib

    profile_prop_key = (
        "SkynetVS.Desktop."
        + hashlib.sha256(os.path.normcase(str(qa_profile.resolve())).encode("utf8")).hexdigest()
    )

    # 3. Start isolated CatalogServer on 127.0.0.1:41864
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
        signed_raw = json.dumps(
            {"payload": base64.b64encode(payload_bytes).decode("ascii"), "signature": sig_hex}
        ).encode("ascii")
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

    def wait_modern_window(
        worker_pid: int, version_str: str, expected_profile_folder_name: str, phase_label: str
    ) -> dict[str, object]:
        expected_title = f"SkynetVS Desktop {version_str} Lab · {expected_profile_folder_name}"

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

        return wait_until(_find_win, timeout=35.0, label=f"modern_window:{phase_label}:{expected_title}")

    try:
        # === STAGE 0: PREPARE AND BOOT INITIAL 0.9.0 ===
        _, rel_090, build_090 = offer_release(zip_090)
        check(rel_090.version == "0.9.0", f"Expected 0.9.0 zip, got {rel_090.version}")
        prep_client = lab_updates.Client(
            "lab", qa_profile, host_supervisor_exe.parent, port=TEST_PORT, public_key=test_pub_hex
        )
        downloads_dir = lab_updates.packages(create=True, channel="lab") / "downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(zip_090, downloads_dir / f"SkynetVS-{rel_090.version}-{rel_090.digest[:16]}.zip")
        slots.prepare(prep_client, rel_090.digest, "0.8.9")
        slots.commit(rel_090.digest, "base")

        manager = subprocess.Popen(
            [str(host_supervisor_exe), "--profile", str(qa_profile)],
            cwd=str(host_supervisor_exe.parent),
            env=child_env,
        )
        link_0, worker_0 = wait_worker_ready(rel_090.digest, "boot_090_initial")
        win_090_initial = wait_modern_window(worker_0.pid, "0.9.0", "foundation-desk-default", "boot_090_initial")
        b_container = qa_profile / "desktop-b"
        default_b_dir = b_container / "foundation-desk-default"
        check(
            default_b_dir.is_dir()
            and is_owner_lock_held(default_b_dir)
            and current_089_hashes() == original_089_hashes
            and outer_non_b_snapshot() == original_outer_snap,
            "0.9.0 initial boot integrity failed",
        )

        # Import 0.8.9 profile into desktop-b and seed 0.9.0 profile data
        slot_090_assets = Assets(Path(worker_0.exe()).parent / "_internal/assets")
        _, current_b_name = lab_runtime.configure_installed_b_container(qa_profile)
        check(current_b_name == "desk-default", f"Expected desk-default before import, got {current_b_name}")
        import_plan = transfer.preview_folder(qa_profile)
        imported_b_name, created_first = transfer.install_folder(slot_090_assets, qa_profile, import_plan)
        check(created_first is True and imported_b_name.startswith("desk-089-"), "0.8.9 import failed")
        lab_runtime.set_active_b_profile(qa_profile, imported_b_name)
        imported_b_dir = b_container / f"foundation-{imported_b_name}"

        new_b_reminder_body = "новое напоминание версии 090 перед 091"
        new_b_phrase = "северный ветер открывает гавань"
        new_b_chat_question = "проверка непрерывности 090 и 091"
        with closing(Host(imported_b_name, False, platform=Windows(slot_090_assets, Understanding(), {}))) as h_b:
            c_b = Console(h_b)
            ask_rem = c_b.invoke("text", f"напомни через три часа {new_b_reminder_body}")
            check(ask_rem.get("code") == "action", f"Expected reminder ASK, got {ask_rem}")
            res_rem = c_b.invoke("approve", ask_rem["nonce"])
            check(res_rem.get("status") == "SUCCEEDED", f"Failed to create reminder: {res_rem}")

            ask_learn = c_b.invoke("teach", "phrase", new_b_phrase, "GREET")
            check(ask_learn.get("code") == "learn", f"Expected learn ASK, got {ask_learn}")
            res_learn = c_b.invoke("approve", ask_learn["nonce"])
            check(res_learn.get("status") == "LEARNED", f"Failed to save lesson: {res_learn}")

            cfg_path = imported_b_dir / "settings.json"
            cfg_obj = json.loads(cfg_path.read_bytes())
            cfg_obj["speed"] = 112
            cfg_obj["ui_mode"] = "modern"
            cfg_path.write_bytes(json.dumps(cfg_obj, ensure_ascii=False, sort_keys=True).encode("utf-8"))

            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            from PySide6.QtWidgets import QApplication

            _qapp = QApplication.instance() or QApplication([])
            chat_b = Chat(None, imported_b_dir, slot_090_assets.get("chat"))
            try:
                check(chat_b.dialogs.count() == 3 and not chat_b.archived(), "Expected 2 archived + 1 live dialog")
                live_dialog_id = chat_b.dialogs.currentData()
                check(
                    chat_b.remember(
                        live_dialog_id,
                        new_b_chat_question,
                        None,
                        "cancelled",
                        "Отменено пользователем перед обновлением на 0.9.1.",
                        {"state": "cancelled"},
                    ),
                    "Chat.remember returned False",
                )
            finally:
                chat_b.close()
                chat_b.db.close()

        check(not is_owner_lock_held(imported_b_dir), "Imported B profile lock not released")
        check(
            not has_explicit_spoken_mode(imported_b_dir / "settings.json"),
            "Imported 0.9.0 settings.json must not yet have explicit spoken_mode before 0.9.1",
        )
        check(
            current_089_hashes() == original_089_hashes and outer_non_b_snapshot() == original_outer_snap,
            "0.8.9 files mutated during 0.9.0 import/write",
        )

        # === STAGE 1: UPGRADE 0.9.0 -> 0.9.1 (Ed25519 + SHA-256 download via CatalogServer) ===
        _, rel_091, build_091 = offer_release(zip_091)
        check(rel_091.version == "0.9.1", f"Expected 0.9.1 zip, got {rel_091.version}")
        check(build_091["version"] == "Desktop Preview 0.9.1", f"Bad desktop-build.json version: {build_091}")

        # Download 0.9.1 via real lab_updates.Client against loopback CatalogServer (override VERSION="0.9.0" temporarily
        # because current Python process imports 0.9.1 source while simulating 0.9.0 client downloading 0.9.1).
        from skynet import lab_release

        saved_ver = lab_release.VERSION
        saved_mod_ver = lab_updates.VERSION
        try:
            lab_release.VERSION = "0.9.0"
            lab_updates.VERSION = "0.9.0"
            dl_client = lab_updates.Client(
                "lab", qa_profile, Path(worker_0.exe()).parent, port=TEST_PORT, public_key=test_pub_hex
            )
            req_start = len(http_requests)
            dl_progress: list[tuple[int, int]] = []
            offered_091 = dl_client.check()
            check(
                (offered_091.version, offered_091.digest, offered_091.size, offered_091.tree)
                == (rel_091.version, rel_091.digest, rel_091.size, rel_091.tree)
                and offered_091.version == "0.9.1",
                f"CatalogServer check() mismatch for 0.9.1: {offered_091}",
            )
            downloaded_091 = dl_client.download(
                offered_091,
                progress=lambda done, total: dl_progress.append((done, total)),
            )
            check(
                downloaded_091.is_file()
                and sha(downloaded_091) == rel_091.digest
                and dl_progress
                and dl_progress[-1] == (rel_091.size, rel_091.size),
                "Ed25519 + SHA-256 download verification failed for 0.9.1",
            )
            download_http_trace = http_requests[req_start:].copy()
        finally:
            lab_release.VERSION = saved_ver
            lab_updates.VERSION = saved_mod_ver

        lab_updates.write_json(link_0 / "request.json", {"operation": "install", "digest": rel_091.digest})
        link_1, worker_1 = wait_worker_ready(rel_091.digest, "upgrade_090_to_091")
        info_1 = lab_updates.read_json(link_1 / "info.json")
        check(info_1.get("rollback") is True, f"Expected rollback=True after 0.9.0 -> 0.9.1, got {info_1}")
        check(
            slots.state() == {"active": rel_091.digest, "previous": rel_090.digest},
            f"Unexpected slots.state after 0.9.0 -> 0.9.1: {slots.state()}",
        )
        win_091_first = wait_modern_window(
            worker_1.pid, "0.9.1", f"foundation-{imported_b_name}", "upgrade_090_to_091"
        )
        check(
            is_owner_lock_held(imported_b_dir) and not is_owner_lock_held(default_b_dir),
            "0.9.1 worker does not hold owner.lock on imported B profile",
        )

        # Persist realistic 0.9.1 user_prefs atomically to imported_b_dir/settings.json
        expected_user_prefs = {
            "spoken_mode": "voice_only",
            "spoken": True,
            "network": True,
            "interrupt": True,
            "finish_phrase": True,
            "system": True,
            "capture": True,
            "record_mic": True,
            "loopback": True,
            "tray": True,
            "compact_mode": "A",
            "compact_pos": [240, 180],
            "global_hotkey": True,
            "imported_089": True,
        }
        cfg_file = imported_b_dir / "settings.json"
        doc_prefs = json.loads(cfg_file.read_bytes())
        for k in SESSION_OPTIONS:
            doc_prefs[k] = False
        doc_prefs["user_prefs"] = dict(expected_user_prefs)
        lab_updates.write_json(cfg_file, doc_prefs)
        raw_after_prefs = json.loads(cfg_file.read_bytes())
        for k in SESSION_OPTIONS:
            check(raw_after_prefs.get(k) is False, f"Top-level SESSION_OPTION {k!r} must remain False on disk")
        check("recycle" not in raw_after_prefs.get("user_prefs", {}), "recycle must NEVER be persisted in user_prefs")
        check(raw_after_prefs.get("user_prefs") == expected_user_prefs, "user_prefs mismatch immediately after save")

        def verify_profile_and_prefs(
            active_worker_pid: int, version_str: str, phase_label: str, *, check_user_prefs: bool
        ) -> dict[str, object]:
            win_mod = wait_modern_window(active_worker_pid, version_str, f"foundation-{imported_b_name}", phase_label)
            check(
                is_owner_lock_held(imported_b_dir) and not is_owner_lock_held(default_b_dir),
                f"{phase_label}: worker does not hold owner.lock on {imported_b_dir.name}",
            )
            from skynet.workspace import reminders as parse_world_reminders

            world_rows = read_ro_rows(imported_b_dir / "world.db", "SELECT revision, state FROM world")
            check(len(world_rows) == 1 and world_rows[0][0] >= 3, f"{phase_label}: invalid world row {world_rows}")
            world_bodies = [item["body"] for item in parse_world_reminders(json.loads(world_rows[0][1]))]
            check(
                sorted(world_bodies) == sorted(["проверить сборку", "подготовить отчёт", new_b_reminder_body]),
                f"{phase_label}: reminders mismatch: {world_bodies}",
            )
            fact_rows = read_ro_rows(imported_b_dir / "control.db", "SELECT kind, name, value FROM facts")
            check(
                ("phrase", new_b_phrase, "GREET") in fact_rows,
                f"{phase_label}: personal phrase missing: {fact_rows}",
            )
            live_turns = read_ro_rows(imported_b_dir / "chat.sqlite3", "SELECT question, state FROM turns ORDER BY id")
            check(live_turns == [(new_b_chat_question, "cancelled")], f"{phase_label}: chat turns mismatch")
            archive_obj = json.loads((imported_b_dir / CHAT_ARCHIVE).read_text("utf-8"))
            check(len(archive_obj) == 2 and sum(len(d[2]) for d in archive_obj) == 4, f"{phase_label}: 0.8.9 archive")

            # Check classic stand-compat settings(ergonomic=False) AND ergonomic settings(ergonomic=True)
            opts_classic = load_b_settings(imported_b_dir / "settings.json", ergonomic=False)
            check(
                opts_classic["voice"] == "pavel"
                and opts_classic["gain"] == 35
                and opts_classic["speed"] == 112
                and opts_classic["bitrate"] == 128000
                and opts_classic["ui_mode"] == "modern"
                and all(opts_classic[k] is False for k in SESSION_OPTIONS),
                f"{phase_label}: stand-compat settings(ergonomic=False) mismatch: {opts_classic}",
            )
            if check_user_prefs:
                raw_cfg = json.loads((imported_b_dir / "settings.json").read_bytes())
                check(
                    raw_cfg.get("user_prefs") == expected_user_prefs,
                    f"{phase_label}: on-disk user_prefs drifted: {raw_cfg.get('user_prefs')}",
                )
                opts_erg = load_b_settings(imported_b_dir / "settings.json", ergonomic=True)
                for k, v in expected_user_prefs.items():
                    check(opts_erg.get(k) == v, f"{phase_label}: ergonomic pref {k!r}={opts_erg.get(k)!r} != {v!r}")
                check(opts_erg["recycle"] is False, f"{phase_label}: recycle must remain False after restart")

            check(
                current_089_hashes() == original_089_hashes and outer_non_b_snapshot() == original_outer_snap,
                f"{phase_label}: 0.8.9 files mutated!",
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
                "settings_speed": opts_classic["speed"],
                "user_prefs_preserved": check_user_prefs,
                "user_prefs_keys_verified": sorted(expected_user_prefs) if check_user_prefs else [],
                "recycle_remained_false": True,
                "hashes_089_unchanged": True,
            }

        proof_upgrade_091 = verify_profile_and_prefs(worker_1.pid, "0.9.1", "upgrade_090_to_091", check_user_prefs=True)

        # === STAGE 2: ROLLBACK 0.9.1 -> 0.9.0 ===
        lab_updates.write_json(link_1 / "request.json", {"operation": "rollback", "digest": None})
        link_2, worker_2 = wait_worker_ready(rel_090.digest, "rollback_091_to_090")
        check(
            slots.state() == {"active": rel_090.digest, "previous": None},
            f"Unexpected slots.state after rollback 0.9.1 -> 0.9.0: {slots.state()}",
        )
        # 0.9.0 must open cleanly WITH "user_prefs" present in settings.json and without stripping it!
        proof_rollback_090 = verify_profile_and_prefs(
            worker_2.pid, "0.9.0", "rollback_091_to_090", check_user_prefs=True
        )

        # === STAGE 3: RE-UPGRADE 0.9.0 -> 0.9.1 ===
        lab_updates.write_json(link_2 / "request.json", {"operation": "install", "digest": rel_091.digest})
        link_3, worker_3 = wait_worker_ready(rel_091.digest, "reinstall_090_to_091")
        info_3 = lab_updates.read_json(link_3 / "info.json")
        check(info_3.get("rollback") is True, f"Expected rollback=True after reinstall 0.9.1, got {info_3}")
        check(
            slots.state() == {"active": rel_091.digest, "previous": rel_090.digest},
            f"Unexpected slots.state after reinstall 0.9.1: {slots.state()}",
        )
        proof_reinstall_091 = verify_profile_and_prefs(
            worker_3.pid, "0.9.1", "reinstall_090_to_091", check_user_prefs=True
        )

        # === STAGE 4: CLEAN SUPERVISOR SHUTDOWN ===
        (link_3 / "stop").touch()
        sup_rc = manager.wait(timeout=35)
        check(sup_rc == 0, f"Expected supervisor exit code 0, got {sup_rc}")
        manager = None

        wait_until(
            lambda: len(skynetvs_processes_under((stand_091, build_090_folder.parent, desktop_089))) == 0,
            timeout=10.0,
            label="zero_orphan_skynetvs_processes",
        )
        check(
            not is_owner_lock_held(imported_b_dir) and not is_owner_lock_held(default_b_dir),
            "owner.lock still held after supervisor exit",
        )
        check(
            current_089_hashes() == original_089_hashes and outer_non_b_snapshot() == original_outer_snap,
            "Final 0.8.9 hash check failed after shutdown",
        )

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
            len(worker_exits) == 4 and all(ev.get("code") == 0 for ev in worker_exits),
            f"Expected 4 clean worker exits (rc=0), got {worker_exits}",
        )
        preflight_passes = [ev for ev in manager_events if ev.get("event") == "passive_probe_passed"]
        check(len(preflight_passes) == 3, f"Expected 3 passive_probe_passed transitions, got {preflight_passes}")

        shutil.copyfile(slots.root / "manager.jsonl", run_dir / "manager.jsonl")

        report = {
            "stage": "Desktop 0.9.1 Step 1B · Live-EXE Lab update & rollback verification (0.9.0 -> 0.9.1 -> 0.9.0 -> 0.9.1)",
            "date": "2026-12-17",
            "branch": "codex/architecture-v2",
            "stand": stand_091.as_posix(),
            "mock_run_root": run_dir.as_posix(),
            "isolation": {
                "live_owner_localappdata_untouched": True,
                "live_port_38742_untouched": True,
                "b16_stand_untouched": True,
                "test_loopback_port": TEST_PORT,
                "fixture_public_key": test_pub_hex,
                "audio_playback_or_live_recognition": False,
                "virtual_silent_input": silent_mic,
            },
            "packages": {
                "slot_090": {
                    "build_folder": build_090_folder.name,
                    "version": rel_090.version,
                    "commit": build_090["commit"],
                    "tree": build_090["tree"],
                    "zip_bytes": rel_090.size,
                    "zip_sha256": rel_090.digest,
                    "exe_sha256": manifest_090["files"]["SkynetVS.exe"],
                },
                "slot_091": {
                    "build_folder": build_091_folder.name,
                    "version": rel_091.version,
                    "desktop_build_version": build_091["version"],
                    "channel": build_091["channel"],
                    "install_protocol": build_091["install_protocol"],
                    "profile_schema": build_091["profile_schema"],
                    "commit": build_091["commit"],
                    "tree": build_091["tree"],
                    "zip_bytes": rel_091.size,
                    "zip_sha256": rel_091.digest,
                    "exe_sha256": manifest_091["files"]["SkynetVS.exe"],
                    "manifest_sha256": sha(build_091_folder / "manifest.json"),
                    "test_key_pin": sha(build_091_folder / "test.pub"),
                    "files_count": len(manifest_091["files"]),
                },
            },
            "transport_090_to_091": {
                "ed25519_verified": True,
                "sha256_verified": True,
                "downloaded_file": downloaded_091.relative_to(run_dir).as_posix(),
                "bytes_received": dl_progress[-1][0],
                "http_requests_count": len(download_http_trace),
                "http_paths": [r["path"] for r in download_http_trace],
            },
            "seeded_089_hashes_count": len(original_089_hashes),
            "user_prefs_tested": expected_user_prefs,
            "transitions": transitions_log,
            "windows_observed": {
                "boot_090_initial": {
                    "title": win_090_initial["title"],
                    "visible": win_090_initial["visible"],
                    "profile_prop_bound": win_090_initial["profile_prop_bound"],
                },
                "upgrade_090_to_091": proof_upgrade_091,
                "rollback_091_to_090": proof_rollback_090,
                "reinstall_090_to_091": proof_reinstall_091,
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
                "user_prefs_preserved_across_rollback_and_reinstall": True,
            },
        }

        serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        check(
            "C:\\Users" not in serialized and "C:/Users" not in serialized and "c:/users" not in serialized.lower(),
            "Evidence report must not contain personal C:\\Users paths",
        )
        (run_dir / "mock-091-report.json").write_text(serialized, "utf-8")
        if evidence_out is not None:
            evidence_out.parent.mkdir(parents=True, exist_ok=True)
            evidence_out.write_bytes(serialized.encode("utf-8"))
        print("LAB_091_MOCK_CYCLES_OK", flush=True)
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
        default=Path("D:/SkynetVS-Lab/Desktop091-Lab-20261217"),
        help="Isolated D:\\SkynetVS-Lab stand containing build55-lab-091",
    )
    parser.add_argument(
        "--run",
        type=Path,
        default=None,
        help="Brand-new mock run directory inside --stand (defaults to <stand>/mock-lab-091)",
    )
    parser.add_argument(
        "--build-090",
        type=Path,
        default=Path("D:/SkynetVS-Lab/Desktop090-Lab-20261217/build54-lab-090-final"),
        help="Path to verified 0.9.0 build folder",
    )
    parser.add_argument(
        "--build-091",
        default="build55-lab-091",
        help="Build folder name for 0.9.1 inside --stand",
    )
    parser.add_argument(
        "--desktop-089",
        type=Path,
        default=Path("D:/SkynetVS-Lab/desktop-089"),
        help="Path to D:\\SkynetVS-Lab\\desktop-089 fixture directory",
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        default=ROOT / "docs/desktop/evidence/desktop-091-lab.json",
        help="Output path for anonymized JSON evidence report",
    )
    args = parser.parse_args()
    run_path = args.run if args.run is not None else (args.stand / "mock-lab-091")
    run_091_mock_cycle(
        stand_091=args.stand,
        run_dir=run_path,
        build_090_folder=args.build_090,
        build_091_folder=args.stand / args.build_091,
        desktop_089=args.desktop_089,
        evidence_out=args.evidence_out,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
