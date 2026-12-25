"""Fast stdlib domain context router & project-map validator for SkynetVS (Staged Loading 2.0, <100-150 ms)."""
import fnmatch
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_REL = "docs/project/manifest.json"
MANIFEST = ROOT / MANIFEST_REL

AGENTS_END_MARKER = "<!-- End of SkynetVS root instructions -->"
DOC_BYTE_BUDGETS: tuple[tuple[str, int], ...] = (
    ("AGENTS.md", 16_384),
    ("docs/project/README.md", 16_384),
    ("docs/project/backlog.md", 38_912),
)

OUTLINE_MIN_LINES = 400
MONOLITH_MIN_LINES = 1200

_SECTION_RULE_RE = re.compile(r"^\s*#\s*[-=]{3,}\s*$")
_SECTION_INLINE_RE = re.compile(r"^\s*#\s*[-=]{3,}\s*([^\-=\s].*?)\s*(?:[-=]{3,}\s*)?$")
_SECTION_TITLE_RE = re.compile(r"^\s*#\s*([^\-=\s].+?)\s*$")
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_MD_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_MD_LINK_RE = re.compile(r"(?<!\!)\[([^\]]+)\]\(([^)]+)\)")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_CMD_SCRIPT_RE = re.compile(r"(?<![A-Za-z0-9_./-])((?:verification|ops)/[A-Za-z0-9_./-]+\.py|sv\.py)\b")
_PM_CODE_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z0-9_.-]+\.(?:py|json)(?![A-Za-z0-9_])")
_WILDCARD_CHARS = ("*", "?", "[")


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _manifest_path(root: Path = ROOT) -> Path:
    return root / MANIFEST_REL


def _load_manifest(root: Path = ROOT) -> dict:
    return json.loads(_manifest_path(root).read_bytes().decode("utf-8"))


def _normalize_relpath(raw: str, root: Path = ROOT) -> str:
    text = raw.strip().strip('"').strip("'").replace("\\", "/")
    if not text:
        return ""
    if os.path.isabs(text):
        try:
            text = Path(text).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            text = Path(text).as_posix()
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/")


def _clean_pattern(pattern: str) -> str:
    return pattern.split(" (", 1)[0].strip().replace("\\", "/").rstrip("/")


def _has_wildcard(pattern: str) -> bool:
    return any(ch in pattern for ch in _WILDCARD_CHARS)


def _matches_pattern(path: str, pattern: str) -> bool:
    pat = _clean_pattern(pattern)
    if not pat:
        return False
    if pat.endswith("/*"):
        prefix = pat[:-1]
        return path.startswith(prefix) or fnmatch.fnmatchcase(path, pat)
    if path == pat or fnmatch.fnmatchcase(path, pat):
        return True
    if not _has_wildcard(pat) and path.startswith(pat + "/"):
        return True
    return False


def _dedup(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _walk_files(base_dir: Path, root: Path) -> list[str]:
    """Fast os.walk returning POSIX paths relative to root, pruning __pycache__."""
    if not base_dir.is_dir():
        return []
    root_str = str(root)
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base_dir):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for fname in filenames:
            rel = os.path.relpath(os.path.join(dirpath, fname), root_str).replace("\\", "/")
            out.append(rel)
    out.sort()
    return out


# ---------------------------------------------------------------------------
# AST & Markdown dynamic line-range outlines (Staged Loading 2.0)
# ---------------------------------------------------------------------------

def _extract_py_sections(lines: list[str]) -> list[tuple[int, int, str]]:
    """Extract `# ---` comment section banners with [start, end] 1-based line spans."""
    raw_starts: list[tuple[int, str]] = []
    n = len(lines)
    i = 0
    while i < n:
        line = lines[i]
        if "#" not in line:
            i += 1
            continue
        m_inline = _SECTION_INLINE_RE.match(line)
        if m_inline:
            title = m_inline.group(1).strip()
            if title:
                raw_starts.append((i + 1, title))
            i += 1
            continue
        if _SECTION_RULE_RE.match(line) and i + 1 < n:
            m_title = _SECTION_TITLE_RE.match(lines[i + 1])
            if m_title:
                title = m_title.group(1).strip()
                if title:
                    raw_starts.append((i + 1, title))
                i += 2
                if i < n and _SECTION_RULE_RE.match(lines[i]):
                    i += 1
                continue
        i += 1

    sections: list[tuple[int, int, str]] = []
    for idx, (start, title) in enumerate(raw_starts):
        end = raw_starts[idx + 1][0] - 1 if idx + 1 < len(raw_starts) else n
        while end > start and not lines[end - 1].strip():
            end -= 1
        sections.append((start, max(start, end), title))
    return sections


_PY_CLASS_RE = re.compile(r"^class\s+([A-Za-z_]\w*)\b")
_PY_FUNC_RE = re.compile(r"^(?:async\s+)?def\s+([A-Za-z_]\w*)\b")
_PY_METHOD_RE = re.compile(r"^[ \t]+(?:async\s+)?def\s+([A-Za-z_]\w*)\b")
_PY_DELIM_SCAN_RE = re.compile(
    r'"""|\'\'\'|"[^"\\\n]*(?:\\.[^"\\\n]*)*"|\'[^\'\\\n]*(?:\\.[^\'\\\n]*)*\'|#[^\n]*|[()[\]{}]'
)


def _scan_line_delims(line: str, in_triple: str | None, paren_depth: int) -> tuple[str | None, int]:
    """Advance multiline string & bracket nesting state for one Python line."""
    pos = 0
    n = len(line)
    while pos < n:
        if in_triple is not None:
            idx = line.find(in_triple, pos)
            if idx < 0:
                return in_triple, paren_depth
            bs = 0
            k = idx - 1
            while k >= pos and line[k] == "\\":
                bs += 1
                k -= 1
            if bs % 2 == 1:
                pos = idx + 1
                continue
            in_triple = None
            pos = idx + 3
            continue
        m = _PY_DELIM_SCAN_RE.search(line, pos)
        if not m:
            return None, paren_depth
        tok = m.group(0)
        ch = tok[0]
        if ch == "#":
            return None, paren_depth
        if tok in ('"""', "'''"):
            in_triple = tok
        elif ch in "([{":
            paren_depth += 1
        elif ch in ")]}":
            if paren_depth > 0:
                paren_depth -= 1
        pos = m.end()
    return in_triple, paren_depth


def _parse_py_structure(text: str) -> tuple[int, list[dict], list[dict], list[tuple[int, int, str]]]:
    """Fast single-pass structural parser for top-level classes, direct methods, top funcs, and # banners."""
    lines = text.splitlines()
    total = len(lines)
    sections = _extract_py_sections(lines)

    classes: list[dict] = []
    funcs: list[dict] = []
    in_triple: str | None = None
    paren_depth = 0
    open_cls: dict | None = None
    cls_body_indent: int | None = None
    open_method: dict | None = None
    open_func: dict | None = None

    for lineno, line in enumerate(lines, 1):
        if in_triple is not None:
            if open_cls is not None:
                open_cls["end"] = lineno
            if open_method is not None:
                open_method["end"] = lineno
            if open_func is not None:
                open_func["end"] = lineno
            if in_triple in line:
                in_triple, paren_depth = _scan_line_delims(line, in_triple, paren_depth)
            continue

        if paren_depth > 0:
            stripped = line.lstrip(" \t")
            if stripped and stripped[0] != "#":
                if open_cls is not None:
                    open_cls["end"] = lineno
                if open_method is not None:
                    open_method["end"] = lineno
                if open_func is not None:
                    open_func["end"] = lineno
            in_triple, paren_depth = _scan_line_delims(line, None, paren_depth)
            continue

        stripped = line.lstrip(" \t")
        if not stripped or stripped[0] == "#":
            continue

        indent = len(line) - len(stripped)
        if indent == 0:
            open_method = None
            open_cls = None
            cls_body_indent = None
            open_func = None
            if stripped.startswith("class "):
                m = _PY_CLASS_RE.match(line)
                if m:
                    open_cls = {
                        "name": m.group(1),
                        "start": lineno,
                        "end": lineno,
                        "span": 1,
                        "methods": [],
                    }
                    classes.append(open_cls)
            elif stripped.startswith(("def ", "async def ")):
                m = _PY_FUNC_RE.match(line)
                if m:
                    open_func = {
                        "name": m.group(1),
                        "start": lineno,
                        "end": lineno,
                        "span": 1,
                    }
                    funcs.append(open_func)
        else:
            if open_cls is not None:
                if cls_body_indent is None:
                    cls_body_indent = indent
                if indent <= cls_body_indent:
                    open_method = None
                    if indent == cls_body_indent and stripped.startswith(("def ", "async def ")):
                        m = _PY_METHOD_RE.match(line)
                        if m:
                            m_name = m.group(1)
                            open_method = {
                                "name": m_name,
                                "qualname": f"{open_cls['name']}.{m_name}",
                                "start": lineno,
                                "end": lineno,
                                "span": 1,
                            }
                            open_cls["methods"].append(open_method)
                open_cls["end"] = lineno
                if open_method is not None:
                    open_method["end"] = lineno
            elif open_func is not None:
                open_func["end"] = lineno

        # Fast-path: only invoke delimiter scanner if line can open a triple-quote or unbalance brackets.
        if (
            '"""' in line
            or "'''" in line
            or line.count("(") != line.count(")")
            or line.count("[") != line.count("]")
            or line.count("{") != line.count("}")
            or (("#" in line or '"' in line or "'" in line) and any(c in line for c in "([{"))
        ):
            in_triple, paren_depth = _scan_line_delims(line, None, 0)

    for cls in classes:
        cls["span"] = cls["end"] - cls["start"] + 1
        for m in cls["methods"]:
            m["span"] = m["end"] - m["start"] + 1
    for fn in funcs:
        fn["span"] = fn["end"] - fn["start"] + 1

    return total, classes, funcs, sections


def _select_key_methods(methods: list[dict], max_items: int = 24) -> list[dict]:
    """Select key methods from a giant class in source order so agents read 80-150 lines."""
    if not methods:
        return []
    if len(methods) <= 16:
        return methods
    candidates = [
        m for m in methods
        if (not m["name"].startswith("_") and m["span"] >= 15)
        or m["name"] == "__init__"
        or m["span"] >= 40
    ]
    if len(candidates) < 8:
        candidates = sorted(methods, key=lambda m: (-m["span"], m["start"]))[:min(len(methods), 16)]
    elif len(candidates) > max_items:
        candidates = sorted(
            candidates,
            key=lambda m: (
                0 if (not m["name"].startswith("_") or m["name"] == "__init__") else 1,
                -m["span"],
                m["start"],
            ),
        )[:max_items]
    return sorted(candidates, key=lambda m: m["start"])


def _select_top_funcs(funcs: list[dict], max_items: int = 22, min_span: int = 25) -> list[dict]:
    if not funcs:
        return []
    large = [f for f in funcs if f["span"] >= min_span or (not f["name"].startswith("_") and f["span"] >= 15)]
    if not large:
        large = [f for f in funcs if f["span"] >= 10]
    if len(large) > max_items:
        large = sorted(
            large,
            key=lambda f: (0 if not f["name"].startswith("_") else 1, -f["span"], f["start"]),
        )[:max_items]
    return sorted(large, key=lambda f: f["start"])


def _format_py_outline(path: Path) -> tuple[int, list[str]]:
    """Build compact outline lines for a .py file if it exceeds OUTLINE_MIN_LINES."""
    if not path.is_file() or path.suffix.lower() != ".py":
        return 0, []
    raw = path.read_bytes()
    # Fast line count check before calling ast.parse on small files.
    approx_lines = raw.count(b"\n") + (0 if raw.endswith(b"\n") else (1 if raw else 0))
    if approx_lines <= OUTLINE_MIN_LINES:
        return approx_lines, []

    text = raw.decode("utf-8", errors="replace")
    total, classes, funcs, sections = _parse_py_structure(text)
    if total <= OUTLINE_MIN_LINES:
        return total, []

    out: list[str] = []
    large_classes = [c for c in classes if c["span"] >= 250]
    is_multi_class = len(large_classes) >= 3
    is_monolith = total > MONOLITH_MIN_LINES and not is_multi_class

    if sections and (is_monolith or len(classes) <= 2):
        for s_start, s_end, title in sections:
            out.append(f"      # {title} [L{s_start}-L{s_end}]")

    if is_multi_class:
        for cls in classes:
            out.append(f"      class {cls['name']} [L{cls['start']}-L{cls['end']}]")
        for fn in _select_top_funcs(funcs, max_items=12, min_span=30):
            out.append(f"      def {fn['name']} [L{fn['start']}-L{fn['end']}]")
    elif is_monolith:
        for cls in classes:
            if cls["span"] < 12 and cls["name"].startswith("_"):
                continue
            out.append(f"      class {cls['name']} [L{cls['start']}-L{cls['end']}]")
            if cls["span"] >= 350 and cls["methods"]:
                for m in _select_key_methods(cls["methods"], max_items=24):
                    out.append(f"        .{m['name']} [L{m['start']}-L{m['end']}]")
        for fn in _select_top_funcs(funcs, max_items=22, min_span=25):
            out.append(f"      def {fn['name']} [L{fn['start']}-L{fn['end']}]")
    else:
        for cls in classes:
            out.append(f"      class {cls['name']} [L{cls['start']}-L{cls['end']}]")
            if cls["span"] >= 600 and cls["methods"]:
                for m in _select_key_methods(cls["methods"], max_items=12):
                    out.append(f"        .{m['name']} [L{m['start']}-L{m['end']}]")
        for fn in _select_top_funcs(funcs, max_items=16, min_span=20):
            out.append(f"      def {fn['name']} [L{fn['start']}-L{fn['end']}]")

    return total, out


def _extract_md_headings(text: str) -> list[dict]:
    """Extract Markdown headings outside fenced code blocks with [start, end] 1-based spans."""
    lines = text.splitlines()
    total = len(lines)
    raw: list[dict] = []
    fence_char = ""
    fence_len = 0

    for idx, line in enumerate(lines, 1):
        m_fence = _MD_FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len:
                fence_char = ""
                fence_len = 0
                continue
        if fence_char:
            continue
        if not line.startswith("#"):
            continue
        m_head = _MD_HEADING_RE.match(line)
        if m_head:
            level = len(m_head.group(1))
            title = m_head.group(2).strip()
            raw.append({
                "level": level,
                "title": title,
                "raw": f"{'#' * level} {title}",
                "start": idx,
                "end": total,
            })

    for i, item in enumerate(raw):
        end = total
        for j in range(i + 1, len(raw)):
            if raw[j]["level"] <= item["level"]:
                end = raw[j]["start"] - 1
                break
        while end > item["start"] and not lines[end - 1].strip():
            end -= 1
        item["end"] = max(item["start"], end)
    return raw


def _format_md_outline(path: Path) -> list[str]:
    if not path.is_file() or path.suffix.lower() != ".md":
        return []
    text = path.read_bytes().decode("utf-8", errors="replace")
    headings = _extract_md_headings(text)
    out: list[str] = []
    for h in headings:
        if h["level"] in (2, 3):
            indent = "      " if h["level"] == 2 else "        "
            out.append(f"{indent}{h['raw']} [L{h['start']}-L{h['end']}]")
    return out


def _github_slug(text: str) -> str:
    """Compute GitHub-compatible heading anchor slug (UTF-8 Cyrillic + Latin)."""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    s = s.replace("`", "")
    s = re.sub(r"</?[A-Za-z][^>]*>", "", s)
    s = re.sub(r"(\*\*|__|~~)", "", s)
    s = s.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE)
    s = s.replace(" ", "-")
    return s


def _md_heading_slugs(path: str, cache: dict[str, set[str]]) -> set[str]:
    key = os.path.normcase(path)
    if key in cache:
        return cache[key]
    text = Path(path).read_bytes().decode("utf-8", errors="replace")
    headings = _extract_md_headings(text)
    counts: dict[str, int] = {}
    slugs: set[str] = set()
    for h in headings:
        base = _github_slug(h["title"])
        n = counts.get(base, 0)
        counts[base] = n + 1
        slugs.add(base if n == 0 else f"{base}-{n}")
    cache[key] = slugs
    return slugs


# ---------------------------------------------------------------------------
# Pattern expansion & file resolution
# ---------------------------------------------------------------------------

def _expand_pattern_files(pattern: str, root: Path = ROOT) -> list[str]:
    pat = _clean_pattern(pattern)
    if not pat:
        return []
    if not _has_wildcard(pat):
        target = root / pat
        if target.is_file():
            return [pat]
        if target.is_dir():
            return _walk_files(target, root)
        return []

    parts = pat.split("/")
    base_parts: list[str] = []
    for part in parts:
        if _has_wildcard(part):
            break
        base_parts.append(part)
    base_dir = root / "/".join(base_parts) if base_parts else root
    if not base_dir.is_dir():
        return []
    return [rel for rel in _walk_files(base_dir, root) if _matches_pattern(rel, pat)]


def _match_frozen(
    norm_paths: list[str],
    domains: dict,
    frozen_paths_14: list[str],
    check_domains: list[str] | None = None,
) -> list[str]:
    hits: list[str] = []
    target_domains = check_domains if check_domains is not None else list(domains.keys())
    for rel in norm_paths:
        for fp in frozen_paths_14:
            if _matches_pattern(rel, fp):
                hits.append(f"{rel} (frozen_paths_14: {fp})")
        for name in target_domains:
            info = domains.get(name, {})
            for fpat in info.get("frozen_do_not_touch", []):
                if _matches_pattern(rel, fpat):
                    hits.append(f"{rel} (правило домена {name}: {fpat})")
    return _dedup(hits)


def _resolve_files(
    paths: list[str],
    domains: dict,
    frozen_paths_14: list[str] | None = None,
    root: Path = ROOT,
) -> tuple[list[str], list[str], list[str]]:
    norm_paths = _dedup([_normalize_relpath(p, root) for p in paths if _normalize_relpath(p, root)])
    matched_domains: list[str] = []
    unmatched: list[str] = []
    for rel in norm_paths:
        hit_any = False
        for name, info in domains.items():
            patterns = list(info.get("read_first", [])) + list(info.get("file_patterns", []))
            if info.get("rules_doc"):
                patterns.append(info["rules_doc"])
            if any(_matches_pattern(rel, pat) for pat in patterns):
                if name not in matched_domains:
                    matched_domains.append(name)
                hit_any = True
        if not hit_any:
            unmatched.append(rel)
    frozen_hits = _match_frozen(norm_paths, domains, frozen_paths_14 or [])
    return matched_domains, frozen_hits, unmatched


# ---------------------------------------------------------------------------
# Heading / symbol search (`--heading`)
# ---------------------------------------------------------------------------

def _collect_heading_candidates(
    data: dict,
    domain: str | None,
    files: list[str] | None,
    root: Path = ROOT,
) -> list[str]:
    domains = data["domains"]
    raw_rels: list[str] = []
    if files:
        for f in files:
            rel = _normalize_relpath(f, root)
            if rel and (root / rel).is_file():
                raw_rels.append(rel)
    elif domain:
        info = domains[domain]
        if info.get("rules_doc"):
            raw_rels.append(info["rules_doc"])
        raw_rels.extend(info.get("read_first", []))
        for pat in info.get("file_patterns", []):
            raw_rels.extend(_expand_pattern_files(pat, root))
    else:
        for info in domains.values():
            if info.get("rules_doc"):
                raw_rels.append(info["rules_doc"])
            raw_rels.extend(info.get("read_first", []))
        if (root / "AGENTS.md").is_file():
            raw_rels.append("AGENTS.md")
        for md_dir in ("docs/project", "docs/project/rules", "docs/project/history"):
            dpath = root / md_dir
            if dpath.is_dir():
                for fname in sorted(os.listdir(dpath)):
                    if fname.lower().endswith(".md"):
                        raw_rels.append(f"{md_dir}/{fname}")
        for py_root in ("src/skynet", "ops"):
            for rel in _walk_files(root / py_root, root):
                if rel.lower().endswith(".py"):
                    raw_rels.append(rel)
        if (root / "verification/audit.py").is_file():
            raw_rels.append("verification/audit.py")

    out: list[str] = []
    seen = set()
    for rel in raw_rels:
        norm = _normalize_relpath(rel, root)
        if not norm or norm in seen:
            continue
        low = norm.lower()
        if not (low.endswith(".py") or low.endswith(".md")):
            continue
        if (root / norm).is_file():
            seen.add(norm)
            out.append(norm)
    return out


def _py_has_matching_decl_or_banner(text: str, query_lower: str) -> bool:
    """Cheap line pre-check before ast.parse: query must occur on a class/def/# banner line."""
    tokens = [part for part in query_lower.split(".") if part]
    if not tokens:
        return False
    lines = text.splitlines()
    found_tokens: set[str] = set()
    for idx, line in enumerate(lines):
        low = line.lower()
        if not any(tok in low for tok in tokens):
            continue
        stripped = line.lstrip()
        is_decl = stripped.startswith(("class ", "def ", "async def "))
        is_banner = stripped.startswith("#") and (
            bool(_SECTION_INLINE_RE.match(line))
            or (idx > 0 and bool(_SECTION_RULE_RE.match(lines[idx - 1])))
        )
        if not (is_decl or is_banner):
            continue
        if len(tokens) == 1:
            return True
        for tok in tokens:
            if tok in low:
                found_tokens.add(tok)
        if len(found_tokens) == len(tokens):
            return True
    return False


def search_headings(
    query: str,
    data: dict,
    domain: str | None = None,
    files: list[str] | None = None,
    root: Path = ROOT,
) -> list[str]:
    q = query.strip().lower()
    if not q:
        return []
    candidates = _collect_heading_candidates(data, domain, files, root)
    hits: list[str] = []
    for rel in candidates:
        p = root / rel
        text = p.read_bytes().decode("utf-8", errors="replace")
        if q not in text.lower():
            continue
        if rel.lower().endswith(".md"):
            for h in _extract_md_headings(text):
                if q in h["title"].lower() or q in h["raw"].lower():
                    hits.append(f"{rel} [L{h['start']}-L{h['end']}] — {h['raw']}")
        elif rel.lower().endswith(".py"):
            if not _py_has_matching_decl_or_banner(text, q):
                continue
            _, classes, funcs, sections = _parse_py_structure(text)
            for s_start, s_end, title in sections:
                if q in title.lower():
                    hits.append(f"{rel} [L{s_start}-L{s_end}] — # {title}")
            for cls in classes:
                if q in cls["name"].lower():
                    hits.append(f"{rel} [L{cls['start']}-L{cls['end']}] — class {cls['name']}")
                for m in cls["methods"]:
                    if q in m["name"].lower() or q in m["qualname"].lower():
                        hits.append(f"{rel} [L{m['start']}-L{m['end']}] — {m['qualname']}")
            for fn in funcs:
                if q in fn["name"].lower():
                    hits.append(f"{rel} [L{fn['start']}-L{fn['end']}] — def {fn['name']}")
    return _dedup(hits)


# ---------------------------------------------------------------------------
# Git changed-files router (`--changed`)
# ---------------------------------------------------------------------------

def _run_git(args: list[str], root: Path = ROOT):
    import subprocess

    return subprocess.run(
        ["git", "--no-optional-locks", "-C", str(root), "-c", "core.quotepath=false", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _parse_numstat_into(stdout: str, line_counts: dict[str, int], root: Path) -> None:
    for line in stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added = int(parts[0]) if parts[0].isdigit() else 0
        deleted = int(parts[1]) if parts[1].isdigit() else 0
        path_str = parts[-1]
        if " => " in path_str:
            path_str = re.sub(r"\{[^{}]* => ([^{}]*)\}", r"\1", path_str)
            if " => " in path_str:
                path_str = path_str.split(" => ", 1)[1]
        norm = _normalize_relpath(path_str, root)
        if norm:
            line_counts[norm] = line_counts.get(norm, 0) + added + deleted


def _git_changes(root: Path = ROOT) -> tuple[list[str], dict[str, int], str | None]:
    import subprocess

    popen_kw = dict(
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    base_cmd = ["git", "--no-optional-locks", "-C", str(root), "-c", "core.quotepath=false"]
    p_status = subprocess.Popen([*base_cmd, "status", "--porcelain", "-uall"], **popen_kw)
    p_diff = subprocess.Popen([*base_cmd, "diff", "HEAD", "--numstat"], **popen_kw)
    try:
        st_out, st_err = p_status.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        p_status.kill()
        p_status.communicate()
        p_diff.kill()
        p_diff.communicate()
        return [], {}, "git status timeout"
    try:
        diff_out, _diff_err = p_diff.communicate(timeout=15)
        diff_rc = p_diff.returncode
    except subprocess.TimeoutExpired:
        p_diff.kill()
        p_diff.communicate()
        diff_out, diff_rc = "", 1

    if p_status.returncode != 0:
        err = (st_err or st_out).strip() or f"git status rc={p_status.returncode}"
        return [], {}, err

    changed_paths: list[str] = []
    untracked_paths: set[str] = set()
    has_tracked_diff = False
    for line in st_out.splitlines():
        if len(line) < 4:
            continue
        xy = line[:2]
        raw_path = line[3:].strip()
        if xy != "??":
            has_tracked_diff = True
        if " -> " in raw_path:
            old_p, new_p = raw_path.split(" -> ", 1)
            for candidate in (old_p, new_p):
                norm = _normalize_relpath(candidate, root)
                if norm:
                    changed_paths.append(norm)
        else:
            norm = _normalize_relpath(raw_path, root)
            if norm:
                changed_paths.append(norm)
                if xy == "??":
                    untracked_paths.add(norm)
    changed_paths = _dedup(changed_paths)

    line_counts: dict[str, int] = {p: 0 for p in changed_paths}
    if has_tracked_diff:
        if diff_rc == 0:
            _parse_numstat_into(diff_out, line_counts, root)
        else:
            for diff_args in (["diff", "--numstat"], ["diff", "--cached", "--numstat"]):
                res = _run_git(diff_args, root)
                if res.returncode == 0:
                    _parse_numstat_into(res.stdout, line_counts, root)

    for rel in untracked_paths:
        p = root / rel
        if p.is_file():
            raw = p.read_bytes()
            if b"\x00" not in raw[:4096]:
                line_counts[rel] = len(raw.splitlines())

    return changed_paths, line_counts, None


def _assess_change_scope(
    file_count: int,
    changed_lines: int,
    domain_count: int,
    live_required: bool,
) -> str:
    if file_count > 10 or changed_lines > 500 or domain_count >= 4 or live_required:
        return "high"
    if file_count >= 4 or changed_lines > 150 or domain_count >= 2:
        return "elevated"
    return "normal"


def _print_changed_report(data: dict, strict_frozen: bool = False, root: Path = ROOT) -> int:
    domains = data["domains"]
    frozen_14 = list(data.get("frozen_paths_14", []))
    changed_paths, line_counts, git_err = _git_changes(root)
    if git_err is not None:
        print(f"Ошибка Git при выполнении --changed: {git_err}", file=sys.stderr)
        return 2

    print("=== Маршрутизация изменений Git (--changed) ===")
    if not changed_paths:
        print("Рабочее дерево чисто (0 изменённых файлов, 0 строк, масштаб: normal).")
        print("Замороженные пути (frozen_paths_14): 0 нарушений.")
        print("Живая проверка Win11: нет")
        return 0

    matched, frozen_hits, unmatched = _resolve_files(changed_paths, domains, frozen_14, root)
    total_lines = sum(line_counts.values())
    live = any(domains[d].get("live_check_required") for d in matched)
    scope = _assess_change_scope(len(changed_paths), total_lines, len(matched), live)

    print(
        f"Изменено файлов: {len(changed_paths)} | Изменено строк: {total_lines} | "
        f"Доменов: {len(matched)} | Масштаб правок: {scope}"
    )
    if frozen_hits:
        print("[FROZEN VIOLATION!] Обнаружено касание замороженных путей:")
        for hit in frozen_hits:
            print(f"  ! [FROZEN VIOLATION!] {hit}")
    else:
        print("Замороженные пути (frozen_paths_14): чисто (0 нарушений).")

    print("Изменённые файлы:")
    for rel in changed_paths:
        print(f"  - {rel} (~{line_counts.get(rel, 0)} строк)")

    if matched:
        print("Затронутые домены:", ", ".join(matched))
    else:
        print("Затронутые домены: не определены автоматически.")
    if unmatched:
        print("Пути вне таблицы доменов:", ", ".join(unmatched))

    print(f"Живая проверка Win11: {'ДА (требуется предварительное разрешение Сергея)' if live else 'нет'}")
    if matched:
        rules = _dedup([domains[d]["rules_doc"] for d in matched])
        checks = _dedup([c for d in matched for c in domains[d].get("fast_checks", [])])
        print("Профильные правила:")
        for r in rules:
            print(f"  - {r}")
        print("Быстрые проверки (Fast Path):")
        for cmd in checks:
            print(f"  {cmd}")

    if strict_frozen and frozen_hits:
        return 1
    return 0


# ---------------------------------------------------------------------------
# Project-map self-validator (`--validate` & `sv.py evidence`)
# ---------------------------------------------------------------------------

def _iter_markdown_links(text: str) -> list[tuple[int, str]]:
    """Return list of (1-based lineno, raw_href) outside fenced blocks and inline code."""
    results: list[tuple[int, str]] = []
    fence_char = ""
    fence_len = 0
    for idx, line in enumerate(text.splitlines(), 1):
        m_fence = _MD_FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len:
                fence_char = ""
                fence_len = 0
                continue
        if fence_char or "](" not in line:
            continue
        cleaned = _INLINE_CODE_RE.sub("", line) if "`" in line else line
        for m in _MD_LINK_RE.finditer(cleaned):
            raw = m.group(2).strip()
            if not raw:
                continue
            if raw.startswith("<") and ">" in raw:
                raw = raw[1:raw.index(">")].strip()
            else:
                raw = raw.split()[0]
            if raw:
                results.append((idx, raw))
    return results


def _unquote_if_needed(text: str) -> str:
    if "%" not in text:
        return text
    import urllib.parse

    return urllib.parse.unquote(text)


def _fast_stat_cached(
    path_str: str,
    dir_cache: dict[str, dict[str, bool] | None],
) -> tuple[bool, bool]:
    """Cached (exists, isfile) using one os.scandir per directory (fast on Windows)."""
    parent, name = os.path.split(path_str)
    if not name:
        ex = os.path.exists(path_str)
        return ex, os.path.isfile(path_str) if ex else False
    p_key = os.path.normcase(parent)
    entries = dir_cache.get(p_key)
    if entries is None and p_key not in dir_cache:
        try:
            entries = {}
            with os.scandir(parent) as it:
                for entry in it:
                    entries[os.path.normcase(entry.name)] = entry.is_file(follow_symlinks=True)
        except OSError:
            entries = None
        dir_cache[p_key] = entries
    if not entries:
        return False, False
    n_key = os.path.normcase(name)
    if n_key not in entries:
        return False, False
    return True, entries[n_key]


def validate_project_context(root: Path = ROOT) -> tuple[bool, list[str]]:
    """Validate all 5 invariants of SkynetVS context map and operational docs."""
    root = Path(root).resolve()
    root_str = str(root)
    root_norm = os.path.normcase(root_str)
    dir_cache: dict[str, dict[str, bool] | None] = {}
    errors: list[str] = []

    manifest_file = _manifest_path(root)
    if not manifest_file.is_file():
        return False, [f"[0:manifest] Отсутствует {MANIFEST_REL}"]
    try:
        data = json.loads(manifest_file.read_bytes().decode("utf-8"))
    except Exception as exc:
        return False, [f"[0:manifest] Некорректный JSON в {MANIFEST_REL}: {exc}"]

    domains = data.get("domains")
    if not isinstance(domains, dict) or not domains:
        return False, [f"[0:manifest] Поле 'domains' отсутствует или пусто в {MANIFEST_REL}"]

    # --- Invariant 1 & 2: coverage, anti-lazy-glob, dead paths/patterns/commands ---
    frozen_14 = data.get("frozen_paths_14")
    if not isinstance(frozen_14, list) or len(frozen_14) != 14 or len(set(frozen_14)) != 14:
        errors.append(
            f"[2:frozen-14] Поле 'frozen_paths_14' должно содержать ровно 14 уникальных путей "
            f"(сейчас: {len(frozen_14) if isinstance(frozen_14, list) else type(frozen_14).__name__})"
        )
    else:
        for fp in frozen_14:
            norm_fp = _clean_pattern(str(fp))
            ex, _ = _fast_stat_cached(os.path.join(root_str, norm_fp), dir_cache) if norm_fp else (False, False)
            if not ex:
                errors.append(f"[2:dead-frozen] Путь из frozen_paths_14 не существует: {fp}")

    all_domain_patterns: list[str] = []
    glob_cache: dict[str, bool] = {}
    for dname, info in domains.items():
        if not isinstance(info, dict):
            errors.append(f"[2:domain] Домен '{dname}' имеет некорректный формат")
            continue

        rules_doc = info.get("rules_doc", "")
        _, r_isf = _fast_stat_cached(os.path.join(root_str, _clean_pattern(rules_doc)), dir_cache) if rules_doc else (False, False)
        if not r_isf:
            errors.append(f"[2:dead-rules] Домен '{dname}': rules_doc не существует: {rules_doc!r}")
        else:
            all_domain_patterns.append(rules_doc)

        for rf in info.get("read_first", []):
            norm_rf = _clean_pattern(rf)
            if norm_rf.startswith("verification/") and _has_wildcard(norm_rf):
                errors.append(f"[1:lazy-glob] Домен '{dname}': запрещена групповая маска в read_first: {rf}")
            _, rf_isf = _fast_stat_cached(os.path.join(root_str, norm_rf), dir_cache) if norm_rf else (False, False)
            if not rf_isf:
                errors.append(f"[2:dead-read-first] Домен '{dname}': файл read_first не существует: {rf}")
            else:
                all_domain_patterns.append(norm_rf)

        for pat in info.get("file_patterns", []):
            norm_pat = _clean_pattern(pat)
            if not norm_pat:
                errors.append(f"[2:empty-pattern] Домен '{dname}': пустой шаблон в file_patterns")
                continue
            if norm_pat.startswith("verification/") and _has_wildcard(norm_pat):
                errors.append(
                    f"[1:lazy-glob] Домен '{dname}': запрещена групповая маска в verification/: {pat}"
                )
                continue
            if _has_wildcard(norm_pat):
                if norm_pat not in glob_cache:
                    glob_cache[norm_pat] = bool(_expand_pattern_files(norm_pat, root))
                if not glob_cache[norm_pat]:
                    errors.append(
                        f"[2:dead-glob] Домен '{dname}': шаблон '{pat}' не матчит ни одного файла"
                    )
            else:
                pat_ex, _ = _fast_stat_cached(os.path.join(root_str, norm_pat), dir_cache)
                if not pat_ex:
                    errors.append(
                        f"[2:dead-pattern] Домен '{dname}': путь в file_patterns не существует: {pat}"
                    )
            all_domain_patterns.append(norm_pat)

        for cmd in info.get("fast_checks", []):
            norm_cmd = cmd.replace("\\", "/")
            for m in _CMD_SCRIPT_RE.finditer(norm_cmd):
                script_rel = m.group(1)
                _, sc_isf = _fast_stat_cached(os.path.join(root_str, script_rel), dir_cache)
                if not sc_isf:
                    errors.append(
                        f"[2:dead-command] Домен '{dname}': скрипт в fast_checks не существует: {script_rel}"
                    )

    # Required files for 100% domain coverage (Invariant 1)
    required_files: list[str] = []
    allowed_skynet_ext = (".py", ".json", ".cpp", ".ico", ".frag")
    for rel in _walk_files(root / "src/skynet", root):
        if rel.lower().endswith(allowed_skynet_ext):
            required_files.append(rel)
    ops_dir = root / "ops"
    if ops_dir.is_dir():
        for fname in sorted(os.listdir(ops_dir)):
            if fname.lower().endswith(".py") and os.path.isfile(ops_dir / fname):
                required_files.append(f"ops/{fname}")
    rules_dir = root / "docs/project/rules"
    if rules_dir.is_dir():
        for fname in sorted(os.listdir(rules_dir)):
            if fname.lower().endswith(".md") and os.path.isfile(rules_dir / fname):
                required_files.append(f"docs/project/rules/{fname}")
    ver_dir = root / "verification"
    if ver_dir.is_dir():
        for fname in sorted(os.listdir(ver_dir)):
            if not fname.endswith(".py"):
                continue
            if (
                fnmatch.fnmatchcase(fname, "desktop09*_checks.py")
                or fnmatch.fnmatchcase(fname, "desktop32*_checks.py")
                or fname in ("modern_release_checks.py", "r36_unit_checks.py")
            ):
                if os.path.isfile(ver_dir / fname):
                    required_files.append(f"verification/{fname}")

    unique_patterns = _dedup(all_domain_patterns)
    for rel in required_files:
        if not any(_matches_pattern(rel, pat) for pat in unique_patterns):
            errors.append(f"[1:orphan] Файл не входит ни в один домен manifest.json: {rel}")

    # --- Invariant 3: 0 broken Markdown links and #anchors ---
    md_files: list[Path] = []
    agents_file = root / "AGENTS.md"
    if agents_file.is_file():
        md_files.append(agents_file)
    for md_folder in ("docs/project", "docs/project/rules", "docs/project/history"):
        folder = root / md_folder
        if folder.is_dir():
            for fname in sorted(os.listdir(folder)):
                if fname.lower().endswith(".md"):
                    fpath = folder / fname
                    if fpath.is_file():
                        md_files.append(fpath)

    slug_cache: dict[str, set[str]] = {}
    for md_path in md_files:
        md_rel = md_path.relative_to(root).as_posix()
        md_parent = str(md_path.parent)
        text = md_path.read_bytes().decode("utf-8", errors="replace")
        for lineno, href in _iter_markdown_links(text):
            low = href.lower()
            if low.startswith(("http://", "https://", "mailto:")):
                continue
            path_part, sep, anchor = href.partition("#")
            if path_part:
                decoded_path = _unquote_if_needed(path_part)
                target_str = os.path.normpath(os.path.join(md_parent, decoded_path))
            else:
                target_str = str(md_path)
            target_norm = os.path.normcase(target_str)
            in_repo = target_norm == root_norm or target_norm.startswith(root_norm + os.sep)
            if not in_repo:
                errors.append(f"[3:broken-link] {md_rel}:L{lineno}: битая ссылка ({href})")
                continue
            ex, isf = _fast_stat_cached(target_str, dir_cache)
            if not ex:
                errors.append(f"[3:broken-link] {md_rel}:L{lineno}: битая ссылка ({href})")
                continue
            if sep == "#" and anchor and isf and target_str.lower().endswith(".md"):
                anchor_slug = _unquote_if_needed(anchor).strip().lower()
                slugs = _md_heading_slugs(target_str, slug_cache)
                if anchor_slug not in slugs:
                    target_rel = os.path.relpath(target_str, root_str).replace("\\", "/")
                    errors.append(
                        f"[3:broken-anchor] {md_rel}:L{lineno}: якорь '#{anchor}' не найден в {target_rel}"
                    )

    # --- Invariant 4: project-map.md sync with code tree ---
    project_map = root / "docs/project/project-map.md"
    if not project_map.is_file():
        errors.append("[4:project-map] Отсутствует docs/project/project-map.md")
    else:
        pm_text = project_map.read_bytes().decode("utf-8", errors="replace")
        mentioned = set(_PM_CODE_TOKEN_RE.findall(pm_text))
        for folder, exts in (
            ("src/skynet", (".py",)),
            ("src/skynet/nlu", (".py", ".json")),
            ("src/skynet/ui", (".py",)),
            ("src/skynet/ui/orb", (".py",)),
            ("ops", (".py",)),
        ):
            dpath = root / folder
            if dpath.is_dir():
                for fname in sorted(os.listdir(dpath)):
                    if fname.lower().endswith(exts) and os.path.isfile(dpath / fname):
                        if fname not in mentioned:
                            errors.append(
                                f"[4:project-map] Файл не упомянут в docs/project/project-map.md: {folder}/{fname}"
                            )

    # --- Invariant 5: Operational document byte budgets & AGENTS.md end marker ---
    for rel, limit in DOC_BYTE_BUDGETS:
        fpath = root / rel
        if not fpath.is_file():
            errors.append(f"[5:missing-doc] Отсутствует оперативный документ: {rel}")
            continue
        raw = fpath.read_bytes()
        if len(raw) > limit:
            errors.append(
                f"[5:budget] Превышен лимит размера {rel}: {len(raw)} Б > {limit} Б"
            )
        if rel == "AGENTS.md":
            text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if not text.endswith(AGENTS_END_MARKER):
                errors.append(
                    f"[5:agents-marker] {rel} не заканчивается маркером {AGENTS_END_MARKER!r}"
                )

    return len(errors) == 0, errors


# ---------------------------------------------------------------------------
# Printers for --list, <domain>, --files
# ---------------------------------------------------------------------------

def _print_list(domains: dict) -> None:
    print(f"SkynetVS · домены контекста ({len(domains)}):")
    for name, info in domains.items():
        live = "LIVE" if info.get("live_check_required") else "offline"
        print(f"  {name:<18} [{live:<7}] {info['description']}")


def _print_read_first_with_outlines(items: list[str], root: Path = ROOT) -> None:
    for rel in items:
        p = root / _clean_pattern(rel)
        if p.is_file() and p.suffix.lower() == ".py":
            total, outline = _format_py_outline(p)
            if outline:
                print(f"  - {rel} ({total} строк):")
                for line in outline:
                    print(line)
                continue
        print(f"  - {rel}")


def _print_rules_with_outlines(rules_docs: list[str], root: Path = ROOT) -> None:
    for rel in rules_docs:
        p = root / _clean_pattern(rel)
        print(f"  - {rel}")
        for line in _format_md_outline(p):
            print(line)


def _print_domain(name: str, info: dict, root: Path = ROOT) -> None:
    live = (
        "ДА (требуется предварительное разрешение Сергея)"
        if info.get("live_check_required")
        else "нет (достаточно офлайн-проверок)"
    )
    print(f"=== Домен: {name} ===")
    print(f"Описание: {info['description']}")
    print(f"Живая проверка Win11: {live}")
    print("Профильные правила (rules_doc):")
    _print_rules_with_outlines([info["rules_doc"]], root)
    print("Читать в первую очередь (read_first + оглавление > 400 строк):")
    _print_read_first_with_outlines(info.get("read_first", []), root)
    print("Заморожено (НЕ ТРОГАТЬ без отдельного решения):")
    for item in info.get("frozen_do_not_touch", []):
        print(f"  - {item}")
    print("Пины verification/audit.py:")
    for item in info.get("audit_pins", []):
        print(f"  - {item}")
    print("Быстрые проверки (Fast Path):")
    for cmd in info.get("fast_checks", []):
        print(f"  {cmd}")


def _print_files_report(
    paths: list[str],
    data: dict,
    strict_frozen: bool = False,
    root: Path = ROOT,
) -> int:
    domains = data["domains"]
    frozen_14 = list(data.get("frozen_paths_14", []))
    norm_paths = _dedup([_normalize_relpath(p, root) for p in paths if _normalize_relpath(p, root)])
    matched, frozen_hits, unmatched = _resolve_files(norm_paths, domains, frozen_14, root)

    print(f"=== Маршрутизация по файлам ({len(norm_paths)}) ===")
    if frozen_hits:
        print("[FROZEN VIOLATION!] Затронуты замороженные пути:")
        for hit in frozen_hits:
            print(f"  ! [FROZEN VIOLATION!] {hit}")

    read_first = _dedup([p for d in matched for p in domains[d].get("read_first", [])]) if matched else []
    read_first_set = set(read_first)
    explicit_py = [
        rel for rel in norm_paths
        if rel not in read_first_set and (root / rel).is_file() and rel.lower().endswith(".py")
    ]
    if explicit_py:
        large_explicit: list[tuple[str, int, list[str]]] = []
        for rel in explicit_py:
            total, outline = _format_py_outline(root / rel)
            if outline:
                large_explicit.append((rel, total, outline))
        if large_explicit:
            print("Оглавление переданных крупных .py-файлов (> 400 строк):")
            for rel, total, outline in large_explicit:
                print(f"  - {rel} ({total} строк):")
                for line in outline:
                    print(line)

    if not matched:
        print("Затронутые домены: не определены автоматически.")
        if unmatched:
            print("Нераспознанные пути:", ", ".join(unmatched))
        print("Подсказка: проверьте `ops/context.py --list` или `ops/nav.py <символ>`.")
        return 1 if (strict_frozen and frozen_hits) else 0

    print("Затронутые домены:", ", ".join(matched))
    if unmatched:
        print("Пути вне таблицы доменов:", ", ".join(unmatched))

    rules = _dedup([domains[d]["rules_doc"] for d in matched])
    frozen = _dedup([p for d in matched for p in domains[d].get("frozen_do_not_touch", [])])
    pins = _dedup([p for d in matched for p in domains[d].get("audit_pins", [])])
    checks = _dedup([c for d in matched for c in domains[d].get("fast_checks", [])])
    live = any(domains[d].get("live_check_required") for d in matched)

    print(f"Живая проверка Win11: {'ДА (нужно предварительное разрешение Сергея)' if live else 'нет'}")
    print("Профильные правила:")
    _print_rules_with_outlines(rules, root)
    print("Минимальный набор чтения (read_first + оглавление > 400 строк):")
    _print_read_first_with_outlines(read_first, root)
    print("Заморожено (НЕ ТРОГАТЬ):")
    for item in frozen:
        print(f"  - {item}")
    print("Пины verification/audit.py:")
    for item in pins:
        print(f"  - {item}")
    print("Быстрые проверки (Fast Path):")
    for cmd in checks:
        print(f"  {cmd}")
    return 1 if (strict_frozen and frozen_hits) else 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    _configure_stdio()
    parser = argparse.ArgumentParser(
        prog="ops/context.py",
        description="Доменный роутер контекста SkynetVS (Staged Loading 2.0, manifest.json).",
    )
    parser.add_argument("domain_pos", nargs="?", help="Имя домена (например: nlu, voice-tts, ui-stage)")
    parser.add_argument("--list", action="store_true", help="Показать список всех доменов")
    parser.add_argument("--domain", "-d", dest="domain_opt", help="Имя домена")
    parser.add_argument("--files", "-f", nargs="+", metavar="PATH", help="Определить домены по путям файлов")
    parser.add_argument(
        "--heading",
        "-H",
        metavar="QUERY",
        help="Поиск символов (.py) и заголовков (# .md) по подстроке с диапазонами [L<start>-L<end>]",
    )
    parser.add_argument(
        "--changed",
        action="store_true",
        help="Маршрутизировать текущие изменения Git (status + numstat), проверить frozen_paths_14 и масштаб",
    )
    parser.add_argument(
        "--strict-frozen",
        action="store_true",
        help="Вернуть ненулевой код выхода при касании замороженных путей (с --changed или --files)",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Проверить 5 инвариантов карты проекта, manifest.json, ссылок и бюджетов документов",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.validate:
        ok, errors = validate_project_context(root)
        if ok:
            data = _load_manifest(root)
            print(
                f"Context validation PASS: {len(data['domains'])} доменов, "
                f"{len(data.get('frozen_paths_14', []))} замороженных путей, 0 нарушений."
            )
            return 0
        print(f"Context validation FAIL ({len(errors)} нарушений):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    data = _load_manifest(root)
    domains = data["domains"]
    domain = args.domain_opt or args.domain_pos

    if args.heading is not None:
        if domain and domain not in domains:
            print(f"Неизвестный домен: {domain}", file=sys.stderr)
            print("Доступные домены:", ", ".join(domains), file=sys.stderr)
            return 2
        hits = search_headings(args.heading, data, domain=domain, files=args.files, root=root)
        if not hits:
            print(f"Совпадений по --heading {args.heading!r} не найдено.")
            return 0
        for h in hits:
            print(h)
        return 0

    if args.changed:
        return _print_changed_report(data, strict_frozen=args.strict_frozen, root=root)

    if args.list:
        _print_list(domains)
        return 0
    if args.files:
        return _print_files_report(args.files, data, strict_frozen=args.strict_frozen, root=root)

    if not domain:
        _print_list(domains)
        return 0
    if domain not in domains:
        print(f"Неизвестный домен: {domain}", file=sys.stderr)
        print("Доступные домены:", ", ".join(domains), file=sys.stderr)
        return 2
    _print_domain(domain, domains[domain], root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
