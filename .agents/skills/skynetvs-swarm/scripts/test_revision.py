"""Regression cases for 1.0-rc1. All boards are disposable, no actual agents."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board
import test_board


class RevisionTest(unittest.TestCase):
    setUp = test_board.BoardTest.setUp
    invoke = test_board.BoardTest.invoke
    race = test_board.BoardTest.race

    def go(self, *args):
        return board.run([str(self.directory), *map(str, args)])

    def bad(self, *args):
        with self.assertRaises(ValueError):
            self.go(*args)

    def start(self):
        self.go("init", "Кандидат", "--root", self.root, "--parallel", 3)
        self.assertEqual([e["kind"] for e in self.go("events")["events"]], ["init"])
        self.go("reserve", "a:dev", "b:dev", "c:dev")
        for name in "abc":
            self.go("bind", name, "synthetic-" + name)

    def complete(self, key, owner, rev=1, *options):
        self.go("claim", owner, key, *options)
        self.go("submit", owner, key, rev, "сдано")
        self.go("approve", "lead", key, rev, "проверено")

    def finish(self):
        for name in "abc":
            self.go("idle", name)
        self.go("close")

    def test_change_author_and_multiple_sources(self):
        self.start()
        self.go("add", "T", "dev", "Расчёт")
        self.go("add", "U", "dev", "Таблица")
        self.bad("add", "V", "dev", "Неполно", "--checks", "T", "--needs", "U")
        self.go("add", "V", "dev", "Сверка", "--checks", "T", "U")
        self.go("add", "W", "dev", "Отчёт", "--needs", "V")
        for name, owner in zip("TUVW", "aaba"):
            self.complete(name, owner)
        self.go("invalidate", "T", 1, "Отзыв")
        self.complete("T", "b", 2)
        self.bad("claim", "b", "V", "--fresh", "Сам")
        self.bad("claim", "c", "V")  # old B material
        self.go("claim", "c", "V", "--fresh", "Новый вывод с нуля")
        for n in "ab":
            self.bad("submit", "c", "V", 2, "Совместно", "--coauthors", n)
        self.go("submit", "c", "V", 2, "Новый")
        for n in "abc":
            self.bad("approve", n, "V", 2, "Нет")
        self.go("approve", "lead", "V", 2, "Сверено")
        self.complete("W", "c", 2)
        v = self.go("status")["tasks"][2]
        self.assertEqual([x["authors"] for x in v["history"]], [["b"], ["c"]])
        self.assertEqual(v["prior"][0]["authors"], ["b"])
        self.assertEqual([x["rev"] for x in v["basis"].values()], [2, 1])
        self.finish()

    def test_no_self_even_lead_and_reject_history(self):
        self.start()
        self.go("add", "T", "dev", "Запись")
        self.go("claim", "lead", "T")
        self.go("submit", "lead", "T", 1, "Неверно")
        self.bad("approve", "lead", "T", 1, "Сам")
        self.go("reject", "lead", "T", 1, "Исправить", "--by", "b", "--source", "протокол")
        rec = self.go("status")["tasks"][0]["prior"][0]
        self.assertEqual((rec["reviewer"], rec["source"], rec["evidence"]), ("b", "протокол", "Неверно"))
        self.go("claim", "a", "T")
        self.go("submit", "a", "T", 2, "Правка")
        self.bad("approve", "lead", "T", 2, "Унаследованное авторство")

    def test_archive_recheck_and_denial(self):
        self.start()
        f = self.root / "данные"
        f.write_bytes(b"12")
        stat = f.stat()
        self.go("add", "X", "dev", "Файл", "--inputs", "данные")
        self.go("add", "Y", "dev", "Вывод", "--checks", "X")
        self.complete("X", "a")
        self.complete("Y", "b")
        self.finish()
        def archive_bytes():
            return [(self.directory / name).read_bytes() for name in ("board.sqlite3", "board.html")]
        before = archive_bytes()
        self.assertIsNone(self.go("status")["tasks"][0]["valid"])
        self.assertEqual(self.go("verify")["files"]["X"]["fresh"], "совпадает")
        with patch.object(board.artifacts, "file_digest", side_effect=PermissionError()):
            self.assertEqual(self.go("verify")["files"]["X"]["fresh"], "ошибка доступа")
        f.write_bytes(b"34")
        os.utime(f, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        page = self.directory.parent / "сверка.html"
        s = self.go("verify", "--report", page)
        self.assertEqual(s["files"]["X"]["fresh"], "изменено")
        self.assertTrue(s["files"]["Y"]["affected"])
        self.assertIn("изменено", page.read_text("utf8"))
        with self.assertRaises(ValueError):
            self.go("verify", "--report", self.directory / "board.html")
        self.bad("verify", "--report", self.root / "wrong.html")
        f.unlink()
        self.assertEqual(self.go("verify")["files"]["X"]["fresh"], "отсутствует")
        self.assertEqual(before, archive_bytes())

    def test_previous_copy_and_transfer(self):
        self.start()
        self.go("add", "X", "dev", "Текст")
        self.complete("X", "a")
        self.finish()
        source = self.directory.parent / "copy"
        shutil.copytree(self.directory, source)
        # Reconstruct the public 0.3.1 schema on this test copy only.
        db = source / "board.sqlite3"
        with closing(sqlite3.connect(db)) as sql:
            s = json.loads(sql.execute("SELECT doc FROM state").fetchone()[0])
            s["format"] = board.PREVIOUS
            s["goal"] = "Прежняя версия"
            del s["generation"], s["authority"]
            sql.execute("UPDATE state SET doc=?", (json.dumps(s),))
            sql.executescript("""
                DROP TABLE deliveries;
                CREATE TABLE deliveries(seq INTEGER,recipient TEXT,action INTEGER,ack INTEGER,
                                        answer TEXT,outcome TEXT);
                ALTER TABLE log DROP COLUMN task;
                ALTER TABLE log DROP COLUMN rev;
            """)
        self.directory = source
        html = source / "board.html"
        prev = db.read_bytes(), html.read_bytes()
        self.assertIn("0.3.1", self.go("status")["archive"])
        self.assertEqual(self.go("verify")["files"]["X"]["fresh"], "невозможно")
        for cmd in ("refresh", "close", "resume"):
            self.bad(cmd)
        sha = sha256(prev[0]).hexdigest()
        self.directory = source.with_name("copy-next")
        args = ("init", "Прежняя версия", "--from-board", source, "--sha256")
        self.bad(*args, "0"*64)
        self.go(*args, sha)
        handovers = [e["body"] for e in self.go("events")["events"] if e["kind"] == "handover"]
        self.assertEqual(handovers, [sha])
        self.assertEqual(self.go("status")["used"], 3)
        self.go("role", "a", "calc")
        self.go("wake", "a")
        self.assertEqual(self.go("status")["used"], 3)
        self.go("reserve", "d:calc")
        self.bad("bind", "d", "synthetic-a")
        self.directory = source.with_name("another")
        self.bad(*args, sha)
        duplicate = source.with_name("duplicate")
        shutil.copytree(source, duplicate)
        self.directory = duplicate.with_name("duplicate-next")
        self.bad("init", "Прежняя версия", "--from-board", duplicate, "--sha256", sha)
        self.assertEqual(prev, (db.read_bytes(), html.read_bytes()))

    def test_last_place_and_uncertain_launch(self):
        self.go("init", "Резерв", "--limit", 1)
        won = self.race(("reserve", "a:dev"), ("reserve", "b:dev"))
        self.go("pause")
        self.go("resume")
        self.assertEqual(self.go("next")["reserved"], 1)
        self.bad("reserve", "c:dev")
        self.bad("parallel", 0)
        self.go("bind", "ab"[won], "already-created")
        self.assertEqual(self.go("next")["free"], 0)

    def occupied(self, *args):
        self.go("init", "Предел", "--parallel", 3, *args)
        self.go("reserve", "a:dev", "b:dev", "c:dev")
        for name in ("lead", "a", "b", "c"):
            if name != "lead":
                self.go("bind", name, "synthetic-" + name)
            self.go("add", "t" + name, "dev", "Работа")
            self.go("claim", name)
        self.go("add", "more", "dev", "Ещё")
        return self.go("next")

    def test_local_room(self):
        plan = self.occupied("--environment", 6)
        self.assertEqual((plan["free"], plan["limits"]["environment_free"]), (7, 3))
        self.assertIn("parallel 4", plan["next"][0])
        self.assertIn("parallel 4", (self.directory / "board.html").read_text("utf8"))
        self.bad("reserve", "d:dev")
        self.go("parallel", 4)
        self.go("reserve", "d:dev")
        self.assertIn("резерв d", self.go("next")["next"][0])
        self.bad("bind", "d", "synthetic-a")
        self.go("bind", "d", "four")
        self.go("claim", "d", "more")
        self.bad("claim", "d", "more")
        self.go("submit", "d", "more", 1, "Тест")
        self.bad("approve", "d", "more", 1, "Сам")
        self.assertEqual(self.go("next")["used"], 4)

    def test_environment_full(self):
        self.assertIn("среда занята", self.occupied("--environment", 3)["next"][0])
        self.go("parallel", 3, "--environment", 6, "--external", 3)
        self.assertIn("среда занята", self.go("next")["next"][0])
        self.bad("parallel", 4)

    def test_unverified_size(self):
        plan = self.occupied()
        self.assertIsNone(plan["limits"]["environment_free"])
        self.assertIn("неизвестна", plan["next"][0])
        self.go("parallel", 3, "--environment", 6)
        self.assertIn("parallel 4", self.go("next")["next"][0])

    def test_reuse_without_new_ids(self):
        self.occupied("--environment", 6, "--limit", 3)
        self.go("submit", "c", "tc", 1, "Завершено")
        self.go("idle", "c")
        self.go("add", "other", "qa", "Другая роль")
        self.assertIn("wake c", self.go("next")["next"][1])
        self.assertIn("завершить назначение", self.go("next")["next"][2])
        self.go("approve", "lead", "tc", 1, "Принято")
        self.assertIn("role c qa", self.go("next")["next"][1])
        self.bad("reserve", "d:qa")
        self.go("wake", "c")
        self.go("claim", "c", "more")
        self.assertEqual(self.go("next")["free"], 0)

    def test_role_change_preserves_independent_pair(self):
        self.go("init", "Роли", "--limit", 2, "--environment", 2)
        self.go("reserve", "a:qa", "b:qa")
        for name in "ab":
            self.go("bind", name, "synthetic-" + name)
        self.go("add", "X", "dev", "Основа")
        self.go("claim", "lead", "X")
        self.go("submit", "lead", "X", 1, "Расчёт")
        self.go("approve", "a", "X", 1, "Сверено")
        for name in "ab":
            self.go("idle", name)
        self.go("add", "R", "dev", "Повтор", "--checks", "X")
        self.assertIn("role a dev", self.go("next")["next"][0])
        self.go("role", "a", "dev")
        self.assertIn("wake a", self.go("next")["next"][0])
        self.go("wake", "a")
        self.go("claim", "a", "R")
        self.go("submit", "a", "R", 1, "Сверка")
        self.bad("approve", "lead", "R", 1, "Автор")
        self.go("wake", "b")
        self.go("approve", "b", "R", 1, "Сверено")

    def test_capacity_and_assignment(self):
        self.start()
        self.bad("parallel", 2)
        self.go("idle", "b")
        self.go("parallel", 2, "--environment", 4, "--external", 2)
        self.bad("wake", "b")
        self.bad("parallel", 3)
        self.go("parallel", 3, "--external", 1)
        self.go("wake", "b")
        self.go("stage", "Вторая стадия")
        self.go("finding", "Сверено по записи 12")
        self.go("add", "X", "dev", "Работа")
        self.complete("X", "a")
        self.finish()
        m = self.go("metrics")
        self.assertEqual((m["wakes"], m["peak"], m["findings"]), (1, 3, 1))
        self.assertEqual(len(m["stages"]), 2)
        self.assertAlmostEqual(m["wall_seconds"], sum(x["seconds"] for x in m["stages"]))
        self.assertLessEqual(m["parallel_seconds"], m["occupied_seconds"])
        self.assertEqual(m["ready_to_claim"][0][:2], ["X", 1])

    def test_copy_cannot_issue_and_real_files_keep_authorship(self):
        self.start()
        source = self.directory
        self.directory = source.with_name("copied")
        shutil.copytree(source, self.directory)
        self.bad("idle", "a")
        self.directory = source
        f = self.root / "out"
        f.mkdir()
        (f / "part").write_bytes(b"old")
        self.go("add", "T", "dev", "Результат", "--files", "out", "--outputs", "out",
                "--generate", "Новый набор")
        self.complete("T", "a")
        self.go("add", "U", "dev", "Другое")
        self.bad("add", "V", "dev", "Сверка", "--inputs", "out/part", "--checks", "U")
        self.go("invalidate", "T", 1, "Отмена")
        self.bad("claim", "b", "T", "--fresh", "Прежний результат на месте")
        f.rename(self.root / "saved")
        self.go("claim", "b", "T", "--fresh", "Работа с чистого листа")
        self.bad("add", "S", "dev", "Имена", "--files", "Straße", "--outputs", "Strasse",
                 "--generate", "Образец")

    def test_inherited_reviewer_in_next(self):
        self.go("init", "Возврат")
        self.go("reserve", "a:dev")
        self.go("bind", "a", "synthetic")
        self.go("add", "T", "dev", "Работа", "--review")
        self.assertEqual(self.go("next")["queue"][0]["available"], ["lead"])
        self.go("claim", "a", "T")
        self.go("submit", "a", "T", 1, "Результат")
        self.go("requeue", "T", 1, "Исправить")
        item = self.go("next")["queue"][0]
        self.assertEqual(item["available"], [])
        self.assertIn("--fresh", item["independence"])
        self.go("claim", "lead", "T", "--fresh", "Заново")
        self.go("submit", "lead", "T", 2, "Новый вывод")
        self.go("approve", "a", "T", 2, "Проверено")

    def test_wait_cursor_and_interrupted_render(self):
        self.start()
        seq = self.go("events")["events"][-1]["seq"]
        self.assertEqual(self.go("wait", "--after", seq, "--seconds", 0)["events"], [])
        self.bad("wait", "--after", seq, "--seconds", "nan")
        before = (self.directory / "board.html").read_bytes()
        code = ("import sys,os;sys.path.insert(0,sys.argv[1]);import board;"
                "board.render_board=lambda *a:os._exit(47);"
                "board.run([sys.argv[2],'stage','Сохранено'])")
        child = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", code,
                                str(Path(board.__file__).parent), self.directory], timeout=15)
        self.assertEqual(child.returncode, 47)
        self.assertEqual(before, (self.directory / "board.html").read_bytes())
        self.assertEqual(self.go("wait", "--after", seq, "--seconds", 1)["after"], seq+1)
        self.go("refresh")
        self.assertIn("Сохранено", (self.directory / "board.html").read_text("utf8"))

    def test_declared_evidence_and_read_write_lock(self):
        self.start()
        f = self.root / "source"
        f.write_bytes(b"ok")
        args = ("add", "W", "dev", "Пишет", "--files", "source")
        self.bad(*args)
        self.bad(*args, "--outputs", "source")
        self.bad(*args, "--scope-only", "Модель", "--review")
        self.go(*args, "--outputs", "source", "--generate", "Новый файл")
        self.go("add", "R", "dev", "Читает", "--inputs", "source")
        self.go("claim", "a", "R")
        self.bad("claim", "b", "W")
        self.assertEqual(self.go("next")["queue"][0]["conflicts"], ["R"])
        self.go("requeue", "R", 1, "Остановлен")
        self.go("claim", "b", "W")
        self.bad("claim", "a", "R")

    @unittest.skipUnless(os.name == "nt", "Windows junction")
    def test_junction_after_add(self):
        import _winapi
        self.start()
        outside = self.root.parent / "other"
        outside.mkdir()
        link = self.root / "alias"
        (self.root / "nested").mkdir()
        self.go("add", "N", "dev", "Вложение", "--files", "nested", "--outputs", "nested",
                "--generate", "Папка")
        self.go("add", "T", "dev", "Запись", "--files", "alias", "--outputs", "alias/out",
                "--generate", "Пример")
        _winapi.CreateJunction(str(outside), str(link))
        try:
            self.bad("claim", "a", "T")
            self.bad("fingerprint", "--inputs", "alias")
        finally:
            link.rmdir()
        link = self.root / "nested" / "link"
        _winapi.CreateJunction(str(outside), str(link))
        try:
            self.bad("claim", "a", "N")
        finally:
            link.rmdir()


if __name__ == "__main__":
    unittest.main()
