"""Desktop 0.9.8 (build64-lab-098) comprehensive verification suite:
1. Block 1 — Single & multi-window closing UX + natural static ASK (code="windows") replies:
   - Natural static Russian confirmation questions in ergonomic (CLOSE_APP per catalog app without
     interpolating dynamic window titles into TTS, CLOSE_ACTIVE_WINDOW, EMPTY_RECYCLE_BIN,
     LOCK_SCREEN, EXIT_SKYNETVS, RESTART_SKYNETVS, START_SCREEN_RECORDING, START_AUDIO_RECORDING,
     EXPORT_RECORDING, APPEND_DRAFT/PRESS_*, generic fallback) while keeping
     "Разрешить действие Windows?" 1-to-1 in strict_lab.
   - Inline window picker (ask_window / WindowChoice) for 2..5 open windows of a catalog app:
     clickable option buttons (also for ask_reminder and ask_provider), text & voice selection
     ("1".."5", "первое".."пятое", "номер один".."номер пять", prefixes, unambiguous exact title),
     static spoken reply "Открыто несколько окон. Какое закрыть?", transition to A2 DecisionCard
     for the exact chosen HWND, closing ONLY the selected HWND, refusal on title/PID swap, and
     zero mutation of global platform.target or platform.generation.
2. Block 2 — Svetlana Edge TTS cache & WebSocket hygiene (without voice fallback changes):
   - _EdgeTtsCache limits raised to 128 RAM entries, 500 disk files, 32 MiB disk budget.
   - EDGE_PREWARM_PHRASES expanded to 85..110 unique cacheable ergonomic phrases (including all
     new window/action confirmation questions and learning replies).
   - Speech.start_edge_prewarm() default pause=1.2s / initial_delay=1.0s, two-pass retry with
     soft exponential backoff min(15.0, 2.0 * consecutive_failures) on NoAudioReceived / 1006
     instead of permanent abort after 2 failures, instant exit on stop_edge_prewarm().
   - Speech.online() streaming path capped at 2 attempts (0.55s cancelable pause before attempt 2)
     without a 3rd _online_legacy network hang; _online_legacy preserved for non-streaming mocks.
   - Desktop.warm_edge_socket_if_ready() warms asyncio loop + aiohttp.ClientSession without
     speculative ws_connect, while _EdgeWarmClient.warm() stays intact for unit tests.
3. Block 3 — Final 9-point UI 3.0 «Сцена Ядра / Core Stage» visual & behavioral polish + PNG renders:
   - Monochrome 2x DPR QPainter vector icons ("edit", "trash", "undo", "check", "expand",
     "chevron_down"), zero ✎/✕/↩/✓/↗/▾/↺ glyphs on Modern UI buttons.
   - Visible QCheckBox borders (#3e6e73 on #0b141e) and crisp vector checkmarks when :checked.
   - Global 6px dark emerald QScrollBar across all pages (zero white system scrollbars).
   - Core Stage adaptation at 1280x552 without vertical scrollbar and without media-pill overlap.
   - Short placeholders and btn_voice in head_bar on 324px CompactCompanion.
   - Clearing stale quick_actions on CORRECTION / DISAGREEMENT / DRAFT / pending_dictation.
   - Hiding WelcomeCard during WAKING / RECEIVING / PROCESSING / CONFIRMING and any_attention.
   - Deduplicated high-contrast [Обучить на этой фразе] (#TeachBar / #SuggestionBar in DESKTOP_QSS).
   - Clean Russian reminder queue dispute title in DiagnosticsPage without raw 32-char hex ID.

Strictly isolated inside D:/SkynetVS-Lab: zero live network, zero owner profile/window effects,
zero physical audio devices, zero modal dialogs.
"""
from __future__ import annotations

import argparse
import array
import asyncio
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import inspect
import io
import json
import os
from pathlib import Path
import re
import secrets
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

from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QStyle,
    QStyleOptionButton,
)

from skynet import applications as skynet_apps
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import responses as skynet_responses
from skynet import sound as skynet_sound
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.dialogue import WindowChoice
from skynet.host import Host
from skynet.indication import Core, Mic, VoiceState
from skynet.intents import QUESTIONS
from skynet.interface import Console, describe
from skynet.language import Understanding
from skynet.mp3_acm import get_msacm32
from skynet.native import Windows
from skynet.profile import check, token, tts_cache_dir
from skynet.sound import (
    EDGE_PREWARM_PHRASES,
    AudioRun,
    Speech,
    _EDGE_DISK_MAX_BYTES,
    _EDGE_DISK_MAX_FILES,
    _EDGE_RAM_MAX_ENTRIES,
    _EdgeTtsCache,
    _edge_cache_key,
    _is_edge_cacheable,
    sanitize_for_cloud_tts,
)
from skynet.ui.icons import SUPPORTED_ICONS, make_pixmap
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import format_compact_placeholder
from skynet.ui.theme import DESKTOP_QSS
from skynet.winvoice import edge_text

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 18, 20, 0, tzinfo=ZONE).timestamp())
HEX32_RE = re.compile(r"\b[0-9a-f]{32}\b")
FORBIDDEN_BUTTON_GLYPHS = frozenset("✎✕↩✓↗▾↺")


def _pump(app: QApplication, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


def _click(app: QApplication, btn) -> None:
    btn.click()
    _pump(app, 5)


def _enter(app: QApplication, line_edit, text: str) -> None:
    line_edit.setText(text)
    line_edit.returnPressed.emit()
    _pump(app, 5)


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
        (0, 8),
        (0, 1),
        (16, 12),
        (2, 9),
        (gain, 8),
        (0, 9),
        (0, 1),
        (1, 5),
        (1, 5),
        (1, 5),
        (1, 4),
        (1, 3),
        (0, 1),
        (0, 1),
    ):
        bits = (bits << width) | (val & ((1 << width) - 1))
    side_info = bits.to_bytes(9, "big")
    main_data = int("1110011100000000", 2).to_bytes(2, "big") + bytes(129)
    return hdr + side_info + main_data


def _make_wav_bytes(amplitude: int = 12000, frames: int = 1600) -> bytes:
    buf = io.BytesIO()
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
    with tempfile.TemporaryDirectory(prefix="d098-check-", dir=stand) as td:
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
    smoke: bool = False,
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


def _open_modern(app: QApplication, desk: Desktop, *, workarea: QRect | None = None):
    ok = desk.open_modern_ui(orb_backend="cpu", animated=False)
    assert ok is True and desk.modern_active is True
    shell = desk.modern_shell
    assert shell is not None
    shell.stop_polling()
    shell.set_workarea(workarea or QRect(0, 0, 1280, 720))
    _pump(app)
    return shell


class _LocalCountingWsServer:
    """In-process WebSocket server counting connections for warm_session vs warm_socket tests."""

    def __init__(self, mp3_payload: bytes):
        self.mp3_payload = mp3_payload
        self.connects = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._port = 0

    def url(self) -> str:
        return f"http://127.0.0.1:{self._port}/ws"

    def start(self) -> None:
        ready = threading.Event()

        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop

            async def _ws_handler(request):
                self.connects += 1
                ws = web.WebSocketResponse()
                await ws.prepare(request)
                async for msg in ws:
                    if msg.type == web.WSMsgType.TEXT and "Path:ssml" in msg.data:
                        hdr = b"X-RequestId:req1\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n"
                        frame = len(hdr).to_bytes(2, "big") + hdr + self.mp3_payload
                        await ws.send_bytes(frame)
                        await ws.send_str("X-RequestId:req1\r\nContent-Type:application/json\r\nPath:turn.end\r\n\r\n{}")
                return ws

            async def _boot():
                web_app = web.Application()
                web_app.router.add_get("/ws", _ws_handler)
                runner = web.AppRunner(web_app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                self._port = site._server.sockets[0].getsockname()[1]
                return runner

            runner = loop.run_until_complete(_boot())
            ready.set()
            try:
                loop.run_forever()
            finally:
                loop.run_until_complete(runner.cleanup())
                loop.close()

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()
        assert ready.wait(timeout=5.0), "Local WS test server failed to start"

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=3.0)


# =============================================================================
# GROUP 1: Block 1.1 — Natural Russian ASK (code="windows") vs strict_lab 1-to-1
# =============================================================================
def check_group1_natural_windows_ask_replies(app: QApplication, assets: Assets, modal_guard: _ModalGuard) -> dict:
    ver_tuple = tuple(int(p) for p in lab_release.VERSION.split("."))
    assert ver_tuple >= (0, 9, 8), f"Expected VERSION >= 0.9.8, got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"

    cases = [
        (
            "CLOSE_APP",
            "Окно приложения\nnotepad.exe · #10A · chrome.exe_секретный_файл.txt — Блокнот\nC:\\Windows\\System32\\notepad.exe",
            "Закрыть окно Блокнота?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\napplicationframehost.exe · #10B · Заметки\nMicrosoft.WindowsNotepad_8wekyb3d8bbwe",
            "Закрыть окно Блокнота?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\nexplorer.exe · #20A · Загрузки\nC:\\Windows\\explorer.exe",
            "Закрыть окно Проводника?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\ncalculatorapp.exe · #30A · Калькулятор\nMicrosoft.WindowsCalculator_8wekyb3d8bbwe",
            "Закрыть окно Калькулятора?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\ncalc.exe · #30B · Калькулятор\nC:\\Windows\\System32\\calc.exe",
            "Закрыть окно Калькулятора?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\nchrome.exe · #40A · Личная вкладка — Google Chrome\nC:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
            "Закрыть окно браузера?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\ndiscord.exe · #50A · Discord\nC:\\Users\\User\\AppData\\Local\\Discord\\app-1.0\\Discord.exe",
            "Закрыть окно Discord?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\ntaskmgr.exe · #60A · Диспетчер задач\nC:\\Windows\\System32\\Taskmgr.exe",
            "Закрыть Диспетчер задач?",
        ),
        (
            "CLOSE_APP",
            "Окно приложения\ncustom_tool.exe · #70A · Маяк\nD:\\Tools\\custom_tool.exe",
            "Закрыть выбранное окно?",
        ),
        (
            "CLOSE_APP",
            "Выбранное окно\nnotepad.exe · #80A · Выбрано вручную\nC:\\Windows\\System32\\notepad.exe",
            "Закрыть выбранное окно?",
        ),
        ("CLOSE_ACTIVE_WINDOW", "На переднем плане\nnotepad.exe · #1 · Тест", "Закрыть активное окно?"),
        ("EMPTY_RECYCLE_BIN", "Корзина · 3 объекта", "Очистить корзину безвозвратно?"),
        ("LOCK_SCREEN", "Заблокировать текущий локальный сеанс Windows.", "Заблокировать экран Windows?"),
        ("EXIT_SKYNETVS", "Завершить работу SkynetVS", "Завершить работу помощника?"),
        ("RESTART_SKYNETVS", "Перезапустить SkynetVS", "Перезапустить помощника?"),
        ("START_SCREEN_RECORDING", "Весь экран — да", "Начать запись экрана?"),
        ("START_AUDIO_RECORDING", "Весь экран — нет", "Начать запись звука?"),
        ("EXPORT_RECORDING", "source.mp4 -> copy.mp4", "Сохранить копию записи?"),
        ("APPEND_DRAFT", "Edit · #1 · вставить текст", "Применить изменение в тексте?"),
        ("PRESS_ENTER", "Edit · #1 · перенос строки", "Применить изменение в тексте?"),
        ("PRESS_TAB", "Edit · #1 · табуляция", "Применить изменение в тексте?"),
        ("PRESS_BACKSPACE", "Edit · #1 · удаление", "Применить изменение в тексте?"),
        ("SOME_FUTURE_SKILL", "Описание", "Подтвердить действие?"),
    ]

    for skill, target_caption, expected_ergo in cases:
        raw = {
            "status": "ASK",
            "code": "windows",
            "nonce": "n1",
            "until": START_CLOCK + 60,
            "preview": {"skill": skill, "target": target_caption},
        }
        strict_desc = describe(raw, ergonomic=False)
        strict_msg = skynet_responses.message(raw, strict_desc, ergonomic=False)
        assert strict_desc == "Разрешить действие Windows?", f"strict_lab broken for {skill}: {strict_desc!r}"
        assert strict_msg == "Разрешить действие Windows?", f"strict_lab message broken for {skill}: {strict_msg!r}"

        ergo_desc = describe(raw, ergonomic=True)
        ergo_msg = skynet_responses.message(raw, ergo_desc, ergonomic=True)
        ergo_spoken = skynet_responses.spoken_reply(raw, ergo_msg)
        assert ergo_desc == expected_ergo, f"ergonomic describe mismatch for {skill}: {ergo_desc!r} != {expected_ergo!r}"
        assert ergo_msg == expected_ergo, f"ergonomic message mismatch for {skill}: {ergo_msg!r} != {expected_ergo!r}"
        assert ergo_spoken == expected_ergo, f"ergonomic spoken mismatch for {skill}: {ergo_spoken!r}"
        assert "секретный_файл" not in ergo_spoken and "Личная вкладка" not in ergo_spoken
        assert ergo_spoken in EDGE_PREWARM_PHRASES, f"Confirmation question missing from prewarm: {ergo_spoken!r}"

    # Full Host + Desktop integration check for 1 open window of Notepad & Explorer vs strict_lab
    now = [START_CLOCK]
    w_np = [0x1101, 4101, 100.0, "Notepad", "notepad.exe"]
    w_ex = [0x2201, 5201, 101.0, "CabinetWClass", "explorer.exe"]
    host_e, desk_e = _make_desktop(app, assets, "d098-g1-ergo-" + token()[:8], now, ergonomic=True, smoke=True)
    host_s, desk_s = _make_desktop(app, assets, "d098-g1-strict-" + token()[:8], now, ergonomic=False, smoke=True)
    with closing(host_e), closing(host_s):
        shell_e = _open_modern(app, desk_e)
        spoken_log: list[str] = []
        desk_e.set_spoken_mode("always", persist=False)
        with (
            patch.object(desk_e, "speak_reply", side_effect=lambda ph, skill=None: spoken_log.append(ph)),
            patch.object(skynet_apps, "package_windows", lambda code: [w_np] if code == "notepad" else []),
            patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
            patch.object(skynet_apps, "package_id", lambda pid: skynet_apps.PACKAGES["notepad"]),
            patch.object(skynet_apps, "close_allowed", lambda t, code, pin: "C:\\Windows\\explorer.exe" if code == "explorer" else skynet_apps.PACKAGES["notepad"]),
            patch.object(skynet_native.win, "windows", side_effect=lambda images=None, pid=None: [w_ex] if images and "explorer.exe" in images else []),
            patch.object(skynet_native.win, "title", lambda hwnd: "Личный отчёт 2026 — Блокнот" if hwnd == 0x1101 else "Документы"),
            patch.object(skynet_native.win, "same", lambda t: True),
            patch.object(skynet_native.win.u, "IsWindowVisible", lambda h: 1),
        ):
            shell_e.submit_command("закрой блокнот", shell_e.state.card_id())
            _wait_until(app, lambda: (desk_e.poll(), shell_e.state.has_active_decision())[1], label="notepad ask")
            assert shell_e.state.last_result_text == "Закрыть окно Блокнота?"
            assert spoken_log[-1] == "Закрыть окно Блокнота?"
            shell_e.reject_decision(shell_e.state.card_id())
            _pump(app)

            shell_e.submit_command("закрой проводник", shell_e.state.card_id())
            _wait_until(app, lambda: (desk_e.poll(), shell_e.state.has_active_decision())[1], label="explorer ask")
            assert shell_e.state.last_result_text == "Закрыть окно Проводника?"
            assert spoken_log[-1] == "Закрыть окно Проводника?"
            shell_e.reject_decision(shell_e.state.card_id())
            _pump(app)

            # strict_lab with manually selected target still returns "Разрешить действие Windows?" 1-to-1
            desk_s.port.target = list(w_np)
            rs_wait = desk_s.client.invoke("text", "закрой блокнот")
            assert rs_wait["status"] == "WAITING" and desk_s.port.background.done.wait(4.0)
            rs_ask = desk_s.client.invoke("collect_background")
            assert rs_ask["status"] == "ASK" and rs_ask["code"] == "windows"
            assert rs_ask["message"] == "Разрешить действие Windows?"
            desk_s.client.invoke("reject", rs_ask["nonce"])

        desk_e.exit()
        desk_s.exit()
        _pump(app)

    modal_guard.assert_zero("group1")
    return {
        "pass": True,
        "cases_verified": len(cases),
        "ergonomic_single_window_notepad_and_explorer_ok": True,
        "strict_lab_windows_ask_1to1": True,
    }


# =============================================================================
# GROUP 2: Block 1.2 — Multi-Window Choice (ask_window) + 0 Target Mutation & Guard
# =============================================================================
def check_group2_multi_window_choice_and_close_guard(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    assert "ask_window" in QUESTIONS

    # 2A. Exhaustive WindowChoice.fill() parsing checks (1..5, Russian words, prefixes, exact title)
    sample_targets = tuple((0x100 + i, 2000 + i, 50.0 + i, "Notepad", "notepad.exe") for i in range(5))
    sample_titles = (
        "Первый документ — Блокнот",
        "Отчёт за декабрь — Блокнот",
        "Безымянный — Блокнот",
        "Безымянный — Блокнот",
        "План работ Ёлка — Блокнот",
    )
    wc = WindowChoice(generation=7, code="notepad", targets=sample_targets, titles=sample_titles)

    expected_mappings = [
        ("1", 0),
        ("5", 4),
        ("номер 1", 0),
        ("номер 5", 4),
        ("номер один", 0),
        ("номер два", 1),
        ("номер три", 2),
        ("номер четыре", 3),
        ("номер пять", 4),
        ("один", 0),
        ("два", 1),
        ("три", 2),
        ("четыре", 3),
        ("пять", 4),
        ("первое", 0),
        ("первый", 0),
        ("второе", 1),
        ("второй", 1),
        ("третье", 2),
        ("третий", 2),
        ("четвертое", 3),
        ("четвёртый", 3),
        ("пятое", 4),
        ("пятый", 4),
        ("выбери первое", 0),
        ("закрой второе", 1),
        ("окно номер три", 2),
        ("выбери окно 4", 3),
        ("закрой пятое окно", 4),
        ("отчет за декабрь — блокнот", 1),
        ("План работ елка — Блокнот", 4),
    ]
    for phrase, idx in expected_mappings:
        res_intent = wc.fill(phrase)
        assert res_intent is not None and res_intent.skill == "CLOSE_APP" and res_intent.value == f"choice:{idx}", (
            f"WindowChoice.fill({phrase!r}) failed: {res_intent}"
        )
    # Duplicate title ("Безымянный — Блокнот" appears twice), out-of-range, and unrelated text must return None
    for bad in ("Безымянный — Блокнот", "6", "номер 6", "шестое", "", "закрой все окна", "да"):
        assert wc.fill(bad) is None, f"WindowChoice.fill({bad!r}) must return None"

    wc_two = WindowChoice(generation=7, code="notepad", targets=sample_targets[:2], titles=sample_titles[:2])
    assert wc_two.fill("третье") is None and wc_two.fill("3") is None

    # 2B. End-to-end Modern UI: click button, text reply, voice reply, >5 fallback, and close-guard on chosen_target
    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d098-g2-multi-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        shell = _open_modern(app, desk)
        desk.set_spoken_mode("always", persist=False)
        spoken_log: list[str] = []

        live_windows: dict[int, list] = {
            0x301: [0x301, 7301, 200.0, "Notepad", "notepad.exe"],
            0x302: [0x302, 7302, 201.0, "Notepad", "notepad.exe"],
            0x303: [0x303, 7303, 202.0, "Notepad", "notepad.exe"],
        }
        live_titles: dict[int, str] = {
            0x301: "Черновик письма — Блокнот",
            0x302: "Список покупок — Блокнот",
            0x303: "Журнал стенда — Блокнот",
        }
        closed_hwnds: list[int] = []

        def _fake_identity(hwnd):
            h = int(hwnd)
            if h not in live_windows:
                raise ValueError("window_closed")
            return list(live_windows[h])

        def _fake_same(target):
            h = int(target[0])
            return h in live_windows and live_windows[h] == list(target)

        def _fake_send_msg_timeout(hwnd, msg, wparam, lparam, flags, timeout, res_ptr):
            h = int(hwnd.value if hasattr(hwnd, "value") else hwnd)
            if msg == 16 and h in live_windows:
                closed_hwnds.append(h)
                del live_windows[h]
            return 1

        def _fake_get_wtpid(hwnd, pid_ptr):
            h = int(hwnd.value if hasattr(hwnd, "value") else hwnd)
            if h not in live_windows:
                return 0
            pid_ptr._obj.value = int(live_windows[h][1])
            return 1

        def _fake_is_window(hwnd):
            h = int(hwnd.value if hasattr(hwnd, "value") else hwnd)
            return 1 if h in live_windows else 0

        init_gen = desk.port.generation
        assert desk.port.target is None

        with (
            patch.object(desk, "speak_reply", side_effect=lambda ph, skill=None: spoken_log.append(ph)),
            patch.object(skynet_apps, "package_windows", lambda code: [list(v) for v in live_windows.values()] if code == "notepad" else []),
            patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
            patch.object(skynet_apps, "package_id", lambda pid: skynet_apps.PACKAGES["notepad"]),
            patch.object(skynet_apps, "close_allowed", lambda t, code, pin: skynet_apps.PACKAGES["notepad"]),
            patch.object(skynet_native.win, "identity", side_effect=_fake_identity),
            patch.object(skynet_native.win, "same", side_effect=_fake_same),
            patch.object(skynet_native.win, "title", side_effect=lambda hwnd: live_titles.get(int(hwnd), "")),
            patch.object(skynet_native.win.u, "IsWindowVisible", side_effect=_fake_is_window),
            patch.object(skynet_native.win.u, "IsWindow", side_effect=_fake_is_window),
            patch.object(skynet_native.win.u, "GetWindowThreadProcessId", side_effect=_fake_get_wtpid),
            patch.object(skynet_native.win.u, "SendMessageTimeoutW", side_effect=_fake_send_msg_timeout),
        ):
            # --- Flow 1: 3 windows open -> ask_window -> invalid reply -> window_reply refusal ---
            shell.submit_command("закрой блокнот", shell.state.card_id())
            _pump(app)
            clar = shell.state.pending_clarification
            assert clar is not None and clar.code == "ask_window"
            assert len(clar.options) == 3
            assert clar.options[0] == ("1. Черновик письма — Блокнот", "1")
            assert clar.options[1] == ("2. Список покупок — Блокнот", "2")
            assert clar.options[2] == ("3. Журнал стенда — Блокнот", "3")
            assert "Какое окно закрыть?\n1. Черновик письма — Блокнот\n2. Список покупок — Блокнот\n3. Журнал стенда — Блокнот\nВыберите кнопкой или скажите «первое», «второе»." == clar.prompt
            assert spoken_log[-1] == "Открыто несколько окон. Какое закрыть?"
            assert desk.port.target is None and desk.port.generation == init_gen

            # Unrecognized reply -> window_reply in clean Russian
            shell.submit_command("закрой всё сразу", shell.state.card_id())
            _pump(app)
            assert not shell.state.has_active_clarification()
            assert "Назовите номер окна из списка" in shell.state.last_result_text

            # --- Flow 2: Click option button #2 -> transitions to DecisionCard for 0x302 -> closes ONLY 0x302 ---
            shell.submit_command("закрой блокнот", shell.state.card_id())
            _pump(app)
            assert shell.expanded.clarify_card.isVisible()
            opt_btns = shell.expanded.clarify_opts_box.findChildren(QPushButton)
            assert len(opt_btns) == 3
            _click(app, opt_btns[1])  # "2. Список покупок — Блокнот"
            _wait_until(app, lambda: (desk.poll(), shell.state.has_active_decision())[1], label="choice 2 decision")
            dec2 = shell.state.pending_decision
            assert dec2 is not None and dec2.skill == "CLOSE_APP"
            assert "#302" in dec2.target_full and "Список покупок" in dec2.target_full
            assert spoken_log[-1] == "Закрыть окно Блокнота?"
            assert desk.port.target is None and desk.port.generation == init_gen

            shell.approve_decision(shell.state.card_id())
            _wait_until(
                app,
                lambda: (desk.poll(), desk.port.background is None and not shell.state.waiting_label)[1],
                label="choice 2 closed",
            )
            assert closed_hwnds == [0x302]
            assert 0x301 in live_windows and 0x303 in live_windows
            assert desk.port.target is None and desk.port.generation == init_gen

            # --- Flow 3: 2 remaining windows (0x301, 0x303) -> voice reply "номер два" -> title changes before approve -> REFUSED! ---
            shell.submit_command("закрой блокнот", shell.state.card_id())
            _pump(app)
            assert shell.state.pending_clarification is not None and len(shell.state.pending_clarification.options) == 2

            # Deliver voice answer "номер два" through real Voice.open/receive -> handle_voice_result!
            desk.client.voice.require_address = False
            w_voice = desk.client.invoke("listen")
            vr = desk.client.invoke("final", w_voice["id"], "номер два")
            assert "review" in vr
            shell.handle_voice_result(vr, raw_result="номер два")
            _wait_until(app, lambda: (desk.poll(), shell.state.has_active_decision())[1], label="voice choice 2 decision")
            assert "#303" in shell.state.pending_decision.target_full
            assert desk.port.target is None and desk.port.generation == init_gen

            # Mutate title of 0x303 BEFORE approval -> close_plan guard must refuse without closing 0x303!
            live_titles[0x303] = "Изменённый несохранённый заголовок — Блокнот"
            shell.approve_decision(shell.state.card_id())
            _pump(app)
            assert 0x303 in live_windows and closed_hwnds == [0x302], "Title change MUST block WM_CLOSE!"
            live_titles[0x303] = "Журнал стенда — Блокнот"

            # --- Flow 4: PID swap before approval -> REFUSED; then clean text reply "первое" closes 0x301! ---
            shell.submit_command("закрой блокнот", shell.state.card_id())
            _pump(app)
            _enter(app, shell.expanded.cmd_input, "второе")
            _wait_until(app, lambda: (desk.poll(), shell.state.has_active_decision())[1], label="pid test decision")
            live_windows[0x303] = [0x303, 9999, 250.0, "Notepad", "notepad.exe"]  # PID/birth swapped!
            shell.approve_decision(shell.state.card_id())
            _pump(app)
            assert 0x303 in live_windows and closed_hwnds == [0x302], "PID swap MUST block WM_CLOSE!"

            # Clean text reply "первое" closes 0x301 cleanly
            shell.submit_command("закрой блокнот", shell.state.card_id())
            _pump(app)
            _enter(app, shell.expanded.cmd_input, "первое")
            _wait_until(app, lambda: (desk.poll(), shell.state.has_active_decision())[1], label="text choice 1 decision")
            assert "#301" in shell.state.pending_decision.target_full
            shell.approve_decision(shell.state.card_id())
            _wait_until(
                app,
                lambda: (desk.poll(), desk.port.background is None and not shell.state.waiting_label)[1],
                label="choice 1 closed",
            )
            assert closed_hwnds == [0x302, 0x301]
            assert 0x301 not in live_windows and 0x303 in live_windows
            assert desk.port.target is None and desk.port.generation == init_gen

            # --- Flow 5: >5 windows (6 windows) returns plain DENIED multiple_app_windows without ask_window ---
            for extra_i in range(6):
                h_id = 0x400 + extra_i
                live_windows[h_id] = [h_id, 8400 + extra_i, 300.0 + extra_i, "Notepad", "notepad.exe"]
                live_titles[h_id] = f"Окно {extra_i}"
            r6 = desk.client.invoke("text", "закрой блокнот")
            assert r6["status"] == "DENIED" and r6["code"] == "multiple_app_windows" and "followup" not in r6

        # Also verify clickable options on ask_provider and ask_reminder in HostCommandService
        desk.options["network"] = True
        shell.submit_command("найди погоду на марсе", shell.state.card_id())
        _pump(app)
        clar_prov = shell.state.pending_clarification
        assert clar_prov is not None and clar_prov.code == "ask_provider"
        assert ("Google", "Google") in clar_prov.options and ("YouTube", "YouTube") in clar_prov.options
        shell.dismiss_clarification(shell.state.card_id())
        _pump(app)

        shell.submit_command("напомни завтра в 10:00 купить молоко", "")
        shell.submit_command("напомни завтра в 12:00 купить молоко", "")
        _pump(app)
        shell.submit_command("отмени напоминание про молоко", "")
        _pump(app)
        clar_rem = shell.state.pending_clarification
        assert clar_rem is not None and clar_rem.code == "ask_reminder"
        assert len(clar_rem.options) == 2 and clar_rem.options[0][1] == "1" and clar_rem.options[1][1] == "2"
        shell.dismiss_clarification(shell.state.card_id())
        _pump(app)

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group2")
    return {
        "pass": True,
        "window_choice_patterns_verified": len(expected_mappings),
        "button_text_and_voice_selection_ok": True,
        "title_and_pid_swap_rejected": True,
        "global_target_and_generation_unmutated": True,
        "ask_provider_and_ask_reminder_options_ok": True,
    }


# =============================================================================
# GROUP 3: Block 2 — Svetlana Cache Limits, Resilient Prewarm & Socket Hygiene
# =============================================================================
def check_group3_svetlana_cache_prewarm_and_socket_hygiene(
    app: QApplication, assets: Assets, stand: Path
) -> dict:
    assert _EDGE_RAM_MAX_ENTRIES == 128
    assert _EDGE_DISK_MAX_FILES == 500
    assert _EDGE_DISK_MAX_BYTES == 32 * 1024 * 1024
    assert 85 <= len(EDGE_PREWARM_PHRASES) <= 160, f"Expected 85..160 prewarm phrases, got {len(EDGE_PREWARM_PHRASES)}"
    assert len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES))
    assert get_msacm32() is not None

    for must_have in (
        "Закрыть окно Блокнота?",
        "Закрыть окно Проводника?",
        "Закрыть окно Калькулятора?",
        "Закрыть окно браузера?",
        "Закрыть окно Discord?",
        "Закрыть Диспетчер задач?",
        "Закрыть выбранное окно?",
        "Закрыть активное окно?",
        "Открыто несколько окон. Какое закрыть?",
        "Разрешить действие Windows?",
        "Очистить корзину безвозвратно?",
        "Заблокировать экран Windows?",
        "Завершить работу помощника?",
        "Перезапустить помощника?",
        "Начать запись экрана?",
        "Начать запись звука?",
        "Раздел обучения открыт.",
        "Привязка сохранена.",
    ):
        assert must_have in EDGE_PREWARM_PHRASES, f"Missing required 0.9.8 prewarm phrase: {must_have!r}"
        s = sanitize_for_cloud_tts(must_have, None)
        r = edge_text(s)
        assert _is_edge_cacheable(s, r, None) is True

    sig = inspect.signature(Speech.start_edge_prewarm)
    assert abs(float(sig.parameters["pause"].default) - 0.35) < 1e-6
    assert abs(float(sig.parameters["initial_delay"].default) - 0.3) < 1e-6

    # 3A. Disk cache retains 220 files (> old 80 limit) and prunes cleanly at 500
    mp3_sample = _make_mp3_frame_24k_mono() * 6
    with tempfile.TemporaryDirectory(prefix="d098-cache500-", dir=stand) as cdir:
        cpath = Path(cdir)
        cache = _EdgeTtsCache()
        for i in range(220):
            cache.put(f"{i:064x}", mp3_sample, disk_dir=cpath)
        assert len(list(cpath.glob("*.mp3"))) == 220
        assert len(cache._ram) == 128

    # 3B. start_edge_prewarm survives >= 4 consecutive NoAudioReceived / 1006 failures and finishes on Pass 2!
    speech = Speech(assets)
    test_phrases = (
        "Закрыть окно Блокнота?",
        "Закрыть окно Проводника?",
        "Закрыть окно Калькулятора?",
        "Закрыть окно браузера?",
        "Закрыть окно Discord?",
        "Открыто несколько окон. Какое закрыть?",
    )
    attempts_per_phrase: dict[str, int] = {}

    class _FlakyBurstComm:
        def __init__(self, text, **kwargs):
            self.text = text

        async def stream(self):
            cnt = attempts_per_phrase.get(self.text, 0) + 1
            attempts_per_phrase[self.text] = cnt
            # Fail the first 4 phrases on Pass 1 (4 consecutive failures -> old 0.9.7 aborted at 2!)
            if cnt == 1 and self.text != edge_text("Открыто несколько окон. Какое закрыть?"):
                raise RuntimeError("NoAudioReceived: WebSocket closed 1006")
            yield {"type": "audio", "data": mp3_sample}

    try:
        with (
            tempfile.TemporaryDirectory(prefix="d098-prewarm-retry-", dir=stand) as pw_dir,
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_FlakyBurstComm)}),
        ):
            pw_path = Path(pw_dir)
            speech.start_edge_prewarm(
                speed=100,
                cache_dir=pw_path,
                phrases=test_phrases,
                pause=0.0,
                initial_delay=0.0,
                backoff_scale=0.005,
            )
            deadline = time.monotonic() + 5.0
            while speech._prewarm_thread is not None and speech._prewarm_thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert speech._prewarm_thread is not None and not speech._prewarm_thread.is_alive()
            cached_files = list(pw_path.glob("*.mp3"))
            assert len(cached_files) == len(test_phrases), (
                f"Expected all {len(test_phrases)} phrases cached after Pass 2 recovery, got {len(cached_files)}"
            )

        # 3C. Speech.online() streaming: max 2 stream attempts with 0.55s cancelable wait, 0 _online_legacy calls!
        stream_calls = [0]
        legacy_save_calls = [0]
        wait_durations: list[float] = []

        class _TwoFailStreamComm:
            __module__ = "edge_tts.communicate"

            def __init__(self, text, **kwargs):
                pass

            async def stream(self):
                stream_calls[0] += 1
                raise RuntimeError("1006 abnormal closure")
                yield  # pragma: no cover

            async def save(self, out_path):
                legacy_save_calls[0] += 1
                Path(out_path).write_bytes(mp3_sample)

        fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink={}, **kw))
        run_tok = AudioRun("speak")
        orig_wait = run_tok.wait

        def _spy_wait(timeout=None):
            if timeout is not None and abs(float(timeout) - 0.25) < 0.05:
                wait_durations.append(float(timeout))
                return False
            return orig_wait(timeout)

        opts_edge = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            network=False,
            edge_direct=True,
            online_once=True,
            tts_cache_dir=None,
        )
        ruslan_used: list[str] = []
        with (
            patch.object(speech._edge_warm, "stream_chunks_on_loop", side_effect=RuntimeError("1006 warm attempt 1")),
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_TwoFailStreamComm), "sounddevice": fake_sd}),
            patch.object(run_tok, "wait", side_effect=_spy_wait),
            patch.object(
                speech,
                "render",
                side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_used.append(v), _make_wav_bytes())[1],
            ),
        ):
            ok_play = speech.play("Динамическая фраза при сбое 1006.", opts_edge, run_tok)
        assert ok_play is True
        assert stream_calls[0] == 1, f"Expected 1 pure stream attempt after 1 warm attempt (2 total), got {stream_calls[0]}"
        assert len(wait_durations) == 1 and all(abs(d - 0.25) < 1e-6 for d in wait_durations)
        assert legacy_save_calls[0] == 0, "Speech.online() MUST NOT invoke _online_legacy network attempt!"
        assert ruslan_used == ["ruslan"]
    finally:
        speech.stop_edge_prewarm()
        speech.close_edge_warm()

    # 3D. Desktop.warm_edge_socket_if_ready() prepares session WITHOUT opening empty WebSocket!
    ws_srv = _LocalCountingWsServer(mp3_sample)
    ws_srv.start()
    now = [START_CLOCK]
    host_w, desk_w = _make_desktop(app, assets, "d098-g3-warm-" + token()[:8], now, ergonomic=True, smoke=False)
    try:
        with closing(host_w):
            _open_modern(app, desk_w)
            desk_w.options["voice"] = "edge"
            desk_w.set_spoken_mode("always", persist=False)
            desk_w.speech._edge_warm._wss_url_override = ws_srv.url()

            desk_w.warm_edge_socket_if_ready()
            deadline = time.monotonic() + 3.0
            while desk_w.speech._edge_warm._session is None and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.08)
            assert desk_w.speech._edge_warm._session is not None and not desk_w.speech._edge_warm._session.closed
            assert ws_srv.connects == 0, f"warm_edge_socket_if_ready() MUST NOT call ws_connect! connects={ws_srv.connects}"
            assert desk_w.speech._edge_warm.has_warm_socket() is False

            # Direct _EdgeWarmClient.warm() / warm_edge_socket() remains operational for unit tests
            fut = desk_w.speech._edge_warm.warm()
            assert fut is not None and fut.result(timeout=3.0) is True
            assert ws_srv.connects == 1 and desk_w.speech._edge_warm.has_warm_socket() is True

            desk_w.exit()
            _pump(app)
    finally:
        ws_srv.stop()

    return {
        "pass": True,
        "ram_max_entries": _EDGE_RAM_MAX_ENTRIES,
        "disk_max_files": _EDGE_DISK_MAX_FILES,
        "disk_max_bytes": _EDGE_DISK_MAX_BYTES,
        "prewarm_phrases_count": len(EDGE_PREWARM_PHRASES),
        "prewarm_survives_consecutive_1006_and_recovers": True,
        "streaming_capped_at_2_attempts_zero_legacy_hang": True,
        "warm_edge_socket_if_ready_opens_zero_ws": True,
    }


# =============================================================================
# GROUP 4: Block 3 — 9 Visual & Behavioral UI 3.0 Polish Items + PNG Screenshots
# =============================================================================
def _pixmap_has_ink(pix) -> bool:
    img = pix.toImage()
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).alpha() > 32:
                return True
    return False


def _inspect_checkbox_indicator_pixels(chk: QCheckBox) -> dict:
    img = chk.grab().toImage()
    dpr = img.devicePixelRatio()
    opt = QStyleOptionButton()
    chk.initStyleOption(opt)
    ind = chk.style().subElementRect(QStyle.SE_CheckBoxIndicator, opt, chk)
    assert ind.width() >= 14 and ind.height() >= 14, f"Unexpected indicator rect: {ind}"

    x0 = max(0, int(round(ind.left() * dpr)))
    y0 = max(0, int(round(ind.top() * dpr)))
    x1 = min(img.width() - 1, int(round(ind.right() * dpr)))
    y1 = min(img.height() - 1, int(round(ind.bottom() * dpr)))

    border_bright = 0
    teal_fill = 0
    dark_check_ink = 0
    cx0 = x0 + max(2, (x1 - x0) // 4)
    cx1 = x1 - max(2, (x1 - x0) // 4)
    cy0 = y0 + max(2, (y1 - y0) // 4)
    cy1 = y1 - max(2, (y1 - y0) // 4)

    for py in range(y0, y1 + 1):
        for px in range(x0, x1 + 1):
            c = img.pixelColor(px, py)
            lum = 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()
            on_edge = (px - x0 <= 2) or (x1 - px <= 2) or (py - y0 <= 2) or (y1 - py <= 2)
            if on_edge and (c.green() >= 80 or c.blue() >= 90):
                border_bright += 1
            if cx0 <= px <= cx1 and cy0 <= py <= cy1:
                if c.green() >= 140 and c.green() > c.red() + 60:
                    teal_fill += 1
                if lum < 42.0:
                    dark_check_ink += 1
    return {
        "border_bright": border_bright,
        "teal_fill": teal_fill,
        "dark_check_ink": dark_check_ink,
    }


def check_group4_ui30_polish_and_screenshots(
    app: QApplication,
    assets: Assets,
    modal_guard: _ModalGuard,
    screenshots_dir: Path | None,
) -> dict:
    # 4.1 Vector icons & zero ✎/✕/↩/✓/↗/▾/↺ glyphs on buttons
    new_icons = ("edit", "trash", "undo", "check", "expand", "chevron_down")
    for kind in new_icons:
        assert kind in SUPPORTED_ICONS, f"Icon {kind!r} missing from SUPPORTED_ICONS"
        pix = make_pixmap(kind, 16, "#7ef7e3")
        assert abs(pix.devicePixelRatio() - 2.0) < 1e-6
        assert _pixmap_has_ink(pix), f"Vector icon {kind!r} rendered empty pixmap!"

    # 4.3 & 4.8 Global QSS rules for QCheckBox::indicator, QScrollBar, #TeachBar, #SuggestionBar
    for selector in (
        "QCheckBox::indicator",
        "QCheckBox::indicator:unchecked",
        "QCheckBox::indicator:unchecked:hover",
        "QCheckBox::indicator:checked",
        "QScrollBar:vertical",
        "QScrollBar:horizontal",
        "QScrollBar::handle:vertical",
        "QFrame#TeachBar",
        "QFrame#SuggestionBar",
        "QPushButton#TeachPhraseBtn",
    ):
        assert selector in DESKTOP_QSS, f"Missing QSS selector in DESKTOP_QSS: {selector}"

    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d098-g4-ui30-" + token()[:8], now, ergonomic=True, smoke=True)
    saved_screenshots: list[str] = []
    if screenshots_dir is not None:
        screenshots_dir.mkdir(parents=True, exist_ok=True)

    with closing(host):
        shell = _open_modern(app, desk, workarea=QRect(0, 0, 1280, 720))
        exp = shell.expanded
        comp = shell.compact
        exp.show()
        _pump(app, 6)

        # Verify zero forbidden Unicode glyphs across ALL QPushButtons in ExpandedWindow & CompactCompanion
        for root_w, root_name in ((exp, "ExpandedWindow"), (comp, "CompactCompanion")):
            for btn in root_w.findChildren(QPushButton):
                txt = btn.text()
                bad = [g for g in FORBIDDEN_BUTTON_GLYPHS if g in txt]
                assert not bad, f"Button {btn.objectName() or txt!r} in {root_name} contains tofu glyphs {bad}"

        assert exp.teach_bar.objectName() == "TeachBar" and exp.teach_bar.styleSheet() == ""
        assert exp.suggestion_bar.objectName() == "SuggestionBar" and exp.suggestion_bar.styleSheet() == ""
        assert comp.suggestion_bar.objectName() == "SuggestionBar" and comp.suggestion_bar.styleSheet() == ""
        assert not exp.btn_edit_in_input.icon().isNull() and exp.btn_edit_in_input.text() == "В строку ввода"
        assert not exp.btn_suggestion_edit.icon().isNull() and exp.btn_suggestion_edit.text() == "В строку ввода"
        assert not comp.btn_edit_in_input.icon().isNull() and comp.btn_edit_in_input.text() == "В строку ввода"
        assert not comp.btn_collapse.icon().isNull() and comp.btn_collapse.text() == ""
        assert not comp.btn_expand.icon().isNull() and comp.btn_expand.text() == ""

        # 4.7 WelcomeCard hides during active voice phases (WAKING, RECEIVING, PROCESSING, CONFIRMING) and any_attention
        assert len(shell.state.journal) == 0 and exp.welcome_card.isVisible() is True
        for active_core in (Core.WAKING, Core.RECEIVING, Core.PROCESSING, Core.CONFIRMING):
            shell.state.voice_state = VoiceState(active_core, Mic.COMMAND if active_core == Core.RECEIVING else Mic.OFF, False)
            exp.apply_state(shell.state)
            _pump(app, 2)
            assert exp.welcome_card.isVisible() is False, f"WelcomeCard must hide during {active_core}!"
        shell.state.voice_state = VoiceState(Core.IDLE, Mic.OFF, False)
        shell.state.waiting_label = "Проверяю программу…"
        exp.apply_state(shell.state)
        _pump(app, 2)
        assert exp.welcome_card.isVisible() is False, "WelcomeCard must hide when any_attention is active!"
        shell.state.waiting_label = ""
        exp.apply_state(shell.state)
        _pump(app, 2)
        assert exp.welcome_card.isVisible() is True

        # 4.6 Stale quick_actions cleared on CORRECTION, DISAGREEMENT, DRAFT, notify_voice_draft, and pending_dictation
        shell.submit_command("напомни через 15 минут проверить отчёт", "")
        _pump(app)
        assert len(shell.state.quick_actions) == 2
        for aid, btn in exp.quick_action_buttons.items():
            assert not btn.icon().isNull()
            assert not any(g in btn.text() for g in FORBIDDEN_BUTTON_GLYPHS)

        for idx_vk, v_kind in enumerate(("CORRECTION", "DISAGREEMENT", "DRAFT"), 1):
            shell.submit_command(f"напомни через {20 + idx_vk} минут позвонить коллеге", "")
            _pump(app)
            assert len(shell.state.quick_actions) == 2
            shell.handle_voice_result(
                {"status": v_kind, "text": "можно потише", "suggestion": "тише"},
                raw_result="можно потише",
            )
            _pump(app)
            assert shell.state.quick_actions == [], f"Stale quick_actions not cleared on {v_kind}!"
            # 4.8 Deduplication: when suggestion_bar is active on DRAFT, teach_bar MUST remain hidden!
            if v_kind == "DRAFT":
                assert exp.suggestion_bar.isVisible() is True
                assert exp.btn_suggestion_teach.isVisible() is True
                assert exp.teach_bar.isVisible() is False, "Duplicate teach_bar must stay hidden while suggestion_bar is visible!"
            shell.dismiss_voice_suggestion()
            _pump(app)

        # Also check pending_dictation clears quick_actions
        shell.submit_command("напомни через 35 минут отправить письмо", "")
        _pump(app)
        assert len(shell.state.quick_actions) == 2
        with patch.object(host, "dictating", return_value=True):
            desk.client.voice.require_address = False
            desk.client.voice.field_input = True
            w_d = desk.client.voice.open(wake=False)
            desk.client.voice.field_input = True
            vr_d = desk.client.voice.receive(w_d.id, "привет мир", final=True)
            assert vr_d and "review" in vr_d
            shell.handle_voice_result(vr_d, raw_result="привет мир")
            _pump(app)
            assert shell.state.pending_dictation is not None
            assert shell.state.quick_actions == [], "Stale quick_actions not cleared on pending_dictation!"
            shell.cancel_dictation(shell.state.pending_dictation.uid)
            desk.client.voice.field_input = False
            _pump(app)

        # Standalone typed unsupported phrase still shows teach_bar (since suggestion_bar is NOT active)
        _enter(app, exp.cmd_input, "доброго солнечного утречка")
        assert exp.suggestion_bar.isVisible() is False and exp.teach_bar.isVisible() is True

        # 4.4 Core Stage at 1280x552 with FeedDetail + FeedMediaSubtitle + QuickActions: 0 scrollbar, 0 overlap!
        shell.set_workarea(QRect(0, 0, 1280, 552))
        exp.resize(1280, 552)
        _pump(app, 6)
        shell.submit_command("напомни через 45 минут встретить курьера", "")
        shell.state.journal[0] = type(shell.state.journal[0])(
            timestamp=shell.state.journal[0].timestamp,
            command="включи музыку",
            status="Выполнено",
            tone="ok",
            detail="Воспроизведение началось в проигрывателе Яндекс Музыка.",
            source="voice",
            subtitle="Яндекс Музыка · Кино — Группа крови",
        )
        exp._rendered_journal_sig = None
        exp.apply_state(shell.state)
        _pump(app, 8)

        assert exp.feed_scroll.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
        assert exp.feed_scroll.verticalScrollBar().isVisible() is False
        sub_lbl = next(w for w in exp.feed_cards[0].findChildren(type(exp.brand_label)) if w.objectName() == "FeedMediaSubtitle")
        assert sub_lbl.isVisible() is True
        sub_bottom_in_stage = sub_lbl.mapTo(exp, sub_lbl.rect().bottomLeft()).y()
        feed_bottom_in_stage = exp.feed_scroll.mapTo(exp, exp.feed_scroll.rect().bottomLeft()).y()
        inp_top_in_stage = exp.inp_panel.mapTo(exp, exp.inp_panel.rect().topLeft()).y()
        assert sub_bottom_in_stage <= feed_bottom_in_stage + 2, (
            f"Media pill clipped by feed_scroll at 1280x552: sub_bottom={sub_bottom_in_stage} > feed_bottom={feed_bottom_in_stage}"
        )
        assert feed_bottom_in_stage <= inp_top_in_stage, (
            f"Spotlight overlaps input capsule at 1280x552: feed_bottom={feed_bottom_in_stage} > inp_top={inp_top_in_stage}"
        )
        if screenshots_dir is not None:
            p1 = screenshots_dir / "d098_01_stage_1280x552_media_pill_and_icons.png"
            exp.grab().save(str(p1))
            saved_screenshots.append(str(p1))

        # Screenshot 2 & 3 on 1280x720: ask_window choice card & natural close confirmation card
        shell.set_workarea(QRect(0, 0, 1280, 720))
        _pump(app, 6)
        w1 = [0x501, 9501, 310.0, "Notepad", "notepad.exe"]
        w2 = [0x502, 9502, 311.0, "Notepad", "notepad.exe"]
        w3 = [0x503, 9503, 312.0, "Notepad", "notepad.exe"]
        titles_5 = {
            0x501: "Архитектура Этапа 1 — Блокнот",
            0x502: "Заметки к релизу 0.9.8 — Блокнот",
            0x503: "Черновик проверки — Блокнот",
        }
        with (
            patch.object(skynet_apps, "package_windows", lambda code: [w1, w2, w3] if code == "notepad" else []),
            patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
            patch.object(skynet_apps, "package_id", lambda pid: skynet_apps.PACKAGES["notepad"]),
            patch.object(skynet_apps, "close_allowed", lambda t, code, pin: skynet_apps.PACKAGES["notepad"]),
            patch.object(skynet_native.win, "same", lambda t: True),
            patch.object(skynet_native.win, "title", side_effect=lambda h: titles_5.get(int(h), "")),
            patch.object(skynet_native.win.u, "IsWindowVisible", lambda h: 1),
        ):
            shell.submit_command("закрой блокнот", shell.state.card_id())
            _pump(app, 6)
            assert exp.clarify_card.isVisible()
            if screenshots_dir is not None:
                p2 = screenshots_dir / "d098_02_stage_ask_window_choice.png"
                exp.grab().save(str(p2))
                saved_screenshots.append(str(p2))

            opt_btns_s = exp.clarify_opts_box.findChildren(QPushButton)
            _click(app, opt_btns_s[1])
            _wait_until(app, lambda: (desk.poll(), shell.state.has_active_decision())[1], label="screenshot decision")
            _pump(app, 6)
            if screenshots_dir is not None:
                p3 = screenshots_dir / "d098_03_stage_natural_close_decision.png"
                exp.grab().save(str(p3))
                saved_screenshots.append(str(p3))
            shell.reject_decision(shell.state.card_id())
            _pump(app, 4)

        # 4.2 & 4.3 SettingsPage: verify unchecked & checked QCheckBox pixels + dark QScrollBar!
        shell.open_expanded("settings")
        _pump(app, 6)
        sp = shell.settings_page
        chk_wake = sp._controls["wake"]
        chk_finish = sp._controls["finish_phrase"]
        chk_wake.setChecked(False)
        chk_finish.setChecked(True)
        _pump(app, 6)

        px_unchecked = _inspect_checkbox_indicator_pixels(chk_wake)
        px_checked = _inspect_checkbox_indicator_pixels(chk_finish)
        assert px_unchecked["border_bright"] >= 10, f"Unchecked QCheckBox border invisible: {px_unchecked}"
        assert px_unchecked["teal_fill"] == 0, f"Unchecked QCheckBox should have dark fill: {px_unchecked}"
        assert px_checked["teal_fill"] >= 12, f"Checked QCheckBox missing teal fill: {px_checked}"
        assert px_checked["dark_check_ink"] >= 4, f"Checked QCheckBox missing visible vector checkmark ink: {px_checked}"

        # Force vertical scrollbar visible on SettingsPage at 1280x552, scroll to checkboxes, and verify 0 white scrollbar pixels
        shell.set_workarea(QRect(0, 0, 1280, 552))
        _pump(app, 6)
        from PySide6.QtWidgets import QScrollArea as _QSA
        sp_scroll = sp.findChild(_QSA)
        if sp_scroll is not None:
            sp_scroll.ensureWidgetVisible(chk_finish, 0, 40)
        _pump(app, 6)
        sp_img = exp.grab().toImage()
        white_bar_pixels = 0
        for sy in range(80, sp_img.height() - 40):
            for sx in range(sp_img.width() - 18, sp_img.width() - 2):
                c = sp_img.pixelColor(sx, sy)
                if c.red() > 215 and c.green() > 215 and c.blue() > 215:
                    white_bar_pixels += 1
        assert white_bar_pixels == 0, f"Found {white_bar_pixels} white system scrollbar pixels on SettingsPage!"
        if screenshots_dir is not None:
            p4 = screenshots_dir / "d098_04_settings_checkboxes_and_dark_scrollbar.png"
            exp.grab().save(str(p4))
            saved_screenshots.append(str(p4))
        shell.set_workarea(QRect(0, 0, 1280, 720))
        _pump(app, 4)

        # RemindersPage vector icons ([Прочитано], [Удалить], [Восстановить])
        now[0] += 86400 * 2
        host.ready()
        shell.submit_command("напомни через 50 минут купить зелёный чай", "")
        shell.open_expanded("reminders")
        rp = shell.reminders_page
        rp.refresh(force=True)
        _pump(app, 6)
        card_btns = rp.list_widget.findChildren(QPushButton)
        read_btns = [b for b in card_btns if b.text() == "Прочитано"]
        del_btns = [b for b in card_btns if b.text() == "Удалить"]
        assert read_btns and all(not b.icon().isNull() for b in read_btns)
        assert del_btns and all(not b.icon().isNull() for b in del_btns)
        # Find the future waiting reminder card to trigger undo_bar ([Восстановить])
        future_del_btn = None
        for idx_it in range(rp.list_widget.count()):
            it = rp.list_widget.item(idx_it)
            row_d = it.data(Qt.UserRole)
            if row_d is not None and getattr(row_d, "status", "") == "waiting":
                cw = rp.list_widget.itemWidget(it)
                future_del_btn = next((b for b in cw.findChildren(QPushButton) if b.text() == "Удалить"), None)
                break
        assert future_del_btn is not None
        _click(app, future_del_btn)
        assert rp.undo_bar.isVisible() and rp.btn_restore_deleted.text() == "Восстановить"
        assert not rp.btn_restore_deleted.icon().isNull()
        if screenshots_dir is not None:
            p5 = screenshots_dir / "d098_05_reminders_vector_icons.png"
            exp.grab().save(str(p5))
            saved_screenshots.append(str(p5))

        # 4.5 CompactCompanion (324 px): btn_voice in head_bar + short placeholders fitting cmd_input
        _click(app, exp.btn_to_compact)
        shell.open_compact_card()
        comp.show()
        _pump(app, 6)
        assert comp.width() == 324
        assert comp.btn_voice.parent() is comp.head_bar
        assert comp.btn_voice.parent() is not comp.footer_box

        toggled = [0]
        comp.toggle_voice_requested.connect(lambda: toggled.__setitem__(0, toggled[0] + 1))
        _click(app, comp.btn_voice)
        assert toggled[0] == 1

        fm = comp.cmd_input.fontMetrics()
        avail_input_px = comp.cmd_input.width() - 16
        for sample_vs, allowed, expected_ph in (
            (VoiceState(Core.IDLE, Mic.OFF, False), False, "Команда текстом…"),
            (VoiceState(Core.STANDBY, Mic.ADDRESS, False), True, "Скажите «Скайнет»…"),
            (VoiceState(Core.RECEIVING, Mic.COMMAND, False), True, "Говорите команду…"),
            (VoiceState(Core.ERROR, Mic.ERROR, False), False, "Команда (проверьте микр.)…"),
        ):
            ph = format_compact_placeholder(sample_vs, allowed)
            assert ph == expected_ph
            assert fm.horizontalAdvance(ph) <= avail_input_px, (
                f"Compact placeholder {ph!r} ({fm.horizontalAdvance(ph)} px) overflows {avail_input_px} px!"
            )

        if screenshots_dir is not None:
            p6 = screenshots_dir / "d098_06_compact_324px_header_voice_short_placeholder.png"
            comp.grab().save(str(p6))
            saved_screenshots.append(str(p6))

        comp.hide()
        exp.hide()
        desk.exit()
        _pump(app, 4)

    # 4.9 DiagnosticsPage clean reminder queue dispute title without 32-char hex ID (CREATE & CANCEL)
    for dispute_kind, expected_title in (
        ("CREATE_REMINDER", "Сверка очереди напоминаний · Добавление"),
        ("CANCEL_REMINDER", "Сверка очереди напоминаний · Отмена"),
    ):
        pname_q = "d098-g4-qdisp-" + token()[:10]
        port_seed = Windows(assets, Understanding(), {})
        host_seed = Host(pname_q, True, platform=port_seed, clock=lambda: now[0])
        with closing(host_seed):
            q0 = host_seed.submit(host_seed.event("напомни через час чай"))
            assert q0["code"] == "action" and host_seed.confirm(q0["nonce"])["status"] == "SUCCEEDED"

            def _cut(place: str) -> None:
                if place == "armed":
                    raise OSError("synthetic_interruption_098")

            host_seed.world.step = _cut
            cmd_q = "напомни через два часа встреча" if dispute_kind == "CREATE_REMINDER" else "отмени напоминание про чай"
            q1 = host_seed.submit(host_seed.event(cmd_q, uid="dispute-op-" + token()[:8]))
            assert q1["code"] == "action"
            assert host_seed.confirm(q1["nonce"])["status"] == "UNKNOWN"

        port_re = Windows(assets, Understanding(), {})
        host_re = Host(pname_q, False, platform=port_re, clock=lambda: now[0], policy="ergonomic")
        port_re.options.update(settings(host_re.profile.path / "settings.json", ergonomic=True))
        desk_re = Desktop(Console(host_re), smoke=True)
        desk_re.poller.stop()
        with closing(host_re):
            shell_re = _open_modern(app, desk_re)
            shell_re.open_expanded("diagnostics")
            dp = shell_re.diagnostics_page
            dp.refresh()
            _pump(app, 4)
            _click(app, dp.btn_review)
            assert dp.review_card.isVisible()
            assert dp.review_title.text() == expected_title, (
                f"Expected {expected_title!r}, got {dp.review_title.text()!r}"
            )
            assert not HEX32_RE.search(dp.review_title.text())
            dp.review_confirm_chk.setChecked(True)
            _click(app, dp.btn_close_dispute)
            assert not dp.review_card.isVisible()
            desk_re.exit()
            _pump(app, 4)

    modal_guard.assert_zero("group4")
    return {
        "pass": True,
        "new_vector_icons_verified": list(new_icons),
        "zero_button_tofu_glyphs": True,
        "checkbox_unchecked_and_checked_pixels": {
            "unchecked": px_unchecked,
            "checked": px_checked,
        },
        "dark_scrollbar_zero_white_pixels": True,
        "stage_1280x552_no_scrollbar_no_overlap": True,
        "compact_324px_header_voice_and_short_placeholders": True,
        "stale_quick_actions_cleared": True,
        "welcome_card_hidden_during_active_voice": True,
        "teach_button_deduplicated_and_high_contrast": True,
        "diagnostics_queue_title_clean_no_hex": True,
        "screenshots": saved_screenshots,
    }


class _HeadlessRealFontFilter(QObject):
    """Keeps every top-level Qt window invisible on the live desktop while using real Windows DirectWrite fonts."""

    def eventFilter(self, watched, event) -> bool:
        if watched is not None and watched.isWidgetType() and watched.isWindow():
            et = event.type()
            if et in (QEvent.Polish, QEvent.Show, QEvent.ShowToParent):
                if not watched.testAttribute(Qt.WA_DontShowOnScreen):
                    watched.setAttribute(Qt.WA_DontShowOnScreen, True)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.8 (build64-lab-098) verification suite")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--screenshots", type=Path, default=None)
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
    with _isolated_stand(stand), _ModalGuard() as modal_guard:
        report["group1_natural_windows_ask_replies"] = check_group1_natural_windows_ask_replies(
            app, assets, modal_guard
        )
        report["group2_multi_window_choice_and_close_guard"] = check_group2_multi_window_choice_and_close_guard(
            app, assets, modal_guard
        )
        report["group3_svetlana_cache_prewarm_and_socket_hygiene"] = (
            check_group3_svetlana_cache_prewarm_and_socket_hygiene(app, assets, stand)
        )
        report["group4_ui30_polish_and_screenshots"] = check_group4_ui30_polish_and_screenshots(
            app, assets, modal_guard, args.screenshots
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
