"""Inventory immutable Git objects only. Never import scanned applications or tests."""
import ast
from collections import defaultdict, Counter
import json
from pathlib import PurePosixPath
import subprocess
import sys

BASE = "3ba62003a09efbf4ff536011ad69d2dd0d4f5cac"
RETURN = "refs/tags/return/2026-12-12/desktop-lab-0.8.9"
DESKTOP = "069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba"


def git(*args, data=None):
    return subprocess.run(["git", "--no-replace-objects", *args], input=data,
                          stdout=subprocess.PIPE, check=True).stdout


def tree(rev):
    result = {}
    for item in git("ls-tree", "-r", "-z", "-l", rev).split(b"\0"):
        if item:
            details, path = item.split(b"\t", 1)
            _, kind, sha, size = details.split()
            if kind != b"blob":
                raise ValueError(path)
            result[path.decode()] = (sha.decode(), int(size))
    return result


def sources(files):
    names = [p for p in files if p.endswith((".py", ".cs", ".cpp", ".ps1", ".md", ".json", ".txt"))]
    raw = git("cat-file", "--batch", data="".join(files[p][0] + "\n" for p in names).encode())
    offset = 0
    for p in names:
        start = raw.index(b"\n", offset) + 1
        end = start + files[p][1]
        yield p, raw[start:end].decode("utf-8-sig", errors="replace")
        offset = end + 1


def runtime(p):
    return p.startswith("modules/") or p in ("main.py", "desktop_preview.py", "desktop/cognitive/worker.py")


def inventory():
    if git("rev-parse", RETURN + "^{commit}").decode().strip() != DESKTOP:
        raise ValueError("unexpected recovery tag")
    files, saved = tree(BASE), tree(RETURN)
    paths = {p for p in files if p.endswith(".py")}
    groups, users = defaultdict(list), defaultdict(set)
    experiments = Counter()
    refs, graph, sites, calls, unresolved = [], {}, {}, {}, {}
    for path, (sha, size) in files.items():
        groups[sha].append(path)
        if path.startswith("docs/maintenance/"):
            experiments[path.split("/")[2]] += 1
    for path, text in sources(files):
        refs.extend([path, n] for n, line in enumerate(text.splitlines(), 1)
                    if "project_inventory.md" in line)
        if path not in paths:
            continue
        tree_ast = ast.parse(text, path)
        local, outside, symbols, invoked = set(), set(), {}, []
        for node in ast.walk(tree_ast):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.setdefault(node.name, []).append(node.lineno)
            if isinstance(node, ast.Call) and runtime(path):
                invoked.append([node.lineno, ast.unparse(node.func)])
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.Import):
                modules = [(a.name, "") for a in node.names]
            else:
                base = node.module or ""
                if node.level:
                    base = ".".join([*path.split("/")[:-node.level], *filter(None, [base])])
                modules = [(base, a.name) for a in node.names]
            for mod, symbol in modules:
                name = mod.replace(".", "/")
                if path.startswith("modules/developer_task_ui/") and name.startswith("modules/developer/"):
                    name = "modules/developer_task_ui/vendor/" + name
                options = [name + "/" + symbol, name] if symbol else [name]
                matches = [q + ext for q in options for ext in (".py", "/__init__.py")
                           if q + ext in paths]
                if matches:
                    local.update(matches)
                else:
                    outside.add(mod)
                    if mod.startswith("modules."):
                        unresolved.setdefault(path, []).append([node.lineno, mod])
        for dep in local:
            users[dep].add(path)
        graph[path] = {"imports": sorted(local), "other": sorted(outside)}
        if runtime(path):
            sites[path] = symbols
            calls[path] = sorted(invoked)
    inbound = sorted(p for p in paths if not users[p] and not p.endswith("__init__.py"))
    return dict(snapshot=BASE, recovery=DESKTOP, files=files, equal_on_return=[
        p for p in files if files[p] == saved.get(p)], duplicates=[
            group for group in groups.values() if len(group) > 1 and files[group[0]][1]],
        logs=[p for p in files if PurePosixPath(p).suffix.lower() in (".log", ".jsonl")],
        maintenance=experiments, legacy_report_mentions=refs, imports=graph,
        no_static_python_importers=inbound, unresolved_modules=unresolved, symbols=sites, calls=calls)


if __name__ == "__main__":
    json.dump(inventory(), sys.stdout, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
