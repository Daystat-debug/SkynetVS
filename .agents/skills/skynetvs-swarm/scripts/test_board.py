"""CLI checks and deterministic snapshot races. Uses no Codex sessions or network."""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch


BOARD = Path(__file__).resolve().with_name("board.py")


class BoardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="swarm-test-")
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "Доска 01"
        self.root = self.directory.parent / "Входы"
        self.root.mkdir()

    def invoke(self, *args):
        cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", BOARD,
               self.directory, *map(str, args)]
        return subprocess.run(cmd, capture_output=True, encoding="utf-8",
                              cwd=self.directory.parent, timeout=30)

    def question(self, sender, target, body, task, rev=1, key="q"):
        seq = self.ok("post", sender, target, body, "--action", "--task", task,
                      "--rev", rev, "--key", key)["seq"]
        self.ok("attempt", target, seq, "direct")
        return seq

    def reviewer(self):
        self.ok("reserve", "r:qa")
        self.ok("bind", "r", "reviewer")

    def ok(self, *args):
        p = self.invoke(*args)
        self.assertEqual(p.returncode, 0, (args, p.stderr, p.stdout))
        reply = json.loads(p.stdout)
        self.assertNotIn("warning", reply)
        return reply

    def denied(self, *args):
        p = self.invoke(*args)
        self.assertEqual(p.returncode, 2, (args, p.stdout, p.stderr))
        self.assertNotIn("Traceback", p.stderr)
        return p.stderr

    def team(self, *flags):
        self.ok("init", "Проверка общей доски", "--limit", 10, "--parallel", 4, *flags)
        self.ok("reserve", "a:dev", "b:dev", "v:qa")
        for name in ("a", "b", "v"):
            self.ok("bind", name, "/root/" + name)

    def task(self, key):
        return next(t for t in self.ok("status")["tasks"] if t["id"] == key)

    def accept_task(self, key, owner="lead", rev=1, judge="lead"):
        self.ok("claim", owner, key)
        self.ok("submit", owner, key, rev, "Итог")
        self.ok("approve", judge, key, rev, "Проверено")

    def finish(self, *names):
        for name in names:
            self.ok("idle", name)
        status = self.ok("status")
        self.assertEqual((status["active"], status["reserved"]), (0, 0))
        self.assertTrue(any(t["state"] == "accepted" for t in status["tasks"]))

    def race(self, *commands):
        gate = Barrier(len(commands), timeout=10)

        def compete(args):
            gate.wait()
            return self.invoke(*args)

        with ThreadPoolExecutor(max_workers=len(commands)) as pool:
            results = list(pool.map(compete, commands))
        self.assertEqual(sorted(r.returncode for r in results), [0, 2], results)
        for r in results:
            self.assertNotIn("Traceback", r.stderr)
        return next(i for i, r in enumerate(results) if r.returncode == 0)

    def test_budget_and_replacement(self):
        self.ok("init", "Лимиты", "--parallel", 2, "--limit", 3)
        self.denied("init", "Новая цель")
        self.denied("reserve", "a:dev", "b:dev", "c:qa")
        self.assertEqual(self.ok("status")["reserved"], 0)
        self.ok("reserve", "a:dev", "b:dev")
        self.ok("bind", "a", "/root/a")
        self.denied("bind", "a", "/root/c")
        self.denied("bind", "b", "/root/a")
        self.denied("failed", "a", "ID already assigned")
        self.ok("failed", "b", "No native thread created")
        self.ok("idle", "a")
        self.ok("wake", "a")
        self.ok("retire", "a")
        self.denied("wake", "a")
        self.ok("reserve", "c:dev", "d:dev")
        self.denied("bind", "c", "/root/a")
        self.ok("bind", "c", "/root/c")
        self.ok("retire", "c")
        self.denied("reserve", "e:dev")
        state = self.ok("status")
        self.assertEqual((state["used"], state["reserved"], state["free"]), (2, 1, 0))

    def test_two_processes_one_claim(self):
        self.team()
        self.ok("add", "unit", "dev", "Проверить расчёт")
        ready = Barrier(2, timeout=10)

        def claim(name):
            ready.wait()
            return self.invoke("claim", name, "unit")

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ("a", "b")))
        wins = [r.returncode == 0 for r in results]
        self.assertEqual(sum(wins), 1, [(r.stdout, r.stderr) for r in results])
        self.assertNotIn("Traceback", results[wins.index(False)].stderr)
        task = self.task("unit")
        self.assertEqual(task["owner"], ("a", "b")[wins.index(True)])
        self.assertEqual(task["state"], "working")
        self.assertEqual(self.ok("status")["used"], 3)

    def test_scopes_and_parallel_work(self):
        self.team()
        self.ok("add", "one", "dev", "Схема", "--files", "src/Data", "--scope-only", "Модель конфликта")
        self.ok("add", "two", "dev", "Запись", "--files", "SRC/data/rules.py", "--scope-only", "Модель конфликта")
        self.ok("add", "three", "dev", "Чтение", "--files", "src/database.py", "--scope-only", "Модель конфликта")
        self.ok("claim", "a", "one")
        self.denied("claim", "a", "three")
        self.denied("claim", "b", "two")
        self.ok("claim", "b", "three")
        self.ok("submit", "a", "one", 1, "Schema matches")
        self.ok("submit", "b", "three", 1, "Reader matches")
        self.ok("approve", "lead", "three", 1, "Read test")
        self.denied("claim", "b", "two")
        self.ok("approve", "lead", "one", 1, "Schema test")
        self.ok("claim", "b", "two")

    def test_dependencies_and_revisions(self):
        self.team()
        self.ok("add", "base", "dev", "Формула", "--review")
        self.ok("add", "check", "qa", "Числа", "--needs", "base")
        self.denied("claim", "v", "check")
        self.ok("claim", "a")
        self.denied("submit", "b", "base", 1, "Not mine")
        self.ok("submit", "a", "base", 1, "1+2=4")
        self.denied("claim", "v", "check")
        self.denied("approve", "a", "base", 1, "Self")
        self.ok("reject", "v", "base", 1, "Check the sum")
        self.assertEqual(self.task("base")["rev"], 2)
        self.ok("claim", "a", "base")
        self.denied("submit", "a", "base", 1, "Old")
        self.ok("submit", "a", "base", 2, "1+2=3")
        self.denied("approve", "v", "base", 1, "Old")
        self.ok("approve", "v", "base", 2, "Verified")
        self.assertEqual(self.task("check")["state"], "ready")
        self.ok("pause")
        self.denied("claim", "v", "check")
        self.ok("resume")
        self.ok("claim", "v", "check")

    def test_mail_and_close(self):
        self.team()
        self.ok("add", "sum", "dev", "Сложение")
        self.ok("claim", "a", "sum")
        self.ok("submit", "a", "sum", 1, "2+1=3")
        self.ok("approve", "lead", "sum", 1, "OK")
        seq = self.question("a", "b", "Проверь сумму", "sum")
        inbox = lambda: [m["seq"] for m in self.ok("inbox", "b")["messages"]]
        self.assertIn(seq, inbox())
        self.denied("ack", "v", seq)
        self.assertIn(seq, inbox())
        for name in ("a", "v", "b"):
            self.ok("idle", name)
        self.denied("close")
        self.ok("wake", "b")
        self.ok("ack", "b", seq)
        self.denied("close")
        self.ok("idle", "b")
        self.finish()
        self.assertIn("запрос", self.denied("close"))
        self.assertNotIn(seq, inbox())
        self.assertEqual(self.ok("watch")["requests"][0]["stage"], "read")
        self.assertEqual(self.ok("status")["pending"], 1)
        self.denied("retire", "b")
        self.ok("wake", "b")
        self.denied("ack", "b", seq)
        self.denied("answer", "lead", seq, "Чужой", "--evidence", "запись 1")
        self.denied("accept", "lead", seq, "Рано")
        self.ok("answer", "b", seq, "Сумма 3", "--evidence", "запись 1")
        self.denied("answer", "b", seq, "Повтор", "--evidence", "запись 1")
        self.denied("accept", "b", seq, "Сам")
        self.finish("b")
        self.assertIn("запрос", self.denied("close"))
        self.assertEqual(self.ok("status")["requests"][0]["stage"], "answered")
        self.ok("accept", "lead", seq, "Сходится")
        self.denied("dismiss", seq, "Поздно")
        self.denied("accept", "lead", seq, "Повтор")
        self.ok("close")
        self.assertEqual(self.ok("status")["status"], "closed")
        self.denied("reserve", "c:dev")

    def test_request_transfer_pause_and_dismiss(self):
        self.team()
        self.ok("add", "x", "dev", "Основа")
        self.accept_task("x", "a")
        seq = self.question("lead", "a", "Ответ", "x")
        self.denied("answer", "a", seq, "Без чтения", "--evidence", "запись 1")
        self.ok("pause")
        self.ok("ack", "a", seq)
        self.ok("answer", "a", seq, "Первый ответ", "--evidence", "запись 1")
        self.denied("accept", "lead", seq, "Рано")
        self.ok("resume")
        self.assertEqual(self.ok("watch")["requests"][0]["answer"], "Первый ответ")
        self.denied("reassign", seq, "missing", "Ошибка")
        self.denied("retire", "a")
        new = self.ok("reassign", seq, "b", "Смена исполнителя")["seq"]
        self.assertNotEqual(seq, new)
        self.denied("accept", "lead", seq, "Старый")
        self.denied("ack", "a", new)
        self.denied("reassign", seq, "v", "Дубль")
        self.ok("retire", "a")
        self.ok("attempt", "b", new, "relay")
        self.ok("ack", "b", new)
        self.denied("dismiss", new, "  ")
        self.assertEqual(self.ok("status")["pending"], 1)
        self.ok("dismiss", new, "Снят с рассмотрения")
        self.denied("answer", "b", new, "Поздно", "--evidence", "запись 1")
        events = self.ok("events")["events"]
        self.assertTrue(any(e["kind"] == "answer" and e["body"] == "Первый ответ" for e in events))
        self.assertTrue(any(e["kind"] == "reassign" and str(new) in e["body"] for e in events))
        info = self.ok("post", "v", "b", "Для сведения")["seq"]
        self.denied("answer", "b", info, "Не запрос", "--evidence", "запись 1")
        self.finish("b", "v")
        self.assertEqual(self.ok("close")["unread"], 1)

    def test_racing_request_and_verdict(self):
        self.team()
        self.ok("add", "x", "dev", "Работа")
        self.ok("claim", "a", "x")
        seq = self.question("a", "b", "Данные", "x")
        self.ok("ack", "b", seq)
        self.race(("answer", "b", seq, "1", "--evidence", "запись 1"), ("answer", "b", seq, "2", "--evidence", "запись 1"))
        self.race(("accept", "lead", seq, "Да"), ("dismiss", seq, "Не нужен"))
        self.assertEqual(self.ok("status")["pending"], 0)
        self.ok("submit", "a", "x", 1, "Итог")
        self.race(("approve", "b", "x", 1, "Да"), ("approve", "v", "x", 1, "Да"))
        self.assertEqual(len(self.task("x")["history"]), 1)
        self.finish("a", "b", "v")
        self.race(("close",), ("close",))

    def test_no_recycled_reservations(self):
        self.ok("init", "Смена группы", "--limit", 1, "--no-html")
        self.ok("reserve", "first:dev")
        self.ok("failed", "first", "Не создан")
        self.denied("reserve", "first:dev")
        self.ok("reserve", "second:dev")
        self.denied("failed", "first", "Не создан")
        self.denied("reserve", "third:dev")
        self.ok("bind", "second", "/root/ID2")
        self.denied("events", "--after", 2**65)
        self.assertFalse((self.directory / "board.html").exists())

    def test_invalidate_chain(self):
        self.team()
        for key, prev in (("x", None), ("y", "x"), ("z", "y")):
            deps = ["--needs", prev] if prev else []
            self.ok("add", key, "dev", key, *deps)
            self.ok("claim", "a", key)
            if key == "z":
                self.denied("invalidate", "x", 1, "Ошибка")
                self.assertEqual(self.task("x")["state"], "accepted")
            self.ok("submit", "a", key, 1, "Ready")
            self.ok("approve", "lead", key, 1, "OK")
        self.ok("invalidate", "x", 1, "Правка")
        self.assertEqual([(t["rev"], t["state"]) for t in self.ok("status")["tasks"]],
                         [(2, "ready"), (2, "queued"), (2, "queued")])
        self.denied("approve", "lead", "z", 1, "Old")
        self.denied("claim", "b", "y")
        self.ok("claim", "b", "x")
        self.ok("block", "b", "x", 2, "Нет данных")
        self.assertEqual(self.ok("watch")["blocked"], ["x"])
        self.ok("requeue", "x", 2, "Остановлен")
        self.denied("submit", "b", "x", 2, "Late")

    def test_source_author_cannot_check_or_approve(self):
        self.team()
        self.ok("add", "base", "dev", "Итог")
        self.accept_task("base", "a")
        self.ok("add", "test", "dev", "Пересчёт", "--needs", "base", "--checks", "base", "--review")
        self.assertIn("автор", self.denied("claim", "a", "test"))
        self.denied("claim", "a")
        claimed = self.ok("claim", "b", "test")["task"]
        self.assertEqual(claimed["basis"]["base"], {"rev": 1, "stamp": self.task("base")["stamp"]})
        self.denied("submit", "b", "test", 1, "Совместно", "--coauthors", "a")
        self.ok("submit", "b", "test", 1, "Самостоятельно")
        self.assertIn("автор", self.denied("approve", "a", "test", 1, "Формально"))
        self.denied("approve", "b", "test", 1, "Сам")
        self.denied("approve", "lead", "test", 1, "Нет источника", "--by", "v")
        self.denied("approve", "lead", "test", 1, "Автор", "--by", "a", "--source", "Запись")
        self.denied("approve", "a", "test", 1, "Не lead", "--by", "v", "--source", "Запись")
        self.finish("a", "b", "v")
        self.assertIn("задач", self.denied("close"))
        self.ok("approve", "lead", "test", 1, "Решение", "--by", "v", "--source", "Протокол 7")
        record = self.task("test")["history"][0]
        self.assertEqual((record["reviewer"], record["recorded_by"], record["source"]),
                         ("v", "lead", "Протокол 7"))
        self.ok("close")

    def test_coauthors_replacement_and_no_reviewer(self):
        self.team()
        self.ok("add", "x", "dev", "Правка")
        self.ok("claim", "a", "x")
        self.ok("requeue", "x", 1, "Остановлен")
        self.ok("claim", "b", "x")
        self.denied("submit", "b", "x", 2, "Итог", "--coauthors", "missing")
        self.ok("submit", "b", "x", 2, "Итог", "--coauthors", "v")
        self.ok("approve", "lead", "x", 2, "Административно")
        self.ok("add", "y", "dev", "Проверка", "--checks", "x", "--review")
        for author in ("a", "b"):
            self.assertIn("автор", self.denied("claim", author, "y"))
        self.ok("claim", "lead", "y")
        self.assertEqual(self.task("y")["basis"]["x"]["rev"], 2)
        self.ok("submit", "lead", "y", 1, "Новый пересчёт")
        self.assertIn("автор", self.denied("approve", "v", "y", 1, "Соавтор"))
        self.assertIn("Нет независимого", self.task("y")["independence"])
        self.finish("a", "b", "v")
        self.denied("close")
        self.ok("reserve", "r:qa")
        self.ok("bind", "r", "/root/r")
        self.ok("approve", "r", "y", 1, "Проверил")
        self.finish("r")
        self.ok("close")

    def test_two_people_and_ordinary_dependencies(self):
        self.ok("init", "Два участника", "--limit", 1)
        self.ok("reserve", "v:qa")
        self.ok("bind", "v", "v")
        self.ok("add", "first", "qa", "Обычная опора")
        self.accept_task("first", "v")
        self.ok("add", "second", "lead", "Версия", "--needs", "first", "--review")
        self.ok("claim", "lead", "second")
        self.ok("submit", "lead", "second", 1, "Итог")
        self.denied("approve", "lead", "second", 1, "Своя работа")
        self.finish("v")
        self.ok("approve", "lead", "second", 1, "Принято", "--by", "v", "--source", "Сверка v")
        self.ok("close")

    def test_new_writer_invalidates_transitive_results(self):
        self.team("--root", self.root)
        path = self.root / "данные.txt"
        flags = ("--files", path.name, "--outputs", path.name, "--generate", "Образец")
        self.ok("add", "x", "dev", "Данные", *flags)
        path.write_bytes(b"v1")
        original = path.stat()
        self.accept_task("x", "a")
        self.ok("add", "y", "dev", "Пересчёт", "--checks", "x")
        self.accept_task("y", "b")
        self.ok("add", "z", "dev", "Сводка", "--needs", "y")
        self.accept_task("z", "a")
        self.ok("add", "update", "dev", "Новая версия", *flags)
        self.ok("claim", "a", "update")
        path.write_bytes(b"v2")
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(path.stat().st_mtime_ns, original.st_mtime_ns)
        self.ok("submit", "a", "update", 1, "Замена")
        self.ok("approve", "lead", "update", 1, "Подтверждена")
        self.finish("a", "b", "v")
        self.assertEqual(set(self.ok("watch")["outdated"]), {"x", "y", "z"})
        self.assertIn("устарел", self.denied("close"))
        self.ok("invalidate", "x", 1, "Новые данные")
        self.ok("wake", "a")
        self.ok("wake", "b")
        for key, name in (("x", "a"), ("y", "b"), ("z", "a")):
            self.accept_task(key, name, 2)
        old, new = self.task("x")["history"]
        self.assertNotEqual(old["content"], new["content"])
        for decision, source in zip(self.task("y")["history"], (old, new)):
            self.assertEqual(decision["basis"]["x"], {"rev": source["rev"], "stamp": source["stamp"]})
        self.finish("a", "b")
        self.ok("close")

    def test_active_dependents_survive_detected_change(self):
        self.team("--root", self.root)
        f = self.root / "input"
        f.write_text("a")
        self.ok("add", "x", "dev", "Вход", "--inputs", "input")
        self.accept_task("x", "a")
        self.ok("add", "y", "dev", "Проверка", "--checks", "x")
        self.ok("claim", "b", "y")
        f.unlink()
        self.denied("invalidate", "x", 1, "Стоп")
        self.assertEqual(self.task("y")["owner"], "b")
        self.assertIn("устарел", self.denied("submit", "b", "y", 1, "Нет"))
        self.ok("block", "b", "y", 1, "Нет файла")
        self.denied("invalidate", "x", 1, "Стоп")
        self.ok("requeue", "y", 1, "Остановлен")
        self.ok("invalidate", "x", 1, "Смена")
        f.write_text("b")
        self.accept_task("x", "a", 2)
        self.accept_task("y", "b", 3)
        self.finish("a", "b", "v")
        self.ok("close")

    def test_input_pin_and_directory_versions(self):
        self.ok("init", "Каталог", "--root", self.root)
        folder = self.root / "folder"
        folder.mkdir()
        f, other = folder / "a", folder / "b"
        f.write_bytes(b"one")
        pin = self.ok("fingerprint", "--inputs", "folder")["content"]
        self.ok("add", "x", "lead", "Снимок", "--inputs", "folder", "--pin", pin)
        self.ok("claim", "lead", "x")
        other.write_bytes(b"two")
        self.assertIn("входы", self.denied("submit", "lead", "x", 1, "Устарело"))
        self.ok("requeue", "x", 1, "Новый снимок")
        self.assertIn("--pin", self.denied("claim", "lead", "x"))
        other.unlink()
        self.ok("claim", "lead", "x")
        self.ok("submit", "lead", "x", 2, "Фиксация")
        self.reviewer()
        f.rename(other)
        self.assertIn("устарел", self.denied("approve", "r", "x", 2, "Имена"))
        other.rename(f)
        self.denied("approve", "r", "x", 2, "Вернули")
        self.ok("requeue", "x", 2, "Повтор")
        self.accept_task("x", rev=3, judge="r")
        self.finish("r")
        f.unlink()
        self.assertIn("устарел", self.denied("close"))
        self.ok("invalidate", "x", 3, "Исчез файл")
        f.write_bytes(b"one")
        self.ok("wake", "r")
        self.accept_task("x", rev=4, judge="r")
        self.finish("r")
        self.ok("close")

    def test_pinned_input_and_output(self):
        self.ok("init", "Совместный снимок", "--root", self.root)
        src, dst = self.root / "source", self.root / "result"
        src.write_bytes(b"text")
        dst.write_bytes(b"TEXT")
        flags = ("--inputs", "source", "--outputs", "result")
        pin = self.ok("fingerprint", *flags)["content"]
        self.ok("add", "x", "lead", "Результат", "--files", "result", *flags, "--pin", pin)
        self.ok("claim", "lead", "x")
        dst.write_bytes(b"test")
        self.assertIn("--pin", self.denied("submit", "lead", "x", 1, "Другой выход"))
        dst.write_bytes(b"TEXT")
        self.ok("submit", "lead", "x", 1, "Сверено")
        self.reviewer()
        self.ok("approve", "r", "x", 1, "Принято")
        self.finish("r")
        self.assertEqual(self.task("x")["history"][0]["content"], pin)
        self.ok("close")

    def test_declared_paths_and_hard_links(self):
        self.denied("init", "Нет корня", "--root", self.root / "missing")
        self.denied("init", "Весь диск", "--root", self.root.anchor)
        self.ok("init", "Границы", "--root", self.root)
        for path in ["../fake", "X:fake", "//invalid/share/test", "dir:ads", "dir/..",
                     "dir/CON .txt", "COM¹", "a/.git/x", "a/b.", "LONGNA~1", "dir/aux"]:
            self.denied("fingerprint", "--inputs", path)
        self.denied("add", "x", "dev", "Вне области", "--files", "a", "--outputs", "b")
        self.denied("add", "x", "dev", "Конфликт", "--files", "a", "--inputs", "A/data")
        self.denied("add", "x", "dev", "Пустая фиксация", "--pin", "a"*64)
        outside = self.root.parent / "test-outside.txt"
        outside.write_bytes(b"fixture")
        hard = self.root / "hard"
        hard.hardlink_to(outside)
        self.assertIn("ссылок", self.denied("fingerprint", "--inputs", "hard"))
        executable = self.root / "file.exe"
        executable.write_bytes(b"fixture")
        self.ok("add", "x", "lead", "Выход", "--files", "file.exe", "--outputs", "file.exe", "--generate", "Образец")
        self.reviewer()
        self.accept_task("x", judge="r")
        self.finish("r")
        self.ok("close")

    def test_change_during_scan_and_denied_access(self):
        script = BOARD.with_name("artifacts.py")
        spec = importlib.util.spec_from_file_location("artifacts", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        target = self.root / "file"
        target.write_bytes(b"111")
        original = target.stat()
        root = module.root_info(self.root)
        scan = module.scan

        def change(*args):
            value = scan(*args)
            target.write_bytes(b"222")
            os.utime(target, ns=(original.st_atime_ns, original.st_mtime_ns))
            return value

        key = ("file",)
        with patch.object(module, "scan", change):
            values, errors = module.snapshots(root, [key])
            self.assertNotIn(key, values)
            self.assertIn("повторите снимок", errors[key])
        with patch.object(module, "file_digest", side_effect=PermissionError("нет доступа")):
            values, errors = module.snapshots(root, [key])
            self.assertNotIn(key, values)
            self.assertIn("нет доступа", errors[key])
        self.assertFalse(module.snapshots(root, [key])[1])

    def test_legacy_read_only(self):
        self.directory.mkdir()
        db = self.directory / "board.sqlite3"
        state = dict(format="SkynetVS-Swarm-0.3", status="closed", goal="Архив", html=True,
                     workers={}, tasks={"t": dict(id="t", state="accepted")}, limit=10, parallel=4)
        conn = sqlite3.connect(db)
        try:
            conn.executescript("""
                CREATE TABLE state(id INTEGER PRIMARY KEY,doc TEXT);
                CREATE TABLE log(seq INTEGER PRIMARY KEY,at TEXT,actor TEXT,kind TEXT,target TEXT,body TEXT);
                CREATE TABLE deliveries(seq INTEGER,recipient TEXT,action INTEGER,ack INTEGER);
                INSERT INTO log VALUES(1,'','lead','close','','Архив');
            """)
            conn.execute("INSERT INTO state VALUES(1,?)", (json.dumps(state),))
            conn.commit()
        finally:
            conn.close()
        html = self.directory / "board.html"
        html.write_bytes(b"0.3")
        before = db.read_bytes()
        self.assertIn("0.3", self.ok("status")["archive"])
        self.assertEqual(self.ok("events")["events"][0]["kind"], "close")
        report = self.ok("verify")
        self.assertIsNone(report["audit_at"])
        self.assertEqual(report["files"]["t"]["fresh"], "невозможно")
        self.ok("inbox", "lead")
        self.ok("watch")
        for cmd in ("close", "resume", "refresh"):
            self.assertIn("Архив", self.denied(cmd))
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(html.read_bytes(), b"0.3")

    def test_dashboard_end_to_end(self):
        self.team("--root", self.root)
        f = self.root / "result"
        self.ok("add", "x", "dev", "Ответ", "--files", "result", "--outputs", "result", "--generate", "Пример")
        self.ok("claim", "a", "x")
        self.assertIn("недоступен", self.denied("submit", "a", "x", 1, "Отсутствует"))
        f.write_bytes(b"2+2=5")
        self.ok("submit", "a", "x", 1, "Первый ответ")
        self.ok("reject", "v", "x", 1, "Пересчитать")
        self.ok("claim", "a", "x")
        f.write_bytes(b"2+2=4")
        self.ok("submit", "a", "x", 2, "Исправлено")
        self.ok("approve", "v", "x", 2, "Проверено")
        self.ok("add", "y", "dev", "Вывод", "--checks", "x")
        self.accept_task("y", "b")
        self.ok("post", "lead", "v", "Для сведения")
        seq = self.question("a", "b", "Сверить <итог>", "y")
        self.ok("ack", "b", seq)
        f.write_bytes(b"3+3=6")
        self.finish("a", "b", "v")
        self.assertIn("устарел", self.denied("close"))
        html = self.directory / "board.html"
        page = html.read_text(encoding="utf-8")
        for text in ("Непрочитанные сообщения", "Неисполненные запросы", "Нет ответа",
                     "Устаревшие проверки", "Изменилась опора x", "&lt;итог&gt;"):
            self.assertIn(text, page)
        self.assertFalse(self.task("y")["valid"])
        self.ok("invalidate", "x", 2, "Новый пример")
        self.ok("wake", "a")
        self.ok("wake", "b")
        self.accept_task("x", "a", 3)
        self.accept_task("y", "b", 2)
        self.denied("answer", "b", seq, "6", "--evidence", "запись 1")
        self.ok("dismiss", seq, "Устаревший запрос к y v1")
        seq = self.question("a", "b", "Сверить <итог>", "y", 2, "q2")
        self.ok("ack", "b", seq)
        self.ok("answer", "b", seq, "6", "--evidence", "запись 1")
        self.ok("accept", "lead", seq, "Проверено")
        self.finish("a", "b")
        self.ok("close")
        self.assertNotIn('http-equiv="refresh"', html.read_text(encoding="utf-8"))

    def test_group_messages(self):
        self.team()
        self.denied("post", "v", "@all", "Проверьте", "--action")
        result = self.ok("post", "v", "@dev", "Пример")
        self.assertEqual(set(result["recipients"]), {"a","b"})
        for name in ("a", "b"):
            self.ok("ack", name, result["seq"])
        self.denied("ack", "a", result["seq"])
        self.ok("idle", "b")
        self.ok("add", "x", "dev", "Работа")
        self.ok("claim", "a", "x")
        seq = self.ok("post", "a", "b", "Уточни", "--action", "--task", "x",
                      "--rev", 1, "--key", "q")["seq"]
        self.denied("retire", "b")
        self.ok("dismiss", seq, "Отмена")
        self.ok("retire", "b")
        self.assertEqual(self.ok("status")["pending"], 0)

    def test_repeated_flags(self):
        self.denied("init", "X", "--parallel", 1, "--parallel=4")
        self.denied("init", "X", "--limit=1", "--limit", 10)
        self.team()
        self.ok("add", "x", "dev", "A", "--files", "src/A", "--scope-only", "Модель конфликта")
        self.ok("add", "y", "dev", "B", "--files", "src/a", "--files", "src/b", "--scope-only", "Модель конфликта")
        self.ok("add", "z", "dev", "C", "--needs", "x", "--needs", "y")
        self.assertEqual(self.task("z")["needs"], ["x", "y"])
        self.assertEqual(self.task("y")["files"], ["src/a", "src/b"])
        self.ok("claim", "a", "x")
        self.denied("claim", "b", "y")

    def test_ten_distinct_ids_and_an_eleventh(self):
        self.ok("init", "Предел цели", "--no-html")
        self.ok("reserve", *(f"w{i}:reader" for i in range(10)))
        for i in range(10):
            self.ok("bind", f"w{i}", f"/root/w{i}")
        self.ok("retire", "w4")
        self.ok("idle", "w5")
        self.ok("wake", "w5")
        self.denied("reserve", "extra:reader")
        s = self.ok("status")
        self.assertEqual((s["used"], s["active"], s["free"]), (10, 9, 0))

    def test_plain_paths_only(self):
        self.team()
        for path in ["../other", "src/./file", "src/.Git/config", "C:\\Test", "sub/PRN", "src/file:note"]:
            self.denied("add", "x", "dev", "A", "--files", path)
        self.denied("add", "bad", "dev", "B", "--needs", "not_found")
        self.denied("close")
        self.assertEqual(self.ok("status")["tasks"], [])

    def test_html_safe(self):
        self.team()
        payload = "<script>alert(345)</script>"
        self.ok("post", "a", "b", payload)
        page = self.directory.joinpath("board.html").read_text(encoding="utf-8")
        self.assertNotIn(payload, page)
        self.assertIn("&lt;script&gt;alert(345)&lt;/script&gt;", page)


if __name__ == "__main__":
    unittest.main()
