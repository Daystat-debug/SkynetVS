"""Built-in App & Game Atlas (260+ entries) and non-blocking background PCAppIndex.

100% offline, Python stdlib only (ZERO child powershell.exe processes).
- Scans Start Menu shortcuts (.lnk MS-SHLLINK binary parser & .url INI),
  Desktop shortcuts (including OneDrive redirection via win32.folder("desktop")),
  Windows Registry (App Paths & Uninstall), common user program folders,
  Riot Games installs/metadata, and Steam libraries across all fixed local drives.
- Strict safety filter rejects uninstallers, installers, crash reporters, scripts,
  documents, network/removable drives, and `applications.PROTECTED` system images.
- Generates Russian phonetic keys and basic case forms for discovered PC apps/games
  outside the built-in Atlas.
- Exposes canonical ergonomic parser `parse_ergonomic_app_command` for `dyn:<key>`.
"""
from __future__ import annotations

import configparser
import ctypes
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat as stat_mod
import struct
import threading
import time
from typing import Any

from ..intents import Intent

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


_PROTECTED_IMAGES: frozenset[str] = frozenset({
    "taskmgr.exe",
    "winlogon.exe",
    "csrss.exe",
    "explorer.exe",
    "update.exe",
    "skynetvs.exe",
    "applicationframehost.exe",
    "shellexperiencehost.exe",
    "systemsettings.exe",
})

_FORBIDDEN_EXTS: frozenset[str] = frozenset({
    ".pdf", ".chm", ".txt", ".html", ".htm", ".url",
    ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".msi", ".msp", ".msc", ".cpl", ".reg", ".inf", ".hlp", ".doc", ".docx",
})

_JUNK_NAME_RE = re.compile(
    r"(?:^|[\s._-])(?:"
    r"unins\w*|uninstall\w*|удалит\w*|деинстал\w*|remove\w*|"
    r"setup\w*|install\w*|установ\w*|инсталл\w*|"
    r"crashreport\w*|crashpad\w*|bugreport\w*|minidump\w*|"
    r"vc_redist\w*|vcredist\w*|dxsetup\w*|redist\w*|directx\w*|"
    r"repair|modify|readme|manual|documentation|license|eula|website|changelog|"
    r"updater|autoupdate|helper|elevat\w*|service|daemon|agent|broker|"
    r"redistributables|dedicated\s+server|proton|steam\s+linux\s+runtime|"
    r"sdk|redist|toolset|diagnostics"
    r")(?:$|[\s._-])",
    re.I,
)

# Generic executable names and multi-game launchers that must not match an Atlas entry by exe basename alone.
_AMBIGUOUS_EXE_NAMES: frozenset[str] = frozenset({
    "launcher.exe",
    "client.exe",
    "editor.exe",
    "game.exe",
    "app.exe",
    "start.exe",
    "main.exe",
    "run.exe",
    "python.exe",
    "pythonw.exe",
    "javaw.exe",
    "java.exe",
    "photo.exe",
    "designer.exe",
    "chrome.exe",
    "firefox.exe",
    "opera.exe",
    "steam.exe",
    "riotclientservices.exe",
    "epicgameslauncher.exe",
    "battle.net.exe",
    "eadesktop.exe",
    "upc.exe",
    "galaxyclient.exe",
})

_LAUNCHER_ATLAS_IDS: frozenset[str] = frozenset({
    "steam",
    "riot_client",
    "epic_games_launcher",
    "battle_net",
    "ea_app",
    "ubisoft_connect",
    "gog_galaxy",
})

_UNSAFE_ARG_RE = re.compile(r"[;&|<>`$\r\n]")
_DYN_KEY_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_DYN_CMD_RE = re.compile(r"^(открой|закрой)\s+приложение\s+dyn:([a-z0-9_]{1,64})$", re.I)

_RESERVED_DYNAMIC_ALIASES: frozenset[str] = frozenset({
    "блокнот", "notepad", "нотпад",
    "калькулятор", "calculator", "calc", "кальк",
    "хром", "chrome", "гугл хром", "google chrome", "браузер",
    "дискорд", "discord", "дс", "дискорда",
    "проводник", "explorer", "file explorer", "файловый менеджер",
    "диспетчер задач", "диспетчер", "taskmgr",
    "музыка", "музыку", "музон",
    "ютуб", "youtube", "гугл", "google", "гитхаб", "github", "gmail", "джимейл",
    "chatgpt", "хабр", "habr", "яндекс", "yandex", "вк", "vk", "вконтакте", "openai",
    "загрузки", "рабочий стол", "документы", "картинки", "фото", "изображения",
    "настройки", "параметры", "система", "звук", "аудио", "сеть", "интернет",
    "вайфай", "блютуз", "экран", "дисплей",
    "окно", "активное окно", "текущее окно", "это окно",
    "корзина", "корзину", "таймер", "напоминания", "погода", "погоду",
    "время", "дата", "число", "обновление", "обновления", "скайнет", "помощник", "помощника",
    "снимки", "скриншоты", "записи", "мои записи", "папку снимков", "папку записей",
})

_LATIN_RE = re.compile(r"[A-Za-z]+")
_TRANSLIT_DIGRAPHS: tuple[tuple[str, str], ...] = (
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
    ("yo", "е"),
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
_TRANSLIT_SINGLE: dict[str, str] = {
    "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф",
    "g": "г", "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л",
    "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р",
    "s": "с", "t": "т", "u": "у", "v": "в", "w": "в", "x": "кс",
    "y": "и", "z": "з",
}


@dataclass(frozen=True)
class AtlasEntry:
    id: str
    title: str
    spoken_ru: str
    kind: str  # "app" | "game"
    aliases: tuple[str, ...]
    exe_names: tuple[str, ...]
    window_images: tuple[str, ...]
    uwp_prefixes: tuple[str, ...] = ()
    steam_appid: int | None = None
    riot_product: str = ""
    from_atlas: bool = True


@dataclass(frozen=True)
class InstalledApp:
    id: str
    title: str
    spoken_ru: str
    kind: str  # "app" | "game"
    exe_path: Path
    launch_args: tuple[str, ...]
    window_images: tuple[str, ...]
    source: str  # "riot" | "steam" | "start_menu" | "desktop" | "registry" | "local_programs"
    priority: int = 50


@dataclass(frozen=True)
class AppResolution:
    key: str
    entry: AtlasEntry
    installed: InstalledApp | None


@dataclass(frozen=True)
class AppIndexSnapshot:
    entries: dict[str, AtlasEntry]
    installed: dict[str, InstalledApp]
    alias_to_id: dict[str, str]
    image_to_entry: dict[str, AtlasEntry]
    scan_ms: float
    scanned_at: float
    atlas_count: int
    installed_count: int
    dynamic_pc_count: int


def _norm_alias(text: str) -> str:
    s = str(text or "").lower().replace("ё", "е")
    s = re.sub(r"[^a-zа-я0-9+\- ]+", " ", s)
    return " ".join(s.split()).strip(" -")


def transliterate_to_ru(text: str) -> str:
    """Transliterate ASCII Latin tokens to Cyrillic (guaranteed 0 ASCII Latin letters)."""
    s = str(text or "").strip()
    if not s:
        return "Приложение"
    if not _LATIN_RE.search(s):
        return s

    def _conv(match: re.Match[str]) -> str:
        tok = match.group(0)
        low = tok.lower()
        out: list[str] = []
        i = 0
        n = len(low)
        while i < n:
            matched = False
            for src, dst in _TRANSLIT_DIGRAPHS:
                if low.startswith(src, i):
                    out.append(dst)
                    i += len(src)
                    matched = True
                    break
            if matched:
                continue
            ch = low[i]
            if ch == "c" and i + 1 < n and low[i + 1] in ("e", "i", "y"):
                out.append("с")
            else:
                out.append(_TRANSLIT_SINGLE.get(ch, ""))
            i += 1
        res = "".join(out)
        if res and tok[0].isupper():
            res = res[0].upper() + res[1:]
        return res

    return _LATIN_RE.sub(_conv, s)


def generate_russian_phonetic_aliases(title: str) -> list[str]:
    """Generate normalized Russian phonetic keys and basic accusative/genitive forms for a PC app/game."""
    cleaned = re.sub(r"\((?:x64|x86|64-?bit|32-?bit|win64|win32)\)", " ", title, flags=re.I)
    cleaned = re.sub(r"\b(?:64-?bit|32-?bit|x64|x86|v\d+(?:\.\d+)*)\b", " ", cleaned, flags=re.I)
    cleaned = " ".join(cleaned.split()).strip(" -–—")
    if not cleaned:
        return []

    raw_forms: set[str] = set()
    base_norm = _norm_alias(cleaned)
    if base_norm:
        raw_forms.add(base_norm)

    ru = _norm_alias(transliterate_to_ru(cleaned))
    if ru:
        raw_forms.add(ru)

    # Also strip trailing generic suffixes for shorter spoken recall
    short = re.sub(r"\b(?:desktop|launcher|client|app|edition|remastered|studio|viewer|player)\b", " ", cleaned, flags=re.I)
    short_ru = _norm_alias(transliterate_to_ru(short))
    if short_ru and len(short_ru) >= 3:
        raw_forms.add(short_ru)

    # Add basic Russian accusative/genitive case forms for single/multi-word Russian names
    out: set[str] = set(raw_forms)
    for form in list(raw_forms):
        words = form.split()
        if not words or len(words) > 4:
            continue
        last = words[-1]
        if len(last) >= 4 and re.fullmatch(r"[а-я]+", last):
            prefix = " ".join(words[:-1])
            join = (lambda w: f"{prefix} {w}" if prefix else w)
            if last.endswith("а"):
                out.add(join(last[:-1] + "у"))
                gen_end = "и" if len(last) >= 2 and last[-2] in "гкхжшчщ" else "ы"
                out.add(join(last[:-1] + gen_end))
            elif last.endswith("я"):
                out.add(join(last[:-1] + "ю"))
                out.add(join(last[:-1] + "и"))
            elif last[-1] not in "аеиоуыэюяьй":
                out.add(join(last + "а"))
    return sorted(a for a in out if len(a) >= 2 and a not in _RESERVED_DYNAMIC_ALIASES)


def _load_atlas_entries() -> tuple[AtlasEntry, ...]:
    data_path = Path(__file__).with_name("app_atlas_data.json")
    raw = json.loads(data_path.read_text(encoding="utf-8"))
    out: list[AtlasEntry] = []
    for row in raw.get("entries", ()):
        entry_id = str(row["id"]).strip()
        title = str(row["title"]).strip()
        spoken_ru = str(row["spoken_ru"]).strip()
        kind = str(row.get("kind") or "app")
        aliases = tuple(_norm_alias(a) for a in row.get("aliases", ()) if _norm_alias(a))
        exe_names = tuple(str(e).strip().lower() for e in row.get("exe_names", ()) if str(e).strip())
        win_imgs = tuple(str(e).strip().lower() for e in row.get("window_images", ()) if str(e).strip())
        uwp = tuple(str(u).strip() for u in row.get("uwp_prefixes", ()) if str(u).strip())
        steam_id = int(row["steam_appid"]) if row.get("steam_appid") is not None else None
        riot_prod = str(row.get("riot_product") or "").strip().lower()
        out.append(
            AtlasEntry(
                id=entry_id,
                title=title,
                spoken_ru=spoken_ru,
                kind=kind,
                aliases=aliases,
                exe_names=exe_names,
                window_images=win_imgs or exe_names,
                uwp_prefixes=uwp,
                steam_appid=steam_id,
                riot_product=riot_prod,
                from_atlas=True,
            )
        )
    return tuple(out)


_ATLAS_ENTRIES: tuple[AtlasEntry, ...] | None = None
_ATLAS_LOCK = threading.Lock()


def get_atlas_entries() -> tuple[AtlasEntry, ...]:
    global _ATLAS_ENTRIES
    if _ATLAS_ENTRIES is None:
        with _ATLAS_LOCK:
            if _ATLAS_ENTRIES is None:
                _ATLAS_ENTRIES = _load_atlas_entries()
    return _ATLAS_ENTRIES


# ---------------------------------------------------------------------------
# Pure-stdlib Drive / Security / .lnk / .url helpers (ZERO child processes)
# ---------------------------------------------------------------------------

_DRIVE_TYPE_CACHE: dict[str, int] = {}
_KERNEL32 = None


def _get_drive_type(anchor: str) -> int:
    key = anchor.upper()
    cached = _DRIVE_TYPE_CACHE.get(key)
    if cached is not None:
        return cached
    global _KERNEL32
    try:
        if _KERNEL32 is None:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetDriveTypeW.argtypes = (ctypes.c_wchar_p,)
            k32.GetDriveTypeW.restype = ctypes.c_uint
            _KERNEL32 = k32
        dtype = int(_KERNEL32.GetDriveTypeW(key))
    except Exception:
        dtype = 0
    _DRIVE_TYPE_CACHE[key] = dtype
    return dtype


def _fixed_drives() -> list[str]:
    drives: list[str] = []
    try:
        global _KERNEL32
        if _KERNEL32 is None:
            _get_drive_type("C:\\")
        mask = int(_KERNEL32.GetLogicalDrives())
        for bit in range(26):
            if mask & (1 << bit):
                root = f"{chr(ord('A') + bit)}:\\"
                if _get_drive_type(root) == 3:
                    drives.append(root)
    except Exception:
        if os.path.isdir("C:\\"):
            drives.append("C:\\")
    return drives


def _safe_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _is_junk_text(text: str) -> bool:
    return bool(_JUNK_NAME_RE.search(str(text or "")))


def _is_safe_exe_path(raw_path: str | Path) -> Path | None:
    if not raw_path:
        return None
    s = os.path.expandvars(str(raw_path).strip().strip('"').strip("'"))
    if not s or not s.isprintable() or len(s) > 320:
        return None
    # Strip trailing icon index like ",0"
    if "," in s and not s.lower().endswith(".exe"):
        head = s.split(",", 1)[0].strip().strip('"')
        if head.lower().endswith(".exe"):
            s = head
    if not s.lower().endswith(".exe"):
        return None
    if len(s) < 7 or s[1] != ":" or not s[0].isalpha():
        return None
    if _get_drive_type(s[:2] + "\\") != 3:
        return None
    base_name = os.path.basename(s)
    name_l = base_name.lower()
    if name_l in _PROTECTED_IMAGES or _is_junk_text(name_l[:-4]):
        return None
    try:
        st = os.lstat(s)
        if not stat_mod.S_ISREG(st.st_mode):
            return None
        if getattr(st, "st_file_attributes", 0) & 1024:
            return None
    except OSError:
        return None
    return Path(s)


def _sanitize_launch_args(args_str: str) -> tuple[str, ...]:
    s = str(args_str or "").strip()
    if not s or len(s) > 320 or not s.isprintable() or _UNSAFE_ARG_RE.search(s):
        return ()
    try:
        parts = shlex.split(s, posix=False)
    except ValueError:
        return ()
    cleaned: list[str] = []
    for part in parts:
        tok = part.strip('"')
        if not tok or len(tok) > 160 or ".." in tok or _UNSAFE_ARG_RE.search(tok):
            return ()
        cleaned.append(tok)
    if len(cleaned) > 8:
        return ()
    return tuple(cleaned)


def _read_cstr_mbcs(buf: bytes, off: int) -> str:
    if off < 0 or off >= len(buf):
        return ""
    end = buf.find(b"\x00", off)
    if end < 0:
        end = len(buf)
    try:
        return buf[off:end].decode("mbcs", errors="replace")
    except LookupError:
        return buf[off:end].decode("cp1251", errors="replace")


def _read_cstr_utf16(buf: bytes, off: int) -> str:
    if off < 0 or off >= len(buf):
        return ""
    pos = off
    n = len(buf)
    while pos + 1 < n:
        if buf[pos] == 0 and buf[pos + 1] == 0:
            break
        pos += 2
    return buf[off:pos].decode("utf-16-le", errors="replace")


def parse_lnk_shortcut(path: Path) -> tuple[str, str]:
    """Compact MS-SHLLINK binary parser using stdlib struct (no PowerShell / COM).

    Returns `(target_path, arguments)` strings (empty if unavailable).
    """
    try:
        with open(path, "rb") as fh:
            data = fh.read(65536)
    except OSError:
        return ("", "")

    if len(data) < 76:
        return ("", "")
    hdr_size = struct.unpack_from("<I", data, 0)[0]
    if hdr_size != 0x4C:
        return ("", "")
    if data[4:20] != b"\x01\x14\x02\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46":
        return ("", "")

    flags = struct.unpack_from("<I", data, 20)[0]
    pos = 76
    n = len(data)

    # 1. Skip LinkTargetIDList
    if flags & 0x01:
        if pos + 2 > n:
            return ("", "")
        id_size = struct.unpack_from("<H", data, pos)[0]
        pos += 2 + id_size
        if pos > n:
            return ("", "")

    target_path = ""

    # 2. Parse LinkInfo
    if flags & 0x02:
        if pos + 4 > n:
            return ("", "")
        li_size = struct.unpack_from("<I", data, pos)[0]
        if li_size >= 28 and pos + li_size <= n:
            li_hdr_size = struct.unpack_from("<I", data, pos + 4)[0]
            li_flags = struct.unpack_from("<I", data, pos + 8)[0]
            if li_flags & 0x01:
                if li_hdr_size >= 0x24 and pos + 36 <= n:
                    u_base = struct.unpack_from("<I", data, pos + 28)[0]
                    u_suf = struct.unpack_from("<I", data, pos + 32)[0]
                    if u_base:
                        base_s = _read_cstr_utf16(data, pos + u_base)
                        suf_s = _read_cstr_utf16(data, pos + u_suf) if u_suf else ""
                        target_path = (base_s + suf_s).strip()
                if not target_path:
                    a_base = struct.unpack_from("<I", data, pos + 16)[0]
                    a_suf = struct.unpack_from("<I", data, pos + 24)[0]
                    if a_base:
                        base_s = _read_cstr_mbcs(data, pos + a_base)
                        suf_s = _read_cstr_mbcs(data, pos + a_suf) if a_suf else ""
                        target_path = (base_s + suf_s).strip()
        pos += max(4, li_size)
        if pos > n:
            return (target_path, "")

    # 3. Parse StringData
    is_unicode = bool(flags & 0x80)
    rel_path = ""
    args_str = ""
    icon_loc = ""
    for bit, slot in ((0x04, "name"), (0x08, "rel"), (0x10, "work"), (0x20, "args"), (0x40, "icon")):
        if not (flags & bit):
            continue
        if pos + 2 > n:
            break
        cch = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        byte_len = cch * 2 if is_unicode else cch
        if pos + byte_len > n:
            break
        chunk = data[pos:pos + byte_len]
        pos += byte_len
        try:
            val = chunk.decode("utf-16-le", errors="replace") if is_unicode else chunk.decode("mbcs", errors="replace")
        except LookupError:
            val = chunk.decode("cp1251", errors="replace")
        if slot == "rel":
            rel_path = val.strip()
        elif slot == "args":
            args_str = val.strip()
        elif slot == "icon":
            icon_loc = val.strip()

    # 4. Parse ExtraData for EnvironmentVariableDataBlock (0xA0000001)
    env_target = ""
    while pos + 8 <= n:
        blk_size = struct.unpack_from("<I", data, pos)[0]
        if blk_size < 4 or pos + blk_size > n:
            break
        blk_sig = struct.unpack_from("<I", data, pos + 4)[0]
        if blk_sig == 0xA0000001 and blk_size >= 788:
            u_env = _read_cstr_utf16(data, pos + 268).strip()
            a_env = _read_cstr_mbcs(data, pos + 8).strip()
            cand = u_env or a_env
            if cand:
                env_target = os.path.expandvars(cand)
        pos += blk_size

    if env_target and env_target.lower().endswith(".exe") and _safe_is_file(Path(env_target)):
        target_path = env_target
    elif not target_path and rel_path:
        try:
            cand_rel = (path.parent / rel_path).resolve()
            target_path = str(cand_rel)
        except OSError:
            pass
    if not target_path and icon_loc and icon_loc.lower().endswith(".exe"):
        target_path = os.path.expandvars(icon_loc)

    return (target_path, args_str)


def _resolve_squirrel_update(exe_path: Path, args_str: str) -> Path | None:
    """Resolve Electron/Squirrel `Update.exe --processStart App.exe` to its real local GUI .exe."""
    if exe_path.name.lower() != "update.exe":
        return None
    m = re.search(r"--processStart\s+\"?([^\"\s]+\.exe)\"?", args_str, re.I)
    if not m:
        return None
    target_exe = m.group(1)
    parent = exe_path.parent
    try:
        candidates = sorted(parent.glob(f"app-*/{target_exe}"), reverse=True)
        for cand in candidates:
            safe = _is_safe_exe_path(cand)
            if safe is not None:
                return safe
    except OSError:
        pass
    return None


def parse_url_shortcut(path: Path) -> tuple[int | None, str]:
    """Parse Windows .url shortcut; returns (steam_appid_or_none, icon_exe_or_empty)."""
    try:
        if path.stat().st_size > 16384:
            return (None, "")
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return (None, "")
    cfg = configparser.ConfigParser(interpolation=None)
    try:
        cfg.read_string(text)
    except configparser.Error:
        return (None, "")
    if "InternetShortcut" not in cfg:
        return (None, "")
    sec = cfg["InternetShortcut"]
    url = str(sec.get("URL") or "").strip()
    icon = str(sec.get("IconFile") or "").strip()
    m = re.match(r"^steam://rungameid/(\d+)$", url, re.I)
    if m:
        return (int(m.group(1)), icon)
    return (None, "")


# ---------------------------------------------------------------------------
# Fast Non-Blocking PCAppIndex
# ---------------------------------------------------------------------------

class PCAppIndex:
    """Thread-safe, lock-free-snapshot index of built-in Atlas + live installed PC apps/games."""

    REFRESH_COOLDOWN_S = 60.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snapshot: AppIndexSnapshot | None = None
        self._scanning = False
        self._last_scan_started = 0.0
        self._scan_done_evt = threading.Event()

    def ensure_background_scan(self, *, force: bool = False) -> None:
        with self._lock:
            now_m = time.monotonic()
            if self._scanning:
                return
            if not force and self._snapshot is not None:
                if (now_m - self._last_scan_started) < self.REFRESH_COOLDOWN_S:
                    return
            self._scanning = True
            self._last_scan_started = now_m
            self._scan_done_evt.clear()
            t = threading.Thread(target=self._run_scan_thread, name="SkynetPCAppScan", daemon=True)
            t.start()

    def _run_scan_thread(self) -> None:
        try:
            snap = self._build_snapshot()
            with self._lock:
                self._snapshot = snap
        except Exception:
            with self._lock:
                if self._snapshot is None:
                    self._snapshot = self._atlas_only_snapshot()
        finally:
            with self._lock:
                self._scanning = False
                self._scan_done_evt.set()

    def snapshot(self, *, wait_s: float = 0.45) -> AppIndexSnapshot:
        snap = self._snapshot
        if snap is not None:
            return snap
        self.ensure_background_scan()
        self._scan_done_evt.wait(timeout=max(0.05, float(wait_s)))
        snap = self._snapshot
        if snap is not None:
            return snap
        # Synchronous fallback if background thread has not posted yet
        built = self._build_snapshot()
        with self._lock:
            self._snapshot = built
        return built

    def refresh_sync(self) -> AppIndexSnapshot:
        built = self._build_snapshot()
        with self._lock:
            self._snapshot = built
            self._last_scan_started = time.monotonic()
            self._scan_done_evt.set()
        return built

    def _atlas_only_snapshot(self) -> AppIndexSnapshot:
        atlas = get_atlas_entries()
        entries = {e.id: e for e in atlas}
        alias_to_id: dict[str, str] = {}
        image_to_entry: dict[str, AtlasEntry] = {}
        for e in atlas:
            for a in e.aliases:
                alias_to_id.setdefault(a, e.id)
        for kind_pass in ("app", "game"):
            for e in atlas:
                if e.kind != kind_pass:
                    continue
                for img in e.window_images:
                    if img not in _AMBIGUOUS_EXE_NAMES:
                        image_to_entry.setdefault(img, e)
        return AppIndexSnapshot(
            entries=entries,
            installed={},
            alias_to_id=alias_to_id,
            image_to_entry=image_to_entry,
            scan_ms=0.0,
            scanned_at=time.monotonic(),
            atlas_count=len(atlas),
            installed_count=0,
            dynamic_pc_count=0,
        )

    def _build_snapshot(self) -> AppIndexSnapshot:
        t0 = time.perf_counter()
        atlas = get_atlas_entries()

        entries: dict[str, AtlasEntry] = {e.id: e for e in atlas}
        alias_to_id: dict[str, str] = {}
        exe_to_atlas_id: dict[str, str] = {}
        steam_to_atlas_id: dict[int, str] = {}
        riot_to_atlas_id: dict[str, str] = {}
        image_to_entry: dict[str, AtlasEntry] = {}

        # Count how many atlas entries claim each exe_name (only unambiguous ones match by exe alone)
        exe_counts: dict[str, int] = {}
        for e in atlas:
            for a in e.aliases:
                alias_to_id[a] = e.id
            title_norm = _norm_alias(e.title)
            if title_norm and title_norm not in _RESERVED_DYNAMIC_ALIASES:
                alias_to_id.setdefault(title_norm, e.id)
            if e.steam_appid is not None:
                steam_to_atlas_id[e.steam_appid] = e.id
            if e.riot_product:
                riot_to_atlas_id[e.riot_product] = e.id
            for exe in e.exe_names:
                exe_counts[exe] = exe_counts.get(exe, 0) + 1

        for kind_pass in ("app", "game"):
            for e in atlas:
                if e.kind != kind_pass:
                    continue
                for img in e.window_images:
                    if img not in _AMBIGUOUS_EXE_NAMES:
                        image_to_entry.setdefault(img, e)

        for e in atlas:
            for exe in e.exe_names:
                if exe_counts.get(exe) == 1 and exe not in _AMBIGUOUS_EXE_NAMES:
                    exe_to_atlas_id[exe] = e.id

        installed: dict[str, InstalledApp] = {}
        dynamic_pc_count = 0

        def _register_installed(
            *,
            entry_id: str | None,
            display_name: str,
            exe_path: Path,
            launch_args: tuple[str, ...],
            extra_images: tuple[str, ...],
            source: str,
            priority: int,
            kind_hint: str = "app",
        ) -> None:
            nonlocal dynamic_pc_count
            eid = entry_id
            if eid is None:
                norm_name = _norm_alias(display_name)
                if norm_name in alias_to_id:
                    cand_eid = alias_to_id[norm_name]
                    if not (launch_args and cand_eid in _LAUNCHER_ATLAS_IDS):
                        eid = cand_eid
                else:
                    ru_name = _norm_alias(transliterate_to_ru(display_name))
                    if ru_name in alias_to_id:
                        cand_eid = alias_to_id[ru_name]
                        if not (launch_args and cand_eid in _LAUNCHER_ATLAS_IDS):
                            eid = cand_eid
            if eid is None and not launch_args:
                exe_l = exe_path.name.lower()
                if exe_l in exe_to_atlas_id:
                    eid = exe_to_atlas_id[exe_l]

            if eid is not None and eid in entries:
                ent = entries[eid]
                imgs = tuple(dict.fromkeys((*ent.window_images, exe_path.name.lower(), *(i.lower() for i in extra_images))))
                imgs = tuple(i for i in imgs if i not in _PROTECTED_IMAGES)
                prev = installed.get(eid)
                if prev is None or priority < prev.priority:
                    installed[eid] = InstalledApp(
                        id=eid,
                        title=ent.title,
                        spoken_ru=ent.spoken_ru,
                        kind=ent.kind,
                        exe_path=exe_path,
                        launch_args=launch_args,
                        window_images=imgs or (exe_path.name.lower(),),
                        source=source,
                        priority=priority,
                    )
                return

            # Dynamic PC app/game outside built-in Atlas
            clean_title = " ".join(str(display_name or exe_path.stem).split()).strip()
            if not clean_title or len(clean_title) < 2 or len(clean_title) > 80 or _is_junk_text(clean_title):
                return
            aliases = generate_russian_phonetic_aliases(clean_title)
            if not aliases:
                return
            slug_base = re.sub(r"[^a-z0-9]+", "_", clean_title.lower()).strip("_")[:28]
            args_sig = " ".join(launch_args) if launch_args else ""
            h6 = hashlib.sha256(f"{clean_title.lower()}|{exe_path.name.lower()}|{args_sig}".encode("utf-8")).hexdigest()[:6]
            dyn_id = f"custom_{slug_base}_{h6}" if slug_base else f"custom_{h6}"
            if dyn_id in entries:
                prev = installed.get(dyn_id)
                if prev is not None and prev.priority <= priority:
                    return
            spoken = transliterate_to_ru(clean_title)
            imgs = tuple(dict.fromkeys((exe_path.name.lower(), *(i.lower() for i in extra_images))))
            imgs = tuple(i for i in imgs if i not in _PROTECTED_IMAGES)
            ent = AtlasEntry(
                id=dyn_id,
                title=clean_title,
                spoken_ru=spoken,
                kind=kind_hint,
                aliases=tuple(aliases),
                exe_names=(exe_path.name.lower(),),
                window_images=imgs or (exe_path.name.lower(),),
                from_atlas=False,
            )
            entries[dyn_id] = ent
            for a in ent.aliases:
                alias_to_id.setdefault(a, dyn_id)
            if exe_path.name.lower() not in _AMBIGUOUS_EXE_NAMES:
                image_to_entry.setdefault(exe_path.name.lower(), ent)
            installed[dyn_id] = InstalledApp(
                id=dyn_id,
                title=clean_title,
                spoken_ru=spoken,
                kind=kind_hint,
                exe_path=exe_path,
                launch_args=launch_args,
                window_images=ent.window_images,
                source=source,
                priority=priority,
            )
            dynamic_pc_count += 1

        # Source 5: Riot Games (%ProgramData%\Riot Games + <drive>:\Riot Games)
        self._scan_riot_games(riot_to_atlas_id, _register_installed)

        # Source 6: Steam libraries across all fixed local drives
        steam_exe = self._scan_steam_libraries(steam_to_atlas_id, _register_installed)

        # Source 1 & 2: Start Menu & Desktop (.lnk and .url)
        self._scan_shortcut_roots(steam_exe, steam_to_atlas_id, _register_installed)

        # Source 3: Registry (App Paths + Uninstall)
        self._scan_registry(_register_installed)

        # Source 4: Common user program directories & built-in safe Windows GUI tools
        self._scan_common_user_dirs(_register_installed)

        scan_ms = (time.perf_counter() - t0) * 1000.0
        return AppIndexSnapshot(
            entries=entries,
            installed=installed,
            alias_to_id=alias_to_id,
            image_to_entry=image_to_entry,
            scan_ms=round(scan_ms, 2),
            scanned_at=time.monotonic(),
            atlas_count=len(atlas),
            installed_count=len(installed),
            dynamic_pc_count=dynamic_pc_count,
        )

    def _scan_riot_games(self, riot_to_atlas_id: dict[str, str], register) -> None:
        prog_data = os.environ.get("ProgramData") or r"C:\ProgramData"
        riot_pd = Path(prog_data) / "Riot Games"
        rc_exe: Path | None = None

        installs_json = riot_pd / "RiotClientInstalls.json"
        if _safe_is_file(installs_json):
            try:
                doc = json.loads(installs_json.read_text(encoding="utf-8", errors="replace"))
                for key in ("rc_live", "rc_default", "rc_beta"):
                    cand = _is_safe_exe_path(doc.get(key) or "")
                    if cand is not None:
                        rc_exe = cand
                        break
                if rc_exe is None and isinstance(doc.get("associated_client"), dict):
                    for val in doc["associated_client"].values():
                        cand = _is_safe_exe_path(val or "")
                        if cand is not None:
                            rc_exe = cand
                            break
            except Exception:
                pass

        if rc_exe is None:
            for drv in _fixed_drives():
                cand = _is_safe_exe_path(Path(drv) / "Riot Games" / "Riot Client" / "RiotClientServices.exe")
                if cand is not None:
                    rc_exe = cand
                    break

        if rc_exe is None:
            return

        # Register Riot Client itself
        register(
            entry_id="riot_client",
            display_name="Riot Client",
            exe_path=rc_exe,
            launch_args=(),
            extra_images=("riotclientux.exe", "riotclientservices.exe", "riotclientelectron.exe", "riot client.exe"),
            source="riot",
            priority=10,
            kind_hint="app",
        )

        # Discover actually installed Riot products from Metadata/*.live & <drive>:\Riot Games\*
        found_products: set[str] = set()
        meta_dir = riot_pd / "Metadata"
        if _safe_is_dir(meta_dir):
            try:
                for child in meta_dir.iterdir():
                    if _safe_is_dir(child) and child.name.lower().endswith(".live"):
                        prod = child.name[:-5].lower()
                        if re.fullmatch(r"[a-z0-9_]+", prod):
                            found_products.add(prod)
            except OSError:
                pass

        folder_to_product = {
            "league of legends": "league_of_legends",
            "valorant": "valorant",
            "lor": "bacon",
            "legends of runeterra": "bacon",
        }
        for drv in _fixed_drives():
            rg_root = Path(drv) / "Riot Games"
            if not _safe_is_dir(rg_root):
                continue
            try:
                for child in rg_root.iterdir():
                    if not _safe_is_dir(child):
                        continue
                    prod = folder_to_product.get(child.name.lower())
                    if prod:
                        # Verify product folder is not an empty leftover
                        if any(child.iterdir()):
                            found_products.add(prod)
            except OSError:
                continue

        for prod in sorted(found_products):
            aid = riot_to_atlas_id.get(prod)
            if aid:
                register(
                    entry_id=aid,
                    display_name=prod,
                    exe_path=rc_exe,
                    launch_args=(f"--launch-product={prod}", "--launch-patchline=live"),
                    extra_images=("riotclientux.exe", "riotclientservices.exe", "riotclientelectron.exe", "riot client.exe"),
                    source="riot",
                    priority=5,
                    kind_hint="game",
                )

    def _scan_steam_libraries(self, steam_to_atlas_id: dict[int, str], register) -> Path | None:
        steam_dir: Path | None = None
        if winreg is not None:
            for hive, sub, valname in (
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            ):
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        val, _ = winreg.QueryValueEx(k, valname)
                        if isinstance(val, str) and val.strip():
                            p = Path(val.strip().replace("/", "\\"))
                            if p.suffix.lower() == ".exe":
                                p = p.parent
                            if _safe_is_dir(p):
                                steam_dir = p
                                break
                except OSError:
                    continue

        if steam_dir is None:
            return None
        steam_exe = _is_safe_exe_path(steam_dir / "steam.exe")
        if steam_exe is None:
            return None

        register(
            entry_id="steam",
            display_name="Steam",
            exe_path=steam_exe,
            launch_args=(),
            extra_images=("steam.exe", "steamwebhelper.exe"),
            source="steam",
            priority=10,
            kind_hint="app",
        )

        lib_roots: list[Path] = [steam_dir]
        vdf_path = steam_dir / "steamapps" / "libraryfolders.vdf"
        if _safe_is_file(vdf_path):
            try:
                vdf_txt = vdf_path.read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r'"path"\s+"([^"]+)"', vdf_txt):
                    raw_lib = m.group(1).replace("\\\\", "\\")
                    lp = Path(raw_lib)
                    if lp.is_absolute() and _get_drive_type(lp.anchor) == 3 and _safe_is_dir(lp):
                        if lp not in lib_roots:
                            lib_roots.append(lp)
            except OSError:
                pass

        for lib in lib_roots:
            steamapps = lib / "steamapps"
            if not _safe_is_dir(steamapps):
                continue
            try:
                entries_iter = list(steamapps.iterdir())
            except OSError:
                continue
            for acf in entries_iter:
                name_l = acf.name.lower()
                if not (name_l.startswith("appmanifest_") and name_l.endswith(".acf")):
                    continue
                try:
                    if acf.stat().st_size > 65536:
                        continue
                    txt = acf.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                m_id = re.search(r'"appid"\s+"(\d+)"', txt)
                m_name = re.search(r'"name"\s+"([^"]+)"', txt)
                if not m_id or not m_name:
                    continue
                appid = int(m_id.group(1))
                game_name = m_name.group(1).strip()
                if appid == 228980 or not game_name or _is_junk_text(game_name):
                    continue
                extra_imgs: list[str] = ["steam.exe", "steamwebhelper.exe"]
                m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt)
                if m_dir:
                    gdir = steamapps / "common" / m_dir.group(1)
                    if _safe_is_dir(gdir):
                        try:
                            for child in gdir.iterdir():
                                if child.suffix.lower() == ".exe" and not _is_junk_text(child.stem):
                                    extra_imgs.append(child.name.lower())
                        except OSError:
                            pass
                aid = steam_to_atlas_id.get(appid)
                register(
                    entry_id=aid,
                    display_name=game_name,
                    exe_path=steam_exe,
                    launch_args=("-applaunch", str(appid)),
                    extra_images=tuple(extra_imgs),
                    source="steam",
                    priority=8,
                    kind_hint="game",
                )
        return steam_exe

    def _scan_shortcut_roots(
        self,
        steam_exe: Path | None,
        steam_to_atlas_id: dict[int, str],
        register,
    ) -> None:
        roots: list[tuple[Path, str, int, int]] = []
        prog_data = os.environ.get("ProgramData")
        if prog_data:
            roots.append((Path(prog_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs", "start_menu", 20, 4))
        appdata = os.environ.get("APPDATA")
        if appdata:
            roots.append((Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs", "start_menu", 18, 4))
            ql = Path(appdata) / "Microsoft" / "Internet Explorer" / "Quick Launch"
            roots.append((ql / "User Pinned" / "TaskBar", "pinned_taskbar", 16, 1))
            roots.append((ql / "User Pinned" / "StartMenu", "pinned_startmenu", 17, 1))
            roots.append((ql / "User Pinned" / "ImplicitAppShortcuts", "pinned_implicit", 19, 2))
            roots.append((ql, "quick_launch", 21, 1))

        # Desktop via win32.folder("desktop") to handle OneDrive redirection cleanly
        desktop_dir: Path | None = None
        try:
            from .. import win32 as _win
            desktop_dir = Path(_win.folder("desktop"))
        except Exception:
            cand = Path.home() / "Desktop"
            if _safe_is_dir(cand):
                desktop_dir = cand
        if desktop_dir is not None and _safe_is_dir(desktop_dir):
            roots.append((desktop_dir, "desktop", 22, 1))
        public_dir = os.environ.get("PUBLIC")
        if public_dir:
            pub_desk = Path(public_dir) / "Desktop"
            if _safe_is_dir(pub_desk):
                roots.append((pub_desk, "desktop", 24, 1))

        for root_dir, src_tag, prio, max_depth in roots:
            if not _safe_is_dir(root_dir):
                continue
            base_depth = len(root_dir.parts)
            try:
                for parent, dirs, files in os.walk(root_dir):
                    p_parent = Path(parent)
                    cur_depth = len(p_parent.parts) - base_depth
                    if cur_depth >= max_depth:
                        dirs[:] = []
                    else:
                        dirs[:] = [d for d in dirs if not _is_junk_text(d)]
                    for fname in files:
                        low = fname.lower()
                        if not (low.endswith(".lnk") or low.endswith(".url")):
                            continue
                        stem = Path(fname).stem
                        if _is_junk_text(stem):
                            continue
                        fpath = p_parent / fname
                        if low.endswith(".lnk"):
                            t_path, t_args = parse_lnk_shortcut(fpath)
                            if not t_path:
                                continue
                            raw_p = Path(os.path.expandvars(t_path.strip().strip('"')))
                            if raw_p.name.lower() == "update.exe":
                                real_exe = _resolve_squirrel_update(raw_p, t_args)
                                if real_exe is None:
                                    continue
                                register(
                                    entry_id=None,
                                    display_name=stem,
                                    exe_path=real_exe,
                                    launch_args=(),
                                    extra_images=(),
                                    source=src_tag,
                                    priority=prio,
                                )
                                continue
                            safe_exe = _is_safe_exe_path(raw_p)
                            if safe_exe is None:
                                continue
                            safe_args = _sanitize_launch_args(t_args)
                            # Skip shortcuts to browsers/steam with bare URL arguments that aren't app launches
                            register(
                                entry_id=None,
                                display_name=stem,
                                exe_path=safe_exe,
                                launch_args=safe_args,
                                extra_images=(),
                                source=src_tag,
                                priority=prio,
                            )
                        elif low.endswith(".url") and steam_exe is not None:
                            appid, icon_path = parse_url_shortcut(fpath)
                            if appid is not None:
                                extra_imgs = ("steam.exe", "steamwebhelper.exe")
                                if icon_path and icon_path.lower().endswith(".exe"):
                                    extra_imgs = (Path(icon_path).name.lower(), "steam.exe", "steamwebhelper.exe")
                                register(
                                    entry_id=steam_to_atlas_id.get(appid),
                                    display_name=stem,
                                    exe_path=steam_exe,
                                    launch_args=("-applaunch", str(appid)),
                                    extra_images=extra_imgs,
                                    source=src_tag,
                                    priority=prio + 2,
                                    kind_hint="game",
                                )
            except OSError:
                continue

    def _scan_registry(self, register) -> None:
        if winreg is None:
            return
        # 3a. App Paths (HKCU + HKLM)
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
            try:
                with winreg.OpenKey(hive, sub) as root_k:
                    count = winreg.QueryInfoKey(root_k)[0]
                    for idx in range(count):
                        try:
                            exe_key = winreg.EnumKey(root_k, idx)
                            if not exe_key.lower().endswith(".exe") or _is_junk_text(exe_key):
                                continue
                            with winreg.OpenKey(root_k, exe_key) as item_k:
                                val, _ = winreg.QueryValueEx(item_k, "")
                                safe = _is_safe_exe_path(val)
                                if safe is not None:
                                    register(
                                        entry_id=None,
                                        display_name=Path(exe_key).stem,
                                        exe_path=safe,
                                        launch_args=(),
                                        extra_images=(),
                                        source="registry",
                                        priority=30,
                                    )
                        except OSError:
                            continue
            except OSError:
                continue

        # 3b. Uninstall entries (HKCU + HKLM + WOW6432Node)
        uninstall_roots = (
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        )
        for hive, sub in uninstall_roots:
            try:
                with winreg.OpenKey(hive, sub) as root_k:
                    count = winreg.QueryInfoKey(root_k)[0]
                    for idx in range(count):
                        try:
                            sk_name = winreg.EnumKey(root_k, idx)
                            with winreg.OpenKey(root_k, sk_name) as item_k:
                                try:
                                    disp, _ = winreg.QueryValueEx(item_k, "DisplayName")
                                except OSError:
                                    continue
                                if not isinstance(disp, str) or not disp.strip() or _is_junk_text(disp):
                                    continue
                                try:
                                    sys_comp, _ = winreg.QueryValueEx(item_k, "SystemComponent")
                                    if sys_comp == 1:
                                        continue
                                except OSError:
                                    pass
                                safe_exe: Path | None = None
                                try:
                                    icon_val, _ = winreg.QueryValueEx(item_k, "DisplayIcon")
                                    if isinstance(icon_val, str) and icon_val.strip():
                                        safe_exe = _is_safe_exe_path(icon_val)
                                except OSError:
                                    pass
                                if safe_exe is None:
                                    try:
                                        loc, _ = winreg.QueryValueEx(item_k, "InstallLocation")
                                        if isinstance(loc, str) and loc.strip():
                                            loc_p = Path(os.path.expandvars(loc.strip().strip('"')))
                                            if _safe_is_dir(loc_p) and _get_drive_type(loc_p.anchor) == 3:
                                                # Fast top-level check only (no deep walk!)
                                                norm_disp = _norm_alias(disp)
                                                for ch in loc_p.iterdir():
                                                    if ch.suffix.lower() == ".exe":
                                                        stem_n = _norm_alias(ch.stem)
                                                        if stem_n and (stem_n in norm_disp or norm_disp in stem_n):
                                                            cand = _is_safe_exe_path(ch)
                                                            if cand is not None:
                                                                safe_exe = cand
                                                                break
                                    except OSError:
                                        pass
                                if safe_exe is not None:
                                    register(
                                        entry_id=None,
                                        display_name=disp.strip(),
                                        exe_path=safe_exe,
                                        launch_args=(),
                                        extra_images=(),
                                        source="registry",
                                        priority=40,
                                    )
                        except OSError:
                            continue
            except OSError:
                continue

    def _scan_common_user_dirs(self, register) -> None:
        localapp = os.environ.get("LOCALAPPDATA") or ""
        appdata = os.environ.get("APPDATA") or ""
        sysroot = os.environ.get("SystemRoot") or r"C:\Windows"

        # Fast targeted checks for well-known user-profile apps & safe Windows tools
        direct_checks: list[tuple[str, str, Path]] = []
        if appdata:
            direct_checks.append(("telegram", "Telegram", Path(appdata) / "Telegram Desktop" / "Telegram.exe"))
            direct_checks.append(("spotify", "Spotify", Path(appdata) / "Spotify" / "Spotify.exe"))
        if localapp:
            direct_checks.extend([
                ("yandex_browser", "Яндекс Браузер", Path(localapp) / "Yandex" / "YandexBrowser" / "Application" / "browser.exe"),
                ("vscode", "VS Code", Path(localapp) / "Programs" / "Microsoft VS Code" / "Code.exe"),
                ("cursor", "Cursor", Path(localapp) / "Programs" / "cursor" / "Cursor.exe"),
                ("antigravity", "Antigravity", Path(localapp) / "Programs" / "Antigravity" / "Antigravity.exe"),
                ("obsidian", "Obsidian", Path(localapp) / "Programs" / "Obsidian" / "Obsidian.exe"),
                ("obsidian", "Obsidian", Path(localapp) / "Obsidian" / "Obsidian.exe"),
                ("yandex_music_app", "Яндекс Музыка", Path(localapp) / "Programs" / "YandexMusic" / "Яндекс Музыка.exe"),
                ("windows_terminal", "Windows Terminal", Path(localapp) / "Microsoft" / "WindowsApps" / "wt.exe"),
            ])
        direct_checks.extend([
            ("mspaint", "Paint", Path(sysroot) / "System32" / "mspaint.exe"),
            ("cmd", "Командная строка", Path(sysroot) / "System32" / "cmd.exe"),
            ("powershell", "PowerShell", Path(sysroot) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
        ])

        for eid, dname, cand in direct_checks:
            safe = _is_safe_exe_path(cand)
            if safe is not None:
                register(
                    entry_id=eid,
                    display_name=dname,
                    exe_path=safe,
                    launch_args=(),
                    extra_images=(),
                    source="local_programs",
                    priority=25,
                )

        # Shallow 1-level scan of %LOCALAPPDATA%\Programs\*
        if localapp:
            progs = Path(localapp) / "Programs"
            if _safe_is_dir(progs):
                try:
                    for sub in progs.iterdir():
                        if not _safe_is_dir(sub) or _is_junk_text(sub.name):
                            continue
                        try:
                            for child in sub.iterdir():
                                if child.suffix.lower() == ".exe":
                                    safe = _is_safe_exe_path(child)
                                    if safe is not None:
                                        register(
                                            entry_id=None,
                                            display_name=sub.name,
                                            exe_path=safe,
                                            launch_args=(),
                                            extra_images=(),
                                            source="local_programs",
                                            priority=28,
                                        )
                                        break
                        except OSError:
                            continue
                except OSError:
                    pass


_GLOBAL_INDEX = PCAppIndex()


def get_app_index() -> PCAppIndex:
    return _GLOBAL_INDEX


def ensure_background_scan(*, force: bool = False) -> None:
    _GLOBAL_INDEX.ensure_background_scan(force=force)


def parse_ergonomic_app_command(text: str) -> Intent | None:
    """Pure parser for canonical ergonomic dynamic app commands (`dyn:<key>`)."""
    if type(text) is not str:
        return None
    s = " ".join(text.strip().split())
    m = _DYN_CMD_RE.fullmatch(s)
    if not m:
        return None
    verb = m.group(1).lower()
    key = m.group(2).lower()
    if not _DYN_KEY_RE.fullmatch(key):
        return None
    skill = "OPEN_APP" if verb == "открой" else "CLOSE_APP"
    return Intent(skill, f"dyn:{key}")


def resolve_app_alias(raw_name: str) -> AppResolution | None:
    """Resolve a Russian/English spoken app or game alias against Atlas + live PCAppIndex (< 1 ms)."""
    norm = _norm_alias(raw_name)
    if not norm:
        return None
    norm_sp = " ".join(re.sub(r"[.\-–—]+", " ", norm).split())
    if norm in _RESERVED_DYNAMIC_ALIASES or norm_sp in _RESERVED_DYNAMIC_ALIASES:
        return None
    snap = _GLOBAL_INDEX.snapshot()
    eid = snap.alias_to_id.get(norm)
    if eid is None and norm_sp and norm_sp != norm:
        eid = snap.alias_to_id.get(norm_sp)
    if eid is None and norm_sp == "яндекс музыке":
        eid = snap.alias_to_id.get("яндекс музыку")
    if eid is None:
        # Trigger throttled background refresh on miss (at most once per 60 s)
        _GLOBAL_INDEX.ensure_background_scan()
        return None
    ent = snap.entries.get(eid)
    if ent is None:
        return None
    inst = snap.installed.get(eid)
    if inst is None:
        # Trigger throttled background refresh if Atlas entry was not installed in current snapshot
        _GLOBAL_INDEX.ensure_background_scan()
    return AppResolution(key=eid, entry=ent, installed=inst)


def dynamic_app_info(code: str) -> tuple[AtlasEntry | None, InstalledApp | None]:
    """Return `(AtlasEntry, InstalledApp)` for `dyn:<key>`."""
    if not isinstance(code, str) or not code.startswith("dyn:"):
        return (None, None)
    key = code[4:].strip().lower()
    if not _DYN_KEY_RE.fullmatch(key):
        return (None, None)
    snap = _GLOBAL_INDEX.snapshot()
    return (snap.entries.get(key), snap.installed.get(key))


def check_dynamic_app_installed(code: str) -> tuple[bool, dict[str, str]]:
    """Verify whether `dyn:<key>` is installed on this PC.

    Returns `(is_installed, info_dict)` where `info_dict` contains human Russian
    `display_message` and 100% Cyrillic `spoken_message` when NOT installed.
    """
    ent, inst = dynamic_app_info(code)
    if inst is not None and _is_safe_exe_path(inst.exe_path) is not None:
        return (
            True,
            {
                "app_title": inst.title,
                "spoken_ru": inst.spoken_ru,
                "app_kind": inst.kind,
            },
        )
    _GLOBAL_INDEX.ensure_background_scan()
    title = ent.title if ent is not None else code.removeprefix("dyn:")
    spoken_ru = ent.spoken_ru if ent is not None else transliterate_to_ru(title)
    kind = ent.kind if ent is not None else "app"
    noun = "Игра" if kind == "game" else "Программа"
    return (
        False,
        {
            "app_title": title,
            "spoken_ru": spoken_ru,
            "app_kind": kind,
            "display_message": f"{noun} {title} на этом компьютере не установлена.",
            "spoken_message": f"{noun} {spoken_ru} на этом компьютере не установлена.",
        },
    )


def resolve_installed_dynamic_app(code: str) -> InstalledApp | None:
    """Return verified `InstalledApp` for `dyn:<key>`, or None if unavailable/unsafe."""
    _, inst = dynamic_app_info(code)
    if inst is None:
        return None
    safe = _is_safe_exe_path(inst.exe_path)
    if safe is None:
        return None
    if inst.launch_args:
        for arg in inst.launch_args:
            if not isinstance(arg, str) or not arg.isprintable() or len(arg) > 160 or _UNSAFE_ARG_RE.search(arg):
                return None
    return inst


def dynamic_app_window_images(code: str) -> set[str]:
    """Return lowercase allowed window image names (excluding PROTECTED) for `dyn:<key>`."""
    ent, inst = dynamic_app_info(code)
    imgs: set[str] = set()
    if inst is not None:
        imgs.update(i.lower() for i in inst.window_images)
        imgs.add(inst.exe_path.name.lower())
    if ent is not None:
        imgs.update(i.lower() for i in ent.window_images)
        imgs.update(i.lower() for i in ent.exe_names)
    return {i for i in imgs if i and i not in _PROTECTED_IMAGES}


def lookup_atlas_by_image(exe_name: str) -> AtlasEntry | None:
    low = Path(str(exe_name or "").replace("\\", "/")).name.lower()
    if not low or low in _AMBIGUOUS_EXE_NAMES:
        return None
    snap = _GLOBAL_INDEX.snapshot()
    return snap.image_to_entry.get(low)


def spoken_title_for_display(title: str) -> str | None:
    """If `title` matches a known Atlas entry title or alias, return its 100%-Cyrillic spoken_ru."""
    norm = _norm_alias(title)
    if not norm:
        return None
    snap = _GLOBAL_INDEX.snapshot()
    eid = snap.alias_to_id.get(norm)
    if eid and eid in snap.entries:
        return snap.entries[eid].spoken_ru
    return None
