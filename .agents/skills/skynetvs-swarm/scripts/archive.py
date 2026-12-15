"""Read-only comparisons and one-way transfer of the closed roster."""
from contextlib import closing
from hashlib import file_digest
from html import escape
import json
from pathlib import Path
import sqlite3


def import_roster(db, source, pin, formats, limit, artifacts):
    # A single successor beside the original. Never write into the old directory.
    path = Path(artifacts.root_info(source)["path"]) / "board.sqlite3"
    artifacts.inspect_path(path)
    if db.parent.parent != path.parent.parent or db.parent.name != path.parent.name + "-next":
        raise ValueError("Используйте соседний каталог <имя прежней доски>-next")
    if any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-journal", "-shm")):
        raise ValueError("Нужна остановленная доска без журнала записи")

    def check():
        with path.open("rb") as f:
            if file_digest(f, "sha256").hexdigest() != pin:
                raise ValueError("Не совпадает SHA-256 базы предшественника")

    check()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as old:
        old.execute("PRAGMA trusted_schema=OFF")
        state = json.loads(old.execute("SELECT doc FROM state WHERE id=1").fetchone()[0])
        if state["format"] not in formats or state["status"] != "closed":
            raise ValueError("Нужна закрытая доска 0.3.1 или текущей версии")
        if old.execute("SELECT 1 FROM deliveries WHERE action=1 AND outcome IS NULL").fetchone():
            raise ValueError("Остались запросы")
        names = [row[0] for row in old.execute("SELECT target FROM log WHERE kind='reserve'")]
        bound = dict(old.execute("SELECT target,body FROM log WHERE kind='bind'"))
    check()
    team = state["workers"]
    ids = {w["native"] for w in team.values()}
    inherited = state.get("inherited", {})
    if (len(ids) != len(team) or None in ids or len(team) > limit or limit > state["limit"]
            or any(w["state"] not in {"idle", "retired"} for w in team.values())
            or {**inherited, **bound} != {n: w["native"] for n, w in team.items()}):
        raise ValueError("Нельзя восстановить бюджет или расширить прежний предел")
    if state["format"] == formats[1]:
        authority(path.parent, state, artifacts)
    return dict(generation=state.get("generation", -1)+1, workers=team, goal=state["goal"], inherited={**inherited, **bound},
                prior_names=sorted(set(names + state.get("prior_names", []))),
                predecessor=pin)


def verify(run, artifacts, now):
    tasks = list(run.tasks.values())
    groups = [t[k] for t in tasks if t.get("content") and t["state"] == "accepted"
              for k in ("inputs", "outputs")]
    kinds = {}
    values, errors = artifacts.snapshots(run.s.get("root"), groups, kinds)
    checked = any(groups)
    results = {}
    for t in tasks:
        if t["state"] != "accepted":
            continue
        fresh, detail = "невозможно", "Нет сохранённого отпечатка файлов"
        if t.get("content"):
            groups = tuple(t["inputs"]), tuple(t["outputs"])
            failed = [k for k in groups if k in errors]
            if failed:
                fresh = kinds[failed[0]]
                detail = " · ".join(errors[k] for k in failed)
            else:
                current = artifacts.digest([values[k] for k in groups])
                fresh = "совпадает" if current == t["content"] else "изменено"
                detail = "SHA-256 " + current
        invalid = [key for key in t.get("needs", []) if results[key]["affected"]]
        affected = bool(invalid or t.get("outdated") or (t.get("content") and fresh != "совпадает"))
        if invalid:
            detail += " · Не подтверждены опоры " + ", ".join(invalid)
        results[t["id"]] = dict(fresh=fresh, detail=detail, affected=affected)
    return dict(audit_at=now() if checked else None, captured=now(), files=results, status=run.s["status"], format=run.s["format"])


def old_report(result):
    rows = "".join(f"<li>{escape(k)} · {escape(v['fresh'])} · {escape(v['detail'])}</li>"
                   for k, v in result["files"].items())
    check = "Сверено сейчас · " + escape(result["audit_at"]) if result["audit_at"] else "Файлы не сверены"
    return ("<!doctype html><html lang=ru><meta charset=utf-8>"
            "<meta http-equiv=Content-Security-Policy content=\"default-src 'none'\">"
            "<title>Сверка архива</title><h1>Принято при закрытии</h1>"
            f"<p>{check}. Страница не следит за файлами.</p>"
            f"<ul>{rows}</ul></html>")


def marker(root, goal, generation, artifacts):
    return root.parent / f".swarm-{artifacts.digest(goal)}-{generation}.json"


def register(root, goal, roster, artifacts):
    """One exclusive generation per goal under the agreed private parent."""
    number = roster.get("generation", 0)
    identity = artifacts.root_info(root)
    path = marker(root, goal, number, artifacts)
    try:
        with path.open("x", encoding="utf8") as f:
            json.dump(identity, f)
    except FileExistsError as exc:
        raise ValueError("У цели уже есть доска этого поколения. Восстановите учёт") from exc
    roster.update(generation=number, authority=identity)


def authority(root, state, artifacts):
    number = state["generation"]
    path = marker(root, state["goal"], number, artifacts)
    artifacts.inspect_path(path)
    if (state["authority"] != artifacts.root_info(root)
            or json.loads(path.read_bytes()) != state["authority"]
            or marker(root, state["goal"], number+1, artifacts).exists()):
        raise ValueError("Копия или прежнее поколение. Уточните действующую доску")


def report_path(report, directory, data, artifacts):
    path = report.absolute()
    parent = Path(artifacts.root_info(path.parent)["path"])
    target = parent / artifacts.relative(path.name)
    if (path.suffix.lower() != ".html" or target.is_relative_to(directory)
            or (data and target.is_relative_to(data["path"]))):
        raise ValueError("Сохраните новый HTML вне архива и дерева проверяемых файлов")
    return target
