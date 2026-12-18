"""Desktop 0.9.2 comprehensive verification suite: WinRT SMTC root fix, Music vs Video/Browser separation,
music_target preference, natural media phrases, CommandFeed media subtitle, and non-blocking MUSIC_* UNKNOWN.

Runs strictly on synthetic WinRT doubles inside isolated temporary profiles in D:/SkynetVS-Lab.
Zero access to real Windows media sessions, real audio devices, real windows, or owner profiles.
"""
from __future__ import annotations

import argparse
import ast
import base64
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import io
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
for _i, _arg in enumerate(sys.argv[1:], start=1):
    if _arg == "--stand" and _i + 1 < len(sys.argv):
        _deps = Path(sys.argv[_i + 1]) / "deps"
        if _deps.is_dir():
            sys.path.insert(0, str(_deps))
        break
    if _arg.startswith("--stand="):
        _deps = Path(_arg.split("=", 1)[1]) / "deps"
        if _deps.is_dir():
            sys.path.insert(0, str(_deps))
        break
else:
    _default_deps = Path("D:/SkynetVS-Lab/B16-afe96736/deps")
    if _default_deps.is_dir():
        sys.path.insert(0, str(_default_deps))

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QLabel, QMessageBox

import winrt.windows.media.control as winrt_control
from skynet import background as skynet_bg
from skynet import main as skynet_main
from skynet import output as skynet_output
from skynet import profile as skynet_profile
from skynet import services as skynet_services
from skynet import sound as skynet_sound
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, has_explicit_gain, settings
from skynet.host import Host
from skynet.intents import Intent
from skynet.interface import Console
from skynet.language import Understanding, parse
from skynet.media_phrases import BROWSER_MEDIA_PHRASES, MUSIC_PHRASES
from skynet.music import (
    ACTIONS,
    TICKS,
    is_browser_source,
    is_yandex_music_source,
    matches_media_target,
)
from skynet.native import Windows
from skynet.profile import check, token
from skynet.responses import REFUSALS, argument_hint, spoken_reply
from skynet.sound import AudioRun, Speech, _edge_volume
from skynet.voice import Readings, correction

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 17, 15, 0, tzinfo=ZONE).timestamp())


def _pump(app: QApplication, rounds: int = 4) -> None:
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


def _enter(app: QApplication, widget, text: str) -> None:
    widget.setFocus()
    widget.setText(text)
    widget.textEdited.emit(text)
    QTest.keyClick(widget, Qt.Key_Return)
    _pump(app)


def _click(app: QApplication, button) -> None:
    QTest.mouseClick(button, Qt.LeftButton)
    _pump(app)


def _poll_bg(app: QApplication, desk: Desktop, *, timeout: float = 8.0) -> list[dict]:
    stages: list[dict] = []
    deadline = time.monotonic() + timeout
    while desk.port.background is not None and time.monotonic() < deadline:
        job = desk.port.background
        _wait_until(
            app,
            lambda j=job: j.done.is_set(),
            timeout=max(0.5, deadline - time.monotonic()),
            label="background job done",
        )
        stages.append(
            {
                "preparing": bool(getattr(job, "preparing", False)),
                "skill": getattr(job, "skill", None) or getattr(getattr(job, "plan", None), "skill", ""),
                "claimed": bool(getattr(job, "claimed", False)),
            }
        )
        desk.receive_background()
        _pump(app)
    assert desk.port.background is None, "Background job did not settle in time"
    return stages


class _ApartmentTracker:
    """Simulates COM/WinRT MTA per thread and enforces that wrappers are NEVER used cross-thread or post-uninit."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._active: dict[int, int] = {}
        self.thread_ids_seen: set[int] = set()

    @contextmanager
    def apartment(self):
        tid = threading.get_ident()
        with self._lock:
            self._seq += 1
            apt_id = self._seq
            self._active[tid] = apt_id
            self.thread_ids_seen.add(tid)
        try:
            yield
        finally:
            with self._lock:
                if self._active.get(tid) == apt_id:
                    del self._active[tid]

    def current_token(self) -> tuple[int, int]:
        tid = threading.get_ident()
        with self._lock:
            apt_id = self._active.get(tid)
        assert apt_id is not None, f"WinRT call outside apartment on thread {tid}!"
        return (tid, apt_id)

    def assert_valid(self, bound_token: tuple[int, int]) -> None:
        cur = self.current_token()
        assert cur == bound_token, (
            f"WinRT COM wrapper leaked across thread/apartment! created={bound_token}, used={cur}"
        )


class _PlayerBackend:
    """Mutable synthetic media player state behind freshly allocated per-call pywinrt-style wrappers."""

    def __init__(
        self,
        source: str,
        *,
        title: str = "Трек 1",
        artist: str = "Исполнитель",
        album: str = "Альбом",
        track_number: int = 1,
        state: str = "Playing",
        start: int = 0,
        end: int = 240,
        position: int = 45,
        stale_restart_timestamp: bool = True,
        restart_target_sec: int = 1,
        no_effect_on_next: bool = False,
        update_meta_on_play: tuple[str, str] | None = None,
    ) -> None:
        self.source = source
        self.title = title
        self.artist = artist
        self.album = album
        self.track_number = track_number
        self.state = state
        self.start = start
        self.end = end
        self.position = position
        self.updated = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
        self.controls = SimpleNamespace(**{flag: True for flag, _ in ACTIONS.values()})
        self.stale_restart_timestamp = stale_restart_timestamp
        self.restart_target_sec = restart_target_sec
        self.no_effect_on_next = no_effect_on_next
        self.update_meta_on_play = update_meta_on_play
        self.calls: list[tuple[str, object]] = []
        self.read_count = 0
        self.next_index = 1
        self.prev_index = 1

    def record_action(self, name: str, value=None) -> bool:
        self.calls.append((name, value))
        if name == "play":
            self.state = "Playing"
            if self.update_meta_on_play is not None:
                self.title, self.artist = self.update_meta_on_play
        elif name == "pause":
            self.state = "Paused"
        elif name == "next":
            if not self.no_effect_on_next:
                self.next_index += 1
                self.title = f"Следующий {self.next_index}"
                self.artist = f"Артист {self.next_index}"
                self.track_number += 1
        elif name == "previous":
            self.prev_index += 1
            self.title = f"Предыдущий {self.prev_index}"
            self.artist = f"Артист назад {self.prev_index}"
            self.track_number = max(1, self.track_number - 1)
        elif name == "seek":
            self.position = self.restart_target_sec
            if not self.stale_restart_timestamp:
                self.updated = datetime.now(timezone.utc)
        return True


class _FreshWinRTWrapper:
    """Deliberately distinct Python object on EVERY manager call (identity equality only, like pywinrt!)."""

    def __init__(self, backend: _PlayerBackend, tracker: _ApartmentTracker, bound_token: tuple[int, int]) -> None:
        self._backend = backend
        self._tracker = tracker
        self._bound = bound_token

    @property
    def source_app_user_model_id(self) -> str:
        self._tracker.assert_valid(self._bound)
        return self._backend.source

    async def try_get_media_properties_async(self):
        self._tracker.assert_valid(self._bound)
        self._backend.read_count += 1
        return SimpleNamespace(
            title=self._backend.title,
            artist=self._backend.artist,
            album_title=self._backend.album,
            track_number=self._backend.track_number,
        )

    def get_playback_info(self):
        self._tracker.assert_valid(self._bound)
        return SimpleNamespace(
            playback_status=SimpleNamespace(name=self._backend.state.upper()),
            controls=self._backend.controls,
        )

    def get_timeline_properties(self):
        self._tracker.assert_valid(self._bound)
        return SimpleNamespace(
            start_time=timedelta(seconds=self._backend.start),
            end_time=timedelta(seconds=self._backend.end),
            min_seek_time=timedelta(seconds=self._backend.start),
            max_seek_time=timedelta(seconds=self._backend.end),
            position=timedelta(seconds=self._backend.position),
            last_updated_time=self._backend.updated,
        )

    async def try_play_async(self) -> bool:
        self._tracker.assert_valid(self._bound)
        return self._backend.record_action("play")

    async def try_pause_async(self) -> bool:
        self._tracker.assert_valid(self._bound)
        return self._backend.record_action("pause")

    async def try_skip_next_async(self) -> bool:
        self._tracker.assert_valid(self._bound)
        return self._backend.record_action("next")

    async def try_skip_previous_async(self) -> bool:
        self._tracker.assert_valid(self._bound)
        return self._backend.record_action("previous")

    async def try_change_playback_position_async(self, value: int) -> bool:
        self._tracker.assert_valid(self._bound)
        return self._backend.record_action("seek", value)


class _FreshWinRTManager:
    """Returns a NEW _FreshWinRTWrapper instance on EVERY get_current_session() and get_sessions() call."""

    def __init__(self, tracker: _ApartmentTracker, sessions: list[_PlayerBackend], current: _PlayerBackend | None) -> None:
        self._tracker = tracker
        self.sessions = list(sessions)
        self.current = current
        self.request_count = 0

    async def request_async(self):
        tok = self._tracker.current_token()
        self.request_count += 1
        manager = self

        class _BoundManager:
            def get_current_session(self):
                manager._tracker.assert_valid(tok)
                if manager.current is None:
                    return None
                return _FreshWinRTWrapper(manager.current, manager._tracker, tok)

            def get_sessions(self):
                manager._tracker.assert_valid(tok)
                return [_FreshWinRTWrapper(b, manager._tracker, tok) for b in manager.sessions]

        return _BoundManager()


class _FakeAudioState:
    def __init__(self, level: float = 0.50, muted: bool = False, device_id: str = "dev-hp-092") -> None:
        self.device_id = device_id
        self.level = float(level)
        self.muted = bool(muted)

    def volume(self):
        return (None, [self.device_id, round(self.level, 4), self.muted])

    def set_audio(self, old, new):
        self.level = float(new[1])
        self.muted = bool(new[2])

    def audio_matches(self, expected):
        return (
            expected[0] == self.device_id
            and abs(self.level - float(expected[1])) < 0.005
            and self.muted == bool(expected[2])
        )

    def snapshot(self):
        dev = SimpleNamespace(id=self.device_id, label=lambda: "Наушники (Mock 092)")
        return SimpleNamespace(
            active=(dev,),
            defaults=(self.device_id, self.device_id, self.device_id),
            device=lambda key: dev,
            describe=lambda: {"Мультимедиа": "Наушники (Mock 092)"},
        )


def _make_desktop(app: QApplication, assets: Assets, name: str, now_box: list[int], *, create: bool = True, ergonomic_load: bool = False):
    port = Windows(assets, Understanding(), {})
    host = Host(name, create, platform=port, clock=lambda: now_box[0])
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=ergonomic_load))
    desk = Desktop(Console(host), smoke=True)
    desk.poller.stop()
    return host, desk


def _open_modern(app: QApplication, desk: Desktop):
    ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
    assert ok is True and desk.modern_active is True
    shell = desk.modern_shell
    assert shell is not None
    shell.stop_polling()
    shell.set_workarea(QRect(0, 0, 1280, 720))
    _pump(app)
    return shell


@contextmanager
def _isolated_stand(stand: Path):
    with (
        tempfile.TemporaryDirectory(prefix="d092-check-", dir=stand) as td,
        patch.object(skynet_profile, "LAB", Path(td)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.ui.pages.audio_output.snapshot", Mock(side_effect=OSError)),
        patch("skynet.win32.volume", Mock(side_effect=OSError)),
    ):
        yield Path(td)


def check_classifiers_and_language() -> dict:
    # 1. Source classifiers: browsers NEVER confused with Yandex Music!
    browsers = [
        "YandexBrowser.exe",
        r"C:\Users\Test\AppData\Local\Yandex\YandexBrowser\Application\browser.exe",
        "ru.yandex.browser",
        "Yandex.Browser",
        "Chrome",
        "chrome.exe",
        "MSEdge",
        "MicrosoftEdge",
        "firefox.exe",
        "308046b0af4a39cb",
        "opera.exe",
        "brave.exe",
        "vivaldi.exe",
        "waterfox.exe",
        "librewolf.exe",
        r"C:\Apps\Arc\arc.exe",
        r"C:\Apps\Zen\zen.exe",
    ]
    for src in browsers:
        assert is_browser_source(src), f"Expected browser: {src}"
        assert not is_yandex_music_source(src), f"Browser misclassified as Yandex Music: {src}"
        assert matches_media_target(src, "browser"), f"Expected match browser: {src}"
        assert not matches_media_target(src, "yandex_music"), f"Browser matched yandex_music: {src}"
        assert not matches_media_target(src, "non_browser"), f"Browser matched non_browser: {src}"

    ym_sources = [
        "ru.yandex.desktop.music",
        "Yandex.Music",
        "YandexMusic.exe",
        "ru.yandex.music",
        "Яндекс Музыка",
        "Яндекс.Музыка",
        r"C:\Users\Test\AppData\Local\Programs\YandexMusic\Яндекс Музыка.exe",
        "yandex_custom_music_app",
    ]
    for src in ym_sources:
        assert not is_browser_source(src), f"Yandex Music misclassified as browser: {src}"
        assert is_yandex_music_source(src), f"Expected Yandex Music: {src}"
        assert matches_media_target(src, "yandex_music")
        assert matches_media_target(src, "non_browser")
        assert not matches_media_target(src, "browser")

    other_players = ["Spotify.exe", "AIMP.exe", "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"]
    for src in other_players:
        assert not is_browser_source(src)
        assert not is_yandex_music_source(src)
        assert matches_media_target(src, "non_browser")
        assert not matches_media_target(src, "yandex_music")
        assert not matches_media_target(src, "browser")

    assert not is_browser_source("") and not is_yandex_music_source("") and not matches_media_target("", "non_browser")

    # 2. All Music & Browser phrases + negative prefixes + argument_hint + voice repair guard
    music_count = 0
    for skill, phrases in MUSIC_PHRASES.items():
        for phrase in phrases:
            got = parse(phrase)
            assert got == Intent(skill, ""), f"Expected ({skill}, '') for {phrase!r}, got {got}"
            assert parse("не " + phrase).skill == "DENY", f"Negative prefix leaked: {phrase!r}"
            assert parse("он сказал " + phrase).skill == "DENY", f"Quote prefix leaked: {phrase!r}"
            music_count += 1

    browser_count = 0
    for skill, phrases in BROWSER_MEDIA_PHRASES.items():
        for phrase in phrases:
            got = parse(phrase)
            assert got == Intent(skill, "browser"), f"Expected ({skill}, 'browser') for {phrase!r}, got {got}"
            assert parse("не " + phrase).skill == "DENY", f"Negative prefix leaked: {phrase!r}"
            assert parse("он сказал " + phrase).skill == "DENY", f"Quote prefix leaked: {phrase!r}"
            browser_count += 1

    for skill in ACTIONS:
        hint = argument_hint(Intent(skill, "browser"))
        assert hint.startswith("Видео в браузере · "), f"Missing browser hint for {skill}: {hint!r}"

    # Repair allows close variants within same contour, NEVER swaps music <-> browser!
    assert correction("включи яндкс музыку", ("включи яндекс музыку",), False) == ("включи яндекс музыку", "MUSIC_PLAY")
    assert correction("поставь видео в браузер на паузу", ("поставь видео в браузере на паузу",), False) == (
        "поставь видео в браузере на паузу",
        "MUSIC_PAUSE",
    )
    assert correction("поставь видеоо на паузу", ("поставь музыку на паузу",), False) is None
    assert correction("поставь музыкуу на паузу", ("поставь видео на паузу",), False) is None
    assert correction("включи роликк в браузере", ("включи яндекс музыку",), False) is None

    # 3. No regressions on targets, recording, and all 86 exact forms of 0.8.9
    assert parse("открой ютуб") == Intent("OPEN_URL", "youtube")
    assert parse("запусти ютуб") == Intent("OPEN_URL", "youtube")
    assert parse("открой браузер") == Intent("OPEN_APP", "chrome")
    assert parse("включи браузер") == Intent("OPEN_APP", "chrome")
    assert parse("запиши видео с экрана") == Intent("START_SCREEN_RECORDING", "")
    assert parse("начни видеозапись") == Intent("START_SCREEN_RECORDING", "")
    assert parse("сними на видео экран") == Intent("START_SCREEN_RECORDING", "")

    source_089 = subprocess.check_output(
        ["git", "show", "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba:modules/intent_rules.py"],
        cwd=ROOT,
    )
    node, = [
        n
        for n in ast.parse(source_089).body
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == "EXACT_INTENT_RULES"
    ]
    forms_089 = ast.literal_eval(node.value)
    assert len(forms_089) == 86
    for phrase, expected_skill in forms_089.items():
        got = parse(phrase)
        if phrase == "остановись":
            assert got == Intent("STOP_TALKING", "context")
        else:
            assert got.skill == expected_skill, f"0.8.9 form broken: {phrase!r} -> {got} vs {expected_skill}"

    return {
        "pass": True,
        "browsers_checked": len(browsers),
        "yandex_music_checked": len(ym_sources),
        "music_phrases": music_count,
        "browser_phrases": browser_count,
        "forms_089_preserved": len(forms_089),
    }


def check_scenarios_1_to_5_and_prefs(app: QApplication, assets: Assets, stand: Path) -> dict:
    now = [START_CLOCK]
    pname = "d092-media-" + token()[:10]
    tracker = _ApartmentTracker()

    # Verify our wrapper factory truly produces distinct unequal objects (like pywinrt)
    with tracker.apartment():
        b_probe = _PlayerBackend("ru.yandex.desktop.music")
        m_probe = _FreshWinRTManager(tracker, [b_probe], b_probe)
        import asyncio
        bm = asyncio.run(m_probe.request_async())
        w1 = bm.get_current_session()
        w2 = bm.get_current_session()
        w3 = bm.get_sessions()[0]
        assert w1 is not w2 and w1 != w2 and w1 != w3 and w2 != w3, "Wrappers must be distinct like pywinrt"

    host, desk = _make_desktop(app, assets, pname, now, create=True)
    with (
        closing(host),
        patch.object(skynet_bg, "apartment", tracker.apartment),
    ):
        shell = _open_modern(app, desk)
        spoken_log: list[str] = []

        def _capture_speak(phrase, *a, **kw):
            spoken_log.append(str(phrase))

        desk.set_spoken_mode("always")
        with patch.object(desk, "speak_reply", side_effect=_capture_speak):
            # --- Scenario 1: Yandex Music (Paused, \u200b in title) + Chrome (Playing, current!) -> "включи музыку" ---
            ym = _PlayerBackend(
                "ru.yandex.desktop.music",
                title="Группа\u200b крови\u200e\n",
                artist="Кино\u00ad",
                state="Paused",
                update_meta_on_play=("Группа крови", "Кино"),
            )
            chrome = _PlayerBackend("Chrome", title="YouTube Ролик", artist="Автор", state="Playing")
            mgr1 = _FreshWinRTManager(tracker, [ym, chrome], current=chrome)
            tracker.thread_ids_seen.clear()
            with patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr1):
                _enter(app, shell.expanded.cmd_input, "включи музыку")
                stages = _poll_bg(app, desk)
            assert len(stages) >= 2, f"Expected Lookup + BackgroundAction, got {stages}"
            assert len(tracker.thread_ids_seen) >= 2, "Expected distinct Lookup & BackgroundAction threads"
            assert ym.state == "Playing" and ym.calls == [("play", None)], f"YM not played: {ym.calls}"
            assert chrome.calls == [] and chrome.read_count == 0, f"Chrome touched: calls={chrome.calls}, reads={chrome.read_count}"
            assert shell.state.journal[0].status == "Выполнено"
            assert shell.state.journal[0].detail == "Воспроизведение началось."
            assert shell.state.journal[0].subtitle == "Яндекс Музыка · Кино — Группа крови"
            sub_lbl = shell.expanded.feed_cards[0].findChild(QLabel, "FeedMediaSubtitle")
            assert sub_lbl is not None and sub_lbl.text() == "Яндекс Музыка · Кино — Группа крови"
            assert spoken_log[-1] == "Воспроизведение началось." and "Группа крови" not in spoken_log[-1]

            # --- Scenario 2: Yandex Music (Playing) + YandexBrowser (browser.exe, Playing) ---
            ym2 = _PlayerBackend("ru.yandex.desktop.music", title="Звезда по имени Солнце", artist="Кино", state="Playing")
            yb = _PlayerBackend(
                r"C:\Users\Owner\AppData\Local\Yandex\YandexBrowser\Application\browser.exe",
                title="Обзор архитектуры",
                artist="",
                state="Playing",
            )
            mgr2 = _FreshWinRTManager(tracker, [ym2, yb], current=yb)
            with patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr2):
                # 2a) "поставь музыку на паузу" -> pauses ONLY Yandex Music
                _enter(app, shell.expanded.cmd_input, "поставь музыку на паузу")
                _poll_bg(app, desk)
                assert ym2.state == "Paused" and ym2.calls == [("pause", None)]
                assert yb.state == "Playing" and yb.calls == []
                assert shell.state.journal[0].detail == "Воспроизведение приостановлено."

                # 2b) "поставь видео на паузу" -> pauses ONLY YandexBrowser!
                _enter(app, shell.expanded.cmd_input, "поставь видео на паузу")
                _poll_bg(app, desk)
                assert yb.state == "Paused" and yb.calls == [("pause", None)]
                assert ym2.calls == [("pause", None)]  # untouched!
                assert shell.state.journal[0].detail == "Видео поставлено на паузу."
                assert shell.state.journal[0].subtitle == "Браузер · Обзор архитектуры"
                assert spoken_log[-1] == "Видео поставлено на паузу." and "Обзор архитектуры" not in spoken_log[-1]

            # --- Scenario 3: Only Chrome open, Yandex Music closed -> "включи музыку" -> DENIED ---
            chrome_only = _PlayerBackend("Chrome", title="Видео в хроме", state="Paused")
            mgr3 = _FreshWinRTManager(tracker, [chrome_only], current=chrome_only)
            with patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr3):
                _enter(app, shell.expanded.cmd_input, "включи музыку")
                _poll_bg(app, desk)
            assert chrome_only.calls == [] and chrome_only.read_count == 0
            assert shell.state.journal[0].status == "Отклонено"
            assert shell.state.journal[0].detail == REFUSALS["yandex_music_unavailable"]

            # --- Scenario 4: Only Yandex Music open, browsers closed -> "включи видео" -> DENIED ---
            ym_only = _PlayerBackend("ru.yandex.desktop.music", title="Пачка сигарет", state="Paused")
            mgr4 = _FreshWinRTManager(tracker, [ym_only], current=ym_only)
            with patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr4):
                _enter(app, shell.expanded.cmd_input, "включи видео")
                _poll_bg(app, desk)
            assert ym_only.calls == [] and ym_only.read_count == 0
            assert shell.state.journal[0].status == "Отклонено"
            assert shell.state.journal[0].detail == REFUSALS["browser_media_unavailable"]

            # --- Scenario 5a: All 5 operations (PLAY, PAUSE, NEXT, PREV, RESTART R17) on BOTH contours ---
            ym5 = _PlayerBackend(
                "ru.yandex.desktop.music",
                title="Старт трек",
                artist="Исполнитель 1",
                state="Paused",
                position=42,
                stale_restart_timestamp=True,
                restart_target_sec=1,
            )
            br5 = _PlayerBackend(
                "Chrome",
                title="Старт ролик",
                artist="Канал 1",
                state="Paused",
                position=65,
                stale_restart_timestamp=True,
                restart_target_sec=2,
            )
            # Include an uninitialized empty browser tab to verify smart filtering skips it!
            empty_tab = _PlayerBackend("Chrome", title="", artist="", state="Closed")
            mgr5 = _FreshWinRTManager(tracker, [empty_tab, ym5, br5], current=br5)
            with patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr5):
                music_ops = [
                    ("включи яндекс музыку", "Воспроизведение началось."),
                    ("переключи трек", "Трек сменился."),
                    ("верни предыдущий трек", "Трек сменился."),
                    ("трек заново", "Позиция возвращена к началу трека."),
                    ("выключи яндекс музыку", "Воспроизведение приостановлено."),
                ]
                for cmd, expected_msg in music_ops:
                    _enter(app, shell.expanded.cmd_input, cmd)
                    _poll_bg(app, desk)
                    assert shell.state.journal[0].status == "Выполнено", f"Music op failed: {cmd} -> {shell.state.journal[0]}"
                    assert shell.state.journal[0].detail == expected_msg
                    if cmd == "переключи трек":
                        assert "Следующий 2" in shell.state.journal[0].subtitle
                assert [c[0] for c in ym5.calls] == ["play", "next", "previous", "seek", "pause"]
                assert br5.calls == [], "Browser was touched by Music ops!"

                browser_ops = [
                    ("включи видео", "Видео запущено."),
                    ("следующее видео", "Переключила на следующее видео."),
                    ("предыдущее видео", "Вернула предыдущее видео."),
                    ("видео сначала", "Видео перемотано в начало."),
                    ("останови видео", "Видео поставлено на паузу."),
                ]
                for cmd, expected_msg in browser_ops:
                    _enter(app, shell.expanded.cmd_input, cmd)
                    _poll_bg(app, desk)
                    assert shell.state.journal[0].status == "Выполнено", f"Browser op failed: {cmd} -> {shell.state.journal[0]}"
                    assert shell.state.journal[0].detail == expected_msg
                    assert shell.state.journal[0].subtitle.startswith("Браузер · ")
                    if cmd == "следующее видео":
                        assert "Следующий 2" in shell.state.journal[0].subtitle
                assert [c[0] for c in br5.calls] == ["play", "next", "previous", "seek", "pause"]
                assert len(ym5.calls) == 5, "Yandex Music was touched by Browser ops!"

            # --- Scenario 5b: SettingsPage music_target -> "non_browser" persists across restart & controls Spotify ---
            shell.open_expanded("settings")
            _pump(app)
            sp = shell.settings_page
            mt_cb = sp._controls["music_target"]
            assert mt_cb.currentData() == "yandex_music"
            mt_cb.setCurrentIndex(mt_cb.findData("non_browser"))
            _click(app, sp.btn_save)
            assert sp.settings_feedback.text().startswith("Сохранено.")
            assert desk.options["music_target"] == "non_browser"
            cfg_disk = json.loads((host.profile.path / "settings.json").read_bytes())
            assert cfg_disk["music_target"] == "non_browser"
            assert cfg_disk["user_prefs"]["music_target"] == "non_browser"

        desk.exit()
        _pump(app)

    # Full Desktop restart: music_target == "non_browser" persists and controls Spotify (ignoring Chrome)!
    host2, desk2 = _make_desktop(app, assets, pname, now, create=False, ergonomic_load=False)
    with (
        closing(host2),
        patch.object(skynet_bg, "apartment", tracker.apartment),
    ):
        shell2 = _open_modern(app, desk2)
        assert desk2.options["music_target"] == "non_browser"
        assert shell2.settings_page._controls["music_target"].currentData() == "non_browser"

        spotify = _PlayerBackend("Spotify.exe", title="Bohemian Rhapsody", artist="Queen", state="Paused")
        chrome_bg = _PlayerBackend("Chrome", title="YouTube", state="Playing")
        mgr_sp = _FreshWinRTManager(tracker, [spotify, chrome_bg], current=chrome_bg)
        with patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr_sp):
            _enter(app, shell2.expanded.cmd_input, "включи музыку")
            _poll_bg(app, desk2)
        assert spotify.state == "Playing" and spotify.calls == [("play", None)]
        assert chrome_bg.calls == []
        assert shell2.state.journal[0].subtitle == "Плеер · Queen — Bohemian Rhapsody"

        desk2.exit()
        _pump(app)

    return {
        "pass": True,
        "cross_thread_apartments_verified": True,
        "yandex_music_vs_chrome": True,
        "yandex_music_vs_yandex_browser": True,
        "unavailable_refusals": True,
        "all_5_ops_both_contours_r17": True,
        "music_target_persisted_restart": True,
    }


def check_scenario_6_unknown_isolation(app: QApplication, assets: Assets, stand: Path) -> dict:
    now = [START_CLOCK]
    tracker = _ApartmentTracker()
    audio_mock = _FakeAudioState(level=0.50, muted=False)

    # --- 6A. Ergonomic mode: MUSIC_NEXT UNKNOWN is logged in external & visible in DiagnosticsPage,
    #         does NOT block subsequent "громче" or "пауза", while CLOSE_APP UNKNOWN STILL blocks! ---
    pname_ergo = "d092-unk-ergo-" + token()[:8]
    host, desk = _make_desktop(app, assets, pname_ergo, now, create=True)
    with (
        closing(host),
        patch.object(skynet_bg, "apartment", tracker.apartment),
        patch.object(skynet_win32, "volume", side_effect=audio_mock.volume),
        patch.object(skynet_win32, "set_audio", side_effect=audio_mock.set_audio),
        patch.object(skynet_win32, "audio_matches", side_effect=audio_mock.audio_matches),
        patch.object(skynet_output, "snapshot", side_effect=audio_mock.snapshot),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=audio_mock.snapshot),
    ):
        shell = _open_modern(app, desk)
        # Force fast timeout on wait_until so test finishes quickly without sleeping 5s
        orig_wait = skynet_win32.wait_until

        def fast_wait(pred, seconds=3):
            return orig_wait(pred, min(seconds, 0.15))

        ym = _PlayerBackend("ru.yandex.desktop.music", title="Зависший трек", state="Playing", no_effect_on_next=True)
        mgr = _FreshWinRTManager(tracker, [ym], current=ym)
        with (
            patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr),
            patch.object(skynet_win32, "wait_until", side_effect=fast_wait),
        ):
            _enter(app, shell.expanded.cmd_input, "следующий трек")
            _poll_bg(app, desk)

        assert shell.state.journal[0].status == "Результат не подтверждён"
        uncertain_rows = desk.port.uncertain()
        assert len(uncertain_rows) == 1 and uncertain_rows[0][1] == "MUSIC_NEXT", f"Expected MUSIC_NEXT UNKNOWN: {uncertain_rows}"

        # Visible in DiagnosticsPage for manual review
        shell.open_expanded("diagnostics")
        _pump(app)
        dp = shell.diagnostics_page
        assert "Непроверенных операций Windows: 1" in dp.health_view.toPlainText()

        # Does NOT block subsequent "громче" or "пауза"!
        shell.open_expanded("commands")
        _pump(app)
        _enter(app, shell.expanded.cmd_input, "громче")
        assert shell.state.journal[0].status == "Выполнено" and abs(audio_mock.level - 0.60) < 0.005

        with patch.object(winrt_control, "GlobalSystemMediaTransportControlsSessionManager", mgr):
            _enter(app, shell.expanded.cmd_input, "пауза")
            _poll_bg(app, desk)
        assert ym.state == "Paused" and shell.state.journal[0].status == "Выполнено"

        # Meanwhile, a non-MUSIC UNKNOWN (e.g. CLOSE_APP) MUST STILL block in ergonomic mode!
        with host.profile.db:
            host.profile.db.execute(
                "INSERT INTO external VALUES (?,?,?,?,?)",
                ("close-unk-092", "CLOSE_APP", "bind-close", "UNKNOWN", now[0]),
            )
        r_blocked = desk.client.invoke("text", "громче")
        assert r_blocked["status"] == "DENIED" and r_blocked["code"] == "disabled_or_unresolved", (
            f"Non-music UNKNOWN must still block in ergonomic mode: {r_blocked}"
        )

        # DiagnosticsPage can review both UNKNOWN entries cleanly
        shell.open_expanded("diagnostics")
        _pump(app)
        assert len(desk.port.uncertain()) == 2
        _click(app, dp.btn_review)
        assert dp.review_card.isVisible()
        dp.review_confirm_chk.setChecked(True)
        _click(app, dp.btn_close_dispute)
        # Second review opens automatically
        assert dp.review_card.isVisible()
        dp.review_confirm_chk.setChecked(True)
        _click(app, dp.btn_close_dispute)
        assert desk.port.uncertain() == []

        desk.exit()
        _pump(app)

    # --- 6B. strict_lab mode: MUSIC_NEXT UNKNOWN MUST STILL block with disabled_or_unresolved! ---
    pname_strict = "d092-unk-strict-" + token()[:8]
    port_s = Windows(assets, Understanding(), dict(DEFAULTS))
    host_s = Host(pname_strict, True, platform=port_s, clock=lambda: now[0], policy="strict_lab")
    with closing(host_s):
        c_s = Console(host_s)
        with host_s.profile.db:
            host_s.profile.db.execute(
                "INSERT INTO external VALUES (?,?,?,?,?)",
                ("music-unk-strict", "MUSIC_NEXT", "bind-m", "UNKNOWN", now[0]),
            )
        r_strict = c_s.invoke("text", "громче")
        assert r_strict["status"] == "DENIED" and r_strict["code"] == "disabled_or_unresolved", (
            f"strict_lab must keep blocking on MUSIC_NEXT UNKNOWN: {r_strict}"
        )

    return {
        "pass": True,
        "ergonomic_music_unknown_non_blocking": True,
        "ergonomic_music_unknown_visible_and_reviewable_in_diagnostics": True,
        "ergonomic_close_app_unknown_still_blocks": True,
        "strict_lab_music_unknown_still_blocks": True,
    }


def _make_wav_bytes() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x01\x00\xff\x7f" * 80)
    return buf.getvalue()


def check_group4_edge_svetlana_and_preemption(app: QApplication, assets: Assets, stand: Path) -> dict:
    # --- 4.0 Soft prosody volume curve ---
    assert _edge_volume(0) == "-100%"
    assert _edge_volume(1) == "-50%"
    assert _edge_volume(25) == "-36%"
    assert _edge_volume(85) == "+0%"
    assert _edge_volume(100) == "+20%"
    assert DEFAULTS["gain"] == 25, "DEFAULTS['gain'] must remain 25 for stand/audit compatibility"

    now = [START_CLOCK]
    audio_mock = _FakeAudioState(level=0.50, muted=False)

    def _forbidden_modal(*_a, **_kw):
        raise AssertionError("Unexpected modal dialog during Modern Edge TTS checks")

    # --- 4A + 4B + 4D: Modern UI Edge TTS with network=False, DLP, soft preemption, and user_prefs restart ---
    pname = "d092-edge-" + token()[:8]
    host, desk = _make_desktop(app, assets, pname, now, create=True)
    cfg_path = host.profile.path / "settings.json"
    edge_calls: list[dict] = []
    render_calls: list[str] = []
    com_events: list[str] = []

    class _FakeCommunicate:
        def __init__(self, text, **kwargs) -> None:
            edge_calls.append({"text": text, **kwargs})

        async def save(self, out_path: str) -> None:
            Path(out_path).write_bytes(b"ID3-svetlana-mp3-payload")

    def _fake_mci(cmd_str, buf, _buf_len, _cb):
        if cmd_str.startswith("status ") and buf is not None:
            buf.value = "stopped"
        return 0

    class _FakeOle32:
        def CoInitializeEx(self, _reserved, coinit):
            com_events.append(f"init:{coinit}")
            return 0

        def CoUninitialize(self):
            com_events.append("uninit")
            return 0

    fake_edge_mod = SimpleNamespace(Communicate=_FakeCommunicate)
    fake_windll = SimpleNamespace(winmm=SimpleNamespace(mciSendStringW=_fake_mci), ole32=_FakeOle32())

    with (
        closing(host),
        patch.dict(sys.modules, {"edge_tts": fake_edge_mod}),
        patch.object(desk.speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (render_calls.append(v), _make_wav_bytes())[1]),
        patch.object(skynet_win32, "volume", side_effect=audio_mock.volume),
        patch.object(skynet_win32, "set_audio", side_effect=audio_mock.set_audio),
        patch.object(skynet_win32, "audio_matches", side_effect=audio_mock.audio_matches),
        patch.object(skynet_output, "snapshot", side_effect=audio_mock.snapshot),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=audio_mock.snapshot),
        patch.object(skynet_services, "local_addresses", return_value=("192.168.55.77",)),
        patch.object(QMessageBox, "exec", side_effect=_forbidden_modal),
        patch.object(QDialog, "exec", side_effect=_forbidden_modal),
        patch.object(QInputDialog, "getText", side_effect=_forbidden_modal),
    ):
        shell = _open_modern(app, desk)
        shell.open_expanded("settings")
        _pump(app)
        sp = shell.settings_page
        voice_cb = sp._controls["voice"]
        edge_idx = voice_cb.findData("edge")
        assert edge_idx >= 0
        assert voice_cb.itemText(edge_idx) == "Светлана · Edge (онлайн)", (
            f"Unexpected SettingsPage Edge label: {voice_cb.itemText(edge_idx)!r}"
        )

        # Configure voice="edge", gain=88, speed=108, spoken_mode="always", and network=False!
        voice_cb.setCurrentIndex(edge_idx)
        sp._controls["gain"].setValue(88)
        sp._controls["speed"].setValue(108)
        sp._controls["spoken_mode"].setCurrentIndex(sp._controls["spoken_mode"].findData("always"))
        sp._controls["network"].setChecked(False)
        _click(app, sp.btn_save)
        assert sp.settings_feedback.text().startswith("Сохранено.")
        assert desk.options["voice"] == "edge" and desk.options["network"] is False
        assert desk.options["gain"] == 88 and desk.options["speed"] == 108

        disk_cfg = json.loads(cfg_path.read_bytes())
        up = disk_cfg.get("user_prefs", {})
        assert up.get("voice") == "edge" and up.get("gain") == 88 and up.get("speed") == 108
        assert up.get("network") is False

        # 4A-1, 4A-2, 4A-3: Run preview, greet, and SHOW_IP with mocked winmm + ole32 (COM STA)!
        with patch("ctypes.windll", fake_windll, create=True):
            # 4A-1: Preview voice button works with network=False and calls Svetlana directly!
            edge_calls.clear()
            render_calls.clear()
            com_events.clear()
            _click(app, sp.btn_preview_voice)
            _wait_until(app, lambda: desk.worker is None, label="edge preview idle")
            assert len(edge_calls) == 1, f"Expected 1 Edge call on preview with network=False, got {edge_calls}"
            assert edge_calls[0]["voice"] == "ru-RU-SvetlanaNeural"
            assert edge_calls[0]["rate"] == "+8%" and edge_calls[0]["volume"] == _edge_volume(88)
            assert render_calls == [], f"Unexpected offline fallback during Edge preview: {render_calls}"
            assert com_events == ["init:2", "uninit"], f"Expected balanced COM STA around MCI: {com_events}"

            # 4A-2: Command "привет" in Modern UI speaks via Svetlana even with network=False!
            shell.open_expanded("commands")
            _pump(app)
            edge_calls.clear()
            _enter(app, shell.expanded.cmd_input, "привет")
            _wait_until(app, lambda: desk.worker is None, label="edge greet idle")
            assert len(edge_calls) == 1 and edge_calls[0]["voice"] == "ru-RU-SvetlanaNeural"
            assert render_calls == []

            # 4A-3: DLP IP filter still protects SHOW_IP when network=False & voice="edge"!
            edge_calls.clear()
            _enter(app, shell.expanded.cmd_input, "мой локальный ip")
            _wait_until(app, lambda: desk.worker is None, label="edge dlp ip idle")
            assert len(edge_calls) == 1
            assert "192.168.55.77" not in edge_calls[0]["text"]
            assert edge_calls[0]["text"] == "IP-адрес показан на экране."
            assert render_calls == []

        # 4B-1: Second command while first speak is still playing preempts first and guarantees second is spoken!
        first_started = threading.Event()
        first_cancelled = threading.Event()
        spoken_sequence: list[str] = []

        def _preemptable_online(text, opts, cancel):
            assert opts.get("online_once") is True and opts.get("edge_direct") is True
            spoken_sequence.append(text)
            if len(spoken_sequence) == 1:
                first_started.set()
                while not cancel.is_set():
                    cancel.wait(0.01)
                first_cancelled.set()
                return False
            return True

        with patch.object(desk.speech, "online", side_effect=_preemptable_online):
            _enter(app, shell.expanded.cmd_input, "привет")
            _wait_until(app, first_started.is_set, label="first speak started")
            assert desk.worker is not None and desk.stop_event is not None and desk.stop_event.kind == "speak"
            # Send second command while first speak worker is active!
            _enter(app, shell.expanded.cmd_input, "громче")
            _wait_until(app, first_cancelled.is_set, label="first speak cancelled by preemption")
            _wait_until(app, lambda: desk.worker is None and len(spoken_sequence) == 2, label="second reply spoken")
            assert len(spoken_sequence) == 2, f"Expected both replies queued/preempted, got {spoken_sequence}"
            assert spoken_sequence[1] == "Сделала громче.", f"Unexpected 2nd reply: {spoken_sequence}"
            assert render_calls == []

        # 4B-2: speak_reply during kind=="prepare" must NOT cancel Vosk load, and drains reply after prepare completes!
        prep_started = threading.Event()
        prep_release = threading.Event()
        prep_spoken: list[str] = []

        def _fake_prepare(cancel):
            prep_started.set()
            assert prep_release.wait(5.0)
            return not cancel.is_set()

        with (
            patch.object(desk.speech, "online", side_effect=lambda txt, opts, cancel: (prep_spoken.append(txt), True)[1]),
            patch.object(desk, "listen", lambda: None),
        ):
            desk.audio("prepare", _fake_prepare)
            _wait_until(app, prep_started.is_set, label="prepare started")
            assert desk.stop_event is not None and desk.stop_event.kind == "prepare"
            _enter(app, shell.expanded.cmd_input, "привет")
            assert not desk.stop_event.is_set(), "prepare MUST NOT be cancelled by speak_reply!"
            assert desk.deferred_reply is not None
            prep_release.set()
            _wait_until(app, lambda: desk.worker is None and len(prep_spoken) == 1, label="deferred reply after prepare")
            assert len(prep_spoken) == 1

        desk.exit()
        _pump(app)

    # 4D-1: Restart verifies voice="edge", gain=88, speed=108 persist via user_prefs!
    host2, desk2 = _make_desktop(app, assets, pname, now, create=False, ergonomic_load=True)
    with closing(host2):
        assert desk2.options["voice"] == "edge"
        assert desk2.options["gain"] == 88
        assert desk2.options["speed"] == 108
        assert desk2.options["network"] is False
        # Classic stand settings(ergonomic=False) still preserves strict_lab contract!
        classic_opts = settings(cfg_path, ergonomic=False)
        assert classic_opts["network"] is False
        # In strict_lab mode (not modern_active), preview_voice with network=False MUST still refuse!
        desk2.modern_active = False
        desk2.host.set_policy("strict_lab")
        edge_idx_classic = desk2.widgets["voice"].findData("edge")
        desk2.widgets["voice"].setCurrentIndex(edge_idx_classic)
        desk2.widgets["network"].setChecked(False)
        desk2.preview_voice()
        assert desk2.worker is None and "разрешите сеть" in desk2.saved.text()
        desk2.exit()
        _pump(app)

    # --- 4C: Network retry (fail #1 + ok #2), MCI failure -> MediaPlayer fallback (and cancel kill), full offline -> ruslan ---
    speech = Speech(assets)
    edge_opts = dict(DEFAULTS, voice="edge", gain=85, speed=100, network=False, online_once=True, edge_direct=True)

    # 4C-1: 1st network failure -> immediate retry #2 succeeds -> Svetlana plays, 0 calls to ruslan!
    attempts_1 = [0]
    ruslan_calls_1: list[str] = []

    class _RetryCommunicate:
        def __init__(self, text, **kwargs) -> None:
            self.text = text
            self.kwargs = kwargs

        async def save(self, out_path: str) -> None:
            attempts_1[0] += 1
            if attempts_1[0] == 1:
                raise RuntimeError("transient_ws_disconnect")
            Path(out_path).write_bytes(b"ID3-retry-success-mp3")

    with (
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_RetryCommunicate)}),
        patch("ctypes.windll", fake_windll, create=True),
        patch.object(speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_calls_1.append(v), _make_wav_bytes())[1]),
    ):
        ok_retry = speech.play("Проверка повтора", edge_opts, AudioRun("speak"))
        assert ok_retry is True
        assert attempts_1[0] == 2, f"Expected exactly 2 Edge attempts (1 retry), got {attempts_1[0]}"
        assert ruslan_calls_1 == [], f"Should NOT fall back to ruslan when retry succeeds: {ruslan_calls_1}"

    # 4C-2: MCI open != 0 AND MCI play != 0 -> fallback to supervised PowerShell MediaPlayer (NO ruslan fallback!)
    for fail_stage in ("open", "play"):
        mci_log: list[str] = []
        popen_log: list[dict] = []
        ruslan_calls_2: list[str] = []
        cancel_mp = AudioRun("speak")

        def _failing_mci(cmd_str, _buf, _buf_len, _cb, _stage=fail_stage):
            mci_log.append(cmd_str)
            if _stage == "open" and cmd_str.startswith("open "):
                return 266
            if _stage == "play" and cmd_str.startswith("play "):
                return 277
            return 0

        class _FakeMediaPlayerProc:
            def __init__(self, args, **kwargs) -> None:
                self.args = list(args)
                self.returncode = None
                self.killed = False
                self._buf = io.BytesIO()
                self._polls = 0
                self.stdin = self._make_stdin()
                self.playing_active_at_launch = bool(cancel_mp.activity.playing)
                popen_log.append({"args": self.args, "proc": self})

            def _make_stdin(self):
                proc = self

                class _Stdin:
                    def write(self, data: bytes) -> int:
                        proc._buf.write(data)
                        return len(data)

                    def close(self) -> None:
                        proc.stdin_payload = proc._buf.getvalue()
                        parsed = json.loads(proc.stdin_payload.decode("utf-8"))
                        mp3_path = Path(parsed["path"])
                        proc.mp3_exists_on_disk = mp3_path.is_file() and mp3_path.stat().st_size > 0

                return _Stdin()

            def poll(self):
                self._polls += 1
                if self._polls >= 2 and self.returncode is None:
                    self.returncode = 0
                return self.returncode

            def kill(self) -> None:
                self.killed = True
                self.returncode = -9

            def wait(self, timeout=None):
                if self.returncode is None:
                    self.returncode = 0
                return self.returncode

        fake_windll_fail = SimpleNamespace(winmm=SimpleNamespace(mciSendStringW=_failing_mci), ole32=_FakeOle32())
        with (
            patch.dict(sys.modules, {"edge_tts": fake_edge_mod}),
            patch("ctypes.windll", fake_windll_fail, create=True),
            patch.object(skynet_sound.subprocess, "Popen", side_effect=_FakeMediaPlayerProc),
            patch.object(speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_calls_2.append(v), _make_wav_bytes())[1]),
        ):
            ok_mp = speech.play("Светлана через MediaPlayer", edge_opts, cancel_mp)
            assert ok_mp is True, f"MediaPlayer fallback failed for MCI {fail_stage} error"
            assert ruslan_calls_2 == [], f"Must NOT fall back to ruslan when MediaPlayer plays MP3: {ruslan_calls_2}"
            assert len(popen_log) == 1
            proc = popen_log[0]["proc"]
            args = popen_log[0]["args"]
            assert "-STA" in args and "-EncodedCommand" in args
            decoded_ps = base64.b64decode(args[args.index("-EncodedCommand") + 1]).decode("utf-16le")
            assert "presentationCore" in decoded_ps
            assert "System.Windows.Media.MediaPlayer" in decoded_ps
            assert "$player.Volume = 1.0" in decoded_ps
            assert proc.mp3_exists_on_disk is True
            assert proc.playing_active_at_launch is True
            assert cancel_mp.activity.playing is False
            if fail_stage == "play":
                assert any(c.startswith("close ") for c in mci_log), "MCI alias must be closed before MediaPlayer fallback"

    # 4C-2b: Cancelling during MediaPlayer playback kills the child immediately without ruslan fallback!
    cancel_kill = AudioRun("speak")
    kill_proc_ref: list = []
    mp_launched = threading.Event()

    class _HangingMediaPlayerProc:
        def __init__(self, args, **kwargs) -> None:
            self.returncode = None
            self.killed = False
            self.stdin = SimpleNamespace(write=lambda _b: len(_b), close=lambda: None)
            kill_proc_ref.append(self)
            mp_launched.set()

        def poll(self):
            return self.returncode

        def kill(self) -> None:
            self.killed = True
            self.returncode = -9

        def wait(self, timeout=None):
            return self.returncode

    def _mci_open_err(cmd_str, _b, _l, _c):
        return 266

    ruslan_calls_kill: list[str] = []
    with (
        patch.dict(sys.modules, {"edge_tts": fake_edge_mod}),
        patch("ctypes.windll", SimpleNamespace(winmm=SimpleNamespace(mciSendStringW=_mci_open_err)), create=True),
        patch.object(skynet_sound.subprocess, "Popen", side_effect=_HangingMediaPlayerProc),
        patch.object(speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_calls_kill.append(v), _make_wav_bytes())[1]),
    ):
        result_box = []

        def _run_kill():
            result_box.append(speech.play("Отмена MediaPlayer", edge_opts, cancel_kill))

        t = threading.Thread(target=_run_kill, daemon=True)
        t.start()
        assert mp_launched.wait(3.0)
        cancel_kill.set()
        t.join(timeout=3.0)
        assert not t.is_alive()
        assert result_box == [False]
        assert kill_proc_ref and kill_proc_ref[0].killed is True
        assert cancel_kill.activity.playing is False
        assert ruslan_calls_kill == []

    # 4C-3: Full offline (both Edge attempts fail) -> silent fallback to ruslan!
    offline_attempts = [0]
    ruslan_calls_off: list[str] = []

    class _OfflineCommunicate:
        def __init__(self, text, **kwargs) -> None:
            pass

        async def save(self, out_path: str) -> None:
            offline_attempts[0] += 1
            raise RuntimeError("network_unreachable")

    class _FakeOutStream:
        def __init__(self, **kwargs) -> None:
            pass

        def start(self) -> None:
            pass

        def write(self, chunk) -> None:
            pass

        def stop(self, ignore_errors=False) -> None:
            pass

        def abort(self, ignore_errors=False) -> None:
            pass

        def close(self, ignore_errors=False) -> None:
            pass

    with (
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_OfflineCommunicate), "sounddevice": SimpleNamespace(RawOutputStream=_FakeOutStream)}),
        patch.object(speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_calls_off.append(v), _make_wav_bytes())[1]),
    ):
        ok_off = speech.play("Полный офлайн", edge_opts, AudioRun("speak"))
        assert ok_off is True
        assert offline_attempts[0] == 2, f"Expected 2 attempts before offline fallback, got {offline_attempts[0]}"
        assert ruslan_calls_off == ["ruslan"], f"Expected silent fallback to ruslan, got {ruslan_calls_off}"

    # --- 4D-2: run_installed_worker fresh profile gets gain=85; explicitly saved gain=42 persists ---
    with tempfile.TemporaryDirectory(prefix="d092-inst-", dir=stand) as td_inst:
        fake_local = Path(td_inst)
        outer_prof = fake_local / "SkynetVS-Profiles" / "lab" / "Default"
        outer_prof.mkdir(parents=True, exist_ok=True)
        (fake_local / "SkynetVS-Models" / "lab").mkdir(parents=True, exist_ok=True)
        seen_gains: list[int] = []
        save_custom_gain = [False]
        old_lab = skynet_profile.LAB
        old_models = getattr(skynet_profile, "INSTALLED_MODELS_ROOT", None)

        def _spy_open_modern(self):
            seen_gains.append(int(self.options.get("gain", -1)))
            if save_custom_gain[0]:
                self.modern_active = True
                self.save_user_prefs({"gain": 42, "voice": "edge", "speed": 112})
                self.modern_active = False
            return True

        try:
            with (
                patch.dict(os.environ, {"LOCALAPPDATA": str(fake_local)}),
                patch("PySide6.QtWidgets.QApplication", return_value=app),
                patch.object(app, "exec", return_value=0),
                patch.object(Desktop, "open_modern_ui", _spy_open_modern),
            ):
                w_args = argparse.Namespace(assets=assets.root, no_classifier=True, ui=None)
                save_custom_gain[0] = True
                skynet_main.run_installed_worker(w_args, outer_prof, assets.root.parent, link=None)
                assert seen_gains == [85], f"Fresh installed profile must default gain to 85, got {seen_gains}"
                b_cfg = outer_prof / "desktop-b" / "foundation-desk-default" / "settings.json"
                assert has_explicit_gain(b_cfg) is True

                save_custom_gain[0] = False
                skynet_main.run_installed_worker(w_args, outer_prof, assets.root.parent, link=None)
                assert seen_gains == [85, 42], f"Explicit gain=42 must persist across restart, got {seen_gains}"
        finally:
            skynet_profile.LAB = old_lab
            if hasattr(skynet_profile, "INSTALLED_MODELS_ROOT"):
                skynet_profile.INSTALLED_MODELS_ROOT = old_models

    return {
        "pass": True,
        "edge_without_network_say_and_preview": True,
        "edge_dlp_ip_redacted": True,
        "soft_reply_preemption_speak_and_prepare": True,
        "edge_network_retry_succeeded": True,
        "mediaplayer_fallback_open_play_and_cancel_kill": True,
        "offline_silent_ruslan_fallback": True,
        "voice_gain_speed_user_prefs_and_installed_gain_85": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.2 WinRT SMTC, media separation & Edge TTS checks")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB, "stand")
    assets = Assets(stand / "assets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])

    report: dict[str, object] = {}
    with _isolated_stand(stand):
        report["group1_classifiers_phrases_089"] = check_classifiers_and_language()
        report["group2_smtc_separation_5ops_prefs"] = check_scenarios_1_to_5_and_prefs(app, assets, stand)
        report["group3_unknown_isolation"] = check_scenario_6_unknown_isolation(app, assets, stand)
        report["group4_edge_svetlana_and_preemption"] = check_group4_edge_svetlana_and_preemption(app, assets, stand)

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
