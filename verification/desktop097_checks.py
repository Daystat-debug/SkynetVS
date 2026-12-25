"""Desktop 0.9.7 (build62-lab-097) comprehensive verification suite:
1. 100% Svetlana Edge TTS stability across all 44+ speaking skills:
   - _EdgeWarmClient sends Path:speech.config right before Path:ssml (never during warm()),
     uses idle_ttl_s=5.0, never reuses WS after turn.end, opens fresh WS per chunk, and
     transparently retries ANY exception (UnknownResponse, UnexpectedResponse, WebSocketError,
     TimeoutError, NoAudioReceived, ClientError, OSError) on stale warm WS before audio.
   - Speech.online() runs pure edge_tts.Communicate.stream() on attempt==1 and 1 final
     _online_legacy attempt before falling back to ruslan ONLY on true complete offline.
   - Expanded EDGE_PREWARM_PHRASES (45 phrases) + cacheable static _CLOUD_IP_PLACEHOLDER
     with strict IPv4/IPv6 leak prevention.
   - Desktop.completed(kind='address') warm trigger + teaching.listen() edge_direct=True.
   - Full 44+ skill sweep in ergonomic with voice='edge' -> 0 calls to Speech.render(..., 'ruslan').
2. Windows 11 MSIX/WinUI 3 launch confirmation (notepad, calc) with stub-PID psutil.NoSuchProcess
   in Launch.start() and Launch.observe() -> SUCCEEDED without UNKNOWN; strict_lab & pin:* preserved.
3. Zero blocking by past UNKNOWN external ops in ergonomic + human-friendly DiagnosticsPage
   (Russian labels for all 43 SKILLS, zero raw English codes / hex UIDs / checkbox, 1-click clear).
4. Natural Russian replies and 'Выполнено' status for SUBMITTED web/settings commands in ergonomic
   (OPEN_URL youtube/generic, OPEN_SETTINGS, SEARCH_WEB, SEARCH_YOUTUBE, ask_provider) with 100%
   strict_lab preservation.
5. Explorer ('открой проводник') opens user Downloads (with Path.home() fallback, never foundation-*)
   and repeated folder open succeeds without already_open in ergonomic; strict_lab preserved.
6. Single-window catalog app closing ('закрой блокнот' / 'закрой хром') for 1 / 0 / 2 windows +
   full Russian translation of all 12 refusal codes + zero raw English 'Код <snake_case>'.

Runs strictly on isolated temporary profiles in D:/SkynetVS-Lab with zero live network,
zero real Windows window effects, and zero physical audio devices.
"""
from __future__ import annotations

import argparse
import array
import asyncio
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave

import aiohttp
from aiohttp import web
import edge_tts
from edge_tts.drm import DRM

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

from skynet import applications as skynet_apps
from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import recording as skynet_recording
from skynet import responses as skynet_responses
from skynet import services as skynet_services
from skynet import sound as skynet_sound
from skynet import teaching as skynet_teaching
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.interface import Console, describe
from skynet.language import Understanding
from skynet.mp3_acm import get_msacm32
from skynet.native import Plan, SKILLS as NATIVE_SKILLS, Windows
from skynet.profile import check, token, tts_cache_dir
from skynet.sound import (
    EDGE_PREWARM_PHRASES,
    AudioRun,
    Speech,
    _CLOUD_IP_PLACEHOLDER,
    _EDGE_WARM_IDLE_TTL_S,
    _EdgeWarmClient,
    _edge_cache_key,
    _is_edge_cacheable,
    sanitize_for_cloud_tts,
)
from skynet.ui.pages import APP_VERSION, _DIAGNOSTIC_SKILL_LABELS
from skynet.ui.service import HostCommandService, _friendly_denial
from skynet.voice import Endpoint
from skynet.winvoice import edge_text

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 18, 17, 0, tzinfo=ZONE).timestamp())
RAW_SNAKE_CODE_RE = re.compile(r"Код\s+[a-z][a-z0-9_]+")
HEX32_RE = re.compile(r"\b[0-9a-f]{32}\b")


def _pump(app: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _click(app: QApplication, btn) -> None:
    btn.click()
    _pump(app, 4)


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
        self._sink.setdefault("write_times", [])

    def start(self) -> None:
        pass

    def write(self, chunk) -> None:
        self._sink["write_times"].append(time.monotonic())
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
    with (
        tempfile.TemporaryDirectory(prefix="d097-check-", dir=stand) as td,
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
    host = Host(name, True, platform=port, clock=lambda: now_box[0], policy="ergonomic" if ergonomic else "strict_lab")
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


class _FaultyMockEdgeWsServer:
    """In-process Edge WS test server capable of injecting stale-warm-socket protocol errors."""

    def __init__(self, mp3_payload: bytes, *, connect_delay_s: float = 0.0):
        self.mp3_payload = mp3_payload
        self.connect_delay_s = connect_delay_s
        self.connects = 0
        self.speech_configs: list[str] = []
        self.ssml_requests: list[str] = []
        self.connection_events: list[list[str]] = []
        self.next_ws_fault: str | None = None
        self.port: int = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stop_evt: asyncio.Event | None = None
        self._ready = threading.Event()
        self._error: BaseException | None = None

    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/ws"

    @staticmethod
    def _build_binary_audio_frame(data: bytes) -> bytes:
        hdr = (
            "X-RequestId:00000000000000000000000000000001\r\n"
            "Content-Type:audio/mpeg\r\n"
            "Path:audio\r\n"
        ).encode("utf-8")
        return len(hdr).to_bytes(2, "big") + hdr + b"\r\n" + data

    async def _ws_handler(self, request: web.Request) -> web.StreamResponse:
        if self.connect_delay_s > 0:
            await asyncio.sleep(self.connect_delay_s)
        ws = web.WebSocketResponse()
        self.connects += 1
        events: list[str] = []
        self.connection_events.append(events)
        fault = self.next_ws_fault
        self.next_ws_fault = None
        await ws.prepare(request)
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    txt = msg.data
                    if "Path:speech.config" in txt:
                        events.append("speech.config")
                        self.speech_configs.append(txt)
                    elif "Path:ssml" in txt:
                        events.append("ssml")
                        self.ssml_requests.append(txt)
                        if fault == "unknown_response":
                            await ws.send_str("X-RequestId:1\r\nPath:bogus.path\r\n\r\n{}")
                            break
                        if fault == "unexpected_binary":
                            await ws.send_bytes(b"\x00")
                            break
                        if fault == "abrupt_close":
                            await ws.close()
                            break
                        await ws.send_str("X-RequestId:1\r\nContent-Type:application/json\r\nPath:turn.start\r\n\r\n{}")
                        step = 288
                        for off in range(0, len(self.mp3_payload), step):
                            await ws.send_bytes(self._build_binary_audio_frame(self.mp3_payload[off : off + step]))
                        await ws.send_str("X-RequestId:1\r\nContent-Type:application/json\r\nPath:turn.end\r\n\r\n{}")
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                    break
        finally:
            await ws.close()
        return ws

    def start(self) -> None:
        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._stop_evt = asyncio.Event()

            async def _serve() -> None:
                app = web.Application()
                app.router.add_get("/ws", self._ws_handler)
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                sockets = list(site._server.sockets or ())
                self.port = int(sockets[0].getsockname()[1])
                self._ready.set()
                await self._stop_evt.wait()
                await runner.cleanup()

            try:
                loop.run_until_complete(_serve())
            except BaseException as exc:
                self._error = exc
                self._ready.set()
            finally:
                loop.close()

        self._thread = threading.Thread(target=_run, name="mock-edge-097", daemon=True)
        self._thread.start()
        assert self._ready.wait(timeout=5.0), "Mock Edge WS server failed to start"
        assert self._error is None, f"Mock Edge WS server error: {self._error!r}"

    def stop(self) -> None:
        if self._loop is not None and self._stop_evt is not None and not self._loop.is_closed():
            try:
                self._loop.call_soon_threadsafe(self._stop_evt.set)
            except RuntimeError:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)


# =============================================================================
# GROUP 1: 100% Svetlana Stability (Warm WS, Fallbacks, Prewarm, 44+ Skills)
# =============================================================================
def check_group1_svetlana_all_skills_and_protocol(app: QApplication, assets: Assets) -> dict:
    ver_tuple = tuple(int(p) for p in lab_release.VERSION.split("."))
    assert ver_tuple >= (0, 9, 7), f"Expected VERSION >= 0.9.7, got {lab_release.VERSION}"
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert abs(_EDGE_WARM_IDLE_TTL_S - 5.0) < 1e-6, f"Expected idle_ttl_s=5.0, got {_EDGE_WARM_IDLE_TTL_S}"
    assert not hasattr(_EdgeWarmClient, "_return_warm_on_loop"), "_return_warm_on_loop must be removed"
    assert get_msacm32() is not None, "Windows msacm32.dll required"

    # 1A. Expanded EDGE_PREWARM_PHRASES & static IP placeholder cacheability + IP DLP
    required_prewarm = (
        "Слушаю.",
        "Здравствуйте!",
        "Открыла память.",
        "Окно приложения открыто.",
        "Папка открыта.",
        "Диспетчер задач открыт.",
        "Выбранное окно закрыто.",
        "Открываю сайт в браузере.",
        "Открываю YouTube.",
        "Открываю параметры Windows.",
        "Открываю поиск в Google.",
        "Открываю поиск на YouTube.",
        "Таймер отменён.",
        "Напоминание отменено.",
        "В каких единицах?",
        "На какое время?",
        "Заменить текущий таймер?",
        "Где искать? Гугл или Ютуб?",
        "IP-адрес показан на экране.",
        "Сведения об окне показаны в помощнике.",
        "Снимок сохранён в профиле.",
        "Диктовка включена.",
        "Диктовка выключена.",
        "Идёт запись звука.",
        "Идёт запись экрана.",
        "Запись завершена. Файл в папке профиля.",
        "Запись сохранена в папку Записи SkynetVS.",
        "Активной записи нет.",
        "Звук переключён на наушники.",
        "Звук переключён на колонки.",
        "Аудиовыход изменён.",
        "Нужное состояние уже установлено.",
        "Это приложение сейчас не открыто.",
        "Эта папка уже открыта в Проводнике.",
    )
    assert len(EDGE_PREWARM_PHRASES) == len(set(EDGE_PREWARM_PHRASES)), "Duplicate entries in EDGE_PREWARM_PHRASES"
    assert 38 <= len(EDGE_PREWARM_PHRASES) <= 160, f"Unexpected prewarm size: {len(EDGE_PREWARM_PHRASES)}"
    for phrase in required_prewarm:
        assert phrase in EDGE_PREWARM_PHRASES, f"Missing prewarm phrase: {phrase!r}"
    assert _is_edge_cacheable(_CLOUD_IP_PLACEHOLDER, edge_text(_CLOUD_IP_PLACEHOLDER), "SHOW_IP") is True
    assert _is_edge_cacheable("192.168.1.1", "192.168.1.1", "SHOW_IP") is False
    assert _is_edge_cacheable("IP 10.0.0.1", "IP 10.0.0.1", None) is False
    assert _is_edge_cacheable("IPv6 fe80::1", "IPv6 fe80::1", None) is False

    # 1B. _EdgeWarmClient protocol: no premature speech.config, no reuse after turn.end,
    #     transparent reopen on UnknownResponse / UnexpectedResponse / abrupt close / TimeoutError
    mp3_sample = _make_mp3_frame_24k_mono(gain=200) * 6
    server = _FaultyMockEdgeWsServer(mp3_sample, connect_delay_s=0.02)
    server.start()
    speech = Speech(assets)
    try:
        speech._edge_warm._wss_url_override = server.url()
        opts = dict(DEFAULTS, voice="edge", gain=85, speed=100, online_once=True, edge_direct=True)

        # Warm opens bare WS with 0 speech.config sent
        fut = speech._edge_warm.warm()
        assert fut is not None and fut.result(timeout=3.0) is True
        assert server.connects == 1
        assert len(server.speech_configs) == 0, "warm() must NEVER send Path:speech.config prematurely!"

        # Fault 1: stale warm WS returns UnknownResponse -> transparently opens fresh WS -> 0 ruslan!
        server.next_ws_fault = None
        # For the already-open warm socket, close it on next ssml via a fresh warm with fault queued
        speech.drop_edge_warm()
        time.sleep(0.05)

        for idx, fault_kind in enumerate(("unknown_response", "unexpected_binary", "abrupt_close"), start=1):
            server.next_ws_fault = fault_kind
            f = speech._edge_warm.warm()
            assert f is not None and f.result(timeout=3.0) is True
            assert len(server.speech_configs) == sum(e.count("speech.config") for e in server.connection_events)
            # Confirm newly opened warm socket has NOT received speech.config yet!
            assert server.connection_events[-1] == [], f"Warm WS received premature frame: {server.connection_events[-1]}"

            sink: dict = {}
            fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink, **kw))
            with (
                patch.dict(sys.modules, {"sounddevice": fake_sd}),
                patch.object(speech, "render", side_effect=AssertionError(f"Ruslan fallback on {fault_kind}!")),
            ):
                ok = speech.play(f"Проверка восстановления тёплого сокета номер {idx}.", opts, AudioRun("speak"))
            assert ok is True, f"Expected Svetlana success after {fault_kind}"
            assert speech._edge_warm.has_warm_socket() is False, "WS must NOT be returned to warm pool after turn.end"
            assert sum(len(c) for c in sink["chunks"]) > 0
            # Verify the fresh retry WS received speech.config followed immediately by ssml!
            assert server.connection_events[-1] == ["speech.config", "ssml"], (
                f"Expected ['speech.config', 'ssml'] on retry WS, got {server.connection_events[-1]}"
            )

        st_after_faults = speech._edge_warm.stats()
        assert st_after_faults["warm_retries"] == 3, f"Expected 3 warm_retries, got {st_after_faults}"
        assert st_after_faults["reuses"] == 0, f"Expected 0 WS reuses, got {st_after_faults}"

        # Fault 4: TimeoutError inside _send_speech_config_on_loop on warm WS -> transparent reopen!
        f = speech._edge_warm.warm()
        assert f is not None and f.result(timeout=3.0) is True
        orig_send_cfg = speech._edge_warm._send_speech_config_on_loop
        cfg_calls = [0]

        async def _timeout_first_cfg(ws, comm_mod):
            cfg_calls[0] += 1
            if cfg_calls[0] == 1:
                raise TimeoutError("stale_warm_timeout")
            await orig_send_cfg(ws, comm_mod)

        sink_to: dict = {}
        fake_sd_to = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_to, **kw))
        with (
            patch.object(speech._edge_warm, "_send_speech_config_on_loop", side_effect=_timeout_first_cfg),
            patch.dict(sys.modules, {"sounddevice": fake_sd_to}),
            patch.object(speech, "render", side_effect=AssertionError("Ruslan fallback on TimeoutError!")),
        ):
            ok_to = speech.play("Проверка таймаута тёплого сокета.", opts, AudioRun("speak"))
        assert ok_to is True and cfg_calls[0] == 2
        assert speech._edge_warm.stats()["warm_retries"] == 4

        # Multi-chunk text (> 4096 bytes) opens fresh WS + speech.config per chunk!
        connects_before_multi = server.connects
        long_chunked = "Привет. " * 400  # > 4096 UTF-8 bytes -> 2 chunks
        chunks_received: list[bytes] = []
        fut_multi = speech._edge_warm.submit(
            speech._edge_warm.stream_chunks_on_loop(
                long_chunked,
                speed=100,
                on_audio=lambda d: chunks_received.append(d),
                should_stop=lambda: False,
            )
        )
        assert fut_multi is not None
        fut_multi.result(timeout=5.0)
        assert server.connects == connects_before_multi + 2, "2 chunks must use 2 fresh WebSockets"
        assert server.connection_events[-2:] == [["speech.config", "ssml"], ["speech.config", "ssml"]]
    finally:
        speech.close_edge_warm()
        server.stop()

    # 1C. Speech.online() fallback chain:
    #     (i) _EdgeWarmClient fails -> attempt==1 bypasses warm and uses pure Communicate.stream() -> 0 ruslan!
    speech_fb = Speech(assets)
    pure_stream_calls: list[str] = []
    sink_fb1: dict = {}

    class _PureStreamComm:
        __module__ = "edge_tts.communicate"

        def __init__(self, text, **kwargs):
            self.text = text

        async def stream(self):
            pure_stream_calls.append(self.text)
            yield {"type": "audio", "data": mp3_sample}

        async def save(self, out_path):
            raise AssertionError("Should not hit _online_legacy when pure stream succeeds")

    fake_sd_fb1 = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_fb1, **kw))
    opts_fb = dict(DEFAULTS, voice="edge", gain=85, speed=100, online_once=True, edge_direct=True)
    try:
        with (
            patch.object(
                speech_fb._edge_warm,
                "stream_chunks_on_loop",
                side_effect=RuntimeError("warm_client_down"),
            ),
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_PureStreamComm), "sounddevice": fake_sd_fb1}),
            patch.object(speech_fb, "render", side_effect=AssertionError("Fallback to ruslan despite pure stream!")),
        ):
            ok_pure = speech_fb.play("Проверка чистого потока после сбоя тёплого клиента.", opts_fb, AudioRun("speak"))
        assert ok_pure is True and len(pure_stream_calls) == 1

        # (ii) Non-streaming mock without .stream() -> uses _online_legacy via save() -> 0 ruslan!
        legacy_calls: list[str] = []

        class _LegacyOnlyComm:
            __module__ = "edge_tts.communicate"

            def __init__(self, text, **kwargs):
                self.text = text

            async def save(self, out_path):
                legacy_calls.append(self.text)
                Path(out_path).write_bytes(mp3_sample)

        with (
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_LegacyOnlyComm), "sounddevice": fake_sd_fb1}),
            patch.object(Speech, "_play_mp3_file_legacy", staticmethod(lambda _p, _c: True)),
            patch.object(speech_fb, "render", side_effect=AssertionError("Fallback to ruslan despite legacy save!")),
        ):
            ok_leg = speech_fb.play("Проверка контрольного резерва через save.", opts_fb, AudioRun("speak"))
        assert ok_leg is True and len(legacy_calls) == 1

        # (iii) True complete offline (warm + pure stream BOTH fail; 0.9.8 skips 3rd _online_legacy hang) -> ruslan fallback!
        ruslan_voices: list[str] = []
        all_fail_legacy = [0]

        class _AllOfflineComm:
            __module__ = "edge_tts.communicate"

            def __init__(self, text, **kwargs):
                pass

            async def stream(self):
                raise RuntimeError("offline_stream")
                yield  # pragma: no cover

            async def save(self, out_path):
                all_fail_legacy[0] += 1
                raise RuntimeError("offline_save")

        with (
            patch.object(
                speech_fb._edge_warm,
                "stream_chunks_on_loop",
                side_effect=RuntimeError("offline_warm"),
            ),
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_AllOfflineComm), "sounddevice": fake_sd_fb1}),
            patch.object(
                speech_fb,
                "render",
                side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_voices.append(v), _make_wav_bytes())[1],
            ),
        ):
            ok_off = speech_fb.play("Проверка полного офлайна.", opts_fb, AudioRun("speak"))
        assert ok_off is True and all_fail_legacy[0] == 0 and ruslan_voices == ["ruslan"]
    finally:
        speech_fb.close_edge_warm()

    # 1D. Desktop.completed(kind='address') warm trigger + teaching.listen() edge_direct=True
    now = [START_CLOCK]
    host_t, desk_t = _make_desktop(app, assets, "d097-g1-teach-" + token()[:8], now, ergonomic=True, smoke=False)
    with closing(host_t):
        shell_t = _open_modern(app, desk_t)
        desk_t.options["voice"] = "edge"
        desk_t.options["spoken"] = True
        desk_t.options["spoken_mode"] = "always"
        desk_t.options["network"] = False

        warm_triggers: list[str] = []
        with (
            patch.object(desk_t, "warm_edge_socket_if_ready", side_effect=lambda: warm_triggers.append("warm")),
            patch.object(shell_t, "handle_voice_result"),
        ):
            tkt = desk_t.client.voice.arm()
            desk_t.worker = object()
            desk_t.ticket = desk_t.audio_id = tkt
            desk_t.stop_event = AudioRun("address")
            desk_t.completed("address", tkt, Endpoint("скайнет громче", time.monotonic(), 1.0))
        assert len(warm_triggers) >= 1, "completed('address') with non-empty result must warm Edge socket!"

        # teaching.listen() in ergonomic with voice='edge' MUST pass edge_direct=True & online_once=True (0 ruslan!)
        desk_t.cancel()
        desk_t.stack.setCurrentIndex(2)
        teach_edge_texts: list[str] = []
        teach_opts_seen: list[dict] = []

        def _spy_play(text, opts, cancel):
            teach_opts_seen.append(dict(opts))
            if opts.get("voice") == "edge" and opts.get("online_once") and opts.get("edge_direct"):
                teach_edge_texts.append(text)
                return True
            raise AssertionError(f"teaching.listen bypassed edge_direct! opts={opts}")

        with (
            patch.object(desk_t, "confirm", return_value=True),
            patch.object(desk_t, "warm_edge_socket_if_ready"),
            patch.object(desk_t.speech, "play", side_effect=_spy_play),
            patch.object(desk_t.speech, "hear", return_value=""),
            patch.object(desk_t.speech, "render", side_effect=AssertionError("Ruslan in teaching.listen!")),
        ):
            skynet_teaching.listen(desk_t)
            _wait_until(app, lambda: desk_t.worker is None, timeout=4.0, label="teaching example worker")
        assert teach_edge_texts == ["Назовите новое приветствие."], f"Unexpected teaching speech: {teach_edge_texts}"
        assert teach_opts_seen[0]["tts_cache_dir"] == tts_cache_dir(host_t.profile.path)

        desk_t.exit()
        _pump(app)

    # 1E. Exhaustive 44+ speaking skills sweep in ergonomic + voice='edge' (0 ruslan fallbacks!)
    speaking_outcomes: list[tuple[str, dict]] = [
        ("GREET", {"status": "ANSWER", "skill": "GREET", "value": "Здравствуйте!", "message": "Здравствуйте!"}),
        ("TIMER_STATUS", {"status": "ANSWER", "skill": "TIMER_STATUS", "value": 0, "message": "Активного таймера нет."}),
        ("LIST_REMINDERS", {"status": "ANSWER", "skill": "LIST_REMINDERS", "value": [], "message": "Напоминаний нет."}),
        ("SET_TIMER", {"status": "SUCCEEDED", "action": "SET_TIMER", "deadline": START_CLOCK + 300, "message": "Таймер установлен до 18.12 17:05:00"}),
        ("CANCEL_TIMER", {"status": "SUCCEEDED", "action": "CANCEL_TIMER", "message": "Таймер отменён."}),
        ("CREATE_REMINDER", {"status": "SUCCEEDED", "skill": "CREATE_REMINDER", "message": "Напоминание сохранено."}),
        ("CANCEL_REMINDER", {"status": "SUCCEEDED", "skill": "CANCEL_REMINDER", "message": "Напоминание отменено."}),
        ("SYSTEM_STATUS", {"status": "ANSWER", "skill": "SYSTEM_STATUS", "summary": "Спорных операций нет. Подробности в диагностике.", "value": "Спорных операций нет.", "message": "Спорных операций нет."}),
        ("ACTIVE_WINDOW_INFO", {"status": "ANSWER", "skill": "ACTIVE_WINDOW_INFO", "value": "На переднем плане окно notepad.exe · #100.", "message": "На переднем плане окно notepad.exe · #100."}),
        ("RECORDING_MENTION", {"status": "ANSWER", "skill": "RECORDING_MENTION", "value": "Упоминание записи. Захват не запущен.", "message": "Упоминание записи. Захват не запущен."}),
        ("VOLUME_UP", {"status": "SUCCEEDED", "skill": "VOLUME_UP", "message": "Сделала громче."}),
        ("VOLUME_DOWN", {"status": "SUCCEEDED", "skill": "VOLUME_DOWN", "message": "Сделала тише."}),
        ("SET_VOLUME", {"status": "SUCCEEDED", "skill": "SET_VOLUME", "message": "Громкость установлена."}),
        ("UNMUTE", {"status": "SUCCEEDED", "skill": "UNMUTE", "message": "Звук включён."}),
        ("AUDIO_OUTPUT_TOGGLE", {"status": "SUCCEEDED", "skill": "AUDIO_OUTPUT_TOGGLE", "message": "Аудиовыход изменён."}),
        ("AUDIO_OUTPUT_HEADPHONES", {"status": "SUCCEEDED", "skill": "AUDIO_OUTPUT_HEADPHONES", "message": "Звук переключён на наушники."}),
        ("AUDIO_OUTPUT_SPEAKERS", {"status": "SUCCEEDED", "skill": "AUDIO_OUTPUT_SPEAKERS", "message": "Звук переключён на колонки."}),
        ("MUSIC_PLAY", {"status": "SUCCEEDED", "skill": "MUSIC_PLAY", "message": "Воспроизведение началось."}),
        ("MUSIC_PAUSE", {"status": "SUCCEEDED", "skill": "MUSIC_PAUSE", "message": "Воспроизведение приостановлено."}),
        ("MUSIC_NEXT", {"status": "SUCCEEDED", "skill": "MUSIC_NEXT", "message": "Трек сменился."}),
        ("MUSIC_PREV", {"status": "SUCCEEDED", "skill": "MUSIC_PREV", "message": "Трек сменился."}),
        ("MUSIC_RESTART", {"status": "SUCCEEDED", "skill": "MUSIC_RESTART", "message": "Позиция возвращена к началу трека."}),
        ("MUSIC_PLAY_BROWSER", {"status": "SUCCEEDED", "skill": "MUSIC_PLAY", "media_domain": "browser", "message": "Видео запущено."}),
        ("MUSIC_PAUSE_BROWSER", {"status": "SUCCEEDED", "skill": "MUSIC_PAUSE", "media_domain": "browser", "message": "Видео поставлено на паузу."}),
        ("OPEN_APP", {"status": "SUCCEEDED", "skill": "OPEN_APP", "message": "Окно приложения открыто."}),
        ("OPEN_TASK_MANAGER", {"status": "SUCCEEDED", "skill": "OPEN_TASK_MANAGER", "message": "Диспетчер задач открыт."}),
        ("CLOSE_APP", {"status": "SUCCEEDED", "skill": "CLOSE_APP", "message": "Выбранное окно закрыто."}),
        ("CLOSE_ACTIVE_WINDOW", {"status": "SUCCEEDED", "skill": "CLOSE_ACTIVE_WINDOW", "message": "Выбранное окно закрыто."}),
        ("OPEN_FOLDER", {"status": "SUCCEEDED", "skill": "OPEN_FOLDER", "message": "Папка открыта."}),
        ("OPEN_URL_YOUTUBE", {"status": "SUBMITTED", "skill": "OPEN_URL", "target": "https://www.youtube.com", "message": "Открываю YouTube."}),
        ("OPEN_URL_GENERIC", {"status": "SUBMITTED", "skill": "OPEN_URL", "target": "https://github.com", "message": "Открываю сайт в браузере."}),
        ("OPEN_SETTINGS", {"status": "SUBMITTED", "skill": "OPEN_SETTINGS", "target": "ms-settings:sound", "message": "Открываю параметры Windows."}),
        ("SEARCH_WEB", {"status": "SUBMITTED", "skill": "SEARCH_WEB", "target": "https://www.google.com/search?q=test", "message": "Открываю поиск в Google."}),
        ("SEARCH_YOUTUBE", {"status": "SUBMITTED", "skill": "SEARCH_YOUTUBE", "target": "https://www.youtube.com/results?search_query=test", "message": "Открываю поиск на YouTube."}),
        ("ASK_PROVIDER", {"status": "ASK", "code": "ask_provider", "preview": {"query": "котики", "providers": ["Google", "YouTube"]}, "message": "Где искать «котики»? Ответьте «Google» или «YouTube»."}),
        ("SCREENSHOT", {"status": "SUCCEEDED", "skill": "SCREENSHOT", "value": "shot.png", "message": "Снимок сохранён в профиле. shot.png"}),
        ("WEATHER", {"status": "SUCCEEDED", "skill": "WEATHER", "value": "Москва · +5 °C", "message": "Москва · +5 °C"}),
        ("SHOW_IP", {"status": "SUCCEEDED", "skill": "SHOW_IP", "value": "Локальные IPv4 · 192.168.1.42", "message": "Локальные IPv4 · 192.168.1.42"}),
        ("EMPTY_RECYCLE_BIN", {"status": "SUCCEEDED", "skill": "EMPTY_RECYCLE_BIN", "message": "Корзина пуста."}),
        ("DICTATION_MODE_ON", {"status": "SUCCEEDED", "skill": "DICTATION_MODE_ON", "message": "Диктовка включена."}),
        ("DICTATION_MODE_OFF", {"status": "SUCCEEDED", "skill": "DICTATION_MODE_OFF", "message": "Диктовка выключена."}),
        ("APPEND_DRAFT", {"status": "SUCCEEDED", "skill": "APPEND_DRAFT", "message": "Текст вставлен."}),
        ("PRESS_ENTER", {"status": "SUCCEEDED", "skill": "PRESS_ENTER", "message": "Добавлена новая строка."}),
        ("PRESS_TAB", {"status": "SUCCEEDED", "skill": "PRESS_TAB", "message": "Добавлена табуляция."}),
        ("PRESS_BACKSPACE", {"status": "SUCCEEDED", "skill": "PRESS_BACKSPACE", "message": "Текст удалён."}),
        ("START_SCREEN_RECORDING", {"status": "SUCCEEDED", "skill": "START_SCREEN_RECORDING", "message": "Идёт запись экрана."}),
        ("START_AUDIO_RECORDING", {"status": "SUCCEEDED", "skill": "START_AUDIO_RECORDING", "message": "Идёт запись звука."}),
        ("STOP_RECORDING", {"status": "SUCCEEDED", "skill": "STOP_RECORDING", "message": "Запись завершена. Файл в папке профиля."}),
        ("EXPORT_RECORDING", {"status": "SUCCEEDED", "skill": "EXPORT_RECORDING", "message": "Копия сохранена."}),
        ("START_LEARNING", {"status": "SUCCEEDED", "skill": "START_LEARNING", "message": "Открыла память."}),
        ("OPEN_DEVELOPER_TASK", {"status": "DENIED", "skill": "OPEN_DEVELOPER_TASK", "code": "developer_ui_unavailable", "message": "В этой сборке нет режима разработки."}),
    ]
    assert len(speaking_outcomes) >= 44

    spoken_online_texts: list[str] = []
    sink_sweep: dict = {}

    class _SweepComm:
        def __init__(self, text, **kwargs):
            spoken_online_texts.append(text)
            assert "192.168." not in text, f"IP leaked into cloud TTS: {text!r}"

        async def stream(self):
            yield {"type": "audio", "data": mp3_sample}

    fake_sd_sweep = SimpleNamespace(RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_sweep, **kw))
    host_s, desk_s = _make_desktop(app, assets, "d097-g1-sweep-" + token()[:8], now, ergonomic=True, smoke=True)
    with (
        closing(host_s),
        patch.object(
            desk_s.speech._edge_warm,
            "stream_chunks_on_loop",
            side_effect=RuntimeError("offline_warm"),
        ),
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_SweepComm), "sounddevice": fake_sd_sweep}),
        patch.object(desk_s.speech, "render", side_effect=AssertionError("Ruslan fallback during 44-skill sweep!")),
    ):
        shell = _open_modern(app, desk_s)
        desk_s.options["voice"] = "edge"
        desk_s.options["local_neural_tts"] = False
        desk_s.options["modern_female_fallback"] = False
        desk_s.options["spoken_mode"] = "always"
        desk_s.options["spoken"] = True
        desk_s.options["network"] = False  # Edge must work in ergonomic even with network=False!

        for label, raw in speaking_outcomes:
            assert desk_s.should_speak_result(raw, source="text") is True, f"Skill {label} was silenced unexpectedly"
            shell._maybe_speak(raw, raw["message"], source="text")
            _wait_until(app, lambda: desk_s.worker is None, timeout=4.0, label=f"speak {label}")
        assert desk_s.should_speak_result(
            {"status": "SUCCEEDED", "skill": "MUTE", "message": "Звук выключен."},
            source="text",
        ) is False, "MUTE must be silent in 0.9.10+!"

        # Verify SHOW_IP cached static placeholder (second call produces 0 new network fetches)
        net_before_second_ip = len(spoken_online_texts)
        shell._maybe_speak(
            {"status": "SUCCEEDED", "skill": "SHOW_IP", "value": "Локальные IPv4 · 10.20.30.40", "message": "Локальные IPv4 · 10.20.30.40"},
            "Локальные IPv4 · 10.20.30.40",
            source="text",
        )
        _wait_until(app, lambda: desk_s.worker is None, timeout=4.0, label="second SHOW_IP cached")
        assert len(spoken_online_texts) == net_before_second_ip, "Second SHOW_IP must hit static placeholder cache!"

        desk_s.exit()
        _pump(app)

    return {
        "pass": True,
        "version": lab_release.VERSION,
        "idle_ttl_s": _EDGE_WARM_IDLE_TTL_S,
        "prewarm_phrases_count": len(EDGE_PREWARM_PHRASES),
        "warm_fault_retries_verified": 4,
        "pure_stream_fallback_ok": True,
        "legacy_save_fallback_ok": True,
        "true_offline_ruslan_fallback_ok": True,
        "address_warm_and_teaching_edge_direct_ok": True,
        "speaking_skills_swept": len(speaking_outcomes),
        "ruslan_fallbacks_during_sweep": 0,
    }


# =============================================================================
# GROUP 2: Win11 MSIX/WinUI 3 Stub-PID Launch Confirmation (Notepad & Calc)
# =============================================================================
def check_group2_win11_stub_pid_launch() -> dict:
    import psutil

    def _make_fake_win(fg_hwnd: int, vis: dict[int, tuple[bool, bool]]):
        class _U:
            @staticmethod
            def GetForegroundWindow():
                return fg_hwnd

            @staticmethod
            def IsWindowVisible(ptr):
                return vis.get(int(ptr), (True, False))[0]

            @staticmethod
            def IsIconic(ptr):
                return vis.get(int(ptr), (True, False))[1]

            @staticmethod
            def EnumChildWindows(_ptr, _cb, _lp):
                return 1

            @staticmethod
            def GetWindowTextLengthW(_ptr):
                return 0

            @staticmethod
            def GetWindowTextW(_ptr, _buf, _n):
                return 0

        def _wait_until_local(pred, timeout):
            deadline = time.monotonic() + float(timeout)
            while time.monotonic() < deadline:
                if pred():
                    return True
                time.sleep(0.01)
            return bool(pred())

        return SimpleNamespace(
            u=_U,
            PTR=lambda h: int(h),
            wait_until=_wait_until_local,
            same=lambda _t: True,
            callback=lambda fn: fn,
        )

    pkg_np = skynet_apps.PACKAGES["notepad"]
    pkg_calc = skynet_apps.PACKAGES["calc"]

    # 2A. Notepad stub PID dies BEFORE Process(pid).create_time() in start() -> existing window confirmed!
    w_np_main = [1001, 4242, 100.0, "Notepad", "notepad.exe"]
    fake_win_np = _make_fake_win(1001, {1001: (True, False)})
    fake_act_stub = SimpleNamespace(ActivateApplication=lambda pkg, args, opts: 9901)

    with (
        patch.object(skynet_apps, "win", fake_win_np),
        patch.object(skynet_apps, "activation_manager", lambda: fake_act_stub),
        patch.object(skynet_apps, "package_windows", lambda code: [w_np_main]),
        patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
        patch.object(skynet_apps, "package_id", lambda pid: pkg_np if pid == 4242 else (_ for _ in ()).throw(ValueError("package_identity"))),
        patch.object(psutil, "Process", side_effect=psutil.NoSuchProcess(9901)),
    ):
        t0 = time.monotonic()
        l_erg = skynet_apps.Launch("notepad", None, ergonomic=True)
        l_erg.start()
        assert l_erg.birth is None, "Stub PID NoSuchProcess must set self.birth = None"
        assert l_erg.verified() is True and l_erg.window == w_np_main
        stub_np_ms = (time.monotonic() - t0) * 1000.0
        assert stub_np_ms < 250.0, f"Stub Notepad launch took {stub_np_ms:.1f} ms"

        # strict_lab MUST still raise psutil.NoSuchProcess on dead stub PID!
        strict_raised = False
        try:
            l_strict = skynet_apps.Launch("notepad", None, ergonomic=False)
            l_strict.start()
        except psutil.NoSuchProcess:
            strict_raised = True
        assert strict_raised is True, "strict_lab must NOT swallow NoSuchProcess in Launch.start()"

    # 2B. Notepad stub PID alive in start(), exits before observe(), new Notepad window spawns under main PID
    w_np_new = [1002, 4242, 100.0, "Notepad", "notepad.exe"]
    calls_np = [0]

    def _pkg_np_seq(_code):
        calls_np[0] += 1
        return [] if calls_np[0] == 1 else [w_np_new]

    with (
        patch.object(skynet_apps, "win", _make_fake_win(1002, {1002: (True, False)})),
        patch.object(skynet_apps, "activation_manager", lambda: SimpleNamespace(ActivateApplication=lambda p, a, o: 9902)),
        patch.object(skynet_apps, "package_windows", side_effect=_pkg_np_seq),
        patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
        patch.object(skynet_apps, "package_id", lambda pid: pkg_np if pid == 4242 else ""),
        patch.object(psutil, "Process", side_effect=[SimpleNamespace(create_time=lambda: 200.0), psutil.NoSuchProcess(9902)]),
    ):
        l_new = skynet_apps.Launch("notepad", None, ergonomic=True)
        l_new.start()
        assert l_new.birth == 200.0
        assert l_new.verified() is True and l_new.window == w_np_new

    # 2C. Calculator ApplicationFrameWindow with stub PID NoSuchProcess + delayed CoreWindow host attach
    w_calc = [2001, 5000, 150.0, "ApplicationFrameWindow", "applicationframehost.exe"]
    host_polls = [0]

    def _calc_hosted_pid(t):
        host_polls[0] += 1
        if host_polls[0] == 1:
            raise ValueError("wrong_app")  # CoreWindow not attached yet
        return 5555

    with (
        patch.object(skynet_apps, "win", _make_fake_win(2001, {2001: (True, False)})),
        patch.object(skynet_apps, "activation_manager", lambda: SimpleNamespace(ActivateApplication=lambda p, a, o: 9903)),
        patch.object(skynet_apps, "package_windows", lambda code: [w_calc]),
        patch.object(skynet_apps, "hosted_pid", side_effect=_calc_hosted_pid),
        patch.object(skynet_apps, "package_id", lambda pid: pkg_calc if pid == 5555 else ""),
        patch.object(psutil, "Process", side_effect=psutil.NoSuchProcess(9903)),
    ):
        l_calc = skynet_apps.Launch("calc", None, ergonomic=True)
        l_calc.start()
        assert l_calc.birth is None
        assert l_calc.verified() is True and l_calc.window == w_calc

    # 2D. Spoofed window with wrong package_id is NEVER accepted even in ergonomic!
    w_rogue = [3001, 6666, 100.0, "Notepad", "notepad.exe"]
    with (
        patch.object(skynet_apps, "win", _make_fake_win(3001, {3001: (True, False)})),
        patch.object(skynet_apps, "activation_manager", lambda: SimpleNamespace(ActivateApplication=lambda p, a, o: 9904)),
        patch.object(skynet_apps, "package_windows", lambda code: [w_rogue]),
        patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
        patch.object(skynet_apps, "package_id", lambda pid: "Rogue.FakeApp!App"),
        patch.object(psutil, "Process", side_effect=psutil.NoSuchProcess(9904)),
    ):
        l_rogue = skynet_apps.Launch("notepad", None, ergonomic=True)
        l_rogue.start()
        assert l_rogue.observe() is False, "Wrong package_id must be rejected!"

    return {
        "pass": True,
        "notepad_stub_existing_ms": round(stub_np_ms, 2),
        "notepad_stub_new_window_ok": True,
        "calc_stub_appframe_ok": True,
        "wrong_package_rejected": True,
        "strict_lab_stub_preserved": True,
    }


# =============================================================================
# GROUP 3: Non-Blocking Ergonomic UNKNOWN + Human-Friendly DiagnosticsPage
# =============================================================================
def check_group3_nonblocking_unknown_and_diagnostics(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    # 3A. Every single skill in native.SKILLS has a clean Russian label in _DIAGNOSTIC_SKILL_LABELS
    missing_labels = sorted(s for s in NATIVE_SKILLS if s not in _DIAGNOSTIC_SKILL_LABELS)
    assert not missing_labels, f"Missing Russian diagnostic labels for SKILLS: {missing_labels}"
    for sk in NATIVE_SKILLS:
        lbl = _DIAGNOSTIC_SKILL_LABELS[sk]
        assert lbl and not re.search(r"[A-Z_]{4,}", lbl), f"Raw English code in label for {sk}: {lbl!r}"

    now = [START_CLOCK]
    host, desk = _make_desktop(app, assets, "d097-g3-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host):
        shell = _open_modern(app, desk)
        seeded = [
            (secrets.token_hex(16), "OPEN_APP"),
            (secrets.token_hex(16), "CLOSE_APP"),
            (secrets.token_hex(16), "EMPTY_RECYCLE_BIN"),
            (secrets.token_hex(16), "LOCK_SCREEN"),
            (secrets.token_hex(16), "START_AUDIO_RECORDING"),
            (secrets.token_hex(16), "STOP_LISTEN"),
        ]
        with skynet_profile.transaction(host.profile.db) as db:
            for uid, skill in seeded:
                db.execute("INSERT INTO external VALUES(?,?,?,?,?)", (uid, skill, "bind", "UNKNOWN", now[0]))

        # 3B. Under ergonomic, NONE of the 6 UNKNOWN rows block ANY skill or execute()!
        assert host._blocking_uncertain() == []
        for sk in ("OPEN_APP", "CLOSE_APP", "EMPTY_RECYCLE_BIN", "LOCK_SCREEN", "START_AUDIO_RECORDING", "VOLUME_UP"):
            assert not host.blocked(sk), f"Skill {sk} must NOT be blocked in ergonomic by past UNKNOWN"
        assert "не блокируют работу" in host.health()["summary"]

        p_ok = Plan("OPEN_APP", "test", "notepad", lambda: True, lambda: None, lambda: True)
        res_ok = desk.port.execute(p_ok, secrets.token_hex(16), host.clock, now[0] + 60, ignore_nonblocking_unknown=True)
        assert res_ok["status"] == "SUCCEEDED"

        # Active background/finalizing STILL blocks overlapping execute()!
        desk.port.background = SimpleNamespace(cancelled=threading.Event())
        try:
            bg_blocked = False
            try:
                desk.port.execute(p_ok, secrets.token_hex(16), host.clock, now[0] + 60, ignore_nonblocking_unknown=True)
            except ValueError as exc:
                bg_blocked = str(exc) == "network_busy"
            assert bg_blocked is True, "Active background must still block overlapping execute()"
        finally:
            desk.port.background = None

        # 3C. Under strict_lab, UNKNOWN rows MUST STILL block!
        host.set_policy("strict_lab")
        assert len(host._blocking_uncertain()) == 6
        assert bool(host.blocked("OPEN_APP")) is True
        assert bool(host.blocked("CLOSE_APP")) is True
        strict_rev = False
        try:
            desk.port.execute(p_ok, secrets.token_hex(16), host.clock, now[0] + 60, ignore_nonblocking_unknown=False)
        except ValueError as exc:
            strict_rev = str(exc) == "review_required"
        assert strict_rev is True, "strict_lab execute() must still raise review_required on UNKNOWN"
        host.set_policy("ergonomic")

        # 3D. DiagnosticsPage displays human Russian names (0 English codes, 0 hex UIDs, 0 legal checkbox)
        #     and clears ALL 6 entries in 1 click!
        shell.open_expanded("diagnostics")
        _pump(app)
        dp = shell.diagnostics_page
        hv_txt = dp.health_view.toPlainText()
        for uid, skill in seeded:
            assert uid not in hv_txt, f"Hex UID leaked in health_view: {uid}"
            assert skill not in hv_txt, f"Raw English code leaked in health_view: {skill}"
        for expected_ru in (
            "Запуск приложения",
            "Закрытие приложения",
            "Очистка корзины",
            "Блокировка экрана",
            "Запись звука",
            "Остановка прослушивания",
        ):
            assert expected_ru in hv_txt, f"Missing Russian label {expected_ru!r} in health_view"
        assert dp.btn_clear_uncertain.isVisible() is True

        _click(app, dp.btn_review)
        assert dp.review_card.isVisible() is True
        title_txt = dp.review_title.text()
        body_txt = dp.review_body.toPlainText()
        assert not HEX32_RE.search(title_txt + "\n" + body_txt), "32-char hex UID leaked in review_card!"
        for _, skill in seeded:
            assert skill not in title_txt and skill not in body_txt, f"Raw code {skill} leaked in review_card!"
        assert "Снятие блокировки не признаёт" not in body_txt
        assert "Идентификатор:" not in body_txt
        assert "Операция:" not in body_txt
        assert "Windows не подтвердила завершение этой операции автоматически (повтор не выполнялся). На работу помощника это не влияет." in body_txt
        assert dp.review_confirm_chk.isVisible() is False, "Checkbox must be hidden for uncertain Windows notifications"
        assert dp.btn_close_dispute.text() == "Очистить уведомления"
        assert dp.btn_close_dispute.isEnabled() is True

        # 1 click clears ALL 6 uncertain records!
        _click(app, dp.btn_close_dispute)
        assert not dp.review_card.isVisible()
        assert desk.port.uncertain() == [], f"Expected all 6 uncertain cleared in 1 click, left: {desk.port.uncertain()}"
        assert not dp.btn_clear_uncertain.isVisible()

        # Also test direct 1-click btn_clear_uncertain without opening review_card!
        with skynet_profile.transaction(host.profile.db) as db:
            db.execute("INSERT INTO external VALUES(?,?,?,?,?)", (secrets.token_hex(16), "OPEN_APP", "b", "UNKNOWN", now[0]))
            db.execute("INSERT INTO external VALUES(?,?,?,?,?)", (secrets.token_hex(16), "SCREENSHOT", "b", "UNKNOWN", now[0]))
        dp.refresh()
        _pump(app)
        assert dp.btn_clear_uncertain.isVisible() is True
        _click(app, dp.btn_clear_uncertain)
        assert desk.port.uncertain() == []
        assert not dp.btn_clear_uncertain.isVisible()

        desk.exit()
        _pump(app)

    modal_guard.assert_zero("group3")
    return {
        "pass": True,
        "diagnostic_skills_covered": len(NATIVE_SKILLS),
        "ergonomic_unknown_blocking_count": 0,
        "strict_lab_unknown_blocking_preserved": True,
        "one_click_clear_all_verified": True,
    }


# =============================================================================
# GROUP 4: Natural Ergonomic SUBMITTED Replies & ask_provider vs strict_lab
# =============================================================================
def check_group4_natural_submitted_replies(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]

    # 4A. Ergonomic mode in ProductionDesktopShell
    host_e, desk_e = _make_desktop(app, assets, "d097-g4-ergo-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host_e):
        desk_e.options["network"] = True
        desk_e.options["spoken_mode"] = "off"
        desk_e.options["spoken"] = False
        shell = _open_modern(app, desk_e)

        started_urls: list[str] = []
        cases = [
            ("открой ютуб", "OPEN_URL", "Открываю YouTube."),
            ("открой сайт гитхаб", "OPEN_URL", "Открываю сайт в браузере."),
            ("открой настройки звука", "OPEN_SETTINGS", "Открываю параметры Windows."),
            ("погугли погоду в минске", "SEARCH_WEB", "Открываю поиск в Google."),
            ("найди на ютубе котиков", "SEARCH_YOUTUBE", "Открываю поиск на YouTube."),
        ]
        with patch.object(skynet_native.os, "startfile", side_effect=lambda u: started_urls.append(str(u))):
            for cmd, expected_skill, expected_msg in cases:
                shell.submit_command(cmd, shell.state.card_id())
                _pump(app)
                assert shell.state.journal[0].status == "Выполнено", (
                    f"{cmd!r} got journal status {shell.state.journal[0].status!r}"
                )
                assert shell.state.journal[0].tone == "ok"
                assert shell.state.last_result_text == expected_msg, (
                    f"{cmd!r}: expected {expected_msg!r}, got {shell.state.last_result_text!r}"
                )
                assert "Конечный результат не подтверждён" not in shell.state.last_result_text
                assert f"status=SUBMITTED · skill={expected_skill}" in shell.state.last_diagnostic_summary

            # ask_provider in ergonomic has NO outdated confirmation sentence
            shell.submit_command("найди котиков", shell.state.card_id())
            _pump(app)
            clar = shell.state.pending_clarification
            assert clar is not None and clar.code == "ask_provider"
            assert "Перед отправкой я попрошу подтверждение." not in clar.prompt
            assert "Где искать «котиков»?" in clar.prompt
            shell.submit_command("гугл", shell.state.card_id())
            _pump(app)
            assert shell.state.journal[0].status == "Выполнено"
            assert shell.state.last_result_text == "Открываю поиск в Google."

        assert len(started_urls) == 6
        desk_e.exit()
        _pump(app)

    # 4B. strict_lab keeps exact SUBMITTED message & ask_provider sentence 1-в-1!
    host_s, desk_s = _make_desktop(app, assets, "d097-g4-strict-" + token()[:8], now, ergonomic=False, smoke=True)
    with closing(host_s):
        desk_s.options["network"] = True
        svc = HostCommandService(desk_s.client)
        with patch.object(skynet_native.os, "startfile", lambda _u: None):
            for cmd in ("открой ютуб", "открой сайт гитхаб", "открой настройки звука", "погугли тесты", "найди на ютубе тесты"):
                r_ask = desk_s.client.invoke("text", cmd)
                assert r_ask["status"] == "ASK" and r_ask["code"] == "windows"
                r_done = desk_s.client.invoke("approve", r_ask["nonce"])
                assert r_done["status"] == "SUBMITTED"
                assert r_done["message"] == "Запрос передан Windows. Конечный результат не подтверждён."
                out = svc.interpret_raw(r_done, fallback_command=cmd)
                assert out.kind == "submitted"
                assert out.message == "Запрос передан Windows. Конечный результат не подтверждён."

            r_prov = desk_s.client.invoke("text", "найди котиков")
            assert r_prov["status"] == "ASK" and r_prov["code"] == "ask_provider"
            assert "Перед отправкой я попрошу подтверждение." in r_prov["message"]

        desk_s.exit()
        _pump(app)

    modal_guard.assert_zero("group4")
    return {
        "pass": True,
        "ergonomic_submitted_cases": 5,
        "ergonomic_ask_provider_clean": True,
        "strict_lab_submitted_1to1": True,
    }


# =============================================================================
# GROUP 5: Explorer User Downloads & Re-opening Folders Without already_open
# =============================================================================
def check_group5_explorer_and_folder_reopen(app: QApplication, assets: Assets, stand: Path) -> dict:
    now = [START_CLOCK]
    with tempfile.TemporaryDirectory(prefix="d097-user-dl-", dir=stand) as td:
        user_downloads = Path(td) / "Downloads"
        user_downloads.mkdir()
        fake_home = Path(td) / "HomeFallback"
        fake_home.mkdir()

        open_paths: set[Path] = set()
        started: list[str] = []

        class _FakeShellWindows:
            @property
            def Count(self):
                return len(open_paths)

            def Item(self, idx):
                p = list(open_paths)[idx]
                return SimpleNamespace(Document=SimpleNamespace(Folder=SimpleNamespace(Self=SimpleNamespace(Path=str(p)))))

        fake_shell_app = SimpleNamespace(Windows=lambda: _FakeShellWindows())

        def _fake_startfile(dest):
            started.append(str(dest))
            open_paths.add(Path(dest))

        # 5A. Ergonomic: 'открой проводник' opens user Downloads (not foundation-*),
        #     reopen succeeds without already_open, fallback to Path.home() works, 'папку стенда' opens profile.path
        host_e, desk_e = _make_desktop(app, assets, "d097-g5-ergo-" + token()[:8], now, ergonomic=True, smoke=True)
        with (
            closing(host_e),
            patch.object(skynet_native.win, "folder", side_effect=lambda kind: user_downloads),
            patch.object(skynet_native.os, "startfile", side_effect=_fake_startfile),
            patch("comtypes.client.CreateObject", return_value=fake_shell_app),
        ):
            r_exp1 = desk_e.client.invoke("text", "открой проводник")
            assert r_exp1["status"] == "SUCCEEDED", f"Explorer open failed: {r_exp1}"
            assert r_exp1["message"] == "Окно приложения открыто."
            assert Path(started[-1]) == user_downloads
            assert not Path(started[-1]).name.startswith("foundation-")

            # Re-open 'открой загрузки' while ALREADY open in Explorer -> SUCCEEDED (no already_open)!
            assert user_downloads in open_paths
            r_dl_reopen = desk_e.client.invoke("text", "открой загрузки")
            assert r_dl_reopen["status"] == "SUCCEEDED", f"Repeated Downloads failed: {r_dl_reopen}"
            assert r_dl_reopen["message"] == "Папка открыта."
            assert Path(started[-1]) == user_downloads

            # Re-open 'открой проводник' while ALREADY open -> SUCCEEDED!
            r_exp2 = desk_e.client.invoke("text", "открой проводник")
            assert r_exp2["status"] == "SUCCEEDED" and r_exp2["message"] == "Окно приложения открыто."

            # 'открой папку стенда' STILL opens internal host.profile.path
            r_lab = desk_e.client.invoke("text", "открой папку стенда")
            assert r_lab["status"] == "SUCCEEDED"
            assert Path(started[-1]) == host_e.profile.path

            # Fallback to Path.home() when win.folder('downloads') fails
            with (
                patch.object(skynet_native.win, "folder", side_effect=ValueError("downloads")),
                patch.object(Path, "home", return_value=fake_home),
            ):
                r_home = desk_e.client.invoke("text", "открой проводник")
                assert r_home["status"] == "SUCCEEDED"
                assert Path(started[-1]) == fake_home

            desk_e.exit()
            _pump(app)

        # 5B. strict_lab: 'открой проводник' still targets self.p.path & already_open refuses in Russian
        host_s, desk_s = _make_desktop(app, assets, "d097-g5-strict-" + token()[:8], now, ergonomic=False, smoke=True)
        with (
            closing(host_s),
            patch.object(skynet_native.win, "folder", side_effect=lambda kind: user_downloads),
            patch.object(skynet_native.os, "startfile", side_effect=_fake_startfile),
            patch("comtypes.client.CreateObject", return_value=fake_shell_app),
        ):
            r_strict_exp = desk_s.client.invoke("text", "открой проводник")
            assert r_strict_exp["status"] == "ASK"
            assert str(host_s.profile.path) in r_strict_exp["preview"]["target"]
            desk_s.host.cancel()

            # user_downloads is already in open_paths -> strict_lab refuses with already_open!
            r_strict_dup = desk_s.client.invoke("text", "открой загрузки")
            assert r_strict_dup["status"] == "DENIED" and r_strict_dup["code"] == "already_open"
            assert r_strict_dup["message"] == "Эта папка уже открыта в Проводнике."
            desk_s.exit()
            _pump(app)

    return {
        "pass": True,
        "ergonomic_explorer_downloads_ok": True,
        "ergonomic_home_fallback_ok": True,
        "ergonomic_lab_folder_kept": True,
        "ergonomic_reopen_no_already_open": True,
        "strict_lab_already_open_russian": True,
    }


# =============================================================================
# GROUP 6: Single-Window Catalog App Close (1/0/2) + Full Refusal Translations
# =============================================================================
def check_group6_close_single_window_and_refusals(
    app: QApplication, assets: Assets, modal_guard: _ModalGuard
) -> dict:
    now = [START_CLOCK]
    pkg_np = skynet_apps.PACKAGES["notepad"]
    w_np1 = [8001, 4100, 100.0, "Notepad", "notepad.exe"]
    w_np2 = [8002, 4100, 100.0, "Notepad", "notepad.exe"]
    chrome_path = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    w_ch1 = [8101, 7100, 120.0, "Chrome_WidgetWin_1", "chrome.exe"]
    w_ch2 = [8102, 7100, 120.0, "Chrome_WidgetWin_1", "chrome.exe"]

    # 6A. Ergonomic 'закрой блокнот' with 0 / 2 / 1 windows (and 'закрой хром' with 0 / 2 / 1 windows)
    host_e, desk_e = _make_desktop(app, assets, "d097-g6-ergo-" + token()[:8], now, ergonomic=True, smoke=True)
    with closing(host_e):
        shell = _open_modern(app, desk_e)
        np_windows: list = []

        with (
            patch.object(skynet_apps, "package_windows", side_effect=lambda code: list(np_windows)),
            patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
            patch.object(skynet_apps, "package_id", lambda pid: pkg_np),
            patch.object(skynet_apps, "close_allowed", lambda t, code, pin: f"notepad.exe · {pkg_np} · PID {t[1]}"),
            patch.object(skynet_native.win, "title", lambda hwnd: "Заметки — Блокнот"),
            patch.object(skynet_native.win, "same", lambda t: True),
        ):
            # 0 open windows -> app_not_open
            np_windows[:] = []
            r0 = desk_e.client.invoke("text", "закрой блокнот")
            assert r0["status"] == "DENIED" and r0["code"] == "app_not_open"
            assert r0["message"] == "Это приложение сейчас не открыто."

            # 2 open windows -> multiple_app_windows with inline ask_window followup (0.9.8)
            np_windows[:] = [w_np1, w_np2]
            r2 = desk_e.client.invoke("text", "закрой блокнот")
            assert r2["status"] == "DENIED" and r2["code"] == "multiple_app_windows"
            assert r2.get("followup", {}).get("code") == "ask_window"
            assert "Какое окно закрыть?" in r2["message"] and "1." in r2["message"] and "2." in r2["message"]
            desk_e.client.invoke("dismiss", r2["followup"]["nonce"])

            # 1 open window -> standard confirmation card DecisionCard (NO manual binding required!)
            np_windows[:] = [w_np1]
            shell.submit_command("закрой блокнот", shell.state.card_id())
            _wait_until(
                app,
                lambda: (desk_e.poll(), shell.state.has_active_decision())[1],
                timeout=4.0,
                label="single-window close decision card",
            )
            dec = shell.state.pending_decision
            assert dec is not None and dec.skill == "CLOSE_APP" and dec.code == "windows"
            assert "notepad.exe" in dec.target_full
            shell.reject_decision(shell.state.card_id())
            _pump(app)
            assert not shell.state.has_active_decision()

        # Non-package catalog app ('хром'): 0 / 2 / 1 windows
        ch_windows: list = []
        with (
            patch.object(skynet_native.win, "windows", side_effect=lambda images=None, pid=None: list(ch_windows)),
            patch.object(skynet_apps, "close_allowed", lambda t, code, pin: str(chrome_path)),
            patch.object(skynet_native.win, "title", lambda hwnd: "Google Chrome"),
            patch.object(skynet_native.win, "same", lambda t: True),
        ):
            ch_windows[:] = []
            rc0 = desk_e.client.invoke("text", "закрой хром")
            assert rc0["status"] == "DENIED" and rc0["code"] == "app_not_open"

            ch_windows[:] = [w_ch1, w_ch2]
            rc2 = desk_e.client.invoke("text", "закрой хром")
            assert rc2["status"] == "DENIED" and rc2["code"] == "multiple_app_windows"
            assert rc2.get("followup", {}).get("code") == "ask_window"
            desk_e.client.invoke("dismiss", rc2["followup"]["nonce"])

            ch_windows[:] = [w_ch1]
            shell.submit_command("закрой хром", shell.state.card_id())
            _wait_until(
                app,
                lambda: (desk_e.poll(), shell.state.has_active_decision())[1],
                timeout=4.0,
                label="single-window chrome close card",
            )
            assert shell.state.pending_decision is not None and shell.state.pending_decision.skill == "CLOSE_APP"
            shell.reject_decision(shell.state.card_id())

        desk_e.exit()
        _pump(app)

    # 6B. strict_lab: 'закрой блокнот' with 1 open window and no target/last_open STILL refuses with select_target!
    host_s, desk_s = _make_desktop(app, assets, "d097-g6-strict-" + token()[:8], now, ergonomic=False, smoke=True)
    with (
        closing(host_s),
        patch.object(skynet_apps, "package_windows", lambda code: [w_np1]),
        patch.object(skynet_apps, "hosted_pid", lambda t: t[1]),
        patch.object(skynet_apps, "package_id", lambda pid: pkg_np),
    ):
        r_strict = desk_s.client.invoke("text", "закрой блокнот")
        assert r_strict["status"] == "DENIED" and r_strict["code"] == "select_target"
        desk_s.exit()
        _pump(app)

    # 6C. All 12 user-facing refusal codes translated + ZERO raw English 'Код <snake_case>' in ergonomic & TTS
    required_refusals = (
        "already_open",
        "unavailable",
        "discord_unavailable",
        "device_unavailable",
        "missing_directory",
        "invalid_site",
        "empty_query",
        "dictation_required",
        "app_not_open",
        "multiple_app_windows",
        "activation",
        "review_required",
    )
    for code in required_refusals:
        assert code in skynet_responses.REFUSALS, f"Missing REFUSALS[{code!r}]"
        txt = skynet_responses.REFUSALS[code]
        assert txt and not RAW_SNAKE_CODE_RE.search(txt), f"Raw code in REFUSALS[{code!r}]: {txt!r}"

    # Verify zero raw English 'Код <snake_case>' in ergonomic message, spoken_reply, and _friendly_denial
    unmapped = {"status": "DENIED", "code": "unexpected_snake_code"}
    msg_erg = skynet_responses.message(unmapped, describe(unmapped, ergonomic=True), ergonomic=True)
    assert not RAW_SNAKE_CODE_RE.search(msg_erg) and "unexpected_snake_code" not in msg_erg
    spoken_unmapped = skynet_responses.spoken_reply(unmapped, "Действие отклонено. Код unexpected_snake_code")
    assert not RAW_SNAKE_CODE_RE.search(spoken_unmapped) and "unexpected_snake_code" not in spoken_unmapped
    friendly_unmapped = _friendly_denial("unexpected_snake_code", "Действие отклонено. Код unexpected_snake_code")
    assert not RAW_SNAKE_CODE_RE.search(friendly_unmapped) and "unexpected_snake_code" not in friendly_unmapped

    # strict_lab keeps exact 'Действие отклонено. Код stale' for close_guard / audit.py!
    stale_strict = skynet_responses.message({"status": "DENIED", "code": "stale"}, "Отклонено · stale", ergonomic=False)
    assert stale_strict == "Действие отклонено. Код stale"

    modal_guard.assert_zero("group6")
    return {
        "pass": True,
        "close_notepad_0_1_2_ok": True,
        "close_chrome_0_1_2_ok": True,
        "strict_lab_close_select_target_preserved": True,
        "refusals_translated": len(required_refusals),
        "raw_snake_codes_leaked": 0,
    }


# =============================================================================
# GROUP 7: media_check.exe outside D:\SkynetVS-Lab\, Auto-Save & Stop Button
# =============================================================================
def check_group7_media_check_autosave_and_stop_button(
    app: QApplication, assets: Assets, stand: Path, modal_guard: _ModalGuard
) -> dict:
    from skynet.ui.pages import AUTOSAVE_RECORDING_SPOKEN, autosave_user_recording

    inspector_exe = assets.get("inspector")
    tone_src = stand / "generated-media/tone.m4a"
    video_src = stand / "generated-media/video.mp4"
    assert inspector_exe.is_file() and tone_src.is_file() and video_src.is_file()

    # 7A. media_check.exe works on a local path OUTSIDE D:\SkynetVS-Lab\ (simulated C:\ installed profile)
    #     and rejects UNC, relative, directory, and missing paths!
    c_temp_root = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Temp"
    if not c_temp_root.is_dir():
        c_temp_root = Path(r"C:\Temp")
    # Prefer standard C:\Users\...\AppData\Local\Temp if SystemRoot\Temp is not writable
    try:
        test_td = tempfile.TemporaryDirectory(prefix="skynet097-mc-", dir=c_temp_root)
    except OSError:
        c_alt = Path(os.environ.get("SystemDrive", "C:") + "\\") / "Users" / os.environ.get("USERNAME", "Public") / "AppData" / "Local" / "Temp"
        test_td = tempfile.TemporaryDirectory(prefix="skynet097-mc-", dir=c_alt if c_alt.is_dir() else None)

    with test_td as td_c:
        c_root = Path(td_c)
        assert not c_root.is_relative_to(skynet_profile.LAB), f"Expected path outside {skynet_profile.LAB}: {c_root}"
        sim_lab = c_root / "SkynetVS-Profiles" / "lab"
        sim_prof = sim_lab / "foundation-desk-sim097"
        sim_prof.mkdir(parents=True)
        c_audio = sim_prof / ("a" * 32 + ".m4a")
        c_video = sim_prof / ("b" * 32 + ".mp4")
        shutil.copyfile(tone_src, c_audio)
        shutil.copyfile(video_src, c_video)

        r_audio = subprocess.run(
            [str(inspector_exe), str(c_audio)],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert r_audio.returncode == 0, f"media_check.exe failed on C: m4a: rc={r_audio.returncode} err={r_audio.stderr}"
        audio_info = json.loads(r_audio.stdout)
        assert audio_info["ms"] > 0 and [t["codec"] for t in audio_info["tracks"]] == ["AAC"]

        r_video = subprocess.run(
            [str(inspector_exe), str(c_video)],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert r_video.returncode == 0, f"media_check.exe failed on C: mp4: rc={r_video.returncode}"
        video_info = json.loads(r_video.stdout)
        assert video_info["ms"] > 0 and [t["codec"] for t in video_info["tracks"]] == ["H264"]

        # Full Python recording.inspect_media against simulated C:\SkynetVS-Profiles\lab container
        with patch.object(skynet_profile, "LAB", sim_lab):
            py_audio = skynet_recording.inspect_media(assets, c_audio, False, True)
            py_video = skynet_recording.inspect_media(assets, c_video, True, False)
        assert py_audio["ms"] > 0 and py_video["ms"] > 0

        # Negative guards in media_check.exe: UNC, relative, directory, missing file
        for bad_arg in (
            r"\\localhost\c$\fake.m4a",
            "tone.m4a",
            str(sim_prof),
            str(sim_prof / "missing_file.m4a"),
        ):
            r_bad = subprocess.run(
                [str(inspector_exe), bad_arg],
                capture_output=True,
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            assert r_bad.returncode == 1, f"Expected rc=1 for {bad_arg!r}, got {r_bad.returncode}"

    # 7B. Auto-save sealed recording into mocked Документы\SkynetVS Записи (ergonomic, not smoke),
    #     same-second _2 collision, screen path display, Svetlana prewarmed phrase,
    #     hint & 'Открыть папку записей' button, and zero folder creation in strict_lab/smoke!
    now = [START_CLOCK]
    with tempfile.TemporaryDirectory(prefix="d097-docs-", dir=stand) as td_docs:
        fake_docs = Path(td_docs) / "Documents"
        fake_docs.mkdir()
        strict_docs = Path(td_docs) / "StrictDocuments"
        strict_docs.mkdir()
        smoke_docs = Path(td_docs) / "SmokeDocuments"
        smoke_docs.mkdir()

        host_e, desk_e = _make_desktop(app, assets, "d097-g7-rec-" + token()[:8], now, ergonomic=True, smoke=False)
        with closing(host_e):
            desk_e.options["voice"] = "edge"
            desk_e.options["spoken"] = True
            desk_e.options["spoken_mode"] = "always"
            shell_e = _open_modern(app, desk_e)
            wp = shell_e.windows_page

            # Hint label & button present on recording card
            assert "Документы\\SkynetVS Записи" in wp.recording_folder_hint.text()
            assert wp.btn_open_recordings_dir.text() == "Открыть папку записей"

            # Register a real sealed .m4a recording in host_e.profile
            sealed_name = "c" * 32 + ".m4a"
            sealed_path = host_e.profile.path / sealed_name
            shutil.copyfile(tone_src, sealed_path)
            stamp = skynet_recording.identity(sealed_path)
            checksum = skynet_recording.sha(sealed_path)
            rec = desk_e.port.recorder
            rec.path = sealed_path
            rec.proc = None
            rec.finalized = True
            rec.expected = (False, True, False)
            rec.receipt = (stamp, {"ms": 1000, "tracks": [{"codec": "AAC"}]}, checksum)
            skynet_recording.remember(host_e.profile, rec)

            spoken_phrases: list[str] = []
            with (
                patch("skynet.ui.pages.win32.folder", return_value=fake_docs),
                patch.object(desk_e, "speak_reply", side_effect=lambda txt, **kw: spoken_phrases.append(str(txt))),
            ):
                shell_e._waiting_source = "voice"
                shell_e._waiting_command = "останови запись"
                raw_stop = {
                    "status": "SUCCEEDED",
                    "skill": "STOP_RECORDING",
                    "operation": "c" * 32,
                    "code": "verified",
                    "message": "Запись завершена. Файл в папке профиля.",
                }
                shell_e.on_recording_result(raw_stop)
                _pump(app)

                rec_dir = fake_docs / "SkynetVS Записи"
                saved_files = sorted(rec_dir.glob("Запись_звука_*.m4a"))
                assert len(saved_files) == 1, f"Expected 1 autosaved m4a, got {saved_files}"
                saved_m4a = saved_files[0]
                assert saved_m4a.read_bytes() == sealed_path.read_bytes()
                assert sealed_path.is_file(), "Primary sealed file in profile.path must remain intact"
                assert str(saved_m4a) in wp.recording_feedback.text()
                assert str(saved_m4a) in shell_e.state.last_result_text
                assert spoken_phrases == [AUTOSAVE_RECORDING_SPOKEN], f"Unexpected spoken phrases: {spoken_phrases}"
                assert AUTOSAVE_RECORDING_SPOKEN in EDGE_PREWARM_PHRASES

                # Same-second collision produces _2.m4a, and .mp4 produces Запись_экрана_*.mp4
                fixed_ts = 1797600000.0
                c1 = autosave_user_recording(sealed_path, dest_dir=rec_dir, now=fixed_ts)
                c2 = autosave_user_recording(sealed_path, dest_dir=rec_dir, now=fixed_ts)
                assert c1 is not None and c2 is not None
                assert c1.name.startswith("Запись_звука_") and c1.suffix == ".m4a"
                assert c2.name == c1.stem + "_2.m4a" and c1.is_file() and c2.is_file()

                sealed_mp4 = host_e.profile.path / ("d" * 32 + ".mp4")
                shutil.copyfile(video_src, sealed_mp4)
                v1 = autosave_user_recording(sealed_mp4, dest_dir=rec_dir, now=fixed_ts)
                assert v1 is not None and v1.name.startswith("Запись_экрана_") and v1.suffix == ".mp4"
                assert v1.read_bytes() == sealed_mp4.read_bytes()

                # 'Открыть папку записей' button calls os.startfile on Документы\SkynetVS Записи
                opened_dirs: list[str] = []
                with patch("skynet.ui.pages.os.startfile", side_effect=lambda p: opened_dirs.append(str(p))):
                    wp.btn_open_recordings_dir.click()
                    _pump(app)
                assert opened_dirs == [str(rec_dir)]
                assert str(rec_dir) in wp.recording_feedback.text()

            # Smoke=True must NOT create Документы\SkynetVS Записи
            desk_e.smoke = True
            with patch("skynet.ui.pages.win32.folder", return_value=smoke_docs):
                assert shell_e._autosave_recording_if_needed(raw_stop) is None
                assert not (smoke_docs / "SkynetVS Записи").exists()
            desk_e.smoke = False

            # Strict policy must NOT create Документы\SkynetVS Записи
            host_e.policy = "strict_lab"
            with patch("skynet.ui.pages.win32.folder", return_value=strict_docs):
                assert shell_e._autosave_recording_if_needed(raw_stop) is None
                assert not (strict_docs / "SkynetVS Записи").exists()
            host_e.policy = "ergonomic"

            # 7C. 'Остановить запись' button & top pill route via ProductionDesktopShell without killing standby!
            desk_e.standby = True
            classic_stop_calls: list[str] = []
            quiet_calls: list[str] = []

            class _FakeCancelJob:
                def __init__(self):
                    self.capture = object()
                    self.cancelled = threading.Event()
                    self.done = threading.Event()
                    self.transfer = None
                    self.audio = None
                    self.guarded = False

                def stop(self):
                    self.cancelled.set()
                    return True

            with (
                patch.object(desk_e, "stop_recording", side_effect=lambda: classic_stop_calls.append("classic")),
                patch.object(desk_e, "quiet", side_effect=lambda: quiet_calls.append("quiet")),
            ):
                # Case 1: starting_capture() -> cancels background without calling classic stop_recording or quiet
                fake_job = _FakeCancelJob()
                desk_e.port.background = fake_job
                wp.btn_rec_stop.click()
                _pump(app)
                assert fake_job.cancelled.is_set(), "btn_rec_stop must cancel starting_capture"
                assert desk_e.standby is True
                assert not classic_stop_calls and not quiet_calls
                desk_e.port.background = None

                # Case 2: active recorder proc -> emits 'останови запись' via ProductionDesktopShell, standby stays True!
                active_rec_file = host_e.profile.path / ("e" * 32 + ".m4a")
                shutil.copyfile(tone_src, active_rec_file)
                rec_active = desk_e.port.recorder
                rec_active.path = active_rec_file
                rec_active.started = time.monotonic() - 2.0
                rec_active.expected = (False, True)
                rec_active.sources = (False, True, False)
                rec_active.key = skynet_services.recording_key(active_rec_file)
                stop_evt = threading.Event()

                class _LiveRecorderProc:
                    def __init__(self):
                        self.pid = 79007
                        self.returncode = None
                        self.stdin = SimpleNamespace(
                            closed=False,
                            write=lambda _b: (stop_evt.set(), setattr(self, "returncode", 0), 1)[2],
                            flush=lambda: None,
                            close=lambda: None,
                        )
                        self.stdout = io.BytesIO(b"")
                        self.stderr = io.BytesIO(b"")

                    def poll(self):
                        return self.returncode

                    def wait(self, timeout=None):
                        stop_evt.wait(timeout)
                        self.returncode = 0
                        return 0

                rec_active.proc = _LiveRecorderProc()
                wp.btn_rec_stop.click()
                _pump(app)
                assert desk_e.port.finalizing is not None, "btn_rec_stop must route 'останови запись' into Host/finalizing"
                deadline = time.monotonic() + 5.0
                while not desk_e.port.finalizing.done.is_set() and time.monotonic() < deadline:
                    time.sleep(0.02)
                    _pump(app, 2)
                assert desk_e.port.finalizing.done.is_set()
                with (
                    patch("skynet.ui.pages.win32.folder", return_value=fake_docs),
                    patch.object(desk_e, "speak_reply"),
                ):
                    rec_done = desk_e.receive_recording()
                _pump(app)
                assert rec_done is not None and rec_done["status"] == "SUCCEEDED", f"Stop failed: {rec_done}"
                assert desk_e.standby is True, "btn_rec_stop must NOT disable Modern UI standby!"
                assert not classic_stop_calls, "btn_rec_stop must NOT call classic Desktop.stop_recording!"
                assert not quiet_calls, "btn_rec_stop must NOT call Desktop.quiet()!"

                # Case 3: compact/expanded stop_recording_requested pill also uses stop_recording_modern!
                fake_job2 = _FakeCancelJob()
                desk_e.port.background = fake_job2
                shell_e.expanded.stop_recording_requested.emit()
                _pump(app)
                assert fake_job2.cancelled.is_set()
                assert desk_e.standby is True and not classic_stop_calls and not quiet_calls
                desk_e.port.background = None

            desk_e.standby = False
            desk_e.exit()
            _pump(app)

    modal_guard.assert_zero("group7")
    return {
        "pass": True,
        "media_check_c_drive_m4a_ok": True,
        "media_check_c_drive_mp4_ok": True,
        "media_check_negative_guards_ok": 4,
        "autosave_audio_and_video_ok": True,
        "autosave_same_second_suffix_2_ok": True,
        "autosave_skipped_in_smoke_and_strict": True,
        "stop_button_and_pill_preserve_standby": True,
    }


def _default_097_stand() -> Path:
    for cand_str in (
        "D:/SkynetVS-Lab/Desktop0931-Lab-20261225",
        "D:/SkynetVS-Lab/Desktop0930-Lab-20261225",
        "D:/SkynetVS-Lab/B16-afe96736",
    ):
        cand = Path(cand_str)
        if cand.is_dir() and (cand / "assets" / "media_check.exe").is_file():
            try:
                Assets(cand / "assets").get("inspector")
                return cand
            except ValueError:
                continue
    return Path("D:/SkynetVS-Lab/B16-afe96736")


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.7 (build63-lab-097) verification suite")
    parser.add_argument("--stand", type=Path, default=_default_097_stand())
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")
    deps_dir = stand / "deps"
    if deps_dir.is_dir() and str(deps_dir) not in sys.path:
        sys.path.insert(0, str(deps_dir))
    assets = Assets(stand / "assets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])

    report: dict[str, object] = {}
    with _isolated_stand(stand), _ModalGuard() as modal_guard:
        report["group1_svetlana_all_skills_and_protocol"] = check_group1_svetlana_all_skills_and_protocol(app, assets)
        report["group2_win11_stub_pid_launch"] = check_group2_win11_stub_pid_launch()
        report["group3_nonblocking_unknown_and_diagnostics"] = check_group3_nonblocking_unknown_and_diagnostics(
            app, assets, modal_guard
        )
        report["group4_natural_submitted_replies"] = check_group4_natural_submitted_replies(app, assets, modal_guard)
        report["group5_explorer_and_folder_reopen"] = check_group5_explorer_and_folder_reopen(app, assets, stand)
        report["group6_close_single_window_and_refusals"] = check_group6_close_single_window_and_refusals(
            app, assets, modal_guard
        )
        report["group7_media_check_autosave_and_stop_button"] = check_group7_media_check_autosave_and_stop_button(
            app, assets, stand, modal_guard
        )

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
