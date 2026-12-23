"""Native safe Microsoft Dev Tunnels manager (`SkynetVS Tunnel Manager`).

100% Python stdlib + `psutil`, strictly `shell=False` and `CREATE_NO_WINDOW`, 0 `pwsh.exe`.
- Persists profiles, runtime state, and rotated logs strictly outside `foundation-*`
  inside `profile.runtime_dir(profile_path) / "devtunnels"` (R42 compliant).
- Never passes `--verbose` to `devtunnel.exe` so access tokens never leak into log files.
- Strictly verifies process ownership via PID + `create_time` + executable path + cmdline
  before stopping any process — never terminates external hosts (e.g. VS Code).
- Never silently expands Public/Anonymous ACLs; requires explicit UI confirmation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable, Iterable
from urllib.parse import urlsplit

from .. import profile as skynet_profile

DEVTUNNELS_SUBDIR = "devtunnels"
PROFILES_FILENAME = "profiles.json"
PROFILES_VERSION = 1
STATE_VERSION = 1
MAX_PROFILES = 32
MAX_LOG_PAIRS = 20
MAX_PROFILES_FILE_BYTES = 256 * 1024
LOGIN_SHOW_TIMEOUT_S = 8.0
LOGIN_FLOW_TIMEOUT_S = 75.0
CLI_CMD_TIMEOUT_S = 15.0
START_POLL_ATTEMPTS = 15
START_POLL_INTERVAL_S = 1.0
STOP_POLL_ATTEMPTS = 10
STOP_POLL_INTERVAL_S = 1.0

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)

_PROFILE_NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9_-]{1,48}$")
_WIN_RESERVED_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
_TUNNEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}(?:\.[a-z][a-z0-9]{1,12})?$")
_ANSI_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)
_LOGIN_OK_RE = re.compile(
    r"^\s*Logged\s+in\s+as\s+(?P<user>\S.+?)\s+using\s+(?P<provider>\S.+?)\.?\s*$",
    re.I,
)
_HOST_CONN_RE = re.compile(r"^\s*Host\s+connections\s*:\s*(?P<count>\d+)\b", re.I)
_DECLARED_PORTS_RE = re.compile(r"^\s*Ports\s*:\s*(?P<count>\d+)\b", re.I)
_FOUND_PORTS_RE = re.compile(r"\bFound\s+(?P<count>\d+)\s+tunnel\s+ports?\.?", re.I)
_NO_PORTS_RE = re.compile(r"\bNo\s+tunnel\s+ports?\s+found\b", re.I)
_ANON_CONNECT_RE = re.compile(r"\+Anonymous\s*\[Connect\]", re.I)
_URL_TOKEN_RE = re.compile(r"https?://[^\s<>\"'`\])},;]+", re.I)
_LINE_PORT_RE = re.compile(r"^\s*(?:Port\s+)?(?P<port>\d{1,5})(?:\s*[:|\-]|\s+\S)", re.I)
_HOST_PORT_SUFFIX_RE = re.compile(r"-(?P<port>\d{1,5})\.[a-z0-9-]+\.devtunnels\.ms$", re.I)
_PORT_LIST_ROW_RE = re.compile(r"^\s*(?P<port>\d{1,5})(?:\s+(?P<rest>.+))?$")
_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.I)

_DEVTUNNEL_OP_LOCK = threading.RLock()

_CYR_TO_LAT: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d",
    "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya",
}


def _phonetic_profile_key(text: str) -> str:
    """Deterministic RU<->EN phonetic normalization for DevTunnel profile names."""
    raw = re.sub(r"[-_\s]+", "", str(text or "").strip().casefold())
    if not raw:
        return ""
    trans = "".join(_CYR_TO_LAT.get(ch, ch) for ch in raw)
    trans = trans.replace("ph", "f").replace("kh", "h").replace("ck", "k")
    trans = trans.replace("w", "v")
    trans = re.sub(r"(?:^|(?<=[aeiouy]))uo", "vo", trans)
    trans = trans.replace("ou", "o")
    if len(trans) >= 4:
        trans = re.sub(r"(?<=[bcdfghjklmnpqrstvwxz])e$", "", trans)
    trans = re.sub(r"([bcdfghjklmnpqrstvwxz])\1+", r"\1", trans)
    return trans


@dataclass(frozen=True)
class TunnelProfile:
    name: str
    tunnel_id: str
    expected_ports: tuple[int, ...]
    public_ports: tuple[int, ...] = ()

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "tunnelId": self.tunnel_id,
            "expectedPorts": list(self.expected_ports),
            "publicPorts": list(self.public_ports),
        }


@dataclass(frozen=True)
class TunnelShowInfo:
    host_connections: int = 0
    declared_port_count: int | None = None
    anonymous_tunnel: bool = False
    urls: dict[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DevTunnelResult:
    ok: bool
    action: str
    profile_name: str = ""
    tunnel_id: str = ""
    message: str = ""
    spoken: str = ""
    already_running: bool = False
    did_login: bool = False
    login_account: str = ""
    running: bool = False
    owned_pid: int | None = None
    external_host: bool = False
    host_connections: int = 0
    ports: tuple[int, ...] = ()
    public_ports: tuple[int, ...] = ()
    missing_public_ports: tuple[int, ...] = ()
    needs_public_confirmation: bool = False
    urls: dict[int, str] = field(default_factory=dict)
    error_code: str = ""
    stdout_log: str = ""
    stderr_log: str = ""


# ---------------------------------------------------------------------------
# Paths & safe atomic persistence inside runtime-<profile>/devtunnels (R42)
# ---------------------------------------------------------------------------

def devtunnels_dir(profile_path: Path) -> Path:
    return skynet_profile.runtime_dir(Path(profile_path)) / DEVTUNNELS_SUBDIR


def profiles_path(profile_path: Path) -> Path:
    return devtunnels_dir(profile_path) / PROFILES_FILENAME


def state_dir(profile_path: Path) -> Path:
    return devtunnels_dir(profile_path) / "state"


def state_path(profile_path: Path, profile_name: str) -> Path:
    _validate_profile_name(profile_name)
    return state_dir(profile_path) / f"{profile_name}.json"


def logs_dir(profile_path: Path, profile_name: str) -> Path:
    _validate_profile_name(profile_name)
    return devtunnels_dir(profile_path) / "logs" / profile_name


def _has_reparse_flag(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & 1024) or path.is_symlink()


def _check_safe_runtime_path(profile_path: Path, target_path: Path) -> None:
    prof = Path(profile_path).resolve(strict=False)
    rt = skynet_profile.runtime_dir(prof).resolve(strict=False)
    base = (rt / DEVTUNNELS_SUBDIR).resolve(strict=False)
    tgt = Path(target_path).resolve(strict=False)
    if prof == tgt or prof in tgt.parents:
        raise ValueError("unsafe_devtunnel_inside_foundation")
    if tgt != base and base not in tgt.parents:
        raise ValueError("unsafe_devtunnel_path")
    # Walk every existing path component up to target and reject symlinks/junctions.
    raw_base = skynet_profile.runtime_dir(Path(profile_path)) / DEVTUNNELS_SUBDIR
    for ancestor in (*reversed(raw_base.parents), raw_base):
        if os.path.lexists(ancestor) and _has_reparse_flag(ancestor):
            raise ValueError("reparse_devtunnel_path")
    rel_parts = tgt.relative_to(base).parts if tgt != base else ()
    cur = raw_base
    for part in rel_parts:
        cur = cur / part
        if os.path.lexists(cur) and _has_reparse_flag(cur):
            raise ValueError("reparse_devtunnel_path")


def _atomic_write_json(profile_path: Path, target_path: Path, payload: dict) -> Path:
    _check_safe_runtime_path(profile_path, target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    _check_safe_runtime_path(profile_path, target_path)
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    tmp = target_path.parent / f".{target_path.name}.{secrets.token_hex(4)}.tmp"
    try:
        with tmp.open("wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target_path)
    finally:
        if os.path.lexists(tmp):
            try:
                tmp.unlink()
            except OSError:
                pass
    return target_path


# ---------------------------------------------------------------------------
# Strict profile validation & import
# ---------------------------------------------------------------------------

def _validate_profile_name(name: object) -> str:
    if not isinstance(name, str):
        raise ValueError("Имя профиля должно быть строкой.")
    clean = name.strip()
    if not _PROFILE_NAME_RE.fullmatch(clean) or clean.lower() in _WIN_RESERVED_NAMES:
        raise ValueError(
            "Имя профиля должно содержать 1–48 букв, цифр, «_» или «-» (без пробелов)."
        )
    return clean


def _validate_tunnel_id(tunnel_id: object) -> str:
    if not isinstance(tunnel_id, str):
        raise ValueError("Tunnel ID должен быть строкой.")
    clean = tunnel_id.strip().lower()
    if not _TUNNEL_ID_RE.fullmatch(clean):
        raise ValueError(
            "Некорректный Tunnel ID (формат: строчные латинские буквы, цифры, дефис, опционально .кластер)."
        )
    return clean


def _validate_ports_list(raw_ports: object, *, allow_empty: bool, label: str) -> tuple[int, ...]:
    if raw_ports is None and allow_empty:
        return ()
    if not isinstance(raw_ports, (list, tuple)):
        raise ValueError(f"Поле {label} должно быть списком портов.")
    out: list[int] = []
    seen: set[int] = set()
    for item in raw_ports:
        if type(item) is not int or not (1 <= item <= 65535):
            raise ValueError(f"Недопустимый номер порта в {label}: {item!r} (ожидается 1–65535).")
        if item in seen:
            raise ValueError(f"Повторяющийся порт в {label}: {item}.")
        seen.add(item)
        out.append(item)
    if not allow_empty and not out:
        raise ValueError(f"Укажите хотя бы один порт в {label}.")
    return tuple(out)


def parse_ports_csv(text: str, *, allow_empty: bool = False, label: str = "порты") -> tuple[int, ...]:
    clean = str(text or "").strip()
    if not clean:
        if allow_empty:
            return ()
        raise ValueError(f"Укажите хотя бы один порт ({label}).")
    tokens = [t.strip() for t in re.split(r"[,;\s]+", clean) if t.strip()]
    ports: list[int] = []
    for tok in tokens:
        if not tok.isdigit():
            raise ValueError(f"Некорректный номер порта «{tok}» в поле «{label}».")
        ports.append(int(tok))
    return _validate_ports_list(ports, allow_empty=allow_empty, label=label)


def validate_tunnel_profile(
    name: object,
    tunnel_id: object,
    expected_ports: object,
    public_ports: object = (),
) -> TunnelProfile:
    clean_name = _validate_profile_name(name)
    clean_tid = _validate_tunnel_id(tunnel_id)
    exp = _validate_ports_list(expected_ports, allow_empty=False, label="expectedPorts")
    pub = _validate_ports_list(public_ports, allow_empty=True, label="publicPorts")
    extra_pub = [p for p in pub if p not in set(exp)]
    if extra_pub:
        raise ValueError(
            f"Public-порты ({', '.join(map(str, extra_pub))}) должны входить в список ожидаемых портов."
        )
    return TunnelProfile(
        name=clean_name,
        tunnel_id=clean_tid,
        expected_ports=exp,
        public_ports=pub,
    )


def validate_profiles_collection(profiles: Iterable[TunnelProfile]) -> list[TunnelProfile]:
    items = list(profiles)
    if len(items) > MAX_PROFILES:
        raise ValueError(f"Слишком много профилей DevTunnel (максимум {MAX_PROFILES}).")
    out: list[TunnelProfile] = []
    seen_names: set[str] = set()
    seen_tids: set[str] = set()
    for prof in items:
        vp = validate_tunnel_profile(
            prof.name, prof.tunnel_id, list(prof.expected_ports), list(prof.public_ports)
        )
        nk = vp.name.casefold()
        tk = vp.tunnel_id.casefold()
        if nk in seen_names:
            raise ValueError(f"Дублируется имя профиля: «{vp.name}».")
        if tk in seen_tids:
            raise ValueError(f"Дублируется Tunnel ID: «{vp.tunnel_id}».")
        seen_names.add(nk)
        seen_tids.add(tk)
        out.append(vp)
    return out


def parse_profiles_document(doc: object) -> list[TunnelProfile]:
    if not isinstance(doc, dict):
        raise ValueError("Файл профилей должен содержать JSON-объект.")
    ver = doc.get("version")
    if ver is not None and ver != PROFILES_VERSION:
        raise ValueError(f"Неподдерживаемая версия profiles.json: {ver!r}.")
    raw_list = doc.get("profiles")
    if not isinstance(raw_list, list):
        raise ValueError("В файле profiles.json отсутствует массив «profiles».")
    parsed: list[TunnelProfile] = []
    for row in raw_list:
        if not isinstance(row, dict):
            raise ValueError("Каждый профиль в profiles.json должен быть JSON-объектом.")
        parsed.append(
            validate_tunnel_profile(
                row.get("name"),
                row.get("tunnelId"),
                row.get("expectedPorts"),
                row.get("publicPorts", []),
            )
        )
    return validate_profiles_collection(parsed)


def load_profiles(profile_path: Path | None) -> list[TunnelProfile]:
    if profile_path is None:
        return []
    path = profiles_path(Path(profile_path))
    try:
        _check_safe_runtime_path(Path(profile_path), path)
    except ValueError:
        return []
    if not os.path.lexists(path):
        return []
    try:
        st = path.lstat()
        if _has_reparse_flag(path) or not path.is_file() or st.st_size > MAX_PROFILES_FILE_BYTES:
            return []
        doc = json.loads(path.read_text(encoding="utf-8"))
        return parse_profiles_document(doc)
    except (OSError, ValueError, json.JSONDecodeError):
        return []


def save_profiles(profile_path: Path, profiles: Iterable[TunnelProfile]) -> Path:
    validated = validate_profiles_collection(profiles)
    payload = {
        "version": PROFILES_VERSION,
        "profiles": [p.to_dict() for p in validated],
    }
    return _atomic_write_json(Path(profile_path), profiles_path(Path(profile_path)), payload)


def upsert_profile(profile_path: Path, profile: TunnelProfile) -> list[TunnelProfile]:
    vp = validate_tunnel_profile(
        profile.name, profile.tunnel_id, list(profile.expected_ports), list(profile.public_ports)
    )
    existing = load_profiles(profile_path)
    out: list[TunnelProfile] = []
    replaced = False
    for item in existing:
        if item.name.casefold() == vp.name.casefold():
            out.append(vp)
            replaced = True
        else:
            out.append(item)
    if not replaced:
        out.append(vp)
    validated = validate_profiles_collection(out)
    save_profiles(profile_path, validated)
    return validated


def delete_profile(profile_path: Path, profile_name: str) -> list[TunnelProfile]:
    target_key = _validate_profile_name(profile_name).casefold()
    existing = load_profiles(profile_path)
    remaining = [p for p in existing if p.name.casefold() != target_key]
    save_profiles(profile_path, remaining)
    return remaining


def import_profiles_json(
    profile_path: Path,
    source_file: Path,
    *,
    merge: bool = True,
) -> list[TunnelProfile]:
    """Import profiles from an external `profiles.json` (read-only; never mutates `source_file`)."""
    src = Path(source_file)
    if not os.path.lexists(src) or _has_reparse_flag(src) or not src.is_file():
        raise ValueError("Указанный файл profiles.json не найден или недоступен.")
    st = src.lstat()
    if st.st_size > MAX_PROFILES_FILE_BYTES:
        raise ValueError("Файл profiles.json превышает допустимый размер (256 КиБ).")
    try:
        doc = json.loads(src.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Не удалось прочитать JSON: {exc}") from exc
    imported = parse_profiles_document(doc)
    if not imported:
        raise ValueError("В файле profiles.json не найдено ни одного профиля.")
    if merge:
        merged = list(load_profiles(profile_path))
        by_name = {p.name.casefold(): idx for idx, p in enumerate(merged)}
        for prof in imported:
            nk = prof.name.casefold()
            if nk in by_name:
                merged[by_name[nk]] = prof
            else:
                by_name[nk] = len(merged)
                merged.append(prof)
        final_list = validate_profiles_collection(merged)
    else:
        final_list = imported
    save_profiles(profile_path, final_list)
    return final_list


def _extract_manager_version_tuple(folder_name: str) -> tuple[int, ...]:
    raw = str(folder_name or "").strip()
    prefix = "skynetvs_tunnel_manager"
    suffix = raw[len(prefix):] if raw.casefold().startswith(prefix) else raw
    nums = [int(tok) for tok in re.findall(r"\d+", suffix)]
    return tuple(nums) if nums else (0,)


def _safe_file_mtime(path: Path) -> float:
    try:
        return float(path.stat().st_mtime)
    except OSError:
        return 0.0


def discover_legacy_tunnel_profiles_candidates(*, extra_desktop_dirs: Iterable[Path] = ()) -> list[Path]:
    """Read-only discovery of `SkynetVS_Tunnel_Manager*/profiles.json` on the user's Desktop."""
    desktop_roots: list[Path] = []
    for extra in extra_desktop_dirs:
        if extra:
            desktop_roots.append(Path(extra))
    try:
        from .. import win32 as win

        known = win.folder("desktop")
        if known:
            desktop_roots.append(Path(known))
    except Exception:
        pass
    home = Path.home()
    desktop_roots.append(home / "Desktop")
    desktop_roots.append(home / "OneDrive" / "Desktop")

    seen_dirs: set[str] = set()
    found: list[Path] = []
    seen_files: set[str] = set()
    for root in desktop_roots:
        try:
            key = os.path.normcase(str(root.resolve(strict=False)))
        except OSError:
            continue
        if key in seen_dirs:
            continue
        seen_dirs.add(key)
        if not root.is_dir():
            continue
        try:
            for cand_dir in sorted(root.glob("SkynetVS_Tunnel_Manager*")):
                if not cand_dir.is_dir() or _has_reparse_flag(cand_dir):
                    continue
                pf = cand_dir / PROFILES_FILENAME
                if pf.is_file() and not _has_reparse_flag(pf):
                    fkey = os.path.normcase(str(pf.resolve(strict=False)))
                    if fkey not in seen_files:
                        seen_files.add(fkey)
                        found.append(pf)
        except OSError:
            continue
    found.sort(
        key=lambda pf: (
            _extract_manager_version_tuple(pf.parent.name),
            _safe_file_mtime(pf),
            pf.parent.name.casefold(),
        ),
        reverse=True,
    )
    return found


def auto_import_legacy_profiles_if_empty(
    profile_path: Path,
    *,
    extra_desktop_dirs: Iterable[Path] = (),
) -> tuple[list[TunnelProfile], Path | None]:
    """If runtime profiles are empty, safely copy-import the first valid Desktop profiles.json."""
    existing = load_profiles(profile_path)
    if existing:
        return (existing, None)
    for cand in discover_legacy_tunnel_profiles_candidates(extra_desktop_dirs=extra_desktop_dirs):
        try:
            imported = import_profiles_json(profile_path, cand, merge=True)
            if imported:
                return (imported, cand)
        except (ValueError, OSError):
            continue
    return ([], None)


# ---------------------------------------------------------------------------
# Binary discovery (`devtunnel.exe`)
# ---------------------------------------------------------------------------

def find_devtunnel_exe() -> Path | None:
    which_hit = shutil.which("devtunnel")
    if which_hit:
        p = Path(which_hit)
        if p.is_file():
            return p
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        winget_links = Path(local_app) / "Microsoft" / "WinGet" / "Links" / "devtunnel.exe"
        if winget_links.is_file():
            return winget_links
        winget_pkgs = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.is_dir():
            try:
                for pkg_dir in sorted(winget_pkgs.glob("Microsoft.devtunnel*")):
                    direct = pkg_dir / "devtunnel.exe"
                    if direct.is_file():
                        return direct
                    for nested in sorted(pkg_dir.glob("*/devtunnel.exe")):
                        if nested.is_file():
                            return nested
            except OSError:
                pass
    for env_key in ("ProgramFiles", "ProgramFiles(x86)"):
        pf = os.environ.get(env_key, "")
        if not pf:
            continue
        base = Path(pf)
        for rel in (
            Path("Microsoft Dev Tunnels") / "devtunnel.exe",
            Path("devtunnel") / "devtunnel.exe",
        ):
            cand = base / rel
            if cand.is_file():
                return cand
        try:
            for cand in sorted(base.glob("Microsoft*devtunnel*/devtunnel.exe")):
                if cand.is_file():
                    return cand
        except OSError:
            pass
    return None


# ---------------------------------------------------------------------------
# Robust CLI parsers (`CRLF`, `LF`, `ANSI` CSI)
# ---------------------------------------------------------------------------

def normalize_devtunnel_text(text: str) -> str:
    if not text:
        return ""
    cleaned = _ANSI_RE.sub("", str(text))
    return cleaned.replace("\r\n", "\n").replace("\r", "\n")


def parse_login_status(text: str) -> tuple[bool, str]:
    """Return `(True, '<user> (<provider>)')` strictly on `Logged in as <user> using <provider>`."""
    norm = normalize_devtunnel_text(text)
    for raw_line in norm.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        m = _LOGIN_OK_RE.match(line)
        if m:
            user = m.group("user").strip()
            provider = m.group("provider").strip()
            if user and provider:
                return (True, f"{user} ({provider})")
    return (False, "")


def _validate_devtunnel_url(raw_url: str) -> str | None:
    """Accept strictly `https://*.devtunnels.ms/...` with zero userinfo, query, or fragment."""
    cleaned = raw_url.strip().rstrip(".,;)")
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() != "https":
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.query or parsed.fragment:
        return None
    host = (parsed.hostname or "").lower()
    if not host.endswith(".devtunnels.ms") or host == ".devtunnels.ms":
        return None
    prefix = host[: -len(".devtunnels.ms")]
    labels = prefix.split(".")
    if not labels or any(not _HOSTNAME_LABEL_RE.fullmatch(lbl) for lbl in labels):
        return None
    if labels[0].endswith("-inspect"):
        return None
    if parsed.port is not None and parsed.port != 443:
        return None
    return cleaned


def parse_tunnel_show(text: str) -> TunnelShowInfo:
    norm = normalize_devtunnel_text(text)
    host_connections = 0
    declared_port_count: int | None = None
    anonymous_tunnel = False
    urls: dict[int, str] = {}

    for line in norm.split("\n"):
        m_hc = _HOST_CONN_RE.match(line)
        if m_hc:
            host_connections = int(m_hc.group("count"))
            continue
        m_dp = _DECLARED_PORTS_RE.match(line)
        if m_dp:
            declared_port_count = int(m_dp.group("count"))
            continue
        if _ANON_CONNECT_RE.search(line):
            anonymous_tunnel = True

        for url_match in _URL_TOKEN_RE.finditer(line):
            valid_url = _validate_devtunnel_url(url_match.group(0))
            if valid_url is None:
                continue
            port: int | None = None
            m_lp = _LINE_PORT_RE.match(line)
            if m_lp:
                p_val = int(m_lp.group("port"))
                if 1 <= p_val <= 65535:
                    port = p_val
            if port is None:
                host = (urlsplit(valid_url).hostname or "").lower()
                m_hp = _HOST_PORT_SUFFIX_RE.search(host)
                if m_hp:
                    p_val = int(m_hp.group("port"))
                    if 1 <= p_val <= 65535:
                        port = p_val
            if port is not None and port not in urls:
                urls[port] = valid_url

    return TunnelShowInfo(
        host_connections=host_connections,
        declared_port_count=declared_port_count,
        anonymous_tunnel=anonymous_tunnel,
        urls=dict(sorted(urls.items())),
    )


def parse_port_list(text: str) -> list[int]:
    """Return sorted unique port numbers from `devtunnel port list`, verifying `Found N tunnel ports.`."""
    norm = normalize_devtunnel_text(text)
    found_declared: int | None = None
    ports: set[int] = set()
    for raw_line in norm.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        m_found = _FOUND_PORTS_RE.search(line)
        if m_found:
            found_declared = int(m_found.group("count"))
            continue
        if _NO_PORTS_RE.search(line):
            found_declared = 0
            continue
        m_row = _PORT_LIST_ROW_RE.match(line)
        if not m_row:
            continue
        rest = (m_row.group("rest") or "").strip()
        # Reject decorative or non-port lines if rest starts with unrelated punctuation
        p_val = int(m_row.group("port"))
        if 1 <= p_val <= 65535:
            if not rest or re.match(r"^(?:auto|http|https|ssh|tcp|udp|\||https://)", rest, re.I):
                ports.add(p_val)
    result = sorted(ports)
    if found_declared is not None and len(result) != found_declared:
        raise ValueError(
            f"port_list_count_mismatch: declared={found_declared}, parsed={len(result)}"
        )
    return result


def parse_anonymous_access(text: str) -> bool:
    norm = normalize_devtunnel_text(text)
    return bool(_ANON_CONNECT_RE.search(norm))


# ---------------------------------------------------------------------------
# Log rotation & tail reader
# ---------------------------------------------------------------------------

def _prepare_log_pair(profile_path: Path, profile_name: str) -> tuple[Path, Path]:
    ldir = logs_dir(profile_path, profile_name)
    _check_safe_runtime_path(profile_path, ldir)
    ldir.mkdir(parents=True, exist_ok=True)
    _check_safe_runtime_path(profile_path, ldir)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    suffix = secrets.token_hex(4)
    out_log = ldir / f"{stamp}_{suffix}.stdout.log"
    err_log = ldir / f"{stamp}_{suffix}.stderr.log"
    _rotate_logs(profile_path, ldir, keep_pairs=MAX_LOG_PAIRS - 1)
    return (out_log, err_log)


def _rotate_logs(profile_path: Path, ldir: Path, *, keep_pairs: int = MAX_LOG_PAIRS) -> None:
    if not ldir.is_dir():
        return
    try:
        _check_safe_runtime_path(profile_path, ldir)
    except ValueError:
        return
    prefixes: dict[str, list[Path]] = {}
    try:
        for child in ldir.iterdir():
            if not child.is_file() or _has_reparse_flag(child):
                continue
            name = child.name
            if name.endswith(".stdout.log"):
                pref = name[: -len(".stdout.log")]
            elif name.endswith(".stderr.log"):
                pref = name[: -len(".stderr.log")]
            else:
                continue
            prefixes.setdefault(pref, []).append(child)
    except OSError:
        return
    ordered = sorted(prefixes.keys())
    excess = len(ordered) - max(0, int(keep_pairs))
    if excess <= 0:
        return
    for pref in ordered[:excess]:
        for fp in prefixes[pref]:
            try:
                fp.unlink()
            except OSError:
                pass


def read_latest_logs(profile_path: Path, profile_name: str, *, tail_lines: int = 20) -> str:
    try:
        _validate_profile_name(profile_name)
        ldir = logs_dir(profile_path, profile_name)
        _check_safe_runtime_path(profile_path, ldir)
    except ValueError:
        return "Недопустимое имя профиля."
    if not ldir.is_dir():
        return "Журнал для этого профиля ещё не создан."
    pairs: dict[str, dict[str, Path]] = {}
    try:
        for child in ldir.iterdir():
            if not child.is_file() or _has_reparse_flag(child):
                continue
            if child.name.endswith(".stdout.log"):
                pref = child.name[: -len(".stdout.log")]
                pairs.setdefault(pref, {})["stdout"] = child
            elif child.name.endswith(".stderr.log"):
                pref = child.name[: -len(".stderr.log")]
                pairs.setdefault(pref, {})["stderr"] = child
    except OSError:
        return "Не удалось прочитать папку логов."
    if not pairs:
        return "Журнал пуст."
    latest_pref = sorted(pairs.keys())[-1]
    latest = pairs[latest_pref]
    limit = max(1, min(int(tail_lines), 200))
    chunks: list[str] = []
    for label, key in (("STDOUT", "stdout"), ("STDERR", "stderr")):
        fp = latest.get(key)
        if fp is None or not fp.is_file():
            continue
        try:
            txt = normalize_devtunnel_text(fp.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        lines = [ln for ln in txt.split("\n") if ln.strip()]
        if lines:
            chunks.append(f"=== {label} ({fp.name}) ===")
            chunks.extend(lines[-limit:])
    if not chunks:
        return f"Последний запуск ({latest_pref}): вывод пуст."
    return "\n".join(chunks)


# ---------------------------------------------------------------------------
# DevTunnelManager
# ---------------------------------------------------------------------------

class DevTunnelManager:
    """Safe, non-interactive manager for Microsoft Dev Tunnels (`devtunnel.exe`)."""

    def __init__(
        self,
        profile_path: Path,
        *,
        exe_override: Path | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        start_poll_attempts: int = START_POLL_ATTEMPTS,
        start_poll_interval_s: float = START_POLL_INTERVAL_S,
        stop_poll_attempts: int = STOP_POLL_ATTEMPTS,
        stop_poll_interval_s: float = STOP_POLL_INTERVAL_S,
        login_timeout_s: float = LOGIN_FLOW_TIMEOUT_S,
    ) -> None:
        self.profile_path = Path(profile_path)
        self._exe_override = Path(exe_override) if exe_override is not None else None
        self._sleep = sleep_fn or time.sleep
        self._start_poll_attempts = max(1, int(start_poll_attempts))
        self._start_poll_interval_s = max(0.01, float(start_poll_interval_s))
        self._stop_poll_attempts = max(1, int(stop_poll_attempts))
        self._stop_poll_interval_s = max(0.01, float(stop_poll_interval_s))
        self._login_timeout_s = max(1.0, float(login_timeout_s))

    def resolve_exe(self) -> Path | None:
        if self._exe_override is not None:
            return self._exe_override if self._exe_override.is_file() else None
        return find_devtunnel_exe()

    def _build_argv(self, exe_path: Path, args: list[str]) -> list[str]:
        # Strictly forbid `--verbose` / `-v` so access tokens are never written to logs.
        safe_args = [a for a in args if a not in ("--verbose", "-v")]
        if self._exe_override is not None and exe_path.suffix.lower() == ".py":
            return [sys.executable, str(exe_path), *safe_args]
        return [str(exe_path), *safe_args]

    def _run_cli(
        self,
        exe_path: Path,
        args: list[str],
        *,
        timeout_s: float = CLI_CMD_TIMEOUT_S,
    ) -> tuple[int, str, str]:
        argv = self._build_argv(exe_path, args)
        try:
            cp = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                shell=False,
                creationflags=_CREATE_NO_WINDOW,
            )
            return (cp.returncode, cp.stdout or "", cp.stderr or "")
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout if isinstance(exc.stdout, str) else ""
            err = exc.stderr if isinstance(exc.stderr, str) else "timeout"
            return (-1, out, err)
        except OSError as exc:
            return (-1, "", str(exc))

    def load_profiles(self) -> list[TunnelProfile]:
        return load_profiles(self.profile_path)

    def resolve_profile(
        self,
        name: str | None = None,
    ) -> tuple[TunnelProfile | None, str, str]:
        profiles = self.load_profiles()
        if not profiles:
            return (
                None,
                "no_profiles",
                "Нет сохранённых профилей DevTunnel. Импортируйте profiles.json во вкладке «Туннели».",
            )
        if name is not None and str(name).strip():
            needle = str(name).strip().casefold()
            for prof in profiles:
                if prof.name.casefold() == needle or prof.tunnel_id.casefold() == needle:
                    return (prof, "", "")
            needle_key = _phonetic_profile_key(needle)
            if needle_key:
                phon_hits = [
                    prof for prof in profiles
                    if _phonetic_profile_key(prof.name) == needle_key
                ]
                if len(phon_hits) == 1:
                    return (phon_hits[0], "", "")
                if len(phon_hits) >= 2:
                    names_str = ", ".join(p.name for p in phon_hits)
                    return (
                        None,
                        "ambiguous_profile",
                        f"Найдено несколько похожих профилей ({names_str}). Уточните имя профиля.",
                    )
            return (None, "profile_not_found", f"Профиль туннеля «{name}» не найден.")
        if len(profiles) == 1:
            return (profiles[0], "", "")
        names_str = ", ".join(p.name for p in profiles)
        return (
            None,
            "ambiguous_profile",
            f"Сохранено несколько профилей ({names_str}). Уточните имя профиля.",
        )

    def _read_state(self, profile: TunnelProfile) -> dict | None:
        sp = state_path(self.profile_path, profile.name)
        try:
            _check_safe_runtime_path(self.profile_path, sp)
            if not sp.is_file() or _has_reparse_flag(sp):
                return None
            doc = json.loads(sp.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or doc.get("version") != STATE_VERSION:
                return None
            if doc.get("profile") != profile.name or doc.get("tunnelId") != profile.tunnel_id:
                return None
            return doc
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    def _remove_state(self, profile: TunnelProfile) -> None:
        try:
            sp = state_path(self.profile_path, profile.name)
            _check_safe_runtime_path(self.profile_path, sp)
            if os.path.lexists(sp) and not _has_reparse_flag(sp):
                sp.unlink()
        except (OSError, ValueError):
            pass

    def find_owned_process(self, profile: TunnelProfile):
        """Return live `psutil.Process` strictly verified as our own `devtunnel host` process."""
        import psutil

        st = self._read_state(profile)
        if not st:
            return None
        try:
            pid = int(st.get("pid"))
            saved_ct = float(st.get("create_time"))
            saved_exe = str(st.get("executable") or "")
        except (TypeError, ValueError):
            return None
        if pid <= 0 or not saved_exe:
            return None
        try:
            proc = psutil.Process(pid)
            if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
                return None
            ct = float(proc.create_time())
            if abs(ct - saved_ct) > 2.0:
                return None
            actual_exe = str(proc.exe() or "")
            if os.path.normcase(actual_exe) != os.path.normcase(saved_exe):
                return None
            cmdline = [str(arg) for arg in (proc.cmdline() or [])]
            if "host" not in [c.lower() for c in cmdline]:
                return None
            if not any(c.lower() == profile.tunnel_id.lower() for c in cmdline):
                return None
            return proc
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError, ValueError):
            return None

    def ensure_logged_in(
        self,
        *,
        auto_login_github: bool = True,
        on_progress: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DevTunnelResult:
        if auto_login_github:
            with _DEVTUNNEL_OP_LOCK:
                return self._ensure_logged_in_impl(
                    auto_login_github=True,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
        return self._ensure_logged_in_impl(
            auto_login_github=False,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )

    def _ensure_logged_in_impl(
        self,
        *,
        auto_login_github: bool = True,
        on_progress: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DevTunnelResult:
        exe = self.resolve_exe()
        if exe is None:
            return DevTunnelResult(
                ok=False,
                action="login",
                error_code="cli_missing",
                message="Утилита Microsoft Dev Tunnels (devtunnel.exe) не найдена.",
                spoken="Утилита девтуннель не найдена.",
            )
        _rc, out, err = self._run_cli(exe, ["user", "show"], timeout_s=LOGIN_SHOW_TIMEOUT_S)
        logged_in, account = parse_login_status(out + "\n" + err)
        if logged_in:
            return DevTunnelResult(
                ok=True,
                action="login",
                did_login=False,
                login_account=account,
                message=f"Авторизован: {account}",
                spoken="Авторизация подтверждена.",
            )
        if not auto_login_github:
            return DevTunnelResult(
                ok=False,
                action="login",
                error_code="not_logged_in",
                message="Вход в DevTunnel не выполнен. Нажмите «Проверить / Войти (GitHub)».",
                spoken="Требуется вход в девтуннель через Гитхаб.",
            )
        if cancel_event is not None and cancel_event.is_set():
            return DevTunnelResult(
                ok=False,
                action="login",
                error_code="cancelled",
                message="Операция отменена.",
                spoken="Отменено.",
            )
        if on_progress is not None:
            try:
                on_progress("Требуется вход в DevTunnel через GitHub. Открываю авторизацию…")
            except Exception:
                pass
        argv = self._build_argv(exe, ["user", "login", "-g"])
        try:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError as exc:
            return DevTunnelResult(
                ok=False,
                action="login",
                error_code="login_launch_failed",
                message=f"Не удалось запустить вход GitHub: {exc}",
                spoken="Не удалось открыть вход в девтуннель.",
            )
        deadline = time.monotonic() + self._login_timeout_s
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                return DevTunnelResult(
                    ok=False,
                    action="login",
                    error_code="cancelled",
                    message="Авторизация отменена.",
                    spoken="Отменено.",
                )
            if time.monotonic() >= deadline:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                return DevTunnelResult(
                    ok=False,
                    action="login",
                    error_code="login_timeout",
                    message="Истекло время ожидания входа в DevTunnel (75 с).",
                    spoken="Время ожидания входа в девтуннель истекло.",
                )
            self._sleep(0.2)
        try:
            proc.communicate(timeout=1.0)
        except Exception:
            pass

        _rc2, out2, err2 = self._run_cli(exe, ["user", "show"], timeout_s=LOGIN_SHOW_TIMEOUT_S)
        logged_in2, account2 = parse_login_status(out2 + "\n" + err2)
        if logged_in2:
            return DevTunnelResult(
                ok=True,
                action="login",
                did_login=True,
                login_account=account2,
                message=f"Вход выполнен: {account2}",
                spoken="Вход в девтуннель выполнен.",
            )
        return DevTunnelResult(
            ok=False,
            action="login",
            error_code="login_failed",
            message="Вход в DevTunnel через GitHub не подтверждён.",
            spoken="Не удалось выполнить вход в девтуннель.",
        )

    def _inspect_remote(
        self,
        exe: Path,
        profile: TunnelProfile,
    ) -> tuple[TunnelShowInfo, list[int], list[int], list[int]]:
        rc_show, out_show, err_show = self._run_cli(exe, ["show", profile.tunnel_id])
        if rc_show != 0:
            detail = normalize_devtunnel_text(err_show or out_show).strip()
            raise RuntimeError(detail or f"devtunnel show failed (rc={rc_show})")
        show_info = parse_tunnel_show(out_show)

        rc_pl, out_pl, err_pl = self._run_cli(exe, ["port", "list", profile.tunnel_id])
        if rc_pl != 0:
            detail = normalize_devtunnel_text(err_pl or out_pl).strip()
            raise RuntimeError(detail or f"devtunnel port list failed (rc={rc_pl})")
        remote_ports = parse_port_list(out_pl)
        merged_urls = dict(show_info.urls)
        for p_num, p_url in parse_tunnel_show(out_pl).urls.items():
            merged_urls.setdefault(p_num, p_url)

        actual_public: list[int] = []
        missing_public: list[int] = []
        remote_set = set(remote_ports)
        for port in profile.public_ports:
            if port not in remote_set:
                missing_public.append(port)
                continue
            if show_info.anonymous_tunnel:
                actual_public.append(port)
                continue
            rc_ps, out_ps, _err_ps = self._run_cli(
                exe, ["port", "show", profile.tunnel_id, "-p", str(port)]
            )
            if rc_ps == 0:
                for p_num, p_url in parse_tunnel_show(out_ps).urls.items():
                    merged_urls.setdefault(p_num, p_url)
            if rc_ps == 0 and parse_anonymous_access(out_ps):
                actual_public.append(port)
            else:
                missing_public.append(port)
        if merged_urls != show_info.urls:
            show_info = TunnelShowInfo(
                host_connections=show_info.host_connections,
                declared_port_count=show_info.declared_port_count,
                anonymous_tunnel=show_info.anonymous_tunnel,
                urls=dict(sorted(merged_urls.items())),
            )
        return (show_info, remote_ports, actual_public, missing_public)

    def status_profile(self, name: str | None = None) -> DevTunnelResult:
        exe = self.resolve_exe()
        if exe is None:
            return DevTunnelResult(
                ok=False,
                action="status",
                error_code="cli_missing",
                message="Утилита Microsoft Dev Tunnels (devtunnel.exe) не найдена.",
                spoken="Утилита девтуннель не найдена.",
            )
        login_res = self.ensure_logged_in(auto_login_github=False)
        prof, err_code, err_msg = self.resolve_profile(name)
        if prof is None:
            return DevTunnelResult(
                ok=False,
                action="status",
                login_account=login_res.login_account,
                error_code=err_code,
                message=err_msg,
                spoken=err_msg,
            )
        owned = self.find_owned_process(prof)
        owned_pid = owned.pid if owned is not None else None
        if not login_res.ok:
            return DevTunnelResult(
                ok=False,
                action="status",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                owned_pid=owned_pid,
                running=owned is not None,
                error_code=login_res.error_code,
                message=login_res.message,
                spoken=login_res.spoken,
            )
        try:
            show_info, remote_ports, actual_public, missing_public = self._inspect_remote(exe, prof)
        except Exception as exc:
            return DevTunnelResult(
                ok=False,
                action="status",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                login_account=login_res.login_account,
                owned_pid=owned_pid,
                error_code="inspect_failed",
                message=f"Не удалось получить состояние туннеля {prof.name}: {exc}",
                spoken="Не удалось проверить состояние туннеля.",
            )
        hc = show_info.host_connections
        external_host = (owned is None and hc > 0)
        running = (owned is not None and hc > 0) or external_host
        if owned is not None and hc > 0:
            msg = f"Туннель {prof.name} активен (PID {owned_pid}, подключений: {hc})."
            spoken = "Туннель активен."
        elif external_host:
            msg = f"Туннель {prof.name} активен во внешнем процессе (подключений: {hc})."
            spoken = "Туннель активен во внешнем процессе."
        else:
            msg = f"Туннель {prof.name} отключён."
            spoken = "Туннель отключён."
        return DevTunnelResult(
            ok=True,
            action="status",
            profile_name=prof.name,
            tunnel_id=prof.tunnel_id,
            login_account=login_res.login_account,
            running=running,
            owned_pid=owned_pid,
            external_host=external_host,
            host_connections=hc,
            ports=tuple(remote_ports),
            public_ports=tuple(actual_public),
            missing_public_ports=tuple(missing_public),
            needs_public_confirmation=bool(missing_public),
            urls=dict(show_info.urls),
            message=msg,
            spoken=spoken,
        )

    def start_profile(
        self,
        name: str | None = None,
        *,
        auto_login_github: bool = True,
        on_progress: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DevTunnelResult:
        with _DEVTUNNEL_OP_LOCK:
            return self._start_profile_impl(
                name,
                auto_login_github=auto_login_github,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )

    def _start_profile_impl(
        self,
        name: str | None = None,
        *,
        auto_login_github: bool = True,
        on_progress: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DevTunnelResult:
        import psutil

        exe = self.resolve_exe()
        if exe is None:
            return DevTunnelResult(
                ok=False,
                action="start",
                error_code="cli_missing",
                message="Утилита Microsoft Dev Tunnels (devtunnel.exe) не найдена.",
                spoken="Утилита девтуннель не найдена.",
            )
        prof, err_code, err_msg = self.resolve_profile(name)
        if prof is None:
            return DevTunnelResult(
                ok=False,
                action="start",
                error_code=err_code,
                message=err_msg,
                spoken=err_msg,
            )
        login_res = self.ensure_logged_in(
            auto_login_github=auto_login_github,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )
        if not login_res.ok:
            return DevTunnelResult(
                ok=False,
                action="start",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                error_code=login_res.error_code,
                message=login_res.message,
                spoken=login_res.spoken,
            )
        try:
            show_info, remote_ports, actual_public, missing_public = self._inspect_remote(exe, prof)
        except Exception as exc:
            return DevTunnelResult(
                ok=False,
                action="start",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                did_login=login_res.did_login,
                login_account=login_res.login_account,
                error_code="inspect_failed",
                message=f"Не удалось проверить туннель {prof.name}: {exc}",
                spoken="Не удалось проверить туннель.",
            )

        owned = self.find_owned_process(prof)
        if owned is not None and show_info.host_connections > 0:
            return DevTunnelResult(
                ok=True,
                action="start",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                already_running=True,
                did_login=login_res.did_login,
                login_account=login_res.login_account,
                running=True,
                owned_pid=owned.pid,
                host_connections=show_info.host_connections,
                ports=tuple(remote_ports),
                public_ports=tuple(actual_public),
                missing_public_ports=tuple(missing_public),
                needs_public_confirmation=bool(missing_public),
                urls=dict(show_info.urls),
                message=f"Туннель {prof.name} уже активен.",
                spoken="Туннель уже активен.",
            )
        if owned is None and show_info.host_connections > 0:
            return DevTunnelResult(
                ok=False,
                action="start",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                did_login=login_res.did_login,
                login_account=login_res.login_account,
                running=True,
                external_host=True,
                host_connections=show_info.host_connections,
                ports=tuple(remote_ports),
                public_ports=tuple(actual_public),
                urls=dict(show_info.urls),
                error_code="external_host_active",
                message=(
                    f"Туннель {prof.name} уже подключён внешним процессом "
                    f"(подключений: {show_info.host_connections}). Дубликат не запущен."
                ),
                spoken="Туннель уже запущен внешней программой.",
            )

        expected_sorted = sorted(prof.expected_ports)
        if remote_ports != expected_sorted or (
            show_info.declared_port_count is not None
            and show_info.declared_port_count != len(expected_sorted)
        ):
            return DevTunnelResult(
                ok=False,
                action="start",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                did_login=login_res.did_login,
                login_account=login_res.login_account,
                ports=tuple(remote_ports),
                error_code="ports_mismatch",
                message=(
                    f"Порты туннеля {prof.name} не совпадают с профилем "
                    f"(ожидалось: {', '.join(map(str, expected_sorted))}; "
                    f"фактически: {', '.join(map(str, remote_ports)) or 'нет'})."
                ),
                spoken="Порты туннеля не совпадают с настройками профиля.",
            )

        if missing_public:
            return DevTunnelResult(
                ok=False,
                action="start",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                did_login=login_res.did_login,
                login_account=login_res.login_account,
                ports=tuple(remote_ports),
                public_ports=tuple(actual_public),
                missing_public_ports=tuple(missing_public),
                needs_public_confirmation=True,
                urls=dict(show_info.urls),
                error_code="public_acl_required",
                message=(
                    f"Порты {', '.join(map(str, missing_public))} профиля {prof.name} не имеют Public-доступа "
                    "(+Anonymous [Connect]). Подтвердите открытие во вкладке «Туннели»."
                ),
                spoken="Нужно подтвердить публичный доступ во вкладке туннели.",
            )

        if on_progress is not None:
            try:
                on_progress(f"Запускаю туннель {prof.name}…")
            except Exception:
                pass

        if owned is not None:
            # Stale owned `devtunnel host` still alive with host_connections == 0:
            # terminate cleanly before spawning a new host so no orphan process remains.
            self._terminate_proc(owned)
            self._remove_state(prof)

        out_log, err_log = _prepare_log_pair(self.profile_path, prof.name)
        argv = self._build_argv(exe, ["host", prof.tunnel_id])
        out_fh = out_log.open("wb")
        err_fh = err_log.open("wb")
        try:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=out_fh,
                stderr=err_fh,
                shell=False,
                creationflags=_CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP,
            )
        except OSError as exc:
            out_fh.close()
            err_fh.close()
            return DevTunnelResult(
                ok=False,
                action="start",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                did_login=login_res.did_login,
                login_account=login_res.login_account,
                error_code="host_spawn_failed",
                message=f"Не удалось запустить devtunnel host: {exc}",
                spoken="Не удалось запустить туннель.",
            )
        finally:
            try:
                out_fh.close()
            except OSError:
                pass
            try:
                err_fh.close()
            except OSError:
                pass

        try:
            ps_proc = psutil.Process(proc.pid)
            create_time = float(ps_proc.create_time())
            exec_path = str(ps_proc.exe() or exe)
        except Exception:
            create_time = time.time()
            exec_path = str(exe)

        state_payload = {
            "version": STATE_VERSION,
            "profile": prof.name,
            "tunnelId": prof.tunnel_id,
            "pid": proc.pid,
            "create_time": create_time,
            "executable": exec_path,
            "stdoutLog": str(out_log),
            "stderrLog": str(err_log),
        }
        _atomic_write_json(self.profile_path, state_path(self.profile_path, prof.name), state_payload)

        for _attempt in range(self._start_poll_attempts):
            if cancel_event is not None and cancel_event.is_set():
                self._terminate_proc(proc)
                self._remove_state(prof)
                return DevTunnelResult(
                    ok=False,
                    action="start",
                    profile_name=prof.name,
                    tunnel_id=prof.tunnel_id,
                    did_login=login_res.did_login,
                    login_account=login_res.login_account,
                    error_code="cancelled",
                    message="Запуск туннеля отменён.",
                    spoken="Отменено.",
                    stdout_log=str(out_log),
                    stderr_log=str(err_log),
                )
            rc_poll = proc.poll()
            if rc_poll is not None:
                self._remove_state(prof)
                return DevTunnelResult(
                    ok=False,
                    action="start",
                    profile_name=prof.name,
                    tunnel_id=prof.tunnel_id,
                    did_login=login_res.did_login,
                    login_account=login_res.login_account,
                    error_code="host_exited_early",
                    message=f"Процесс devtunnel host завершился досрочно (код {rc_poll}). Проверьте журнал.",
                    spoken="Туннель завершился с ошибкой.",
                    stdout_log=str(out_log),
                    stderr_log=str(err_log),
                )
            rc_s, out_s, _err_s = self._run_cli(exe, ["show", prof.tunnel_id])
            if rc_s == 0:
                info_now = parse_tunnel_show(out_s)
                if info_now.host_connections > 0:
                    return DevTunnelResult(
                        ok=True,
                        action="start",
                        profile_name=prof.name,
                        tunnel_id=prof.tunnel_id,
                        did_login=login_res.did_login,
                        login_account=login_res.login_account,
                        running=True,
                        owned_pid=proc.pid,
                        host_connections=info_now.host_connections,
                        ports=tuple(remote_ports),
                        public_ports=tuple(actual_public),
                        urls=dict(info_now.urls),
                        message=f"Туннель {prof.name} подключён (PID {proc.pid}).",
                        spoken="Туннель подключён.",
                        stdout_log=str(out_log),
                        stderr_log=str(err_log),
                    )
            self._sleep(self._start_poll_interval_s)

        self._terminate_proc(proc)
        self._remove_state(prof)
        return DevTunnelResult(
            ok=False,
            action="start",
            profile_name=prof.name,
            tunnel_id=prof.tunnel_id,
            did_login=login_res.did_login,
            login_account=login_res.login_account,
            error_code="host_start_timeout",
            message=f"Туннель {prof.name} не перешёл в активное состояние за 15 с.",
            spoken="Не удалось дождаться подключения туннеля.",
            stdout_log=str(out_log),
            stderr_log=str(err_log),
        )

    @staticmethod
    def _terminate_proc(proc) -> None:
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception:
                pass

    def stop_profile(
        self,
        name: str | None = None,
        *,
        on_progress: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DevTunnelResult:
        with _DEVTUNNEL_OP_LOCK:
            return self._stop_profile_impl(
                name,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )

    def _stop_profile_impl(
        self,
        name: str | None = None,
        *,
        on_progress: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> DevTunnelResult:
        exe = self.resolve_exe()
        if exe is None:
            return DevTunnelResult(
                ok=False,
                action="stop",
                error_code="cli_missing",
                message="Утилита Microsoft Dev Tunnels (devtunnel.exe) не найдена.",
                spoken="Утилита девтуннель не найдена.",
            )
        prof, err_code, err_msg = self.resolve_profile(name)
        if prof is None:
            return DevTunnelResult(
                ok=False,
                action="stop",
                error_code=err_code,
                message=err_msg,
                spoken=err_msg,
            )
        owned = self.find_owned_process(prof)
        if owned is None:
            # Never touch any foreign process; only clear stale state file if present.
            self._remove_state(prof)
            rc_s, out_s, _err_s = self._run_cli(exe, ["show", prof.tunnel_id])
            if rc_s == 0:
                info = parse_tunnel_show(out_s)
                if info.host_connections > 0:
                    return DevTunnelResult(
                        ok=False,
                        action="stop",
                        profile_name=prof.name,
                        tunnel_id=prof.tunnel_id,
                        running=True,
                        external_host=True,
                        host_connections=info.host_connections,
                        urls=dict(info.urls),
                        error_code="foreign_host_untouched",
                        message=(
                            f"Туннель {prof.name} запущен внешним процессом (например, VS Code). "
                            "SkynetVS останавливает только собственные процессы."
                        ),
                        spoken="Туннель запущен внешней программой и не был остановлен.",
                    )
            return DevTunnelResult(
                ok=True,
                action="stop",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                running=False,
                host_connections=0,
                message=f"Туннель {prof.name} уже отключён.",
                spoken="Туннель уже отключён.",
            )

        if on_progress is not None:
            try:
                on_progress(f"Останавливаю туннель {prof.name}…")
            except Exception:
                pass
        stopped_pid = owned.pid
        self._terminate_proc(owned)
        self._remove_state(prof)

        last_hc = 0
        for _attempt in range(self._stop_poll_attempts):
            if cancel_event is not None and cancel_event.is_set():
                break
            rc_s, out_s, _err_s = self._run_cli(exe, ["show", prof.tunnel_id])
            if rc_s == 0:
                info = parse_tunnel_show(out_s)
                last_hc = info.host_connections
                if last_hc == 0:
                    return DevTunnelResult(
                        ok=True,
                        action="stop",
                        profile_name=prof.name,
                        tunnel_id=prof.tunnel_id,
                        running=False,
                        host_connections=0,
                        message=f"Туннель {prof.name} отключён (PID {stopped_pid} завершён).",
                        spoken="Туннель отключён.",
                    )
            self._sleep(self._stop_poll_interval_s)

        return DevTunnelResult(
            ok=False,
            action="stop",
            profile_name=prof.name,
            tunnel_id=prof.tunnel_id,
            running=last_hc > 0,
            host_connections=last_hc,
            error_code="stop_unconfirmed",
            message=(
                f"Процесс PID {stopped_pid} завершён, но сервер ещё показывает "
                f"подключений: {last_hc}."
            ),
            spoken="Не удалось подтвердить отключение туннеля.",
        )

    def grant_public_ports(
        self,
        name: str | None = None,
        *,
        ui_confirmed: bool = False,
    ) -> DevTunnelResult:
        """Grant `+Anonymous [Connect]` ACL strictly on explicit UI confirmation (NEVER by voice)."""
        with _DEVTUNNEL_OP_LOCK:
            return self._grant_public_ports_impl(name, ui_confirmed=ui_confirmed)

    def _grant_public_ports_impl(
        self,
        name: str | None = None,
        *,
        ui_confirmed: bool = False,
    ) -> DevTunnelResult:
        if not ui_confirmed:
            return DevTunnelResult(
                ok=False,
                action="grant_public",
                error_code="ui_confirmation_required",
                message="Открытие Public-доступа разрешено только после явного подтверждения во вкладке «Туннели».",
                spoken="Открытие публичного доступа выполняется только вручную во вкладке туннели.",
            )
        exe = self.resolve_exe()
        if exe is None:
            return DevTunnelResult(
                ok=False,
                action="grant_public",
                error_code="cli_missing",
                message="Утилита Microsoft Dev Tunnels (devtunnel.exe) не найдена.",
            )
        prof, err_code, err_msg = self.resolve_profile(name)
        if prof is None:
            return DevTunnelResult(
                ok=False,
                action="grant_public",
                error_code=err_code,
                message=err_msg,
            )
        login_res = self.ensure_logged_in(auto_login_github=False)
        if not login_res.ok:
            return DevTunnelResult(
                ok=False,
                action="grant_public",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                error_code=login_res.error_code,
                message=login_res.message,
            )
        if not prof.public_ports:
            return DevTunnelResult(
                ok=True,
                action="grant_public",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                login_account=login_res.login_account,
                message=f"В профиле {prof.name} не заданы Public-порты.",
            )
        for port in prof.public_ports:
            rc_a, out_a, err_a = self._run_cli(
                exe, ["access", "create", prof.tunnel_id, "-p", str(port), "--anonymous"]
            )
            if rc_a != 0:
                detail = normalize_devtunnel_text(err_a or out_a).strip()
                return DevTunnelResult(
                    ok=False,
                    action="grant_public",
                    profile_name=prof.name,
                    tunnel_id=prof.tunnel_id,
                    login_account=login_res.login_account,
                    error_code="access_create_failed",
                    message=f"Не удалось открыть Public-доступ для порта {port}: {detail or rc_a}",
                )
        try:
            show_info, remote_ports, actual_public, missing_public = self._inspect_remote(exe, prof)
        except Exception as exc:
            return DevTunnelResult(
                ok=False,
                action="grant_public",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                login_account=login_res.login_account,
                error_code="verify_failed",
                message=f"Не удалось перепроверить Public ACL: {exc}",
            )
        if missing_public:
            return DevTunnelResult(
                ok=False,
                action="grant_public",
                profile_name=prof.name,
                tunnel_id=prof.tunnel_id,
                login_account=login_res.login_account,
                ports=tuple(remote_ports),
                public_ports=tuple(actual_public),
                missing_public_ports=tuple(missing_public),
                needs_public_confirmation=True,
                urls=dict(show_info.urls),
                error_code="public_acl_unconfirmed",
                message=f"Не подтверждён Public-доступ для портов: {', '.join(map(str, missing_public))}.",
            )
        return DevTunnelResult(
            ok=True,
            action="grant_public",
            profile_name=prof.name,
            tunnel_id=prof.tunnel_id,
            login_account=login_res.login_account,
            ports=tuple(remote_ports),
            public_ports=tuple(actual_public),
            missing_public_ports=(),
            needs_public_confirmation=False,
            urls=dict(show_info.urls),
            message=f"Public-доступ подтверждён для портов: {', '.join(map(str, actual_public))}.",
        )

    def read_latest_logs(self, name: str | None = None, *, tail_lines: int = 20) -> str:
        prof, _err_code, err_msg = self.resolve_profile(name)
        if prof is None:
            return err_msg
        return read_latest_logs(self.profile_path, prof.name, tail_lines=tail_lines)
