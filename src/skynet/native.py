"""One Windows effect per approved request. Durable intent precedes all external writes."""
import ctypes
from ctypes import wintypes
from dataclasses import asdict,dataclass
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import time
import threading
from urllib.parse import quote_plus

from . import assets as _skynet_assets
from . import profile as _skynet_profile
from . import services as _skynet_services
from . import win32 as win
from . import recording,applications,recycle
from .kernel.action_broker import ExecutorRegistration,compose_action_boundary
from .kernel.action_contract import (
    ActionEffectClass as Effect, ActionRiskClass as Risk, ActionRequest, ActionSpec,
    ActionVerification, ExecutorOutcome, ExecutorStatus, ParameterRule, VerificationStatus,
    parameters_from_dict)
from .kernel.coordinator import digest
from .targets import ITEM,url
from .profile import check,transaction
from .services import Finalization,Recorder as _BaseRecorder,weather
from .music import ACTIONS,MEDIA_TARGETS,MediaAction,is_yandex_music_source
from .background import BackgroundAction,Lookup,_make_media_action

AUDIO = {"VOLUME_UP","VOLUME_DOWN","SET_VOLUME","MUTE","UNMUTE"}
OUTPUT = {"AUDIO_OUTPUT_TOGGLE","AUDIO_OUTPUT_HEADPHONES","AUDIO_OUTPUT_SPEAKERS"}
MUSIC = frozenset(ACTIONS)
_ERGONOMIC_NONBLOCKING_UNKNOWN = frozenset(
    MUSIC | {"OPEN_APP","OPEN_TASK_MANAGER","OPEN_FOLDER","OPEN_URL",
             "SEARCH_WEB","SEARCH_YOUTUBE","WEATHER","SHOW_IP","SCREENSHOT"}
)
WRITING = {"PRESS_ENTER","PRESS_TAB","PRESS_BACKSPACE","APPEND_DRAFT"}
LINKS = {"OPEN_SETTINGS","OPEN_FOLDER","OPEN_URL","SEARCH_WEB","SEARCH_YOUTUBE"}
RECORD = {"START_SCREEN_RECORDING","START_AUDIO_RECORDING","STOP_RECORDING","EXPORT_RECORDING"}
UI = {"START_LEARNING","OPEN_DEVELOPER_TASK","EXIT_SKYNETVS","RESTART_SKYNETVS","STOP_LISTEN","STOP_TALKING"}
DICTATION = {"DICTATION_MODE_ON","DICTATION_MODE_OFF"}
SKILLS = frozenset(DICTATION|AUDIO|OUTPUT|MUSIC|WRITING|LINKS|RECORD|UI|{
    "OPEN_APP","CLOSE_APP","CLOSE_ACTIVE_WINDOW","SCREENSHOT","WEATHER","LOCK_SCREEN",
    "EMPTY_RECYCLE_BIN","OPEN_TASK_MANAGER","SHOW_IP"})
READS = frozenset({"SYSTEM_STATUS","ACTIVE_WINDOW_INFO","RECORDING_MENTION"})

_SHELL_EXCLUDED_CLASSES = frozenset({
    "Progman",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "WorkerW",
})
_POPUP_EXCLUDED_CLASSES = frozenset({
    "progman",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "workerw",
    "ime",
    "msctfime ui",
    "tooltips_class32",
    "sysshadow",
})
_ORIG_WIN_WINDOWS = win.windows
_GW_OWNER = 4
_USER32_OWN = ctypes.WinDLL("user32",use_last_error=True)
_GET_WINDOW_FN = _USER32_OWN.GetWindow
_GET_WINDOW_FN.argtypes = [win.PTR,wintypes.UINT]
_GET_WINDOW_FN.restype = win.PTR

_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_VK_BACK = 0x08
_VK_TAB = 0x09
_VK_RETURN = 0x0D
_VK_SHIFT = 0x10
_SOFT_NEWLINE_APP_IMAGES = frozenset({
    "antigravity.exe",
    "code.exe",
    "cursor.exe",
    "windsurf.exe",
    "telegram.exe",
    "ayugram.exe",
    "discord.exe",
    "slack.exe",
    "teams.exe",
    "ms-teams.exe",
    "whatsapp.exe",
    "whatsapp.root.exe",
    "viber.exe",
    "signal.exe",
    "mattermost.exe",
    "element.exe",
    "chrome.exe",
    "msedge.exe",
    "browser.exe",
    "yandex.exe",
    "firefox.exe",
    "opera.exe",
    "brave.exe",
    "vivaldi.exe",
    "arc.exe",
})
_ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


_send_user32 = None


def _get_send_user32():
    global _send_user32
    if _send_user32 is None:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
        u32.SendInput.restype = wintypes.UINT
        u32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        u32.SetForegroundWindow.restype = wintypes.BOOL
        u32.GetForegroundWindow.argtypes = ()
        u32.GetForegroundWindow.restype = wintypes.HWND
        _send_user32 = u32
    return _send_user32


def _ergonomic_recordings_dir() -> Path:
    try:
        base = win.folder("documents")
    except Exception:
        base = Path.home() / "Documents"
    return Path(base) / "SkynetVS Записи"


RECORDER_V2_PATH = "recorder_v2.exe"
RECORDER_V2_SHA256 = "85a7b673937314a8d79f80505b0879f1e079ba3c2e66645f84168da6fa25bed9"
RECORDER_V2_META = {"path": RECORDER_V2_PATH, "sha256": RECORDER_V2_SHA256}

RECORDING_PREFS_FILENAME = "recording_prefs.json"
RECORDING_PREFS_SCHEMA = 1
RECORDING_VIDEO_PRESETS: tuple[tuple[str, str, int, int], ...] = (
    ("native_60", "Родное разрешение · 60 FPS", 0, 60),
    ("native_30", "Родное разрешение · 30 FPS", 0, 30),
    ("1440p_60", "1440p · 60 FPS", 1440, 60),
    ("1440p_30", "1440p · 30 FPS", 1440, 30),
    ("1080p_60", "1080p · 60 FPS", 1080, 60),
    ("1080p_30", "1080p · 30 FPS", 1080, 30),
    ("720p_30", "720p · 30 FPS", 720, 30),
    ("720p_15", "720p · 15 FPS", 720, 15),
)
RECORDING_VIDEO_PRESET_MAP: dict[str, tuple[str, int, int]] = {
    pid: (lbl, max_h, fps) for pid, lbl, max_h, fps in RECORDING_VIDEO_PRESETS
}
VALID_RECORDING_AUDIO_BITRATES: tuple[int, ...] = (96000, 128000, 192000, 256000, 320000)
_SMOKE_RECORDING_PREFS: dict[str, dict[str, object]] = {}


@dataclass(frozen=True)
class DisplayMonitor:
    id: str
    label: str
    is_primary: bool
    x: int
    y: int
    w: int
    h: int
    device: str = ""

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.w, self.h)

    def __getitem__(self, key: str):
        if key == "rect":
            return self.rect
        return getattr(self, key)


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HMONITOR,
    wintypes.HDC,
    ctypes.POINTER(wintypes.RECT),
    wintypes.LPARAM,
)


def enumerate_display_monitors() -> list[DisplayMonitor]:
    """Enumerate connected Windows displays in physical pixel coordinates via pure ctypes."""
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    set_thread_dpi = getattr(u32, "SetThreadDpiAwarenessContext", None)
    prev_dpi_ctx = None
    if set_thread_dpi is not None:
        try:
            set_thread_dpi.argtypes = [ctypes.c_void_p]
            set_thread_dpi.restype = ctypes.c_void_p
            # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == (DPI_AWARENESS_CONTEXT)-4
            pmv2 = ctypes.c_void_p((1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 4)
            prev_dpi_ctx = set_thread_dpi(pmv2)
        except Exception:
            prev_dpi_ctx = None

    raw_items: list[tuple[bool, int, int, int, int, str]] = []
    try:
        u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
        u32.GetMonitorInfoW.restype = wintypes.BOOL
        u32.EnumDisplayMonitors.argtypes = [
            wintypes.HDC,
            ctypes.POINTER(wintypes.RECT),
            _MONITORENUMPROC,
            wintypes.LPARAM,
        ]
        u32.EnumDisplayMonitors.restype = wintypes.BOOL

        @_MONITORENUMPROC
        def _visit(hmon, _hdc, _lprect, _lparam):
            info = _MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if u32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                x = int(info.rcMonitor.left)
                y = int(info.rcMonitor.top)
                w = int(info.rcMonitor.right) - x
                h = int(info.rcMonitor.bottom) - y
                if w > 0 and h > 0:
                    is_prim = bool(int(info.dwFlags) & 1)
                    dev = str(info.szDevice or "").strip()
                    raw_items.append((is_prim, x, y, w, h, dev))
            return True

        u32.EnumDisplayMonitors(None, None, _visit, 0)
        if not raw_items:
            pw = max(640, int(u32.GetSystemMetrics(0) or 1920))
            ph = max(480, int(u32.GetSystemMetrics(1) or 1080))
            raw_items.append((True, 0, 0, pw, ph, r"\\.\DISPLAY1"))
    except Exception:
        if not raw_items:
            raw_items.append((True, 0, 0, 1920, 1080, r"\\.\DISPLAY1"))
    finally:
        if set_thread_dpi is not None and prev_dpi_ctx:
            try:
                set_thread_dpi(ctypes.c_void_p(prev_dpi_ctx))
            except Exception:
                pass

    raw_items.sort(key=lambda it: (0 if it[0] else 1, it[1], it[2], it[5]))
    if not any(it[0] for it in raw_items):
        first = raw_items[0]
        raw_items[0] = (True, first[1], first[2], first[3], first[4], first[5])

    out: list[DisplayMonitor] = []
    used_ids: set[str] = set()
    sec_num = 1
    for is_prim, x, y, w, h, dev in raw_items:
        if is_prim and "primary" not in used_ids:
            mon_id = "primary"
            label = f"Основной экран · {w}×{h}"
        else:
            sec_num += 1
            slug = re.sub(r"[^a-z0-9_.-]+", "", dev.lstrip("\\.").lower()) or f"monitor_{sec_num}"
            mon_id = slug if slug not in used_ids else f"{slug}_{sec_num}"
            label = f"Экран {sec_num} · {w}×{h}"
        used_ids.add(mon_id)
        out.append(
            DisplayMonitor(
                id=mon_id,
                label=label,
                is_primary=bool(is_prim and mon_id == "primary"),
                x=x,
                y=y,
                w=w,
                h=h,
                device=dev,
            )
        )
    return out


def resolve_display_monitor(
    monitor_id: str | None,
    monitors: list[DisplayMonitor] | tuple[DisplayMonitor, ...] | None = None,
) -> DisplayMonitor:
    """Resolve a saved monitor_id against connected displays; fall back safely to primary."""
    mons = list(monitors) if monitors else enumerate_display_monitors()
    want = str(monitor_id or "primary").strip()
    for m in mons:
        if m.id == want or (want and m.device and m.device.casefold() == want.casefold()):
            return m
    for m in mons:
        if m.is_primary:
            return m
    return mons[0]


def compute_recorder_v2_dimensions(src_w: int, src_h: int, max_height: int) -> tuple[int, int]:
    """Compute aspect-preserving even H.264 output dimensions <= 4096x4096 matching recorder_v2.cpp."""
    sw = max(2, int(src_w))
    sh = max(2, int(src_h))
    mh = int(max_height)
    if mh <= 0:
        scale = min(1.0, 4096.0 / float(sw), 4096.0 / float(sh))
    else:
        scale = min(1.0, float(mh) / float(sh), 4096.0 / float(sw), 4096.0 / float(sh))
    w = max(2, min(4096, (int(math.floor(float(sw) * scale + 0.5)) // 2) * 2))
    h = max(2, min(4096, (int(math.floor(float(sh) * scale + 0.5)) // 2) * 2))
    return (w, h)


def classic_quality_for_preset(video_preset: str) -> int:
    return 0 if str(video_preset or "").startswith("720p_") else 1


def classic_bitrate_for_audio_bps(audio_bitrate: int) -> int:
    bps = int(audio_bitrate)
    if bps >= 192000:
        return 192000
    return bps if bps in (96000, 128000, 192000) else 128000


def recording_prefs_path(profile_path: Path) -> Path:
    return _skynet_profile.runtime_dir(Path(profile_path)) / RECORDING_PREFS_FILENAME


def _check_safe_recording_prefs_file(profile_path: Path, target_path: Path) -> None:
    prof = Path(profile_path).resolve(strict=False)
    rt = _skynet_profile.runtime_dir(prof)
    tgt = Path(target_path)
    if tgt.parent != rt:
        raise ValueError("unsafe_recording_prefs_path")
    for part_name in tgt.parts:
        if part_name.lower().startswith("foundation-"):
            raise ValueError("unsafe_recording_prefs_path")
    for part in (*reversed(rt.parents), rt, tgt):
        if os.path.lexists(part):
            st = os.lstat(part)
            if part.is_symlink() or (getattr(st, "st_file_attributes", 0) & 1024):
                raise ValueError("reparse_recording_prefs_path")


def _default_recording_prefs(fallback_quality: int = 0, fallback_bitrate: int = 128000) -> dict[str, object]:
    preset = "1080p_30" if int(fallback_quality or 0) == 1 else "720p_15"
    bps = int(fallback_bitrate or 128000)
    if bps not in VALID_RECORDING_AUDIO_BITRATES:
        bps = 128000
    return {
        "schema": RECORDING_PREFS_SCHEMA,
        "monitor_id": "primary",
        "video_preset": preset,
        "audio_bitrate": bps,
    }


def _normalize_recording_prefs_doc(
    doc: object,
    *,
    fallback_quality: int = 0,
    fallback_bitrate: int = 128000,
) -> dict[str, object]:
    defaults = _default_recording_prefs(fallback_quality, fallback_bitrate)
    if not isinstance(doc, dict):
        return defaults
    raw_mon = str(doc.get("monitor_id") or "primary").strip()
    mon_id = (
        raw_mon
        if (raw_mon and len(raw_mon) <= 64 and raw_mon.isprintable() and "/" not in raw_mon)
        else "primary"
    )
    raw_preset = str(doc.get("video_preset") or "").strip()
    preset = raw_preset if raw_preset in RECORDING_VIDEO_PRESET_MAP else str(defaults["video_preset"])
    raw_bps = doc.get("audio_bitrate")
    bps = (
        raw_bps
        if (type(raw_bps) is int and raw_bps in VALID_RECORDING_AUDIO_BITRATES)
        else int(defaults["audio_bitrate"])
    )
    return {
        "schema": RECORDING_PREFS_SCHEMA,
        "monitor_id": mon_id,
        "video_preset": preset,
        "audio_bitrate": bps,
    }


def load_recording_prefs(
    profile_path: Path | None,
    *,
    fallback_quality: int = 0,
    fallback_bitrate: int = 128000,
    smoke: bool = False,
) -> dict[str, object]:
    defaults = _default_recording_prefs(fallback_quality, fallback_bitrate)
    if profile_path is None:
        return defaults
    prof = Path(profile_path)
    if smoke:
        mem = _SMOKE_RECORDING_PREFS.get(str(prof.resolve(strict=False)))
        if mem is not None:
            return _normalize_recording_prefs_doc(
                mem,
                fallback_quality=fallback_quality,
                fallback_bitrate=fallback_bitrate,
            )
    try:
        path = recording_prefs_path(prof)
        if not os.path.lexists(path) or not path.is_file():
            return defaults
        _check_safe_recording_prefs_file(prof, path)
        if path.stat().st_size > 16 * 1024:
            return defaults
        doc = json.loads(path.read_text(encoding="utf-8"))
        return _normalize_recording_prefs_doc(
            doc,
            fallback_quality=fallback_quality,
            fallback_bitrate=fallback_bitrate,
        )
    except Exception:
        return defaults


def has_saved_recording_prefs(profile_path: Path | None, *, smoke: bool = False) -> bool:
    if profile_path is None:
        return False
    prof = Path(profile_path)
    if smoke and str(prof.resolve(strict=False)) in _SMOKE_RECORDING_PREFS:
        return True
    try:
        path = recording_prefs_path(prof)
        if not os.path.lexists(path) or not path.is_file():
            return False
        _check_safe_recording_prefs_file(prof, path)
        return True
    except Exception:
        return False


def effective_recording_prefs(
    profile_path: Path | None,
    options: dict[str, object] | None,
    *,
    smoke: bool = False,
) -> dict[str, object]:
    opts = options or {}
    q_opt = int(opts.get("quality", 0) or 0)
    b_opt = int(opts.get("bitrate", 128000) or 128000)
    prefs = load_recording_prefs(
        profile_path,
        fallback_quality=q_opt,
        fallback_bitrate=b_opt,
        smoke=smoke,
    )
    if not has_saved_recording_prefs(profile_path, smoke=smoke):
        return prefs
    out = dict(prefs)
    if classic_quality_for_preset(str(out["video_preset"])) != q_opt:
        out["video_preset"] = "1080p_30" if q_opt == 1 else "720p_15"
    if classic_bitrate_for_audio_bps(int(out["audio_bitrate"])) != b_opt:
        out["audio_bitrate"] = b_opt if b_opt in VALID_RECORDING_AUDIO_BITRATES else 128000
    return out


def save_recording_prefs(
    profile_path: Path | None,
    *,
    monitor_id: str = "primary",
    video_preset: str = "720p_15",
    audio_bitrate: int = 128000,
    smoke: bool = False,
) -> dict[str, object]:
    check(video_preset in RECORDING_VIDEO_PRESET_MAP, "format")
    check(type(audio_bitrate) is int and audio_bitrate in VALID_RECORDING_AUDIO_BITRATES, "format")
    payload = _normalize_recording_prefs_doc(
        {
            "schema": RECORDING_PREFS_SCHEMA,
            "monitor_id": monitor_id,
            "video_preset": video_preset,
            "audio_bitrate": audio_bitrate,
        },
        fallback_quality=classic_quality_for_preset(video_preset),
        fallback_bitrate=classic_bitrate_for_audio_bps(audio_bitrate),
    )
    if profile_path is None:
        return payload
    prof = Path(profile_path)
    if smoke:
        _SMOKE_RECORDING_PREFS[str(prof.resolve(strict=False))] = dict(payload)
        return payload
    path = recording_prefs_path(prof)
    _check_safe_recording_prefs_file(prof, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_safe_recording_prefs_file(prof, path)
    raw = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    tmp = path.parent / f".{RECORDING_PREFS_FILENAME}.{secrets.token_hex(4)}.tmp"
    try:
        with tmp.open("wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            try:
                tmp.unlink()
            except OSError:
                pass
    return payload


class RecorderV2(_BaseRecorder):
    """Deterministic multi-monitor, 21:9/16:9/16:10, 60 FPS & 320 kbps AAC recorder with legacy fallback."""

    def __init__(self, assets):
        super().__init__(assets)
        self.v2_spec: dict[str, object] | None = None
        self.last_command: list[object] | None = None

    def configure_v2(
        self,
        *,
        monitor_id: str = "primary",
        monitor_label: str = "",
        src_rect: tuple[int, int, int, int] = (0, 0, 0, 0),
        video_preset: str = "720p_15",
        max_height: int | None = None,
        fps: int | None = None,
        audio_bitrate: int = 128000,
    ) -> None:
        preset = str(video_preset or "720p_15")
        check(preset in RECORDING_VIDEO_PRESET_MAP, "format")
        _, p_max_h, p_fps = RECORDING_VIDEO_PRESET_MAP[preset]
        mh = p_max_h if max_height is None else int(max_height)
        fr = p_fps if fps is None else int(fps)
        bps = int(audio_bitrate)
        check(
            mh in (0, 720, 1080, 1440)
            and fr in (15, 30, 60)
            and bps in VALID_RECORDING_AUDIO_BITRATES,
            "format",
        )
        sx, sy, sw, sh = (
            int(src_rect[0]),
            int(src_rect[1]),
            int(src_rect[2]),
            int(src_rect[3]),
        )
        self.v2_spec = {
            "monitor_id": str(monitor_id or "primary"),
            "monitor_label": str(monitor_label or ""),
            "src_rect": (sx, sy, sw, sh),
            "video_preset": preset,
            "max_height": mh,
            "fps": fr,
            "audio_bitrate": bps,
        }

    @staticmethod
    def build_v2_command(
        helper,
        path: Path,
        screen: bool,
        mic: bool,
        loop: bool,
        *,
        src_rect: tuple[int, int, int, int],
        max_height: int,
        fps: int,
        audio_bitrate: int,
    ) -> list[object]:
        sx, sy, sw, sh = (
            int(src_rect[0]),
            int(src_rect[1]),
            int(src_rect[2]),
            int(src_rect[3]),
        )
        return [
            helper,
            path,
            str(int(bool(screen))),
            str(int(bool(mic))),
            str(int(bool(loop))),
            str(sx),
            str(sy),
            str(sw),
            str(sh),
            str(int(max_height)),
            str(int(fps)),
            str(int(audio_bitrate)),
        ]

    def spawn_v2(
        self,
        helper,
        path: Path,
        screen: bool,
        mic: bool,
        loop: bool,
        *,
        src_rect: tuple[int, int, int, int],
        max_height: int,
        fps: int,
        audio_bitrate: int,
    ):
        cmd = self.build_v2_command(
            helper,
            path,
            screen,
            mic,
            loop,
            src_rect=src_rect,
            max_height=max_height,
            fps=fps,
            audio_bitrate=audio_bitrate,
        )
        self.last_command = list(cmd)
        return _skynet_services.subprocess.Popen(
            cmd,
            stdin=_skynet_services.subprocess.PIPE,
            stdout=_skynet_services.subprocess.PIPE,
            stderr=_skynet_services.subprocess.DEVNULL,
            creationflags=_skynet_services.subprocess.CREATE_NO_WINDOW,
        )

    def _effective_spec(self, quality: int, rate: int) -> dict[str, object]:
        if self.v2_spec is not None:
            return dict(self.v2_spec)
        check(quality in (0, 1) and int(rate) in VALID_RECORDING_AUDIO_BITRATES, "format")
        preset = "1080p_30" if int(quality) == 1 else "720p_15"
        _, mh, fr = RECORDING_VIDEO_PRESET_MAP[preset]
        mon = resolve_display_monitor("primary")
        return {
            "monitor_id": mon.id,
            "monitor_label": mon.label,
            "src_rect": mon.rect,
            "video_preset": preset,
            "max_height": mh,
            "fps": fr,
            "audio_bitrate": int(rate),
        }

    def start(self, path, screen, mic, loop, quality, rate, claim, cancelled):
        spec = self._effective_spec(quality, rate)
        assets_root = getattr(self.assets, "root", None)
        v2_file = (Path(assets_root) / RECORDER_V2_PATH) if assets_root is not None else None
        has_v2 = bool(v2_file is not None and os.path.lexists(v2_file))
        if not has_v2:
            preset = str(spec["video_preset"])
            audio_bps = int(spec["audio_bitrate"])
            if preset in ("720p_15", "1080p_30") and audio_bps in (96000, 128000, 192000):
                legacy_q = 1 if preset == "1080p_30" else 0
                return super().start(path, screen, mic, loop, legacy_q, audio_bps, claim, cancelled)
            raise ValueError("recorder_v2_unavailable")

        check(self.proc is None and (screen or mic or loop) and not path.exists(), "recording")
        mh = int(spec["max_height"])
        fr = int(spec["fps"])
        audio_bps = int(spec["audio_bitrate"])
        check(
            mh in (0, 720, 1080, 1440)
            and fr in (15, 30, 60)
            and audio_bps in VALID_RECORDING_AUDIO_BITRATES,
            "format",
        )
        check(shutil.disk_usage(path.parent).free >= 128 * 1024**2, "recording_space")
        helper = _skynet_assets.verified(Path(assets_root), RECORDER_V2_META)
        self.path = path
        self.sources = (screen, mic, loop)
        self.expected = (bool(screen), bool(mic or loop))
        if not claim():
            return False
        self.proc = p = self.spawn_v2(
            helper,
            path,
            screen,
            mic,
            loop,
            src_rect=tuple(spec["src_rect"]),
            max_height=mh,
            fps=fr,
            audio_bitrate=audio_bps,
        )
        response: queue.Queue[bytes] = queue.Queue(maxsize=1)

        def read() -> None:
            try:
                line = p.stdout.readline(80)
            except (OSError, ValueError):
                line = b""
            response.put(line)

        threading.Thread(target=read, daemon=True).start()
        until = time.perf_counter() + 7
        while not cancelled.is_set() and p.poll() is None and time.perf_counter() < until:
            try:
                line = response.get(timeout=0.025)
            except queue.Empty:
                continue
            check(
                line.strip() == b"READY" and time.perf_counter() < until and not cancelled.is_set(),
                "not_ready",
            )
            self.key = _skynet_services.recording_key(path)
            self.started = time.monotonic()
            return True
        raise ValueError("not_ready")


Recorder = RecorderV2


def _check_safe_export_dir(folder: Path) -> None:
    check(folder.is_absolute() and ".." not in folder.parts, "local_folder")
    for parent in (*reversed(folder.parents), folder):
        if os.path.lexists(parent):
            st = parent.lstat()
            check(not parent.is_symlink() and not (getattr(st, "st_file_attributes", 0) & 1024), "local_folder")


def _window_rect_area(hwnd: int) -> int | None:
    rect = wintypes.RECT()
    try:
        if not win.u.GetWindowRect(win.PTR(hwnd),ctypes.byref(rect)):
            return None
    except Exception:
        return None
    w_px = int(rect.right)-int(rect.left)
    h_px = int(rect.bottom)-int(rect.top)
    if w_px<=4 or h_px<=4:
        return 0
    return w_px*h_px


def _owner_hwnd(hwnd: int) -> int:
    try:
        gw = getattr(win.u,"GetWindow",None)
        if getattr(gw,"__module__","")=="unittest.mock" or not isinstance(gw,ctypes._CFuncPtr):
            raw = gw(win.PTR(hwnd),_GW_OWNER)
        else:
            raw = _GET_WINDOW_FN(win.PTR(hwnd),_GW_OWNER)
    except Exception:
        return 0
    if isinstance(raw,ctypes.c_void_p):
        return int(raw.value or 0)
    return int(raw or 0)


def _is_target_modal_disabled(target_hwnd: int) -> bool:
    try:
        fn = getattr(win.u,"IsWindowEnabled",None)
        if getattr(fn,"__module__","")=="unittest.mock" or not isinstance(fn,ctypes._CFuncPtr):
            return not bool(fn(win.PTR(target_hwnd)))
        if not bool(win.u.IsWindow(win.PTR(target_hwnd))):
            return False
        return not bool(fn(win.PTR(target_hwnd)))
    except Exception:
        return False


def _is_dialog_window_class(cls: str) -> bool:
    return cls in ("#32770","SunAwtDialog") or "dialog" in str(cls or "").casefold()


def _matches_confirm_popup_rules(
    *,
    h: int,
    owner: int,
    pid_val: int,
    cls: str,
    cand_area: int | None,
    target_hwnd: int,
    target_pid: int,
    target_area: int | None,
    target_disabled: bool,
    pre_set: set[int],
) -> bool:
    is_new = h not in pre_set
    is_dlg = _is_dialog_window_class(cls)
    if owner and owner==target_hwnd and (is_new or target_disabled or is_dlg):
        return True
    if pid_val==target_pid and is_dlg and is_new:
        return True
    if pid_val==target_pid and is_new and (
        target_disabled
        or (cand_area is not None and target_area is not None and 0<cand_area<int(target_area*0.65))
    ):
        return True
    return False


def _snapshot_pre_close_hwnds(target) -> set[int]:
    if not target or len(target)<2:
        return set()
    target_hwnd = int(target[0])
    target_pid = int(target[1])
    snap: set[int] = set()
    if win.windows is not _ORIG_WIN_WINDOWS:
        try:
            items = list(win.windows())
        except Exception:
            items = []
        for item in items:
            if not item or len(item)<2:
                continue
            h = int(item[0])
            if h==target_hwnd:
                continue
            try:
                if not win.u.IsWindowVisible(win.PTR(h)):
                    continue
            except Exception:
                continue
            if int(item[1])==target_pid or _owner_hwnd(h)==target_hwnd:
                snap.add(h)
        return snap

    @win.callback
    def _visit_pre(hwnd,_):
        try:
            h = int(hwnd)
            if h==target_hwnd or not win.u.IsWindowVisible(win.PTR(h)):
                return True
            if _is_dwm_cloaked(h):
                return True
            pid_dw = wintypes.DWORD()
            win.u.GetWindowThreadProcessId(win.PTR(h),ctypes.byref(pid_dw))
            if int(pid_dw.value)==target_pid or _owner_hwnd(h)==target_hwnd:
                snap.add(h)
        except Exception:
            pass
        return True

    try:
        win.u.EnumWindows(_visit_pre,0)
    except Exception:
        pass
    return snap


def _has_app_confirm_popup(target,*,pre_close_hwnds: set[int] | frozenset[int] | None=None) -> bool:
    if not target or len(target)<2:
        return False
    target_hwnd = int(target[0])
    target_pid = int(target[1])
    target_area = _window_rect_area(target_hwnd)
    target_disabled = _is_target_modal_disabled(target_hwnd)
    pre_set = set(pre_close_hwnds) if pre_close_hwnds else set()

    if win.windows is not _ORIG_WIN_WINDOWS:
        try:
            items = list(win.windows())
        except Exception:
            items = []
        for item in items:
            if not item or len(item)<4:
                continue
            h = int(item[0])
            if h==target_hwnd:
                continue
            cls = str(item[3] or "")
            if cls.casefold() in _POPUP_EXCLUDED_CLASSES:
                continue
            try:
                if not win.u.IsWindowVisible(win.PTR(h)):
                    continue
            except Exception:
                continue
            c_area = _window_rect_area(h)
            if c_area==0:
                continue
            owner = _owner_hwnd(h)
            if _matches_confirm_popup_rules(
                h=h,
                owner=owner,
                pid_val=int(item[1]),
                cls=cls,
                cand_area=c_area,
                target_hwnd=target_hwnd,
                target_pid=target_pid,
                target_area=target_area,
                target_disabled=target_disabled,
                pre_set=pre_set,
            ):
                return True
        return False

    found = [False]

    @win.callback
    def _visit(hwnd,_):
        try:
            h = int(hwnd)
            if h==target_hwnd or not win.u.IsWindowVisible(win.PTR(h)):
                return True
            if _is_dwm_cloaked(h):
                return True
            owner = _owner_hwnd(h)
            pid_dw = wintypes.DWORD()
            win.u.GetWindowThreadProcessId(win.PTR(h),ctypes.byref(pid_dw))
            pid_val = int(pid_dw.value)
            if (not owner or owner!=target_hwnd) and pid_val!=target_pid:
                return True
            buf = ctypes.create_unicode_buffer(256)
            cls = buf.value if win.u.GetClassNameW(win.PTR(h),buf,len(buf)) else ""
            if cls.casefold() in _POPUP_EXCLUDED_CLASSES:
                return True
            c_area = _window_rect_area(h)
            if c_area==0:
                return True
            if _matches_confirm_popup_rules(
                h=h,
                owner=owner,
                pid_val=pid_val,
                cls=cls,
                cand_area=c_area,
                target_hwnd=target_hwnd,
                target_pid=target_pid,
                target_area=target_area,
                target_disabled=target_disabled,
                pre_set=pre_set,
            ):
                found[0] = True
                return False
        except Exception:
            pass
        return True

    try:
        win.u.EnumWindows(_visit,0)
    except Exception:
        return False
    return found[0]


def resolve_external_input_target():
    """Resolve current external visible user window (or top Z-order external window if SkynetVS has focus)."""
    own_pid = os.getpid()
    key = None
    need_focus = False
    try:
        cur = win.foreground()
    except Exception:
        cur = None
    if cur is not None:
        hwnd, _, pid, birth, cls = cur
        if (
            pid != own_pid
            and cls not in _SHELL_EXCLUDED_CLASSES
            and bool(win.u.IsWindowVisible(win.PTR(hwnd)))
            and not bool(win.u.IsIconic(win.PTR(hwnd)))
            and not _is_dwm_cloaked(hwnd)
            and (cls.lower() in win.EDIT_CLASSES or bool(str(win.title(hwnd) or "").strip()))
        ):
            key = cur
            need_focus = False
    if key is None:
        ext = last_external_foreground()
        if ext is not None:
            key = ext
            need_focus = True
    check(key is not None, "no_external_window")
    hwnd, _, pid, birth, cls = key
    target = list(win.identity(hwnd))
    check(
        target[:4] == [hwnd, pid, birth, cls]
        and pid != own_pid
        and cls not in _SHELL_EXCLUDED_CLASSES
        and win._focus_key(hwnd) == key,
        "no_external_window",
    )
    return key, target, need_focus


def _ensure_external_focus(key, target, *, timeout: float = 0.25) -> bool:
    if (
        not key
        or target[1] == os.getpid()
        or not win.same(target)
        or not bool(win.u.IsWindowVisible(win.PTR(target[0])))
        or win._focus_key(target[0]) != key
    ):
        return False
    u32 = _get_send_user32()
    hwnd = int(target[0])
    if int(u32.GetForegroundWindow() or 0) == hwnd:
        return True
    u32.SetForegroundWindow(hwnd)
    deadline = time.perf_counter() + max(0.0, float(timeout))
    while int(u32.GetForegroundWindow() or 0) != hwnd:
        if time.perf_counter() >= deadline:
            return False
        time.sleep(0.01)
    time.sleep(0.03)
    return (
        int(u32.GetForegroundWindow() or 0) == hwnd
        and win.same(target)
        and win._focus_key(hwnd) == key
    )


def send_unicode_text(
    text: str,
    *,
    char_delay: float = 0.012,
    batch_size: int = 16,
    batch_pause: float = 0.025,
) -> int:
    check(type(text) is str and bool(text) and text.isprintable() and len(text) <= 256, "empty")
    raw = text.encode("utf-16-le")
    u32 = _get_send_user32()
    cb_size = ctypes.sizeof(INPUT)
    total_sent = 0
    total_units = len(raw) // 2
    chars_in_batch = 0
    for idx in range(total_units):
        cu = int.from_bytes(raw[idx * 2:idx * 2 + 2], "little")
        down = INPUT(type=_INPUT_KEYBOARD)
        down.union.ki = _KEYBDINPUT(wVk=0, wScan=cu, dwFlags=_KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
        up = INPUT(type=_INPUT_KEYBOARD)
        up.union.ki = _KEYBDINPUT(
            wVk=0, wScan=cu, dwFlags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
        )
        pair = (INPUT * 2)(down, up)
        sent = int(u32.SendInput(2, pair, cb_size))
        check(sent == 2, "window_timeout")
        total_sent += sent
        # Pace per character (and drain TSF/WinUI 3 queue every batch_size chars) without splitting UTF-16 surrogates.
        is_high_surrogate = 0xD800 <= cu <= 0xDBFF
        if not is_high_surrogate:
            chars_in_batch += 1
            if idx + 1 < total_units:
                if char_delay > 0:
                    time.sleep(char_delay)
                if batch_size > 0 and batch_pause > 0 and (chars_in_batch % batch_size == 0):
                    time.sleep(batch_pause)
    return total_sent


def send_virtual_key(vk: int) -> int:
    down = INPUT(type=_INPUT_KEYBOARD)
    down.union.ki = _KEYBDINPUT(wVk=int(vk), wScan=0, dwFlags=0, time=0, dwExtraInfo=0)
    up = INPUT(type=_INPUT_KEYBOARD)
    up.union.ki = _KEYBDINPUT(wVk=int(vk), wScan=0, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
    arr = (INPUT * 2)(down, up)
    sent = int(_get_send_user32().SendInput(2, arr, ctypes.sizeof(INPUT)))
    check(sent == 2, "window_timeout")
    return sent


def send_shift_enter() -> int:
    """Atomically send Shift+Enter via a single SendInput(4) call so Shift can never get stuck."""
    sh_down = INPUT(type=_INPUT_KEYBOARD)
    sh_down.union.ki = _KEYBDINPUT(wVk=_VK_SHIFT, wScan=0x2A, dwFlags=0, time=0, dwExtraInfo=0)
    ret_down = INPUT(type=_INPUT_KEYBOARD)
    ret_down.union.ki = _KEYBDINPUT(wVk=_VK_RETURN, wScan=0x1C, dwFlags=0, time=0, dwExtraInfo=0)
    ret_up = INPUT(type=_INPUT_KEYBOARD)
    ret_up.union.ki = _KEYBDINPUT(wVk=_VK_RETURN, wScan=0x1C, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
    sh_up = INPUT(type=_INPUT_KEYBOARD)
    sh_up.union.ki = _KEYBDINPUT(wVk=_VK_SHIFT, wScan=0x2A, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
    arr = (INPUT * 4)(sh_down, ret_down, ret_up, sh_up)
    sent = int(_get_send_user32().SendInput(4, arr, ctypes.sizeof(INPUT)))
    check(sent == 4, "window_timeout")
    return sent


def send_backspaces_fast(
    count: int,
    *,
    key_delay: float = 0.012,
    batch_size: int = 16,
    batch_pause: float = 0.025,
) -> int:
    """WinUI 3/TSF-safe batched VK_BACK sender (strictly bounded 0 <= count <= 256) for live dictation LCP patching."""
    n = int(count)
    if n <= 0:
        return 0
    check(n <= 256, "empty")
    u32 = _get_send_user32()
    cb_size = ctypes.sizeof(INPUT)
    total_sent = 0
    for idx in range(n):
        down = INPUT(type=_INPUT_KEYBOARD)
        down.union.ki = _KEYBDINPUT(wVk=_VK_BACK, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)
        up = INPUT(type=_INPUT_KEYBOARD)
        up.union.ki = _KEYBDINPUT(wVk=_VK_BACK, wScan=0, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        pair = (INPUT * 2)(down, up)
        sent = int(u32.SendInput(2, pair, cb_size))
        check(sent == 2, "window_timeout")
        total_sent += sent
        if idx + 1 < n:
            if key_delay > 0:
                time.sleep(key_delay)
            if batch_size > 0 and batch_pause > 0 and ((idx + 1) % batch_size == 0):
                time.sleep(batch_pause)
    return total_sent
_FRIENDLY_APP_NAMES = {
    "notepad.exe": "Блокнот",
    "browser.exe": "Яндекс Браузер",
    "yandexbrowser.exe": "Яндекс Браузер",
    "explorer.exe": "Проводник",
    "telegram.exe": "Telegram",
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "opera.exe": "Opera",
    "brave.exe": "Brave",
    "calc.exe": "Калькулятор",
    "calculatorapp.exe": "Калькулятор",
    "calculator.exe": "Калькулятор",
    "taskmgr.exe": "Диспетчер задач",
    "discord.exe": "Discord",
    "yandexmusic.exe": "Яндекс Музыка",
    "яндекс музыка.exe": "Яндекс Музыка",
    "code.exe": "VS Code",
    "cmd.exe": "Командная строка",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "windowsterminal.exe": "Терминал",
    "winword.exe": "Word",
    "excel.exe": "Excel",
    "powerpnt.exe": "PowerPoint",
    "mspaint.exe": "Paint",
    "vlc.exe": "VLC",
    "spotify.exe": "Spotify",
    "steam.exe": "Steam",
    "obs64.exe": "OBS Studio",
    "obs32.exe": "OBS Studio",
    "pycharm64.exe": "PyCharm",
    "skynetvs.exe": "SkynetVS",
}

_SPOKEN_APP_NAMES_RU: dict[str, str] = {
    "antigravity": "Антигравити",
    "eclipse": "Эклипс",
    "eclipse ide": "Эклипс",
    "google chrome": "Гугл Хром",
    "chrome": "Хром",
    "microsoft edge": "Майкрософт Эдж",
    "edge": "Эдж",
    "firefox": "Файрфокс",
    "opera": "Опера",
    "brave": "Брейв",
    "telegram": "Телеграм",
    "discord": "Дискорд",
    "vs code": "Ви Эс Код",
    "cursor": "Курсор",
    "pycharm": "Пайчарм",
    "obsidian": "Обсидиан",
    "steam": "Стим",
    "spotify": "Спотифай",
    "vlc": "Ви Эл Си",
    "obs studio": "О Би Эс Студио",
    "powershell": "Пауэршелл",
    "word": "Ворд",
    "excel": "Эксель",
    "powerpoint": "Пауэрпоинт",
    "paint": "Пейнт",
    "blender": "Блендер",
    "skynetvs": "Скайнет",
}

_LATIN_TOKEN_RE = re.compile(r"[A-Za-z]+")
_LATIN_DIGRAPHS: tuple[tuple[str, str], ...] = (
    ("tion", "шн"),
    ("sion", "жн"),
    ("sch", "ш"),
    ("tch", "ч"),
    ("sh", "ш"),
    ("ch", "ч"),
    ("th", "т"),
    ("ph", "ф"),
    ("ck", "к"),
    ("qu", "кв"),
    ("ee", "и"),
    ("oo", "у"),
    ("ya", "я"),
    ("yu", "ю"),
    ("yo", "ё"),
    ("ye", "е"),
    ("zh", "ж"),
    ("kh", "х"),
    ("ts", "ц"),
    ("ai", "ай"),
    ("ay", "эй"),
    ("ea", "и"),
    ("gh", "г"),
    ("ng", "нг"),
)
_LATIN_SINGLE: dict[str, str] = {
    "a": "а",
    "b": "б",
    "c": "к",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "х",
    "i": "и",
    "j": "дж",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "к",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "и",
    "z": "з",
}


def _transliterate_latin_token_ru(token: str) -> str:
    low = token.lower()
    if low in _SPOKEN_APP_NAMES_RU:
        return _SPOKEN_APP_NAMES_RU[low]
    out: list[str] = []
    idx = 0
    n = len(low)
    while idx < n:
        matched = False
        for src, dst in _LATIN_DIGRAPHS:
            if low.startswith(src, idx):
                out.append(dst)
                idx += len(src)
                matched = True
                break
        if matched:
            continue
        ch = low[idx]
        if ch == "c" and idx + 1 < n and low[idx + 1] in ("e", "i", "y"):
            out.append("с")
        else:
            out.append(_LATIN_SINGLE.get(ch, ""))
        idx += 1
    res = "".join(out)
    if res and token[0].isupper():
        res = res[0].upper() + res[1:]
    return res


def spoken_app_name_ru(app_name: str) -> str:
    """Return a Russian TTS-safe pronunciation for an application name without any ASCII Latin letters."""
    text = str(app_name or "").strip()
    if not text:
        return "Приложение"
    exact = _SPOKEN_APP_NAMES_RU.get(text.casefold())
    if exact:
        return exact
    try:
        from .nlu.app_atlas import spoken_title_for_display
        atlas_ru = spoken_title_for_display(text)
        if atlas_ru:
            return atlas_ru
    except Exception:
        pass
    if not _LATIN_TOKEN_RE.search(text):
        return text
    return _LATIN_TOKEN_RE.sub(lambda m: _transliterate_latin_token_ru(m.group(0)), text)


def _is_dwm_cloaked(hwnd) -> bool:
    try:
        dwm = win.c.WinDLL("dwmapi",use_last_error=True)
        cloaked = win.w.DWORD(0)
        rc = dwm.DwmGetWindowAttribute(win.PTR(hwnd),14,win.c.byref(cloaked),win.c.sizeof(cloaked))
        return rc==0 and bool(cloaked.value)
    except Exception:
        return False


def friendly_app_name(exe_name: str,*,hwnd=None,pid=None) -> str:
    """Return a safe human-readable app name without paths, arguments, or document titles."""
    raw = str(exe_name or "").strip()
    leaf = Path(raw.replace("\\","/")).name.strip() if raw else ""
    low = leaf.lower()
    if low=="applicationframehost.exe" and hwnd is not None and pid is not None:
        try:
            import psutil
            h_pid = applications.hosted_pid([hwnd,pid,0.0,"ApplicationFrameWindow","applicationframehost.exe"])
            if h_pid and h_pid!=pid:
                hosted = psutil.Process(h_pid).name().strip()
                if hosted:
                    leaf = Path(hosted.replace("\\","/")).name.strip()
                    low = leaf.lower()
        except Exception:
            pass
    if low in _FRIENDLY_APP_NAMES:
        return _FRIENDLY_APP_NAMES[low]
    try:
        from .nlu.app_atlas import lookup_atlas_by_image
        ent = lookup_atlas_by_image(low)
        if ent is not None and ent.title:
            return ent.title
    except Exception:
        pass
    stem = Path(leaf).stem if leaf else ""
    cleaned = " ".join(
        "".join(ch if (ch.isalnum() or ch in " -") else " " for ch in stem.replace("_"," ")).split()
    )
    if not cleaned:
        return "Приложение"
    if len(cleaned)>40:
        cleaned = cleaned[:40].rstrip()
    if cleaned.islower():
        cleaned = cleaned[0].upper()+cleaned[1:]
    return cleaned


def last_external_foreground():
    """Find the top-most visible non-minimized user window in Z-order excluding SkynetVS & shell."""
    found = []
    own_pid = os.getpid()

    @win.callback
    def collect(hwnd,_):
        if found:
            return False
        try:
            handle = win.PTR(hwnd)
            if not win.u.IsWindowVisible(handle) or win.u.IsIconic(handle):
                return True
            ex_style = win.u.GetWindowLongW(handle,-20)
            if (ex_style & 0x80) and not (ex_style & 0x40000):
                return True
            pid = win.w.DWORD()
            thread = win.u.GetWindowThreadProcessId(handle,win.c.byref(pid))
            if not thread or not pid.value or pid.value==own_pid:
                return True
            buf = win.c.create_unicode_buffer(256)
            if not win.u.GetClassNameW(handle,buf,len(buf)) or buf.value in _SHELL_EXCLUDED_CLASSES:
                return True
            if _is_dwm_cloaked(hwnd):
                return True
            cls = buf.value
            if cls.lower() not in win.EDIT_CLASSES and not win.title(hwnd).strip():
                return True
            key = win._focus_key(hwnd)
            found.append(key)
            return False
        except Exception:
            return True

    win.u.EnumWindows(collect,0)
    return found[0] if found else None


def describe_foreground_ergonomic(before=None,*,observed=None):
    """Return (full_screen_text, safe_app_label, resolved_key), bypassing SkynetVS's own window."""
    check(before is None or before,"no_observation")
    current = None
    try:
        current = win.foreground()
    except Exception:
        current = None
    if observed is not None and current is not None:
        check(observed==current,"no_observation")
    key = current if before is None else before
    if key is None or key[2]==os.getpid():
        ext = last_external_foreground()
        if ext is not None:
            key = ext
    check(key,"no_observation")
    hwnd,_,pid,birth,cls = key
    target = win.identity(hwnd)
    check(target[:4]==[hwnd,pid,birth,cls] and win._focus_key(hwnd)==key,"no_observation")
    if pid==os.getpid():
        app_label = "SkynetVS"
        return (f"На переднем плане окно SkynetVS · #{hwnd:X}.",app_label,key)
    exe_name = target[4]
    check(exe_name and exe_name.isprintable() and len(exe_name)<=255,"no_observation")
    app_label = friendly_app_name(exe_name,hwnd=hwnd,pid=pid)
    raw_title = "" if cls.lower() in win.EDIT_CLASSES else str(win.title(hwnd) or "")
    clean_title = " ".join("".join(ch if ch.isprintable() else " " for ch in raw_title).split())
    if len(clean_title)>160:
        clean_title = clean_title[:159].rstrip()+"…"
    if clean_title:
        screen = f"Активное окно: {app_label} ({exe_name} · #{hwnd:X}) — {clean_title}"
    else:
        screen = f"Активное окно: {app_label} ({exe_name} · #{hwnd:X})."
    return (screen,app_label,key)


@dataclass
class Plan:
    skill: str
    caption: str
    state: object
    fresh: object
    apply: object
    verify: object
    effect: Effect = Effect.HOST_UI
    risk: Risk = Risk.REVERSIBLE
    handoff: bool = False
    launch: applications.Launch | None = None
    reply: list | None = None
    transfer: recording.Transfer | None = None
    media: MediaAction | None = None
    audio: object | None = None
    finalization: Finalization | None = None
    capture: Recorder | None = None
    disposal: recycle.Empty | None = None
    closing: int | None = None  # generation of the owner's selection
    media_action: object | None = None
    ergo_close: bool = False


class Windows:
    skills = SKILLS
    reads = READS

    def __init__(self,assets,language,options):
        self.assets,self.language,self.options = assets,language,options
        self.screens = False
        self.sites = frozenset()
        self.recorder = Recorder(assets)
        self.finalizing = None
        self.export_item = self.export_destination = self.export_folder = None
        self.generation = 0
        self.target = None
        self.ui = None
        self.ergonomic = False
        self.on_background_done = None
        self.background = None
        self.response = None
        self._last_window_label = None
        self._live_dictation_state: dict = self._fresh_live_dictation_state()
        self._last_live_dictation_finish: dict | None = None
        self._pending_enter_mode: str = "hard_enter"
        self._pending_erase_mode: str = "char"

    def set_pending_enter_mode(self, mode: str) -> None:
        m = str(mode or "hard_enter")
        self._pending_enter_mode = (
            m if m in ("soft_newline", "soft_paragraph", "hard_enter", "hard_send_enter") else "hard_enter"
        )

    def set_pending_erase_mode(self, mode: str) -> None:
        m = str(mode or "char")
        self._pending_erase_mode = m if m in ("char", "word", "phrase") else "char"

    @staticmethod
    def _utf16_len(text: str) -> int:
        if not text:
            return 0
        return len(text.encode("utf-16-le")) // 2

    @classmethod
    def _compute_dictation_erase(
        cls,
        tail: str,
        mode: str,
        last_phrase_len: int,
        last_phrase_utf16: int = 0,
    ) -> tuple[int, str, int]:
        """Compute (utf16_backspaces, new_tail, new_last_phrase_len) safely without Ctrl+Backspace."""
        if mode == "char":
            if not tail:
                return (1, "", 0)
            removed = tail[-1:]
            return (max(1, cls._utf16_len(removed)), tail[:-1], max(0, int(last_phrase_len) - 1))
        if mode == "word":
            if not tail:
                return (1, "", 0)
            i = len(tail)
            while i > 0 and tail[i - 1].isspace():
                i -= 1
            while i > 0 and (not tail[i - 1].isalnum()) and (not tail[i - 1].isspace()):
                i -= 1
            while i > 0 and (
                tail[i - 1].isalnum()
                or tail[i - 1] == "_"
                or (tail[i - 1] in ("-", "'", "’") and i >= 2 and tail[i - 2].isalnum())
            ):
                i -= 1
            while i > 0 and tail[i - 1] in (" ", "\t"):
                i -= 1
            removed = tail[i:]
            new_tail = tail[:i]
            return (max(1, cls._utf16_len(removed)), new_tail, max(0, int(last_phrase_len) - len(removed)))
        if mode == "phrase":
            lp = int(last_phrase_len)
            lp_u16 = int(last_phrase_utf16)
            if lp > 0:
                tail_slice = tail[-min(lp, len(tail)) :] if tail else ""
                erase_n = max(1, lp_u16 if lp_u16 > 0 else cls._utf16_len(tail_slice))
                new_tail = tail[: -min(lp, len(tail))] if lp < len(tail) else ""
                return (erase_n, new_tail, 0)
            if tail:
                end_i = len(tail)
                while end_i > 0 and tail[end_i - 1] in " \t.!?\u2026":
                    end_i -= 1
                cut = -1
                for pos in range(end_i - 1, -1, -1):
                    if tail[pos] in ".!?\u2026\n":
                        cut = pos
                        break
                if cut >= 0:
                    removed = tail[cut + 1 :]
                    new_tail = tail[: cut + 1]
                else:
                    removed = tail
                    new_tail = ""
                return (max(1, cls._utf16_len(removed)), new_tail, 0)
            return (1, "", 0)
        return (1, tail[:-1] if tail else "", max(0, int(last_phrase_len) - 1))

    @staticmethod
    def _fresh_live_dictation_state() -> dict:
        return {
            "session_last_hwnd": 0,
            "session_last_tail": "",
            "last_phrase_len": 0,
            "last_phrase_utf16": 0,
            "session_needs_space": False,
            "session_continues_clause": False,
            "active_uid": "",
            "target_hwnd": 0,
            "target_tuple": (),
            "focus_key": (),
            "leading_space": "",
            "committed_body": "",
            "last_seq": -1,
        }

    def _reset_live_dictation_state(self, *, keep_session: bool = False) -> None:
        st = getattr(self, "_live_dictation_state", None)
        if keep_session and isinstance(st, dict):
            st["active_uid"] = ""
            st["target_hwnd"] = 0
            st["target_tuple"] = ()
            st["focus_key"] = ()
            st["leading_space"] = ""
            st["committed_body"] = ""
            st["last_seq"] = -1
        else:
            self._live_dictation_state = self._fresh_live_dictation_state()
            self._pending_enter_mode = "hard_enter"
            self._pending_erase_mode = "char"
            try:
                from .nlu.stt_local_v2 import clear_dictation_context_tail_v2

                clear_dictation_context_tail_v2()
            except Exception:
                pass

    @staticmethod
    def _live_dictation_focus_still_matches(target: list, focus_key: tuple) -> bool:
        if not target or not focus_key:
            return False
        target_hwnd = int(target[0])
        try:
            if not (
                win.same(target)
                and bool(win.u.IsWindowVisible(win.PTR(target_hwnd)))
                and win._focus_key(target_hwnd) == focus_key
            ):
                return False
        except Exception:
            return False
        try:
            cur_fg = win.foreground()
        except Exception:
            cur_fg = None
        if cur_fg is not None and cur_fg != focus_key and cur_fg[2] != os.getpid():
            return False
        return True

    @staticmethod
    def _send_unicode_live(text: str) -> int:
        try:
            return send_unicode_text(text, char_delay=0.012, batch_size=16, batch_pause=0.025)
        except TypeError:
            return send_unicode_text(text)

    def apply_live_dictation_preview(self, uid: str, seq: int, draft_body: str) -> dict:
        """Apply incremental Smart LCP Backspace + Diff Patch strictly in ergonomic free dictation."""
        if not (self.ergonomic and self.field is None and self.dictation == ("ergonomic_free",)):
            return dict(status="IGNORED", code="not_free_dictation", erased=0, typed=0, committed="")
        if type(uid) is not str or not uid or type(seq) is not int or seq < 0 or type(draft_body) is not str:
            return dict(status="IGNORED", code="invalid", erased=0, typed=0, committed="")

        st = self._live_dictation_state
        if st["active_uid"] == uid and seq <= int(st["last_seq"]):
            return dict(
                status="IGNORED",
                code="stale_seq",
                erased=0,
                typed=0,
                committed=str(st["leading_space"]) + str(st["committed_body"]),
            )

        body = draft_body
        if body and not body.isprintable():
            from .voice import _sanitize_dictation_text_v2

            body = _sanitize_dictation_text_v2(body, max_chars=256)

        if st["active_uid"] != uid:
            self._reset_live_dictation_state(keep_session=True)
            if not body:
                return dict(status="NOOP", erased=0, typed=0, committed="")
            try:
                key, target, _ = resolve_external_input_target()
            except ValueError:
                return dict(status="IGNORED", code="no_external_window", erased=0, typed=0, committed="")
            target_hwnd = int(target[0])
            same_hwnd = int(st.get("session_last_hwnd") or 0) == target_hwnd
            if not same_hwnd:
                st["session_last_tail"] = ""
                st["last_phrase_len"] = 0
                st["last_phrase_utf16"] = 0
                st["session_needs_space"] = False
                st["session_continues_clause"] = False
                try:
                    from .nlu.stt_local_v2 import clear_dictation_context_tail_v2

                    clear_dictation_context_tail_v2()
                except Exception:
                    pass
            st["active_uid"] = uid
            st["target_hwnd"] = target_hwnd
            st["target_tuple"] = tuple(target)
            st["focus_key"] = tuple(key)
            st["leading_space"] = ""
            st["committed_body"] = ""
            st["last_seq"] = -1
        else:
            target = list(st["target_tuple"])
            focus_key = tuple(st["focus_key"])
            if not self._live_dictation_focus_still_matches(target, focus_key):
                st["committed_body"] = ""
                st["leading_space"] = ""
                st["target_hwnd"] = 0
                st["target_tuple"] = ()
                st["focus_key"] = ()
                st["last_seq"] = seq
                return dict(status="FOCUS_CHANGED", erased=0, typed=0, committed="")

        target = list(st["target_tuple"])
        focus_key = tuple(st["focus_key"])
        committed_full = (str(st["leading_space"]) + str(st["committed_body"])) if st["committed_body"] else ""

        if body == "":
            if not committed_full:
                st["last_seq"] = seq
                return dict(status="NOOP", erased=0, typed=0, committed="")
            if not _ensure_external_focus(focus_key, target, timeout=0.12):
                st["committed_body"] = ""
                st["leading_space"] = ""
                st["last_seq"] = seq
                return dict(status="FOCUS_CHANGED", erased=0, typed=0, committed="")
            erase_n = len(committed_full)
            time.sleep(0.020)
            send_backspaces_fast(erase_n)
            st["committed_body"] = ""
            st["leading_space"] = ""
            st["last_seq"] = seq
            return dict(status="ROLLED_BACK", erased=erase_n, typed=0, committed="")

        same_hwnd_now = int(st.get("session_last_hwnd") or 0) == int(st.get("target_hwnd") or 0)
        prev_tail = str(st.get("session_last_tail") or "") if same_hwnd_now else ""
        if not prev_tail and same_hwnd_now and st.get("session_needs_space"):
            prev_tail = "," if st.get("session_continues_clause") else "."
        from .nlu.stt_local_v2 import compute_lcp_patch_v2, resolve_dictation_junction_v2

        lead_prefix, effective_body = resolve_dictation_junction_v2(prev_tail, body)
        desired_full = (lead_prefix + effective_body)[:256]

        erase_n, tail_add = compute_lcp_patch_v2(committed_full, desired_full)
        erase_n = max(0, min(erase_n, len(committed_full)))
        if erase_n == 0 and not tail_add:
            st["last_seq"] = seq
            return dict(status="UNCHANGED", erased=0, typed=0, committed=committed_full)
        if not _ensure_external_focus(focus_key, target, timeout=0.12):
            st["committed_body"] = ""
            st["leading_space"] = ""
            st["last_seq"] = seq
            return dict(status="FOCUS_CHANGED", erased=0, typed=0, committed="")
        if erase_n > 0:
            time.sleep(0.020)
            send_backspaces_fast(erase_n)
            if tail_add:
                time.sleep(0.030)
        if tail_add:
            self._send_unicode_live(tail_add)
        if lead_prefix and desired_full.startswith(lead_prefix):
            st["leading_space"] = lead_prefix
            st["committed_body"] = desired_full[len(lead_prefix):]
        else:
            st["leading_space"] = ""
            st["committed_body"] = desired_full
        st["last_seq"] = seq
        return dict(status="STREAMED", erased=erase_n, typed=len(tail_add), committed=desired_full)

    def rollback_live_dictation_preview(self, uid: str = "") -> int:
        """Erase only uncommitted live preview characters of the current utterance if focus is unchanged."""
        st = getattr(self, "_live_dictation_state", None)
        if not isinstance(st, dict):
            return 0
        active_uid = str(st.get("active_uid") or "")
        if not active_uid:
            return 0
        if uid and active_uid != uid:
            return 0
        committed_full = (
            (str(st.get("leading_space") or "") + str(st.get("committed_body") or ""))
            if st.get("committed_body")
            else ""
        )
        target = list(st.get("target_tuple") or ())
        focus_key = tuple(st.get("focus_key") or ())
        erased = 0
        try:
            if committed_full and target and focus_key and self._live_dictation_focus_still_matches(target, focus_key):
                if _ensure_external_focus(focus_key, target, timeout=0.12):
                    erase_n = len(committed_full)
                    time.sleep(0.020)
                    send_backspaces_fast(erase_n)
                    erased = erase_n
        except Exception:
            erased = 0
        finally:
            self._reset_live_dictation_state(keep_session=True)
        return erased

    @property
    def target(self):
        return self._target

    @target.setter
    def target(self,value):
        self.choose_field(None)
        self.last_open = None
        self._target = value
        self.auto_field = True

    def choose_field(self,field):
        if getattr(getattr(self,"background",None),"window",False):
            self.background.stop()
        self.generation += 1
        self.field = field
        self.auto_field = False
        self.dictation = None
        self._reset_live_dictation_state(keep_session=False)

    @staticmethod
    def caption(target):
        title = "" if target[3].lower() in win.EDIT_CLASSES else win.title(target[0])
        return f"{target[4]} · #{target[0]:X} · {title}"

    def binding(self):
        root = self.window()
        fields = win.editors(root)
        field = self.field
        if self.auto_field and len(fields)==1:
            field = fields[0]
        check(field in fields,"select_single_edit")
        return [self.generation,root,field,self.caption(root)]

    def attach(self,profile):
        check(self.background is None and self.finalizing is None,"network_busy")
        self.target = None
        self.pin = None
        self.p = profile
        self.export_item = self.export_destination = self.export_folder = None
        recording.library(profile)
        profile.db.execute("CREATE TABLE IF NOT EXISTS external (id TEXT PRIMARY KEY, skill TEXT,"
                           "binding TEXT, state TEXT, at INTEGER)")
        profile.db.execute("UPDATE external SET state='UNKNOWN' WHERE state='ARMED'")

    def retire_capture(self):
        rec = self.recorder
        if rec.proc and rec.sources and not self.finalizing:
            rec.shutdown().release()

    def uncertain(self):
        return list(self.p.db.execute("SELECT id,skill FROM external WHERE state='UNKNOWN'"))

    def reviewed(self,uid):
        with transaction(self.p.db) as db:
            check(db.execute("UPDATE external SET state='REVIEWED' WHERE id=? AND state='UNKNOWN'",
                             (uid,)).rowcount==1,"unknown_operation")
            self.p.bump()

    def health(self,title,details):
        """Local observations only. Do not speak device names or treat configuration as proof."""
        import psutil
        from . import output
        check(self.p.db.execute("SELECT scope FROM meta").fetchone()[0]==self.p.scope,"profile")
        details["Профиль"] = "доступен"
        details["NLU"] = "загружена" if self.language.model else "отключена"
        try:
            details["Распознавание Vosk"] = self.ui.speech.status() if self.ui else "нет сеанса"
        except (AttributeError,KeyError):
            details["Распознавание Vosk"] = "состояние неизвестно"
        details["Синтез речи"] = ("выбран "+self.options.get("voice","голос по умолчанию")+
                                  ", воспроизведение не проверялось")
        network = self.options.get("network",False)
        details["Голосовые ответы"] = "включены" if self.options.get("spoken") else "отключены"
        details["Сеть"] = "разрешена" if network else "запрещена"
        details["Погода"] = "нет запроса к сервису" if network else "сеть отключена"
        proc = self.recorder.proc
        details["Запись"] = ("подготовка" if self.background and self.background.capture else
                            "завершается" if self.finalizing or self.recorder.closing else "остановлена" if not proc else
                            "идёт" if proc.poll() is None else "прервана")
        try:
            view = output.snapshot()
            details["Вывод звука"] = f"проверено назначений — {len(view.defaults)}"
        except Exception:
            view = None
            details["Вывод звука"] = "не удалось прочитать назначения"
        try:
            key,level,mute = win.volume()[1]
            check(0<=level<=1 and (view is None or view.defaults[1]==key),"endpoint")
            level_read = True
            details["Громкость"] = "прочитана, звук отключён" if mute else "прочитана"
        except Exception:
            level_read = False
            details["Громкость"] = "нет согласованного показания"
        try:
            memory = psutil.virtual_memory()
            details["ОЗУ"] = f"занято {memory.percent}%, свободно {memory.available//1024**2} МиБ"
            details["Диск профиля"] = f"свободно {psutil.disk_usage(str(self.p.path)).free//1024**3} ГиБ"
        except OSError:
            details["Ресурсы"] = "нет полных данных"
        summary = title
        if view is None or not level_read:
            summary += " Проверьте звуковой выход."
        if not network:
            summary += " Погода недоступна без сети."
        summary += " Подробности в диагностике."
        return dict(value=title+"\n"+"\n".join(f"{key} {value}." for key,value in details.items()),
                    summary=summary,services=details)

    def preview_focus(self):
        try:
            return win.foreground()
        except Exception:
            # Missing evidence must never fall back to the review dialog.
            return ()

    def read(self,skill,*,focus=None):
        if skill=="ACTIVE_WINDOW_INFO":
            if self.ergonomic:
                text,app_label,_ = describe_foreground_ergonomic(focus)
                self._last_window_label = app_label
                return text
            self._last_window_label = None
            return win.describe_foreground(focus)
        check(skill=="RECORDING_MENTION","unknown_read")
        return "Упоминание записи. Захват не запущен."

    def window(self):
        target = self.target
        check(target and win.same(target),"select_target")
        return target

    def bind_program(self,pin):
        if pin is not None:
            check(isinstance(pin,applications.Pin) and
                  applications.Pin.from_window(pin.name,self.window())==pin,"program_changed")
        self.choose_field(None)
        self.pin = pin
        self.last_open = None

    def _close_allowed(self,target,code,pin):
        if self.ergonomic:
            try:
                return applications.close_allowed(target,code,pin,ergonomic=True)
            except TypeError as exc:
                if "ergonomic" not in str(exc):
                    raise
                return applications.close_allowed(target,code,pin)
        return applications.close_allowed(target,code,pin)

    def _catalog_close_candidates(self,code):
        if code.startswith("dyn:"):
            if not self.ergonomic:
                return []
            from .nlu.app_atlas import dynamic_app_window_images
            images = dynamic_app_window_images(code)
            if not images:
                return []
            matches = []
            seen_hwnds = set()
            for t in win.windows(images=images):
                try:
                    self._close_allowed(t,code,self.pin)
                    matches.append(t)
                    seen_hwnds.add(t[0])
                except (ValueError,OSError):
                    continue
            if code == "dyn:eclipse":
                for t in win.windows(images={"javaw.exe"}):
                    if t[0] in seen_hwnds:
                        continue
                    try:
                        if applications.is_eclipse_jvm_window(t):
                            self._close_allowed(t,code,self.pin)
                            matches.append(t)
                            seen_hwnds.add(t[0])
                    except (ValueError,OSError):
                        continue
                swt_wins = [t for t in matches if str(t[3]) == "SWT_Window0"]
                if swt_wins and len(swt_wins) < len(matches):
                    matches = swt_wins
            return matches
        if code in applications.PACKAGES:
            expected_pkg = applications.PACKAGES[code]
            matches = []
            for t in applications.package_windows(code):
                if self.ergonomic and applications._is_dwm_cloaked(t[0]):
                    continue
                try:
                    if applications.package_id(applications.hosted_pid(t))==expected_pkg:
                        matches.append(t)
                except (ValueError,OSError):
                    if self.ergonomic and applications.inactive_package_frame_pid(t,code) is not None:
                        matches.append(t)
                    continue
            return matches
        images = {n.lower() for n in ITEM.get(code,{}).get("image_names",())}
        if not images:
            return []
        matches = []
        for t in win.windows(images=images):
            try:
                self._close_allowed(t,code,self.pin)
                matches.append(t)
            except (ValueError,OSError):
                continue
        return matches

    def close_candidates(self,code):
        return self._catalog_close_candidates(code)

    def _allow_dynamic_close_caption(self,code,*,ergonomic_active=False):
        return bool(self.ergonomic and code and not code.startswith("pin:") and not ergonomic_active)

    def _wait_ergonomic_close(self,target,window_closed,*,pre_close_hwnds: set[int] | frozenset[int] | None=None) -> bool:
        start_t = time.perf_counter()
        deadline = start_t+6.0
        saw_popup = False
        popup_closed_at = None
        pre_set = set(pre_close_hwnds) if pre_close_hwnds else set()
        while True:
            if window_closed():
                return True
            bg = self.background
            if bg is not None and bg.cancelled.is_set():
                return False
            now_t = time.perf_counter()
            has_popup = _has_app_confirm_popup(target,pre_close_hwnds=pre_set)
            if has_popup:
                saw_popup = True
                deadline = max(deadline,start_t+25.0)
                popup_closed_at = None
            elif saw_popup:
                if popup_closed_at is None:
                    popup_closed_at = now_t
                elif now_t-popup_closed_at>=0.7:
                    return bool(window_closed())
            if now_t>=deadline:
                return bool(window_closed())
            time.sleep(0.06)

    def closing(self,code,*,chosen_target=None):
        if chosen_target is not None:
            check(win.same(chosen_target) and win.u.IsWindowVisible(win.PTR(chosen_target[0])),"window_changed")
            return chosen_target
        if self.target is not None or not code:
            return self.window()
        if self.last_open and self.last_open[0]==code:
            target = self.last_open[1]
            if self.ergonomic and not code.startswith("pin:"):
                if code == "dyn:eclipse" and str(target[3]) != "SWT_Window0":
                    cand = self._catalog_close_candidates(code)
                    swt_cand = [t for t in cand if str(t[3]) == "SWT_Window0"]
                    if swt_cand:
                        self.last_open = None
                        if len(swt_cand) > 1:
                            raise ValueError("multiple_app_windows")
                        return swt_cand[0]
                if win.same(target) and bool(win.u.IsWindowVisible(win.PTR(target[0]))):
                    return target
                self.last_open = None
            else:
                check(win.same(target),"window_changed")
                return target
        if self.ergonomic and not code.startswith("pin:"):
            matches = self._catalog_close_candidates(code)
            if not matches:
                raise ValueError("app_not_open")
            if len(matches)>1:
                raise ValueError("multiple_app_windows")
            return matches[0]
        check(self.last_open and self.last_open[0]==code,"select_target")
        target = self.last_open[1]
        check(win.same(target),"window_changed")
        return target

    def _resolve_ergonomic_active_close_key(self):
        try:
            key, _, _ = resolve_external_input_target()
            return key
        except Exception:
            return None

    def preview_close(self):
        """Collect evidence only for the already selected HWND. A missing sample stays missing."""
        target = self.target
        if target is None and self.ergonomic:
            key = self._resolve_ergonomic_active_close_key()
            return key or ()
        if not target or target[1]==os.getpid() or win.u.GetForegroundWindow()!=target[0]:
            return ()
        key = self.preview_focus()
        if not key or key[0]!=target[0] or list(key[2:])!=target[1:4]:
            return ()
        return key

    @staticmethod
    def _ergonomic_close_focus_matches(target,key):
        if not key or target[1]==os.getpid() or key[0]!=target[0] or list(key[2:])!=target[1:4]:
            return False
        hwnd = win.u.GetForegroundWindow()
        if hwnd!=target[0]:
            if not (hwnd and win._visible_owner(hwnd)[1]==os.getpid() and last_external_foreground()==key):
                return False
        return win._focus_key(target[0])==key and win.u.GetForegroundWindow()==hwnd

    @staticmethod
    def close_focus_matches(target,key,main):
        if not key or target[1]==os.getpid() or key[0]!=target[0] or list(key[2:])!=target[1:4]:
            return False
        hwnd = win.u.GetForegroundWindow()
        if hwnd!=target[0]:
            # Only our exact main window may have taken focus after the local dialog.
            if not (hwnd and hwnd==main
                    and win._visible_owner(hwnd)[1]==os.getpid()):
                return False
        return win._focus_key(target[0])==key and win.u.GetForegroundWindow()==hwnd

    def _notify_background_done(self):
        cb = self.on_background_done
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def observe_window(self,focus):
        check(not self.background,"no_observation")
        check(focus is None or focus,"no_observation")
        if self.ergonomic:
            try:
                observed = win.foreground()
            except Exception:
                observed = None
            def inspect():
                text,app_label,key = describe_foreground_ergonomic(focus,observed=observed)
                return observed,key,text,app_label
        else:
            observed = win.foreground()
            def inspect():
                return observed,focus or observed,win.describe_foreground(focus,observed=observed)
        job = Lookup("ACTIVE_WINDOW_INFO",inspect=inspect,generation=self.generation,
                     on_done=self._notify_background_done)
        job.start()
        self.background = job
        return job

    def observation(self,job):
        try:
            res = job.result
            if isinstance(res,tuple) and len(res)==4:
                observed,key,value,app_label = res
                if self.generation==job.generation and win._focus_key(key[0])==key:
                    if observed is not None:
                        try:
                            cur = win.foreground()
                        except Exception:
                            cur = None
                        if cur is not None and cur!=observed and cur[2]!=os.getpid():
                            return None
                    self._last_window_label = app_label
                    return value
                return None
            observed,key,value = res
            if (self.generation==job.generation and win._focus_key(key[0])==key
                    and win.foreground()==observed):
                self._last_window_label = None
                return value
        except Exception:
            pass
        return None

    def lookup(self,skill,value,*,chosen_target=None):
        if self.ui is None:
            return None
        if skill=="CLOSE_APP":
            code = applications.code_for(value)
            target = list(self.closing(code,chosen_target=chosen_target))
            pin = self.pin
            caption = self.caption(target)
            explicit = list(target) if chosen_target is not None else None
            allow_dyn_title = self._allow_dynamic_close_caption(code,ergonomic_active=False)
            def inspect():
                if explicit is not None:
                    check(win.same(target) and win.u.IsWindowVisible(win.PTR(target[0]))
                          and (allow_dyn_title or self.caption(target)==caption),"window_changed")
                return target,caption,self._close_allowed(target,code,pin)
            job = Lookup(skill,code=code,pin=pin,generation=self.generation,inspect=inspect,
                         on_done=self._notify_background_done)
            job.chosen_target = explicit
        elif skill in MUSIC:
            target = value if value in MEDIA_TARGETS else "strict"
            job = Lookup(skill,media_target=target,ergonomic=self.ergonomic,
                         on_done=self._notify_background_done)
        elif skill=="OPEN_TASK_MANAGER" or skill=="OPEN_APP" and value!="explorer":
            code = "taskmgr" if skill=="OPEN_TASK_MANAGER" else applications.code_for(value)
            job = Lookup(skill,code=code,pin=self.pin,generation=self.generation,ergonomic=self.ergonomic,
                         on_done=self._notify_background_done)
        else:
            return None
        check(not self.background,"close_busy" if job.closing else "launch_busy" if job.launch else "media_busy")
        job.start()
        self.background = job
        return job

    def prepared(self,job):
        if job.media:
            return self.music_plan(job.result,deferred=True)
        if job.closing:
            try:
                target,caption,exe = job.result
                explicit = getattr(job,"chosen_target",None)
                allow_dyn_title = self._allow_dynamic_close_caption(job.code,ergonomic_active=False)
                if (job.generation==self.generation and job.pin==self.pin and
                        self.closing(job.code,chosen_target=explicit)==target and
                        (allow_dyn_title or self.caption(target)==caption)):
                    return self.close_plan(job.skill,job.code,target,caption,exe,chosen_target=explicit)
            except Exception:
                pass
            return None
        if (job.generation!=self.generation or job.pin!=self.pin or job.result.code!=job.code):
            return None
        return self.launch_plan(job.skill,job.result,deferred=True)

    def close_plan(self,skill,code,target,caption,exe,key=None,main=None,*,chosen_target=None,ergonomic_active=False):
        generation,pin = self.generation,self.pin
        explicit = list(target) if chosen_target is not None else None
        was_visible_before_close = [False]
        allow_dyn_title = self._allow_dynamic_close_caption(code,ergonomic_active=ergonomic_active)
        def receiver_ok():
            if ergonomic_active:
                ok = (
                    win.same(target)
                    and bool(win.u.IsWindowVisible(win.PTR(target[0])))
                    and self.caption(target)==caption
                    and self._ergonomic_close_focus_matches(target,key)
                )
            elif allow_dyn_title:
                ok = (
                    win.same(target)
                    and bool(win.u.IsWindowVisible(win.PTR(target[0])))
                    and (key is None or self.close_focus_matches(target,key,main))
                )
            else:
                ok = (
                    bool(win.u.IsWindowVisible(win.PTR(target[0])))
                    and self.caption(target)==caption
                    and (key is None or self.close_focus_matches(target,key,main))
                )
            if ok:
                was_visible_before_close[0] = True
            return ok
        def window_closed():
            handle = win.PTR(target[0])
            if not win.u.IsWindow(handle):
                return True
            if not bool(self.ergonomic) or not was_visible_before_close[0]:
                return False
            if not bool(win.u.IsWindowVisible(handle)):
                return True
            return bool(code in applications.PACKAGES and applications._is_dwm_cloaked(target[0]))
        def same_window(*,full=True):
            return (self.generation==generation and self.closing(code,chosen_target=explicit)==target
                    and self.pin==pin and (not full or self._close_allowed(target,code,pin)==exe)
                    and receiver_ok())
        if ergonomic_active:
            app_label = friendly_app_name(target[4],hwnd=target[0],pid=target[1])
            label = f"Активное окно · {app_label}"
        elif code and code.startswith("dyn:"):
            from .nlu.app_atlas import dynamic_app_info
            ent,inst = dynamic_app_info(code)
            dyn_title = inst.title if inst is not None else (ent.title if ent is not None else "")
            label = f"Окно приложения · {dyn_title}" if dyn_title else "Окно приложения"
        else:
            label = ("На переднем плане при запросе и выбрано вручную" if key else
                     "Окно приложения" if code else "Выбранное окно")
        use_ergo_close = bool(self.ergonomic and code and not code.startswith("pin:") and not ergonomic_active)
        pre_close_hwnds = _snapshot_pre_close_hwnds(target) if use_ergo_close else set()
        def apply_close(claim=None):
            if use_ergo_close:
                pre_close_hwnds.clear()
                pre_close_hwnds.update(_snapshot_pre_close_hwnds(target))
            return win.msg(target,16,guard=receiver_ok,claim=claim)
        verify_close = (
            (lambda:self._wait_ergonomic_close(target,window_closed,pre_close_hwnds=pre_close_hwnds))
            if use_ergo_close
            else (lambda:win.wait_until(window_closed))
        )
        return Plan(skill,label+"\n"+caption+"\n"+exe,
            [target,code,exe,list(key) if key else None,main,generation],same_window,
            apply_close,
            verify_close,
            Effect.PROCESS,Risk.DESTRUCTIVE,closing=generation,ergo_close=use_ergo_close)

    def launch_plan(self,skill,launch,*,deferred):
        generation,pin = self.generation,self.pin
        snapshot = launch.binding()
        def fresh():
            return (generation==self.generation and pin==self.pin and launch.binding()==snapshot
                    and (deferred or launch.fresh(pin)))
        return Plan(skill,launch.caption,(generation,snapshot),fresh,launch.start,launch.verified,
                    Effect.PROCESS,launch=launch)

    @staticmethod
    def music_plan(action,*,deferred):
        skill = action.skill
        track = action.before.track
        caption = track.source+" · "+track.title
        if skill=="MUSIC_RESTART":
            caption += "\nПерейти к началу этого трека, сохранив режим воспроизведения."
        # The host may wrap this guard with a SQLite-backed check of a personal phrase.
        # Only the worker samples the player when the desktop is present.
        timeout = (
            7.5 if getattr(action,"launch_mode",False)
            else 3 if getattr(action,"target","strict")=="strict"
            else 5
        )
        return Plan(skill,caption,[action.ticket,asdict(action.before)],(lambda:True) if deferred else action.fresh,
                    action.apply,lambda:win.wait_until(action.verified,timeout),
                    media=action if deferred else None,media_action=action)

    def plan(self,skill,value,op,*,focus=None,chosen_target=None):
        self.response = None
        if skill in AUDIO:
            _,old = win.volume()
            step = self.options.get("volume_step",10)
            check(type(step) is int and 1<=step<=100,"volume_step")
            new = old.copy()
            if skill in ("MUTE","UNMUTE"):
                new[2] = skill=="MUTE"
            elif skill=="SET_VOLUME":
                new[1] = int(value)/100
            else:
                delta = step if skill=="VOLUME_UP" else -step
                new[1] = min(100,max(0,round(old[1]*100)+delta))/100
            check(0<=new[1]<=1 and (new[2]!=old[2] or abs(new[1]-old[1])>=.002),"unchanged")
            from .output import snapshot
            view = snapshot()
            check(view.defaults[1]==old[0],"output_changed")
            name = view.device(old[0]).label()
            caption = (f"Мультимедиа · {name}\nГромкость {round(old[1]*100)}% → {round(new[1]*100)}% · "
                       +("звук отключён" if new[2] else "звук включён"))
            def fresh_level():
                return self.options.get("volume_step",10)==step and win.volume()[1]==old
            return Plan(skill,caption,[old,new],fresh_level,
                        lambda:win.set_audio(old,new),lambda:win.wait_until(lambda:win.audio_matches(new)))
        if skill in OUTPUT:
            from .output import Switch
            change = Switch.plan(skill,self.options)
            return Plan(skill,change.caption,asdict(change),lambda:change.fresh(self.options),
                        lambda:change.apply(self.options),lambda:change.verified(self.options))
        if skill in MUSIC:
            check(self.ui is None,"media_busy")
            target = value if value in MEDIA_TARGETS else "strict"
            allow_launch = bool(self.ergonomic and skill=="MUSIC_PLAY" and target=="yandex_music")
            return self.music_plan(
                _make_media_action(MediaAction,skill,target,allow_launch=allow_launch),
                deferred=False,
            )
        if skill=="DICTATION_MODE_OFF":
            old = self.dictation
            check(old is not None,"unchanged")
            def _apply_dict_off():
                if self.ergonomic and self.field is None and self.dictation == ("ergonomic_free",):
                    self.rollback_live_dictation_preview()
                self.dictation = None
                self._reset_live_dictation_state(keep_session=False)
                if self.ui is not None and hasattr(getattr(self.ui, "speech", None), "close_dictation_session"):
                    self.ui.speech.close_dictation_session()
            return Plan(skill,"Завершить диктовку",old,lambda:self.dictation==old,
                        _apply_dict_off,lambda:self.dictation is None,Effect.MEMORY)
        if skill in WRITING or skill=="DICTATION_MODE_ON":
            if skill=="PRESS_ENTER" and value=="dictation":
                check(self.dictation is not None,"enter_mode")
            if self.ergonomic and self.field is None:
                old = self.dictation
                if skill=="DICTATION_MODE_ON":
                    check(old is None,"unchanged")
                    def _apply_dict_on():
                        self.dictation = ("ergonomic_free",)
                        self._reset_live_dictation_state(keep_session=False)
                    return Plan(
                        skill,
                        "Свободная диктовка\nТекст вводится напрямую в текущее активное окно.",
                        ("ergonomic_free",),
                        lambda:self.dictation is None,
                        _apply_dict_on,
                        lambda:self.dictation==("ergonomic_free",),
                        Effect.MEMORY,
                    )
                if skill=="APPEND_DRAFT":
                    check(type(value) is str and value.isprintable() and value.strip() and len(value)<=256,"empty")
                key,target,_need_focus = resolve_external_input_target()
                app_label = friendly_app_name(target[4],hwnd=target[0],pid=target[1])
                caption = f"Свободный ввод · {app_label}\n{self.caption(target)}"
                if skill=="APPEND_DRAFT":
                    caption += f"\nТекст → {value!r}"
                else:
                    description = {
                        "PRESS_ENTER":"Вставить перенос строки",
                        "PRESS_TAB":"Вставить табуляцию",
                        "PRESS_BACKSPACE":"Удалить предыдущий символ",
                    }
                    caption += "\n"+description[skill]
                applied = [False]
                def fresh_free():
                    return (
                        self.field is None
                        and self.dictation==old
                        and win.same(target)
                        and bool(win.u.IsWindowVisible(win.PTR(target[0])))
                        and win._focus_key(target[0])==key
                    )
                def apply_free():
                    check(fresh_free(),"stale_target")
                    check(_ensure_external_focus(key,target,timeout=0.25),"no_external_window")
                    st = self._live_dictation_state
                    t_hwnd = int(target[0])
                    in_free_dict = self.dictation == ("ergonomic_free",)
                    if skill=="APPEND_DRAFT":
                        same_hwnd = int(st.get("session_last_hwnd") or 0) == t_hwnd
                        prev_tail = str(st.get("session_last_tail") or "") if (in_free_dict and same_hwnd) else ""
                        if in_free_dict and not prev_tail and same_hwnd and st.get("session_needs_space"):
                            prev_tail = "," if st.get("session_continues_clause") else "."
                        if in_free_dict:
                            from .nlu.stt_local_v2 import (
                                compute_lcp_patch_v2,
                                resolve_dictation_junction_v2,
                                set_dictation_context_tail_v2,
                            )

                            lead_prefix, effective_value = resolve_dictation_junction_v2(prev_tail, value)
                        else:
                            lead_prefix, effective_value = "", value
                        final_full = (lead_prefix + effective_value)[:256]
                        has_live_same = bool(
                            in_free_dict
                            and st.get("active_uid")
                            and int(st.get("target_hwnd") or 0) == t_hwnd
                            and tuple(st.get("focus_key") or ()) == tuple(key)
                            and st.get("committed_body")
                        )
                        if has_live_same:
                            committed_full = str(st.get("leading_space") or "") + str(st.get("committed_body") or "")
                            erase_n, tail_add = compute_lcp_patch_v2(committed_full, final_full)
                            erase_n = max(0, min(erase_n, len(committed_full)))
                            if erase_n > 0:
                                time.sleep(0.020)
                                send_backspaces_fast(erase_n)
                                if tail_add:
                                    time.sleep(0.030)
                            if tail_add:
                                self._send_unicode_live(tail_add)
                            self._last_live_dictation_finish = {
                                "had_preview": True,
                                "erased": erase_n,
                                "typed": len(tail_add),
                            }
                        else:
                            send_unicode_text(final_full)
                            self._last_live_dictation_finish = {
                                "had_preview": False,
                                "erased": 0,
                                "typed": len(final_full),
                            }
                        self._reset_live_dictation_state(keep_session=True)
                        if in_free_dict:
                            st["session_last_hwnd"] = t_hwnd
                            new_tail = (prev_tail + final_full)[-160:]
                            st["session_last_tail"] = new_tail
                            st["last_phrase_len"] = len(final_full)
                            st["last_phrase_utf16"] = self._utf16_len(final_full)
                            set_dictation_context_tail_v2(new_tail)
                            st["session_needs_space"] = not effective_value.endswith((" ", "\t", "\n"))
                            stripped_tail = effective_value.rstrip()
                            if stripped_tail.endswith((",", ";", ":", "—", "–")):
                                st["session_continues_clause"] = True
                            elif stripped_tail.endswith((".", "!", "?", "…")):
                                st["session_continues_clause"] = False
                            else:
                                st["session_continues_clause"] = False
                    else:
                        if in_free_dict and st.get("active_uid"):
                            self.rollback_live_dictation_preview()
                        enter_mode = getattr(self, "_pending_enter_mode", "hard_enter")
                        self._pending_enter_mode = "hard_enter"
                        erase_mode = getattr(self, "_pending_erase_mode", "char")
                        self._pending_erase_mode = "char"
                        if skill == "PRESS_ENTER":
                            app_img = str(target[4] or "").lower()
                            use_soft = (
                                in_free_dict
                                and enter_mode in ("soft_newline", "soft_paragraph")
                                and app_img in _SOFT_NEWLINE_APP_IMAGES
                            )
                            if use_soft:
                                send_shift_enter()
                                if enter_mode == "soft_paragraph":
                                    time.sleep(0.015)
                                    send_shift_enter()
                            else:
                                send_virtual_key(_VK_RETURN)
                                if enter_mode == "soft_paragraph":
                                    time.sleep(0.015)
                                    send_virtual_key(_VK_RETURN)
                        elif skill == "PRESS_BACKSPACE":
                            if in_free_dict:
                                last_hwnd_bs = int(st.get("session_last_hwnd") or 0)
                                same_hwnd_bs = last_hwnd_bs == 0 or last_hwnd_bs == t_hwnd
                                cur_tail = str(st.get("session_last_tail") or "") if same_hwnd_bs else ""
                                cur_phrase_len = int(st.get("last_phrase_len") or 0) if same_hwnd_bs else 0
                                cur_phrase_u16 = int(st.get("last_phrase_utf16") or 0) if same_hwnd_bs else 0
                                if erase_mode == "char":
                                    removed_ch = cur_tail[-1:] if cur_tail else ""
                                    u16_ch = self._utf16_len(removed_ch) if removed_ch else 1
                                    send_virtual_key(_VK_BACK)
                                    new_tail = cur_tail[:-1]
                                    new_phrase_len = max(0, cur_phrase_len - 1)
                                    new_phrase_u16 = max(0, cur_phrase_u16 - u16_ch)
                                else:
                                    erase_n, new_tail, new_phrase_len = self._compute_dictation_erase(
                                        cur_tail, erase_mode, cur_phrase_len, cur_phrase_u16
                                    )
                                    new_phrase_u16 = 0 if new_phrase_len == 0 else max(0, cur_phrase_u16 - erase_n)
                                    send_backspaces_fast(erase_n)
                                st["session_last_hwnd"] = t_hwnd
                                st["session_last_tail"] = new_tail
                                st["last_phrase_len"] = new_phrase_len
                                st["last_phrase_utf16"] = new_phrase_u16
                                st["session_needs_space"] = bool(new_tail) and not new_tail.endswith((" ", "\t", "\n"))
                                st["session_continues_clause"] = new_tail.rstrip().endswith((",", ";", ":", "—", "–"))
                                try:
                                    from .nlu.stt_local_v2 import set_dictation_context_tail_v2

                                    set_dictation_context_tail_v2(new_tail)
                                except Exception:
                                    pass
                            else:
                                send_virtual_key(_VK_BACK)
                        else:
                            send_virtual_key(_VK_TAB)
                        if in_free_dict and skill in ("PRESS_ENTER", "PRESS_TAB"):
                            st["session_last_tail"] = ""
                            st["last_phrase_len"] = 0
                            st["last_phrase_utf16"] = 0
                            st["session_needs_space"] = False
                            st["session_continues_clause"] = False
                            try:
                                from .nlu.stt_local_v2 import clear_dictation_context_tail_v2

                                clear_dictation_context_tail_v2()
                            except Exception:
                                pass
                    check(win.same(target),"stale_target")
                    applied[0] = True
                return Plan(
                    skill,
                    caption,
                    [list(key),target,skill,digest(value)],
                    fresh_free,
                    apply_free,
                    lambda:applied[0] and win.same(target),
                    risk=Risk.DESTRUCTIVE,
                )
            binding = self.binding()
            _,root,target,label = binding
            caption = label+"\n"+win.field_name(target)
            old = self.dictation
            check(old is None or old==binding,"stale_target")
            def bound():
                return self.binding()==binding and self.dictation==old
            if skill=="DICTATION_MODE_ON":
                check(old is None,"unchanged")
                win.editor(target)
                return Plan(skill,caption+"\nВ диктовке обращение не требуется. Каждая вставка требует согласия.",
                    binding,bound,lambda:setattr(self,"dictation",binding),
                    lambda:self.dictation==self.binding(),Effect.MEMORY)
            check(skill!="APPEND_DRAFT" or old is not None,"dictation_required")
            change = win.patch(target,skill,value)
            def fresh():
                return bound() and win.patch(target,skill,value)==change
            _,start,end,replacement,_ = change
            if skill!="APPEND_DRAFT":
                description = {"PRESS_ENTER":"Вставить перенос строки","PRESS_TAB":"Вставить табуляцию",
                               "PRESS_BACKSPACE":"Удалить выделение или предыдущий символ"}
                caption += "\n"+description[skill]
            caption += f"\nДиапазон UTF-16 [{start}, {end}) → {replacement!r}"
            return Plan(skill,caption,[binding,digest(change)],fresh,
                lambda:win.insert(target,change),lambda:bound() and win.editor(target)==change[-1],
                risk=Risk.DESTRUCTIVE)
        if skill=="SCREENSHOT":
            from .snapshots import Snapshot
            mode = value or ("primary" if (self.ergonomic and self.target is None) else "window")
            shot = Snapshot(self,mode,self.p.path/(op+".png"))
            def saved():
                if shot.verify():
                    self.response = shot.dest.name
                    return True
                return False
            return Plan(skill,shot.caption,shot.state,shot.fresh,shot.apply,saved,Effect.FILESYSTEM)
        if skill in ("CLOSE_APP","CLOSE_ACTIVE_WINDOW"):
            code = applications.code_for(value) if skill=="CLOSE_APP" else ""
            explicit = chosen_target if skill=="CLOSE_APP" else None
            ergonomic_active_close = False
            if skill=="CLOSE_ACTIVE_WINDOW" and value=="foreground" and self.ergonomic and self.target is None:
                key = self.preview_close() if focus is None else focus
                if not key:
                    key = self._resolve_ergonomic_active_close_key()
                check(key,"no_active_window")
                hwnd,_,pid,birth,cls = key
                target = list(win.identity(hwnd))
                check(
                    target[:4]==[hwnd,pid,birth,cls]
                    and pid!=os.getpid()
                    and cls not in _SHELL_EXCLUDED_CLASSES
                    and bool(win.u.IsWindowVisible(win.PTR(hwnd)))
                    and win._focus_key(hwnd)==key,
                    "focus_mismatch",
                )
                main = None
                ergonomic_active_close = True
                explicit = target
            else:
                target = list(self.closing(code,chosen_target=explicit))
                key = main = None
                if skill=="CLOSE_ACTIVE_WINDOW":
                    check(value in ("","foreground"),"select_target")
                    if value=="foreground":
                        key = self.preview_close() if focus is None else focus
                        # Only the Qt thread may read the main widget. Recheck that exact HWND
                        # and its visible process owner through Windows at dispatch.
                        if self.ui and self.ui.isVisible():
                            main = int(self.ui.winId())
                        check(self.close_focus_matches(target,key,main),"focus_mismatch")
            caption = self.caption(target)
            exe = self._close_allowed(target,code,self.pin)
            return self.close_plan(
                skill,code,target,caption,exe,key,main,
                chosen_target=explicit,
                ergonomic_active=ergonomic_active_close,
            )
        explorer = skill=="OPEN_APP" and value=="explorer"
        if skill in ("OPEN_APP","OPEN_TASK_MANAGER") and not explorer:
            code = "taskmgr" if skill=="OPEN_TASK_MANAGER" else applications.code_for(value)
            launch = (applications.Launch(code,self.pin,ergonomic=True)
                      if self.ergonomic else applications.Launch(code,self.pin))
            return self.launch_plan(skill,launch,deferred=False)
        if skill in LINKS or explorer:
            online = skill in {"OPEN_URL","SEARCH_YOUTUBE","SEARCH_WEB"}
            check(not online or self.options["network"],"network_disabled")
            if skill=="OPEN_FOLDER" or explorer:
                if explorer and self.ergonomic:
                    try:
                        folder_path = Path(win.folder("downloads"))
                        if not folder_path.is_dir():
                            folder_path = Path.home()
                    except Exception:
                        folder_path = Path.home()
                    dest = str(folder_path)
                else:
                    dest = str(self.p.path if value=="lab" or explorer else win.folder(value))
                check(Path(dest).is_dir(),"missing_directory")
                def observed():
                    from comtypes.client import CreateObject
                    windows = CreateObject("Shell.Application",dynamic=True).Windows()
                    for i in range(windows.Count):
                        try:
                            if Path(windows.Item(i).Document.Folder.Self.Path)==Path(dest):
                                return True
                        except Exception:
                            continue
                    return False
                if not self.ergonomic:
                    check(not observed(),"already_open")
                caption = "Проводник · "+dest if explorer else dest
                fresh = (lambda:Path(dest).is_dir()) if self.ergonomic else (lambda:Path(dest).is_dir() and not observed())
                return Plan(skill,caption,dest,fresh,
                            lambda:os.startfile(dest),lambda:win.wait_until(observed,4))
            elif skill=="OPEN_SETTINGS":
                dest = ITEM[value]["uri"]
            elif skill=="OPEN_URL":
                dest = url(value,self.sites)
            else:
                from .search import query as valid_query
                check(valid_query(value),"empty_query")
                base = ("https://www.youtube.com/results?search_query=" if skill=="SEARCH_YOUTUBE"
                        else "https://www.google.com/search?q=")
                dest = base+quote_plus(value)
            check(not online or dest.startswith("https://"),"scheme")
            def fresh():
                return (not online or self.options.get("network") is True) and (
                    skill!="OPEN_URL" or url(value,self.sites)==dest)
            return Plan(skill,dest,dest,fresh,
                        lambda:os.startfile(dest),
                        lambda:False,Effect.NETWORK if online else Effect.HOST_UI,handoff=True)
        if skill=="SHOW_IP":
            from . import services
            check(value in ("public","local") and services.IP_SITE=="api.ipify.org","ip_scope")
            online = value=="public"
            def fresh():
                return not online or (self.options.get("network") is True and services.IP_SITE=="api.ipify.org")
            check(fresh(),"network_disabled")
            if online:
                caption = (f"Один запрос HTTPS к {services.IP_SITE} для получения внешнего IPv4. "
                           "Сервис увидит ваш адрес. Результат останется в окне.")
            else:
                caption = "Показать локальные IPv4 активных интерфейсов в окне без запроса в интернет."
            answers = []
            reply = answers if online else None
            def lookup():
                answers.append(services.public_response() if online else services.local_addresses())
            def verified():
                if len(answers)!=1 or not fresh():
                    return False
                raw = answers.pop()
                if online:
                    reply.append("Внешний IPv4 · "+services.public_address(raw))
                else:
                    if not raw or services.local_addresses()!=raw:
                        return False
                    self.response = "Локальные IPv4 · "+", ".join(raw)
                return True
            return Plan(skill,caption,value,fresh,lookup,verified,
                        Effect.NETWORK if online else Effect.HOST_UI,Risk.READ_ONLY,reply=reply)
        if skill=="WEATHER":
            city = value or self.options["city"]
            check(self.options["network"] and city,"configure_weather")
            reply = []
            def fresh():
                return self.options["network"] and (value or self.options["city"])==city
            def query():
                reply.append(weather(city))
            return Plan(skill,"wttr.in · "+city,city,fresh,query,
                        lambda:fresh() and len(reply)==1 and bool(reply[0]),
                        Effect.NETWORK,Risk.READ_ONLY,reply=reply)
        if skill in RECORD:
            rec = self.recorder
            check(not rec.closing,"recording_busy")
            if skill=="EXPORT_RECORDING":
                name,dest,folder = self.export_item,self.export_destination,self.export_folder
                auto_selected = False
                if self.ergonomic and name is None and dest is None:
                    check(rec.proc is None,"recording_busy")
                    items = recording.recordings(self.p)
                    check(bool(items),"no_completed_recordings")
                    name = items[0]
                    target_dir = Path(getattr(self,"ergonomic_export_dir",None) or _ergonomic_recordings_dir())
                    _check_safe_export_dir(target_dir)
                    target_dir.mkdir(parents=True,exist_ok=True)
                    _check_safe_export_dir(target_dir)
                    suffix = Path(name).suffix.lower()
                    prefix = "Запись_экрана" if suffix==".mp4" else "Запись_звука"
                    stamp = time.strftime("%Y-%m-%d_%H-%M-%S",time.localtime())
                    picked = None
                    for idx in range(1,1000):
                        cand_name = f"{prefix}_{stamp}{suffix}" if idx==1 else f"{prefix}_{stamp}_{idx}{suffix}"
                        cand = target_dir/cand_name
                        if not os.path.lexists(cand):
                            picked = cand
                            break
                    check(picked is not None,"export_destination")
                    dest,folder = picked,target_dir
                    auto_selected = True
                check(rec.proc is None and name and dest,"select_completed_recording")
                # The UI previews a sealed library entry. Decode and hash before
                # writing on the worker. Headless callers also preflight at preview.
                before = recording.export_paths(self.p,name,dest,folder,None if self.ui else self.assets)
                source = self.p.path/name
                copy = recording.Transfer(self.assets,source,dest,folder,before)
                def fresh_export():
                    selection_ok = (
                        self.export_item is None and self.export_destination is None
                        if auto_selected
                        else (self.export_item==name and self.export_destination==dest
                              and self.export_folder==folder)
                    )
                    return (rec.proc is None and selection_ok
                            and recording.export_paths(self.p,name,dest,folder)==before)
                return Plan(skill,f"{source}\n→ {dest}",before,fresh_export,
                    copy.apply,copy.verify,Effect.FILESYSTEM,transfer=copy)
            if skill=="STOP_RECORDING":
                check(not self.finalizing,"recording_busy")
                check(rec.proc is not None and rec.proc.poll() is None,"not_recording")
                check(not value or value==("screen" if rec.path.suffix==".mp4" else "audio"),"wrong_recording")
                end = Finalization(rec)
                check(end.fresh(),"not_recording")
                return Plan(skill,rec.path.name,end.binding(),lambda:not rec.closing and end.fresh(),end.apply,end.verify,
                            Effect.FILESYSTEM,finalization=end)
            screen = skill=="START_SCREEN_RECORDING"
            opts = self.options
            check(opts["capture"] and rec.proc is None,"recording_disabled_or_busy")
            mic,loop = opts["record_mic"],opts["loopback"]
            is_smoke = bool(getattr(self.ui,"smoke",False))
            rec_prefs = effective_recording_prefs(self.p.path,opts,smoke=is_smoke)
            video_preset = str(rec_prefs["video_preset"])
            audio_bps = int(rec_prefs["audio_bitrate"])
            preset_label,max_height,fps = RECORDING_VIDEO_PRESET_MAP[video_preset]
            mon = resolve_display_monitor(str(rec_prefs["monitor_id"])) if screen else DisplayMonitor(
                id="primary",label="",is_primary=True,x=0,y=0,w=0,h=0
            )
            grants = (opts["capture"],mic,loop,opts["quality"],opts["bitrate"],
                      str(rec_prefs["monitor_id"]),video_preset,audio_bps)
            mic,loop = recording.inputs(screen,value,mic,loop)
            sources = [screen,mic,loop,opts["quality"],opts["bitrate"]]
            check(any(sources[:3]),"choose_audio_source")
            dest = self.p.path/(op+(".mp4" if screen else ".m4a"))
            enabled = ["да" if flag else "нет" for flag in sources[:3]]
            screen_line = (
                f"Весь экран — {enabled[0]} ({mon.label} · {preset_label})"
                if screen
                else f"Весь экран — {enabled[0]}"
            )
            caption = (f"{screen_line}\nМикрофон — {enabled[1]}\n"
                       f"Системный звук — {enabled[2]}\n{dest.name}")
            candidate = Recorder(self.assets)
            if hasattr(candidate,"configure_v2"):
                candidate.configure_v2(
                    monitor_id=mon.id,
                    monitor_label=mon.label,
                    src_rect=mon.rect,
                    video_preset=video_preset,
                    max_height=max_height,
                    fps=fps,
                    audio_bitrate=audio_bps,
                )
            frozen = tuple(sources)
            def same():
                cur_prefs = effective_recording_prefs(
                    self.p.path,
                    opts,
                    smoke=bool(getattr(self.ui,"smoke",False)),
                )
                cur_grants = (
                    opts["capture"],
                    opts["record_mic"],
                    opts["loopback"],
                    opts["quality"],
                    opts["bitrate"],
                    str(cur_prefs["monitor_id"]),
                    str(cur_prefs["video_preset"]),
                    int(cur_prefs["audio_bitrate"]),
                )
                return (
                    self.recorder is rec
                    and rec.proc is None
                    and self.options is opts
                    and tuple(sources)==frozen
                    and grants==cur_grants
                )
            def start(claim,cancelled):
                return candidate.start(dest,*frozen,claim,cancelled)
            return Plan(skill,caption,sources,lambda:same() and not os.path.lexists(dest),start,
                        lambda:same() and candidate.live(dest,frozen),Effect.FILESYSTEM,capture=candidate)
        if skill=="EMPTY_RECYCLE_BIN":
            disposal = recycle.Empty(self)
            return Plan(skill,disposal.caption,disposal.before,disposal.fresh,None,disposal.verify,
                        Effect.FILESYSTEM,Risk.DESTRUCTIVE,disposal=disposal)
        if skill=="LOCK_SCREEN":
            check(self.options.get("system") is True,"system_disabled")
            def idle():
                if self.recorder.proc is not None or self.dictation is not None:
                    return False
                if self.ui is None or self.ui.worker is None:
                    return True
                if self.ergonomic:
                    run = getattr(self.ui,"stop_event",None)
                    kind = getattr(run,"kind",None) if run is not None else None
                    if kind in ("address","listen","speak","prepare") or getattr(self.ui,"standby",False):
                        return True
                return False
            check(idle(),"console_busy")
            identity,locked = win.console_lock()
            check(not locked,"console_locked")
            def unlocked():
                return self.options.get("system") is True and idle() and win.console_lock()==(identity,False)
            def lock():
                check(unlocked(),"changed_target")
                if self.ergonomic and self.ui is not None and self.ui.worker is not None:
                    pause_fn = getattr(self.ui,"pause_audio_for_lock",None)
                    if callable(pause_fn):
                        pause_fn(join_timeout=0.6)
                win.request_lock()
            def observed():
                current,locked = win.console_lock()
                check(current==identity,"changed_target")
                return locked
            return Plan(skill,"Заблокировать текущий локальный сеанс Windows. Для возврата потребуется вход.",
                        list(identity),unlocked,lock,lambda:win.wait_until(observed,3))
        if skill in UI and self.ui:
            return self.ui.plan(skill)
        raise ValueError("unavailable")

    def finish_recording(self):
        job = self.finalizing
        if not job:
            return None
        if time.monotonic()>=job.deadline:
            job.stop()
        if not job.done.is_set():
            return None
        self.finalizing = None
        return self.recording_receipt(job.plan,job.op,job.binding,job.result,job.claimed,
                                      time.monotonic()<job.deadline)

    def recording_receipt(self,plan,op,binding,result,dispatched,in_time=True):
        end = plan.finalization
        try:
            valid = (end.rec is self.recorder and end.binding()==plan.state and
                     digest([plan.caption,plan.state,plan.skill,op])==binding)
            success = result is not None and result.status.value=="SUCCEEDED"
            confirmed = end.settle(valid and success and dispatched and in_time)
            if result is None or not valid or (success and not confirmed):
                with transaction(self.p.db) as db:
                    self._settle(db,op,binding,"UNKNOWN")
                return dict(status="UNKNOWN",code="recording_changed",operation=op,skill=plan.skill,native=True)
            return self._receipt(plan,op,binding,result,dispatched)
        finally:
            end.release()

    def finish_start(self,job):
        plan = job.plan
        if job.ready.is_set() and not job.cancelled.is_set():
            valid = (plan.capture is job.capture and plan.verify() and
                     digest([plan.caption,plan.state,plan.skill,job.op])==job.binding)
            with job.gate:
                if (valid and not job.cancelled.is_set() and job.claimed and time.monotonic()<job.deadline
                        and job.capture.proc.poll() is None):
                    # Do not let the worker abandon its process during the receipt transaction.
                    answer = self._receipt(plan,job.op,job.binding,job.result,True)
                    self.recorder = job.capture
                    job.accepted = True
                    job.decision.set()
                    self.background = None
                    return answer
            job.stop()
        if not job.done.is_set():
            return None
        self.background = None
        status = "UNKNOWN" if job.claimed else "FAILED"
        with transaction(self.p.db) as db:
            self._settle(db,job.op,job.binding,status)
        return dict(status=status,code="capture_unconfirmed" if job.claimed else "capture_not_sent",
                    operation=job.op,skill=plan.skill,native=True)

    def finish_background(self):
        job = self.background
        if not job:
            return None
        if time.monotonic()>=job.deadline:
            job.stop()
        if job.capture:
            return self.finish_start(job)
        if not job.done.is_set():
            return None
        self.background = None
        plan = job.plan
        if job.audio:
            # Drop the input permission on the owning thread, before reporting success.
            ok = True
            if plan.skill=="STOP_LISTEN" and (job.claimed or job.audio.released.is_set()):
                ok = self.ui.end_listening(job.audio)
            if job.result is None or not ok or (job.result.status.value=="SUCCEEDED" and
                    (not job.claimed or not job.audio.clean or time.monotonic()>=job.deadline)):
                with transaction(self.p.db) as db:
                    self._settle(db,job.op,job.binding,"UNKNOWN")
                return dict(status="UNKNOWN",code="audio_interrupted",operation=job.op,skill=plan.skill,native=True)
            return self._receipt(plan,job.op,job.binding,job.result,job.claimed)
        if job.closing:
            # A selection change after ARMED always needs review, even if the
            # original HWND was selected again or the worker saw it disappear.
            bound = (self.generation==plan.closing and
                     digest([plan.caption,plan.state,plan.skill,job.op])==job.binding)
            hwnd_handle = win.PTR(plan.state[0][0])
            still_open = bool(win.u.IsWindow(hwnd_handle)) and (
                not self.ergonomic or bool(win.u.IsWindowVisible(hwnd_handle))
            )
            if not bound or job.result is None or (job.result.status.value=="SUCCEEDED" and
                    (not job.claimed or time.monotonic()>=job.deadline or still_open)):
                with transaction(self.p.db) as db:
                    self._settle(db,job.op,job.binding,"UNKNOWN")
                return dict(status="UNKNOWN",code="close_interrupted",operation=job.op,skill=plan.skill,native=True)
            return self._receipt(plan,job.op,job.binding,job.result,job.claimed)
        if job.launch:
            checked = job.result and job.result.status.value=="SUCCEEDED"
            handoff_ok = False
            try:
                window = job.launch.window
                if not checked:
                    valid = True
                elif window:
                    valid = bool(job.claimed and time.monotonic()<job.deadline
                                 and win.same(window) and win.u.IsWindowVisible(win.PTR(window[0])))
                elif (getattr(job.launch,"is_launcher_handoff",False)
                      and getattr(job.launch,"handoff_verified",False)):
                    valid = bool(job.claimed and time.monotonic()<job.deadline)
                    handoff_ok = valid
                else:
                    valid = False
            except Exception:
                valid = False
            if job.result is None or not valid:
                self.last_open = None
                with transaction(self.p.db) as db:
                    self._settle(db,job.op,job.binding,"UNKNOWN")
                return dict(status="UNKNOWN",code="launch_interrupted",operation=job.op,skill=plan.skill,native=True)
            return self._receipt(plan,job.op,job.binding,job.result,job.claimed,
                                 retain=False if handoff_ok else bool(checked and job.retain and plan.fresh()))
        if job.media:
            if job.result is None:
                with transaction(self.p.db) as db:
                    self._settle(db,job.op,job.binding,"UNKNOWN")
                return dict(status="UNKNOWN",code="media_interrupted",operation=job.op,skill=plan.skill,native=True)
            return self._receipt(plan,job.op,job.binding,job.result,job.claimed)
        if job.transfer:
            if job.result is None or (job.result.status.value=="SUCCEEDED" and not job.transfer.current(self.p)):
                with transaction(self.p.db) as db:
                    self._settle(db,job.op,job.binding,"UNKNOWN")
                return dict(status="UNKNOWN",code="copy_interrupted",operation=job.op,skill=plan.skill,native=True)
            return self._receipt(plan,job.op,job.binding,job.result,True)
        if job.cancelled.is_set() or job.result is None or not plan.fresh():
            plan.reply.clear()
            with transaction(self.p.db) as db:
                self._settle(db,job.op,job.binding,"UNKNOWN")
            return dict(status="UNKNOWN",code="read_discarded",operation=job.op,skill=plan.skill,native=True)
        try:
            return self._receipt(plan,job.op,job.binding,job.result,True)
        finally:
            plan.reply.clear()

    @staticmethod
    def _settle(db,op,binding,status):
        check(db.execute("UPDATE external SET state=? WHERE id=? AND binding=? AND state='ARMED'",
                         (status,op,binding)).rowcount==1,"lost_operation")

    def execute(self,plan,op,clock,expires,*,wall=None,ignore_music_unknown=False,ignore_nonblocking_unknown=False):
        skill = plan.skill
        if ignore_nonblocking_unknown:
            blocking = []
        elif ignore_music_unknown:
            blocking = [r for r in self.uncertain() if r[1] not in MUSIC]
        else:
            blocking = self.uncertain()
        check(skill in SKILLS and (skill=="STOP_RECORDING" or not blocking),"review_required")
        check(not self.background or skill=="STOP_RECORDING","network_busy")
        check(not self.finalizing,"recording_busy")
        binding = digest([plan.caption,plan.state,skill,op])
        media_obj = plan.media if plan.media is not None else getattr(plan,"media_action",None)
        is_ym_launch = bool(media_obj and getattr(media_obj,"launch_mode",False))
        is_dyn_launcher = bool(plan.launch is not None and getattr(plan.launch,"is_launcher_handoff",False))
        is_ergo_close = bool(plan.closing is not None and getattr(plan,"ergo_close",False))
        extended_budget = is_ym_launch or is_dyn_launcher
        job = None
        if skill in {"START_AUDIO_RECORDING","START_SCREEN_RECORDING"} or plan.capture:
            check(skill in {"START_AUDIO_RECORDING","START_SCREEN_RECORDING"} and plan.capture
                  and plan.effect==Effect.FILESYSTEM and not any((plan.transfer,plan.audio,plan.launch,plan.media,
                  plan.finalization,plan.disposal)) and plan.closing is None and plan.reply is None
                  and wall is not None,"recording_changed")
            job = BackgroundAction(op,plan,binding,on_done=self._notify_background_done)
        if skill=="STOP_RECORDING" or plan.finalization:
            end = plan.finalization
            check(skill=="STOP_RECORDING" and end and end.rec is self.recorder and end.binding()==plan.state
                  and plan.effect==Effect.FILESYSTEM and not any((plan.transfer,plan.audio,plan.launch,plan.media))
                  and plan.closing is None and plan.reply is None and wall is not None,"recording_changed")
            if self.ui is not None:
                job = BackgroundAction(op,plan,binding,on_done=self._notify_background_done)
        if plan.audio is not None:
            check(skill in {"STOP_LISTEN","STOP_TALKING"} and plan.effect==Effect.HOST_UI
                  and self.ui is not None and wall is not None and plan.launch is None and plan.closing is None
                  and plan.transfer is None and plan.media is None and plan.reply is None,"audio_busy")
            job = BackgroundAction(op,plan,binding,on_done=self._notify_background_done)
        if (plan.launch is not None or plan.closing is not None) and self.ui is not None:
            opening = plan.launch is not None
            check((skill in {"OPEN_APP","OPEN_TASK_MANAGER"} if opening else
                   skill in {"CLOSE_APP","CLOSE_ACTIVE_WINDOW"} and plan.risk==Risk.DESTRUCTIVE)
                  and opening==(plan.closing is None) and plan.effect==Effect.PROCESS and
                  plan.transfer is None and plan.media is None and plan.reply is None and wall is not None,
                  "launch_busy" if opening else "close_busy")
            job = BackgroundAction(op,plan,binding,on_done=self._notify_background_done,
                                   timeout_s=32 if is_ergo_close else (22 if is_dyn_launcher else 15))
        if plan.media is not None:
            check(skill in MUSIC and skill==plan.media.skill and self.ui is not None and wall is not None
                  and plan.reply is None and plan.transfer is None,"media_busy")
            job = BackgroundAction(op,plan,binding,on_done=self._notify_background_done,
                                   timeout_s=22 if is_ym_launch else 15)
        if plan.reply is not None and self.ui is not None:
            check(skill in ("SHOW_IP","WEATHER") and plan.effect==Effect.NETWORK
                  and plan.risk==Risk.READ_ONLY and wall is not None,"background_read")
            job = BackgroundAction(op,plan,binding,on_done=self._notify_background_done)
        if plan.transfer is not None and self.ui is not None:
            check(not job and skill=="EXPORT_RECORDING" and plan.effect==Effect.FILESYSTEM
                  and wall is not None,"export")
            job = BackgroundAction(op,plan,binding,on_done=self._notify_background_done)
        spec = ActionSpec(skill,1,"windows.port","b1",plan.risk,plan.effect,
                          (ParameterRule("binding","string",max_bytes=64),),
                          max_grant_ms=22000 if extended_budget else 10000,
                          max_execution_ms=32000 if is_ergo_close else (22000 if extended_budget else 15000))
        request = ActionRequest(op,self.p.scope,skill,1,parameters_from_dict(dict(binding=binding)))
        try:
            # The worker must repeat the complete image check before reserving WM_CLOSE.
            # Only skip that disk read here, when the asynchronous sender owns it.
            fresh = plan.fresh(full=False) if job and job.closing and skill=="CLOSE_APP" else plan.fresh()
        except Exception:
            fresh = False
        authorized = clock()
        check(fresh and authorized<expires,"stale_target")
        pin = self.pin
        port = self
        class Device:
            dispatched = False
            def execute(self,req,*,deadline_ns):
                if job and job.guarded:
                    def valid():
                        return (req==request and (not job.launch or plan.fresh())
                                and (not job.capture or (plan.capture is job.capture and plan.fresh()))
                                and (not job.finalization or (job.finalization.rec is port.recorder and
                                     job.finalization.binding()==plan.state and job.finalization.fresh()))
                                and (not job.closing or plan.closing==port.generation)
                                and digest([plan.caption,plan.state,skill,op])==binding)
                    def claim():
                        return job.claim(wall,authorized,expires,deadline_ns,valid)
                    if job.capture:
                        if not plan.apply(claim,job.cancelled):
                            return ExecutorOutcome(ExecutorStatus.FAILED)
                        self.dispatched = True
                        return ExecutorOutcome(ExecutorStatus.SUCCEEDED)
                    if job.finalization:
                        if not claim():
                            return ExecutorOutcome(ExecutorStatus.FAILED)
                        job.finalization.apply()
                        self.dispatched = True
                        return ExecutorOutcome(ExecutorStatus.SUCCEEDED)
                    if job.audio:
                        job.audio.request(claim)
                        if not job.claimed:
                            return ExecutorOutcome(ExecutorStatus.FAILED)
                        self.dispatched = True
                        return ExecutorOutcome(ExecutorStatus.SUCCEEDED)
                    if job.closing:
                        # Keep file and window inspection outside the cancellation lock.
                        # msg checks identity and foreground again before the final reservation.
                        if not job.cancelled.is_set() and valid():
                            check(plan.fresh(),"changed_target")
                            if not job.cancelled.is_set():
                                plan.apply(claim)
                        if not job.claimed:
                            return ExecutorOutcome(ExecutorStatus.FAILED)
                        self.dispatched = True
                        return ExecutorOutcome(ExecutorStatus.SUCCEEDED)
                    try:
                        if not job.cancelled.is_set() and authorized<=wall()<expires and valid():
                            if job.launch:
                                # COM activation client creation may itself wait. Sample the package
                                # windows or the precise pinned file after it, just before reservation.
                                job.launch.start(lambda:not job.cancelled.is_set() and job.launch.fresh(pin) and claim())
                            elif job.media.fresh():
                                job.media.apply(claim)
                    except Exception:
                        if job.claimed:
                            raise
                    if not job.claimed:
                        return ExecutorOutcome(ExecutorStatus.FAILED)
                    self.dispatched = True
                    return ExecutorOutcome(ExecutorStatus.SUCCEEDED)
                # The UI selection is consumed on dispatch. The worker must use
                # only the frozen paths and recheck them without touching SQLite.
                fresh = (job.transfer.paths()==plan.state if job and job.transfer else plan.fresh())
                check(req==request and digest([plan.caption,plan.state,skill,op])==binding and fresh
                      and (wall if job else clock)()<expires and time.monotonic_ns()<deadline_ns
                      and (not job or job.transfer is not None or not job.cancelled.is_set()),"changed_target")
                if plan.disposal:
                    check(skill=="EMPTY_RECYCLE_BIN" and not job and plan.apply is None
                          and plan.disposal.before==plan.state,"changed_target")
                    def valid(callback=False):
                        if callback:
                            # A Shell callback must not re-enter the host's SQLite connection.
                            return wall is not None and authorized<=wall()<expires and time.monotonic_ns()<deadline_ns
                        return (digest([plan.caption,plan.state,skill,op])==binding
                                and authorized<=clock()<expires and time.monotonic_ns()<deadline_ns)
                    try:
                        plan.disposal.dispatch(valid)
                    except Exception:
                        if plan.disposal.sent:
                            raise
                        return ExecutorOutcome(ExecutorStatus.FAILED)
                    self.dispatched = True
                    return ExecutorOutcome(ExecutorStatus.SUCCEEDED)
                if plan.transfer:
                    plan.transfer.deadline = deadline_ns
                try:
                    plan.apply()
                except recording.Cancelled:
                    t = plan.transfer
                    check(t and not t.sealed and t.cancelled.is_set() and not os.path.lexists(t.dest)
                          and recording.identity(t.source)==t.before[2],"export_changed")
                    t.aborted = True
                    return ExecutorOutcome(ExecutorStatus.FAILED)
                self.dispatched = True
                return ExecutorOutcome(ExecutorStatus.SUCCEEDED)

            def verify(self,req,outcome):
                ok = req==request and (not job or not job.cancelled.is_set()) and plan.verify()
                return ActionVerification(req.fingerprint(),spec.fingerprint(),outcome.fingerprint(),
                        VerificationStatus.VERIFIED if ok else VerificationStatus.UNKNOWN)
        device = Device()
        authority,broker = compose_action_boundary((ExecutorRegistration(spec,device,device),))
        started = False
        try:
            ttl = min(20000 if extended_budget else 10000,max(1,int((expires-clock())*1000)))
            grant = authority.issue(request,ttl_ms=ttl)
            with transaction(self.p.db) as db:
                db.execute("INSERT INTO external VALUES(?,?,?,'ARMED',?)",(op,skill,binding,clock()))
            if job:
                threading.Thread(target=job.run,args=(broker,request,grant,authority),daemon=True).start()
                started = True
                if job.finalization:
                    self.finalizing = job
                    return dict(status="WAITING",skill=skill,operation=op,code="recording_busy")
                self.background = job
                if job.audio and skill=="STOP_LISTEN":
                    # Confirmed and ARMED. The exact input may finish naturally before
                    # reservation. No result from it can start a new listening turn.
                    job.audio.retire_input = True
                code = ("capture_start" if job.capture else "audio_busy" if job.audio else "close_busy" if job.closing else "launch_busy" if job.launch else "yandex_music_launch" if is_ym_launch else "media_busy" if job.media else
                        "copy_busy" if job.transfer else "network_busy")
                return dict(status="WAITING",skill=skill,operation=op,code=code)
            result = broker.execute(request,grant)
        finally:
            if not started:
                authority.close()
        if plan.finalization:
            return self.recording_receipt(plan,op,binding,result,device.dispatched)
        return self._receipt(plan,op,binding,result,device.dispatched)

    def _receipt(self,plan,op,binding,result,dispatched,*,retain=True):
        skill = plan.skill
        if plan.finalization and not dispatched and result.status.value=="FAILED":
            with transaction(self.p.db) as db:
                self._settle(db,op,binding,"FAILED")
            return dict(status="FAILED",skill=skill,operation=op,code="recording_not_sent",native=True,result=result.document())
        if plan.audio and not dispatched and result.status.value=="FAILED":
            with transaction(self.p.db) as db:
                self._settle(db,op,binding,"FAILED")
            return dict(status="FAILED",skill=skill,operation=op,code="audio_not_sent",native=True,result=result.document())
        if plan.closing is not None and not dispatched and result.status.value=="FAILED":
            with transaction(self.p.db) as db:
                self._settle(db,op,binding,"FAILED")
            return dict(status="FAILED",skill=skill,operation=op,code="close_not_sent",native=True,result=result.document())
        if plan.launch and not dispatched and result.status.value=="FAILED":
            self.last_open = None
            with transaction(self.p.db) as db:
                self._settle(db,op,binding,"FAILED")
            return dict(status="FAILED",skill=skill,operation=op,code="launch_not_sent",native=True,result=result.document())
        status = result.status.value
        if plan.disposal and not dispatched and status=="FAILED":
            with transaction(self.p.db) as db:
                self._settle(db,op,binding,status)
            return dict(status=status,skill=skill,operation=op,code="bin_not_sent",native=True,result=result.document())
        if plan.media and not dispatched and status=="FAILED":
            with transaction(self.p.db) as db:
                self._settle(db,op,binding,status)
            return dict(status=status,skill=skill,operation=op,code="media_not_sent",native=True,result=result.document())
        if plan.transfer and plan.transfer.aborted and status=="FAILED":
            # Never translate an A2 failure into a successful dispatch.
            with transaction(self.p.db) as db:
                self._settle(db,op,binding,status)
            return dict(status=status,skill=skill,operation=op,code="copy_cancelled",native=True,result=result.document())
        if skill in ("OPEN_APP","OPEN_TASK_MANAGER"):
            self.last_open = None
        if status=="UNKNOWN" and dispatched and plan.handoff:
            status = "SUBMITTED"
        with transaction(self.p.db) as db:
            if skill=="STOP_RECORDING" and status=="SUCCEEDED":
                try:
                    recording.remember(self.p,self.recorder)
                except (ValueError,OSError):
                    db.execute("UPDATE external SET state='UNKNOWN' WHERE id=?",(op,))
                    return dict(status="UNKNOWN",skill=skill,operation=op,code="recording_changed",native=True)
            self._settle(db,op,binding,status)
        if status=="SUCCEEDED":
            if retain and plan.launch and skill=="OPEN_APP" and self.target is None:
                self.last_open = (plan.launch.code,plan.launch.window)
            elif skill in ("CLOSE_APP","CLOSE_ACTIVE_WINDOW"):
                self.last_open = None
        response,self.response = self.response,None
        if plan.reply is not None:
            response = plan.reply[0] if len(plan.reply)==1 else None
            plan.reply.clear()
        receipt = dict(status=status,skill=skill,operation=op,code=result.code,native=True,
                       result=result.document(),value=response if status=="SUCCEEDED" else None)
        if (self.ergonomic and status=="SUBMITTED"
                and skill in ("OPEN_URL","OPEN_SETTINGS","SEARCH_WEB","SEARCH_YOUTUBE")
                and isinstance(plan.state,str)):
            receipt["target"] = plan.state
        if status=="SUCCEEDED" and (skill in AUDIO or skill in OUTPUT):
            state = plan.state
            if (isinstance(state,list) and len(state)==3
                    and isinstance(state[1],str) and isinstance(state[2],tuple)):
                state = state[0]
            if skill in AUDIO and isinstance(state,(list,tuple)) and len(state)>=1:
                old = state[0]
                if isinstance(old,(list,tuple)) and len(old)==3 and isinstance(old[0],str):
                    receipt["prior_audio"] = {
                        "kind": "volume",
                        "device_id": old[0],
                        "level": round(old[1] * 100),
                        "scalar": old[1],
                        "muted": bool(old[2]),
                    }
            elif skill in OUTPUT and isinstance(state,dict):
                sel = state.get("selection",())
                before = state.get("before",())
                prior_role = None
                if len(sel)>=2 and len(before)>=2:
                    if before[1]==sel[0]:
                        prior_role = "headphones"
                    elif before[1]==sel[1]:
                        prior_role = "speakers"
                receipt["prior_audio"] = {
                    "kind": "output",
                    "output": prior_role,
                    "defaults": list(before),
                }
        media = plan.media or plan.media_action
        if media is not None:
            target = getattr(media,"target","strict")
            receipt["media_domain"] = target
            if status=="SUCCEEDED" and target!="strict":
                sample = getattr(media,"after",None) or getattr(media,"before",None)
                track = getattr(sample,"track",None)
                if track is not None:
                    source_label = (
                        "Браузер" if target=="browser"
                        else "Яндекс Музыка" if is_yandex_music_source(track.source)
                        else "Плеер"
                    )
                    receipt["media_info"] = {
                        "domain": target,
                        "source_label": source_label,
                        "title": getattr(track,"title",""),
                        "artist": getattr(track,"artist",""),
                    }
        return receipt
