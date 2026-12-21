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


def _docker_protected_roots(lab_root: Path, *, allow_skip: bool) -> tuple[set[str], list[str], bool]:
    """Return top-level folder names (lowercase) inside lab_root referenced by any Docker container."""
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return set(), [], True

    try:
        ps = subprocess.run([docker_bin, "ps", "-aq"], capture_output=True, text=True, timeout=15)
    except Exception as exc:
        if allow_skip:
            return set(), [f"docker ps skipped: {exc}"], False
        raise RuntimeError(f"docker ps failed (use --skip-docker-check only if Docker is offline): {exc}") from exc

    if ps.returncode != 0:
        msg = (ps.stderr or ps.stdout or "").strip()
        if allow_skip:
            return set(), [f"docker ps rc={ps.returncode}: {msg}"], False
        raise RuntimeError(f"docker ps failed (rc={ps.returncode}): {msg}")

    cids = [line.strip() for line in ps.stdout.splitlines() if line.strip()]
    if not cids:
        return set(), [], True

    insp = subprocess.run([docker_bin, "inspect", *cids], capture_output=True, text=True, encoding="utf-8", timeout=20)
    if insp.returncode != 0:
        msg = (insp.stderr or insp.stdout or "").strip()
        if allow_skip:
            return set(), [f"docker inspect rc={insp.returncode}: {msg}"], False
        raise RuntimeError(f"docker inspect failed (rc={insp.returncode}): {msg}")

    lab_norm = _norm_win(lab_root.resolve())
    lab_prefix = lab_norm.rstrip("\\/") + os.sep
    protected: set[str] = set()
    notes: list[str] = []

    for container in json.loads(insp.stdout):
        cname = str(container.get("Name", "")).lstrip("/")
        candidates: list[str] = []
        for mount in container.get("Mounts") or []:
            src = mount.get("Source")
            if src:
                candidates.append(str(src))
        for bind in (container.get("HostConfig") or {}).get("Binds") or []:
            raw = str(bind)
            # Windows bind format: C:\path:/dest:ro or D:\path:/dest
            if len(raw) >= 3 and raw[1] == ":" and raw[2] in ("\\", "/"):
                rest = raw[2:]
                host_part = raw[:2] + rest.split(":", 1)[0]
                candidates.append(host_part)
        labels = (container.get("Config") or {}).get("Labels") or {}
        for lkey in ("com.docker.compose.project.working_dir", "com.docker.compose.project.config_files"):
            if lkey in labels and labels[lkey]:
                for piece in str(labels[lkey]).split(","):
                    if piece.strip():
                        candidates.append(piece.strip())

        for host_path in candidates:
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
    parser.add_argument("--skip-docker-check", action="store_true", help="Пропустить проверку docker inspect при сбое")
    parser.add_argument("--workers", type=int, default=8, help="Потоки удаления (по умолчанию 8)")
    args = parser.parse_args(argv)

    apply_mode = bool(args.apply)
    usage_before = shutil.disk_usage(args.lab_root)

    plan = plan_cleanup(
        args.lab_root,
        keep_latest_stands=args.keep_latest_stands,
        clean_sync_prototypes=not args.no_sync_prototypes,
        clean_stand_tmp=args.clean_stand_tmp,
        skip_docker_check=args.skip_docker_check,
    )

    deletions: dict[str, list[Path]] = plan["deletions"]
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

    usage_after = shutil.disk_usage(plan["lab_root"])
    freed = usage_after.free - usage_before.free
    remaining_top = sorted(p.name for p in plan["lab_root"].iterdir())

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
