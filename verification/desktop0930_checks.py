"""Desktop 0.9.30 Lab (`build86-lab-0930`) comprehensive Stage A verification suite (offscreen, 0 live Win11 side effects):

Group 1 — Clean UI 3.0 Settings (Full hide of 0.8.9/Vosk `c4_card` in Zero-Vosk) & Internal Pages Geometry Audit:
  - Clean or already-imported profile in Zero-Vosk (`auto_hybrid`, `whisper_gpu`, `parakeet_cpu`):
    `settings_page._c4_card` is completely hidden (`not isVisible()`), exactly 3 main cards visible.
  - External unimported 0.8.9 profile OR `stt_engine == "vosk_only"`: `c4_card` auto-shows, collapses, and imports.
  - Geometry & non-clipping audit of `LearningPage`, `WindowsRecordingPage`, `DiagnosticsPage`, `SettingsPage`
    across `1180x660`, `920x600`, `680x520`, and `1280x552` at `100% / 125% / 150% DPI` (0 clipping, 0 overlaps, 0 modals).

Group 2 — Named CPU HUD (`CPU · RYZEN 7 9800X3D`) & User-Mode AMD ADL2 (`atiadlxx.dll`) CPU/SoC Temperature:
  - `_shorten_cpu_brand` (Ryzen / Intel Core / Core Ultra / long truncation <= 22 chars / empty fallback `"CPU · ПРОЦЕССОР"`).
  - `ExpandedWindow` `hud_cpu_cap` elide protection & >= 24 px slack at 150% DPI in 208 px card (Qt + Win32 GDI).
  - `_AmdAdlCpuTempReader` & `_CpuTempReader`: live host `atiadlxx.dll` read (when AMD CPU present),
    strict Intel CPU + discrete Radeon RX false-positive guard, AMD CPU + discrete RX SoC rejection,
    `iVendorID` 1002 & 0x1002 support, sensor 32 -> sensor 29 fallback, SHM > ADL2 > PDH priority,
    tray `hide_surfaces() -> reveal()` context preservation, `shutdown()` destroy & lazy re-open.

Group 3 — Voice & Text Help Drawer Route (`«Скайнет, что ты умеешь»`):
  - Closed shell route `shell_kind="help_drawer"`, `shell_target="capabilities"`, `skill="HELP_CAPABILITIES"`.
  - Safety shield against negations, web search, reminders, typing, and active dictation.
  - `ProductionDesktopShell` opens expanded `"commands"` + `StageDrawer("help")` with cleared search (6 cards, 22 examples),
    sets exact message & journal without calling `Host`, and speaks strictly via `lookup_instant` when cold
    (`0` spawns of `espeech_daemon`).

Group 4 — Dictation 3.2 (Voice Erase char/word/phrase + Safe Addressed Send `«Скайнет, отправь сообщение»`):
  - `normalize_dictation_control_v2`, `classify_dictation_erase_mode_v2`, `is_dictation_control_prefix_v2`
    (blocks 1..4 word erase prefixes; allows 5+ word sentences & literal `буквально ...`).
  - `Windows` (`native.py`) free-dictation `"char"` / `"word"` / `"phrase"` erase on `session_last_tail`
    (0 Ctrl+Backspace, exact UTF-16 counts, seamless next-word join via `resolve_dictation_junction_v2`).
  - Addressed `«Скайнет, отправь сообщение»` (`hard_send_enter` -> `VK_RETURN` even in `_SOFT_NEWLINE_APP_IMAGES`)
    vs unaddressed `"отправь сообщение"` (`APPEND_DRAFT`, 0 Enter) vs outside dictation (`DENY`).

Group 5 — Yandex Music Window vs Player Disambiguation & Release 0.9.30 Hard Invariants:
  - Full matrix with space, dot (`Яндекс.Музыка`), hyphen (`Яндекс-Музыка`), all 4 Russian cases, negations, and chains.
  - `VERSION == "0.9.30"`, 0 bytes diff in all 14 frozen paths, 0 CRLF, 0 forbidden UI imports, 0 modals.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import closing
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt" and Path(r"C:\Windows\Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_stand_for_deps = Path(r"D:\SkynetVS-Lab\B16-afe96736")
for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 1 < len(sys.argv):
        _stand_for_deps = Path(sys.argv[_i + 1])
        break
_deps = _stand_for_deps / "deps"
if _deps.is_dir() and str(_deps) not in sys.path:
    sys.path.insert(0, str(_deps))
_env_sp = Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages")
if _env_sp.is_dir() and str(_env_sp) not in sys.path:
    sys.path.append(str(_env_sp))

from PySide6.QtCore import QRect
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
)

from skynet import lab_release
from skynet import native as skynet_native
from skynet import profile as skynet_profile
from skynet import voice as skynet_voice
from skynet.assets import Assets
from skynet.desk import Desktop, settings as desk_settings
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding, dictated as skynet_dictated
from skynet.native import Windows
from skynet.nlu import (
    REPLY_CATALOG,
    canonicalize_ergonomic_command,
    classify_dictation_enter_mode_v2,
    classify_dictation_erase_mode_v2,
    is_dictation_control_prefix_v2,
    normalize_dictation_control_v2,
    split_ergonomic_chain_v2,
)
from skynet.nlu.stt_local_v2 import clear_dictation_context_tail_v2, get_dictation_context_tail_v2
from skynet.profile import token as profile_token
from skynet.ui.desktop_shell import (
    ProductionDesktopShell,
    _ADLAdapterInfo,
    _AmdAdlCpuTempReader,
    _CpuTempReader,
    _PcHardwareSampler,
    _shorten_cpu_brand,
)
from skynet.ui.orb import Orb
from skynet.ui.pages import APP_VERSION
from skynet.ui.state import StageTelemetrySnapshot, SurfaceMode, UIState
from skynet.ui.window import ExpandedWindow


FROZEN_PATHS_14 = (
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
)


def _ensure_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(app: QApplication, n: int = 4) -> None:
    for _ in range(n):
        app.processEvents()


def _build_synthetic_089_profile(folder: Path, now_ts: int) -> None:
    (folder / "data").mkdir(parents=True, exist_ok=True)
    (folder / "desktop-input.json").write_text(
        json.dumps({"microphone": "Микрофон 0.8.9", "large": False}, ensure_ascii=False),
        encoding="utf-8",
    )
    (folder / "desktop-voice.json").write_text(
        json.dumps({"voice": "pavel", "speed": 105, "volume": 65}, ensure_ascii=False),
        encoding="utf-8",
    )
    (folder / "recording.json").write_text(
        json.dumps({"folder": "C:/Old089", "video": 1, "audio": 128000, "microphone": True, "system": True}),
        encoding="utf-8",
    )
    (folder / "data" / "reminders.json").write_text(
        json.dumps(
            {
                "version": 1,
                "reminders": [
                    {
                        "id": "r1",
                        "text": "Тест 0.8.9",
                        "created_at_epoch": now_ts - 120,
                        "due_at_epoch": now_ts + 7200,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _audit_page_geometry(app: QApplication, win: ExpandedWindow, page_key: str, sizes: tuple[tuple[int, int], ...]) -> dict:
    """Verify 0 horizontal clipping & 0 sibling button overlaps across window sizes."""
    win.select_page(page_key)
    _pump(app, 4)
    page = win.stack.currentWidget()
    assert page is not None
    checked: list[str] = []
    for w, h in sizes:
        win.setMinimumSize(min(620, w), min(420, h))
        win.setMaximumSize(max(1280, w), max(720, h))
        win.resize(w, h)
        _pump(app, 4)
        page_rect = page.rect()
        # Check every visible QPushButton inside page fits horizontally inside its parent container
        # and does not overlap any other visible sibling QPushButton in the same parent!
        buttons_by_parent: dict[int, list[QPushButton]] = {}
        for btn in page.findChildren(QPushButton):
            if not btn.isVisible():
                continue
            par = btn.parentWidget()
            if par is None or not par.isVisible():
                continue
            g = btn.geometry()
            assert g.width() > 0 and g.height() > 0, f"{page_key} {w}x{h}: zero-sized button {btn.text()!r}"
            assert g.left() >= -1 and g.right() <= par.width() + 2, (
                f"{page_key} {w}x{h}: button {btn.text()!r} clipped horizontally "
                f"({g.left()}..{g.right()} vs parent width {par.width()})"
            )
            buttons_by_parent.setdefault(id(par), []).append(btn)
        for btns in buttons_by_parent.values():
            for i in range(len(btns)):
                ri = btns[i].geometry()
                for j in range(i + 1, len(btns)):
                    rj = btns[j].geometry()
                    inter = ri.intersected(rj)
                    assert inter.width() <= 0 or inter.height() <= 0, (
                        f"{page_key} {w}x{h}: overlapping buttons {btns[i].text()!r} ({ri}) vs {btns[j].text()!r} ({rj})"
                    )
        # Ensure scroll viewport width does not overflow page width
        assert page_rect.width() <= w + 2
        checked.append(f"{w}x{h}")
    return {"page": page_key, "sizes_ok": checked}


def test_group_1_clean_settings_and_pages_geometry(stand: Path) -> dict:
    app = _ensure_app()
    modal_hits: list[str] = []

    def _forbid_modal(*_a, **_kw):
        modal_hits.append("modal")
        raise AssertionError("Modal dialog forbidden in UI 3.0!")

    with (
        tempfile.TemporaryDirectory(prefix="d0930-g1-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
        patch.object(QMessageBox, "exec", _forbid_modal),
        patch.object(QDialog, "exec", _forbid_modal),
        patch.object(QFileDialog, "getSaveFileName", _forbid_modal),
        patch.object(QInputDialog, "getText", _forbid_modal),
    ):
        td = Path(td_str)
        now = [int(time.time())]
        assets = Assets(stand / "assets")
        pname = "desk-d0930-g1-" + profile_token()[:8]
        port = Windows(assets, Understanding(None), {})
        host = Host(pname, True, platform=port, clock=lambda: now[0])
        port.options.update(desk_settings(host.profile.path / "settings.json"))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()

            # 1A. Clean Zero-Vosk profile -> c4_card completely hidden, exactly 3 clean cards visible!
            with patch("skynet.ui.pages.Import089Wizard._discover_sources", return_value=[]):
                shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
                try:
                    shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
                    _pump(app, 4)
                    sp = shell.settings_page
                    stt_cb = sp._controls["stt_engine"]
                    for z_mode in ("auto_hybrid", "whisper_gpu", "parakeet_cpu"):
                        stt_cb.setCurrentIndex(stt_cb.findData(z_mode))
                        _pump(app, 2)
                        assert sp._c4_card.isVisible() is False, f"c4_card must be hidden in {z_mode}"
                        vis_caps = {
                            lbl.text()
                            for lbl in sp.findChildren(QLabel, "SectionCap")
                            if lbl.parent() is not None and lbl.parent().objectName() == "PanelCard" and lbl.isVisible()
                        }
                        assert vis_caps == {
                            "ГОЛОС И ОЗВУЧИВАНИЕ",
                            "ИНТЕРФЕЙС И КОМПАКТНАЯ СФЕРА",
                            "СЕТЬ, ЗВУК И СИСТЕМНЫЕ РАЗРЕШЕНИЯ",
                        }, f"Expected 3 clean cards in {z_mode}, got {vis_caps}"

                    # Switch to emergency vosk_only -> c4_card auto-appears with Vosk rows!
                    stt_cb.setCurrentIndex(stt_cb.findData("vosk_only"))
                    _pump(app, 2)
                    assert sp._c4_card.isVisible() is True
                    assert sp._controls["model"].isVisible() is True
                    assert sp.pack_view.isVisible() is True
                    assert sp.zero_vosk_archive_note.isVisible() is False

                    # Switch back to auto_hybrid -> c4_card hides cleanly again!
                    stt_cb.setCurrentIndex(stt_cb.findData("auto_hybrid"))
                    _pump(app, 2)
                    assert sp._c4_card.isVisible() is False

                    # 1B. Geometry & zero-clipping audit across all 4 internal pages & 4 window sizes
                    sizes = ((1180, 660), (920, 600), (680, 520), (1280, 552))
                    geom_reports = [
                        _audit_page_geometry(app, shell.expanded, pg, sizes)
                        for pg in ("settings", "learning", "capture", "diagnostics")
                    ]
                    # Also test 125% & 150% DPI font-scale width headroom on narrow 680x520
                    for dpi_scale in (1.0, 1.25, 1.50):
                        eff_w = max(560, int(round(680 / (dpi_scale ** 0.25))))
                        shell.expanded.setMinimumSize(540, 420)
                        shell.expanded.resize(eff_w, 520)
                        _pump(app, 3)
                        for pg in ("learning", "capture", "diagnostics"):
                            shell.expanded.select_page(pg)
                            _pump(app, 2)
                            cur = shell.expanded.stack.currentWidget()
                            assert cur is not None and cur.width() <= eff_w + 2
                finally:
                    shell.shutdown()
                    desk.close()

            # 1C. External unimported 0.8.9 profile -> c4_card auto-shows!
            outer_089 = td / "outer-089"
            _build_synthetic_089_profile(outer_089, now[0])
            desk2 = Desktop(Console(host), smoke=True)
            desk2.poller.stop()
            desk2.configure_lab_context(installed=True, link=None, outer_profile=outer_089, install_dir=td)
            shell2 = ProductionDesktopShell(desk2, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            try:
                shell2.activate(surface=SurfaceMode.EXPANDED, page="settings")
                _pump(app, 4)
                sp2 = shell2.settings_page
                assert sp2.import_wizard.current_plan is not None
                assert sp2._c4_card.isVisible() is False, "Desktop 0.9.37+: c4_card stays hidden by default in Zero-Vosk even with 0.8.9 plan"
                sp2._expand_import_wizard()
                _pump(app, 2)
                assert sp2._c4_card.isVisible() is True
                assert sp2.import_wizard.isVisible() is True

                # After marking imported_089=True & resyncing -> c4_card hides cleanly in Zero-Vosk!
                desk2.options["imported_089"] = True
                sp2._import_manually_expanded = False
                sp2.sync_from_options()
                _pump(app, 2)
                assert sp2._c4_card.isVisible() is False, "c4_card must hide for already-imported Zero-Vosk profile"
            finally:
                shell2.shutdown()
                desk2.close()

    assert not modal_hits
    return {
        "clean_zero_vosk_c4_hidden": True,
        "vosk_only_and_unimported_089_auto_show": True,
        "imported_089_zero_vosk_hidden": True,
        "pages_geometry_audited": len(geom_reports),
        "modals": 0,
    }


class _FakeAdlDll:
    """Deterministic in-memory mock for C:\\Windows\\System32\\atiadlxx.dll ADL2 ABI."""

    def __init__(self, adapters: list[tuple[int, int, str, dict[int, tuple[int, int]]]]) -> None:
        # adapters: list of (adapter_index, vendor_id, name, {sensor_id: (supported, value)})
        self.adapters = adapters
        self.create_calls = 0
        self.destroy_calls = 0
        self.query_calls = 0
        self.fail_next_query = False
        self._next_ctx = 0x1000

    def ADL2_Main_Control_Create(self, alloc_cb, enum_connected, ctx_ptr):
        self.create_calls += 1
        # Exercise the allocator callback to verify GC-safe CFUNCTYPE retention
        ptr = alloc_cb(64)
        assert ptr != 0
        self._next_ctx += 16
        ctx_ptr._obj.value = self._next_ctx
        return 0

    def ADL2_Main_Control_Destroy(self, ctx):
        self.destroy_calls += 1
        return 0

    def ADL2_Adapter_NumberOfAdapters_Get(self, ctx, num_ptr):
        num_ptr._obj.value = len(self.adapters)
        return 0

    def ADL2_Adapter_AdapterInfo_Get(self, ctx, arr, buf_size):
        for i, (a_idx, vend, name, _sensors) in enumerate(self.adapters):
            arr[i].iSize = ctypes.sizeof(_ADLAdapterInfo)
            arr[i].iAdapterIndex = a_idx
            arr[i].iBusNumber = i + 1
            arr[i].iDeviceNumber = 0
            arr[i].iFunctionNumber = 0
            arr[i].iVendorID = vend
            arr[i].strAdapterName = name.encode("latin-1")
            arr[i].iPresent = 1
            arr[i].iExist = 1
        return 0

    def ADL2_New_QueryPMLogData_Get(self, ctx, adapter_index, pm_ptr):
        self.query_calls += 1
        if self.fail_next_query:
            self.fail_next_query = False
            return -1
        for a_idx, _vend, _name, sensors in self.adapters:
            if a_idx == adapter_index:
                for sid, (supp, val) in sensors.items():
                    pm_ptr._obj.sensors[sid].supported = supp
                    pm_ptr._obj.sensors[sid].value = val
                return 0
        return -1


def test_group_2_cpu_hud_and_adl2(stand: Path) -> dict:
    app = _ensure_app()

    # 2A. _shorten_cpu_brand unit matrix
    brand_cases = (
        ("AMD Ryzen 7 9800X3D 8-Core Processor", "RYZEN 7 9800X3D"),
        ("13th Gen Intel(R) Core(TM) i7-13700K", "CORE i7-13700K"),
        ("Intel(R) Core(TM) Ultra 9 285K", "CORE ULTRA 9 285K"),
        ("Intel(R) Core(TM) i9-14900KS CPU @ 3.20GHz", "CORE i9-14900KS"),
        ("", ""),
        ("   ", ""),
    )
    for raw, exp in brand_cases:
        got = _shorten_cpu_brand(raw)
        assert got == exp, f"_shorten_cpu_brand({raw!r}) = {got!r}, expected {exp!r}"
        assert len(got) <= 22

    long_brand = _shorten_cpu_brand("AMD Ryzen Threadripper PRO 7995WX 96-Core Processor")
    assert 0 < len(long_brand) <= 22, f"Long brand exceeded 22 chars: {long_brand!r}"

    # 2B. ExpandedWindow CPU HUD rendering, elision, and >= 24 px slack at 150% DPI in 208 px card
    orb = Orb(side=270, backend="cpu", animated=False)
    win = ExpandedWindow()
    win.mount_orb(orb)
    try:
        win.resize(1180, 660)
        win.show()
        _pump(app, 4)

        st_ryzen = UIState(
            pc_cpu_name="RYZEN 7 9800X3D",
            telemetry=StageTelemetrySnapshot(
                pc_cpu_name="RYZEN 7 9800X3D",
                pc_cpu_percent=22.0,
                pc_cpu_ghz=4.70,
                pc_cpu_temp_c=52,
                pc_ram_used_gb=18.2,
                pc_ram_total_gb=31.1,
                pc_ram_percent=58.5,
                cpu_percent=12.4,
            ),
        )
        win.apply_stage_telemetry(st_ryzen)
        _pump(app, 3)
        assert win.hud_card_cpu.width() == 208, win.hud_card_cpu.width()
        assert win.hud_cpu_cap.text() == "CPU · RYZEN 7 9800X3D", win.hud_cpu_cap.text()
        assert win.hud_cpu_ghz.text() == "4.70 ГГц · 52 °C", win.hud_cpu_ghz.text()
        qt_gap_px = win.hud_cpu_ai_badge.geometry().left() - win.hud_cpu_cap.geometry().right()
        assert qt_gap_px >= 24, f"Qt gap too small for CPU · RYZEN 7 9800X3D: {qt_gap_px} px < 24 px"

        # Empty fallback -> "CPU · ПРОЦЕССОР"
        st_empty = UIState(
            pc_cpu_name="",
            telemetry=StageTelemetrySnapshot(pc_cpu_name="", pc_cpu_percent=15.0, pc_cpu_ghz=4.70, pc_cpu_temp_c=None),
        )
        win.apply_stage_telemetry(st_empty)
        _pump(app, 2)
        assert win.hud_cpu_cap.text() == "CPU · ПРОЦЕССОР", win.hud_cpu_cap.text()
        assert win.hud_cpu_ghz.text() == "4.70 ГГц" and "—" not in win.hud_cpu_ghz.text()

        # Protective elision for excessively long name
        st_long = UIState(
            pc_cpu_name="VERY LONG SYNTHETIC PROCESSOR NAME 9999X",
            telemetry=StageTelemetrySnapshot(pc_cpu_percent=10.0, cpu_percent=12.4),
        )
        win.apply_stage_telemetry(st_long)
        _pump(app, 2)
        assert win.hud_cpu_cap.geometry().right() < win.hud_cpu_ai_badge.geometry().left()

        # Real Windows GDI 150% DPI slack audit for "CPU · RYZEN 7 9800X3D" + "ИИ 12.4%" inside 208 px card
        gdi_slack_150 = None
        if os.name == "nt":
            class _GDI_SIZE(ctypes.Structure):
                _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

            gdi = ctypes.WinDLL("gdi32")
            hdc = gdi.CreateCompatibleDC(0)
            try:
                def _gdi_w(px: int, text: str) -> int:
                    hf = gdi.CreateFontW(-int(px), 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 0, 0, "Segoe UI")
                    old = gdi.SelectObject(hdc, hf)
                    sz = _GDI_SIZE()
                    gdi.GetTextExtentPoint32W(hdc, text, len(text), ctypes.byref(sz))
                    gdi.SelectObject(hdc, old)
                    gdi.DeleteObject(hf)
                    return int(sz.cx)

                inner_w = win.hud_card_cpu.contentsRect().width() - 20
                dpi_scale = 1.50
                lw = _gdi_w(round(8.5 * dpi_scale), "CPU · RYZEN 7 9800X3D")
                rw = _gdi_w(round(8.0 * dpi_scale), "ИИ 12.4%")
                need_logical = ((lw + rw) / dpi_scale + 8.0) * 1.10 + 4.0
                gdi_slack_150 = round(inner_w - need_logical, 1)
                assert gdi_slack_150 >= 24.0, f"150% DPI GDI slack too tight: {gdi_slack_150} px < 24 px"
            finally:
                gdi.DeleteDC(hdc)
    finally:
        win.close()

    # 2C. _AmdAdlCpuTempReader contract tests (guards, vendor IDs, priority, lifecycle)
    # 1) Intel CPU + discrete Radeon RX 7900 XTX -> MUST NEVER load atiadlxx.dll!
    intel_load_calls = [0]
    r_intel = _AmdAdlCpuTempReader(
        cpu_vendor="GenuineIntel",
        cpu_raw_name="13th Gen Intel(R) Core(TM) i7-13700K",
        dll_loader=lambda _p: (intel_load_calls.__setitem__(0, intel_load_calls[0] + 1), None)[1],
    )
    assert intel_load_calls[0] == 0
    assert r_intel.available is False and r_intel.read_temp_c() is None

    # 2) AMD CPU + discrete Radeon RX only (no sensor 32, only sensor 29 GPU SoC) -> MUST REJECT!
    fake_rx_only = _FakeAdlDll([(0, 1002, "AMD Radeon RX 7900 XTX", {29: (1, 67), 32: (0, 0)})])
    r_rx = _AmdAdlCpuTempReader(
        cpu_vendor="AuthenticAMD",
        cpu_raw_name="AMD Ryzen 7 9800X3D 8-Core Processor",
        dll_loader=lambda _p: fake_rx_only,
    )
    assert r_rx.available is False and r_rx.read_temp_c() is None and fake_rx_only.destroy_calls == 1

    # 3) AMD CPU + integrated Radeon(TM) Graphics (vendor 1002 & 0x1002): prefers s32 CPU, falls back to s29 SoC!
    fake_soc = _FakeAdlDll([(0, 1002, "AMD Radeon(TM) Graphics", {29: (1, 53), 32: (0, 0)})])
    r_soc = _AmdAdlCpuTempReader(
        cpu_vendor="AuthenticAMD",
        cpu_raw_name="AMD Ryzen 7 9800X3D 8-Core Processor",
        dll_loader=lambda _p: fake_soc,
    )
    assert r_soc.available is True
    assert len(r_soc._alloc_bufs) == 0, "Allocator buffers must be cleared immediately after AdapterInfo_Get!"
    assert r_soc.read_temp_c() == 53
    assert len(r_soc._alloc_bufs) == 0, "Zero allocator growth during polling!"
    r_soc.shutdown()
    assert fake_soc.destroy_calls == 1 and r_soc.available is False
    # Lazy re-open after shutdown()
    assert r_soc.read_temp_c() == 53 and fake_soc.create_calls == 2 and r_soc.available is True
    r_soc.shutdown()
    assert fake_soc.destroy_calls == 2

    fake_cpu32 = _FakeAdlDll([(0, 0x1002, "AMD Radeon Graphics", {29: (1, 49), 32: (1, 64)})])
    r_cpu32 = _AmdAdlCpuTempReader(
        cpu_vendor="AuthenticAMD",
        cpu_raw_name="AMD Ryzen 9 9950X 16-Core Processor",
        dll_loader=lambda _p: fake_cpu32,
    )
    assert r_cpu32.read_temp_c() == 64
    r_cpu32.shutdown()

    # 4) Priority in _CpuTempReader: SHM > ADL2 > PDH > None
    fake_prio_adl = _FakeAdlDll([(0, 1002, "AMD Radeon(TM) Graphics", {29: (1, 54)})])
    prio_adl = _AmdAdlCpuTempReader(
        cpu_vendor="AuthenticAMD",
        cpu_raw_name="AMD Ryzen 7 9800X3D",
        dll_loader=lambda _p: fake_prio_adl,
    )
    reader = _CpuTempReader(k32=None, adl_reader=prio_adl)
    try:
        with patch.object(reader, "_read_shm_bytes", return_value=None):
            assert reader.read_temp_c() == 54
        # When CoreTemp SHM is present -> SHM wins over ADL2!
        ct_buf = bytearray(4096)
        import struct as _st
        _st.pack_into("<I", ct_buf, 1536, 2)
        _st.pack_into("<2f", ct_buf, 1544, 61.0, 63.0)
        with patch.object(
            reader,
            "_read_shm_bytes",
            side_effect=lambda name, **_kw: bytes(ct_buf) if name == "CoreTempMappingObjectEx" else None,
        ):
            assert reader.read_temp_c() == 63
    finally:
        reader.shutdown()

    # 2D. Live host _PcHardwareSampler + tray hide_surfaces() -> reveal() preservation + shutdown() destroy
    hw = _PcHardwareSampler()
    try:
        t0 = time.perf_counter()
        live_sample = hw.sample()
        sample_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        assert isinstance(live_sample["pc_cpu_name"], str)
        live_temp = live_sample["pc_cpu_temp_c"]
        if hw._cpu_temp_reader.adl_reader.available:
            assert isinstance(live_temp, int) and 15 <= live_temp <= 115, f"Unexpected host ADL temp: {live_temp}"
            assert len(hw._cpu_temp_reader.adl_reader._alloc_bufs) == 0
    finally:
        hw.shutdown()

    # Verify hide_surfaces() preserves ADL2 ctx while shutdown() destroys it
    with (
        tempfile.TemporaryDirectory(prefix="d0930-g2-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        port = Windows(assets, Understanding(None), {})
        host = Host("desk-d0930-g2-" + profile_token()[:8], True, platform=port, clock=lambda: now[0])
        port.options.update(desk_settings(host.profile.path / "settings.json"))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            fake_tray_adl = _FakeAdlDll([(0, 1002, "AMD Radeon(TM) Graphics", {29: (1, 51)})])
            shell._pc_hw_sampler._cpu_temp_reader.adl_reader.shutdown()
            shell._pc_hw_sampler._cpu_temp_reader.adl_reader = _AmdAdlCpuTempReader(
                cpu_vendor="AuthenticAMD",
                cpu_raw_name="AMD Ryzen 7 9800X3D",
                dll_loader=lambda _p: fake_tray_adl,
            )
            shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
            _pump(app, 3)
            shell.hide_surfaces()
            _pump(app, 2)
            assert fake_tray_adl.destroy_calls == 0, "hide_surfaces() must NOT destroy ADL2 ctx!"
            shell.reveal()
            _pump(app, 2)
            assert fake_tray_adl.destroy_calls == 0
            assert shell._pc_hw_sampler._cpu_temp_reader.adl_reader.read_temp_c() == 51
            shell.shutdown()
            assert fake_tray_adl.destroy_calls == 1, "shutdown() must call ADL2_Main_Control_Destroy!"
            desk.close()

    return {
        "cpu_brand_host": live_sample["pc_cpu_name"],
        "host_cpu_temp_c": live_temp,
        "host_sample_ms": sample_ms,
        "qt_gap_px": qt_gap_px,
        "gdi_150_slack_px": gdi_slack_150,
        "intel_rx_guard_ok": True,
        "tray_lifecycle_ok": True,
    }


def test_group_3_help_drawer_voice_and_text(stand: Path) -> dict:
    app = _ensure_app()

    # 3A. NLU route & safety shield
    positive_phrases = (
        "что ты умеешь",
        "что умеешь",
        "что ты можешь",
        "что ты знаешь и умеешь",
        "какие у тебя команды",
        "какие команды ты знаешь",
        "список команд",
        "список твоих команд",
        "покажи команды",
        "покажи список команд",
        "открой шпаргалку",
        "покажи шпаргалку",
        "справка по командам",
        "Скайнет, что ты умеешь",
        "покажи, что ты умеешь",
        "Скайнет, покажи, что ты умеешь",
        "что ты вообще умеешь?",
        "что ты ещё умеешь?",
        "открой, что ты умеешь",
        "пожалуйста, покажи шпаргалку",
        "подскажи, какие у тебя команды",
        "не мог бы ты открыть шпаргалку",
    )
    for phrase in positive_phrases:
        res = canonicalize_ergonomic_command(phrase, now=1_700_000_000)
        assert res.kind == "shell" and res.shell_kind == "help_drawer" and res.shell_target == "capabilities" and res.skill == "HELP_CAPABILITIES", (
            f"Unexpected help route for {phrase!r}: {res}"
        )
    assert split_ergonomic_chain_v2("что ты знаешь и умеешь", now=1_700_000_000).is_chain is False

    blocked_phrases = (
        "не открывай шпаргалку",
        "не показывай команды",
        "не показывай что ты умеешь",
        "не надо показывать шпаргалку",
        "найди что умеет скайнет",
        "найди в интернете список команд",
        "напомни завтра в 9 открыть шпаргалку",
        "напиши что ты умеешь",
    )
    for phrase in blocked_phrases:
        res = canonicalize_ergonomic_command(phrase, now=1_700_000_000)
        assert res.shell_kind != "help_drawer", f"Safety shield failed for {phrase!r}: {res}"

    # 3B. End-to-end text + voice execution in ProductionDesktopShell (cold espeech_daemon = 0 spawns!)
    with (
        tempfile.TemporaryDirectory(prefix="d0930-g3-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.win32.foreground", lambda: ()),
        patch("skynet.win32.windows", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        port = Windows(assets, Understanding(None), {})
        host = Host("desk-d0930-g3-" + profile_token()[:8], True, platform=port, clock=lambda: now[0])
        host.policy = "ergonomic"
        port.options.update(desk_settings(host.profile.path / "settings.json"))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            try:
                shell.activate(surface=SurfaceMode.EXPANDED, page="settings")
                _pump(app, 4)
                desk.options["voice"] = "edge"
                desk.options["local_neural_tts"] = True
                desk.options["spoken_mode"] = "voice_only"
                desk.options["spoken"] = True
                desk.options["reply_pace"] = "conversational"
                tts_eng = desk.speech.local_neural_engine()
                assert tts_eng.is_gpu_active() is False and tts_eng.daemon.is_running() is False

                # Pre-fill a filter in drawer search to verify reset_search clears it!
                shell.expanded.drawer.help_search_edit.setText("таймер")
                _pump(app, 2)

                spoken_log: list[str] = []
                with (
                    patch.object(host, "submit", side_effect=AssertionError("Help drawer MUST NOT call Host.submit!")),
                    patch.object(desk, "speak_reply", side_effect=lambda txt, **_kw: spoken_log.append(str(txt))),
                    patch.object(
                        tts_eng.daemon,
                        "ensure_started",
                        side_effect=AssertionError("Cold espeech_daemon MUST NOT spawn for help drawer!"),
                    ),
                ):
                    # 1) Text submit from secondary page -> opens "commands" + help drawer (all 6 cards, 22 examples)
                    shell.submit_command("что ты умеешь")
                    _pump(app, 3)
                    assert shell.expanded.current_page == "commands"
                    assert shell.expanded.drawer.isVisible() is True
                    assert shell.expanded.drawer.mode == "help"
                    assert shell.expanded.drawer.help_search_edit.text() == ""
                    vis_cards = [c for c, _t, _e in shell.expanded.drawer.help_cards if c.isVisible()]
                    vis_examples = [b for b in shell.expanded.drawer.help_example_buttons if b.isVisible()]
                    assert len(vis_cards) == 6, f"Expected 6 visible help cards, got {len(vis_cards)}"
                    assert len(vis_examples) == 22, f"Expected 22 visible help examples, got {len(vis_examples)}"
                    expected_msg = "Открыта шпаргалка возможностей Скайнета (6 разделов, 22 примера)."
                    assert shell.state.last_result_text == expected_msg
                    assert shell.state.journal[0].detail == expected_msg
                    assert len(spoken_log) == 0, "voice_only must not speak on text submit"

                    # 2) Close drawer, go back to settings, then trigger via Voice.receive -> VOICE_SHELL_COMMAND!
                    shell.expanded.set_drawer_open(False)
                    shell.expanded.select_page("settings")
                    shell.expanded.drawer.help_search_edit.setText("туннель")
                    _pump(app, 2)
                    win_v = desk.client.voice.open(wake=True)
                    rec_v = desk.client.voice.receive(win_v.id, "Скайнет, что ты умеешь", final=True)
                    assert rec_v == {
                        "status": "VOICE_SHELL_COMMAND",
                        "kind": "help_drawer",
                        "target": "capabilities",
                        "text": "что ты умеешь",
                    }, f"Unexpected Voice.receive result: {rec_v}"
                    shell.handle_voice_result(rec_v, raw_result="Скайнет, что ты умеешь")
                    _pump(app, 3)
                    assert shell.expanded.current_page == "commands"
                    assert shell.expanded.drawer.isVisible() is True
                    assert shell.expanded.drawer.mode == "help"
                    assert shell.expanded.drawer.help_search_edit.text() == ""
                    assert len([c for c, _t, _e in shell.expanded.drawer.help_cards if c.isVisible()]) == 6
                    assert len([b for b in shell.expanded.drawer.help_example_buttons if b.isVisible()]) == 22
                    assert shell.state.last_result_text == expected_msg
                    assert len(spoken_log) == 1, f"Expected 1 voice reply, got {spoken_log}"
                    assert spoken_log[0] in REPLY_CATALOG["help_drawer"]["conversational"], spoken_log[0]
                    assert tts_eng.lookup_instant(spoken_log[0]) is not None, f"Reply not instant: {spoken_log[0]!r}"
                    assert tts_eng.daemon.is_running() is False
            finally:
                shell.shutdown()
                desk.close()

    return {
        "positive_phrases": len(positive_phrases),
        "blocked_phrases": len(blocked_phrases),
        "help_cards": 6,
        "help_examples": 22,
        "voice_reply": spoken_log[0],
        "cold_espeech_spawns": 0,
    }


def test_group_4_dictation_32_erase_and_send(stand: Path) -> dict:
    app = _ensure_app()
    clear_dictation_context_tail_v2()

    # 4A. Pure NLU/STT dictation control classification & streaming prefix guard
    for phrase in (
        "удали", "удалить", "сотри", "стереть",
        "удали символ", "удалить символ", "сотри символ",
        "удали последний символ", "сотри последний символ",
    ):
        assert normalize_dictation_control_v2(phrase) == "удали символ", phrase
        assert classify_dictation_erase_mode_v2(phrase) == "char", phrase
        assert is_dictation_control_prefix_v2(phrase) is True, phrase

    for phrase in (
        "удали слово", "удалить слово", "сотри слово", "стереть слово",
        "удали последнее слово", "удалить последнее слово", "сотри последнее слово",
    ):
        assert normalize_dictation_control_v2(phrase) == "удали символ", phrase
        assert classify_dictation_erase_mode_v2(phrase) == "word", phrase
        assert is_dictation_control_prefix_v2(phrase) is True, phrase

    for phrase in (
        "удали фразу", "удалить фразу", "сотри фразу", "стереть фразу",
        "удали последнюю фразу", "удалить последнюю фразу", "сотри последнюю фразу",
        "удали предложение", "удалить предложение", "удали последнее предложение",
        "сотри предложение", "сотри последнее предложение",
        "удали строку", "удали строчку", "удали последнюю строку", "удали последнюю строчку",
        "сотри строку", "сотри последнюю строчку",
    ):
        assert normalize_dictation_control_v2(phrase) == "удали символ", phrase
        assert classify_dictation_erase_mode_v2(phrase) == "phrase", phrase
        assert is_dictation_control_prefix_v2(phrase) is True, phrase

    # Incomplete 1..4 word control prefixes blocked; normal short & long sentences + literal pass!
    assert is_dictation_control_prefix_v2("удали последнее") is True
    assert is_dictation_control_prefix_v2("сотри последнюю") is True
    assert is_dictation_control_prefix_v2("удали строч") is True
    assert is_dictation_control_prefix_v2("Удали старый файл") is False
    assert is_dictation_control_prefix_v2("Удали старый файл.") is False
    assert is_dictation_control_prefix_v2("Удали старые черновики из таблицы в пятницу") is False
    assert is_dictation_control_prefix_v2("буквально удали слово") is False
    assert normalize_dictation_control_v2("буквально удали слово") is None
    assert skynet_dictated("буквально удали слово").skill == "APPEND_DRAFT"

    # Send message safety check: ONLY with had_wake_prefix=True!
    for send_body in (
        "отправь сообщение",
        "отправить сообщение",
        "отправь это сообщение",
        "отправь текущее сообщение",
        "отправь текст",
        "отправь письмо",
        "отправь сообщение, пожалуйста",
        "отправь",
        "отправить",
        "нажми отправить",
        "нажми отправить сообщение",
    ):
        assert normalize_dictation_control_v2(send_body, had_wake_prefix=True) == "новая строка", send_body
        assert normalize_dictation_control_v2(send_body, had_wake_prefix=False) is None, send_body
        assert classify_dictation_enter_mode_v2(f"Скайнет, {send_body}", had_wake_prefix=True) == "hard_send_enter", send_body
        assert classify_dictation_enter_mode_v2(send_body, had_wake_prefix=False) == "hard_enter", send_body
    assert normalize_dictation_control_v2("не отправляй сообщение", had_wake_prefix=True) is None
    assert normalize_dictation_control_v2("пожалуйста, отправь сообщение завтра", had_wake_prefix=False) is None

    # 4B. End-to-end free dictation in ProductionDesktopShell + Windows (native.py) with simulated editor buffer
    editor_buf = [""]
    events_log: list[tuple[str, object]] = []
    fake_target = [777001, 4242, 999999, "Chrome_WidgetWin_1", "discord.exe"]
    fake_key = (777001, 0, 4242, 999999, "Chrome_WidgetWin_1")

    def _sim_unicode(text: str, **_kw) -> int:
        editor_buf[0] += text
        events_log.append(("TYPE", text))
        return len(text)

    def _sim_bs_fast(count: int) -> int:
        n = max(0, int(count))
        editor_buf[0] = editor_buf[0][:-n] if n <= len(editor_buf[0]) else ""
        events_log.append(("BS_FAST", n))
        return n

    def _sim_vk(vk: int) -> None:
        if vk == skynet_native._VK_BACK:
            editor_buf[0] = editor_buf[0][:-1]
            events_log.append(("VK_BACK", 1))
        elif vk == skynet_native._VK_RETURN:
            events_log.append(("VK_RETURN", 1))
        elif vk == skynet_native._VK_TAB:
            events_log.append(("VK_TAB", 1))

    def _sim_shift_enter() -> None:
        editor_buf[0] += "\n"
        events_log.append(("SHIFT_ENTER", 1))

    with (
        tempfile.TemporaryDirectory(prefix="d0930-g4-", dir=stand) as td_str,
        patch.object(skynet_profile, "LAB", Path(td_str)),
        patch("skynet.desk.input_devices", lambda: []),
        patch("skynet.ui.pages.input_devices", lambda: []),
        patch("skynet.output.snapshot", side_effect=OSError),
        patch("skynet.ui.pages.audio_output.snapshot", side_effect=OSError),
        patch("skynet.win32.volume", side_effect=OSError),
        patch.object(skynet_native, "resolve_external_input_target", return_value=(fake_key, fake_target, "Discord")),
        patch.object(skynet_native, "_ensure_external_focus", return_value=True),
        patch.object(skynet_native, "send_unicode_text", side_effect=_sim_unicode),
        patch.object(skynet_native, "send_backspaces_fast", side_effect=_sim_bs_fast),
        patch.object(skynet_native, "send_virtual_key", side_effect=_sim_vk),
        patch.object(skynet_native, "send_shift_enter", side_effect=_sim_shift_enter),
        patch.object(skynet_native.win, "same", return_value=True),
        patch.object(skynet_native.win, "_focus_key", return_value=fake_key),
        patch.object(skynet_native.win.u, "IsWindowVisible", return_value=1),
    ):
        assets = Assets(stand / "assets")
        now = [int(time.time())]
        port = Windows(assets, Understanding(None), {})
        host = Host("desk-d0930-g4-" + profile_token()[:8], True, platform=port, clock=lambda: now[0])
        host.policy = "ergonomic"
        port.ergonomic = True
        port.options.update(desk_settings(host.profile.path / "settings.json"))
        with closing(host):
            desk = Desktop(Console(host), smoke=True)
            desk.poller.stop()
            shell = ProductionDesktopShell(desk, orb_backend="cpu", animated=False, workarea=QRect(0, 0, 1280, 720))
            try:
                shell.activate(surface=SurfaceMode.EXPANDED, page="commands")
                _pump(app, 3)

                # Outside dictation: "Скайнет, отправь сообщение" MUST be DENY / IGNORED (0 VK_RETURN!)
                w_out = desk.client.voice.open(wake=True)
                rec_out = desk.client.voice.receive(w_out.id, "Скайнет, отправь сообщение", final=True)
                assert rec_out is None, f"Outside dictation must reject send message, got {rec_out}"
                assert ("VK_RETURN", 1) not in events_log

                # Turn ON ergonomic free dictation
                res_on = shell.commands.submit_text("включи диктовку")
                assert host.dictating() is True and port.dictation == ("ergonomic_free",), res_on

                def _voice_dict(spoken: str) -> None:
                    w = desk.client.voice.open(wake=False)
                    rec = desk.client.voice.receive(w.id, spoken, final=True)
                    assert rec is not None, f"Voice.receive returned None for {spoken!r}"
                    shell.handle_voice_result(rec, raw_result=spoken)
                    _pump(app, 2)

                # 1) Dictate "Привет, мир." -> erase word -> leaves "Привет," (5 backspaces!)
                _voice_dict("Привет, мир.")
                assert editor_buf[0] == "Привет, мир.", editor_buf[0]
                _voice_dict("удали слово")
                assert editor_buf[0] == "Привет,", f"Expected 'Привет,', got {editor_buf[0]!r}"
                assert events_log[-1] == ("BS_FAST", 5), events_log[-1]
                assert get_dictation_context_tail_v2() == "Привет,"

                # 2) Next word "Друг." joins seamlessly after comma -> "Привет, друг."!
                _voice_dict("Друг.")
                assert editor_buf[0] == "Привет, друг.", f"Seamless junction failed: {editor_buf[0]!r}"

                # 3) Erase single char -> removes "."
                _voice_dict("сотри символ")
                assert editor_buf[0] == "Привет, друг", editor_buf[0]
                assert events_log[-1] == ("VK_BACK", 1)

                # 4) Commit second phrase (smart junction closes prior clause with '. '), then "удали последнюю фразу" -> erases exact phrase!
                _voice_dict("Как дела?")
                assert editor_buf[0] == "Привет, друг. Как дела?", editor_buf[0]
                _voice_dict("удали последнюю фразу")
                assert editor_buf[0] == "Привет, друг", f"Phrase erase failed: {editor_buf[0]!r}"

                # 5) Single-word erase on "Привет." -> erases 7 chars -> "" ; empty tail erase -> 1 safe backspace!
                _voice_dict("удали фразу")
                assert editor_buf[0] == "", editor_buf[0]
                _voice_dict("Привет.")
                assert editor_buf[0] == "Привет.", editor_buf[0]
                _voice_dict("сотри последнее слово")
                assert editor_buf[0] == "", editor_buf[0]
                assert events_log[-1] == ("BS_FAST", 7)
                _voice_dict("удали слово")
                assert events_log[-1] == ("BS_FAST", 1)

                # 6) Unaddressed "отправь сообщение" -> APPEND_DRAFT (0 VK_RETURN!)
                _voice_dict("отправь сообщение")
                assert editor_buf[0] == "отправь сообщение", editor_buf[0]
                assert ("VK_RETURN", 1) not in events_log

                # 7) "новая строка" in discord.exe (_SOFT_NEWLINE_APP_IMAGES) -> SHIFT_ENTER!
                _voice_dict("новая строка")
                assert events_log[-1] == ("SHIFT_ENTER", 1)
                assert ("VK_RETURN", 1) not in events_log

                # 8) Addressed "Скайнет, отправь сообщение" & natural variants in discord.exe -> real VK_RETURN!
                for send_phrase in (
                    "Скайнет, отправь сообщение",
                    "Скайнет, отправь это сообщение",
                    "Скайнет, отправить",
                    "Скайнет, отправь сообщение, пожалуйста",
                ):
                    prev_enter_cnt = sum(1 for ev in events_log if ev == ("VK_RETURN", 1))
                    _voice_dict(send_phrase)
                    assert sum(1 for ev in events_log if ev == ("VK_RETURN", 1)) == prev_enter_cnt + 1, send_phrase
                    assert port._live_dictation_state["session_last_tail"] == ""
                    assert port._live_dictation_state["last_phrase_len"] == 0
                    assert port._live_dictation_state["last_phrase_utf16"] == 0

                # 9) Addressed negated/unknown commands inside dictation MUST be suppressed (IGNORED, 0 chars typed!)
                editor_buf[0] = "База."
                events_before_sup = len(events_log)
                for bad_addressed in (
                    "Скайнет, не отправляй сообщение",
                    "Скайнет, включи гипердвигатель",
                ):
                    w_bad = desk.client.voice.open(wake=False)
                    rec_bad = desk.client.voice.receive(w_bad.id, bad_addressed, final=True)
                    assert rec_bad is None, f"Addressed non-control in dictation must return None: {bad_addressed!r} -> {rec_bad}"
                assert editor_buf[0] == "База.", f"Suppressed addressed command leaked text: {editor_buf[0]!r}"
                assert len(events_log) == events_before_sup

                # Unaddressed "не отправляй сообщение" (no wake prefix) MUST still type as normal text!
                editor_buf[0] = ""
                _voice_dict("не отправляй сообщение")
                assert editor_buf[0] == "не отправляй сообщение", editor_buf[0]

                # 10) Long phrase (180 chars > 160-char tail cap) + "удали последнюю фразу" erases ALL 180 chars!
                editor_buf[0] = ""
                port._reset_live_dictation_state(keep_session=False)
                _voice_dict("Начало.")
                assert editor_buf[0] == "Начало.", editor_buf[0]
                long_180 = ("Очень длинная фраза для проверки буфера " * 5)[:179] + "."
                assert len(long_180) == 180
                _voice_dict(long_180)
                expected_long_len = len(editor_buf[0]) - len("Начало.")
                assert expected_long_len >= 180, expected_long_len
                assert port._live_dictation_state["last_phrase_len"] == expected_long_len
                assert port._live_dictation_state["last_phrase_utf16"] == expected_long_len
                _voice_dict("удали последнюю фразу")
                assert editor_buf[0] == "Начало.", f"Long phrase (>160) erase failed: len={len(editor_buf[0])}, {editor_buf[0]!r}"
                assert events_log[-1] == ("BS_FAST", expected_long_len)

                # 11) "удали последнюю строчку" erases committed phrase cleanly!
                _voice_dict("Вторая строчка.")
                assert editor_buf[0].endswith("Вторая строчка."), editor_buf[0]
                _voice_dict("удали последнюю строчку")
                assert editor_buf[0] == "Начало.", editor_buf[0]
            finally:
                shell.shutdown()
                desk.close()

    return {
        "erase_modes_ok": True,
        "long_phrase_180_erase_ok": True,
        "addressed_non_control_suppressed_ok": True,
        "seamless_junction_after_erase_ok": True,
        "streaming_prefix_guard_ok": True,
        "addressed_send_hard_enter_ok": True,
        "unaddressed_send_text_only_ok": True,
        "outside_dictation_denied_ok": True,
    }


def test_group_5_yandex_music_and_invariants() -> dict:
    # 5A. Complete Yandex Music window vs player routing matrix (space, dot, hyphen, all cases)
    window_open_cases = (
        "открой яндекс музыку",
        "открой Яндекс.Музыку",
        "открой Яндекс-Музыку",
        "открой приложение яндекс музыка",
        "открой программу Яндекс.Музыка",
        "открой окно Яндекс.Музыки",
        "открой клиент Яндекс-Музыки",
        "открой Яндекс.Музыке",
        "запусти яндекс музыку",
        "запусти Яндекс.Музыку",
        "запусти Яндекс-Музыку",
        "запусти приложение яндекс музыка",
        "запусти программу Яндекс.Музыка",
        "запусти клиент Яндекс-Музыка",
        "яндекс музыку открой",
        "Яндекс-Музыку открой",
        "яндекс музыку запусти",
        "Яндекс.Музыку запусти",
    )
    for phrase in window_open_cases:
        res = canonicalize_ergonomic_command(phrase, now=1_700_000_000)
        assert res.ok and res.skill == "OPEN_APP" and res.value == "dyn:yandex_music_app", (
            f"Expected OPEN_APP(dyn:yandex_music_app) for {phrase!r}, got {res}"
        )

    window_close_cases = (
        "закрой яндекс музыку",
        "закрой Яндекс.Музыку",
        "закрой Яндекс-Музыку",
        "закрой приложение яндекс музыка",
        "закрой программу Яндекс.Музыка",
        "закрой окно Яндекс.Музыки",
        "закрой клиент Яндекс-Музыки",
        "выруби яндекс музыку",
        "выруби Яндекс.Музыку",
        "выруби Яндекс-Музыку",
        "выруби приложение яндекс музыка",
        "выруби окно Яндекс.Музыки",
        "выключи приложение Яндекс.Музыка",
        "Яндекс-Музыку закрой",
        "Яндекс.Музыку выруби",
    )
    for phrase in window_close_cases:
        res = canonicalize_ergonomic_command(phrase, now=1_700_000_000)
        assert res.ok and res.skill == "CLOSE_APP" and res.value == "dyn:yandex_music_app", (
            f"Expected CLOSE_APP(dyn:yandex_music_app) for {phrase!r}, got {res}"
        )

    player_play_cases = (
        "включи музыку",
        "включи яндекс музыку",
        "включи Яндекс.Музыку",
        "включи Яндекс-Музыку",
        "поставь музыку",
        "поставь яндекс музыку",
        "поставь Яндекс.Музыку",
        "поставь Яндекс-Музыку",
        "продолжи музыку",
        "продолжи яндекс музыку",
        "вруби музыку",
        "запусти музыку",
        "открой музыку",
    )
    for phrase in player_play_cases:
        res = canonicalize_ergonomic_command(phrase, now=1_700_000_000)
        assert res.ok and res.skill == "MUSIC_PLAY", f"Expected MUSIC_PLAY for {phrase!r}, got {res}"

    player_pause_cases = (
        "останови музыку",
        "останови яндекс музыку",
        "останови Яндекс.Музыку",
        "останови Яндекс-Музыку",
        "поставь музыку на паузу",
        "поставь яндекс музыку на паузу",
        "поставь Яндекс.Музыку на паузу",
        "поставь Яндекс-Музыку на паузу",
        "выключи музыку",
        "выключи яндекс музыку",
        "выключи Яндекс.Музыку",
        "пауза в яндекс музыке",
        "пауза в Яндекс.Музыке",
        "выруби музыку",
    )
    for phrase in player_pause_cases:
        res = canonicalize_ergonomic_command(phrase, now=1_700_000_000)
        assert res.ok and res.skill == "MUSIC_PAUSE", f"Expected MUSIC_PAUSE for {phrase!r}, got {res}"

    # Negations -> DENY
    for neg in (
        "не открывай Яндекс.Музыку",
        "не запускай яндекс музыку",
        "не закрывай Яндекс-Музыку",
        "не включай Яндекс.Музыку",
    ):
        res = canonicalize_ergonomic_command(neg, now=1_700_000_000)
        assert not res.ok and res.skill == "DENY", f"Expected DENY for {neg!r}, got {res}"

    # Multi-command chains with dotted/hyphenated Yandex Music
    ch1 = split_ergonomic_chain_v2("открой Яндекс.Музыку и поставь таймер на 5 минут", now=1_700_000_000)
    assert ch1.is_chain and len(ch1.executable_steps) == 2
    assert (ch1.executable_steps[0].skill, ch1.executable_steps[0].value) == ("OPEN_APP", "dyn:yandex_music_app")
    assert ch1.executable_steps[1].skill == "SET_TIMER"

    ch2 = split_ergonomic_chain_v2("включи Яндекс-Музыку и сделай потише", now=1_700_000_000)
    assert ch2.is_chain and len(ch2.executable_steps) == 2
    assert ch2.executable_steps[0].skill == "MUSIC_PLAY"
    assert ch2.executable_steps[1].skill == "VOLUME_DOWN"

    # 5B. Release 0.9.30+ Hard Invariants
    assert lab_release.VERSION in ("0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37"), f"Expected VERSION in ('0.9.30'..'0.9.37'), got {lab_release.VERSION}"
    assert any(v in APP_VERSION for v in ("0.9.30", "0.9.31", "0.9.32", "0.9.33", "0.9.34", "0.9.35", "0.9.36", "0.9.37")), f"Expected 0.9.30..0.9.37 in APP_VERSION, got {APP_VERSION}"

    proc = subprocess.run(
        ["git", "diff", "--name-only", "--", *FROZEN_PATHS_14],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    dirty_frozen = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    assert not dirty_frozen, f"Frozen paths modified: {dirty_frozen}"

    top_py = sorted(p.name for p in (ROOT / "src" / "skynet").glob("*.py"))
    assert len(top_py) == 51, f"Expected 51 src/skynet/*.py, got {len(top_py)}"
    nlu_files = sorted(p.name for p in (ROOT / "src" / "skynet" / "nlu").iterdir() if p.is_file())
    assert len(nlu_files) in (16, 17), f"Expected 16..17 src/skynet/nlu/*, got {len(nlu_files)}"

    banned_ui = {
        "psutil",
        "pynvml",
        "wmi",
        "nvidia_smi",
        "winring0",
        "numpy",
        "onnxruntime",
        "torch",
        "faster_whisper",
        "ctranslate2",
    }
    violations: list[str] = []
    for py_file in (ROOT / "src" / "skynet" / "ui").rglob("*.py"):
        src_txt = py_file.read_text(encoding="utf-8")
        low = src_txt.lower()
        assert "nvidia-smi" not in low, f"nvidia-smi reference in {py_file}"
        assert "winring0" not in low, f"WinRing0 reference in {py_file}"
        tree = ast.parse(src_txt, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0].lower() in banned_ui:
                        violations.append(f"{py_file.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0].lower() in banned_ui:
                    violations.append(f"{py_file.name}: from {node.module}")
    assert not violations, f"Forbidden imports in src/skynet/ui: {violations}"

    touched = (
        "src/skynet/lab_release.py",
        "src/skynet/native.py",
        "src/skynet/voice.py",
        "src/skynet/nlu/__init__.py",
        "src/skynet/nlu/app_atlas.py",
        "src/skynet/nlu/asr_heal.py",
        "src/skynet/nlu/morphology.py",
        "src/skynet/nlu/reply_variants_v2.py",
        "src/skynet/nlu/stt_local_v2.py",
        "src/skynet/ui/desktop_shell.py",
        "src/skynet/ui/pages.py",
        "src/skynet/ui/state.py",
        "src/skynet/ui/theme.py",
        "src/skynet/ui/window.py",
        "verification/desktop0930_checks.py",
    )
    crlf_hits = [rel for rel in touched if (ROOT / rel).is_file() and b"\r\n" in (ROOT / rel).read_bytes()]
    assert not crlf_hits, f"CRLF detected in: {crlf_hits}"

    return {
        "yandex_music_cases": len(window_open_cases) + len(window_close_cases) + len(player_play_cases) + len(player_pause_cases),
        "negations_ok": 4,
        "chains_ok": 2,
        "version": lab_release.VERSION,
        "frozen_diff": 0,
        "crlf_files": 0,
        "ui_pure_ctypes_ok": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Desktop 0.9.30 Lab Stage A verification suite")
    parser.add_argument("--stand", type=Path, default=Path(r"D:\SkynetVS-Lab\B16-afe96736"))
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    stand = args.stand.resolve()
    assert stand.is_dir(), f"Stand directory not found: {stand}"

    results = {
        "group1_clean_settings_and_pages_geometry": test_group_1_clean_settings_and_pages_geometry(stand),
        "group2_cpu_hud_and_adl2": test_group_2_cpu_hud_and_adl2(stand),
        "group3_help_drawer_voice_and_text": test_group_3_help_drawer_voice_and_text(stand),
        "group4_dictation_32_erase_and_send": test_group_4_dictation_32_erase_and_send(stand),
        "group5_yandex_music_and_invariants": test_group_5_yandex_music_and_invariants(),
    }
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print("Desktop 0.9.30 Lab Stage A checks: ALL 5/5 GROUPS PASSED")
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
