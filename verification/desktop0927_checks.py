"""Regression checks for Desktop 0.9.27 Lab (Live Dictation 3.1).

Groups:
1. Whisper initial_prompt != hotwords separation, punctuated Russian prompt + session tail,
   gentle dictation VAD (threshold=0.22, speech_pad_ms=550), and SHA-256 sync between
   ops/stt_daemon.py and D:\\SkynetVS-Lab\\desktop-b-runtime\\stt-engine-v1\\stt_daemon.py.
2. resolve_dictation_junction_v2 on Sergey's real 0.9.26 live chains #1 and #2, double-space
   prevention, and live streaming LCP patch turning ". При" into ", при этом начинает".
3. _DictationAudioSession seamless handoff (0 ms lost samples between consecutive hear() turns),
   immediate close on DICTATION_MODE_OFF / cancel / close_dictation_session / 1.2 s idle watchdog,
   and R40 mic level (0.0, -60.0) reset when detached.
4. Smart Shift+Enter vs Enter: atomic SendInput(4) send_shift_enter() for soft_newline/soft_paragraph
   in chat/browser/Electron-IDE apps, and regular send_virtual_key(VK_RETURN) in Notepad or hard_enter.
"""
from __future__ import annotations

import ast
import hashlib
import os
from pathlib import Path
import struct
import sys
import threading
import time
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skynet import native as nv
from skynet import sound
from skynet.nlu import stt_local_v2 as stt_v2


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _make_tone_block(amp: int = 8000, n_samples: int = 800) -> bytes:
    # Alternating +/- amp produces high-energy voice-like RMS without impulse crest spike.
    samples = [(amp if (i // 8) % 2 == 0 else -amp) for i in range(n_samples)]
    return struct.pack(f"<{n_samples}h", *samples)


def _make_silence_block(n_samples: int = 800) -> bytes:
    return b"\x00\x00" * n_samples


def check_group1_prompt_and_vad() -> None:
    daemon_src = ROOT / "ops" / "stt_daemon.py"
    assert daemon_src.is_file(), "ops/stt_daemon.py missing"
    text = daemon_src.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(daemon_src))

    # Verify Whisper transcribe never assigns hotwords to initial_prompt.
    whisper_cls = next(
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "_WhisperGpuBackend"
    )
    transcribe_fn = next(
        n for n in whisper_cls.body if isinstance(n, ast.FunctionDef) and n.name == "transcribe"
    )
    arg_names = [a.arg for a in transcribe_fn.args.kwonlyargs]
    assert "initial_prompt" in arg_names and "dictation" in arg_names, arg_names
    assert "initial_prompt=hw" not in text, "hotwords must never be passed as initial_prompt"
    assert "initial_prompt=prompt" in text, "initial_prompt=prompt missing"
    assert '"threshold": 0.22' in text and '"speech_pad_ms": 550' in text
    assert '"threshold": 0.38' in text and '"speech_pad_ms": 400' in text
    assert "vad_thr = 0.22 if dictation else 0.30" in text

    # Check context tail helpers & prompt builder.
    stt_v2.clear_dictation_context_tail_v2()
    base_prompt = stt_v2.build_dictation_initial_prompt_v2("")
    assert "Привет, Сергей!" in base_prompt and "." in base_prompt and "," in base_prompt
    stt_v2.set_dictation_context_tail_v2("Проверяю новую сборку.   Мне кажется, что-то пошло не так")
    tail_prompt = stt_v2.build_dictation_initial_prompt_v2(stt_v2.get_dictation_context_tail_v2())
    assert len(tail_prompt) <= 240
    assert tail_prompt.startswith(base_prompt)
    assert "Мне кажется, что-то пошло не так" in tail_prompt
    # Very long tail respects word boundary & max_chars=240.
    long_tail = " ".join([f"слово{i}" for i in range(60)])
    long_prompt = stt_v2.build_dictation_initial_prompt_v2(long_tail, max_chars=240)
    assert len(long_prompt) <= 240 and long_prompt.endswith("слово59")
    stt_v2.clear_dictation_context_tail_v2()
    assert stt_v2.get_dictation_context_tail_v2() == ""

    # Verify NeuralVadSegmenter dictation defaults (0.9.27: 14 blocks = 700 ms, pre_roll = 9 = 450 ms).
    vad_dict = stt_v2.NeuralVadSegmenter(mode="dictation")
    assert vad_dict.end_silence_blocks == 14, vad_dict.end_silence_blocks
    assert vad_dict.pre_roll.maxlen == 9, vad_dict.pre_roll.maxlen
    vad_cmd = stt_v2.NeuralVadSegmenter(mode="command_window")
    assert vad_cmd.end_silence_blocks in (8, 10) and vad_cmd.pre_roll.maxlen == 7
    vad_addr = stt_v2.NeuralVadSegmenter(mode="addressed")
    assert vad_addr.end_silence_blocks in (8, 11) and vad_addr.pre_roll.maxlen == 7

    # Verify LocalNeuralSttEngine sends separate initial_prompt & dictation flag to worker.
    eng = stt_v2.LocalNeuralSttEngine(mode="whisper_gpu")
    captured: list[dict] = []

    def fake_transcribe(pcm, **kw):
        captured.append(kw)
        return stt_v2.SttResult(text="ок", backend="whisper_gpu", decode_ms=12.0, audio_s=1.0)

    with (
        mock.patch.object(eng._whisper, "available", return_value=True),
        mock.patch.object(eng._whisper, "transcribe_pcm16", side_effect=fake_transcribe),
        mock.patch.object(eng._parakeet, "is_running", return_value=False),
    ):
        stt_v2.set_dictation_context_tail_v2("Проверка контекста")
        eng.transcribe_dictation_pcm16(b"\x01\x02" * 400, hotwords="Скайнет, Блокнот")
        eng.transcribe_pcm16(b"\x01\x02" * 400, hotwords="Скайнет, Блокнот", dictation=False)
        stt_v2.clear_dictation_context_tail_v2()

    assert len(captured) == 2
    assert captured[0]["dictation"] is True
    assert captured[0]["hotwords"] == "Скайнет, Блокнот"
    assert "Привет, Сергей!" in captured[0]["initial_prompt"]
    assert "Проверка контекста" in captured[0]["initial_prompt"]
    assert captured[0]["initial_prompt"] != captured[0]["hotwords"]
    assert captured[1]["dictation"] is False
    assert captured[1]["initial_prompt"] == ""

    # Runtime SHA-256 sync check (skip only when sandbox denies access to D:).
    runtime_daemon = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\stt-engine-v1\stt_daemon.py")
    runtime_hash = None
    try:
        if runtime_daemon.is_file():
            runtime_hash = _sha256_file(runtime_daemon)
    except OSError:
        runtime_hash = None
    if runtime_hash is not None:
        assert _sha256_file(daemon_src) == runtime_hash, (
            "ops/stt_daemon.py and runtime stt_daemon.py SHA-256 mismatch"
        )
    print("PASS group1_prompt_and_vad")


def _join_chain(phrases: list[str]) -> str:
    acc = ""
    for p in phrases:
        lead, body = stt_v2.resolve_dictation_junction_v2(acc, p)
        acc += lead + body
    return acc


def check_group2_junction_and_streaming() -> None:
    chain1 = [
        "  Привет, Архитектор! ",
        "Проверяю новую сборку",
        "Мне кажется, что-то пошло не так",
        "Он не всегда точки расставляет в конце предложения",
        "При этом начинает с заглавной буквы.",
        "  Это я ввел с помощью диктовки",
    ]
    expected1 = (
        "Привет, Архитектор! Проверяю новую сборку. "
        "Мне кажется, что-то пошло не так. "
        "Он не всегда точки расставляет в конце предложения, при этом начинает с заглавной буквы. "
        "Это я ввел с помощью диктовки"
    )
    got1 = _join_chain(chain1)
    assert got1 == expected1, f"chain1 mismatch:\n  got: {got1!r}\n  exp: {expected1!r}"
    assert "  " not in got1

    chain2 = [
        "Когда я прошу перевести на новую строку",
        "то нажимается Enter",
        "И в некоторых приложениях это отправляет сообщения",
        "Но я делаю эту проблему через Shift",
        "Забавно, но потом что-нибудь придумаем",
    ]
    expected2 = (
        "Когда я прошу перевести на новую строку, то нажимается Enter. "
        "И в некоторых приложениях это отправляет сообщения, но я делаю эту проблему через Shift. "
        "Забавно, но потом что-нибудь придумаем"
    )
    got2 = _join_chain(chain2)
    assert got2 == expected2, f"chain2 mismatch:\n  got: {got2!r}\n  exp: {expected2!r}"
    assert "  " not in got2

    # Edge cases: opening quote/paren, terminal punct with closing quote, Latin identifier preserved.
    assert stt_v2.resolve_dictation_junction_v2("Открываю (", "test") == ("", "test")
    assert stt_v2.resolve_dictation_junction_v2("Он сказал «Привет!»", "это тест") == (" ", "Это тест")
    assert stt_v2.resolve_dictation_junction_v2("Готово.", "devtunnel работает") == (" ", "devtunnel работает")
    # Stage A.2: mid-sentence lowercase continuation after pause (no false period!).
    assert _join_chain(["Проверяю сборку", "в некоторых случаях"]) == "Проверяю сборку в некоторых случаях"
    assert _join_chain(["Проверяю сборку", "и смотрю результат"]) == "Проверяю сборку и смотрю результат"
    assert _join_chain(["Проверяю сборку", "Мне кажется"]) == "Проверяю сборку. Мне кажется"

    # Live streaming junction rewrite: ". При" -> ", при этом начинает" via LCP patch.
    win_obj = nv.Windows.__new__(nv.Windows)
    win_obj.ergonomic = True
    win_obj.field = None
    win_obj.dictation = ("ergonomic_free",)
    win_obj._live_dictation_state = nv.Windows._fresh_live_dictation_state()
    win_obj._last_live_dictation_finish = None
    win_obj._pending_enter_mode = "hard_enter"

    win_obj._live_dictation_state["session_last_hwnd"] = 4242
    win_obj._live_dictation_state["session_last_tail"] = "в конце предложения"
    win_obj._live_dictation_state["session_needs_space"] = True

    buffer = ["в конце предложения"]

    def fake_send_unicode(txt: str, **_kw):
        buffer.append(txt)
        return len(txt) * 2

    def fake_backspaces(n: int, **_kw):
        rem = n
        while rem > 0 and buffer:
            top = buffer[-1]
            if len(top) <= rem:
                rem -= len(top)
                buffer.pop()
            else:
                buffer[-1] = top[:-rem]
                rem = 0
        return n * 2

    fake_target = (4242, 999, "RichEditD2DPT", "Безымянный — Блокнот", "notepad.exe")
    fake_key = (4242, 999, 100)

    with (
        mock.patch.object(nv, "resolve_external_input_target", return_value=(fake_key, fake_target, False)),
        mock.patch.object(nv, "_ensure_external_focus", return_value=True),
        mock.patch.object(nv.Windows, "_live_dictation_focus_still_matches", return_value=True),
        mock.patch.object(nv, "send_unicode_text", side_effect=fake_send_unicode),
        mock.patch.object(nv, "send_backspaces_fast", side_effect=fake_backspaces),
        mock.patch.object(nv.time, "sleep", return_value=None),
    ):
        r1 = win_obj.apply_live_dictation_preview("u1", 1, "При")
        assert r1["committed"] == ". При", r1
        assert "".join(buffer) == "в конце предложения. При", "".join(buffer)

        r2 = win_obj.apply_live_dictation_preview("u1", 2, "При этом начинает")
        assert r2["committed"] == ", при этом начинает", r2
        assert r2["erased"] == 5, r2
        assert "".join(buffer) == "в конце предложения, при этом начинает", "".join(buffer)

    stt_v2.clear_dictation_context_tail_v2()
    print("PASS group2_junction_and_streaming")


def check_group3_seamless_audio_session() -> None:
    created: list[_FakeStream] = []

    class _FakeStream:
        def __init__(self, *, device, samplerate, channels, dtype, blocksize, callback):
            self.device = device
            self.callback = callback
            self.closed = False
            self.started = False
            created.append(self)

        def start(self):
            self.started = True

        def close(self, ignore_errors=False):
            self.closed = True

        def push(self, pcm: bytes):
            if not self.closed:
                self.callback(pcm, 800, None, 0)

    class _FakeCancel:
        def __init__(self):
            self._ev = threading.Event()
            self.activity = SimpleNamespace(mic=sound.Mic.OFF)
            self.level = 0.0
            self.db_fs = -60.0

        def is_set(self):
            return self._ev.is_set()

        def set(self):
            self._ev.set()

        def set_level(self, lvl, db):
            self.level = float(lvl)
            self.db_fs = float(db)

    fake_sd = SimpleNamespace(
        RawInputStream=_FakeStream,
        CallbackStop=RuntimeError,
        CallbackAbort=RuntimeError,
    )

    with mock.patch.dict(sys.modules, {"sounddevice": fake_sd}):
        # 1. Handoff with 0 lost blocks between two turns.
        sess = sound._DictationAudioSession((1, "mic", 16000), idle_timeout_s=1.2)
        assert len(created) == 1 and created[0].started
        stream = created[0]

        c1 = _FakeCancel()
        tone_a = _make_tone_block(7000)
        tone_b = _make_tone_block(9000)
        stream.push(tone_a)
        it1 = sess.iter_blocks(c1, max_seconds=5.0)
        got_a = next(it1)
        assert got_a == tone_a
        assert c1.activity.mic == sound.Mic.COMMAND
        it1.close()
        # R40: detached cancel reset immediately.
        assert (c1.level, c1.db_fs) == (0.0, -60.0)
        assert c1.activity.mic == sound.Mic.OFF
        assert not sess.is_closed

        # Push blocks BETWEEN turn 1 and turn 2 ("при этом" start).
        between_blocks = [_make_tone_block(6000 + i * 100) for i in range(4)]
        for blk in between_blocks:
            stream.push(blk)

        c2 = _FakeCancel()
        it2 = sess.iter_blocks(c2, max_seconds=5.0)
        got_between = [next(it2) for _ in range(4)]
        assert got_between == between_blocks, "lost samples between dictation turns"
        assert not sess.is_closed

        # 2. Immediate close on cancel.
        c2.set()
        try:
            next(it2)
        except ValueError:
            pass
        it2.close()
        assert sess.is_closed and stream.closed
        assert (c2.level, c2.db_fs) == (0.0, -60.0)
        assert c2.activity.mic == sound.Mic.OFF

        # 3. Idle watchdog is NOT armed inside iter_blocks (so cold beam=2 decode stays alive),
        #    and IS armed via arm_idle_watchdog() after hear() returns.
        sess_idle = sound._DictationAudioSession((1, "mic", 16000), idle_timeout_s=0.12)
        c3 = _FakeCancel()
        created[-1].push(tone_a)
        it3 = sess_idle.iter_blocks(c3, max_seconds=5.0)
        assert next(it3) == tone_a
        it3.close()
        assert not sess_idle.is_closed
        time.sleep(0.25)
        assert not sess_idle.is_closed, "watchdog must NOT close session before hear() finishes decoding"
        sess_idle.arm_idle_watchdog()
        assert not sess_idle.is_closed
        time.sleep(0.30)
        assert sess_idle.is_closed, "watchdog must close session after arm_idle_watchdog()"

        # 3b. input_stalled after >= 1.2 s with no blocks.
        sess_stall = sound._DictationAudioSession((1, "mic", 16000), idle_timeout_s=1.2)
        c_stall = _FakeCancel()
        sess_stall._last_audio_at = time.monotonic() - 1.5
        it_stall = sess_stall.iter_blocks(c_stall, max_seconds=5.0)
        try:
            with mock.patch.object(sound.time, "monotonic", side_effect=[
                sess_stall._last_audio_at + 1.5,
                sess_stall._last_audio_at + 1.5,
                sess_stall._last_audio_at + 1.5,
                sess_stall._last_audio_at + 2.8,
            ]):
                next(it_stall)
            raise AssertionError("expected input_stalled")
        except ValueError as exc:
            assert str(exc) == "input_stalled", str(exc)
        assert sess_stall.is_closed

        # 3c. input_overrun on overflow flag.
        sess_ovr = sound._DictationAudioSession((1, "mic", 16000), idle_timeout_s=1.2)
        sess_ovr._overflow = True
        c_ovr = _FakeCancel()
        it_ovr = sess_ovr.iter_blocks(c_ovr, max_seconds=5.0)
        try:
            next(it_ovr)
            raise AssertionError("expected input_overrun")
        except ValueError as exc:
            assert str(exc) == "input_overrun", str(exc)
        assert sess_ovr.is_closed

        # 3d. R40: close() error sets Mic.UNKNOWN and re-raises.
        sess_err = sound._DictationAudioSession((1, "mic", 16000), idle_timeout_s=1.2)
        c_err = _FakeCancel()
        sess_err._active_cancel = c_err
        def _boom_close(ignore_errors=False):
            raise RuntimeError("wasapi_close_failed")
        sess_err._stream.close = _boom_close
        try:
            sess_err.close()
            raise AssertionError("expected close error")
        except RuntimeError as exc:
            assert "wasapi_close_failed" in str(exc)
        assert c_err.activity.mic == sound.Mic.UNKNOWN

        # 3e. close_input raises cancelled when cancel is set.
        c_ci = _FakeCancel()
        c_ci.set()
        ci_closed = [False]
        class _DummyGen:
            def close(self):
                ci_closed[0] = True
        try:
            sound.close_input(_DummyGen(), c_ci)
            raise AssertionError("expected cancelled from close_input")
        except ValueError as exc:
            assert str(exc) == "cancelled", str(exc)
        assert ci_closed[0] is True

        # 4. Exit command helper check.
        assert sound._is_dictation_exit_command("заверши диктовку") is True
        assert sound._is_dictation_exit_command("Заверши диктовку.") is True
        assert sound._is_dictation_exit_command("Останови диктовку") is True
        assert sound._is_dictation_exit_command("буквально заверши диктовку") is False
        assert sound._is_dictation_exit_command("при этом начинает") is False

        # 5. Stage A.2: cancel.set() during utterance() inside Speech.hear() closes session immediately (0 ms).
        sp = sound.Speech.__new__(sound.Speech)
        sp._dictation_audio_lock = threading.Lock()
        sp._dictation_audio_session = None
        sp._dictation_active_provider = lambda: True
        sp._zero_vosk_enabled = lambda: True
        sp.load = lambda _m: None
        c_hear = _FakeCancel()
        sess_hear = sound._DictationAudioSession((1, "mic", 16000), idle_timeout_s=1.2)
        sp._dictation_audio_session = sess_hear
        def _cancel_in_utterance(stream, cancel, **_kw):
            cancel.set()
            return ""
        sp.utterance = _cancel_in_utterance
        with (
            mock.patch.object(sound, "input_binding", return_value=(1, "mic", 16000)),
            mock.patch.object(sound, "_should_use_dictation_audio_session", return_value=True),
        ):
            try:
                sp.hear({"model": "small", "device": "mic", "seconds": 5, "ergonomic_chain": True}, c_hear)
            except ValueError as exc:
                assert str(exc) == "cancelled", str(exc)
        assert sess_hear.is_closed, "session must close immediately on cancel during utterance()"
        assert sp._dictation_audio_session is None

    print("PASS group3_seamless_audio_session")


def check_group4_smart_shift_enter() -> None:
    # Classification & normalization checks.
    assert stt_v2.normalize_dictation_control_v2("новая строка") == "новая строка"
    assert stt_v2.normalize_dictation_control_v2("перенос строки") == "новая строка"
    assert stt_v2.normalize_dictation_control_v2("с новой строки") == "новая строка"
    assert stt_v2.normalize_dictation_control_v2("переведи на новую строку") == "новая строка"
    assert stt_v2.normalize_dictation_control_v2("новый абзац") == "новая строка"
    assert stt_v2.normalize_dictation_control_v2("с нового абзаца") == "новая строка"
    assert stt_v2.normalize_dictation_control_v2("буквально новая строка") is None

    # Streaming control prefix suppression checks (0.9.27 A.1).
    for pref in ("с новой", "с нового абзаца", "переведи на новую", "нажми энтер", "нажми enter", "нажми клавиш"):
        assert stt_v2.is_dictation_control_prefix_v2(pref) is True, f"prefix not blocked: {pref!r}"

    # _apply_dict_off closes audio session immediately.
    w_off = nv.Windows.__new__(nv.Windows)
    w_off.ergonomic = True
    w_off.field = None
    w_off.dictation = ("ergonomic_free",)
    w_off._live_dictation_state = nv.Windows._fresh_live_dictation_state()
    w_off._pending_enter_mode = "hard_enter"
    closed_cnt = [0]
    w_off.ui = SimpleNamespace(speech=SimpleNamespace(close_dictation_session=lambda: closed_cnt.__setitem__(0, closed_cnt[0] + 1)))
    w_off.plan("DICTATION_MODE_OFF", "", "op-off").apply()
    assert w_off.dictation is None and closed_cnt[0] == 1

    assert stt_v2.classify_dictation_enter_mode_v2("новая строка") == "soft_newline"
    assert stt_v2.classify_dictation_enter_mode_v2("перенос строки") == "soft_newline"
    assert stt_v2.classify_dictation_enter_mode_v2("с новой строки") == "soft_newline"
    assert stt_v2.classify_dictation_enter_mode_v2("новый абзац") == "soft_paragraph"
    assert stt_v2.classify_dictation_enter_mode_v2("нажми энтер") == "hard_enter"
    assert stt_v2.classify_dictation_enter_mode_v2("ввод") == "hard_enter"
    assert stt_v2.classify_dictation_enter_mode_v2("энтер") == "hard_enter"

    # Atomic SendInput(4) structure check for send_shift_enter().
    captured_inputs: list[tuple[int, list[tuple[int, int, int]]]] = []

    class _FakeUser32:
        def SendInput(self, count, arr, cb):
            events = []
            for i in range(count):
                ki = arr[i].union.ki
                events.append((int(ki.wVk), int(ki.wScan), int(ki.dwFlags)))
            captured_inputs.append((int(count), events))
            return int(count)

    with mock.patch.object(nv, "_get_send_user32", return_value=_FakeUser32()):
        sent = nv.send_shift_enter()
    assert sent == 4
    assert len(captured_inputs) == 1
    cnt, evs = captured_inputs[0]
    assert cnt == 4
    assert evs == [
        (0x10, 0x2A, 0),
        (0x0D, 0x1C, 0),
        (0x0D, 0x1C, nv._KEYEVENTF_KEYUP),
        (0x10, 0x2A, nv._KEYEVENTF_KEYUP),
    ], evs

    # Routing check across Antigravity.exe, Telegram.exe, chrome.exe, Notepad.exe.
    def _run_enter(app_image: str, enter_mode: str) -> tuple[int, int]:
        w = nv.Windows.__new__(nv.Windows)
        w.ergonomic = True
        w.field = None
        w.dictation = ("ergonomic_free",)
        w._live_dictation_state = nv.Windows._fresh_live_dictation_state()
        w._live_dictation_state["session_last_tail"] = "предыдущая строка"
        w._live_dictation_state["session_needs_space"] = True
        w._last_live_dictation_finish = None
        w._pending_enter_mode = "hard_enter"
        w.set_pending_enter_mode(enter_mode)
        target = (777, 888, "Chrome_WidgetWin_1", app_image, app_image)
        key = (777, 888, 123)
        shift_calls = [0]
        ret_calls = [0]
        with (
            mock.patch.object(nv, "resolve_external_input_target", return_value=(key, target, False)),
            mock.patch.object(nv, "_ensure_external_focus", return_value=True),
            mock.patch.object(nv, "friendly_app_name", return_value=app_image),
            mock.patch.object(nv.win, "same", return_value=True),
            mock.patch.object(nv.win.u, "IsWindowVisible", return_value=1),
            mock.patch.object(nv.win, "_focus_key", return_value=key),
            mock.patch.object(nv, "send_shift_enter", side_effect=lambda: shift_calls.__setitem__(0, shift_calls[0] + 1) or 4),
            mock.patch.object(nv, "send_virtual_key", side_effect=lambda vk: ret_calls.__setitem__(0, ret_calls[0] + 1) or 2),
            mock.patch.object(nv.time, "sleep", return_value=None),
        ):
            plan = w.plan("PRESS_ENTER", "", "op-1")
            plan.apply()
        assert w._live_dictation_state["session_last_tail"] == ""
        assert w._live_dictation_state["session_needs_space"] is False
        assert w._pending_enter_mode == "hard_enter"
        return shift_calls[0], ret_calls[0]

    assert _run_enter("Antigravity.exe", "soft_newline") == (1, 0)
    assert _run_enter("Telegram.exe", "soft_newline") == (1, 0)
    assert _run_enter("chrome.exe", "soft_newline") == (1, 0)
    assert _run_enter("Antigravity.exe", "soft_paragraph") == (2, 0)
    assert _run_enter("Antigravity.exe", "hard_enter") == (0, 1)
    assert _run_enter("Notepad.exe", "soft_newline") == (0, 1)
    assert _run_enter("Notepad.exe", "soft_paragraph") == (0, 2)

    # Stage A.2: PRESS_BACKSPACE trims session_last_tail synchronously.
    def _run_backspace(initial_tail: str) -> str:
        w = nv.Windows.__new__(nv.Windows)
        w.ergonomic = True
        w.field = None
        w.dictation = ("ergonomic_free",)
        w._live_dictation_state = nv.Windows._fresh_live_dictation_state()
        w._live_dictation_state["session_last_tail"] = initial_tail
        w._live_dictation_state["session_needs_space"] = bool(initial_tail)
        w._pending_enter_mode = "hard_enter"
        target = (777, 888, "RichEditD2DPT", "Notepad", "Notepad.exe")
        key = (777, 888, 123)
        with (
            mock.patch.object(nv, "resolve_external_input_target", return_value=(key, target, False)),
            mock.patch.object(nv, "_ensure_external_focus", return_value=True),
            mock.patch.object(nv, "friendly_app_name", return_value="Notepad"),
            mock.patch.object(nv.win, "same", return_value=True),
            mock.patch.object(nv.win.u, "IsWindowVisible", return_value=1),
            mock.patch.object(nv.win, "_focus_key", return_value=key),
            mock.patch.object(nv, "send_virtual_key", return_value=2),
        ):
            w.plan("PRESS_BACKSPACE", "", "op-bs").apply()
        return str(w._live_dictation_state["session_last_tail"])

    assert _run_backspace("Привет.") == "Привет"
    assert _run_backspace("Я") == ""
    assert stt_v2.resolve_dictation_junction_v2("", "Слово") == ("", "Слово")

    # End-to-end voice.receive("Новый абзац.") -> handle_voice_result -> send_shift_enter x2 in Antigravity.exe.
    try:
        from PySide6.QtCore import QRect
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("PASS group4_smart_shift_enter (Qt shell skipped: no PySide6)")
        return

    from skynet.assets import Assets
    from skynet.desk import DEFAULTS, Desktop
    from skynet.host import Host
    from skynet.interface import Console
    from skynet.language import Understanding
    from skynet import profile as skynet_profile
    from skynet.profile import set_lab_root
    from skynet.ui.desktop_shell import ProductionDesktopShell
    import tempfile

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    stand = Path(r"D:\SkynetVS-Lab\Desktop0927-Lab-20261225")
    if not (stand / "assets").is_dir():
        stand = Path(r"D:\SkynetVS-Lab\B16-afe96736")
    assets = Assets(stand / "assets")
    prev_root = skynet_profile.LAB
    with tempfile.TemporaryDirectory(prefix="d0927_e2e_") as td:
        set_lab_root(Path(td))
        try:
            opts = dict(DEFAULTS, voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100)
            host = Host(
                "d0927-g4",
                create=True,
                clock=lambda: 1_700_000_000,
                platform=nv.Windows(assets, Understanding(), opts),
                policy="ergonomic",
            )
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            try:
                desk.port.ergonomic = True
                desk.port.field = None
                desk.port.dictation = ("ergonomic_free",)
                target = [777, 888, 999, "Antigravity", "Antigravity.exe"]
                key = (777, 1, 888, 999, "Antigravity")
                shift_calls = [0]
                ret_calls = [0]
                with (
                    mock.patch.object(nv, "resolve_external_input_target", return_value=(key, target, False)),
                    mock.patch.object(nv, "_ensure_external_focus", return_value=True),
                    mock.patch.object(nv, "friendly_app_name", return_value="Antigravity"),
                    mock.patch.object(nv.win, "same", return_value=True),
                    mock.patch.object(nv.win.u, "IsWindowVisible", return_value=1),
                    mock.patch.object(nv.win, "_focus_key", return_value=key),
                    mock.patch.object(nv, "send_shift_enter", side_effect=lambda: shift_calls.__setitem__(0, shift_calls[0] + 1) or 4),
                    mock.patch.object(nv, "send_virtual_key", side_effect=lambda vk: ret_calls.__setitem__(0, ret_calls[0] + 1) or 2),
                    mock.patch.object(nv.time, "sleep", return_value=None),
                ):
                    win_ticket = desk.client.voice.open(wake=False)
                    r = desk.client.voice.receive(win_ticket.id, "Новый абзац.", final=True)
                    assert r and "review" in r, r
                    shell.handle_voice_result(r, raw_result="Новый абзац.")
                    app.processEvents()
                assert shift_calls[0] == 2 and ret_calls[0] == 0, (shift_calls[0], ret_calls[0])
            finally:
                shell.shutdown()
                desk.exit()
                host.close()
        finally:
            skynet_profile.LAB = prev_root

    print("PASS group4_smart_shift_enter")


def main() -> int:
    check_group1_prompt_and_vad()
    check_group2_junction_and_streaming()
    check_group3_seamless_audio_session()
    check_group4_smart_shift_enter()
    print("OK desktop0927_checks: 4/4 groups passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
