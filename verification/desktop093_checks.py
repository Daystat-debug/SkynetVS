"""Desktop 0.9.3 comprehensive verification suite:
- In-process Windows msacm32.dll MP3 -> 16-bit mono PCM decoder (real msacm32.dll, 0 powershell/mci).
- True streaming edge_tts.Communicate.stream() -> msacm32 -> sounddevice.RawOutputStream before turn.end.
- Two-tier RAM + lazy atomic disk LRU cache (sibling tts-cache-<profile>/), strict_lab / SHOW_IP / length guards,
  and quiet background prewarm of the 14 common phrases.
- Sub-100 ms mid-stream cancellation with out.abort() and zero HACMSTREAM leaks.
- Real assistant speech amplitude Desktop.speech_level() during Core.SPEAKING while preserving R40 mic_level() == (0.0, -60.0).

Runs strictly on isolated temporary profiles in D:/SkynetVS-Lab with zero live network and zero physical audio devices.
"""
from __future__ import annotations

import argparse
import array
import asyncio
from contextlib import closing, contextmanager
import ctypes
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from skynet import lab_release
from skynet import mp3_acm
from skynet import profile as skynet_profile
from skynet import services as skynet_services
from skynet import sound as skynet_sound
from skynet import transfer
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop, settings
from skynet.host import Host
from skynet.indication import Core, Mic
from skynet.interface import Console
from skynet.language import Understanding
from skynet.mp3_acm import _AcmMp3Decoder, get_msacm32, parse_mp3_header
from skynet.native import Windows
from skynet.profile import check, token, tts_cache_dir
from skynet.sound import (
    EDGE_PREWARM_PHRASES,
    AudioRun,
    Speech,
    _EdgeTtsCache,
    _edge_cache_key,
    _edge_pcm_scale,
    _scale_pcm16,
    pcm_level,
)
from skynet.winvoice import edge_text

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 18, 12, 0, tzinfo=ZONE).timestamp())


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


def make_mp3_frame_24k_mono(gain: int = 200) -> bytes:
    """Construct one valid 144-byte MPEG-2 Layer III 24000 Hz 48 kbps mono audible frame."""
    hdr = bytes([0xFF, 0xF3, 0x64, 0xC0])
    bits = 0
    for val, width in (
        (0, 8),     # main_data_begin = 0
        (0, 1),     # private_bits = 0
        (16, 12),   # part2_3_length = 16 bits
        (2, 9),     # big_values = 2 pairs
        (gain, 8),  # global_gain
        (0, 9),     # scalefac_compress = 0
        (0, 1),     # window_switching_flag = 0
        (1, 5),     # table_select[0] = 1
        (1, 5),     # table_select[1] = 1
        (1, 5),     # table_select[2] = 1
        (1, 4),     # region0_count = 1
        (1, 3),     # region1_count = 1
        (0, 1),     # scalefac_scale = 0
        (0, 1),     # count1table_select = 0
    ):
        bits = (bits << width) | (val & ((1 << width) - 1))
    side_info = bits.to_bytes(9, "big")
    main_data = int("1110011100000000", 2).to_bytes(2, "big") + bytes(129)
    frame = hdr + side_info + main_data
    assert len(frame) == 144
    return frame


def make_mp3_buffer_24k_mono(frames: int = 12, *, gain: int = 200, with_id3: bool = False) -> bytes:
    payload = make_mp3_frame_24k_mono(gain=gain) * frames
    if with_id3:
        tag_body = b"TIT2\x00\x00\x00\x05\x00\x00Test!"
        sz = len(tag_body)
        syncsafe = bytes([(sz >> 21) & 0x7F, (sz >> 14) & 0x7F, (sz >> 7) & 0x7F, sz & 0x7F])
        return b"ID3\x03\x00\x00" + syncsafe + tag_body + payload
    return payload


def _make_wav_bytes(amplitude: int = 12000, frames: int = 1600) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        samples = array.array("h", [amplitude if (i % 2 == 0) else -amplitude for i in range(frames)])
        wf.writeframes(samples.tobytes())
    return buf.getvalue()


@contextmanager
def _isolated_stand(stand: Path):
    with (
        tempfile.TemporaryDirectory(prefix="d093-check-", dir=stand) as td,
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


def _make_desktop(app: QApplication, assets: Assets, name: str, now_box: list[int], *, create: bool = True, smoke: bool = True):
    port = Windows(assets, Understanding(), {})
    host = Host(name, create, platform=port, clock=lambda: now_box[0])
    port.options.update(settings(host.profile.path / "settings.json", ergonomic=False))
    desk = Desktop(Console(host), smoke=smoke)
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


class _TrackingRawOutputStream:
    """In-memory sounddevice.RawOutputStream double recording rates, chunks, timing, and lifecycle."""

    def __init__(self, *, samplerate, channels, dtype, sink: dict, on_write=None):
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self._sink = sink
        self._on_write = on_write
        self._sink.setdefault("opens", []).append((samplerate, channels, dtype))
        self._sink.setdefault("events", []).append("init")

    def start(self) -> None:
        self._sink["events"].append("start")

    def write(self, chunk) -> None:
        raw = bytes(chunk)
        self._sink.setdefault("chunks", []).append(raw)
        self._sink["events"].append(f"write:{len(raw)}")
        if self._on_write is not None:
            self._on_write(raw)

    def stop(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "stop_ignore_errors")
        self._sink["events"].append("stop")

    def abort(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "abort_ignore_errors")
        self._sink["events"].append("abort")

    def close(self, ignore_errors: bool = False) -> None:
        check(not ignore_errors, "close_ignore_errors")
        self._sink["events"].append("close")


# =============================================================================
# GROUP 1: Real Windows msacm32.dll MP3 -> PCM decoding (< 25 ms, 0 PS/MCI)
# =============================================================================
def check_group1_real_msacm32_decoder(assets: Assets) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")) >= (0, 9, 3), (
        f"Expected VERSION >= 0.9.3, got {lab_release.VERSION}"
    )
    real_msacm = get_msacm32()
    assert real_msacm is not None, "Windows msacm32.dll must be present"

    mp3_10 = make_mp3_buffer_24k_mono(frames=10, gain=200, with_id3=False)
    hdr = parse_mp3_header(mp3_10)
    assert hdr is not None
    assert (hdr.sample_rate, hdr.channels, hdr.bitrate_bps, hdr.block_size, hdr.frame_size) == (24000, 1, 48000, 144, 144)

    # 1A. Real msacm32 decodes 24000 Hz mono MP3 in < 25 ms with audible non-zero peak
    t0 = time.perf_counter()
    with _AcmMp3Decoder() as dec:
        pcm_direct = dec.feed(mp3_10) + dec.flush()
        rate = dec.sample_rate
        ch = dec.channels
    decode_ms = (time.perf_counter() - t0) * 1000.0
    assert dec.closed and not dec.opened
    assert rate == 24000 and ch == 1 and len(pcm_direct) == 10 * 576 * 2
    samples = array.array("h", pcm_direct)
    peak = max(map(abs, samples))
    assert peak > 1000, f"Expected audible decoded PCM, got peak={peak}"
    assert decode_ms < 25.0, f"Real msacm32 decode took too long: {decode_ms:.2f} ms (limit < 25 ms)"

    # 1B. ID3v2 header + arbitrary byte splits + ID3v1 tail decodes byte-for-byte identically
    mp3_id3 = make_mp3_buffer_24k_mono(frames=10, gain=200, with_id3=True) + b"TAG" + bytes(125)
    pcm_split = bytearray()
    with _AcmMp3Decoder() as dec:
        rest = mp3_id3
        for step in (3, 7, 19, 41, 100, 144, 211, 355, 9999):
            part, rest = rest[:step], rest[step:]
            pcm_split.extend(dec.feed(part))
        pcm_split.extend(dec.flush())
    assert bytes(pcm_split) == pcm_direct, "Incremental ID3v2/split decode diverged from direct decode"

    # 1C. Stereo MPEG-2 24kHz downmixes cleanly to mono int16
    stereo_mp3 = (bytes([0xFF, 0xF3, 0x64, 0x00]) + bytes(140)) * 3
    with _AcmMp3Decoder() as dec:
        pcm_stereo = dec.feed(stereo_mp3) + dec.flush()
        assert dec.channels == 2 and dec.output_channels == 1 and dec.sample_rate == 24000
    assert len(pcm_stereo) == 3 * 576 * 2

    # 1D. Local PCM gain curve & saturation check
    assert _edge_pcm_scale(0) == 0.0
    assert abs(_edge_pcm_scale(85) - 1.0) < 1e-6
    assert abs(_edge_pcm_scale(100) - (100.0 / 85.0)) < 1e-6
    assert abs(_edge_pcm_scale(25) - (25.0 / 85.0)) < 1e-6
    hot = array.array("h", [30000, -30000]).tobytes()
    sat = array.array("h", _scale_pcm16(hot, _edge_pcm_scale(100)))
    assert list(sat) == [32767, -32768], f"Expected int16 saturation, got {list(sat)}"
    assert _scale_pcm16(hot, 0.0) == b"\x00\x00\x00\x00"

    # 1E. Full Speech.play(voice='edge') uses msacm32 + RawOutputStream with 0 powershell.exe and 0 mciSendStringW!
    speech = Speech(assets)
    comm_kwargs: list[dict] = []
    sink: dict = {}

    class _StreamOnceComm:
        def __init__(self, text, **kwargs):
            comm_kwargs.append({"text": text, **kwargs})

        async def stream(self):
            yield {"type": "audio", "data": mp3_10}
            yield {"type": "SentenceBoundary", "offset": 0, "duration": 240}

    def _forbidden_popen(*_a, **_kw):
        raise AssertionError("powershell.exe / MediaPlayer MUST NOT be launched on msacm32 streaming path")

    def _forbidden_mci(*_a, **_kw):
        raise AssertionError("mciSendStringW MUST NOT be called on msacm32 streaming path")

    fake_sd = SimpleNamespace(
        RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink, **kw)
    )
    fake_windll_guard = SimpleNamespace(
        msacm32=real_msacm,
        winmm=SimpleNamespace(mciSendStringW=_forbidden_mci),
    )
    opts = dict(DEFAULTS, voice="edge", gain=85, speed=105, online_once=True, edge_direct=True)
    with (
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_StreamOnceComm), "sounddevice": fake_sd}),
        patch("ctypes.windll", fake_windll_guard, create=True),
        patch.object(skynet_sound.subprocess, "Popen", side_effect=_forbidden_popen),
        patch.object(speech, "render", side_effect=AssertionError("Unexpected fallback to local voice")),
    ):
        ok = speech.play("Привет, мир.", opts, AudioRun("speak"))
    assert ok is True
    assert len(comm_kwargs) == 1
    assert comm_kwargs[0]["voice"] == "ru-RU-SvetlanaNeural"
    assert comm_kwargs[0]["rate"] == "+5%"
    assert comm_kwargs[0]["volume"] == "+0%", f"Streaming Edge must request volume='+0%', got {comm_kwargs[0]}"
    assert sink["opens"] == [(24000, 1, "int16")]
    assert sum(len(c) for c in sink["chunks"]) == len(pcm_direct)
    assert "stop" in sink["events"] and "close" in sink["events"]

    return {
        "pass": True,
        "decode_ms": round(decode_ms, 2),
        "decoded_pcm_bytes": len(pcm_direct),
        "decoded_peak": peak,
        "powershell_calls": 0,
        "mci_calls": 0,
        "edge_request_volume": comm_kwargs[0]["volume"],
    }


# =============================================================================
# GROUP 2: True streaming BEFORE turn.end + network retry + post-download fallback
# =============================================================================
def check_group2_streaming_before_turn_end_and_fallbacks(assets: Assets) -> dict:
    real_msacm = get_msacm32()
    assert real_msacm is not None
    frame = make_mp3_frame_24k_mono(gain=200)

    # 2A. Deterministic proof that RawOutputStream.write() runs BEFORE stream() finishes yielding final chunks!
    first_write_seen = threading.Event()
    stream_finished_before_first_write = [False]
    second_half_sent = threading.Event()
    sink: dict = {}

    class _TwoStageStreamComm:
        def __init__(self, text, **kwargs):
            self.text = text

        async def stream(self):
            # Stage 1: 5 frames = 120 ms (exceeds ~96 ms prebuffer)
            for _ in range(5):
                yield {"type": "audio", "data": frame}
            # Wait asynchronously until RawOutputStream.write() has ALREADY been called!
            deadline = time.monotonic() + 5.0
            while not first_write_seen.is_set() and time.monotonic() < deadline:
                await asyncio.sleep(0.005)
            if not first_write_seen.is_set():
                stream_finished_before_first_write[0] = True
                return
            # Stage 2: final 5 frames delivered AFTER playback already began!
            for _ in range(5):
                yield {"type": "audio", "data": frame}
            second_half_sent.set()

    def _on_write(_raw: bytes) -> None:
        if not first_write_seen.is_set():
            assert not second_half_sent.is_set(), "First write happened only after stream finished!"
            first_write_seen.set()

    speech = Speech(assets)
    fake_sd = SimpleNamespace(
        RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink, on_write=_on_write, **kw)
    )
    opts = dict(DEFAULTS, voice="edge", gain=85, speed=100, online_once=True, edge_direct=True)
    with (
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_TwoStageStreamComm), "sounddevice": fake_sd}),
        patch.object(speech, "render", side_effect=AssertionError("No ruslan fallback expected")),
    ):
        ok = speech.play("Потоковый тест до конца фразы.", opts, AudioRun("speak"))
    assert ok is True
    assert first_write_seen.is_set() and second_half_sent.is_set() and not stream_finished_before_first_write[0]
    assert sum(len(c) for c in sink["chunks"]) == 10 * 576 * 2

    # 2B. Network failure on 1st stream attempt -> 1 immediate retry succeeds without ruslan fallback!
    retry_attempts = [0]
    sink_retry: dict = {}

    class _RetryStreamComm:
        def __init__(self, text, **kwargs):
            pass

        async def stream(self):
            retry_attempts[0] += 1
            if retry_attempts[0] == 1:
                raise RuntimeError("transient_ws_reset")
            yield {"type": "audio", "data": frame * 4}

    fake_sd_retry = SimpleNamespace(
        RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_retry, **kw)
    )
    with (
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_RetryStreamComm), "sounddevice": fake_sd_retry}),
        patch.object(speech, "render", side_effect=AssertionError("Retry should prevent ruslan fallback")),
    ):
        ok_retry = speech.play("Проверка повтора стрима.", opts, AudioRun("speak"))
    assert ok_retry is True and retry_attempts[0] == 2
    assert sum(len(c) for c in sink_retry["chunks"]) == 4 * 576 * 2

    # 2C. If RawOutputStream fails to open after MP3 arrives -> falls back cleanly to reply.mp3 + MCI!
    mci_cmds: list[str] = []

    def _fake_mci(cmd_str, buf, _blen, _cb):
        mci_cmds.append(cmd_str)
        if cmd_str.startswith("status ") and buf is not None:
            buf.value = "stopped"
        return 0

    class _BrokenOutputStream:
        def __init__(self, **kwargs):
            raise OSError("portaudio_device_busy")

    class _SimpleStreamComm:
        def __init__(self, text, **kwargs):
            pass

        async def stream(self):
            yield {"type": "audio", "data": frame * 4}

    fake_windll_mci = SimpleNamespace(
        msacm32=real_msacm,
        winmm=SimpleNamespace(mciSendStringW=_fake_mci),
    )
    with (
        patch.dict(
            sys.modules,
            {
                "edge_tts": SimpleNamespace(Communicate=_SimpleStreamComm),
                "sounddevice": SimpleNamespace(RawOutputStream=_BrokenOutputStream),
            },
        ),
        patch("ctypes.windll", fake_windll_mci, create=True),
        patch.object(speech, "render", side_effect=AssertionError("MCI fallback should prevent ruslan")),
    ):
        ok_fb = speech.play("Фолбэк после скачивания.", opts, AudioRun("speak"))
    assert ok_fb is True
    assert any(c.startswith("open ") and "reply.mp3" in c for c in mci_cmds)
    assert any(c.startswith("play ") for c in mci_cmds)

    # 2D. Full offline (both stream attempts raise) -> silent fallback to ruslan!
    offline_attempts = [0]
    ruslan_calls: list[str] = []
    sink_off: dict = {}

    class _OfflineStreamComm:
        def __init__(self, text, **kwargs):
            pass

        async def stream(self):
            offline_attempts[0] += 1
            raise RuntimeError("offline_ws")
            yield  # pragma: no cover

    fake_sd_off = SimpleNamespace(
        RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_off, **kw)
    )
    with (
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_OfflineStreamComm), "sounddevice": fake_sd_off}),
        patch.object(speech, "render", side_effect=lambda txt, v, spd=100, cancel=None: (ruslan_calls.append(v), _make_wav_bytes())[1]),
    ):
        ok_off = speech.play("Полный офлайн в 0.9.3.", opts, AudioRun("speak"))
    assert ok_off is True and offline_attempts[0] == 3 and ruslan_calls == ["ruslan"]

    return {
        "pass": True,
        "started_writing_before_turn_end": True,
        "stream_network_retry_attempts": retry_attempts[0],
        "post_download_mci_fallback": True,
        "offline_ruslan_fallback": True,
    }


# =============================================================================
# GROUP 3: Two-tier LRU cache, disk/strict_lab/SHOW_IP guards, and prewarm
# =============================================================================
def check_group3_lru_cache_and_prewarm(app: QApplication, assets: Assets, stand: Path) -> dict:
    mp3_sample = make_mp3_buffer_24k_mono(frames=6, gain=200)
    now = [START_CLOCK]

    # 3A. Ergonomic mode: 1st call fetches & writes sibling tts-cache-<profile>/<key>.mp3; 2nd call hits RAM (<20ms, 0 net)
    pname_ergo = "d093-cache-ergo-" + token()[:8]
    host, desk = _make_desktop(app, assets, pname_ergo, now, create=True, smoke=True)
    ergo_profile_path = host.profile.path
    cache_dir = tts_cache_dir(ergo_profile_path)
    net_calls: list[dict] = []

    class _CountingStreamComm:
        def __init__(self, text, **kwargs):
            net_calls.append({"text": text, **kwargs})

        async def stream(self):
            yield {"type": "audio", "data": mp3_sample}

    sink1: dict = {}
    sink2: dict = {}
    sink3: dict = {}
    active_sink = [sink1]
    fake_sd = SimpleNamespace(
        RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=active_sink[0], **kw)
    )

    with (
        closing(host),
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_CountingStreamComm), "sounddevice": fake_sd}),
    ):
        assert not cache_dir.exists(), "tts_cache must NOT exist before online synthesis"
        phrase = "Воспроизведение началось."
        key = _edge_cache_key(100, edge_text(phrase))
        opts_ergo = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            online_once=True,
            edge_direct=True,
            tts_cache_dir=cache_dir,
        )

        # Call #1: cache miss -> network stream -> writes RAM & disk cache
        assert desk.speech.play(phrase, opts_ergo, AudioRun("speak")) is True
        assert len(net_calls) == 1
        cached_file = cache_dir / f"{key}.mp3"
        assert cached_file.is_file() and cached_file.read_bytes() == mp3_sample

        # Call #2: RAM cache hit with DIFFERENT gain (gain=40 -> scaled locally, 0 network calls, < 20 ms!)
        active_sink[0] = sink2
        opts_gain40 = dict(opts_ergo, gain=40)
        t0 = time.perf_counter()
        assert desk.speech.play(phrase, opts_gain40, AudioRun("speak")) is True
        hit_ms = (time.perf_counter() - t0) * 1000.0
        assert len(net_calls) == 1, f"Expected 0 new network calls on RAM cache hit, got {len(net_calls)}"
        assert hit_ms < 20.0, f"RAM cache hit playback took {hit_ms:.2f} ms (limit < 20 ms)"
        peak_85 = max(map(abs, array.array("h", b"".join(sink1["chunks"]))))
        peak_40 = max(map(abs, array.array("h", b"".join(sink2["chunks"]))))
        assert 0 < peak_40 < peak_85, f"Local gain scaling not applied on cache hit: {peak_40} vs {peak_85}"

        # Call #3: Fresh Speech instance (empty RAM) -> hits disk <profile>/tts_cache/<key>.mp3 with 0 network calls!
        fresh_speech = Speech(assets)
        active_sink[0] = sink3
        t1 = time.perf_counter()
        assert fresh_speech.play(phrase, opts_ergo, AudioRun("speak")) is True
        disk_hit_ms = (time.perf_counter() - t1) * 1000.0
        assert len(net_calls) == 1, "Disk cache hit must NOT make a network call"
        assert disk_hit_ms < 25.0, f"Disk cache hit took {disk_hit_ms:.2f} ms"

        # 3B. SHOW_IP / IPv4 text sanitizes to static _CLOUD_IP_PLACEHOLDER (0 IP leak, cached in 0.9.7),
        #     while strings > 180 chars MUST NEVER be cached!
        net_calls.clear()
        opts_ip = dict(opts_ergo, speech_skill="SHOW_IP")
        assert desk.speech.play("Локальный адрес 192.168.10.5", opts_ip, AudioRun("speak")) is True
        assert desk.speech.play("Локальный адрес 192.168.10.5", opts_ip, AudioRun("speak")) is True
        assert len(net_calls) == 1, f"Static IP placeholder should cache after 1st fetch (got {len(net_calls)} calls)"
        assert net_calls[0]["text"] == "IP-адрес показан на экране."

        net_calls.clear()
        assert desk.speech.play("Адрес 10.0.0.1 доступен.", opts_ergo, AudioRun("speak")) is True
        assert desk.speech.play("Адрес 10.0.0.1 доступен.", opts_ergo, AudioRun("speak")) is True
        assert len(net_calls) == 0, "Sanitized IPv4 placeholder must hit cached _CLOUD_IP_PLACEHOLDER"

        net_calls.clear()
        long_text = "Длинная реплика для проверки порога кэширования. " * 4
        assert len(long_text) > 180
        assert desk.speech.play(long_text, opts_ergo, AudioRun("speak")) is True
        assert desk.speech.play(long_text, opts_ergo, AudioRun("speak")) is True
        assert len(net_calls) == 2, "Strings > 180 chars must NEVER be cached"
        assert len(list(cache_dir.glob("*.mp3"))) == 2, "Only the valid short phrase and static IP placeholder should be on disk"

        # 3C. Disk write error degrades gracefully to RAM cache without breaking speech!
        bad_dir = ergo_profile_path.parent / (ergo_profile_path.name + "-readonly-blocker")
        bad_dir.write_text("file-blocking-dir", encoding="utf-8")
        opts_bad_disk = dict(opts_ergo, tts_cache_dir=bad_dir / "nested")
        net_calls.clear()
        assert desk.speech.play("Фраза при ошибке диска.", opts_bad_disk, AudioRun("speak")) is True
        assert desk.speech.play("Фраза при ошибке диска.", opts_bad_disk, AudioRun("speak")) is True
        assert len(net_calls) == 1, "RAM cache must still work when disk write fails"
        assert not any(p.is_dir() for p in ergo_profile_path.iterdir()), "No subdirectories allowed in foundation-* profile!"

        desk.exit()
        _pump(app)

    # 3A-reopen: Reopen profile after TTS disk caching & verify transfer.inventory passes!
    with closing(Host(pname_ergo, create=False, platform=Windows(assets, Understanding(), {}), policy="ergonomic")) as reopened_ergo:
        assert reopened_ergo.profile.path == ergo_profile_path
        assert not any(p.is_dir() for p in reopened_ergo.profile.path.iterdir())
    inv_ergo = transfer.inventory(ergo_profile_path)
    assert "control.db" in inv_ergo and "tts_cache" not in inv_ergo

    # 3D. strict_lab profile: sibling tts-cache-* is NEVER created (even if tts_cache_dir passed or SHOW_IP runs)!
    pname_strict = "d093-cache-strict-" + token()[:8]
    host_s, desk_s = _make_desktop(app, assets, pname_strict, now, create=True, smoke=True)
    strict_cache_dir = tts_cache_dir(host_s.profile.path)
    with (
        closing(host_s),
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_CountingStreamComm), "sounddevice": fake_sd}),
    ):
        opts_strict = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            network=True,
            online_once=True,
            edge_direct=False,
            tts_cache_dir=strict_cache_dir,
        )
        assert desk_s.speech.play("Проверка строгого стенда.", opts_strict, AudioRun("speak")) is True
        assert not strict_cache_dir.exists(), "tts_cache MUST NEVER be created in strict_lab!"
        desk_s.exit()
        _pump(app)

    # 3E. Quiet background prewarm of all 14 phrases (no Desktop.worker, no RawOutputStream, instant stop on voice change/exit!)
    pname_pw = "d093-prewarm-" + token()[:8]
    host_p, desk_p = _make_desktop(app, assets, pname_pw, now, create=True, smoke=False)
    pw_profile_path = host_p.profile.path
    pw_cache_dir = tts_cache_dir(pw_profile_path)
    pw_calls: list[str] = []

    class _PrewarmComm:
        def __init__(self, text, **kwargs):
            pw_calls.append(text)

        async def stream(self):
            yield {"type": "audio", "data": mp3_sample}

    def _forbidden_output(**_kw):
        raise AssertionError("Prewarm MUST NOT open RawOutputStream or play audio!")

    with (
        closing(host_p),
        patch.dict(
            sys.modules,
            {
                "edge_tts": SimpleNamespace(Communicate=_PrewarmComm),
                "sounddevice": SimpleNamespace(RawOutputStream=_forbidden_output),
            },
        ),
    ):
        assert len(EDGE_PREWARM_PHRASES) >= 38
        # Pre-seed 1 phrase to verify prewarm skips already-cached entries
        seed_key = _edge_cache_key(100, edge_text("Слушаю."))
        desk_p.speech._edge_cache.put(seed_key, mp3_sample, disk_dir=pw_cache_dir)

        desk_p.speech.start_edge_prewarm(
            speed=100,
            cache_dir=pw_cache_dir,
            pause=0.0,
            initial_delay=0.0,
        )
        _wait_until(
            app,
            lambda: desk_p.speech._prewarm_thread is not None and not desk_p.speech._prewarm_thread.is_alive(),
            timeout=5.0,
            label="prewarm completion",
        )
        assert desk_p.worker is None, "Prewarm must NEVER occupy Desktop.worker"
        expected_total = len(EDGE_PREWARM_PHRASES)
        assert len(pw_calls) == expected_total - 1, f"Expected {expected_total - 1} fetched phrases (1 pre-seeded), got {len(pw_calls)}"
        assert len(list(pw_cache_dir.glob("*.mp3"))) == expected_total

        # Verify Desktop.sync_edge_prewarm triggers via Modern UI / voice change and stops on voice switch
        desk_p.modern_active = True
        desk_p.options["voice"] = "edge"
        desk_p.options["spoken_mode"] = "always"
        desk_p.options["spoken"] = True
        desk_p.options["speed"] = 104
        pw_calls.clear()
        orig_start = desk_p.speech.start_edge_prewarm
        prewarm_dirs_seen: list[Path] = []
        with patch.object(
            desk_p.speech,
            "start_edge_prewarm",
            side_effect=lambda **kw: (
                prewarm_dirs_seen.append(Path(kw["cache_dir"])),
                orig_start(speed=kw["speed"], cache_dir=kw["cache_dir"], phrases=("Слушаю.",), pause=0.0, initial_delay=0.0),
            )[1],
        ):
            desk_p.sync_edge_prewarm()
        assert prewarm_dirs_seen == [pw_cache_dir], f"sync_edge_prewarm used wrong dir: {prewarm_dirs_seen}"
        _wait_until(
            app,
            lambda: desk_p.speech._prewarm_thread is not None and not desk_p.speech._prewarm_thread.is_alive(),
            timeout=5.0,
            label="sync_edge_prewarm completion",
        )
        assert pw_calls == ["Слушаю."], f"sync_edge_prewarm did not warm expected phrase: {pw_calls}"
        desk_p.options["voice"] = "irina"
        desk_p.sync_edge_prewarm()
        assert desk_p.speech._prewarm_stop is None
        desk_p.modern_active = False

        # Verify instant prewarm abort on voice switch / exit while a slow stream is in flight
        slow_started = threading.Event()
        slow_cancelled = threading.Event()

        class _SlowPrewarmComm:
            def __init__(self, text, **kwargs):
                pass

            async def stream(self):
                slow_started.set()
                try:
                    await asyncio.sleep(10.0)
                except asyncio.CancelledError:
                    slow_cancelled.set()
                    raise
                yield {"type": "audio", "data": mp3_sample}  # pragma: no cover

        with patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_SlowPrewarmComm)}):
            desk_p.speech.start_edge_prewarm(
                speed=115,
                cache_dir=pw_cache_dir,
                phrases=("Фраза остановки прогрева.",),
                pause=0.0,
                initial_delay=0.0,
            )
            assert slow_started.wait(3.0), "Slow prewarm did not start"
            t_stop = time.perf_counter()
            desk_p.speech.stop_edge_prewarm()
            pw_thread = desk_p.speech._prewarm_thread
            assert pw_thread is not None
            pw_thread.join(timeout=1.0)
            stop_ms = (time.perf_counter() - t_stop) * 1000.0
            assert not pw_thread.is_alive() and slow_cancelled.is_set()
            assert stop_ms < 250.0, f"Prewarm stop took too long: {stop_ms:.1f} ms"

        # 3F. Verify RAM & Disk LRU eviction limits (oldest entries evicted first)
        lru_dir = pw_profile_path.parent / (pw_profile_path.name + "-lru-test")
        small_cache = _EdgeTtsCache(ram_max_entries=2, ram_max_bytes=8192, disk_max_files=2, disk_max_bytes=8192)
        small_cache.put("k1", b"A" * 100, disk_dir=lru_dir)
        os.utime(lru_dir / "k1.mp3", (1000, 1000))
        small_cache.put("k2", b"B" * 100, disk_dir=lru_dir)
        os.utime(lru_dir / "k2.mp3", (2000, 2000))
        small_cache.put("k3", b"C" * 100, disk_dir=lru_dir)
        assert not (lru_dir / "k1.mp3").exists() and (lru_dir / "k2.mp3").is_file() and (lru_dir / "k3.mp3").is_file()
        assert small_cache.get("k1") is None and small_cache.get("k2") == b"B" * 100 and small_cache.get("k3") == b"C" * 100
        assert not any(p.is_dir() for p in pw_profile_path.iterdir()), "Prewarm must NEVER create subdirs inside profile.path"

        desk_p.exit()
        _pump(app)

    # 3E-reopen: Reopen prewarmed profile and confirm transfer.inventory passes cleanly
    with closing(Host(pname_pw, create=False, platform=Windows(assets, Understanding(), {}), policy="ergonomic")) as reopened_pw:
        assert reopened_pw.profile.path == pw_profile_path
    inv_pw = transfer.inventory(pw_profile_path)
    assert "control.db" in inv_pw and "tts_cache" not in inv_pw

    return {
        "pass": True,
        "ram_cache_hit_ms": round(hit_ms, 2),
        "disk_cache_hit_ms": round(disk_hit_ms, 2),
        "gain_scaled_on_cache_hit": [peak_85, peak_40],
        "show_ip_raw_not_cached": True,
        "show_ip_placeholder_cached": True,
        "long_text_not_cached": True,
        "strict_lab_no_tts_cache_dir": True,
        "disk_error_ram_fallback": True,
        "prewarm_phrases_cached": len(EDGE_PREWARM_PHRASES),
        "prewarm_stop_ms": round(stop_ms, 1),
        "profile_reopen_and_inventory_pass": True,
    }


# =============================================================================
# GROUP 4: Instant mid-stream cancellation (< 100 ms), out.abort(), 0 HACMSTREAM leaks
# =============================================================================
def check_group4_instant_cancel_and_acm_cleanup(assets: Assets, stand: Path) -> dict:
    real_msacm = get_msacm32()
    assert real_msacm is not None
    frame = make_mp3_frame_24k_mono(gain=200)

    # Spy wrapper around REAL msacm32.dll to prove every opened HACMSTREAM is unprepared and closed!
    acm_counts = {"open": 0, "prepare": 0, "unprepare": 0, "close": 0}

    class _SpyMsacm32:
        def acmStreamOpen(self, *args):
            rc = int(real_msacm.acmStreamOpen(*args))
            if rc == 0:
                acm_counts["open"] += 1
            return rc

        def acmStreamSize(self, *args):
            return int(real_msacm.acmStreamSize(*args))

        def acmStreamPrepareHeader(self, *args):
            rc = int(real_msacm.acmStreamPrepareHeader(*args))
            if rc == 0:
                acm_counts["prepare"] += 1
            return rc

        def acmStreamConvert(self, *args):
            return int(real_msacm.acmStreamConvert(*args))

        def acmStreamUnprepareHeader(self, *args):
            rc = int(real_msacm.acmStreamUnprepareHeader(*args))
            if rc == 0:
                acm_counts["unprepare"] += 1
            return rc

        def acmStreamClose(self, *args):
            rc = int(real_msacm.acmStreamClose(*args))
            if rc == 0:
                acm_counts["close"] += 1
            return rc

    # Bind signatures on real_msacm first so spy passes exact ctypes args cleanly
    mp3_acm._bind_msacm32(real_msacm)
    spy_msacm = _SpyMsacm32()

    first_written = threading.Event()
    stream_sleeping = threading.Event()
    stream_cancelled = threading.Event()
    sink: dict = {}

    class _CancellableStreamComm:
        def __init__(self, text, **kwargs):
            pass

        async def stream(self):
            # Yield 5 frames (~120 ms) so RawOutputStream opens and starts writing
            for _ in range(5):
                yield {"type": "audio", "data": frame}
            stream_sleeping.set()
            try:
                await asyncio.sleep(10.0)
            except asyncio.CancelledError:
                stream_cancelled.set()
                raise

    def _on_write(_raw: bytes) -> None:
        first_written.set()

    speech = Speech(assets)
    cancel = AudioRun("speak")
    result_box: list[bool] = []
    fake_sd = SimpleNamespace(
        RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink, on_write=_on_write, **kw)
    )
    with tempfile.TemporaryDirectory(prefix="d093-cancel-", dir=stand) as td:
        cache_dir = Path(td) / "tts_cache"
        opts = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            online_once=True,
            edge_direct=True,
            tts_cache_dir=cache_dir,
        )
        with (
            patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_CancellableStreamComm), "sounddevice": fake_sd}),
            patch.object(mp3_acm, "get_msacm32", return_value=spy_msacm),
            patch.object(skynet_sound, "get_msacm32", return_value=spy_msacm),
        ):
            def _run():
                result_box.append(speech.play("Прерываемая длинная фраза.", opts, cancel))

            worker = threading.Thread(target=_run, daemon=True)
            worker.start()
            assert first_written.wait(3.0), "Stream never reached first write"
            assert stream_sleeping.wait(3.0), "Stream never reached idle wait"
            t_cancel = time.perf_counter()
            cancel.set()
            worker.join(timeout=2.0)
            cancel_ms = (time.perf_counter() - t_cancel) * 1000.0

        assert not worker.is_alive(), "Worker hung after cancel.set()"
        assert result_box == [False], f"Expected False on cancel, got {result_box}"
        assert cancel_ms < 100.0, f"Mid-stream cancellation took {cancel_ms:.1f} ms (limit < 100 ms)"
        assert "abort" in sink["events"] and "close" in sink["events"], f"Expected abort+close: {sink['events']}"
        assert stream_cancelled.is_set(), "Asyncio stream task was not cancelled"
        assert acm_counts == {"open": 1, "prepare": 1, "unprepare": 1, "close": 1}, f"HACMSTREAM leak! {acm_counts}"
        assert cancel.speech_level == 0.0 and cancel.speech_db_fs == -60.0
        assert cancel.activity.playing is False
        assert not cache_dir.exists(), "Cancelled incomplete stream MUST NOT be cached on disk"

    return {
        "pass": True,
        "cancel_ms": round(cancel_ms, 2),
        "acm_counts": acm_counts,
        "out_aborted_and_closed": True,
        "incomplete_stream_not_cached": True,
    }


# =============================================================================
# GROUP 5: Assistant speech_level() during Core.SPEAKING + strict R40 mic_level()
# =============================================================================
def check_group5_speech_level_and_r40_gate(app: QApplication, assets: Assets, stand: Path) -> dict:
    now = [START_CLOCK]
    pname = "d093-levels-" + token()[:8]
    host, desk = _make_desktop(app, assets, pname, now, create=True, smoke=True)
    frame = make_mp3_frame_24k_mono(gain=200)

    observed_edge: list[tuple[Core, Mic, tuple[float, float], tuple[float, float]]] = []
    observed_local: list[tuple[Core, Mic, tuple[float, float], tuple[float, float]]] = []

    with closing(host):
        shell = _open_modern(app, desk)
        assert desk.speech_level() == (0.0, -60.0)
        assert desk.mic_level() == (0.0, -60.0)

        # 5A. Streaming Svetlana (Edge TTS) -> live speech_level() > 0 while Core.SPEAKING, mic_level() == (0.0, -60.0)!
        edge_in_write = threading.Event()
        edge_release = threading.Event()
        sink_edge: dict = {}

        class _LiveLevelEdgeComm:
            def __init__(self, text, **kwargs):
                pass

            async def stream(self):
                yield {"type": "audio", "data": frame * 6}

        def _on_edge_write(_raw: bytes) -> None:
            if not edge_in_write.is_set():
                edge_in_write.set()
                edge_release.wait(3.0)

        fake_sd_edge = SimpleNamespace(
            RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_edge, on_write=_on_edge_write, **kw)
        )
        desk.options["voice"] = "edge"
        desk.options["gain"] = 85
        desk.set_spoken_mode("always")
        with patch.dict(
            sys.modules,
            {"edge_tts": SimpleNamespace(Communicate=_LiveLevelEdgeComm), "sounddevice": fake_sd_edge},
        ):
            desk.say("Проверка амплитуды Светланы.")
            _wait_until(app, edge_in_write.is_set, label="edge speech in write")
            vs = desk.voice_state()
            sl = desk.speech_level()
            ml = desk.mic_level()
            observed_edge.append((vs.core, vs.mic, sl, ml))
            assert vs.core == Core.SPEAKING and vs.mic == Mic.OFF, f"Unexpected VoiceState: {vs}"
            assert sl[0] > 0.0 and sl[1] > -60.0, f"Expected live speech_level > 0, got {sl}"
            assert ml == (0.0, -60.0), f"R40 VIOLATION: mic_level must be (0.0, -60.0), got {ml}"
            edge_release.set()
            _wait_until(app, lambda: desk.worker is None, label="edge speech done")

        assert desk.speech_level() == (0.0, -60.0), "speech_level must drop to 0 after speaking ends"
        assert desk.mic_level() == (0.0, -60.0)

        # 5B. Local voice (Speech.play with irina) -> live speech_level() > 0 while Core.SPEAKING, mic_level() == (0.0, -60.0)!
        local_in_write = threading.Event()
        local_release = threading.Event()
        sink_local: dict = {}

        def _on_local_write(_raw: bytes) -> None:
            if not local_in_write.is_set():
                local_in_write.set()
                local_release.wait(3.0)

        fake_sd_local = SimpleNamespace(
            RawOutputStream=lambda **kw: _TrackingRawOutputStream(sink=sink_local, on_write=_on_local_write, **kw)
        )
        desk.options["voice"] = "irina"
        desk.options["gain"] = 80
        with (
            patch.dict(sys.modules, {"sounddevice": fake_sd_local}),
            patch.object(desk.speech, "render", return_value=_make_wav_bytes(amplitude=14000, frames=3200)),
        ):
            desk.say("Проверка локального голоса.")
            _wait_until(app, local_in_write.is_set, label="local speech in write")
            vs_l = desk.voice_state()
            sl_l = desk.speech_level()
            ml_l = desk.mic_level()
            observed_local.append((vs_l.core, vs_l.mic, sl_l, ml_l))
            assert vs_l.core == Core.SPEAKING and vs_l.mic == Mic.OFF
            assert sl_l[0] > 0.0 and sl_l[1] > -60.0, f"Expected live local speech_level > 0, got {sl_l}"
            assert ml_l == (0.0, -60.0), f"R40 VIOLATION during local speech: {ml_l}"
            local_release.set()
            _wait_until(app, lambda: desk.worker is None, label="local speech done")

        assert desk.speech_level() == (0.0, -60.0)

        # 5C. AudioRun.set() and finish() zero speech_level; non-SPEAKING states force Desktop.speech_level() == (0.0, -60.0)
        run = AudioRun("speak")
        run.set_speech_level(0.75, -12.0)
        assert run.speech_level == 0.75 and run.speech_db_fs == -12.0
        run.set()
        assert run.speech_level == 0.0 and run.speech_db_fs == -60.0
        run.set_speech_level(0.5, -20.0)
        assert run.speech_level == 0.0 and run.speech_db_fs == -60.0  # ignored once cancelled

        run2 = AudioRun("speak")
        run2.set_speech_level(0.8, -10.0)
        run2.finish(False)
        assert run2.speech_level == 0.0 and run2.speech_db_fs == -60.0

        # Even if stop_event holds stale speech_level while worker is active in Core.LISTENING/PROCESSING -> MUST be (0.0, -60.0)!
        fake_run = AudioRun("listen")
        fake_run.activity.mic = Mic.COMMAND
        fake_run.set_speech_level(0.9, -6.0)
        fake_run.set_level(0.4, -25.0)
        prev_worker, prev_stop = desk.worker, desk.stop_event
        try:
            desk.worker = object()
            desk.stop_event = fake_run
            assert desk.voice_state().core != Core.SPEAKING
            assert desk.speech_level() == (0.0, -60.0), "Non-SPEAKING core must force speech_level=(0.0, -60.0)"
            assert desk.mic_level()[0] > 0.0, "mic_level should remain active during Mic.COMMAND"

            # When mic is OFF during Core.SPEAKING, stale fake_run.level MUST STILL return mic_level==(0.0, -60.0)!
            speak_run = AudioRun("speak")
            speak_run.activity.playing = True
            speak_run.activity.mic = Mic.OFF
            speak_run.set_level(0.9, -5.0)
            speak_run.set_speech_level(0.6, -18.0)
            desk.stop_event = speak_run
            assert desk.voice_state().core == Core.SPEAKING
            assert desk.speech_level() == (0.6, -18.0)
            assert desk.mic_level() == (0.0, -60.0), "R40 gate must hold even with stale AudioRun.level!"
        finally:
            desk.worker, desk.stop_event = prev_worker, prev_stop

        assert shell is not None
        desk.exit()
        _pump(app)

    return {
        "pass": True,
        "edge_speech_level_live": [round(observed_edge[0][2][0], 4), round(observed_edge[0][2][1], 2)],
        "local_speech_level_live": [round(observed_local[0][2][0], 4), round(observed_local[0][2][1], 2)],
        "r40_mic_level_zero_during_speaking": True,
        "non_speaking_speech_level_zero": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.3 streaming Svetlana Edge TTS, msacm32, LRU cache & speech_level checks")
    parser.add_argument("--stand", type=Path, default=Path("D:/SkynetVS-Lab/B16-afe96736"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    stand = args.stand.resolve()
    check(stand.is_dir() and (skynet_profile.LAB in stand.parents or stand == skynet_profile.LAB), "stand")
    assets = Assets(stand / "assets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])

    report: dict[str, object] = {}
    with _isolated_stand(stand):
        report["group1_real_msacm32_decoder"] = check_group1_real_msacm32_decoder(assets)
        report["group2_streaming_before_turn_end_and_fallbacks"] = check_group2_streaming_before_turn_end_and_fallbacks(assets)
        report["group3_lru_cache_and_prewarm"] = check_group3_lru_cache_and_prewarm(app, assets, stand)
        report["group4_instant_cancel_and_acm_cleanup"] = check_group4_instant_cancel_and_acm_cleanup(assets, stand)
        report["group5_speech_level_and_r40_gate"] = check_group5_speech_level_and_r40_gate(app, assets, stand)

    summary = {"pass": all(v.get("pass") is True for v in report.values()), "groups": report}
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
