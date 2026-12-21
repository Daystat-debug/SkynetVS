"""Fast stdlib domain context router for SkynetVS (no app imports, <100 ms)."""
import argparse
import fnmatch
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/project/manifest.json"


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _load_manifest() -> dict:
    return json.loads(MANIFEST.read_bytes().decode("utf-8"))


def _normalize_relpath(raw: str) -> str:
    text = raw.strip().strip('"').strip("'").replace("\\", "/")
    if not text:
        return ""
    p = Path(text)
    if p.is_absolute():
        try:
            text = p.resolve().relative_to(ROOT.resolve()).as_posix()
        except ValueError:
            text = p.as_posix()
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/")


def _matches_pattern(path: str, pattern: str) -> bool:
    pat = pattern.split(" (", 1)[0].strip().replace("\\", "/")
    if not pat:
        return False
    if pat.endswith("/*"):
        prefix = pat[:-1]
        return path.startswith(prefix) or fnmatch.fnmatchcase(path, pat)
    return path == pat or fnmatch.fnmatchcase(path, pat)


def _dedup(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _print_list(domains: dict) -> None:
    print(f"SkynetVS · домены контекста ({len(domains)}):")
    for name, info in domains.items():
        live = "LIVE" if info.get("live_check_required") else "offline"
        print(f"  {name:<18} [{live:<7}] {info['description']}")


def _print_domain(name: str, info: dict) -> None:
    live = "ДА (требуется предварительное разрешение Сергея)" if info.get("live_check_required") else "нет (достаточно офлайн-проверок)"
    print(f"=== Домен: {name} ===")
    print(f"Описание: {info['description']}")
    print(f"Живая проверка Win11: {live}")
    print(f"Профильные правила: {info['rules_doc']}")
    print("Читать в первую очередь (read_first):")
    for item in info.get("read_first", []):
        print(f"  - {item}")
    print("Заморожено (НЕ ТРОГАТЬ без отдельного решения):")
    for item in info.get("frozen_do_not_touch", []):
        print(f"  - {item}")
    print("Пины verification/audit.py:")
    for item in info.get("audit_pins", []):
        print(f"  - {item}")
    print("Быстрые проверки (Fast Path):")
    for cmd in info.get("fast_checks", []):
        print(f"  {cmd}")


def _resolve_files(paths: list[str], domains: dict) -> tuple[list[str], list[str], list[str]]:
    norm_paths = [_normalize_relpath(p) for p in paths if _normalize_relpath(p)]
    matched_domains = []
    unmatched = []
    frozen_hits = []
    for rel in norm_paths:
        hit_any = False
        for name, info in domains.items():
            patterns = list(info.get("read_first", [])) + list(info.get("file_patterns", []))
            if any(_matches_pattern(rel, pat) for pat in patterns):
                if name not in matched_domains:
                    matched_domains.append(name)
                hit_any = True
            for fpat in info.get("frozen_do_not_touch", []):
                if _matches_pattern(rel, fpat):
                    frozen_hits.append(f"{rel} (правило домена {name}: {fpat})")
        if not hit_any:
            unmatched.append(rel)
    return matched_domains, _dedup(frozen_hits), unmatched


def _print_files_report(paths: list[str], domains: dict) -> int:
    matched, frozen_hits, unmatched = _resolve_files(paths, domains)
    print(f"=== Маршрутизация по файлам ({len(paths)}) ===")
    if frozen_hits:
        print("ВНИМАНИЕ! Затронуты замороженные пути:")
        for hit in frozen_hits:
            print(f"  ! {hit}")
    if not matched:
        print("Затронутые домены: не определены автоматически.")
        if unmatched:
            print("Нераспознанные пути:", ", ".join(unmatched))
        print("Подсказка: проверьте `ops/context.py --list` или `ops/nav.py <символ>`.")
        return 0
    print("Затронутые домены:", ", ".join(matched))
    if unmatched:
        print("Пути вне таблицы доменов:", ", ".join(unmatched))

    rules = _dedup([domains[d]["rules_doc"] for d in matched])
    read_first = _dedup([p for d in matched for p in domains[d].get("read_first", [])])
    frozen = _dedup([p for d in matched for p in domains[d].get("frozen_do_not_touch", [])])
    pins = _dedup([p for d in matched for p in domains[d].get("audit_pins", [])])
    checks = _dedup([c for d in matched for c in domains[d].get("fast_checks", [])])
    live = any(domains[d].get("live_check_required") for d in matched)

    print(f"Живая проверка Win11: {'ДА (нужно предварительное разрешение Сергея)' if live else 'нет'}")
    print("Профильные правила:")
    for item in rules:
        print(f"  - {item}")
    print("Минимальный набор чтения (read_first):")
    for item in read_first:
        print(f"  - {item}")
    print("Заморожено (НЕ ТРОГАТЬ):")
    for item in frozen:
        print(f"  - {item}")
    print("Пины verification/audit.py:")
    for item in pins:
        print(f"  - {item}")
    print("Быстрые проверки (Fast Path):")
    for cmd in checks:
        print(f"  {cmd}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="ops/context.py",
        description="Доменный роутер контекста SkynetVS (manifest.json).",
    )
    parser.add_argument("domain_pos", nargs="?", help="Имя домена (например: nlu, voice-tts, ui-stage)")
    parser.add_argument("--list", action="store_true", help="Показать список всех доменов")
    parser.add_argument("--domain", "-d", dest="domain_opt", help="Имя домена")
    parser.add_argument("--files", "-f", nargs="+", metavar="PATH", help="Определить домены по путям файлов")
    args = parser.parse_args(argv)

    data = _load_manifest()
    domains = data["domains"]

    if args.list:
        _print_list(domains)
        return 0
    if args.files:
        return _print_files_report(args.files, domains)

    domain = args.domain_opt or args.domain_pos
    if not domain:
        _print_list(domains)
        return 0
    if domain not in domains:
        print(f"Неизвестный домен: {domain}", file=sys.stderr)
        print("Доступные домены:", ", ".join(domains), file=sys.stderr)
        return 2
    _print_domain(domain, domains[domain])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
