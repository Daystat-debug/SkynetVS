"""Deterministic HTML tests. No browser, board database or filesystem fixtures required."""
from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location("dashboard", Path(__file__).with_name("dashboard.py"))
view = importlib.util.module_from_spec(spec)
spec.loader.exec_module(view)

NOW = "2026-12-15T10:42:00+00:00"
CHECK = "2026-12-15T10:35:12+00:00"
NATIVE = "/private/connection/002"


def fixture(size=350, mode="open"):
    """Return display data only. size is the number of extra log entries."""
    closed = mode != "open"
    workers = [dict(name="alfa", role="dev", state="idle", native=NATIVE),
               dict(name="beta", role="dev", state="idle" if closed else "active"),
               dict(name="gamma", role="qa", state="idle" if closed else "active")]
    tasks = []
    for key, title, owner, state, needs in [
            ("DATA", "Сверить состав исходных данных", "alfa", "accepted", []),
            ("SUM", "Пересчитать итоги по каждому разделу", "beta", "submitted", ["DATA"]),
            ("TEST", "Проверить округление на границе", "gamma", "blocked", ["DATA"]),
            ("DOC", "Подготовить отчёт", "alfa" if closed else None, "queued", ["SUM", "TEST"])]:
        if closed:
            state = "accepted"
        accepted = state == "accepted"
        rev = 2 if key == "SUM" else 1
        output = [key + ".txt"]
        prior = [dict(rev=1, state="submitted", owner="alfa", reviewer="gamma",
                      authors=["alfa"], note="", reason="Пропущен последний раздел",
                      evidence="Сумма за два раздела", basis={"DATA": dict(rev=1)})] if rev > 1 else []
        t = dict(id=key, title=title, role="qa" if owner == "gamma" else "dev",
                 rev=rev, needs=needs, owner=owner, state=state, authors=[owner] if owner else [],
                 basis={n: dict(rev=2 if n == "SUM" else 1) for n in needs} if owner else {},
                 reviewer="lead" if accepted else None, files=output, checks=[],
                 inputs=[n + ".txt" for n in needs], outputs=output,
                 note="Нужен ответ о точности" if state == "blocked" else "",
                 evidence="Проверены все разделы" if accepted or state == "submitted" else "",
                 content="b"*64 if accepted or state == "submitted" else None, stamp="c"*64 if accepted else None,
                 history=[dict(rev=rev, recorded_by="lead")] if accepted else [], prior=prior,
                 valid=None if closed else accepted, outdated=None, independence=None)
        if mode == "fresh":
            t.update(fresh="изменено" if key == "DATA" else "совпадает", affected=True,
                     detail="Изменился отпечаток файла" if key == "DATA" else "Не подтверждены опоры")
        tasks.append(t)
    msg = dict(seq=6, actor="gamma", target="alfa", recipient="alfa", at=CHECK, updated=CHECK,
               task="TEST", rev=1, body="Уточните точность округления", key="rounding", action=1,
               stage="reassign", route="direct", attempts=1, ack=0, answer=None, reason="Смена исполнителя")
    new = dict(msg, seq=7, previous=6, actor="lead", requester="gamma", recipient="beta",
               target="beta", route="relay", ack=1, stage="read", reason=None, updated=NOW)
    if closed:
        new.update(stage="accepted", answer="До сотых", reviewer="lead", evidence="Лист 3")
    events = [dict(seq=i, kind=kind, at=CHECK, actor=actor, target=target, body=body, task=task, rev=rev)
              for i, (kind, actor, target, body, task, rev) in enumerate([
                  ("bind", "lead", "alfa", NATIVE, None, None),
                  ("approve", "lead", "DATA", "Три раздела", "DATA", 1),
                  ("reject", "gamma", "SUM", "Пропущен последний раздел", "SUM", 1),
                  ("claim", "beta", "SUM", "Пересчёт", "SUM", 2),
                  ("block", "gamma", "TEST", "Нужен ответ о точности", "TEST", 1),
                  ("message", "gamma", "alfa", msg["body"], "TEST", 1),
                  ("message", "lead", "beta", new["body"], "TEST", 1),
                  ("reassign", "lead", "6", "Передан запрос #7", "TEST", 1),
                  ("ack", "beta", "7", "Прочитано", "TEST", 1)], 1)]
    for i in range(size):
        events.append(dict(seq=10+i, kind="stage", actor="lead", target="", task=None, rev=None,
                           at=NOW, body=f"Этап {i+1} · Сверка контрольной выборки"))
    return dict(goal="Проверка расчётов перед публикацией отчёта", stage="Сверка результатов",
                captured=NOW, audit_at=NOW if mode == "fresh" else CHECK, live=not closed,
                status="closed" if closed else "open", limit=10, used=3, reserved=0, free=7,
                parallel=3, active=0 if closed else 2, capacity=3 if closed else 1, environment=4,
                external=1, unread=0, pending=0 if closed else 1, requests=[] if closed else [new],
                workers=workers, tasks=tasks, events=events, mail=[msg, new], outdated={},
                next=[] if closed else ["Проверить итог SUM v2", "Дождаться ответа по запросу #7"])


class Document(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.nodes = []
        self.content = {}
        self.current = None
        self.feed(html)
        self.close()
        self.rows = json.loads(self.content["rows"])
        self.ids = [attrs["id"] for _, attrs in self.nodes if "id" in attrs]

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.nodes.append((tag, attrs))
        if tag in {"style", "script"} or attrs.get("id") == "rows":
            self.current = tag if tag != "div" else "rows"
            self.content[self.current] = ""

    def handle_data(self, data):
        if self.current:
            self.content[self.current] += data

    def handle_endtag(self, tag):
        if tag in {"style", "script", "div"}:
            self.current = None

    def element(self, key):
        return next(attrs for _, attrs in self.nodes if attrs.get("id") == key)


class DashboardTest(unittest.TestCase):
    def test_summary_and_revision_links(self):
        data = fixture()
        before = deepcopy(data)
        html = view.render(data)
        self.assertEqual(before, data)
        doc = Document(html)
        self.assertEqual(len(doc.ids), len(set(doc.ids)))
        for text in ("Сверка результатов", "Проверить итог SUM v2", "Нужен ответ о точности",
                     "2026-12-15 10:42:00 UTC", "Принято задач<b>1 / 4", "Активно / лимит<b>2 / 3",
                     "Занято другими · 1", "Свободных исполнителей<b>1", "Неиспользованных ID<b>7",
                     "Пропущен последний раздел", "Сумма за два раздела", "Проверяющий</dt><dd>gamma",
                     "Зависимости</dt><dd>SUM, TEST", "Устаревшие проверки", "Нет ответа"):
            self.assertIn(text, html)
        self.assertEqual(html.count("<small>dev</small>"), 2)
        self.assertIn("checked", doc.element("live"))
        for e in doc.rows["events"]:
            if e["task"]:
                self.assertIn(f'rev-{e["task"]}-{e["rev"]}', doc.ids)
        data["tasks"][0].update(outdated="Файл заменили", valid=False)
        data["outdated"]["DATA"] = "Файл заменили"
        html = view.render(data)
        self.assertIn("Принято задач<b>0 / 4", html)
        self.assertIn("Устаревшие проверки и задачи · 1", html)
        self.assertIn("Файл заменили", html)

    def test_partial_event_does_not_infer_revision(self):
        data = fixture(0)
        data["events"][2].update(task=None, rev=None, body="v1 · Причина")
        data["events"][3].pop("rev")
        records = {e["seq"]: e for e in Document(view.render(data)).rows["events"]}
        self.assertIsNone(records[3]["subject"])
        self.assertIsNone(records[3]["rev"])
        self.assertEqual(records[4]["subject"], "SUM")
        self.assertIsNone(records[4]["rev"])

    def test_delivery_transfer_and_acceptance(self):
        data = fixture(0, "closed")
        rows = Document(view.render(data)).rows["mail"]
        self.assertEqual(len(rows), 2)
        new, first = rows
        self.assertEqual((first["actor"], first["target"], first["kind"]),
                         ("gamma", "alfa", "Запрос передан"))
        self.assertEqual((new["actor"], new["target"], new["kind"]), ("lead", "beta", "Ответ принят"))
        fields = dict(new["fields"])
        self.assertIn("через координатора", fields["Маршрут"])
        self.assertEqual(fields["Вместо запроса"], "#6")
        self.assertEqual(fields["Свидетельство"], "Лист 3")
        self.assertEqual(fields["Обновлено"], "2026-12-15 10:42:00 UTC")
        self.assertEqual(fields["Проверяющий"], "lead")

    def test_archive_and_fresh_report(self):
        archive = fixture(0, "closed")
        snapshot = view.render(archive)
        self.assertIn("Принято при закрытии", snapshot)
        self.assertIn("После закрытия не сверено", snapshot)
        self.assertIn("2026-12-15 10:35:12 UTC", snapshot)
        self.assertNotIn("Сверено сейчас", snapshot)
        self.assertIn("disabled", Document(snapshot).element("live"))
        data = fixture(0, "fresh")
        for state in ("совпадает", "изменено", "отсутствует", "ошибка доступа", "невозможно"):
            with self.subTest(state=state):
                data["tasks"][0].update(fresh=state, detail="Проверка DATA")
                report = view.render(data)
                self.assertIn(f">{state}<", report)
                self.assertIn("Проверка DATA", report)
                self.assertIn("Принято при закрытии<b>4 / 4", report)
                self.assertIn("Сверено сейчас · 2026-12-15 10:42:00 UTC", report)
        self.assertEqual(view.render(archive), snapshot)

    def test_text_safety_and_static_csp(self):
        data = fixture()
        attack = '</div><script>alert("тест")</script><img src=x onerror=alert(1)> & "'
        data.update(goal=attack, stage=attack, next=[attack])
        data["tasks"][0].update(title=attack, evidence=attack)
        data["tasks"][1]["prior"][0].update(reason=attack)
        data["events"][1].update(body=attack)
        data["mail"][-1].update(body=attack, answer=attack)
        html = view.render(data)
        self.assertNotIn(NATIVE, html)
        self.assertNotIn(attack, html)
        doc = Document(html)
        self.assertEqual(doc.rows["mail"][0]["body"], attack)
        self.assertEqual(doc.rows["events"][-2]["body"], attack)
        tags = [tag for tag, _ in doc.nodes]
        self.assertNotIn("img", tags)
        self.assertEqual(tags.count("script"), 1)
        for _, attrs in doc.nodes:
            self.assertNotIn("src", attrs)
            self.assertFalse(any(k.startswith("on") for k in attrs))
            if "href" in attrs:
                self.assertTrue(attrs["href"].startswith("#"))
        policy = next(a["content"] for t, a in doc.nodes if a.get("http-equiv") == "Content-Security-Policy")
        self.assertIn("default-src 'none'", policy)
        self.assertNotIn("unsafe", policy)
        for name in ("script", "style"):
            pin = b64encode(sha256(doc.content[name].encode()).digest()).decode()
            self.assertIn(f"{name}-src 'sha256-{pin}'", policy)
        for token in ("innerHTML", "eval(", "fetch(", "document.write", "localStorage"):
            self.assertNotIn(token, doc.content["script"])

    def test_large_journal_empty_mail_and_long_labels(self):
        title = "Заголовок" * 110
        data = fixture(12000)
        data.update(mail=[], requests=[], pending=0, stage=title, goal=title)
        data["tasks"][0]["title"] = title
        html = view.render(data)
        self.assertIn(title, html)
        self.assertIn("Сообщений пока нет", html)
        doc = Document(html)
        self.assertEqual(doc.rows["mail"], [])
        self.assertEqual([x["seq"] for x in doc.rows["events"]], list(range(12009, 0, -1)))
        self.assertLess(len(doc.nodes), 500)
        for key in ("events", "mail", "query", "kind", "actor", "subject", "page", "forward"):
            self.assertIn(key, doc.ids)


if __name__ == "__main__":
    unittest.main()
