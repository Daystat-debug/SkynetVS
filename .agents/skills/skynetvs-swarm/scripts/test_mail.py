"""Переписка на временных досках. Вызовов Codex, сети и реальной доставки нет."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from datetime import datetime, timedelta
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().with_name("board.py")
spec = importlib.util.spec_from_file_location("board", SCRIPT)
board = importlib.util.module_from_spec(spec)
spec.loader.exec_module(board)


class MailTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="swarm-mail-")
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "Доска"
        self.root = Path(tmp.name) / "Входы"
        self.root.mkdir()
        self.call("init", "Переписка", "--no-html", "--root", self.root)
        self.call("reserve", "a:dev", "b:dev", "c:qa")
        for name in "abc":
            self.call("bind", name, "/root/" + name)
        self.call("add", "T", "dev", "Пример")
        self.call("claim", "a", "T")

    def call(self, *args):
        return board.run([str(self.directory), *map(str, args)])

    def denied(self, *args):
        with self.assertRaises(ValueError):
            self.call(*args)

    def usage(self, *args):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            self.call(*args)
        self.assertEqual(exc.exception.code, 2)

    def request(self, key="q", sender="a", target="b", task="T", rev=1, *options):
        return self.call("post", sender, target, "Сверь " + key, "--action",
                         "--task", task, "--rev", rev, "--key", key, *options)["seq"]

    def current(self):
        item, = self.call("watch")["requests"]
        return item

    def read(self, seq, name="b"):
        self.call("attempt", name, seq, "direct")
        self.call("ack", name, seq)

    def test_strict_envelope_and_recovery(self):
        post = ("post", "a", "b", "Сверь q")
        version = ("--task", "T", "--rev", 1)
        options = (*version, "--key", "q")
        self.denied(*post, *options)
        self.denied(*post, "--action", *version)
        self.denied(*post, "--action", "--key", "q")
        self.denied(*post, "--action", *version, "--key", "q:1")
        self.denied(*post, "--action", *options, "--minutes", 0)
        self.denied(*post, "--action", *options, "--minutes", 10081)
        self.denied("post", "a", "@dev", "Все", "--action", *options)
        self.denied("post", "a", "a", "Сам", "--action", *options)
        for option in ("--key", "--task", "--rev"):
            self.usage(*post, "--action", *options, option, "2")
        seq = self.request()
        first = self.current()
        self.assertEqual((first["stage"], first["attempts"], first["route"]), ("recorded", 0, None))
        self.assertEqual(self.call("inbox", "b")["messages"], [first])
        self.denied("ack", "b", seq)
        self.denied("post", "a", "b", "Подмена", "--action", *options)
        self.denied(*post, "--action", *options, "--minutes", 11)
        self.denied("attempt", "c", seq, "direct")
        self.call("pause")
        self.denied("attempt", "b", seq, "direct")
        self.call("resume")
        again = self.call(*post, "--action", *options)
        self.assertTrue(again["duplicate"])
        self.assertEqual((again["seq"], again["due"]), (seq, first["due"]))
        self.call("attempt", "b", seq, "relay")
        self.assertEqual(self.request(), seq)
        self.assertEqual(self.current()["stage"], "attempted")
        self.denied("attempt", "b", seq, "direct")
        self.denied("attempt", "b", seq, "direct", "--try", 3)
        self.call("idle", "b")
        self.denied("attempt", "b", seq, "direct", "--try", 2)
        self.call("wake", "b")
        self.call("attempt", "b", seq, "resume", "--try", 2)
        self.assertFalse(self.current()["escalate"])
        self.call("attempt", "b", seq, "direct", "--try", 3)
        self.assertTrue(self.current()["escalate"])
        self.denied("attempt", "b", seq, "direct", "--try", 4)
        self.call("ack", "b", seq)
        self.assertEqual(self.current()["stage"], "read")
        self.assertFalse(self.current()["escalate"])
        self.usage("answer", "b", seq, "Итог")
        self.usage("answer", "b", seq, "Итог", "--evidence", " ")
        self.call("answer", "b", seq, "Итог", "--evidence", "Расчёт 1")
        self.assertEqual(self.current()["evidence"], "Расчёт 1")
        self.denied("decline", "b", seq, "Поздно")
        self.denied("accept", "lead", seq, "Сам", "--by", "b", "--source", "Ссылка")
        self.call("accept", "lead", seq, "Сверено")
        self.denied(*post, "--action", *options)
        item, = self.call("status")["mail"]
        self.assertEqual((item["stage"], item["attempts"], item["route"]), ("accepted", 3, "direct"))
        events = [e for e in self.call("events")["events"]
                  if e["seq"] >= seq and e["kind"] not in {"pause", "resume", "idle", "wake"}]
        self.assertEqual([e["kind"] for e in events],
                         ["message", "attempt", "attempt", "attempt", "ack", "answer", "accept"])
        self.assertTrue(all((e["task"], e["rev"]) == ("T", 1) for e in events))

    def test_handoff_and_refusal(self):
        seq = self.request()
        self.denied("decline", "b", seq, "Без чтения")
        self.read(seq)
        self.denied("decline", "c", seq, "Не мой")
        self.usage("decline", "b", seq, " ")
        self.call("pause")
        self.call("decline", "b", seq, "Нет данных")
        self.call("resume")
        self.assertTrue(self.current()["escalate"])
        self.assertEqual(self.current()["stage"], "declined")
        self.denied("answer", "b", seq, "Передумал", "--evidence", "Документ")
        self.denied("accept", "lead", seq, "Нет ответа")
        self.denied("retire", "b")
        self.denied("reassign", seq, "a", "Отправителю")
        self.denied("reassign", seq, "lead", "Передача от имени координатора самому себе")
        self.denied("reassign", seq, "c", "Неверный срок", "--minutes", -1)
        new = self.call("reassign", seq, "c", "Новый участник", "--minutes", 30)["seq"]
        self.assertNotEqual(seq, new)
        self.assertEqual(self.current()["previous"], seq)
        self.assertNotEqual(self.current()["key"], "q")
        self.assertEqual(self.current()["minutes"], 30)
        with self.assertRaises(ValueError):
            self.request()
        self.denied("ack", "c", new)
        self.denied("answer", "b", new, "Чужой номер", "--evidence", "Ссылка")
        self.denied("reassign", new, "b", "Вернуть по кругу")
        self.denied("attempt", "b", seq, "relay")
        self.read(new, "c")
        self.call("answer", "c", new, "3", "--evidence", "2+1")
        self.denied("accept", "lead", seq, "Прежний номер")
        self.call("accept", "lead", new, "Проверено")
        first, second = self.call("status")["mail"]
        self.assertEqual((first["stage"], first["refusal"]), ("reassign", "Нет данных"))
        self.assertEqual((second["stage"], second["requester"]), ("accepted", "a"))

    def test_cycle_and_coordinator_answer(self):
        first = self.request()
        second = self.request("other", "b", "c")
        with self.assertRaisesRegex(ValueError, "Цикл"):
            self.request("loop", "c", "a")
        self.call("dismiss", second, "Не нужны дополнительные данные")
        self.call("dismiss", first, "Переходим к другому вопросу")
        seq = self.request("lead-check", "b", "lead")
        self.denied("attempt", "lead", seq, "relay")
        self.read(seq, "lead")
        self.call("answer", "lead", seq, "Данные", "--evidence", "Протокол")
        self.denied("accept", "lead", seq, "Сам")
        self.denied("accept", "lead", seq, "Сам", "--by", "lead", "--source", "Журнал")
        self.denied("accept", "lead", seq, "Чужое решение", "--by", "c")
        self.call("accept", "lead", seq, "Проверено", "--by", "c", "--source", "Отчёт 12")
        self.assertEqual(self.call("status")["mail"][-1]["reviewer"], "c")

    def test_change_of_owner_and_revision(self):
        seq = self.request()
        self.read(seq)
        self.call("answer", "b", seq, "3", "--evidence", "2+1")
        self.call("requeue", "T", 1, "Остановлен")
        self.call("claim", "b", "T")
        self.assertTrue(self.current()["stale"])
        self.denied("accept", "lead", seq, "Старый ответ")
        self.denied("reassign", seq, "c", "Старая версия")
        with self.assertRaises(ValueError):
            self.request("old")
        with self.assertRaises(ValueError):
            self.request(rev=2)
        self.call("dismiss", seq, "Отозвана первая версия")
        new = self.request("updated", "b", "c", "T", 2)
        self.assertEqual(self.current()["stage"], "recorded")
        self.denied("accept", "lead", new, "Перенос ответа")
        self.denied("answer", "b", seq, "Поздно", "--evidence", "Расчёт")
        self.assertEqual(self.call("status")["mail"][0]["answer"], "3")

    def test_no_read_reply_or_dispatch_after_revocation(self):
        unread = self.request()
        self.call("attempt", "b", unread, "relay")
        read = self.request("second", "a", "c")
        self.read(read, "c")
        self.call("requeue", "T", 1, "Отмена текущего назначения")
        with self.assertRaises(ValueError):
            self.request("no-owner", rev=2)
        self.denied("attempt", "b", unread, "relay", "--try", 2)
        self.denied("ack", "b", unread)
        self.denied("decline", "c", read, "Поздно")
        self.denied("answer", "c", read, "Поздно", "--evidence", "Ссылка")
        state = self.call("status")
        self.assertEqual((state["pending"], state["unread"]), (2, 1))
        self.assertTrue(all(i["stale"] and i["escalate"] for i in state["requests"]))

    def test_changed_input_and_transitive_revocation(self):
        source = self.root / "проба"
        source.write_bytes(b"1")
        self.call("add", "X", "dev", "Вход", "--inputs", source.name)
        self.call("claim", "b", "X")
        self.call("submit", "b", "X", 1, "Дано")
        self.call("approve", "lead", "X", 1, "Проверено")
        self.call("add", "Y", "qa", "Зависимость", "--needs", "X")
        self.call("claim", "c", "Y")
        self.call("submit", "c", "Y", 1, "Вывод")
        self.call("approve", "lead", "Y", 1, "Проверено")
        seq = self.request("bound", "b", "c", "Y")
        self.read(seq, "c")
        self.call("answer", "c", seq, "Первое", "--evidence", "1")
        source.write_bytes(b"2")
        self.denied("accept", "lead", seq, "Изменились входы")
        self.assertTrue(self.current()["stale"])
        self.assertTrue(self.current()["escalate"])
        self.call("invalidate", "X", 1, "Смена данных")
        self.assertEqual(self.current()["rev"], 1)
        self.denied("accept", "lead", seq, "Отозвана опора")
        self.assertEqual(self.call("dismiss", seq, "Вопрос утратил силу")["pending"], 0)

    def test_overdue_escalates_without_closing(self):
        seq = self.request()
        self.call("attempt", "b", seq, "relay")
        due = datetime.fromisoformat(self.current()["due"])
        with patch.object(board.messages, "_now", return_value=due):
            item = self.current()
            self.assertTrue(item["overdue"] and item["escalate"])
            self.denied("attempt", "b", seq, "relay", "--try", 2)
            self.call("ack", "b", seq)
            self.assertEqual(self.current()["stage"], "read")
        with patch.object(board, "now", return_value=(due + timedelta(seconds=1)).isoformat()):
            self.call("answer", "b", seq, "Поздний", "--evidence", "Протокол 2")
            self.assertTrue(self.current()["overdue"])
            self.call("accept", "lead", seq, "Проверено после срока")
        self.assertTrue(self.call("status")["mail"][0]["overdue"])

    def test_notification_routes_are_per_recipient(self):
        seq = self.call("post", "a", "@all", "К сведению")["seq"]
        self.call("attempt", "lead", seq, "direct")
        self.call("attempt", "c", seq, "relay")
        self.call("ack", "c", seq)
        self.denied("answer", "c", seq, "Не запрос", "--evidence", "Ссылка")
        self.denied("attempt", "c", seq, "relay", "--try", 2)
        self.denied("accept", "lead", seq, "Не запрос")
        items = self.call("status")["mail"]
        self.assertEqual({i["recipient"]: (i["stage"], i["route"]) for i in items},
                         {"lead": ("attempted", "direct"), "b": ("recorded", None), "c": ("read", "relay")})

    def test_concurrent_replays(self):
        def race(*args):
            barrier = Barrier(2, timeout=10)

            def process():
                barrier.wait()
                return subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", SCRIPT,
                                       self.directory, *map(str, args)], capture_output=True,
                                      timeout=30, encoding="utf-8")
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [f.result() for f in (pool.submit(process), pool.submit(process))]
            self.assertEqual(sorted(r.returncode for r in results), [0, 0 if args[0] == "post" else 2],
                             [r.stderr for r in results])
            return [json.loads(r.stdout) for r in results if r.returncode == 0]

        posted = race("post", "a", "b", "Задача", "--action", "--task", "T", "--rev", 1, "--key", "r")
        seq = posted[0]["seq"]
        self.assertEqual(posted[1]["seq"], seq)
        self.assertEqual({item["duplicate"] for item in posted}, {False, True})
        race("attempt", "b", seq, "direct")
        race("ack", "b", seq)
        race("answer", "b", seq, "Решение", "--evidence", "Пересчёт")
        race("accept", "lead", seq, "Проверено")
        self.assertEqual([e["kind"] for e in self.call("events")["events"] if e["seq"] >= seq],
                         ["message", "attempt", "ack", "answer", "accept"])


if __name__ == "__main__":
    unittest.main()
