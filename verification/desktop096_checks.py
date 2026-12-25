"""Desktop 0.9.6 P0 hotfix verification suite:
- Sibling Edge TTS cache outside foundation-* profiles (tts-cache-<profile>).
- Safe automatic legacy migration of 0.9.3-0.9.5 <profile>/tts_cache in Profile.__init__
  and configure_installed_b_container without weakening unexpected_link invariants.
- Mandatory reopen (Host(..., create=False)) + transfer.inventory checks after TTS disk caching.
- Optional real packaged SkynetVS.exe two-launch installed-worker recovery test on a pre-seeded
  legacy <profile>/tts_cache profile inside an isolated LOCALAPPDATA under D:/SkynetVS-Lab.

Runs strictly on isolated temporary profiles in D:/SkynetVS-Lab with zero live network,
zero physical audio devices, zero modal dialogs, and zero access to the owner's profile.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# Early stand deps bootstrap so direct invocation works cleanly without runpy wrappers.
for _i, _arg in enumerate(sys.argv[1:]):
    if _arg == "--stand" and _i + 2 < len(sys.argv):
        _deps = Path(sys.argv[_i + 2]) / "deps"
        if _deps.is_dir() and str(_deps) not in sys.path:
            sys.path.insert(0, str(_deps))
        break
for _dep_cand in (
    Path(r"D:\SkynetVS-Lab\B16-afe96736\deps"),
    Path(r"D:\SkynetVS-Lab\desktop-089\env\Lib\site-packages"),
):
    if _dep_cand.is_dir() and str(_dep_cand) not in sys.path:
        sys.path.append(str(_dep_cand))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from skynet import lab_release
from skynet import lab_runtime
from skynet import profile as skynet_profile
from skynet import transfer
from skynet.assets import Assets
from skynet.desk import DEFAULTS, Desktop
from skynet.host import Host
from skynet.interface import Console
from skynet.language import Understanding
from skynet.native import Windows
from skynet.profile import (
    relocate_legacy_tts_cache,
    set_lab_root,
    token,
    tts_cache_dir,
)
from skynet.sound import AudioRun, Speech, _edge_cache_key
from skynet.ui.pages import APP_VERSION
from skynet.winvoice import edge_text

ZONE = timezone(timedelta(hours=3))
START_CLOCK = int(datetime(2026, 12, 18, 15, 0, tzinfo=ZONE).timestamp())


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


def make_mp3_buffer_24k_mono(frames: int = 6, gain: int = 200) -> bytes:
    """Construct valid 144-byte MPEG-2 Layer III 24000 Hz 48 kbps mono audible frames."""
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
    frame = hdr + bits.to_bytes(9, "big") + int("1110011100000000", 2).to_bytes(2, "big") + bytes(129)
    assert len(frame) == 144
    return frame * frames


class _FakeRawOutputStream:
    def __init__(self, *, sink: dict, **kwargs):
        self.sink = sink
        self.sink["kwargs"] = kwargs
        self.sink["chunks"] = []
        self.sink["closed"] = False

    def start(self) -> None:
        return None

    def write(self, data: bytes) -> None:
        self.sink["chunks"].append(bytes(data))

    def stop(self, ignore_errors: bool = False) -> None:
        return None

    def abort(self, ignore_errors: bool = False) -> None:
        return None

    def close(self, ignore_errors: bool = False) -> None:
        self.sink["closed"] = True


def _make_junction(link_path: Path, target_path: Path) -> None:
    res = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"mklink /J failed: {res.stdout} {res.stderr}"
    assert os.path.lexists(link_path) and (link_path.lstat().st_file_attributes & 1024)


def _remove_junction(link_path: Path) -> None:
    if os.path.lexists(link_path):
        os.rmdir(link_path)


def _make_desktop(
    app: QApplication,
    assets: Assets,
    name: str,
    now_ref: list[int],
    *,
    create: bool = True,
    smoke: bool = False,
    policy: str = "ergonomic",
) -> tuple[Host, Desktop]:
    host = Host(
        name,
        create=create,
        clock=lambda: now_ref[0],
        platform=Windows(assets, Understanding(), dict(DEFAULTS)),
        policy=policy,
    )
    desk = Desktop(Console(host), smoke)
    desk.poller.stop()
    _pump(app)
    return host, desk


def _assert_no_subdirs(folder: Path) -> None:
    subdirs = [p.name for p in folder.iterdir() if p.is_dir()]
    assert not subdirs, f"Subdirectories found inside {folder}: {subdirs}"


# =============================================================================
# GROUP 1: Sibling tts-cache-<profile> + reopen + transfer.inventory + strict_lab
# =============================================================================
def check_group1_sibling_tts_cache_and_restart(app: QApplication, assets: Assets) -> dict:
    assert tuple(int(p) for p in lab_release.VERSION.split(".")) >= (0, 9, 6), (
        f"Expected VERSION >= 0.9.6, got {lab_release.VERSION}"
    )
    assert lab_release.VERSION in APP_VERSION, f"Expected {lab_release.VERSION} in APP_VERSION, got {APP_VERSION}"
    assert tts_cache_dir(Path("D:/SkynetVS-Lab/foundation-desk-abc")) == Path(
        "D:/SkynetVS-Lab/tts-cache-foundation-desk-abc"
    )

    mp3_sample = make_mp3_buffer_24k_mono(frames=6, gain=200)
    now = [START_CLOCK]
    pname = "desk-d096-g1-" + token()[:8]
    host, desk = _make_desktop(app, assets, pname, now, create=True, smoke=False, policy="ergonomic")
    profile_path = host.profile.path
    expected_cache_dir = tts_cache_dir(profile_path)
    net_calls: list[str] = []
    sink: dict = {}

    class _CountingComm:
        def __init__(self, text, **kwargs):
            net_calls.append(text)

        async def stream(self):
            yield {"type": "audio", "data": mp3_sample}

    fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _FakeRawOutputStream(sink=sink, **kw))

    with (
        closing(host),
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_CountingComm), "sounddevice": fake_sd}),
    ):
        desk.modern_active = True
        desk.options["voice"] = "edge"
        desk.options["spoken_mode"] = "always"
        desk.options["spoken"] = True
        desk.options["speed"] = 100
        desk.options["gain"] = 85

        # 1A. Desktop.say() writes to sibling tts-cache-<profile>, never inside profile.path
        desk.say("Слушаю.", skill="UNKNOWN")
        _wait_until(app, lambda: desk.worker is None, timeout=6.0, label="say completion")
        assert expected_cache_dir.is_dir(), f"Expected sibling cache dir {expected_cache_dir}"
        assert not (profile_path / "tts_cache").exists(), "Legacy <profile>/tts_cache must NEVER be created!"
        _assert_no_subdirs(profile_path)
        assert len(list(expected_cache_dir.glob("*.mp3"))) == 1
        assert len(net_calls) == 1

        # 1B. Desktop.preview_voice() uses sibling tts-cache-<profile>
        preview_dirs: list[Path] = []
        orig_online = desk.speech.online

        def _spy_online(text, options, run):
            if "tts_cache_dir" in options:
                preview_dirs.append(Path(options["tts_cache_dir"]))
            return orig_online(text, options, run)

        voice_box = desk.widgets["voice"]
        edge_idx = voice_box.findData("edge")
        assert edge_idx >= 0
        voice_box.setCurrentIndex(edge_idx)
        desk.widgets["speed"].setValue(100)
        desk.widgets["gain"].setValue(85)
        with patch.object(desk.speech, "online", side_effect=_spy_online):
            desk.preview_voice()
            _wait_until(app, lambda: desk.worker is None, timeout=6.0, label="preview_voice completion")
        assert preview_dirs == [expected_cache_dir], f"preview_voice used wrong dir: {preview_dirs}"
        assert len(list(expected_cache_dir.glob("*.mp3"))) == 2
        _assert_no_subdirs(profile_path)

        # 1C. Desktop.sync_edge_prewarm() uses sibling tts-cache-<profile>
        prewarm_dirs: list[Path] = []
        orig_prewarm = desk.speech.start_edge_prewarm

        def _spy_prewarm(**kw):
            prewarm_dirs.append(Path(kw["cache_dir"]))
            return orig_prewarm(
                speed=kw["speed"],
                cache_dir=kw["cache_dir"],
                phrases=("Готово.",),
                pause=0.0,
                initial_delay=0.0,
            )

        with patch.object(desk.speech, "start_edge_prewarm", side_effect=_spy_prewarm):
            desk.sync_edge_prewarm()
        _wait_until(
            app,
            lambda: desk.speech._prewarm_thread is not None and not desk.speech._prewarm_thread.is_alive(),
            timeout=5.0,
            label="prewarm completion",
        )
        assert prewarm_dirs == [expected_cache_dir], f"sync_edge_prewarm used wrong dir: {prewarm_dirs}"
        assert len(list(expected_cache_dir.glob("*.mp3"))) == 3
        _assert_no_subdirs(profile_path)

        desk.exit()
        _pump(app)

    # 1D. Reopen Host(create=False, policy="ergonomic") + transfer.inventory + fresh Speech disk hit!
    with closing(Host(pname, create=False, platform=Windows(assets, Understanding(), {}), policy="ergonomic")) as reopened:
        assert reopened.profile.path == profile_path
        _assert_no_subdirs(reopened.profile.path)

    inv = transfer.inventory(profile_path)
    assert "control.db" in inv and "tts_cache" not in inv

    calls_before = len(net_calls)
    fresh = Speech(assets)
    with patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_CountingComm), "sounddevice": fake_sd}):
        opts = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            online_once=True,
            edge_direct=True,
            tts_cache_dir=expected_cache_dir,
        )
        assert fresh.play("Готово.", opts, AudioRun("speak")) is True
    assert len(net_calls) == calls_before, "Fresh Speech must hit sibling disk cache with 0 network calls!"

    # 1E. strict_lab / smoke creates ZERO tts-cache-* and ZERO tts_cache/
    pname_strict = "desk-d096-strict-" + token()[:8]
    host_s, desk_s = _make_desktop(app, assets, pname_strict, now, create=True, smoke=True, policy="strict_lab")
    strict_path = host_s.profile.path
    strict_sibling = tts_cache_dir(strict_path)
    with (
        closing(host_s),
        patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_CountingComm), "sounddevice": fake_sd}),
    ):
        desk_s.options["voice"] = "edge"
        desk_s.options["spoken_mode"] = "always"
        desk_s.options["spoken"] = True
        desk_s.options["network"] = True
        desk_s.sync_edge_prewarm()
        assert not strict_sibling.exists() and not (strict_path / "tts_cache").exists()
        desk_s.exit()
        _pump(app)

    return {
        "pass": True,
        "version": lab_release.VERSION,
        "cached_mp3_count": len(list(expected_cache_dir.glob("*.mp3"))),
        "profile_subdirs": 0,
        "reopen_and_inventory_pass": True,
        "fresh_speech_disk_hit_zero_net": True,
        "strict_lab_zero_cache_dirs": True,
    }


# =============================================================================
# GROUP 2: Legacy 0.9.4 profile migration (Profile.__init__, b_container, IO fallback)
# =============================================================================
def check_group2_legacy_094_migration(app: QApplication, assets: Assets, work_root: Path) -> dict:
    mp3_ready = make_mp3_buffer_24k_mono(frames=6, gain=190)
    mp3_extra = make_mp3_buffer_24k_mono(frames=5, gain=180)
    key_ready = _edge_cache_key(100, edge_text("Готово."))
    key_extra = hashlib.sha256(b"extra-legacy-mp3").hexdigest()
    key_empty = hashlib.sha256(b"empty-legacy-mp3").hexdigest()
    key_huge = hashlib.sha256(b"huge-legacy-mp3").hexdigest()

    # 2A. Direct Host(create=False) migration of foundation-desk-089-.../tts_cache
    pname = "desk-089-" + token()[:16]
    with closing(Host(pname, create=True, platform=Windows(assets, Understanding(), {}), policy="ergonomic")) as h_init:
        p_path = h_init.profile.path

    legacy_dir = p_path / "tts_cache"
    legacy_dir.mkdir()
    (legacy_dir / f"{key_ready}.mp3").write_bytes(mp3_ready)
    (legacy_dir / f"{key_extra}.mp3").write_bytes(mp3_extra)
    (legacy_dir / ".partial-1234.tmp").write_bytes(b"partial")
    (legacy_dir / f"{key_empty}.mp3").write_bytes(b"")
    (legacy_dir / f"{key_huge}.mp3").write_bytes(b"X" * (512 * 1024 + 16))

    with closing(Host(pname, create=False, platform=Windows(assets, Understanding(), {}), policy="ergonomic")) as h_reopen:
        assert h_reopen.profile.path == p_path
        _assert_no_subdirs(p_path)

    assert not legacy_dir.exists(), "Legacy <profile>/tts_cache must be removed on reopen!"
    sib = tts_cache_dir(p_path)
    assert sib.is_dir()
    relocated_names = sorted(p.name for p in sib.iterdir())
    assert relocated_names == sorted([f"{key_ready}.mp3", f"{key_extra}.mp3"]), f"Unexpected files: {relocated_names}"
    assert (sib / f"{key_ready}.mp3").read_bytes() == mp3_ready
    assert (sib / f"{key_extra}.mp3").read_bytes() == mp3_extra

    # Verify relocated mp3 serves from disk cache with 0 network calls!
    def _no_net(*_a, **_kw):
        raise AssertionError("Relocated disk cache hit must make 0 network calls!")

    sink: dict = {}
    fake_sd = SimpleNamespace(RawOutputStream=lambda **kw: _FakeRawOutputStream(sink=sink, **kw))
    with patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=_no_net), "sounddevice": fake_sd}):
        opts = dict(
            DEFAULTS,
            voice="edge",
            gain=85,
            speed=100,
            online_once=True,
            edge_direct=True,
            tts_cache_dir=sib,
        )
        assert Speech(assets).play("Готово.", opts, AudioRun("speak")) is True
    assert sink.get("chunks"), "Relocated mp3 produced no PCM output"
    inv = transfer.inventory(p_path)
    assert "control.db" in inv and "tts_cache" not in inv

    # 2B. configure_installed_b_container migrates ALL existing foundation-desk-* inside b_container
    saved_lab = skynet_profile.LAB
    saved_models = skynet_profile.INSTALLED_MODELS_ROOT
    saved_env = {k: os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR", "LOCALAPPDATA")}
    try:
        inst_la = work_root / ("inst-la-" + token()[:8])
        outer_profile = inst_la / "SkynetVS-Profiles" / "lab" / "Default"
        b_dir = outer_profile / "desktop-b"
        b_dir.mkdir(parents=True)
        set_lab_root(b_dir)

        prof_def = "desk-default"
        prof_imp = "desk-089-" + token()[:16]
        with closing(Host(prof_def, create=True, platform=Windows(assets, Understanding(), {}))) as h1:
            p_def = h1.profile.path
        with closing(Host(prof_imp, create=True, platform=Windows(assets, Understanding(), {}))) as h2:
            p_imp = h2.profile.path

        (b_dir / "active-profile.json").write_text(json.dumps({"profile": prof_imp}), encoding="utf-8")
        for pp in (p_def, p_imp):
            ld = pp / "tts_cache"
            ld.mkdir()
            (ld / f"{key_ready}.mp3").write_bytes(mp3_ready)
            (ld / ".leftover.tmp").write_bytes(b"tmp")

        os.environ["LOCALAPPDATA"] = str(inst_la)
        container, active = lab_runtime.configure_installed_b_container(outer_profile)
        assert container == b_dir and active == prof_imp
        for pp in (p_def, p_imp):
            assert not (pp / "tts_cache").exists(), f"configure_installed_b_container left tts_cache in {pp}"
            sib_p = tts_cache_dir(pp)
            assert (sib_p / f"{key_ready}.mp3").read_bytes() == mp3_ready
            assert not any(x.name.endswith(".tmp") for x in sib_p.iterdir())
        with closing(Host(prof_imp, create=False, platform=Windows(assets, Understanding(), {}), policy="ergonomic")):
            pass
    finally:
        set_lab_root(saved_lab, models_root=saved_models)
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # 2C. Blocked target (regular file at tts-cache-<profile>) still clears disposable legacy cache so startup succeeds
    pname_io = "desk-d096-io-" + token()[:8]
    with closing(Host(pname_io, create=True, platform=Windows(assets, Understanding(), {}))) as h_io:
        p_io = h_io.profile.path
    (p_io / "tts_cache").mkdir()
    (p_io / "tts_cache" / f"{key_ready}.mp3").write_bytes(mp3_ready)
    (p_io / "tts_cache" / ".x.tmp").write_bytes(b"tmp")
    blocker = tts_cache_dir(p_io)
    blocker.write_text("file-blocking-target-dir", encoding="utf-8")
    with closing(Host(pname_io, create=False, platform=Windows(assets, Understanding(), {}))):
        pass
    assert not (p_io / "tts_cache").exists() and blocker.is_file()

    return {
        "pass": True,
        "direct_reopen_migrated_files": len(relocated_names),
        "relocated_cache_zero_net_hit": True,
        "b_container_migrated_profiles": 2,
        "io_blocked_target_graceful_cleanup": True,
    }


# =============================================================================
# GROUP 3: Strict unexpected_link security invariants
# =============================================================================
def check_group3_unexpected_link_invariants(assets: Assets, work_root: Path) -> dict:
    victim = work_root / ("victim-" + token()[:8])
    victim.mkdir()
    victim_file = victim / "keep.txt"
    victim_file.write_bytes(b"precious-owner-file")
    mp3_bytes = make_mp3_buffer_24k_mono(frames=4, gain=180)
    valid_name = hashlib.sha256(b"safe-mp3").hexdigest() + ".mp3"

    def _expect_unexpected_link(fn, label: str) -> None:
        try:
            fn()
        except ValueError as exc:
            assert str(exc) == "unexpected_link", f"{label}: expected unexpected_link, got {exc!r}"
            return
        raise AssertionError(f"{label}: expected ValueError('unexpected_link'), but call succeeded!")

    # 3A. NTFS junction named 'tts_cache' inside profile.path -> rejected, victim untouched
    p3a_name = "desk-d096-junc-" + token()[:8]
    with closing(Host(p3a_name, create=True, platform=Windows(assets, Understanding(), {}))) as h:
        p3a = h.profile.path
    junc_a = p3a / "tts_cache"
    _make_junction(junc_a, victim)
    try:
        assert relocate_legacy_tts_cache(p3a) is False
        _expect_unexpected_link(
            lambda: Host(p3a_name, create=False, platform=Windows(assets, Understanding(), {})),
            "3A junction tts_cache",
        )
        assert os.path.lexists(junc_a) and victim_file.read_bytes() == b"precious-owner-file"
        assert not tts_cache_dir(p3a).exists()
    finally:
        _remove_junction(junc_a)

    # 3B. Foreign subdir 'other_dir' inside profile.path -> rejected, untouched
    p3b_name = "desk-d096-other-" + token()[:8]
    with closing(Host(p3b_name, create=True, platform=Windows(assets, Understanding(), {}))) as h:
        p3b = h.profile.path
    other_dir = p3b / "other_dir"
    other_dir.mkdir()
    (other_dir / "data.txt").write_text("keep", encoding="utf-8")
    _expect_unexpected_link(
        lambda: Host(p3b_name, create=False, platform=Windows(assets, Understanding(), {})),
        "3B foreign subdir other_dir",
    )
    assert (other_dir / "data.txt").read_text(encoding="utf-8") == "keep"

    # 3C. NTFS junction INSIDE real tts_cache -> rejected before mutating valid mp3 or victim
    p3c_name = "desk-d096-injunc-" + token()[:8]
    with closing(Host(p3c_name, create=True, platform=Windows(assets, Understanding(), {}))) as h:
        p3c = h.profile.path
    leg_c = p3c / "tts_cache"
    leg_c.mkdir()
    (leg_c / valid_name).write_bytes(mp3_bytes)
    junc_c = leg_c / "sub_link"
    _make_junction(junc_c, victim)
    try:
        _expect_unexpected_link(
            lambda: Host(p3c_name, create=False, platform=Windows(assets, Understanding(), {})),
            "3C junction inside tts_cache",
        )
        assert os.path.lexists(junc_c)
        assert victim_file.read_bytes() == b"precious-owner-file"
        assert (leg_c / valid_name).read_bytes() == mp3_bytes
        assert not tts_cache_dir(p3c).exists()
    finally:
        _remove_junction(junc_c)

    # 3D. Hardlink (st_nlink == 2) INSIDE real tts_cache -> rejected, hardlink target untouched
    p3d_name = "desk-d096-hlink-" + token()[:8]
    with closing(Host(p3d_name, create=True, platform=Windows(assets, Understanding(), {}))) as h:
        p3d = h.profile.path
    leg_d = p3d / "tts_cache"
    leg_d.mkdir()
    ext_mp3 = victim / "hard_target.mp3"
    ext_mp3.write_bytes(mp3_bytes)
    os.link(ext_mp3, leg_d / valid_name)
    _expect_unexpected_link(
        lambda: Host(p3d_name, create=False, platform=Windows(assets, Understanding(), {})),
        "3D hardlink inside tts_cache",
    )
    assert ext_mp3.read_bytes() == mp3_bytes and (leg_d / valid_name).exists()

    # 3E. Foreign non-cache filename inside real tts_cache -> rejected without mutating
    p3e_name = "desk-d096-foreign-" + token()[:8]
    with closing(Host(p3e_name, create=True, platform=Windows(assets, Understanding(), {}))) as h:
        p3e = h.profile.path
    leg_e = p3e / "tts_cache"
    leg_e.mkdir()
    (leg_e / valid_name).write_bytes(mp3_bytes)
    (leg_e / "notes.txt").write_text("not-a-cache-file", encoding="utf-8")
    _expect_unexpected_link(
        lambda: Host(p3e_name, create=False, platform=Windows(assets, Understanding(), {})),
        "3E foreign file inside tts_cache",
    )
    assert (leg_e / "notes.txt").read_text(encoding="utf-8") == "not-a-cache-file"
    assert (leg_e / valid_name).read_bytes() == mp3_bytes

    # 3F. NTFS junction at sibling target tts-cache-<profile> -> never written to; disposable legacy cleared
    p3f_name = "desk-d096-tgtjunc-" + token()[:8]
    with closing(Host(p3f_name, create=True, platform=Windows(assets, Understanding(), {}))) as h:
        p3f = h.profile.path
    leg_f = p3f / "tts_cache"
    leg_f.mkdir()
    (leg_f / valid_name).write_bytes(mp3_bytes)
    tgt_junc = tts_cache_dir(p3f)
    _make_junction(tgt_junc, victim)
    try:
        with closing(Host(p3f_name, create=False, platform=Windows(assets, Understanding(), {}))):
            pass
        assert not leg_f.exists(), "Legacy tts_cache should still be safely cleared when target is a junction"
        assert not (victim / valid_name).exists(), "Must NEVER write into a junction target!"
        assert victim_file.read_bytes() == b"precious-owner-file"
    finally:
        _remove_junction(tgt_junc)

    return {
        "pass": True,
        "junction_tts_cache_rejected": True,
        "foreign_subdir_rejected": True,
        "junction_inside_tts_cache_rejected": True,
        "hardlink_inside_tts_cache_rejected": True,
        "foreign_file_inside_tts_cache_rejected": True,
        "junction_target_never_followed": True,
    }


# =============================================================================
# GROUP 4: Real packaged SkynetVS.exe two-launch installed-worker recovery
# =============================================================================
def _slots_root_for(exe_path: Path, outer_profile: Path, isolated_la: Path, channel: str = "lab") -> Path:
    identity = "\n".join(
        (
            os.path.normcase(str(exe_path.resolve())),
            channel,
            os.path.normcase(str(outer_profile.resolve())),
        )
    )
    key = hashlib.sha256(identity.encode("utf8")).hexdigest()[:24]
    return isolated_la / "SkynetVS-Packages" / channel / key


def _run_installed_supervisor_once(
    exe_path: Path,
    outer_profile: Path,
    isolated_la: Path,
    tmp_dir: Path,
    *,
    timeout: float = 45.0,
) -> dict:
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(isolated_la)
    env["APPDATA"] = str(isolated_la / "Roaming")
    env["TEMP"] = str(tmp_dir)
    env["TMP"] = str(tmp_dir)
    env["TMPDIR"] = str(tmp_dir)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env.pop("PYINSTALLER_RESET_ENVIRONMENT", None)

    slots_root = _slots_root_for(exe_path, outer_profile, isolated_la, "lab")
    t0 = time.monotonic()
    proc = subprocess.Popen(
        [str(exe_path), "--update-lab", "--profile", str(outer_profile)],
        cwd=str(exe_path.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    ready_run: Path | None = None
    ready_ms = 0.0
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=5)
                raise AssertionError(
                    f"SkynetVS.exe exited prematurely with rc={proc.returncode}\n"
                    f"stdout={out.decode('utf-8', 'replace')}\nstderr={err.decode('utf-8', 'replace')}"
                )
            if slots_root.is_dir():
                for run_dir in sorted(slots_root.glob("run-*")):
                    if (run_dir / "ready").is_file():
                        ready_run = run_dir
                        ready_ms = (time.monotonic() - t0) * 1000.0
                        break
            if ready_run is not None:
                break
            time.sleep(0.1)

        assert ready_run is not None, f"Timed out ({timeout}s) waiting for installed worker ready marker!"
        # Give manager loop 250ms to log runtime_ready before requesting clean worker stop
        time.sleep(0.25)
        (ready_run / "stop").touch()
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, (
            f"Supervisor exited with rc={proc.returncode}\n"
            f"stdout={out.decode('utf-8', 'replace')}\nstderr={err.decode('utf-8', 'replace')}"
        )
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    return {"ready_ms": round(ready_ms, 1), "returncode": proc.returncode}


def check_group4_real_exe_two_launch_recovery(assets: Assets, exe_path: Path, work_root: Path) -> dict:
    assert exe_path.is_file() and exe_path.name.lower() == "skynetvs.exe", f"Invalid exe_path: {exe_path}"
    run_root = work_root / ("exe-recovery-" + token()[:8])
    isolated_la = run_root / "LocalAppData"
    tmp_dir = run_root / "tmp"
    (isolated_la / "Roaming").mkdir(parents=True)
    tmp_dir.mkdir(parents=True)

    install_dir = isolated_la / "SkynetVS Desktop Lab"
    shutil.copytree(exe_path.parent, install_dir)
    installed_exe = install_dir / "SkynetVS.exe"
    assert installed_exe.is_file()

    outer_profile = isolated_la / "SkynetVS-Profiles" / "lab" / "Default"
    b_dir = outer_profile / "desktop-b"
    b_dir.mkdir(parents=True)

    mp3_1 = make_mp3_buffer_24k_mono(frames=6, gain=195)
    mp3_2 = make_mp3_buffer_24k_mono(frames=5, gain=185)
    key_1 = _edge_cache_key(100, edge_text("Готово."))
    key_2 = _edge_cache_key(100, edge_text("Слушаю."))
    prof_name = "desk-089-" + token()[:16]

    saved_lab = skynet_profile.LAB
    saved_models = skynet_profile.INSTALLED_MODELS_ROOT
    try:
        set_lab_root(b_dir)
        with closing(Host(prof_name, create=True, platform=Windows(assets, Understanding(), {}))) as h:
            prof_path = h.profile.path
    finally:
        set_lab_root(saved_lab, models_root=saved_models)

    # Modern UI profile config with offline voice & no global hotkey/tray so offscreen EXE test has 0 side effects.
    (prof_path / "settings.json").write_text(
        json.dumps(
            {
                "ui_mode": "modern",
                "voice": "irina",
                "spoken_mode": "off",
                "user_prefs": {
                    "global_hotkey": False,
                    "tray": False,
                    "spoken_mode": "off",
                    "voice": "irina",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (b_dir / "active-profile.json").write_text(json.dumps({"profile": prof_name}), encoding="utf-8")

    # Seed legacy 0.9.4 <profile>/tts_cache directory that previously crashed Profile.__init__!
    legacy_dir = prof_path / "tts_cache"
    legacy_dir.mkdir()
    (legacy_dir / f"{key_1}.mp3").write_bytes(mp3_1)
    (legacy_dir / ".stale.tmp").write_bytes(b"stale")

    # Launch #1: real SkynetVS.exe supervisor -> real SkynetVS.exe --desktop-worker heals legacy tts_cache and reaches ready!
    launch1 = _run_installed_supervisor_once(installed_exe, outer_profile, isolated_la, tmp_dir)

    assert not legacy_dir.exists(), "Launch #1 failed to remove legacy <profile>/tts_cache!"
    _assert_no_subdirs(prof_path)
    sib_dir = tts_cache_dir(prof_path)
    assert (sib_dir / f"{key_1}.mp3").read_bytes() == mp3_1, "Launch #1 did not relocate legacy mp3!"
    assert not (sib_dir / ".stale.tmp").exists()

    # Verify transfer.inventory passes on the healed profile
    set_lab_root(b_dir)
    try:
        inv1 = transfer.inventory(prof_path)
    finally:
        set_lab_root(saved_lab, models_root=saved_models)
    assert "control.db" in inv1 and "tts_cache" not in inv1

    # Simulate additional TTS disk cache write to sibling tts-cache-* before Launch #2
    (sib_dir / f"{key_2}.mp3").write_bytes(mp3_2)

    # Launch #2: real SkynetVS.exe second consecutive startup on the same profile!
    launch2 = _run_installed_supervisor_once(installed_exe, outer_profile, isolated_la, tmp_dir)

    _assert_no_subdirs(prof_path)
    assert (sib_dir / f"{key_1}.mp3").read_bytes() == mp3_1
    assert (sib_dir / f"{key_2}.mp3").read_bytes() == mp3_2

    log_path = _slots_root_for(installed_exe, outer_profile, isolated_la, "lab") / "manager.jsonl"
    assert log_path.is_file(), f"manager.jsonl missing at {log_path}"
    events = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    event_names = [e.get("event") for e in events]
    ready_count = event_names.count("runtime_ready")
    exited = [e for e in events if e.get("event") == "worker_exited"]
    reverted = event_names.count("startup_reverted")
    rejected = event_names.count("slot_rejected")
    assert ready_count == 2, f"Expected 2 runtime_ready events, got {ready_count}: {event_names}"
    assert len(exited) == 2 and all(e.get("code") == 0 for e in exited), f"Unexpected worker_exited: {exited}"
    assert reverted == 0 and rejected == 0, f"Unexpected rollbacks/rejections: {event_names}"

    # Verify zero leftover SkynetVS.exe processes spawned from our isolated install_dir
    import psutil

    leftover = []
    norm_install = os.path.normcase(str(install_dir.resolve()))
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            exe = p.info.get("exe") or ""
            if exe and os.path.normcase(exe).startswith(norm_install):
                leftover.append(p.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    assert not leftover, f"Leftover isolated SkynetVS.exe processes: {leftover}"

    return {
        "pass": True,
        "launch1_ready_ms": launch1["ready_ms"],
        "launch2_ready_ms": launch2["ready_ms"],
        "runtime_ready_count": ready_count,
        "worker_exited_codes": [e.get("code") for e in exited],
        "startup_reverted_count": reverted,
        "slot_rejected_count": rejected,
        "legacy_tts_cache_removed": True,
        "sibling_mp3_count": len(list(sib_dir.glob("*.mp3"))),
        "leftover_processes": 0,
    }


def run_suite(stand: Path, *, exe_path: Path | None = None) -> dict:
    app = QApplication.instance() or QApplication([])
    assets = Assets(stand / "assets")
    tmp_root = Path(tempfile.mkdtemp(prefix="d096-checks-", dir=str(stand)))
    lab_dir = tmp_root / "lab"
    lab_dir.mkdir()

    saved_lab = skynet_profile.LAB
    saved_models = skynet_profile.INSTALLED_MODELS_ROOT
    results: dict[str, dict] = {}
    try:
        set_lab_root(lab_dir)
        results["group1_sibling_tts_cache_and_restart"] = check_group1_sibling_tts_cache_and_restart(app, assets)
        results["group2_legacy_094_migration"] = check_group2_legacy_094_migration(app, assets, tmp_root)
        results["group3_unexpected_link_invariants"] = check_group3_unexpected_link_invariants(assets, tmp_root)
        if exe_path is not None:
            results["group4_real_exe_two_launch_recovery"] = check_group4_real_exe_two_launch_recovery(
                assets, exe_path, tmp_root
            )
    finally:
        set_lab_root(saved_lab, models_root=saved_models)
        shutil.rmtree(tmp_root, ignore_errors=True)

    return {
        "pass": all(bool(v.get("pass")) for v in results.values()),
        "version": lab_release.VERSION,
        "stand": str(stand),
        "exe_tested": str(exe_path) if exe_path else None,
        "groups": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Desktop 0.9.6 P0 hotfix verification suite")
    ap.add_argument("--stand", type=Path, default=None, help="Stand path on D:/SkynetVS-Lab")
    ap.add_argument("--exe", type=Path, default=None, help="Optional built SkynetVS.exe for Group 4 real-EXE test")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = ap.parse_args()

    if args.stand is not None:
        stand = args.stand.resolve()
    elif args.exe is not None and args.exe.resolve().parent.parent.is_dir() and (args.exe.resolve().parent.parent / "assets").is_dir():
        stand = args.exe.resolve().parent.parent
    else:
        stand = Path("D:/SkynetVS-Lab/B16-afe96736").resolve()
    deps = stand / "deps"
    if deps.is_dir() and str(deps) not in sys.path:
        sys.path.insert(0, str(deps))

    report = run_suite(stand, exe_path=args.exe.resolve() if args.exe else None)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
