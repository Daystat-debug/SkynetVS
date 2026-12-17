"""Desktop 0.9.2 comprehensive verification suite: WinRT SMTC root fix, Music vs Video/Browser separation,
music_target preference, natural media phrases, CommandFeed media subtitle, and non-blocking MUSIC_* UNKNOWN.

Runs strictly on synthetic WinRT doubles inside isolated temporary profiles in D:/SkynetVS-Lab.
Zero access to real Windows media sessions, real audio devices, real windows, or owner profiles.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

import winrt.windows.media.control as winrt_control
from skynet import background as skynet_bg
from skynet import output as skynet_output
from skynet import profile as skynet_profile
from skynet import win32 as skynet_win32
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.2 WinRT SMTC & media separation checks")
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

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
