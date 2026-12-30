"""Hygiene tool for D:\\SkynetVS-Lab and Sync\\prototypes (stdlib only, --dry-run by default)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

DEFAULT_LAB_ROOT = Path(r"D:\SkynetVS-Lab")

# Hard-protected top-level entries inside D:\SkynetVS-Lab (case-insensitive).
PROTECTED_EXACT = {
    "b16-afe96736",
    "desktop-089",
    "desktop-b-runtime",
    "local",
    "privatebackup",
    "inbox",
    "sync",
}
PROTECTED_PREFIXES = (
    "publish-lab-",
)

ORPHAN_PREFIXES = (
    "foundation-",
    "exports-foundation-",
    "runtime-foundation-",
    "tts-cache-foundation-",
)

RELEASE_STAND_RE = re.compile(
    r"^Desktop(?P<ver>\d+(?:\.\d+)*)-Lab-(?P<date>\d{8})(?:-r(?P<rev>\d+))?$",
    re.IGNORECASE,
)

LEGACY_BUILD_PATTERNS = (
    re.compile(r"^desktop-08[678](?:-|$)", re.IGNORECASE),
    re.compile(r"^desktop-09-", re.IGNORECASE),
    re.compile(r"^Desktop-F05-F06-", re.IGNORECASE),
    re.compile(r"^DesktopRC", re.IGNORECASE),
    re.compile(r"^updates-086-", re.IGNORECASE),
)

RESEARCH_PATTERNS = (
    re.compile(r"^a3-", re.IGNORECASE),
    re.compile(r"^a47-", re.IGNORECASE),
    re.compile(r"^AG-Desktop31-", re.IGNORECASE),
    re.compile(r"^architecture-", re.IGNORECASE),
    re.compile(r"^Astra-I06-", re.IGNORECASE),
    re.compile(r"^Audit-", re.IGNORECASE),
    re.compile(r"^CL\d+", re.IGNORECASE),
    re.compile(r"^cleanup-", re.IGNORECASE),
    re.compile(r"^cognitive(?:[-]|-language)", re.IGNORECASE),
    re.compile(r"^core(?:-\d+|5\d-)", re.IGNORECASE),
    re.compile(r"^documentation-01-", re.IGNORECASE),
    re.compile(r"^F05-", re.IGNORECASE),
    re.compile(r"^I01-", re.IGNORECASE),
    re.compile(r"^I14-", re.IGNORECASE),
    re.compile(r"^I15$", re.IGNORECASE),
    re.compile(r"^main-integration-", re.IGNORECASE),
    re.compile(r"^Memory-", re.IGNORECASE),
    re.compile(r"^Orb-", re.IGNORECASE),
    re.compile(r"^R(?:0[1-9]|[1-3]\d|40)-", re.IGNORECASE),
    re.compile(r"^restore-", re.IGNORECASE),
    re.compile(r"^Safe-", re.IGNORECASE),
    re.compile(r"^space-", re.IGNORECASE),
    re.compile(r"^swarm", re.IGNORECASE),
    re.compile(r"^ui-lab-runs$", re.IGNORECASE),
    re.compile(r"^Voice-", re.IGNORECASE),
)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _norm_win(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _extended_path(path: Path) -> str:
    raw = os.path.abspath(str(path))
    if os.name == "nt" and not raw.startswith("\\\\?\\") and len(raw) >= 240:
        if raw.startswith("\\\\"):
            return "\\\\?\\UNC\\" + raw[2:]
        return "\\\\?\\" + raw
    return raw


def _parse_release_stand_key(name: str) -> tuple[tuple[int, ...], int, int, str] | None:
    m = RELEASE_STAND_RE.fullmatch(name)
    if not m:
        return None
    ver_raw = m.group("ver")
    if "." in ver_raw:
        ver_tuple = tuple(int(p) for p in ver_raw.split("."))
    elif ver_raw.startswith("09") and len(ver_raw) >= 3:
        ver_tuple = (0, 9, int(ver_raw[2:]))
    elif ver_raw.startswith("0") and len(ver_raw) >= 3:
        ver_tuple = (0, int(ver_raw[1]), int(ver_raw[2:]))
    else:
        ver_tuple = (int(ver_raw),)
    date_num = int(m.group("date"))
    rev_num = int(m.group("rev") or 0)
    return (ver_tuple, date_num, rev_num, name.lower())


def _is_reparse_or_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    if hasattr(path, "is_junction"):
        try:
            if path.is_junction():
                return True
        except OSError:
            return True
    return False


def _collect_docker_mount_paths(*, allow_skip: bool) -> tuple[list[tuple[str, str]], bool, list[str]]:
    """Query `docker inspect` for all container host mount/bind/compose paths (`[(cname, host_path), ...]`)."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return [], True, []

    try:
        ps = subprocess.run([docker_bin, "ps", "-aq"], capture_output=True, text=True, timeout=15)
    except Exception as exc:
        if allow_skip:
            return [], False, [f"docker ps skipped: {exc}"]
        raise RuntimeError(f"docker ps failed (use --skip-docker-check only if Docker is offline): {exc}") from exc

    if ps.returncode != 0:
        msg = (ps.stderr or ps.stdout or "").strip()
        if allow_skip:
            return [], False, [f"docker ps rc={ps.returncode}: {msg}"]
        raise RuntimeError(f"docker ps failed (rc={ps.returncode}): {msg}")

    cids = [line.strip() for line in ps.stdout.splitlines() if line.strip()]
    if not cids:
        return [], True, []

    insp = subprocess.run([docker_bin, "inspect", *cids], capture_output=True, text=True, encoding="utf-8", timeout=20)
    if insp.returncode != 0:
        msg = (insp.stderr or insp.stdout or "").strip()
        if allow_skip:
            return [], False, [f"docker inspect rc={insp.returncode}: {msg}"]
        raise RuntimeError(f"docker inspect failed (rc={insp.returncode}): {msg}")

    pairs: list[tuple[str, str]] = []
    for container in json.loads(insp.stdout):
        cname = str(container.get("Name", "")).lstrip("/")
        for mount in container.get("Mounts") or []:
            src = mount.get("Source")
            if src:
                pairs.append((cname, str(src)))
        for bind in (container.get("HostConfig") or {}).get("Binds") or []:
            raw = str(bind)
            if len(raw) >= 3 and raw[1] == ":" and raw[2] in ("\\", "/"):
                rest = raw[2:]
                host_part = raw[:2] + rest.split(":", 1)[0]
                pairs.append((cname, host_part))
        labels = (container.get("Config") or {}).get("Labels") or {}
        for lkey in ("com.docker.compose.project.working_dir", "com.docker.compose.project.config_files"):
            if lkey in labels and labels[lkey]:
                for piece in str(labels[lkey]).split(","):
                    if piece.strip():
                        pairs.append((cname, piece.strip()))
    return pairs, True, []


def _docker_protected_roots(lab_root: Path, *, allow_skip: bool) -> tuple[set[str], list[str], bool]:
    """Return top-level folder names (lowercase) inside lab_root referenced by any Docker container."""
    pairs, docker_ok, skip_notes = _collect_docker_mount_paths(allow_skip=allow_skip)
    if not docker_ok:
        return set(), skip_notes, False

    lab_norm = _norm_win(lab_root.resolve())
    lab_prefix = lab_norm.rstrip("\\/") + os.sep
    protected: set[str] = set()
    notes: list[str] = []

    for cname, host_path in pairs:
        norm = os.path.normcase(os.path.normpath(host_path))
        if norm == lab_norm:
            raise RuntimeError(f"Refusing cleanup: container {cname} mounts entire {lab_root}")
        if norm.startswith(lab_prefix):
            rel = norm[len(lab_prefix):]
            top = rel.split(os.sep, 1)[0]
            if top:
                protected.add(top.lower())
                notes.append(f"{top} <- docker:{cname} ({host_path})")

    return protected, sorted(set(notes)), True


_SEMVER_RE = re.compile(r"(?<!\d)(\d+\.\d+\.\d+)(?!\d)")
_COMPOSE_FILENAMES = frozenset({
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
})


def _semver_sort_key(path: Path) -> tuple[tuple[int, ...], float, str]:
    m = _SEMVER_RE.search(path.name)
    ver_t = tuple(int(x) for x in m.group(1).split(".")) if m else (0, 0, 0)
    try:
        mtime = float(path.stat().st_mtime)
    except OSError:
        mtime = 0.0
    return (ver_t, mtime, path.name.lower())


def _is_docker_protected_path(target: Path, docker_mount_norms: list[str]) -> bool:
    t_norm = _norm_win(target.resolve(strict=False))
    t_pref = t_norm.rstrip("\\/") + os.sep
    for m_norm in docker_mount_norms:
        m_pref = m_norm.rstrip("\\/") + os.sep
        if t_norm == m_norm or t_norm.startswith(m_pref) or m_norm.startswith(t_pref):
            return True
    return False


def _dir_has_compose_file(folder: Path) -> bool:
    try:
        for child in folder.iterdir():
            if child.is_file() and child.name.lower() in _COMPOSE_FILENAMES:
                return True
    except OSError:
        return True
    return False


def plan_appdata_history_cleanup(
    appdata_root: Path,
    *,
    keep_latest_catalogs: int = 2,
    skip_docker_check: bool = False,
) -> dict:
    """Safely plan cleanup of obsolete slots/zips in SkynetVS-Packages\\lab and old catalogs/deploys in SkynetVS-Server.

    Hard-protects: active & previous slots (`active.json`), 2 newest `.zip`, real Docker mounts (`docker inspect`),
    active `catalog`, compose directory inside `deploy`, latest `keep_latest_catalogs` releases,
    and NEVER touches `SkynetVS-Profiles` or `C:\\Project\\SkynetVS-Installers\\`.
    """
    keep_n = max(2, int(keep_latest_catalogs))
    root = Path(appdata_root).resolve(strict=False)
    keep_notes: list[tuple[str, str]] = []
    deletions: dict[str, list[Path]] = {
        "appdata_old_slot": [],
        "appdata_old_zip": [],
        "appdata_old_catalog": [],
        "appdata_old_deploy": [],
    }

    docker_pairs, docker_ok, docker_skip_notes = _collect_docker_mount_paths(allow_skip=skip_docker_check)
    docker_norms = [os.path.normcase(os.path.normpath(p)) for _c, p in docker_pairs]
    docker_notes: list[str] = list(docker_skip_notes)

    # 1. %LOCALAPPDATA%\SkynetVS-Packages\lab (NEVER SkynetVS-Profiles!)
    pkg_lab = root / "SkynetVS-Packages" / "lab"
    active_slot_tokens: set[str] = set()
    if pkg_lab.is_dir() and not _is_reparse_or_link(pkg_lab):
        def _inspect_slot_root(slot_root: Path) -> None:
            active_json = slot_root / "active.json"
            if not active_json.is_file() or _is_reparse_or_link(active_json):
                return
            try:
                doc = json.loads(active_json.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                keep_notes.append((str(slot_root), "unreadable-active-json"))
                return
            if not isinstance(doc, dict):
                keep_notes.append((str(slot_root), "invalid-active-json"))
                return
            protected_names: set[str] = set()
            for key in ("active", "previous"):
                val = doc.get(key)
                if isinstance(val, str) and val.strip():
                    low = val.strip().lower()
                    protected_names.add(low)
                    protected_names.add(low[:20])
                    protected_names.add(low[:16])
                    active_slot_tokens.add(low)
                    active_slot_tokens.add(low[:16])
                    active_slot_tokens.add(low[:20])
            for child in sorted(slot_root.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir():
                    continue
                if _is_reparse_or_link(child):
                    keep_notes.append((str(child), "symlink-or-junction"))
                    continue
                lname = child.name.lower()
                if lname in ("downloads", "cache", "tmp"):
                    continue
                is_slot_dir = (
                    lname.startswith("slot-")
                    or bool(re.fullmatch(r"[0-9a-f]{12,64}", lname))
                    or (child / "release.json").is_file()
                )
                if not is_slot_dir:
                    continue
                if lname in protected_names or any(lname.startswith(tok) for tok in protected_names if len(tok) >= 12):
                    keep_notes.append((str(child), "active-or-previous-slot"))
                elif _is_docker_protected_path(child, docker_norms):
                    keep_notes.append((str(child), "docker-mount"))
                else:
                    deletions["appdata_old_slot"].append(child)

        if (pkg_lab / "active.json").is_file():
            _inspect_slot_root(pkg_lab)
        for sub in sorted(pkg_lab.iterdir(), key=lambda p: p.name.lower()):
            if sub.is_dir() and not _is_reparse_or_link(sub) and (sub / "active.json").is_file():
                _inspect_slot_root(sub)

        # Collect .zip archives inside lab/ and lab/downloads/ — always keep >= 2 newest + active/previous
        zip_files: list[Path] = []
        for z_dir in (pkg_lab, pkg_lab / "downloads"):
            if z_dir.is_dir() and not _is_reparse_or_link(z_dir):
                for zf in z_dir.iterdir():
                    if zf.is_file() and not _is_reparse_or_link(zf) and zf.suffix.lower() == ".zip":
                        zip_files.append(zf)
        zip_files.sort(key=_semver_sort_key, reverse=True)
        for idx, zf in enumerate(zip_files):
            zlow = zf.name.lower()
            if idx < 2:
                keep_notes.append((str(zf), "latest-2-zip"))
            elif any(tok in zlow for tok in active_slot_tokens if len(tok) >= 12):
                keep_notes.append((str(zf), "active-or-previous-zip"))
            else:
                deletions["appdata_old_zip"].append(zf)

    # 2. %LOCALAPPDATA%\SkynetVS-Server (catalog-* & deploy/updates-*)
    srv_root = root / "SkynetVS-Server"
    if srv_root.is_dir() and not _is_reparse_or_link(srv_root):
        srv_norm = _norm_win(srv_root.resolve())
        srv_pref = srv_norm.rstrip("\\/") + os.sep
        for cname, host_path in docker_pairs:
            h_norm = os.path.normcase(os.path.normpath(host_path))
            if h_norm == srv_norm or h_norm.startswith(srv_pref):
                docker_notes.append(f"{host_path} <- docker:{cname}")

        catalog_dirs: list[Path] = []
        for child in sorted(srv_root.iterdir(), key=lambda p: p.name.lower()):
            lname = child.name.lower()
            if _is_reparse_or_link(child):
                keep_notes.append((str(child), "symlink-or-junction"))
                continue
            if lname == "catalog":
                keep_notes.append((str(child), "active-catalog"))
                continue
            if child.is_dir() and lname.startswith("catalog-"):
                catalog_dirs.append(child)
        catalog_dirs.sort(key=_semver_sort_key, reverse=True)
        for idx, cdir in enumerate(catalog_dirs):
            if _is_docker_protected_path(cdir, docker_norms):
                keep_notes.append((str(cdir), "docker-mount"))
            elif idx < keep_n:
                keep_notes.append((str(cdir), f"latest-{keep_n}-catalog"))
            else:
                deletions["appdata_old_catalog"].append(cdir)

        deploy_dir = srv_root / "deploy"
        if deploy_dir.is_dir() and not _is_reparse_or_link(deploy_dir):
            updates_dirs: list[Path] = []
            for child in sorted(deploy_dir.iterdir(), key=lambda p: p.name.lower()):
                lname = child.name.lower()
                if _is_reparse_or_link(child):
                    keep_notes.append((str(child), "symlink-or-junction"))
                    continue
                if child.is_dir() and _dir_has_compose_file(child):
                    keep_notes.append((str(child), "compose-dir"))
                    continue
                if child.is_dir() and lname.startswith("updates-"):
                    updates_dirs.append(child)
            updates_dirs.sort(key=_semver_sort_key, reverse=True)
            for idx, udir in enumerate(updates_dirs):
                if _is_docker_protected_path(udir, docker_norms):
                    keep_notes.append((str(udir), "docker-mount"))
                elif idx < keep_n:
                    keep_notes.append((str(udir), f"latest-{keep_n}-deploy"))
                else:
                    deletions["appdata_old_deploy"].append(udir)

    return {
        "appdata_root": root,
        "docker_ok": docker_ok,
        "docker_notes": sorted(set(docker_notes)),
        "keep": keep_notes,
        "deletions": deletions,
    }


def _rmtree_fast(path: Path) -> tuple[bool, str | None]:
    if _is_reparse_or_link(path):
        return False, "refused symlink/junction"

    def _on_error(func, fpath, exc):
        try:
            os.chmod(fpath, stat.S_IWRITE | stat.S_IREAD)
            func(fpath)
        except Exception:
            raise exc

    target_str = _extended_path(path)
    try:
        if path.is_dir():
            shutil.rmtree(target_str, onexc=_on_error)
        else:
            try:
                os.unlink(target_str)
            except PermissionError:
                os.chmod(target_str, stat.S_IWRITE | stat.S_IREAD)
                os.unlink(target_str)
        return True, None
    except Exception as exc:
        return False, str(exc)


def _format_gib(num_bytes: int) -> str:
    return f"{num_bytes / (1024 ** 3):.2f} GiB"


def plan_cleanup(
    lab_root: Path,
    *,
    keep_latest_stands: int,
    clean_sync_prototypes: bool,
    clean_stand_tmp: bool,
    skip_docker_check: bool,
) -> dict:
    if keep_latest_stands < 1:
        raise ValueError("--keep-latest-stands must be >= 1")
    if not lab_root.is_dir() or _is_reparse_or_link(lab_root):
        raise ValueError(f"Invalid lab root: {lab_root}")
    resolved = lab_root.resolve()
    if resolved == resolved.parent:
        raise ValueError(f"Refusing drive root: {resolved}")

    docker_protected, docker_notes, docker_ok = _docker_protected_roots(resolved, allow_skip=skip_docker_check)
    entries = list(resolved.iterdir())

    release_stands: list[tuple[tuple[tuple[int, ...], int, int, str], Path]] = []
    for entry in entries:
        if entry.is_dir():
            key = _parse_release_stand_key(entry.name)
            if key is not None:
                release_stands.append((key, entry))
    release_stands.sort(key=lambda item: item[0], reverse=True)
    kept_release_names = {entry.name.lower() for _, entry in release_stands[:keep_latest_stands]}

    keep: list[tuple[str, str]] = []
    unknown_keep: list[str] = []
    deletions: dict[str, list[Path]] = {
        "orphan_temp": [],
        "old_release_stand": [],
        "legacy_build_stand": [],
        "archived_research": [],
        "sync_prototype": [],
        "stand_tmp": [],
    }

    for entry in sorted(entries, key=lambda p: p.name.lower()):
        lname = entry.name.lower()
        if lname in docker_protected:
            keep.append((entry.name, "docker-mount"))
            continue
        if lname in PROTECTED_EXACT:
            keep.append((entry.name, "whitelist"))
            continue
        if any(lname.startswith(pref) for pref in PROTECTED_PREFIXES):
            keep.append((entry.name, "publish-receipt"))
            continue
        if lname in kept_release_names:
            keep.append((entry.name, f"latest-{keep_latest_stands}-release"))
            continue
        if _is_reparse_or_link(entry):
            keep.append((entry.name, "symlink-or-junction"))
            continue

        if any(lname.startswith(pref) for pref in ORPHAN_PREFIXES):
            deletions["orphan_temp"].append(entry)
        elif _parse_release_stand_key(entry.name) is not None:
            deletions["old_release_stand"].append(entry)
        elif any(pat.search(entry.name) for pat in LEGACY_BUILD_PATTERNS):
            deletions["legacy_build_stand"].append(entry)
        elif any(pat.search(entry.name) for pat in RESEARCH_PATTERNS):
            deletions["archived_research"].append(entry)
        else:
            unknown_keep.append(entry.name)
            keep.append((entry.name, "unknown-safe-keep"))

    if clean_sync_prototypes:
        proto_dir = resolved / "Sync" / "prototypes"
        if proto_dir.is_dir() and not _is_reparse_or_link(proto_dir):
            for child in sorted(proto_dir.iterdir(), key=lambda p: p.name.lower()):
                if not _is_reparse_or_link(child):
                    deletions["sync_prototype"].append(child)

    if clean_stand_tmp:
        for _, stand_dir in release_stands[:keep_latest_stands]:
            for sub in ("tmp", "_tmp"):
                tdir = stand_dir / sub
                if tdir.is_dir() and not _is_reparse_or_link(tdir):
                    for child in sorted(tdir.iterdir(), key=lambda p: p.name.lower()):
                        if not _is_reparse_or_link(child):
                            deletions["stand_tmp"].append(child)

    return {
        "lab_root": resolved,
        "total_top_level": len(entries),
        "docker_ok": docker_ok,
        "docker_notes": docker_notes,
        "keep": keep,
        "unknown_keep": unknown_keep,
        "deletions": deletions,
    }


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="ops/cleanup_lab.py",
        description="Безопасная гигиена D:\\SkynetVS-Lab и Sync\\prototypes (--dry-run по умолчанию).",
    )
    parser.add_argument("--lab-root", type=Path, default=DEFAULT_LAB_ROOT, help="Корень лабораторного стенда")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Только показать план без удаления (по умолчанию)")
    mode.add_argument("--apply", action="store_true", help="Выполнить удаление по плану")
    parser.add_argument(
        "--keep-latest-stands",
        type=int,
        default=2,
        help="Сколько последних релизных стендов Desktop*-Lab-* сохранять (по умолчанию 2)",
    )
    parser.add_argument("--no-sync-prototypes", action="store_true", help="Не очищать Sync\\prototypes\\*")
    parser.add_argument("--clean-stand-tmp", action="store_true", help="Очистить tmp/_tmp внутри сохранённых стендов")
    parser.add_argument(
        "--clean-appdata-history",
        action="store_true",
        help="Опционально проверить/очистить старые слоты/.zip и старые catalog-*/deploy/updates-* в %%LOCALAPPDATA%%",
    )
    parser.add_argument(
        "--appdata-only",
        action="store_true",
        help="Очищать только историю пакетов/каталогов в %%LOCALAPPDATA%%, не трогая стенды D:\\SkynetVS-Lab",
    )
    parser.add_argument(
        "--keep-latest-catalogs",
        type=int,
        default=2,
        help="Сколько последних релизных catalog-*/updates-* сохранять при --clean-appdata-history (по умолчанию 2)",
    )
    parser.add_argument(
        "--appdata-root",
        type=Path,
        default=None,
        help="Явный корень LocalAppData (по умолчанию %%LOCALAPPDATA%%)",
    )
    parser.add_argument("--skip-docker-check", action="store_true", help="Пропустить проверку docker inspect при сбое")
    parser.add_argument("--workers", type=int, default=8, help="Потоки удаления (по умолчанию 8)")
    args = parser.parse_args(argv)

    apply_mode = bool(args.apply)
    appdata_only = bool(args.appdata_only)
    want_appdata = bool(args.clean_appdata_history or appdata_only)
    raw_ad = args.appdata_root or (Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA") else None)

    if appdata_only:
        disk_probe_root = raw_ad if (raw_ad is not None and raw_ad.is_dir()) else args.lab_root
        usage_before = shutil.disk_usage(disk_probe_root)
        plan = {
            "lab_root": disk_probe_root.resolve() if disk_probe_root.exists() else disk_probe_root,
            "total_top_level": 0,
            "docker_ok": True,
            "docker_notes": [],
            "keep": [],
            "unknown_keep": [],
            "deletions": {},
        }
    else:
        disk_probe_root = args.lab_root
        usage_before = shutil.disk_usage(disk_probe_root)
        plan = plan_cleanup(
            args.lab_root,
            keep_latest_stands=args.keep_latest_stands,
            clean_sync_prototypes=not args.no_sync_prototypes,
            clean_stand_tmp=args.clean_stand_tmp,
            skip_docker_check=args.skip_docker_check,
        )

    deletions: dict[str, list[Path]] = plan["deletions"]
    appdata_plan: dict | None = None
    if want_appdata:
        if raw_ad is not None and raw_ad.is_dir():
            appdata_plan = plan_appdata_history_cleanup(
                raw_ad,
                keep_latest_catalogs=args.keep_latest_catalogs,
                skip_docker_check=args.skip_docker_check,
            )
            for k, v in appdata_plan["deletions"].items():
                deletions[k] = v
            for note in appdata_plan["docker_notes"]:
                if note not in plan["docker_notes"]:
                    plan["docker_notes"].append(note)
            if not appdata_plan["docker_ok"]:
                plan["docker_ok"] = False

    all_targets = [p for group in deletions.values() for p in group]

    print(f"=== SkynetVS Lab Cleanup ({'APPLY' if apply_mode else 'DRY-RUN'}) ===")
    print(f"Корень: {plan['lab_root']}")
    print(f"Элементов верхнего уровня ДО: {plan['total_top_level']}")
    print(f"Свободно на диске ДО: {_format_gib(usage_before.free)} ({usage_before.free:,} Б)")
    print(f"Docker-проверка: {'OK' if plan['docker_ok'] else 'SKIPPED'} (монтирований в Lab: {len(plan['docker_notes'])})")
    for note in plan["docker_notes"]:
        print(f"  [DOCKER-LOCK] {note}")

    print(f"\nЗащищённые элементы верхнего уровня ({len(plan['keep'])}):")
    for name, reason in plan["keep"]:
        print(f"  [KEEP:{reason:<17}] {name}")

    if plan["unknown_keep"]:
        print(f"\nВНИМАНИЕ: неизвестные элементы сохранены по умолчанию ({len(plan['unknown_keep'])}):")
        for name in plan["unknown_keep"]:
            print(f"  ? {name}")

    print("\nПлан удаления по категориям:")
    for cat, items in deletions.items():
        print(f"  {cat:<20}: {len(items)}")
        if cat != "orphan_temp" and items:
            preview = ", ".join(p.name for p in items[:8])
            suffix = f" ... (+{len(items) - 8})" if len(items) > 8 else ""
            print(f"    -> {preview}{suffix}")
    print(f"Всего элементов к удалению: {len(all_targets)}")

    if not apply_mode:
        print("\nРежим --dry-run: ничего не удалено. Для применения добавьте --apply.")
        return 0

    removed = 0
    errors: list[tuple[Path, str]] = []
    workers = max(1, min(16, args.workers))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for target, (ok, err) in zip(all_targets, pool.map(_rmtree_fast, all_targets)):
            if ok:
                removed += 1
            else:
                errors.append((target, err or "unknown error"))

    usage_after = shutil.disk_usage(disk_probe_root)
    freed = usage_after.free - usage_before.free
    remaining_top = (
        sorted(p.name for p in plan["lab_root"].iterdir())
        if (not appdata_only and plan["lab_root"].is_dir())
        else []
    )

    print("\n=== ИТОГ ОЧИСТКИ ===")
    print(f"Удалено элементов: {removed} из {len(all_targets)} (ошибок: {len(errors)})")
    if errors:
        for path, err in errors[:20]:
            print(f"  [ERROR] {path}: {err}")
    print(f"Свободно на диске ПОСЛЕ: {_format_gib(usage_after.free)} ({usage_after.free:,} Б)")
    print(f"Освобождено: {_format_gib(freed)} ({freed:,} Б)")
    print(f"Элементов верхнего уровня ПОСЛЕ: {len(remaining_top)}")
    for name in remaining_top:
        print(f"  - {name}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
