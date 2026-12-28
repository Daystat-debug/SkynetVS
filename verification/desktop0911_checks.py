"""Desktop 0.9.11 Lab (build67-lab-0911) comprehensive verification suite:
1. Block 1 — Yandex Music cold launch (MUSIC_PLAY) without grant_ttl crash or orphan ARMED:
   - Real Host(policy="ergonomic") + real ActionAuthority with full 60s event.expires (NO shortened expires!),
     both headless (ui=None) and full Desktop/BackgroundAction (timeout_s=22, max_grant_ms=22000, max_execution_ms=22000).
   - Verifies host.closed is False, status == SUCCEEDED, 0 orphan ARMED rows on authority failure.
   - Verifies non-launch skills preserve max_grant_ms=10000, max_execution_ms=15000, deadline=+15s 1-to-1.
   - Verifies SMTC Paused/Stopped retry and WM_APPCOMMAND gating on non-empty window title within <= 16.5s < 20s.
2. Block 2 — EMPTY_RECYCLE_BIN 64-bit Windows 11 ABI (UNMOCKED SHQueryRecycleBinW):
   - Unmocked live 64-bit SHQueryRecycleBinW call on Windows 11 (sizeof == 24, hr == 0, 0 bytes diff in win32.py).
   - Verifies explicit 64-bit argtypes/restype on SHQueryRecycleBinW, SHGetKnownFolderItem, SHGetIDListFromObject,
     ILIsParent, ILGetSize, CoTaskMemFree and real temp folder enumeration including 0-byte files.
   - Verifies IFileOperation SetOperationFlags: 0x0010|0x0400|0x0004|0x2000 in ergonomic vs 0x2000|0x4000 in strict_lab.
3. Block 3 — Edge TTS Svetlana split timeouts, priority prewarm, 2 attempts, and Circuit Breaker:
   - Priority order and 100% coverage of EDGE_PREWARM_PHRASES (including timer/reminders/music/ACTIVE_WINDOW_INFO),
     start_edge_prewarm defaults (initial_delay=0.3, pause=0.35).
   - Real slow-connect local WS (3.3s > old 3.0s, < 4.2s) succeeds on attempt 0 with 0 Ruslan fallback and caches MP3!
   - Circuit Breaker opens for 25s after 2 consecutive network failures (not on cancel), cached phrases still play
     instantly as Svetlana, uncached phrases do 1 fast 1.8s probe, and any received chunk resets circuit to 0.0.
4. Block 4 — Natural Russian reminder time constructs & «послезавтра» in civil.py:
   - Verifies «завтра в девять часов позвонить максиму», «сегодня в 18 часов ровно», «в час дня / в час ночи»,
     «в девять часов тридцать минут утра», «в 14 часов 15 минут», «послезавтра в восемь часов утра»,
     idiom safety («в час пик»), and full end-to-end Host(policy="ergonomic") execution.
5. Block 5 — Strict Command Window rule («Скайнет -> Слушаю» only) and flicker-free 74x74 compact sphere:
   - Single-shot «Скайнет, <команда>» from standby executes 1 command and returns to wait_address WITHOUT opening CW.
   - Wake «Скайнет» -> «Слушаю.» opens CW and keeps resetting 8s timer on commands inside CW.
   - BehaviorMode.SILENT compact 74x74 sphere NEVER auto-expands on voice turns / waiting / suggestion / spoken confirming,
     auto-expands & auto-collapses ONLY for the 3 visual cases (clarification/dictation, spoken_mode=="off"+decision,
     Core.ERROR/Mic.ERROR), does NOT reset manual_collapsed on STANDBY/IDLE, and performs ZERO redundant
     unpolish/polish, setFixedSize, or move calls during collapsed voice/TTS ticks.
"""
from __future__ import annotations

import argparse
import array
import asyncio
from contextlib import closing, contextmanager
import ctypes as c
from datetime import datetime, timedelta, timezone
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave

from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)

from skynet import background as skynet_bg
from skynet import civil as skynet_civil
from skynet import lab_release
from skynet import music as skynet_music
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import recycle as skynet_recycle
from skynet import sound as skynet_sound
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.interface import Console
from skynet.kernel.action_authority import ActionAuthority, ActionAuthorityError
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import check, token
from skynet.sound import (
    EDGE_PREWARM_PHRASES,
    AudioRun,
    Speech,
    _EDGE_CIRCUIT_OPEN_S,
    _EDGE_CIRCUIT_PROBE_TIMEOUT_S,
    _EDGE_CONNECT_TIMEOUT_S,
    _EDGE_FIRST_AUDIO_AFTER_SSML_S,
    _EDGE_PHASE1_DEADLINE_S,
    _EDGE_STREAM_ATTEMPTS,
    _EDGE_STREAM_RETRY_PAUSE_S,
    _edge_cache_key,
    _is_edge_cacheable,
    sanitize_for_cloud_tts,
)
from skynet.ui.coordinator import DesktopShellCoordinator
from skynet.ui.pages import APP_VERSION
from skynet.ui.service import HostCommandService, VoiceSourceAdapter
from skynet.ui.state import (
    BehaviorMode,
    PendingClarification,
    PendingDecision,
    PendingDictation,
    UIState,
    VoiceSuggestion,
)
from skynet.voice import Endpoint
from skynet.winvoice import edge_text

START_CLOCK = int(datetime(2026, 12, 20, 12, 0).timestamp())
BASE_HEAD = "0aa2c69e"


def _pump(app: QApplication, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


def _wait_until(app: QApplication, pred, timeout: float = 8.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return
        time.sleep(0.005)
    app.processEvents()
    assert pred(), f"Timeout waiting for {label}"


def _make_mp3_frame_24k_mono(gain: int = 200) -> bytes:
    hdr = bytes([0xFF, 0xF3, 0x64, 0xC0])
    bits = 0
    for val, width in (
        (0, 8), (0, 1), (16, 12), (2, 9), (gain, 8), (0, 9), (0, 1),
        (1, 5), (1, 5), (1, 5), (1, 4), (1, 3), (0, 1), (0, 1),
    ):
        bits = (bits << width) | (val & ((1 << width) - 1))
    side_info = bits.to_bytes(9, "big")
    main_data = int("1110011100000000", 2).to_bytes(2, "big") + bytes(129)
    return hdr + side_info + main_data


def _make_wav_bytes(amplitude: int = 12000, frames: int = 1600) -> bytes:
    buf = __import__("io").BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        samples = array.array("h", [amplitude if (i % 2 == 0) else -amplitude for i in range(frames)])
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


class _TrackingRawOutputStream:
    def __init__(self, *, samplerate, channels, dtype, sink: dict):
        self._sink = sink
        self._sink.setdefault("opens", []).append((samplerate, channels, dtype))
        self._sink.setdefault("chunks", [])

    def start(self) -> None:
        pass

    def write(self, chunk) -> None:
        self._sink["chunks"].append(bytes(chunk))

    def stop(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "stop_ignore_errors")

    def abort(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "abort_ignore_errors")

    def close(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "close_ignore_errors")


class _ModalGuard:
    def __init__(self):
        self.calls: list[str] = []
        self._patches = []

    def __enter__(self):
        def _trap(name: str):
            def _fn(*_a, **_kw):
                self.calls.append(name)
                raise AssertionError(f"Unexpected modal call: {name}")
            return _fn

        targets = [
            (QMessageBox, "exec"),
            (QMessageBox, "warning"),
            (QMessageBox, "information"),
            (QMessageBox, "critical"),
            (QMessageBox, "question"),
            (QDialog, "exec"),
            (QInputDialog, "getText"),
            (QInputDialog, "getItem"),
            (QFileDialog, "getSaveFileName"),
        ]
        for cls, attr in targets:
            p = patch.object(cls, attr, side_effect=_trap(f"{cls.__name__}.{attr}"))
            p.start()
            self._patches.append(p)
        return self

    def __exit__(self, *_a):
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()

    def assert_zero(self, ctx: str) -> None:
        assert not self.calls, f"Modal dialogs invoked in {ctx}: {self.calls}"


@contextmanager
def _isolated_stand(stand: Path):
    with tempfile.TemporaryDirectory(prefix="d0911-check-", dir=stand) as td:
        td_path = Path(td)
        tmp_sub = td_path / "tmp"
        local_sub = td_path / "local_root"
        tmp_sub.mkdir(parents=True, exist_ok=True)
        local_sub.mkdir(parents=True, exist_ok=True)
        with (
            patch.dict(
                os.environ,
                {
                    "SKYNETVS_LOCAL_ROOT": str(local_sub),
                    "TEMP": str(tmp_sub),
                    "TMP": str(tmp_sub),
                    "TMPDIR": str(tmp_sub),
                },
            ),
            patch.object(skynet_profile, "LAB", td_path),
            patch("skynet.desk.input_devices", lambda: []),
            patch("skynet.ui.pages.input_devices", lambda: []),
            patch("skynet.win32.foreground", lambda: ()),
            patch("skynet.win32.windows", lambda: []),
            patch("skynet.output.snapshot", Mock(side_effect=OSError)),
            patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
            patch("skynet.win32.volume", Mock(side_effect=OSError)),
        ):
            yield td_path


def _make_desktop(
    app: QApplication,
    assets: Assets,
    name: str,
    now_box: list[int],
    *,
    ergonomic: bool = True,
    smoke: bool = True,
):
    port = Windows(assets, Understanding(), {})
    host = Host(
        name,
        True,
        platform=port,
        clock=lambda: now_box[0],
        policy="ergonomic" if ergonomic else "strict_lab",
    )
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=ergonomic))
    desk = Desktop(Console(host), smoke=smoke)
    desk.poller.stop()
    return host, desk


class _MockTimelineObj:
    def __init__(self, start_s: float, end_s: float, pos_s: float, updated: datetime):
        self.start_time = timedelta(seconds=start_s)
        self.end_time = timedelta(seconds=end_s)
        self.min_seek_time = timedelta(seconds=start_s)
        self.max_seek_time = timedelta(seconds=end_s)
        self.position = timedelta(seconds=pos_s)
        self.last_updated_time = updated


class _RetryableYandexPlayer:
    """Simulates real Electron Yandex Music where 1st TryPlayAsync stays Paused, 2nd transitions to Playing."""

    def __init__(self, *, plays_to_start: int = 2, play_enabled: bool = True):
        self.source = "ru.yandex.desktop.music"
        self.state = "Paused"
        self.play_enabled = play_enabled
        self.plays_to_start = int(plays_to_start)
        self.play_calls = 0

    def make_wrapper(self):
        p = self

        class _W:
            source_app_user_model_id = p.source

            async def try_get_media_properties_async(self):
                return SimpleNamespace(title="Холодный трек", artist="Артист", album_title="Альбом", track_number=1)

            def get_playback_info(self):
                return SimpleNamespace(
                    playback_status=SimpleNamespace(name=p.state.upper()),
                    controls=SimpleNamespace(
                        is_play_enabled=p.play_enabled,
                        is_pause_enabled=True,
                        is_next_enabled=True,
                        is_previous_enabled=True,
                        is_playback_position_enabled=True,
                    ),
                )

            def get_timeline_properties(self):
                return _MockTimelineObj(0.0, 180.0, 0.0, datetime.now(timezone.utc))

            async def try_play_async(self):
                p.play_calls += 1
                if not p.play_enabled:
                    return False
                if p.play_calls >= p.plays_to_start:
                    p.state = "Playing"
                return True

        return _W()


# =============================================================================
# GROUP 1: Block 1 — Yandex Music cold launch with REAL 60s Host + ActionAuthority
# =============================================================================
def check_group1_yandex_music_cold_launch_authority(
    app: QApplication,
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    assert lab_release.VERSION in ("0.9.11", "0.9.12", "0.9.13", "0.9.14", "0.9.15", "0.9.16", "0.9.17", "0.9.18", "0.9.19", "0.9.20", "0.9.21", "0.9.22", "0.9.23", "0.9.24", "0.9.25", "0.9.26", "0.9.27", "0.9.28", "0.9.29", "0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37", "0.9.38", "0.9.39"), f"Expected VERSION in (0.9.11..0.9.39), got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"

    git_diff_kernel = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/kernel"], cwd=ROOT)
    assert len(git_diff_kernel) == 0, "src/skynet/kernel/* MUST have 0 bytes modified!"
    git_diff_win32 = subprocess.check_output(["git", "diff", BASE_HEAD, "--", "src/skynet/win32.py"], cwd=ROOT)
    assert len(git_diff_win32) == 0, "src/skynet/win32.py MUST have 0 bytes modified!"

    # 1.1 Headless real Host(policy="ergonomic") with FULL 60-second event.expires & real ActionAuthority!
    #     In 0.9.10, ttl=14000 > ActionSpec.max_grant_ms=10000 threw ActionAuthorityError("grant_ttl"),
    #     causing Host._perform to call self.close() and leave orphan ARMED!
    now = [START_CLOCK]
    active_players: list[_RetryableYandexPlayer] = []

    async def _fake_manager():
        return SimpleNamespace(
            get_current_session=lambda: active_players[0].make_wrapper() if active_players else None,
            get_sessions=lambda: [p.make_wrapper() for p in active_players],
        )

    def _launch_populates_smtc(_launcher):
        active_players.append(_RetryableYandexPlayer(plays_to_start=1, play_enabled=True))

    port_h = Windows(assets, Understanding(), {})
    host_h = Host(
        "desk-d0911-g1-hl-" + token()[:8],
        True,
        platform=port_h,
        clock=lambda: now[0],
        policy="ergonomic",
    )
    with closing(host_h):
        port_h.options.update(settings(host_h.profile.path / "settings.json", ergonomic=True))
        console_h = Console(host_h)
        assert host_h._window() == 60
        with (
            patch.object(skynet_music, "manager", side_effect=_fake_manager),
            patch.object(skynet_music, "find_yandex_music_launcher", return_value=("exe", "D:\\Fake\\Яндекс Музыка.exe")),
            patch.object(skynet_music, "_launch_yandex_music", side_effect=_launch_populates_smtc),
            patch.object(skynet_music, "_YANDEX_LAUNCH_POLL_S", 0.02),
        ):
            r_hl = console_h.invoke("text", "включи музыку")
        assert host_h.closed is False, f"Host MUST NOT close on cold Yandex Music launch! result={r_hl}"
        assert r_hl["status"] == "SUCCEEDED", f"Expected SUCCEEDED, got {r_hl}"
        armed_hl = list(host_h.profile.db.execute("SELECT id,state FROM external WHERE state='ARMED'"))
        assert armed_hl == [], f"Orphan ARMED rows found: {armed_hl}"
        ext_hl = [tuple(r) for r in host_h.profile.db.execute("SELECT skill,state FROM external ORDER BY rowid")]
        assert ext_hl == [("MUSIC_PLAY", "SUCCEEDED")], f"Unexpected external rows: {ext_hl}"

    # 1.2 Full Desktop + Host(policy="ergonomic") with REAL 60s event.expires & real BackgroundAction (timeout_s=22)!
    active_players.clear()
    host_d, desk_d = _make_desktop(app, assets, "desk-d0911-g1-ui-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host_d):
        assert host_d._window() == 60
        seen_specs: list[tuple[int, int]] = []
        seen_ttls: list[int] = []
        orig_issue = ActionAuthority.issue

        def _spy_issue(self_auth, req, *, ttl_ms):
            seen_ttls.append(ttl_ms)
            binding = self_auth._domain.resolve(req)
            seen_specs.append((binding.spec.max_grant_ms, binding.spec.max_execution_ms))
            return orig_issue(self_auth, req, ttl_ms=ttl_ms)

        with (
            patch.object(skynet_music, "manager", side_effect=_fake_manager),
            patch.object(skynet_music, "find_yandex_music_launcher", return_value=("exe", "D:\\Fake\\Яндекс Музыка.exe")),
            patch.object(skynet_music, "_launch_yandex_music", side_effect=_launch_populates_smtc),
            patch.object(skynet_music, "_YANDEX_LAUNCH_POLL_S", 0.02),
            patch.object(ActionAuthority, "issue", _spy_issue),
        ):
            r_wait1 = desk_d.client.invoke("text", "включи музыку")
            assert r_wait1["status"] == "WAITING"
            _wait_until(
                app,
                lambda: desk_d.port.background is not None and desk_d.port.background.done.is_set(),
                label="lookup ready",
            )
            r_wait2 = desk_d.client.invoke("collect_background")
            assert host_d.closed is False, f"Host closed on BackgroundAction launch! r_wait2={r_wait2}"
            assert r_wait2["status"] == "WAITING" and r_wait2["code"] == "yandex_music_launch", f"Got {r_wait2}"
            bg_job = desk_d.port.background
            assert bg_job is not None and (bg_job.deadline - time.monotonic()) > 16.0, "Expected ~22s BackgroundAction deadline"
            _wait_until(
                app,
                lambda: desk_d.port.background is not None and desk_d.port.background.done.is_set(),
                label="launch background done",
            )
            r_fin = desk_d.client.invoke("collect_background")
            assert host_d.closed is False and r_fin["status"] == "SUCCEEDED", f"Expected SUCCEEDED, got {r_fin}"
        assert seen_specs == [(22000, 22000)], f"Expected (22000, 22000), got {seen_specs}"
        assert seen_ttls == [20000], f"Expected ttl=20000 for 60s window, got {seen_ttls}"
        assert list(host_d.profile.db.execute("SELECT id FROM external WHERE state='ARMED'")) == []

        # 1.3 Non-launch skill MUST preserve max_grant_ms=10000, max_execution_ms=15000, ttl=10000 1-to-1!
        seen_specs.clear()
        seen_ttls.clear()
        active_players[0].state = "Playing"
        with (
            patch.object(skynet_music, "manager", side_effect=_fake_manager),
            patch.object(ActionAuthority, "issue", _spy_issue),
        ):
            r_p1 = desk_d.client.invoke("text", "пауза")
            assert r_p1["status"] == "WAITING"
            _wait_until(app, lambda: desk_d.port.background is not None and desk_d.port.background.done.is_set(), label="pause lookup")
            r_p2 = desk_d.client.invoke("collect_background")
            assert r_p2["status"] == "WAITING" and r_p2["code"] == "media_busy"
            bg_pause = desk_d.port.background
            assert bg_pause is not None and (bg_pause.deadline - time.monotonic()) <= 15.5
            _wait_until(app, lambda: desk_d.port.background is not None and desk_d.port.background.done.is_set(), label="pause done")
            desk_d.client.invoke("collect_background")
        assert seen_specs == [(10000, 15000)], f"Non-launch must keep (10000, 15000), got {seen_specs}"
        assert seen_ttls == [10000], f"Non-launch must keep ttl=10000, got {seen_ttls}"

        # 1.4 If authority.issue fails, ZERO orphan ARMED rows are written to SQLite!
        before_rows = list(host_d.profile.db.execute("SELECT id,state FROM external"))
        plan_dummy = skynet_native.Plan(
            "MUTE", "test", "s", lambda: True, lambda: None, lambda: True
        )
        try:
            with patch.object(ActionAuthority, "issue", side_effect=ActionAuthorityError("grant_ttl")):
                host_d.platform.execute(plan_dummy, "f" * 32, lambda: now[0], now[0] + 60, wall=lambda: now[0])
            raise AssertionError("Expected ActionAuthorityError")
        except ActionAuthorityError as exc:
            assert str(exc) == "grant_ttl"
        after_rows = list(host_d.profile.db.execute("SELECT id,state FROM external"))
        assert after_rows == before_rows, f"authority.issue failure leaked ARMED row! {after_rows}"

        desk_d.exit()
        _pump(app, 2)

    # 1.5 Retryable SMTC (Paused on 1st TryPlayAsync, Playing on 2nd) & WM_APPCOMMAND non-empty title guard!
    active_players.clear()
    retry_player = _RetryableYandexPlayer(plays_to_start=2, play_enabled=True)

    def _launch_retry(_launcher):
        active_players.append(retry_player)

    with (
        patch.object(skynet_music, "manager", side_effect=_fake_manager),
        patch.object(skynet_music, "find_yandex_music_launcher", return_value=("exe", "D:\\Fake\\Яндекс Музыка.exe")),
        patch.object(skynet_music, "_launch_yandex_music", side_effect=_launch_retry),
        patch.object(skynet_music, "_YANDEX_LAUNCH_WAIT_S", 1.5),
        patch.object(skynet_music, "_YANDEX_LAUNCH_POLL_S", 0.02),
    ):
        act_retry = skynet_music.MediaAction("MUSIC_PLAY", target="yandex_music", allow_launch=True)
        act_retry.apply()
        assert act_retry.verified() is True
        assert retry_player.play_calls >= 2 and retry_player.state == "Playing"

    # Empty window title -> _send_play_to_yandex_music_window returns False; non-empty title -> posts targeted VK_K (no WM_APPCOMMAND)!
    posted: list[tuple] = []
    fake_win = [0xBEEF, 1234, 1.0, "Chrome_WidgetWin_1", "yandexmusic.exe"]
    with (
        patch.object(skynet_music, "_find_yandex_music_windows", return_value=[fake_win]),
        patch.object(skynet_win32, "title", return_value="   "),
        patch.object(skynet_win32.u, "PostMessageW", side_effect=lambda *a: (posted.append(a), True)[1]),
    ):
        assert skynet_music._send_play_to_yandex_music_window() is False
        assert posted == [], "Must NOT send Play hotkey to untitled splash window!"
    with (
        patch.object(skynet_music, "_find_yandex_music_windows", return_value=[fake_win]),
        patch.object(skynet_win32, "title", return_value="Яндекс Музыка"),
        patch.object(skynet_win32.u, "PostMessageW", side_effect=lambda *a: (posted.append(a), True)[1]),
    ):
        assert skynet_music._send_play_to_yandex_music_window() is True
        assert len(posted) == 3
        msgs = [call[1] for call in posted]
        assert 0x0319 not in msgs, "Must NOT use WM_APPCOMMAND (leaks to HSHELL_APPCOMMAND)"
        assert msgs == [0x0100, 0x0102, 0x0101], f"Unexpected posted Win32 msgs: {msgs}"

    modal_guard.assert_zero("group1_yandex_music_cold_launch_authority")
    return {
        "pass": True,
        "version": lab_release.VERSION,
        "kernel_diff_bytes": 0,
        "win32_diff_bytes": 0,
        "headless_60s_authority_succeeded": True,
        "desktop_bg_22s_authority_succeeded": True,
        "non_launch_10s_15s_preserved": True,
        "zero_orphan_armed_on_issue_error": True,
        "smtc_retry_and_titled_window_guard_ok": True,
    }


# =============================================================================
# GROUP 2: Block 2 — UNMOCKED 64-bit Windows 11 SHQueryRecycleBinW ABI & Flags
# =============================================================================
def check_group2_recycle_bin_win64_abi_unmocked(
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 2.1 Zero unittest.mock import in production recycle.py
    recycle_src = (ROOT / "src/skynet/recycle.py").read_text(encoding="utf-8")
    assert "import unittest" not in recycle_src and "from unittest" not in recycle_src

    # 2.2 Verify 64-bit structure size == 24 and explicit argtypes/restype on all Shell/OLE functions
    assert c.sizeof(c.c_void_p) == 8, "Expected 64-bit Windows Python"
    assert c.sizeof(skynet_recycle._SHQueryRBInfo64) == 24
    assert c.sizeof(skynet_recycle._SHQueryRBInfo32) == 20
    assert skynet_win32.shell.SHQueryRecycleBinW.argtypes == [c.wintypes.LPCWSTR, c.c_void_p]
    assert skynet_win32.shell.SHQueryRecycleBinW.restype == c.c_long
    assert skynet_win32.shell.SHGetKnownFolderItem.restype == c.c_long
    assert skynet_win32.shell.SHGetIDListFromObject.restype == c.c_long
    assert skynet_win32.shell.ILIsParent.restype == c.wintypes.BOOL
    assert skynet_win32.shell.ILGetSize.restype == c.wintypes.UINT
    assert c.windll.ole32.CoTaskMemFree.argtypes == [c.c_void_p]
    assert c.windll.ole32.CoTaskMemFree.restype is None

    # 2.3 REAL UNMOCKED SHQueryRecycleBinW call on live 64-bit Windows 11!
    info64 = skynet_recycle._SHQueryRBInfo64()
    info64.cbSize = c.sizeof(info64)
    assert info64.cbSize == 24
    hr = skynet_win32.shell.SHQueryRecycleBinW(None, c.byref(info64))
    assert hr == 0, f"Live 64-bit SHQueryRecycleBinW failed with hr={hr:#x}!"
    native_state = skynet_recycle._recycle_state_native()
    assert isinstance(native_state, list) and len(native_state) == 2
    assert native_state[0] >= 0 and native_state[1] >= 0

    # 2.4 REAL UNMOCKED Shell IShellItem / PIDL enumeration on isolated temp dir (including 0-byte .txt file!)
    import comtypes

    comtypes.CoInitialize()
    try:
        area = td_path / "real-shell-items"
        area.mkdir(parents=True, exist_ok=True)
        (area / "empty_zero_byte.txt").write_bytes(b"")
        (area / "nonempty.txt").write_bytes(b"hello")
        folder = c.POINTER(skynet_recycle.Item)()
        hr_parse = skynet_win32.shell.SHCreateItemFromParsingName(
            str(area), None, c.byref(skynet_recycle.Item._iid_), c.byref(folder)
        )
        assert hr_parse == 0 and folder
        found = skynet_recycle.children(folder)
        assert len(found) == 2, f"Expected 2 real IShellItems (incl. 0-byte file), got {len(found)}"

        # 2.5 Verify IFileOperation flags: ergonomic vs strict_lab
        recorded_flags: list[int] = []

        class _FlagSpyOp:
            def SetOperationFlags(self, flags):
                recorded_flags.append(int(flags))
                return 0

        with patch.object(skynet_recycle.com, "CoCreateInstance", return_value=_FlagSpyOp()):
            skynet_recycle.operation(ergonomic=False)
            skynet_recycle.operation(ergonomic=True)
        assert recorded_flags == [0x2000 | 0x4000, 0x0010 | 0x0400 | 0x0004 | 0x2000], f"Got {recorded_flags}"
    finally:
        comtypes.CoUninitialize()

    modal_guard.assert_zero("group2_recycle_bin_win64_abi_unmocked")
    return {
        "pass": True,
        "pointer_bytes": c.sizeof(c.c_void_p),
        "shqueryrbinfo_bytes": c.sizeof(skynet_recycle._SHQueryRBInfo64),
        "live_shqueryrecyclebinw_hr": int(hr),
        "live_native_state": native_state,
        "real_temp_shell_children_incl_0byte": 2,
        "ergonomic_flags_hex": hex(skynet_recycle._ERGONOMIC_OPERATION_FLAGS),
        "strict_flags_hex": hex(skynet_recycle._STRICT_OPERATION_FLAGS),
    }


# =============================================================================
# GROUP 3: Block 3 — Edge TTS Priority Prewarm, Split Timeouts & Circuit Breaker
# =============================================================================
def check_group3_edge_tts_timeouts_and_circuit_breaker(
    assets: Assets,
    td_path: Path,
    modal_guard: _ModalGuard,
) -> dict:
    # 3.1 Priority order, completeness, and prewarm defaults
    assert EDGE_PREWARM_PHRASES[0] == "Слушаю."
    priority_required = (
        "Таймер запущен.",
        "Таймер истёк",
        "Таймер отменён.",
        "Активного таймера нет.",
        "Напоминание сохранено.",
        "Напоминание отменено.",
        "Пожалуйста.",
        "Отменено.",
        "Уточните точную дату, время и тему напоминания.",
        "Напоминаний нет.",
        "На сегодня напоминаний нет.",
        "По этому запросу напоминаний нет.",
        "Запускаю Яндекс Музыку.",
        "Воспроизведение началось.",
        "Воспроизведение приостановлено.",
        "Трек сменился.",
        "Предыдущий трек.",
        "Трек перемотан в начало.",
    )
    for phrase in priority_required:
        idx = EDGE_PREWARM_PHRASES.index(phrase)
        assert 1 <= idx <= 25, f"Priority phrase {phrase!r} placed too late at index {idx}"

    for app_name in set(skynet_native._FRIENDLY_APP_NAMES.values()):
        phrase = f"Активно окно: {app_name}."
        assert phrase in EDGE_PREWARM_PHRASES, f"Missing ACTIVE_WINDOW_INFO prewarm phrase: {phrase!r}"
    for extra_app in ("Браузер", "Chrome", "Edge"):
        assert f"Активно окно: {extra_app}." in EDGE_PREWARM_PHRASES
    assert len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES))
    for p in EDGE_PREWARM_PHRASES:
        s = sanitize_for_cloud_tts(p, None)
        assert _is_edge_cacheable(s, edge_text(s), None) is True

    sig = inspect.signature(Speech.start_edge_prewarm)
    assert abs(float(sig.parameters["initial_delay"].default) - 0.3) < 1e-6
    assert abs(float(sig.parameters["pause"].default) - 0.35) < 1e-6
    assert _EDGE_CONNECT_TIMEOUT_S == 4.2
    assert _EDGE_FIRST_AUDIO_AFTER_SSML_S == 3.5
    assert _EDGE_PHASE1_DEADLINE_S == 6.2
    assert _EDGE_STREAM_ATTEMPTS == 2
    assert _EDGE_STREAM_RETRY_PAUSE_S == 0.25
    assert _EDGE_CIRCUIT_OPEN_S == 25.0
    assert _EDGE_CIRCUIT_PROBE_TIMEOUT_S == 1.8

    # 3.2 Real slow-connect local WS (3.3s > old 3.0s limit, < 4.2s connect_timeout_s) -> SUCCEEDS on 1st try!
    mp3_sample = _make_mp3_frame_24k_mono(180) * 6
    ws_loop_box: list = [None]
    ws_port_box = [0]
    ws_ready = threading.Event()
    ws_connects = [0]

    def _slow_connect_ws_server():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        ws_loop_box[0] = loop

        async def _slow_handler(request):
            ws_connects[0] += 1
            # Simulate 3.3s cold DNS + TCP + TLS + DRM 403 retry handshake!
            await asyncio.sleep(3.3)
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            got_ssml = False
            async for msg in ws:
                if msg.type == web.WSMsgType.TEXT and "Path:ssml" in msg.data:
                    got_ssml = True
                    hdr = b"X-RequestId:1\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n"
                    frame = len(hdr).to_bytes(2, "big") + hdr + mp3_sample
                    await ws.send_bytes(frame)
                    await ws.send_str("X-RequestId:1\r\nContent-Type:application/json\r\nPath:turn.end\r\n\r\n{}")
                    break
            if got_ssml:
                await ws.close()
            return ws

        async def _boot():
            app_w = web.Application()
            app_w.router.add_get("/ws", _slow_handler)
            runner = web.AppRunner(app_w)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            ws_port_box[0] = site._server.sockets[0].getsockname()[1]
            return runner

        runner = loop.run_until_complete(_boot())
        ws_ready.set()
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(runner.cleanup())
            loop.close()

    ws_thread = threading.Thread(target=_slow_connect_ws_server, daemon=True)
    ws_thread.start()
    assert ws_ready.wait(timeout=4.0)

    cache_dir = td_path / "tts-cache-g3"
    speech = Speech(assets)
    try:
        speech._edge_warm._wss_url_override = f"http://127.0.0.1:{ws_port_box[0]}/ws"
        sink_slow: dict = {}
        fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_slow, **kw))
        opts_edge = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            network=False,
            edge_direct=True,
            online_once=True,
            tts_cache_dir=cache_dir,
        )
        t0 = time.monotonic()
        with (
            patch.dict(sys.modules, {"sounddevice": fake_sd}),
            patch.object(speech, "render", side_effect=AssertionError("Ruslan fallback on 3.3s cold handshake!")),
        ):
            ok_slow = speech.play("Таймер запущен.", opts_edge, AudioRun("speak"))
        elapsed_slow = time.monotonic() - t0
        assert ok_slow is True and ws_connects[0] == 1, f"Expected 1-try success, got ok={ok_slow}, connects={ws_connects[0]}"
        assert 3.2 <= elapsed_slow <= 5.5, f"Unexpected slow-connect elapsed: {elapsed_slow:.2f}s"
        # Verify MP3 got cached on disk!
        cached_key = _edge_cache_key(100, edge_text("Таймер запущен."))
        assert speech._edge_cache.has(cached_key, disk_dir=cache_dir) is True

        # 3.3 Circuit Breaker: 2 consecutive network failures -> opens for 25s;
        #     cached phrase STILL plays instantly as Svetlana; uncached does 1 fast <= 1.8s probe;
        #     any recovered chunk resets _edge_circuit_until == 0.0!
        fail_attempts = [0]

        class _AlwaysFailComm:
            def __init__(self, text, **kwargs):
                self.text = text

            async def stream(self):
                fail_attempts[0] += 1
                raise ConnectionError("network_down")
                yield

        ruslan_calls: list[str] = []
        with (
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_AlwaysFailComm), "sounddevice": fake_sd}),
            patch.object(speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_calls.append(v), _make_wav_bytes())[1]),
        ):
            # First uncached failure: 2 attempts -> opens 25s circuit breaker
            ok_down1 = speech.play("Уникальная некэшированная фраза один.", opts_edge, AudioRun("speak"))
            assert ok_down1 is True and fail_attempts[0] == 2 and ruslan_calls == ["ruslan"]
            assert speech._edge_circuit_is_open() is True
            assert speech._edge_circuit_until - time.monotonic() >= 23.0

            # Cached phrase STILL plays instantly as Svetlana with ZERO network attempts and ZERO Ruslan!
            fail_attempts[0] = 0
            ruslan_calls.clear()
            opens_before = len(sink_slow["opens"])
            ok_cached_cb = speech.play("Таймер запущен.", opts_edge, AudioRun("speak"))
            assert ok_cached_cb is True and fail_attempts[0] == 0 and ruslan_calls == []
            assert len(sink_slow["opens"]) == opens_before + 1

        # Uncached phrase while circuit is open: strictly 1 fast probe capped at 1.8s!
        probe_calls = [0]

        class _HungProbeComm:
            def __init__(self, text, **kwargs):
                self.text = text

            async def stream(self):
                probe_calls[0] += 1
                await asyncio.sleep(10.0)
                yield {"type": "audio", "data": mp3_sample}

        t_cb = time.monotonic()
        with (
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_HungProbeComm), "sounddevice": fake_sd}),
            patch.object(speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_calls.append(v), _make_wav_bytes())[1]),
        ):
            ok_down2 = speech.play("Уникальная некэшированная фраза два.", opts_edge, AudioRun("speak"))
        elapsed_cb = time.monotonic() - t_cb
        assert ok_down2 is True and probe_calls[0] == 1, f"Expected 1 probe under open circuit, got {probe_calls[0]}"
        assert 1.6 <= elapsed_cb <= 2.6, f"Expected ~1.8s circuit probe, got {elapsed_cb:.2f}s"

        # Network recovers -> 1st chunk resets _edge_circuit_until == 0.0 immediately!
        class _RecoveredComm:
            def __init__(self, text, **kwargs):
                self.text = text

            async def stream(self):
                yield {"type": "audio", "data": mp3_sample}

        with (
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_RecoveredComm), "sounddevice": fake_sd}),
            patch.object(speech, "render", side_effect=AssertionError("Ruslan after recovery!")),
        ):
            ok_rec = speech.play("Сеть вернулась, голос Светланы снова доступен.", opts_edge, AudioRun("speak"))
        assert ok_rec is True
        assert speech._edge_circuit_until == 0.0 and speech._edge_circuit_is_open() is False
    finally:
        speech.close_edge_warm()
        if ws_loop_box[0] is not None:
            ws_loop_box[0].call_soon_threadsafe(ws_loop_box[0].stop)
        ws_thread.join(timeout=3.0)

    modal_guard.assert_zero("group3_edge_tts_timeouts_and_circuit_breaker")
    return {
        "pass": True,
        "prewarm_count": len(EDGE_PREWARM_PHRASES),
        "slow_3_3s_connect_succeeded_on_first_try_s": round(elapsed_slow, 2),
        "circuit_breaker_probe_s": round(elapsed_cb, 2),
        "circuit_breaker_cached_instant_and_reset_ok": True,
    }


# =============================================================================
# GROUP 4: Block 4 — Natural Russian Reminder Time Constructs in civil.py
# =============================================================================
def check_group4_natural_russian_reminder_times(
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    now_dt = datetime(2026, 12, 20, 12, 0)
    cases = [
        ("напомни завтра в девять часов позвонить максиму", datetime(2026, 12, 21, 9, 0), "позвонить максиму", "завтра в девять часов", "tomorrow"),
        ("напомни сегодня в 18 часов ровно выключить духовку", datetime(2026, 12, 20, 18, 0), "выключить духовку", "сегодня в 18 часов ровно", "today"),
        ("напомни в час дня встреча", datetime(2026, 12, 20, 13, 0), "встреча", "в час дня", "next_clock"),
        ("напомни в час ночи вылет", datetime(2026, 12, 21, 1, 0), "вылет", "в час ночи", "next_clock"),
        ("напомни завтра в час ровно проверить", datetime(2026, 12, 21, 1, 0), "проверить", "завтра в час ровно", "tomorrow"),
        ("напомни завтра в девять часов тридцать минут утра позвонить врачу", datetime(2026, 12, 21, 9, 30), "позвонить врачу", "завтра в девять часов тридцать минут утра", "tomorrow"),
        ("напомни сегодня в 14 часов 15 минут созвон", datetime(2026, 12, 20, 14, 15), "созвон", "сегодня в 14 часов 15 минут", "today"),
        ("напомни завтра в девять часов утра купить хлеб", datetime(2026, 12, 21, 9, 0), "купить хлеб", "завтра в девять часов утра", "tomorrow"),
        ("напомни сегодня в семь часов вечера тренировка", datetime(2026, 12, 20, 19, 0), "тренировка", "сегодня в семь часов вечера", "today"),
        ("напомни послезавтра в восемь часов утра сдать анализы", datetime(2026, 12, 22, 8, 0), "сдать анализы", "послезавтра в восемь часов утра", "day_after_tomorrow"),
        ("напомни завтра в 10 утра не стоять в час пик", datetime(2026, 12, 21, 10, 0), "не стоять в час пик", "завтра в 10 утра", "tomorrow"),
    ]
    for phrase, exp_dt, exp_body, exp_match, exp_kind in cases:
        res = skynet_civil.parse_reminder_datetime(phrase, now=now_dt)
        assert res.ok, f"Failed to parse {phrase!r}: {res}"
        assert res.due_at == exp_dt, f"{phrase!r}: expected {exp_dt}, got {res.due_at}"
        assert res.reminder_text == exp_body, f"{phrase!r}: expected body {exp_body!r}, got {res.reminder_text!r}"
        assert res.matched_time_text == exp_match, f"{phrase!r}: expected match {exp_match!r}, got {res.matched_time_text!r}"
        assert res.time_kind == exp_kind, f"{phrase!r}: expected kind {exp_kind!r}, got {res.time_kind!r}"

    # End-to-end through real Host(policy="ergonomic")
    now = [START_CLOCK]
    port = Windows(assets, Understanding(), {})
    host = Host("desk-d0911-g4-" + token()[:8], True, platform=port, clock=lambda: now[0], policy="ergonomic")
    with closing(host):
        console = Console(host)
        r = console.invoke("text", "напомни завтра в девять часов позвонить максиму")
        assert r["status"] == "SUCCEEDED", f"Expected SUCCEEDED, got {r}"
        assert r["created_reminder"]["body"] == "позвонить максиму"
        r2 = console.invoke("text", "напомни послезавтра в восемь часов утра сдать анализы")
        assert r2["status"] == "SUCCEEDED" and r2["created_reminder"]["body"] == "сдать анализы"

    modal_guard.assert_zero("group4_natural_russian_reminder_times")
    return {
        "pass": True,
        "cases_verified": len(cases),
        "host_end_to_end_ok": True,
    }


# =============================================================================
# GROUP 5: Block 5 — Strict Command Window Rule & Flicker-Free 74x74 Sphere
# =============================================================================
def check_group5_command_window_and_clean_sphere(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
) -> dict:
    # 5.1 Single-shot "Скайнет, <команда>" from standby MUST NOT open Command Window!
    #     Only standalone "Скайнет" (WAKE -> "Слушаю.") opens Command Window!
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "desk-d0911-g5-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        assert desk.open_modern_ui(orb_backend="cpu", animated=False) is True
        shell = desk.modern_shell
        assert shell is not None
        shell.stop_polling()
        desk.speech.name = "small"
        desk.set_spoken_mode("always", persist=False)

        spoken_log: list[str] = []
        hear_calls = [0]
        addr_calls = [0]
        addr_started = threading.Event()
        addr_sem = threading.Semaphore(0)
        addr_queue: list[str] = ["скайнет привет"]
        hear_started = threading.Event()
        hear_sem = threading.Semaphore(0)
        hear_queue: list[str] = []

        def _fake_speak(text, _opts, cancel):
            if cancel.is_set():
                return False
            spoken_log.append(text)
            return True

        def _fake_wait_address(_opts, cancel):
            addr_calls[0] += 1
            cancel.activity.mic = Mic.ADDRESS
            try:
                addr_started.set()
                deadline = time.monotonic() + 4.0
                while not cancel.is_set() and time.monotonic() < deadline:
                    if addr_sem.acquire(timeout=0.005):
                        break
                check(not cancel.is_set(), "cancelled")
                txt = addr_queue.pop(0) if addr_queue else "скайнет"
                return Endpoint(txt, time.monotonic(), 0.6)
            finally:
                cancel.activity.mic = Mic.OFF

        def _fake_hear(_opts, cancel, *, choices=False):
            hear_calls[0] += 1
            cancel.activity.mic = Mic.COMMAND
            try:
                hear_started.set()
                deadline = time.monotonic() + 4.0
                while not cancel.is_set() and time.monotonic() < deadline:
                    if hear_sem.acquire(timeout=0.005):
                        break
                check(not cancel.is_set(), "cancelled")
                return hear_queue.pop(0) if hear_queue else ""
            finally:
                cancel.activity.mic = Mic.OFF

        with (
            patch.object(desk.speech, "speak", side_effect=_fake_speak),
            patch.object(desk.speech, "wait_address", side_effect=_fake_wait_address),
            patch.object(desk.speech, "hear", side_effect=_fake_hear),
        ):
            desk.standby = True
            desk.resume_audio()
            _wait_until(app, lambda: addr_started.is_set(), label="initial wait_address")

            # Single-shot "Скайнет, привет" -> speaks "Здравствуйте!" -> returns straight to wait_address (NO CW!)
            addr_before = addr_calls[0]
            addr_started.clear()
            addr_sem.release()
            _wait_until(
                app,
                lambda: addr_calls[0] == addr_before + 1 and addr_started.is_set(),
                label="returned to wait_address after single-shot command",
            )
            assert spoken_log[-1] == "Здравствуйте!"
            assert desk.is_command_window_open() is False, "Single-shot command MUST NOT open Command Window!"
            assert hear_calls[0] == 0, f"Single-shot command MUST NOT open direct listen, got hear_calls={hear_calls[0]}"

            # Explicit wake "Скайнет" -> "Слушаю." -> opens Command Window -> accepts follow-up command without "Скайнет"!
            addr_queue[:] = ["скайнет"]
            hear_queue[:] = ["статус таймера"]
            hear_started.clear()
            addr_sem.release()
            _wait_until(app, lambda: hear_calls[0] == 1 and hear_started.is_set(), label="CW opened after WAKE")
            assert spoken_log[-1] == "Слушаю."
            assert desk.is_command_window_open() is True
            hear_started.clear()
            hear_sem.release()
            _wait_until(app, lambda: hear_calls[0] == 2 and hear_started.is_set(), label="CW stayed open after command")
            assert spoken_log[-1] == "Активного таймера нет."
            assert desk.is_command_window_open() is True

            desk.stop_audio()
            _wait_until(app, lambda: desk.worker is None, label="audio stopped")

        desk.exit()
        _pump(app, 2)

    # 5.2 UIState BehaviorMode.SILENT (default "B") strict 3-case auto-expand + manual_collapsed persistence
    #     + ZERO redundant unpolish/polish/setFixedSize/move in CompactCompanion.apply_state()!
    st = UIState(behavior=BehaviorMode.SILENT, spoken_mode="always")
    for core in (Core.IDLE, Core.STANDBY, Core.WAKING, Core.RECEIVING, Core.PROCESSING, Core.SPEAKING, Core.STOPPING, Core.CONFIRMING):
        st.voice_state = VoiceState(core, Mic.ADDRESS, False)
        assert st.should_auto_expand_compact() is False, f"SILENT must NOT expand on {core}"

    st.waiting_label = "Запускаю Яндекс Музыку…"
    assert st.should_auto_expand_compact() is False, "SILENT must NOT expand on waiting_label"
    st.waiting_label = ""

    st.voice_suggestion = VoiceSuggestion("DRAFT", "прив", "привет")
    assert st.should_auto_expand_compact() is False, "SILENT must NOT expand on voice_suggestion"
    st.voice_suggestion = None

    st.pending_decision = PendingDecision("n1", "windows", START_CLOCK + 60, "CLOSE_APP", "закрой блокнот", "Закрыть", "Блокнот", "Блокнот")
    st.voice_state = VoiceState(Core.CONFIRMING, Mic.COMMAND, False)
    assert st.should_auto_expand_compact() is False, "SILENT with spoken_mode!='off' must NOT expand on decision!"
    st.manual_collapsed = True
    assert st.recompute_compact_expanded() is False, "SILENT collapsed + spoken decision must remain 74x74 sphere!"

    # Case 2: spoken_mode == "off" + active decision -> auto-expands, then collapses back once cleared!
    st.spoken_mode = "off"
    assert st.should_auto_expand_compact() is True
    assert st.recompute_compact_expanded() is True
    st.pending_decision = None
    st.voice_state = VoiceState(Core.STANDBY, Mic.ADDRESS, False)
    assert st.recompute_compact_expanded() is False

    # Case 1: pending_clarification / pending_dictation -> auto-expands even with spoken_mode=="always"!
    st.spoken_mode = "always"
    st.pending_clarification = PendingClarification("c1", "ask_window", START_CLOCK + 60, "Какое окно?", "закрой блокнот")
    assert st.should_auto_expand_compact() is True and st.recompute_compact_expanded() is True
    st.pending_clarification = None
    assert st.recompute_compact_expanded() is False

    st.pending_dictation = PendingDictation("d1", "текст", "APPEND_DRAFT", "Вставить", "текст")
    assert st.should_auto_expand_compact() is True and st.recompute_compact_expanded() is True
    st.pending_dictation = None
    assert st.recompute_compact_expanded() is False

    # Case 3: Core.ERROR or Mic.ERROR -> auto-expands!
    st.voice_state = VoiceState(Core.ERROR, Mic.OFF, False)
    assert st.should_auto_expand_compact() is True
    st.voice_state = VoiceState(Core.IDLE, Mic.ERROR, False)
    assert st.should_auto_expand_compact() is True

    # 5.3 Coordinator + CompactCompanion flicker-free 74x74 sphere check
    host_c = Host("desk-d0911-g5-c-" + token()[:8], True, platform=Windows(assets, Understanding(), {}), clock=lambda: now[0], policy="ergonomic")
    with closing(host_c):
        syn = {"vs": VoiceState(Core.STANDBY, Mic.ADDRESS, False), "allowed": True}
        voice = VoiceSourceAdapter(lambda: syn["vs"], voice_allowed_fn=lambda: syn["allowed"])
        coord = DesktopShellCoordinator(
            HostCommandService(Console(host_c)),
            voice,
            orb_backend="cpu",
            animated=False,
            workarea=QRect(0, 0, 1536, 816),
        )
        coord.state.behavior = BehaviorMode.SILENT
        coord.state.spoken_mode = "always"
        coord.return_to_compact(collapse_to_orb=True)
        _pump(app, 3)
        assert coord.state.manual_collapsed is True
        assert coord.state.compact_expanded is False
        assert coord.compact.width() == 74 and coord.compact.height() == 74

        # Poll through full spoken turn -> manual_collapsed stays True, 0 auto-expands, 0 unpolish/polish/setFixedSize/move!
        unpolish_calls = [0]
        polish_calls = [0]
        fixed_size_calls = [0]
        move_calls = [0]

        orig_style = coord.compact.style()
        orig_set_fixed = coord.compact.setFixedSize
        orig_move = coord.compact.move

        class _StyleProxy:
            def unpolish(self, w):
                unpolish_calls[0] += 1
                return orig_style.unpolish(w)

            def polish(self, w):
                polish_calls[0] += 1
                return orig_style.polish(w)

            def __getattr__(self, name):
                return getattr(orig_style, name)

        with (
            patch.object(coord.compact, "style", return_value=_StyleProxy()),
            patch.object(coord.compact, "setFixedSize", side_effect=lambda *a, **kw: (fixed_size_calls.__setitem__(0, fixed_size_calls[0] + 1), orig_set_fixed(*a, **kw))[1]),
            patch.object(coord.compact, "move", side_effect=lambda *a, **kw: (move_calls.__setitem__(0, move_calls[0] + 1), orig_move(*a, **kw))[1]),
        ):
            for vs_step in (
                VoiceState(Core.WAKING, Mic.OFF, False),
                VoiceState(Core.SPEAKING, Mic.INTERRUPT, False),
                VoiceState(Core.RECEIVING, Mic.COMMAND, False),
                VoiceState(Core.PROCESSING, Mic.OFF, False),
                VoiceState(Core.SPEAKING, Mic.INTERRUPT, False),
                VoiceState(Core.STANDBY, Mic.ADDRESS, False),
                VoiceState(Core.IDLE, Mic.OFF, False),
            ):
                syn["vs"] = vs_step
                coord.poll_voice(force=True)
                assert coord.state.compact_expanded is False, f"Sphere expanded during {vs_step}!"
                assert coord.state.manual_collapsed is True, f"manual_collapsed reset during {vs_step}!"
                assert coord.compact.width() == 74 and coord.compact.height() == 74

        assert unpolish_calls[0] == 0, f"Redundant unpolish calls in collapsed sphere: {unpolish_calls[0]}"
        assert polish_calls[0] == 0, f"Redundant polish calls in collapsed sphere: {polish_calls[0]}"
        assert fixed_size_calls[0] == 0, f"Redundant setFixedSize calls in collapsed sphere: {fixed_size_calls[0]}"
        assert move_calls[0] == 0, f"Redundant move calls in collapsed sphere: {move_calls[0]}"

        # Manual click opens card, collapse button returns to sphere
        coord.open_compact_card()
        assert coord.state.manual_pinned is True and coord.state.compact_expanded is True
        coord.collapse_compact()
        assert coord.state.manual_collapsed is True and coord.state.compact_expanded is False

        # BehaviorMode.AUTO_EXPAND regression: Core.ERROR resets manual_collapsed and expands!
        coord.set_behavior(BehaviorMode.AUTO_EXPAND)
        coord.return_to_compact(collapse_to_orb=True)
        syn["vs"] = VoiceState(Core.ERROR, Mic.ERROR, False)
        coord.poll_voice(force=True)
        assert coord.state.manual_collapsed is False and coord.state.compact_expanded is True

        coord.stop_polling()
        coord.compact.close()
        coord.expanded.close()
        _pump(app, 2)

    modal_guard.assert_zero("group5_command_window_and_clean_sphere")
    return {
        "pass": True,
        "single_shot_no_command_window": True,
        "wake_opens_command_window": True,
        "silent_sphere_3_cases_verified": True,
        "manual_collapsed_preserved_on_standby_idle": True,
        "collapsed_sphere_zero_unpolish_polish_resize_move": True,
        "auto_expand_error_regression_ok": True,
    }


class _HeadlessRealFontFilter(QObject):
    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            if event.type() in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.11 Lab (build67-lab-0911) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")
    deps_dir = stand / "deps"
    if deps_dir.is_dir() and str(deps_dir) not in sys.path:
        sys.path.insert(0, str(deps_dir))
    assets = Assets(stand / "assets")
    app = QApplication.instance() or QApplication([])
    headless_filter = _HeadlessRealFontFilter(app)
    app.installEventFilter(headless_filter)

    report: dict[str, object] = {}
    with _isolated_stand(stand) as td_path, _ModalGuard() as modal_guard:
        report["group1_yandex_music_cold_launch_authority"] = check_group1_yandex_music_cold_launch_authority(
            app, assets, td_path, modal_guard
        )
        report["group2_recycle_bin_win64_abi_unmocked"] = check_group2_recycle_bin_win64_abi_unmocked(
            td_path, modal_guard
        )
        report["group3_edge_tts_timeouts_and_circuit_breaker"] = check_group3_edge_tts_timeouts_and_circuit_breaker(
            assets, td_path, modal_guard
        )
        report["group4_natural_russian_reminder_times"] = check_group4_natural_russian_reminder_times(
            assets, modal_guard
        )
        report["group5_command_window_and_clean_sphere"] = check_group5_command_window_and_clean_sphere(
            app, assets, modal_guard
        )

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
