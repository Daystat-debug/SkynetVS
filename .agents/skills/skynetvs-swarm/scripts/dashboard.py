"""Read-only local board. No server, scripts, fonts or external resources."""
from collections import Counter
from html import escape

STATES = {
    "open": ("go", "В работе"), "paused": ("wait", "Пауза"), "closed": ("ok", "Завершено"),
    "reserved": ("wait", "Резерв"), "active": ("go", "Работает"), "idle": ("", "Свободен"),
    "retired": ("", "Закрыт"), "queued": ("", "В очереди"), "ready": ("go", "Готова к старту"),
    "working": ("go", "В работе"), "blocked": ("bad", "Заблокирована"),
    "submitted": ("wait", "На проверке"), "accepted": ("ok", "Принята"),
    "cancelled": ("", "Отменена"),
    "outdated": ("bad", "Устарела"), "unread": ("wait", "Не прочитан"),
    "read": ("bad", "Нет ответа"), "answered": ("go", "Ждёт приёмки"),
}

CSS = """
*{box-sizing:border-box}
:root{color-scheme:light;--text:#162c37;--muted:#506472;--rule:#dbe4e6;--teal:#007569;
 --surface:white;--base:#f3f6f7;--tag:#eaf0f3;--green:#def5ed;--blue:#e4effe}
body{margin:0;color:var(--text);background:var(--base);font:14px/1.48 'Segoe UI',sans-serif;
 overflow-wrap:anywhere}
main{width:min(1440px,96%);margin:0 auto 3rem}
header,.row,.edge{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header{padding:18px 0 0;font-size:16px}
.logo{background:#123444;color:#7ff6cf;padding:4px 8px;border-radius:6px;
 font:bold 15px/1.45 Consolas,monospace}
h1{font-size:clamp(20px,2.1vw,30px);line-height:1.2;letter-spacing:-.02em;margin:16px 0 20px}
h2{font-size:16px;padding:12px 16px;margin:0}
small,footer,code,.hint,dd,time{font-size:12px;color:var(--muted)}
code,time,.num,.edge{font-family:Consolas,monospace}
code{font-size:13px;font-weight:bold}
.right{margin-left:auto}
section,.stats{background:var(--surface);border:1px solid var(--rule);border-radius:11px}
.stats{display:grid;grid-template-columns:repeat(5,1fr);margin:0 0 16px;padding:12px 0}
.stat{padding:0 16px;font-size:13px;color:var(--muted)}
.stat+.stat{border-left:1px solid var(--rule)}
.stat b{display:block;color:var(--text);font-size:21px;font-variant-numeric:tabular-nums}
.num{font-size:12px;font-weight:normal;color:var(--muted)}
.layout{display:grid;grid-template-columns:minmax(0,1.8fr) minmax(320px,1fr);gap:16px;align-items:start}
aside section+section{margin-top:16px}aside{grid-column:2;grid-row:1 / span 2}
article,.empty,.hint,.edge{border-top:1px solid var(--rule);padding:11px 16px}
.task{display:grid;grid-template-columns:minmax(0,1fr) minmax(135px,26%);gap:12px}
.task b{display:block;margin:4px 0}
p,details{margin:5px 0 0;white-space:pre-wrap}
summary{cursor:pointer;color:var(--teal);font-size:13px}
dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:4px 8px;margin:8px 0 0}
dt{font-size:12px}dd{margin:0}
.tag{display:inline-block;font-size:12px;line-height:1.45;font-weight:600;
 padding:3px 8px;border-radius:6px;background:var(--tag);color:var(--muted)}
.go{background:var(--blue);color:#144fa2}.ok{background:var(--green);color:#026047}
.bad{background:#ffe5e2;color:#a02827}.wait{background:#fff1ce;color:#834907}
.person{padding-block:8px}.person code{color:var(--text)}
.talk{border-left:3px solid var(--teal);padding-left:13px}
.talk code,.edge b,.arrow{color:var(--teal)}
.event{font-size:13px;color:var(--muted)}
.edge{align-items:center;font-size:12px}
.edge span{flex:1}
.edge em{width:26%;height:6px;border-radius:5px;background:var(--tag)}
.edge i{display:block;height:100%;border-radius:5px;background:var(--teal)}
footer{margin-top:14px}
@media (max-width:860px){.layout{grid-template-columns:1fr}aside{grid-column:1;grid-row:2}main{width:94%}
 .stat{padding:0 8px}.stat b{font-size:18px}.stats{font-size:12px}}
@media (max-width:570px){.stats{grid-template-columns:1fr 1fr;gap:8px}
 .stat+.stat{border:0}.task{grid-template-columns:1fr;gap:2px}
 .person small{order:3;flex-basis:100%}header .right{margin:0;flex-basis:100%}}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--text:#e3edf3;--muted:#acbccb;
 --surface:#16232e;--base:#0e1922;--rule:#2e414e;--tag:#223341;--teal:#68dcc2}
 .go{color:#a7cdff;background:#183c62}.ok{color:#84ebc2;background:#163e36}
 .bad{color:#ffb1ad;background:#512c32}.wait{color:#ffda8a;background:#503e1e}}
"""


def esc(value):
    return escape(str(value if value is not None else ""))


def badge(state):
    style, title = STATES.get(state, ("", state))
    return f'<span class="tag {style}">{esc(title)}</span>'


def panel(title, body, empty="Пока нет записей", count=None):
    total = "" if count is None else f'<span class="num right">{count}</span>'
    content = "".join(body) or f'<div class="empty">{empty}</div>'
    return f'<section><h2 class="row">{title}{total}</h2>{content}</section>'


def task(item):
    basis = ", ".join(f"{key} v{v['rev']}" for key, v in item["basis"].items())
    decision = item["history"][-1] if item["state"] == "accepted" else {}
    fields = [("Запись", ", ".join(item["files"]) or "Только чтение"),
              ("Опора", basis), ("Пересчёт", ", ".join(item["checks"])),
              ("Входы", ", ".join(item["inputs"])), ("Выходы", ", ".join(item["outputs"])),
              ("Снимок", item["content"] or "Без снимка"), ("Версия", item["stamp"]),
              ("Авторы", ", ".join(item["authors"])), ("Внёс", decision.get("recorded_by")),
              ("Источник", decision.get("source")),
              ("Проверяет", item["reviewer"]), ("Результат", item["evidence"]), ("Примечание", item.get("note"))]
    info = "".join(f"<dt>{k}</dt><dd>{esc(v)}</dd>" for k, v in fields if v)
    deps = f' · После {esc(", ".join(item["needs"]))}' if item["needs"] else ""
    alert = "".join(f'<p class="bad">{esc(message)}</p>'
                    for message in (item["outdated"], item["independence"]) if message)
    state = "outdated" if item["outdated"] and item["state"] == "accepted" else item["state"]
    return (f'<article class="task"><div><div class="row"><code>{esc(item["id"])} v{item["rev"]}</code>'
            f'{badge(state)}</div><b>{esc(item["title"])}</b>{alert}'
            f'<details><summary>Подробности</summary><dl>{info}</dl></details></div>'
            f'<div>{esc(item["owner"] or "Не назначен")}<br>'
            f'<small>{esc(item["role"])}{deps}</small></div></article>')


EVENTS = dict(init="Открытие", reserve="Резерв", bind="Подключение", failed="Нет запуска",
              idle="Ожидание", wake="Возврат", retire="Отключение", add="Задача", claim="Взята",
              block="Блокировка", submit="На проверку", approve="Принята", reject="Доработка",
              invalidate="Отзыв", cancel="Отмена", requeue="В очередь", pause="Пауза",
              resume="Продолжение", close="Завершение", ack="Прочитано", dismiss="Запрос снят",
              answer="Ответ", accept="Ответ принят", reassign="Переназначение", outdated="Устарела")


def request(row):
    return (f'<article><div class="row"><code>#{row["seq"]} → {esc(row["recipient"])}</code>'
            f'{badge(row["stage"])}</div><p>{esc(row["body"])}</p>'
            f'<p>{esc(row["answer"])}</p></article>')


def event(e):
    chat = e["kind"] == "message"
    target = f'<span class="arrow">→</span> {esc(e["target"])}' if e["target"] else ""
    label = "" if chat else f'<span class="tag">{esc(EVENTS.get(e["kind"],e["kind"]))}</span>'
    return (f'<article class="{"talk" if chat else "event"}"><div class="row">'
            f'<code>{esc(e["actor"])}</code>{target}{label}'
            f'<time class="right">#{esc(e["seq"])} · {esc(e["at"][:19].replace("T", " "))} UTC</time></div>'
            f'<p>{esc(e["body"])}</p></article>')


def render(data: dict) -> str:
    workers, tasks, events = data["workers"], data["tasks"], data["events"]
    live = data["live"] and data["status"] == "open"
    refresh = '<meta http-equiv="refresh" content="10">' if live else ""
    mode = "Обновление каждые 10 с" if live else "Снимок"
    total = sum(t["state"] != "cancelled" for t in tasks)
    done = sum(t["state"] == "accepted" and not t["outdated"] for t in tasks)
    active = sum(w["state"] == "active" for w in workers)
    figures = [("Принято задач", f"{done} / {total}"), ("Активно / лимит", f"{active} / {data['parallel']}"),
               ("Использовано ID", f"{data['used']} / {data['limit']}"),
               ("В резерве", data["reserved"]), ("Свободных ID", data["free"])]
    stats = "".join(f'<div class="stat"><b>{esc(v)}</b>{k}</div>' for k, v in figures)
    roster = (f'<article class="row person"><code>{esc(w["name"])}</code>'
              f'<small>{esc(w["role"])}</small><span class="right">{badge(w["state"])}</span></article>'
              for w in workers)
    pairs = Counter((e["actor"], e["target"]) for e in events if e["kind"] == "message")
    top = max(pairs.values(), default=1)
    edges = (f'<div class="edge"><span>{esc(a)} <b>→</b> {esc(b)}</span>'
             f'<em><i style="width:{n * 100 // top}%"></i></em>{n}</div>'
             for (a, b), n in pairs.most_common(8))
    order = ("blocked", "working", "submitted", "ready", "queued", "accepted", "cancelled")
    queue = sorted(tasks, key=lambda t: -1 if t["outdated"] else order.index(t["state"]))
    outdated = (f'<article><code>{esc(k)}</code><p>{esc(reason)}</p></article>'
                for k, reason in data["outdated"].items())
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">{refresh}
<title>SkynetVS Swarm · {esc(data["goal"])}</title><style>{CSS}</style></head>
<body><main><header><span class="logo">SV</span><strong>SkynetVS Swarm</strong>
{badge(data["status"])}<small class="right">Снимок данных при записи · 0.3.1 · {mode}</small></header>
<h1>{esc(data["goal"])}</h1><div class="stats">{stats}</div>
<div class="layout">{panel("Задачи", map(task, queue), "Задачи ещё не назначены", len(queue))}
{panel("Сообщения и события", map(event, reversed(events)), count=len(events))}
<aside>{panel("Непрочитанные сообщения", [], "По всем получателям, включая запросы", data["unread"])}
{panel("Неисполненные запросы", map(request, data["requests"]), "Открытых запросов нет", data["pending"])}
{panel("Устаревшие проверки и результаты", outdated, "Нет известных изменений", len(data["outdated"]))}
{panel("Исполнители", roster, "Пока нет исполнителей", len(workers))}
{panel("Кто кому пишет", edges, "Сообщений пока нет")}
<p class="hint">До восьми частых направлений в текущей ленте. Числа обозначают отправку. Получение проверяйте отдельно.</p></aside></div>
<footer>Только чтение · Состояние по записям команды · Последние {len(events)} событий, новые сверху</footer>
</main></body></html>"""
