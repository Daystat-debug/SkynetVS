"""Desktop 0.9.42 Lab (`build98-lab-0942`) Stage A verification suite & 125% DPI renderer.

Group 1 — Runtime & UI Conservation of Experimental 0.9.41 Voice Features (`EXPERIMENTAL_SPEAKER_ID_LOCKED=True`,
          `EXPERIMENTAL_VOICE_REGISTER_LOCKED=True`): 100% voice passthrough as `("owner", "")` even when
          `speaker_passport.json` has `enabled: true` on disk (file untouched), `effective_voice_register() == "day"`
          (`1.0x` gain, 0 night dampening), both blocks visible and disabled (`isEnabled() is False`) in `SettingsPage`
          Card 1 with strictly 3 visible top-level cards in `Zero-Vosk`.
Group 2 — 11th Local Model `qwen36-35b-a3b-gguf` (`Qwen3.6-35B-A3B`, Sparse MoE, `Apache-2.0`, `sv.py models` 11/11),
          byte-for-byte `ops/cognitive_daemon.py` sync, live `SkynetVSEngine.exe --role core --backend moe_35b` start
          with automatic hybrid `n_cpu_moe > 0`, per-process `DXGI VRAM <= 10 500 MiB`, clean Russian generation with
          0 `<think>` leaks, mutual VRAM eviction `cuda_8b <-> moe_35b`, gaming guard -> `cpu_1_7b`, and `0.0 MiB VRAM` park.
Group 3 — Brain Switcher (`"moe_35b"`, badge `"Qwen3.6-35B MoE"`) in `CoreChatPage` & `SettingsPage` + Context Window
          Selector `llm_ctx_size` (`4096 / 16384 / 32768`, `cpu_1_7b` clamped `<= 8192`, warm daemon restarted ONLY on
          actual change, proportional `CoreChatPage` history scaling) + 0-clipping / laptop height audit.
Group 4 — Fixed `_FRESHNESS_PATTERNS` + `is_currency_rate_query_v2`, deterministic `Nominal`/`Cur_Scale` bidirectional
          currency math (CBR + NBRB fallback, `100 RUB -> ~3.3..3.8 BYN`, strictly `< 10 BYN`, never `2850`), plus
          LIVE HTTPS query to `cbr-xml-daily.ru` and LIVE LLM answer on the control RUB->BYN conversion question.
Group 5 — 2 True 125% DPI (`QT_SCALE_FACTOR=1.25` + `C:\\Windows\\Fonts`) PNG Renders for visual inspection.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if Path(r"C:\Windows\Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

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

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QLabel

from skynet import lab_release, profile as skynet_profile
from skynet.assets import Assets, sha, verified
from skynet.desk import Desktop, settings as load_desk_settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.nlu.cognitive_core_v2 import (
    MAX_CPU_1_7B_CTX_SIZE,
    CognitiveCoreClientV2,
    build_cognitive_system_prompt,
    load_chat_ui_prefs,
)
from skynet.nlu.speaker_id_v2 import (
    EXPERIMENTAL_SPEAKER_ID_LOCKED,
    SPEAKER_ID_LOCKED_EXPLAIN_RU,
    SPEAKER_ID_LOCKED_HEADER_RU,
    SPEAKER_ID_LOCKED_REPLY_RU,
    STAGE_STRANGER_HINT_RU,
    SpeakerPassportStoreV2,
    speaker_passport_path,
)
from skynet.nlu.tts_local_v2 import (
    DEFAULT_LLM_CTX_SIZE,
    EXPERIMENTAL_VOICE_REGISTER_LOCKED,
    VALID_LLM_CTX_SIZES,
    VOICE_REGISTER_LOCKED_TOOLTIP_RU,
    load_voice_prefs,
    save_voice_prefs,
    voice_prefs_path,
)
from skynet.nlu.web_grounding_v2 import (
    CBR_DAILY_JSON_URL,
    NBRB_DAILY_JSON_URL,
    _default_https_fetch,
    fetch_web_grounding_v2,
    is_currency_rate_query_v2,
    needs_fresh_web_grounding_v2,
    parse_cbr_daily_rates_v2,
    parse_nbrb_daily_rates_v2,
)
from skynet.profile import token
from skynet.ui.desktop_shell import ProductionDesktopShell
from skynet.ui.state import SurfaceMode

START_CLOCK = 1_798_560_000
DEFAULT_STAND = Path(r"D:\SkynetVS-Lab\B16-afe96736")
RUNTIME_COG_MANIFEST = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\cognitive-engine-v2\engine_manifest.json")
RUNTIME_COG_DAEMON = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\cognitive-engine-v2\cognitive_daemon.py")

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

EXTRA_FROZEN_0942 = [
    "src/skynet/recording.py",
    "src/skynet/services.py",
    "ops/stt_daemon.py",
    "ops/espeech_daemon.py",
    "ops/recorder_v2.cpp",
    "ops/engine_host.cpp",
    "ops/installer_stub.cpp",
    "ops/installer_host.cpp",
]

CONTROL_RUB_BYN_QUESTION = (
    "какой курс российского рубля к белорусскому, сколько за 100 рублей России выйдет белорусских рублей?"
)


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _find_assets(stand: Path) -> Assets:
    for cand in (stand / "assets", DEFAULT_STAND / "assets"):
        try:
            if cand.is_dir():
                return Assets(cand)
        except OSError:
            pass
    return Assets(stand / "assets")


def _find_engine_assets_dir(stand: Path) -> Path:
    for cand in (
        stand / "assets",
        Path(r"D:\SkynetVS-Lab\Desktop0942-Lab-20261229\assets"),
        Path(r"D:\SkynetVS-Lab\Desktop0941-Lab-20261229\assets"),
        Path(r"D:\SkynetVS-Lab\Desktop0940-Lab-20261228\assets"),
        DEFAULT_STAND / "assets",
    ):
        try:
            if (cand / "SkynetVSEngine.exe").is_file():
                return cand
        except OSError:
            pass
    return DEFAULT_STAND / "assets"


@contextmanager
def _isolated_lab():
    lab_d = Path("D:/SkynetVS-Lab")
    base = None
    try:
        if lab_d.is_dir():
            base = lab_d
    except OSError:
        base = None
    with tempfile.TemporaryDirectory(prefix="d0942-", dir=base) as td:
        tmp = Path(td)
        old_lab = skynet_profile.LAB
        skynet_profile.LAB = tmp
        try:
            yield tmp
        finally:
            skynet_profile.LAB = old_lab


def _make_shell(
    app: QApplication,
    assets: Assets,
    name: str,
    now: list[int],
    *,
    create: bool = True,
    workarea: QRect = QRect(0, 0, 1536, 816),
    animated: bool = False,
    smoke: bool = True,
):
    port = Windows(assets, Understanding(), {})
    host = Host(name, create, platform=port, clock=lambda: now[0])
    host.set_policy("ergonomic")
    port.options.update(load_desk_settings(host.profile.path / "settings.json", ergonomic=True))
    port.options.update(dict(voice="edge", spoken=False, spoken_mode="off", gain=85, speed=100))
    desk = Desktop(Console(host), smoke=smoke)
    desk.poller.stop()
    shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=animated, workarea=workarea)
    desk.modern_active = True
    shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
    shell.stop_polling()
    _pump(app, 5)
    return host, desk, shell


# ===========================================================================
# GROUP 1: Conservation of Experimental 0.9.41 Features (`Speaker ID` & `voice_register`)
# ===========================================================================

def check_group1_conservation_0941(app: QApplication, assets: Assets) -> dict:
    assert lab_release.VERSION >= "0.9.42", f"Expected VERSION >= 0.9.42, got {lab_release.VERSION}"
    assert EXPERIMENTAL_SPEAKER_ID_LOCKED is True
    assert EXPERIMENTAL_VOICE_REGISTER_LOCKED is True

    for rel in FROZEN_PATHS_14 + EXTRA_FROZEN_0942:
        p = ROOT / rel
        if p.exists():
            res = subprocess.run(["git", "diff", "--quiet", "--", rel], cwd=ROOT, capture_output=True)
            assert res.returncode == 0, f"Frozen/protected path modified: {rel}"

    for rel in (
        "ops/cognitive_daemon.py",
        "src/skynet/lab_release.py",
        "src/skynet/sound.py",
        "src/skynet/nlu/__init__.py",
        "src/skynet/nlu/speaker_id_v2.py",
        "src/skynet/nlu/stt_local_v2.py",
        "src/skynet/nlu/tts_local_v2.py",
        "src/skynet/nlu/cognitive_core_v2.py",
        "src/skynet/nlu/web_grounding_v2.py",
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/theme.py",
        "verification/desktop0939_checks.py",
        "verification/desktop0941_checks.py",
        "verification/desktop0942_checks.py",
    ):
        raw_b = (ROOT / rel).read_bytes()
        assert b"\r\n" not in raw_b, f"CRLF detected in {rel}"

    owner_vec = [math.sin((i + 1) * 0.37) for i in range(192)]
    guest_vec = [math.cos((i + 1) * 0.53) for i in range(192)]
    stranger_vec = [math.sin((i + 1) * 1.91 + 0.7) for i in range(192)]

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0942-lock-" + token()[:8], now)
        prof_path = host.profile.path
        with closing(host):
            try:
                # Write `speaker_passport.json` on disk with `enabled: true` + `strict` + 2 profiles
                store = SpeakerPassportStoreV2(prof_path)
                p_o, _ = store.add_profile("Сергей", "owner", [owner_vec, owner_vec, owner_vec])
                p_g, _ = store.add_profile("Марина", "guest", [guest_vec, guest_vec])
                assert p_o is not None and p_g is not None
                store.set_strictness("strict")
                store.set_enabled(True)
                pp_file = speaker_passport_path(prof_path)
                raw_before = pp_file.read_bytes()

                # Write `voice_register = "night"` in `voice_prefs.json` and force 02:30 AM + gaming hint
                save_voice_prefs(prof_path, voice_register="night")
                shell._voice_register_local_dt_override = datetime(2026, 12, 30, 2, 30)
                shell._last_gaming_guard_parked = False

                # 1A. `effective_voice_register()` and `Speech._effective_tts_gain` ALWAYS stay `"day"` (1.0x gain)!
                assert shell.effective_voice_register() == "day"
                tts_opts = shell._build_voice_tts_options()
                assert desk.speech._effective_tts_gain(tts_opts) == 85
                shell._last_gaming_guard_parked = True
                assert shell.effective_voice_register() == "day"
                assert desk.speech._effective_tts_gain(shell._build_voice_tts_options()) == 85
                shell._last_gaming_guard_parked = False

                # 1B. `_evaluate_voice_speaker_gate` & `handle_voice_result` pass 100% of voice commands as ("owner", "")
                gate_dec = shell._evaluate_voice_speaker_gate(
                    {"status": "VOICE_SHELL_COMMAND", "text": "который час", "speaker_emb": stranger_vec},
                    raw_spoken="Скайнет, который час",
                    voice_perf=None,
                    raw_result=None,
                    cw_active=False,
                )
                assert gate_dec == (True, "owner", ""), f"Expected unconditional ('owner', ''), got {gate_dec}"

                desk.options["spoken_mode"] = "always"
                desk.options["spoken"] = True
                spoken_out: list[str] = []
                with patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_out.append(str(txt))), \
                     patch.object(desk, "say", side_effect=lambda txt, **_kw: spoken_out.append(str(txt))):
                    shell.handle_voice_result(
                        {
                            "status": "VOICE_SHELL_COMMAND",
                            "kind": "clock",
                            "target": "time",
                            "text": "который час",
                            "had_wake_prefix": True,
                            "speaker_emb": stranger_vec,
                            "speaker_duration_s": 1.7,
                        }
                    )
                    assert ":" in shell.state.last_result_text
                    assert shell.state.last_result_text != STAGE_STRANGER_HINT_RU
                    assert len(spoken_out) == 1

                    # Toggle filter command via shell & chat replies conservation notice and leaves file untouched
                    shell.submit_command("Скайнет, включи проверку голоса")
                    _pump(app, 3)
                    assert shell.state.last_result_text == SPEAKER_ID_LOCKED_REPLY_RU

                shell.expanded.resize(1180, 760)
                shell.expanded.show()
                shell.expanded.select_page("chat")
                _pump(app, 3)
                shell.chat_page.input.setPlainText("отключи проверку голоса")
                shell.chat_page.submit()
                _pump(app, 3)
                assert shell.chat_page.status_label.text() == SPEAKER_ID_LOCKED_REPLY_RU
                assert pp_file.is_file() and pp_file.read_bytes() == raw_before

                # 1C. `SettingsPage` Card 1 visual lock + strictly 3 visible top-level cards in Zero-Vosk
                shell.expanded.select_page("settings")
                sp = shell.settings_page
                sp.sync_from_options()
                _pump(app, 4)

                vis_top_cards = {
                    lbl.text()
                    for lbl in sp.findChildren(QLabel, "SectionCap")
                    if lbl.parent() is not None and lbl.parent().objectName() == "PanelCard" and lbl.isVisible()
                }
                assert vis_top_cards == {
                    "ГОЛОС И ОЗВУЧИВАНИЕ",
                    "ИНТЕРФЕЙС И КОМПАКТНАЯ СФЕРА",
                    "СЕТЬ, ЗВУК И СИСТЕМНЫЕ РАЗРЕШЕНИЯ",
                }, f"Expected strictly 3 top-level cards in Zero-Vosk, got {vis_top_cards}"

                reg_cb = sp._controls["voice_register"]
                assert reg_cb.isVisible() is True
                assert reg_cb.isEnabled() is False
                assert reg_cb.toolTip() == VOICE_REGISTER_LOCKED_TOOLTIP_RU

                assert sp.speaker_passport_panel.isVisible() is True
                assert sp.speaker_passport_header_label.text() == SPEAKER_ID_LOCKED_HEADER_RU
                assert sp.speaker_explain_label.text() == SPEAKER_ID_LOCKED_EXPLAIN_RU
                assert sp.chk_speaker_id.isVisible() is True
                assert sp.chk_speaker_id.isChecked() is False
                assert sp.chk_speaker_id.isEnabled() is False
                assert sp.cb_speaker_strictness.isEnabled() is False
                assert sp.btn_add_speaker_voice.isEnabled() is False
                assert not sp.speaker_wizard_frame.isVisible()
                assert len(sp.speaker_profile_cards) == 2
                for card in sp.speaker_profile_cards:
                    assert card.chk_enabled.isEnabled() is False
                    assert card.cb_role.isEnabled() is False
                    assert card.btn_add_sample.isEnabled() is False
                    assert card.btn_delete.isEnabled() is False

                # `speaker_passport.json` on disk STILL untouched!
                assert pp_file.read_bytes() == raw_before
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "speaker_id_locked_passthrough_100pct": True,
        "speaker_passport_disk_untouched": True,
        "effective_voice_register_day_1x_gain": True,
        "settings_both_blocks_visible_and_disabled": True,
        "top_level_cards_zero_vosk": 3,
    }


# ===========================================================================
# GROUP 2: 11th Local Model `Qwen3.6-35B-A3B` (Sparse MoE) & Hybrid `n_cpu_moe`
# ===========================================================================

def check_group2_live_qwen36_moe_35b(stand: Path) -> dict:
    import cognitive_daemon as cog_d

    # 2A. Manifest `models/registry/qwen36-35b-a3b-gguf.json` & `sv.py models` 11/11 verification
    reg_dir = ROOT / "models" / "registry"
    manifests = sorted(reg_dir.glob("*.json"))
    assert len(manifests) == 11, f"Expected 11 model manifests in {reg_dir}, found {len(manifests)}: {[m.name for m in manifests]}"

    moe_reg = reg_dir / "qwen36-35b-a3b-gguf.json"
    assert moe_reg.is_file(), f"Missing 11th model manifest: {moe_reg}"
    doc = json.loads(moe_reg.read_text(encoding="utf-8"))
    assert doc.get("license") == "Apache-2.0", f"Expected Apache-2.0: {doc}"
    assert doc.get("origin") == "vendor"
    assert doc.get("role") == "LLM"
    assert int(doc.get("bytes") or 0) >= 10_000_000_000
    assert isinstance(doc.get("files_sha256"), dict) and len(doc["files_sha256"]) == 1
    verified_dir = verified(ROOT / "models", doc)
    assert verified_dir.is_dir()

    # 2B. Byte-for-byte sync between `ops/cognitive_daemon.py` and runtime `cognitive_daemon.py`
    ops_sha = sha(ROOT / "ops" / "cognitive_daemon.py")
    assert RUNTIME_COG_DAEMON.is_file(), f"Missing runtime cognitive_daemon.py: {RUNTIME_COG_DAEMON}"
    rt_sha = sha(RUNTIME_COG_DAEMON)
    assert ops_sha == rt_sha, f"cognitive_daemon.py drift: ops={ops_sha} vs runtime={rt_sha}"

    assert RUNTIME_COG_MANIFEST.is_file(), f"Missing runtime manifest: {RUNTIME_COG_MANIFEST}"
    rt_man = json.loads(RUNTIME_COG_MANIFEST.read_text(encoding="utf-8"))
    moe_path = Path(str(rt_man.get("qwen36_35b_moe_model_path") or ""))
    assert moe_path.is_file(), f"qwen36_35b_moe_model_path missing on disk: {moe_path}"

    # 2C. Pre-CUDA NVML free-VRAM probe & `_plan_moe_35b_offload` hybrid budget calculator
    pre_mem = cog_d._query_cuda_free_total_bytes()
    assert pre_mem is not None and pre_mem[1] > 0 and pre_mem[0] > 0, (
        f"_query_cuda_free_total_bytes() must return non-None (free, total) via nvml.dll before CUDA init, got {pre_mem}"
    )
    c_low, n_low, tot_l = cog_d._plan_moe_35b_offload(moe_path, int(4.2 * (1024 ** 3)), 4096)
    assert c_low is True and n_low == tot_l and tot_l >= 32
    c_norm, n_norm, _ = cog_d._plan_moe_35b_offload(moe_path, int(13.5 * (1024 ** 3)), 4096)
    assert c_norm is False and 18 <= n_norm < tot_l, f"Expected hybrid 18 <= n_cpu_moe < {tot_l}, got {(c_norm, n_norm)}"

    # 2D. Live launch under `SkynetVSEngine.exe --role core --backend moe_35b`, mutual eviction & 0.0 MiB park
    eng_assets = _find_engine_assets_dir(stand)
    client = CognitiveCoreClientV2(
        mode="moe_35b",
        manifest_path=RUNTIME_COG_MANIFEST,
        assets_root=eng_assets,
        idle_exit_sec=180.0,
        n_ctx=4096,
    )
    try:
        rep_moe = client.generate_stream(
            "Ответь двумя короткими предложениями на русском: в чём главное преимущество архитектуры Sparse MoE?",
            mode="chat",
            thinking=False,
            brain_override="moe_35b",
            gaming_active=False,
            max_tokens=96,
        )
        assert rep_moe.ok, f"Live Qwen3.6-35B-A3B MoE generation failed: {rep_moe.error}"
        assert rep_moe.backend == "moe_35b"
        assert rep_moe.badge_label == "Qwen3.6-35B MoE"
        assert "<think>" not in rep_moe.text.lower() and "</think>" not in rep_moe.text.lower(), (
            f"Raw <think> tag leaked into visible text: {rep_moe.text!r}"
        )
        assert re.search(r"[А-Яа-яЁё]{4,}", rep_moe.text), f"Expected clean Russian reply: {rep_moe.text!r}"
        assert client._moe_35b.hosted_by_engine_exe is True, "moe_35b must run under native SkynetVSEngine.exe!"

        moe_ready = client._moe_35b.ready_info
        n_cpu_moe = int(moe_ready.get("n_cpu_moe") or 0)
        n_ctx_live = int(moe_ready.get("n_ctx") or 0)
        moe_vram = float(rep_moe.vram_mib)
        assert n_cpu_moe > 0, f"Expected hybrid n_cpu_moe > 0, got {moe_ready}"
        assert n_ctx_live == 4096, f"Expected n_ctx == 4096, got {moe_ready}"
        assert 800.0 <= moe_vram <= 8000.0, f"Expected honest DXGI VRAM <= 8000 MiB, got {moe_vram} MiB"

        # Two-phase thinking=True stress probe with small max_tokens=256 (must never return empty visible answer!)
        rep_think = client.generate_stream(
            "Разбери по шагам архитектуру Sparse MoE в языковых моделях и сравни расход памяти и вычислений с плотной моделью.",
            mode="chat",
            thinking=True,
            brain_override="moe_35b",
            gaming_active=False,
            max_tokens=256,
        )
        assert rep_think.ok is True, f"Live Qwen3.6-35B-A3B thinking=True failed: {rep_think.error}"
        assert len(rep_think.text.strip()) >= 4, (
            f"Empty visible answer on thinking=True max_tokens=256! thinking_len={len(rep_think.thinking)}"
        )
        assert "<think>" not in rep_think.text.lower() and "</think>" not in rep_think.text.lower(), (
            f"Raw <think> tag leaked into visible text on thinking=True: {rep_think.text!r}"
        )
        assert re.search(r"[А-Яа-яЁё]{4,}", rep_think.text), f"Expected Russian visible answer: {rep_think.text!r}"
        assert len(rep_think.thinking.strip()) >= 10, f"Expected non-empty thinking trace: {rep_think.thinking!r}"

        # Mutual exclusion 1: switching to `auto_8b` (`cuda_8b`) MUST park `moe_35b` to 0.0 MiB first!
        rep_8b = client.generate_stream(
            "Скажи одним предложением: на связи ли базовый контур?",
            mode="voice",
            thinking=False,
            brain_override="auto_8b",
            gaming_active=False,
            max_tokens=48,
        )
        assert rep_8b.ok and rep_8b.backend == "cuda_8b", f"cuda_8b switch failed: {rep_8b}"
        assert not client._moe_35b.is_running() and client._moe_35b.vram_mib == 0.0, (
            "moe_35b MUST be parked when cuda_8b runs!"
        )
        assert client._cuda_8b.is_running() and client._cuda_8b.vram_mib > 0.0

        # Mutual exclusion 2: switching back to `moe_35b` MUST park `cuda_8b` to 0.0 MiB first!
        rep_moe2 = client.generate_stream(
            "Скажи одним коротким предложением на русском: экспертный контур активен?",
            mode="voice",
            thinking=False,
            brain_override="moe_35b",
            gaming_active=False,
            max_tokens=48,
        )
        assert rep_moe2.ok and rep_moe2.backend == "moe_35b", f"moe_35b return switch failed: {rep_moe2}"
        assert not client._cuda_8b.is_running() and client._cuda_8b.vram_mib == 0.0, (
            "cuda_8b MUST be parked when moe_35b runs!"
        )
        assert "<think>" not in rep_moe2.text.lower() and "</think>" not in rep_moe2.text.lower()

        # Gaming guard: heavy 3D game immediately parks BOTH GPU workers (0.0 MiB VRAM) & routes to cpu_1_7b!
        rep_game = client.generate_stream(
            "Коротко: игровой режим работает?",
            mode="voice",
            thinking=False,
            brain_override="moe_35b",
            gaming_active=True,
            free_vram_mib=4000.0,
            gpu_util_pct=85.0,
            max_tokens=40,
        )
        assert rep_game.ok and rep_game.backend == "cpu_1_7b", f"Gaming fallback failed: {rep_game}"
        assert rep_game.badge_label == "Qwen3-1.7B Эко"
        assert not client._moe_35b.is_running() and not client._cuda_8b.is_running()
        assert client.vram_mib() == 0.0, f"Expected 0.0 MiB VRAM in game mode, got {client.vram_mib()}"

        client.park(only_gpu=False)
        assert client.vram_mib() == 0.0
    finally:
        client.close()

    return {
        "manifest_sha256": doc["sha256"],
        "model_bytes": doc["bytes"],
        "hosted_by_engine_exe": True,
        "nvml_pre_cuda_free_mib": round(float(pre_mem[0]) / (1024.0 * 1024.0), 1),
        "nvml_pre_cuda_total_mib": round(float(pre_mem[1]) / (1024.0 * 1024.0), 1),
        "n_cpu_moe": n_cpu_moe,
        "n_ctx": n_ctx_live,
        "dxgi_vram_mib": moe_vram,
        "ttft_ms": rep_moe.ttft_ms,
        "tok_per_sec": rep_moe.tok_per_sec,
        "reply_sample": rep_moe.text[:160],
        "thinking_256_text_len": len(rep_think.text.strip()),
        "thinking_256_think_len": len(rep_think.thinking.strip()),
        "mutual_eviction_8b_moe_verified": True,
        "gaming_guard_0_vram_verified": True,
        "parked_vram_mib": 0.0,
    }


# ===========================================================================
# GROUP 3: Brain Switcher UI & Context Window `4096 / 16384 / 32768`
# ===========================================================================

def check_group3_ctx_size_and_brain_selectors(app: QApplication, assets: Assets) -> dict:
    assert VALID_LLM_CTX_SIZES == (4096, 16384, 32768)
    assert DEFAULT_LLM_CTX_SIZE == 4096
    assert MAX_CPU_1_7B_CTX_SIZE == 8192

    # 3A. `set_context_size` clamping & "restart warm daemon ONLY on real change" invariant
    cog_unit = CognitiveCoreClientV2(mode="auto_hybrid", n_ctx=4096)
    try:
        assert cog_unit.context_size == 4096
        assert cog_unit._cuda_8b._n_ctx == 4096
        assert cog_unit._moe_35b._n_ctx == 4096
        assert cog_unit._cpu_1_7b._n_ctx == 4096

        park_calls: list[str] = []
        with patch.object(cog_unit._moe_35b, "is_running", return_value=True), \
             patch.object(cog_unit._moe_35b, "park", side_effect=lambda: (park_calls.append("moe"), {"vram_mib": 0.0})[1]):
            # Calling set_context_size(4096) when already 4096 MUST NOT park/restart warm daemon!
            changed_same = cog_unit.set_context_size(4096)
            assert changed_same is False and park_calls == []

            # Changing 4096 -> 16384 parks warm daemon once and clamps cpu_1_7b <= 8192
            with patch.object(cog_unit._moe_35b, "_proc") as fake_proc:
                fake_proc.poll.return_value = None
                cog_unit._moe_35b._ready_info = {"n_ctx": 4096}
                changed_16k = cog_unit.set_context_size(16384)
            assert changed_16k is True and park_calls == ["moe"]
            assert cog_unit._cuda_8b._n_ctx == 16384
            assert cog_unit._moe_35b._n_ctx == 16384
            assert cog_unit._cpu_1_7b._n_ctx == 8192

        cog_unit.set_context_size(32768)
        assert cog_unit._cuda_8b._n_ctx == 32768
        assert cog_unit._moe_35b._n_ctx == 32768
        assert cog_unit._cpu_1_7b._n_ctx == 8192
    finally:
        cog_unit.close()

    # 3A-bis. Global `mode="cpu_eco"` ("0 МБ VRAM всегда") and `mode="off"` MUST NOT wake GPU on brain_override!
    eco_unit = CognitiveCoreClientV2(mode="cpu_eco", manifest_path=RUNTIME_COG_MANIFEST, n_ctx=4096)
    off_unit = CognitiveCoreClientV2(mode="off", manifest_path=RUNTIME_COG_MANIFEST, n_ctx=4096)
    try:
        assert eco_unit.resolve_effective_backend(brain_override="auto_8b", gaming_active=False) == "cpu_1_7b"
        assert eco_unit.resolve_effective_backend(brain_override="moe_35b", gaming_active=False) == "cpu_1_7b"
        assert off_unit.resolve_effective_backend(brain_override="auto_8b", gaming_active=False) is None
        assert off_unit.resolve_effective_backend(brain_override="moe_35b", gaming_active=False) is None
    finally:
        eco_unit.close()
        off_unit.close()

    # 3B. SettingsPage (`llm_mode` + `llm_ctx_size` R42/F06) & CoreChatPage capsule + history scaling
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0942-ctx-" + token()[:8], now)
        prof_path = host.profile.path
        with closing(host):
            try:
                exp = shell.expanded
                cp = shell.chat_page
                sp = shell.settings_page
                exp.resize(1180, 680)
                exp.show()
                _pump(app, 5)

                # Verify CoreChatPage model picker menu includes `Эксперты · Qwen3.6-35B-A3B (MoE)`
                exp.select_page("chat")
                _pump(app, 4)
                # Fresh profile without chat_ui_prefs.json on disk must sync initial `_chat_brain_mode` when llm_mode=="moe_35b"
                desk.options["llm_mode"] = "moe_35b"
                cp._load_chat_prefs()
                assert cp._chat_brain_mode == "moe_35b", f"Expected initial moe_35b sync, got {cp._chat_brain_mode!r}"
                desk.options["llm_mode"] = "auto_hybrid"
                cp._load_chat_prefs()
                assert cp._chat_brain_mode == "auto_8b"

                menu = cp.build_model_picker_menu()
                actions = [(a.text(), a.data()) for a in menu.actions() if not a.isSeparator()]
                menu.deleteLater()
                assert ("Эксперты · Qwen3.6-35B-A3B (MoE)", ("moe_35b", "")) in actions, actions

                cp.set_chat_brain_mode("moe_35b")
                assert load_chat_ui_prefs(prof_path)["brain_mode"] == "moe_35b"
                assert "Qwen3.6-35B" in cp.btn_model_picker.text()
                assert "Qwen3.6-35B MoE" in cp.contour_badge.text()

                # Seed 50 turns in active chat dialog and verify proportional history scaling (10 -> 40 -> 80 turns)
                cp.ensure_open()
                did = cp.dialogs.currentData()
                assert isinstance(did, int)
                with cp.db:
                    for idx in range(1, 51):
                        cp.db.execute(
                            "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                            "VALUES (?,?,?,?,?,?,?,?,?)",
                            (
                                did,
                                "cognitive-v2",
                                "moe_35b",
                                "Qwen3.6-35B-A3B",
                                f"Вопрос номер {idx}",
                                None,
                                "cognitive",
                                f"Ответ номер {idx}",
                                json.dumps({"mode": "cognitive_v2", "badge_label": "Qwen3.6-35B MoE"}),
                            ),
                        )

                desk.options["llm_ctx_size"] = 4096
                h_4k = cp._collect_dialog_history(did)
                assert len(h_4k) == 20, f"Expected 20 messages (10 turns) at 4096, got {len(h_4k)}"

                desk.options["llm_ctx_size"] = 16384
                h_16k = cp._collect_dialog_history(did)
                assert len(h_16k) == 80, f"Expected 80 messages (40 turns) at 16384, got {len(h_16k)}"

                desk.options["llm_ctx_size"] = 32768
                h_32k = cp._collect_dialog_history(did)
                assert len(h_32k) == 100, f"Expected all 100 messages (50<=80 turns) at 32768, got {len(h_32k)}"

                # When `cpu_1_7b` is active, history clamps to `<= 8192` (20 turns = 40 messages)
                cp.set_chat_brain_mode("cpu_1_7b")
                h_cpu = cp._collect_dialog_history(did)
                assert len(h_cpu) == 40, f"Expected 40 messages (20 turns) for clamped cpu_1_7b, got {len(h_cpu)}"
                cp.set_chat_brain_mode("auto_8b")

                # Verify SettingsPage `llm_mode` (`moe_35b`) and `llm_ctx_size` (`4096 / 16384 / 32768`) + F06/R42
                exp.select_page("settings")
                sp.sync_from_options()
                _pump(app, 4)

                llm_cb = sp._controls["llm_mode"]
                ctx_cb = sp._controls["llm_ctx_size"]
                assert llm_cb.currentData() == "auto_hybrid"
                assert llm_cb.findData("moe_35b") >= 0
                assert "Qwen3.6-35B-A3B MoE" in llm_cb.itemText(llm_cb.findData("moe_35b"))
                assert [ctx_cb.itemData(i) for i in range(ctx_cb.count())] == [4096, 16384, 32768]
                assert ctx_cb.currentData() == 4096

                vp_file = voice_prefs_path(prof_path)
                assert not vp_file.exists()
                llm_cb.setCurrentIndex(llm_cb.findData("moe_35b"))
                ctx_cb.setCurrentIndex(ctx_cb.findData(16384))
                _pump(app, 2)
                assert sp.dirty_badge.isVisible() is True
                assert not vp_file.exists(), "F06 violation: Settings wrote voice_prefs.json before Save!"

                sp.save_settings()
                _pump(app, 3)
                saved_vp = load_voice_prefs(prof_path)
                assert saved_vp["llm_mode"] == "moe_35b"
                assert saved_vp["llm_ctx_size"] == 16384
                assert shell.cognitive_core.mode == "moe_35b"
                assert shell.cognitive_core.context_size == 16384
                assert [p for p in prof_path.iterdir() if p.is_dir()] == [], "R42 violation inside foundation-*!"

                # Laptop 1280x552 minSizeHint().height() <= 494 across all 8 tabs
                exp.set_workarea(QRect(0, 0, 1280, 552))
                for pk in ("commands", "reminders", "chat", "learning", "capture", "tunnels", "settings", "diagnostics"):
                    exp.select_page(pk)
                    _pump(app, 3)
                    mh = exp.minimumSizeHint().height()
                    assert mh <= 494, f"minSizeHint().height()={mh} > 494 on {pk!r}"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "chat_capsule_moe_option_verified": True,
        "cpu_eco_global_0vram_override_lock_verified": True,
        "settings_llm_mode_and_ctx_size_r42_f06": True,
        "cpu_1_7b_ctx_clamped_8192": True,
        "warm_daemon_no_spurious_restart": True,
        "proportional_history_4k_16k_32k": [20, 80, 100],
        "laptop_min_height_verified": True,
    }


# ===========================================================================
# GROUP 4: Currency Freshness Trigger + Official CBR / NBRB Rates + Live LLM Test
# ===========================================================================

def _extract_byn_for_100_rub_from_text(text: str) -> list[float]:
    """Extract candidate BYN numbers mentioned near BYN / белорус* in an answer."""
    norm = str(text or "").replace("\u00a0", " ")
    vals: list[float] = []
    for m in re.finditer(r"(?<!\d)(\d{1,5}(?:[.,]\d{1,4})?)\s*(?:BYN|белорусск\w*|бел\.?\s*рубл\w*)", norm, re.IGNORECASE):
        try:
            vals.append(float(m.group(1).replace(",", ".")))
        except ValueError:
            pass
    return vals


def check_group4_currency_grounding_and_live_cbr_test(stand: Path) -> dict:
    # 4A. Freshness & currency query detector across all Russian cases, adjectives, and amounts
    must_trigger = (
        "курс рубля",
        "курс доллара",
        "курс евро",
        "курс российского рубля",
        "курс белорусского рубля",
        "сколько белорусских рублей за 100 российских",
        CONTROL_RUB_BYN_QUESTION,
        "Скайнет, сколько будет 250 долларов в рублях?",
        "какой сейчас курс юаня и тенге",
        "курс турецкой лиры к рублю",
        "курс фунта стерлингов",
        "какой курс биткоина сегодня",
        "переведи 100 rub в byn",
        "1 usd в rub",
    )
    for q in must_trigger:
        assert is_currency_rate_query_v2(q) is True, f"is_currency_rate_query_v2 missed: {q!r}"
        assert needs_fresh_web_grounding_v2(q) is True, f"needs_fresh_web_grounding_v2 missed: {q!r}"

    must_not_trigger = (
        "Объясни что такое стек в C++",
        "Напиши функцию с блоком try except на Python",
        "Какой курс лекций по алгоритмам выбрать?",
        "Проверь свои логи и проведи самодиагностику",
        "Запомни, что курс доллара вчера был 82 рубля",
        "Как устроен SkynetVS?",
    )
    for q in must_not_trigger:
        assert is_currency_rate_query_v2(q) is False, f"False positive currency trigger on: {q!r}"
        assert needs_fresh_web_grounding_v2(q) is False, f"False positive freshness trigger on: {q!r}"

    # 4B. Deterministic `Nominal` & `Cur_Scale` parsing + bidirectional conversion (`100 RUB -> ~3.67 BYN`)
    sample_cbr_json = json.dumps(
        {
            "Date": "2026-12-30T11:30:00+03:00",
            "Valute": {
                "USD": {"CharCode": "USD", "Nominal": 1, "Name": "Доллар США", "Value": 82.0810},
                "EUR": {"CharCode": "EUR", "Nominal": 1, "Name": "Евро", "Value": 87.6379},
                "CNY": {"CharCode": "CNY", "Nominal": 1, "Name": "Китайский юань", "Value": 12.2955},
                "BYN": {"CharCode": "BYN", "Nominal": 1, "Name": "Белорусский рубль", "Value": 27.2224},
                "KZT": {"CharCode": "KZT", "Nominal": 100, "Name": "Казахстанских тенге", "Value": 17.9951},
                "TRY": {"CharCode": "TRY", "Nominal": 10, "Name": "Турецких лир", "Value": 15.9060},
            },
        },
        ensure_ascii=False,
    )
    pub_d, parsed_cbr = parse_cbr_daily_rates_v2(sample_cbr_json)
    assert pub_d == "2026-12-30"
    assert abs(float(parsed_cbr["KZT"]["rate_rub"]) - 0.179951) < 1e-6, "Nominal=100 ignored for KZT!"
    assert abs(float(parsed_cbr["TRY"]["rate_rub"]) - 1.5906) < 1e-6, "Nominal=10 ignored for TRY!"
    assert abs(float(parsed_cbr["BYN"]["rate_rub"]) - 27.2224) < 1e-6

    fx_res = fetch_web_grounding_v2(
        CONTROL_RUB_BYN_QUESTION,
        smoke=True,
        fetcher_fn=lambda url: sample_cbr_json if url == CBR_DAILY_JSON_URL else "",
    )
    assert fx_res.ok and fx_res.domains == ("cbr-xml-daily.ru",)
    assert "ТОЧНЫЙ РАСЧЁТ ПО ЗАПРОСУ: 100 RUB (российских рублей) = 3.67 BYN (белорусских рублей)" in fx_res.context_text
    assert "1 BYN (белорусский рубль) = 27.22 RUB" in fx_res.context_text
    assert "1 RUB (российский рубль) = 0.0367 BYN (белорусских рублей)" in fx_res.context_text
    assert "1 USD = 82.08 RUB" in fx_res.context_text
    assert "2850" not in fx_res.context_text and "2722" not in fx_res.context_text

    # NBRB fallback when CBR endpoint fails
    sample_nbrb_json = json.dumps(
        [
            {"Cur_Abbreviation": "USD", "Cur_Scale": 1, "Cur_Name": "Доллар США", "Cur_OfficialRate": 3.0065, "Date": "2026-12-29T00:00:00"},
            {"Cur_Abbreviation": "EUR", "Cur_Scale": 1, "Cur_Name": "Евро", "Cur_OfficialRate": 3.2117, "Date": "2026-12-29T00:00:00"},
            {"Cur_Abbreviation": "RUB", "Cur_Scale": 100, "Cur_Name": "Российских рублей", "Cur_OfficialRate": 3.6673, "Date": "2026-12-29T00:00:00"},
        ],
        ensure_ascii=False,
    )
    nbrb_d, parsed_nbrb = parse_nbrb_daily_rates_v2(sample_nbrb_json)
    assert nbrb_d == "2026-12-29"
    assert 27.0 <= float(parsed_nbrb["BYN"]["rate_rub"]) <= 27.6

    def _nbrb_fallback_fetcher(url: str) -> str:
        if url == CBR_DAILY_JSON_URL:
            raise OSError("cbr_temporarily_unreachable")
        if url == NBRB_DAILY_JSON_URL:
            return sample_nbrb_json
        return ""

    fx_nbrb = fetch_web_grounding_v2(CONTROL_RUB_BYN_QUESTION, smoke=True, fetcher_fn=_nbrb_fallback_fetcher)
    assert fx_nbrb.ok and fx_nbrb.domains == ("api.nbrb.by",)
    assert "100 RUB (российских рублей) = 3.67 BYN" in fx_nbrb.context_text

    sys_p_fx = build_cognitive_system_prompt(mode="chat", web_context=fx_res.context_text)
    assert "ВАЖНО ДЛЯ КУРСОВ ВАЛЮТ" in sys_p_fx and "НЕ перемножай" in sys_p_fx

    # 4C. LIVE HTTPS request to `https://www.cbr-xml-daily.ru/daily_json.js` + LIVE LLM answer!
    t_http0 = time.perf_counter()
    live_fx = fetch_web_grounding_v2(
        CONTROL_RUB_BYN_QUESTION,
        smoke=False,
        fetcher_fn=lambda url: _default_https_fetch(url, timeout_s=4.5),
    )
    live_http_ms = round((time.perf_counter() - t_http0) * 1000.0, 1)
    assert live_fx.ok, f"Live HTTPS CBR currency fetch failed: {live_fx}"
    assert live_fx.domains[0] in ("cbr-xml-daily.ru", "api.nbrb.by")

    m_exact = re.search(r"100 RUB \(российских рублей\) = (\d+\.\d+) BYN", live_fx.context_text)
    assert m_exact is not None, f"Missing precomputed 100 RUB -> BYN line in live context: {live_fx.context_text}"
    expected_100_rub_byn = float(m_exact.group(1))
    assert 2.0 <= expected_100_rub_byn < 10.0, f"Implausible 100 RUB -> BYN rate: {expected_100_rub_byn}"

    eng_assets = _find_engine_assets_dir(stand)
    live_client = CognitiveCoreClientV2(
        mode="moe_35b",
        manifest_path=RUNTIME_COG_MANIFEST,
        assets_root=eng_assets,
        idle_exit_sec=120.0,
        n_ctx=4096,
    )
    try:
        live_rep = live_client.generate_stream(
            CONTROL_RUB_BYN_QUESTION,
            mode="chat",
            thinking=False,
            web_context=live_fx.context_text,
            brain_override="moe_35b",
            gaming_active=False,
            max_tokens=220,
        )
        assert live_rep.ok, f"Live LLM currency answer failed: {live_rep.error}"
        ans = live_rep.text
        assert "<think>" not in ans.lower() and "</think>" not in ans.lower()
        assert "2850" not in ans and "2722" not in ans, f"Inverted multiplication bug in LLM answer: {ans!r}"
        assert not re.search(r"(?i)\b\d+\s+курс\w*", ans), f"Broken phrasing '1 курс ...' in answer: {ans!r}"

        byn_nums = _extract_byn_for_100_rub_from_text(ans)
        # Also accept general decimal match close to expected_100_rub_byn if currency label preceded the number
        all_floats = [
            float(m.group(0).replace(",", "."))
            for m in re.finditer(r"\b\d{1,4}[.,]\d{1,4}\b", ans)
        ]
        matched_close = [v for v in (byn_nums + all_floats) if abs(v - expected_100_rub_byn) <= 0.35 and v < 10.0]
        assert matched_close, (
            f"LLM answer did not report expected ~{expected_100_rub_byn:.2f} BYN for 100 RUB! Answer: {ans!r}"
        )
        live_client.park(only_gpu=False)
        assert live_client.vram_mib() == 0.0
    finally:
        live_client.close()

    return {
        "freshness_and_currency_triggers_verified": len(must_trigger),
        "nominal_and_nbrb_fallback_verified": True,
        "live_https_domain": live_fx.domains[0],
        "live_https_ms": live_http_ms,
        "live_100_rub_in_byn": expected_100_rub_byn,
        "live_llm_backend": live_rep.backend,
        "live_llm_badge": live_rep.badge_label,
        "live_llm_answer": live_rep.text,
    }


# ===========================================================================
# GROUP 5: Standby Resilience & Background Game Audio Shield (Stage A.2)
# ===========================================================================

def check_group5_standby_resilience_and_bg_game_shield(app: QApplication, assets: Assets) -> dict:
    import skynet.sound as skynet_sound
    from skynet.indication import Mic
    from skynet.nlu.stt_local_v2 import LocalNeuralSttEngineV2, SttResult
    from skynet.nlu.tts_local_v2 import LocalNeuralTtsEngine
    from skynet.voice import VOICE_TRACE, Endpoint

    # 5A. Minimized/background 3D game (`league of legends.exe`) unified shield across Speech, STT, and TTS
    sp_obj = skynet_sound.Speech(assets)
    sp_obj.set_local_stt_mode("auto_hybrid")
    sp_obj.set_local_neural_mode(True)
    with patch("skynet.nlu.reply_variants_v2.detect_gaming_foreground", return_value=False), \
         patch("skynet.nlu.reply_variants_v2.detect_running_game_process_v2", return_value="league of legends.exe"), \
         patch("skynet.nlu.stt_local_v2.detect_gaming_foreground", return_value=False), \
         patch("skynet.nlu.stt_local_v2.detect_running_game_process_v2", return_value="league of legends.exe"), \
         patch("skynet.nlu.tts_local_v2.detect_gaming_foreground", return_value=False), \
         patch("skynet.nlu.tts_local_v2.detect_running_game_process_v2", return_value="league of legends.exe"):
        pw_res = sp_obj.prewarm_local_engines_async(gaming_active=None, include_tts=True)
        assert pw_res == {"stt": False, "tts": False}, f"Background game must block GPU prewarm, got {pw_res}"

        stt_eng = LocalNeuralSttEngineV2(mode="auto_hybrid")
        try:
            assert stt_eng.prewarm_async(gaming_active=None) is False
            whisper_parks: list[int] = []
            whisper_decodes: list[int] = []
            parakeet_decodes: list[int] = []
            fake_parakeet_res = SttResult(
                text="Скайнет, привет",
                backend="parakeet_cpu",
                decode_ms=11.5,
                audio_s=0.5,
            )
            with patch.object(stt_eng._whisper, "is_running", return_value=True), \
                 patch.object(stt_eng._whisper, "park", side_effect=lambda: whisper_parks.append(1)), \
                 patch.object(stt_eng._whisper, "transcribe_pcm16", side_effect=lambda *a, **kw: whisper_decodes.append(1)), \
                 patch.object(stt_eng._parakeet, "available", return_value=True), \
                 patch.object(
                     stt_eng._parakeet,
                     "transcribe_pcm16",
                     side_effect=lambda *a, **kw: (parakeet_decodes.append(1), fake_parakeet_res)[1],
                 ):
                out_stt = stt_eng.transcribe_pcm16(b"\x10\x00" * 1600, gaming_active=None)
            assert out_stt is not None and out_stt.backend == "parakeet_cpu"
            assert len(whisper_parks) == 1 and len(whisper_decodes) == 0 and len(parakeet_decodes) == 1
        finally:
            stt_eng.close()

        tts_eng = LocalNeuralTtsEngine()
        try:
            assert tts_eng.prewarm_async(gaming_active=None) is False
            assert tts_eng.precache_phrase("Готова.", gaming_active=None) is False
        finally:
            tts_eng.close()

    # 5B. `blocks()` continuous ergonomic address shield (`status=2` paInputOverflow + `3.2 s` consumer pause)
    #     while preserving strict `input_overrun` in normal `hear()` / non-continuous capture!
    fake_clock = [1000.0]

    import sounddevice as sd

    class _FakeAddressStream:
        def __init__(self, *, device, samplerate, channels, dtype, blocksize, callback):
            self.callback = callback
            self.closed = False

        def start(self):
            try:
                # Block 1 arrives with transient PortAudio `status=2` (paInputOverflow during game launch)
                self.callback(b"\x01\x00" * 800, 800, None, 2)
                fake_clock[0] += 0.05
                self.callback(b"\x02\x00" * 800, 800, None, 0)
                fake_clock[0] += 0.05
                self.callback(b"\x03\x00" * 800, 800, None, 0)
            except (sd.CallbackStop, sd.CallbackAbort):
                return

        def close(self, ignore_errors=False):
            self.closed = True

    cancel_addr = skynet_sound.AudioRun("address")
    cancel_addr.relaxed_audio = True
    with patch("sounddevice.RawInputStream", _FakeAddressStream), \
         patch("skynet.sound.time.monotonic", side_effect=lambda: fake_clock[0]):
        gen_addr = skynet_sound.blocks(None, cancel_addr, device=0)
        # Simulate 3.2 s consumer pause (e.g. cold start of Parakeet CPU / Whisper GPU inside _addressed_zero_vosk)
        fake_clock[0] += 3.20
        b1 = next(gen_addr)
        b2 = next(gen_addr)
        cancel_addr.set()
        gen_addr.close()
    assert len(b1) == 1600 and len(b2) == 1600, "Continuous standby stream must survive status=2 and 3.2s pause!"

    # Verify queue ring eviction on > 160 queued blocks in continuous address mode (0 CallbackAbort / 0 input_overrun)
    class _BurstAddressStream:
        def __init__(self, *, device, samplerate, channels, dtype, blocksize, callback):
            self.callback = callback

        def start(self):
            for idx in range(170):
                self.callback(bytes([idx % 251, 0]) * 800, 800, None, 0)

        def close(self, ignore_errors=False):
            pass

    cancel_burst = skynet_sound.AudioRun("address")
    cancel_burst.relaxed_audio = True
    with patch("sounddevice.RawInputStream", _BurstAddressStream):
        gen_burst = skynet_sound.blocks(None, cancel_burst, device=0)
        first_kept = next(gen_burst)
        assert first_kept[0] == 10, f"Expected oldest 10 of 170 blocks evicted (first=10), got {first_kept[0]}"
        cancel_burst.set()
        gen_burst.close()

    # Verify strict `hear()` / command mode STILL raises `ValueError("input_overrun")` on `status=2`!
    cancel_cmd = skynet_sound.AudioRun("command")
    overrun_raised = False
    with patch("sounddevice.RawInputStream", _FakeAddressStream):
        try:
            for _blk in skynet_sound.blocks(5, cancel_cmd, device=0):
                pass
        except ValueError as exc:
            overrun_raised = str(exc) == "input_overrun"
    assert overrun_raised is True, "Non-continuous command blocks() MUST still raise input_overrun on status!=0!"

    # 5C. `Speech.wait_address` auto-heal on 2 transient faults + Stage `"Ошибка микрофона"` card after >4 fatal faults
    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(app, assets, "d0942-heal-" + token()[:8], now)
        with closing(host):
            try:
                desk.speech.set_local_stt_mode("auto_hybrid", profile_path=host.profile.path)
                opts = dict(desk.options)
                opts["ergonomic_chain"] = True
                cancel_wait = skynet_sound.AudioRun("address")
                act_heal = cancel_wait.activity

                attempts = [0]

                def _fake_blocks(_sec, _cancel, _dev):
                    attempts[0] += 1
                    if attempts[0] == 1:
                        act_heal.mic = Mic.ERROR
                        raise ValueError("stale_audio")
                    if attempts[0] == 2:
                        raise ValueError("changed")
                    return (b"\x00\x00" * 800 for _ in range(2))

                expected_ep = Endpoint("Скайнет, привет", time.monotonic(), 0.95)
                VOICE_TRACE.clear()
                with patch("skynet.sound.input_binding", return_value=(0, "Test USB Mic")), \
                     patch("skynet.sound.blocks", side_effect=_fake_blocks), \
                     patch.object(desk.speech, "addressed", return_value=expected_ep):
                    got_ep = desk.speech.wait_address(opts, cancel_wait)

                assert got_ep == expected_ep and attempts[0] == 3
                assert act_heal.mic != Mic.ERROR
                heal_logs = [ln for ln in VOICE_TRACE.tail(40) if "[МИКРОФОН · АВТОВОССТАНОВЛЕНИЕ]" in ln]
                assert len(heal_logs) == 2, f"Expected 2 auto-heal trace lines, got {heal_logs}"

                # Now simulate 5 consecutive fatal faults (all mics physically unplugged) -> raises on 5th attempt
                fatal_attempts = [0]

                def _fatal_blocks(_sec, _cancel, _dev):
                    fatal_attempts[0] += 1
                    raise ValueError("no_input")

                cancel_fatal = skynet_sound.AudioRun("address")
                fatal_exc = ""
                with patch("skynet.sound.input_binding", return_value=(0, "Unplugged Mic")), \
                     patch("skynet.sound.blocks", side_effect=_fatal_blocks), \
                     patch.object(cancel_fatal, "wait", return_value=False):
                    try:
                        desk.speech.wait_address(opts, cancel_fatal)
                    except ValueError as exc:
                        fatal_exc = str(exc)
                assert fatal_exc == "no_input" and fatal_attempts[0] == 5, (fatal_exc, fatal_attempts[0])

                # Feed `raw_result=None` to `ProductionDesktopShell.handle_voice_result` -> stops standby & posts card
                desk.standby = True
                shell.handle_voice_result({"status": "ERROR"}, raw_result=None)
                _pump(app, 3)
                assert desk.standby is False
                assert shell.state.last_result_text == "Ошибка устройства или модели распознавания речи."
                assert shell.state.journal, "Expected Stage journal card on physical microphone failure!"
                top_j = shell.state.journal[0]
                assert top_j.command == "Дежурство"
                assert top_j.status == "Ошибка микрофона"
                assert top_j.tone == "err"
                assert top_j.source == "voice"
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return {
        "bg_game_blocks_gpu_prewarm_and_routes_parakeet_cpu": True,
        "continuous_address_survives_status2_and_3_2s_pause": True,
        "strict_command_hear_still_raises_input_overrun": True,
        "wait_address_auto_heals_transient_faults": 2,
        "fatal_5_faults_stops_standby_and_posts_stage_error_card": True,
    }


# ===========================================================================
# GROUP 6: 2 High-DPI (125% DPI + `C:\Windows\Fonts`) Visual Renders
# ===========================================================================

def _export_renders_in_current_process(
    app: QApplication,
    assets: Assets,
    out_dir: Path,
    *,
    currency_answer_text: str = "",
    currency_domain: str = "cbr-xml-daily.ru",
) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    if not currency_answer_text:
        currency_answer_text = (
            "По официальному курсу ЦБ РФ:\n"
            "• **1 BYN** (белорусский рубль) = **27,22 RUB** (точно 27,2224 рос. руб.)\n"
            "• За **100 российских рублей (RUB)** выйдет **3,67 BYN** (белорусских рублей)."
        )

    now = [START_CLOCK]
    with _isolated_lab():
        host, desk, shell = _make_shell(
            app,
            assets,
            "d0942-ren-" + token()[:8],
            now,
            workarea=QRect(0, 0, 1536, 1080),
            animated=False,
        )
        with closing(host):
            try:
                exp = shell.expanded
                cp = shell.chat_page
                sp = shell.settings_page

                # Seed saved Speaker ID profiles (`enabled: true` on disk) to demonstrate clean greyed-out lock!
                spk_store = SpeakerPassportStoreV2(host.profile.path)
                vec_o = [math.sin((i + 1) * 0.31) for i in range(192)]
                spk_store.add_profile("Сергей", "owner", [vec_o, vec_o, vec_o])
                spk_store.set_enabled(True)

                save_voice_prefs(
                    host.profile.path,
                    llm_mode="moe_35b",
                    llm_ctx_size=16384,
                )

                # 1) render_0942_settings_locked_and_moe_125dpi.png
                exp.setMaximumSize(16777215, 16777215)
                exp.resize(1180, 940)
                exp.show()
                exp.select_page("settings")
                sp.sync_from_options()
                _pump(app, 6)

                reg_w = sp._controls["voice_register"]
                y_top = max(0, reg_w.mapTo(sp.scroll.widget(), QPoint(0, 0)).y() - 10)
                sp.scroll.verticalScrollBar().setValue(y_top)
                _pump(app, 6)
                dest_settings = out_dir / "render_0942_settings_locked_and_moe_125dpi.png"
                assert exp.grab().save(str(dest_settings), "PNG"), f"Failed to save {dest_settings}"
                saved.append(str(dest_settings))

                # 2) render_0942_chat_moe_selector_open_125dpi.png
                exp.resize(1180, 700)
                exp.select_page("chat")
                cp.ensure_open()
                cp.set_chat_brain_mode("moe_35b")
                _pump(app, 6)

                did = cp.dialogs.currentData()
                q_display = "Какой курс российского рубля к белорусскому, сколько за 100 рублей России выйдет белорусских рублей?"
                passport = {
                    "mode": "cognitive_v2",
                    "badge_label": "Qwen3.6-35B MoE",
                    "web_domains": [currency_domain],
                    "interpretation": "Модель: Qwen3.6-35B-A3B (moe_35b) · гибридный контур CUDA + Zen4 DDR5",
                    "canonical": q_display,
                    "premises": f"Официальные курсы валют ЦБ РФ ({currency_domain})",
                    "proof": currency_answer_text,
                }
                with cp.db:
                    row = cp.db.execute(
                        "INSERT INTO turns(dialog,version,implementation,snapshot,question,reply,state,answer,diagnostic) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            did,
                            "cognitive-v2",
                            "moe_35b",
                            "Qwen3.6-35B-A3B",
                            q_display,
                            None,
                            "cognitive",
                            currency_answer_text,
                            json.dumps(passport, ensure_ascii=False),
                        ),
                    )
                cp._add_message(
                    row.lastrowid,
                    q_display,
                    None,
                    currency_answer_text,
                    model_badge="Qwen3.6-35B MoE",
                    rich_markdown=True,
                    web_domains=(currency_domain,),
                )
                cp._refresh_dialog_item_label(did)
                cp.status_label.setText("Готово · Qwen3.6-35B MoE")
                _pump(app, 6)

                menu = cp.build_model_picker_menu()
                menu.ensurePolished()
                menu.resize(menu.sizeHint())
                menu.show()
                _pump(app, 6)

                base_pix = exp.grab()
                menu_pix = menu.grab()
                btn_top_left = cp.btn_model_picker.mapTo(exp, QPoint(0, 0))
                draw_pt = QPoint(btn_top_left.x(), max(8, btn_top_left.y() - menu.height() - 6))
                with QPainter(base_pix) as comp_p:
                    comp_p.drawPixmap(draw_pt, menu_pix)
                menu.hide()
                menu.deleteLater()

                dest_chat = out_dir / "render_0942_chat_moe_selector_open_125dpi.png"
                assert base_pix.save(str(dest_chat), "PNG"), f"Failed to save {dest_chat}"
                saved.append(str(dest_chat))
            finally:
                shell.shutdown()
                desk.exit()
                _pump(app, 3)

    return saved


def export_renders_125dpi(
    out_dir: Path,
    stand: Path,
    *,
    currency_answer_text: str = "",
    currency_domain: str = "cbr-xml-daily.ru",
) -> list[str]:
    """Always render the 2 PNGs in a dedicated `QT_SCALE_FACTOR=1.25` process with `C:\\Windows\\Fonts`."""
    if os.environ.get("QT_SCALE_FACTOR") == "1.25":
        app = QApplication.instance() or QApplication([])
        return _export_renders_in_current_process(
            app,
            _find_assets(stand),
            out_dir,
            currency_answer_text=currency_answer_text,
            currency_domain=currency_domain,
        )
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen:size=2560x1440"
    env["QT_SCALE_FACTOR"] = "1.25"
    if Path(r"C:\Windows\Fonts").is_dir():
        env["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
    cmd = [
        sys.executable,
        "-I",
        "-B",
        "-X",
        "utf8",
        str(Path(__file__).resolve()),
        "--only-renders",
        "--render-dir",
        str(out_dir),
        "--stand",
        str(stand),
    ]
    if currency_answer_text:
        cmd.extend(["--currency-answer", currency_answer_text])
    if currency_domain:
        cmd.extend(["--currency-domain", currency_domain])
    res = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"125% DPI render export failed: {res.stderr}\n{res.stdout}"
    payload = json.loads(res.stdout.strip().splitlines()[-1])
    return list(payload["renders"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.42 Lab Stage A checks")
    parser.add_argument("--stand", type=Path, default=DEFAULT_STAND)
    parser.add_argument("--render-dir", type=Path, default=None)
    parser.add_argument("--only-renders", action="store_true")
    parser.add_argument("--currency-answer", type=str, default="")
    parser.add_argument("--currency-domain", type=str, default="cbr-xml-daily.ru")
    args = parser.parse_args()

    app = QApplication.instance() or QApplication([])
    assets = _find_assets(args.stand)

    if args.only_renders:
        assert args.render_dir is not None
        renders = _export_renders_in_current_process(
            app,
            assets,
            args.render_dir,
            currency_answer_text=args.currency_answer,
            currency_domain=args.currency_domain,
        )
        print(json.dumps({"ok": True, "renders": renders}, ensure_ascii=False))
        return 0

    t0 = time.perf_counter()
    g1 = check_group1_conservation_0941(app, assets)
    g2 = check_group2_live_qwen36_moe_35b(args.stand)
    g3 = check_group3_ctx_size_and_brain_selectors(app, assets)
    g4 = check_group4_currency_grounding_and_live_cbr_test(args.stand)
    g5 = check_group5_standby_resilience_and_bg_game_shield(app, assets)
    renders: list[str] = []
    if args.render_dir is not None:
        renders = export_renders_125dpi(
            args.render_dir,
            args.stand,
            currency_answer_text=str(g4.get("live_llm_answer") or ""),
            currency_domain=str(g4.get("live_https_domain") or "cbr-xml-daily.ru"),
        )

    elapsed_s = round(time.perf_counter() - t0, 2)
    report = {
        "release": "Desktop 0.9.42 Lab",
        "version": lab_release.VERSION,
        "status": "PASS",
        "elapsed_s": elapsed_s,
        "group1_conservation_0941": g1,
        "group2_qwen36_moe_35b": g2,
        "group3_ctx_and_selectors": g3,
        "group4_currency_cbr_live": g4,
        "group5_standby_and_bg_game_shield": g5,
        "renders_125dpi": renders,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
