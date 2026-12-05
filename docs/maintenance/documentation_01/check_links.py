"""Read-only lexical audit of repository-local Markdown links for DOCUMENTATION_01."""
import json
import posixpath
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[3]
BASE = "6237f1368c5b337b261ba0fb979151cd113bd7f3"
ENTRY = {"README.md", "AGENTS.md"}
LINK = re.compile(r'\]\(\s*(?:<([^>\n]+)>|((?:[^()\s]|\([^()\n]*\))+))(?:\s+["\'][^\n]*?["\'])?\s*\)|^\s*\[[^]\n]+\]:\s*(?:<([^>\n]+)>|(\S+))', re.M)


def git(*args):
    return subprocess.check_output(["git", "-c", "core.quotepath=false", *args], cwd=ROOT)


def visible(source):
    fence = None
    for line in source.splitlines():
        mark = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
        if fence:
            if mark and mark[1].startswith(fence) and not line[mark.end():].strip():
                fence = None
        elif mark:
            fence = mark[1]
        else:
            yield line


class Snapshot:
    def __init__(self, base=None):
        self.base = base
        args = ["ls-tree", "-r", "--name-only", "-z", base] if base else ["ls-files", "-z"]
        self.paths = set(git(*args).decode().split("\0")) - {""}
        self.directories = {str(parent).replace("\\", "/") for path in self.paths for parent in Path(path).parents}

    @lru_cache(maxsize=None)
    def source(self, path):
        data = git("show", f"{self.base}:{path}") if self.base else (ROOT / path).read_bytes()
        return data.decode("utf-8-sig")

    @lru_cache(maxsize=None)
    def anchors(self, path):
        body = "\n".join(visible(self.source(path)))
        names = set(re.findall(r'<(?:a|span)\b[^>]*?\b(?:id|name)=["\']([^"\']+)', body, re.I))
        counts = Counter()
        for heading in re.findall(r"^ {0,3}#{1,6}\s+(.+)$", body, re.M):
            title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", heading).strip().lower()
            slug = "".join(c for c in title if c in "-_ " or unicodedata.category(c)[0] in "LNM").replace(" ", "-")
            suffix = counts[slug]
            names.add(slug if suffix == 0 else f"{slug}-{suffix}")
            counts[slug] += 1
        return names

    def audit(self, pages):
        counts, issues = Counter(), []
        for page in sorted(pages):
            body = "\n".join(visible(self.source(page)))
            body = re.sub(r"(\x60+)[^\n]*?\1", "", body)
            for match in LINK.finditer(body):
                target = next(value for value in match.groups() if value is not None)
                url = urlsplit(target)
                if url.scheme or url.netloc:
                    counts["external_or_scheme"] += 1
                    continue
                counts["local"] += 1
                path = unquote(url.path)
                if path.startswith("/"):
                    dest = path.lstrip("/")
                elif path:
                    dest = posixpath.normpath(posixpath.join(posixpath.dirname(page), path))
                else:
                    dest = page
                reason = ""
                if dest not in self.paths and dest not in self.directories:
                    reason = "path"
                elif not self.base and not (ROOT / dest).exists():
                    reason = "missing_in_checkout"
                elif url.fragment and dest.lower().endswith(".md") and unquote(url.fragment) not in self.anchors(dest):
                    reason = "fragment"
                if reason:
                    issues.append(dict(page=page, target=target, reason=reason))
        return dict(markdown=len(pages), counts=dict(counts), issues=issues)


def main():
    current, old = Snapshot(), Snapshot(BASE)
    new_pages = {p for p in current.paths if p.endswith(".md") and
                 p.startswith(("docs/project/", "docs/maintenance/documentation_01/"))}
    if not new_pages:
        raise ValueError("The documentation paths must be present in the Git index")
    history = old.audit({p for p in old.paths if p.lower().endswith(".md")})
    scoped = current.audit(ENTRY | new_pages)
    prior = {(x["page"], x["target"], x["reason"]) for x in history["issues"]}
    introduced = [x for x in scoped["issues"] if (x["page"], x["target"], x["reason"]) not in prior]
    reading = {}
    for page in ("AGENTS.md", "docs/project/README.md"):
        body = current.source(page)
        reading[page] = dict(lines=len(body.splitlines()), words=len(body.split()))
    report = dict(base=BASE, entry_and_new=scoped, historical=history, new_issues=introduced, required_reading=reading)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(introduced))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
