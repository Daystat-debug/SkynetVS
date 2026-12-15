"""Read-only, self-contained view of a Swarm snapshot. No file or network access."""
from base64 import b64encode
from hashlib import sha256
from html import escape
import json

STATES = {
    "open": ("go", "В работе"), "paused": ("wait", "Пауза"), "closed": ("", "Архив"),
    "reserved": ("wait", "Резерв"), "active": ("go", "Работает"), "idle": ("ok", "Свободен"),
    "retired": ("", "Завершил работу"), "queued": ("", "В очереди"), "ready": ("go", "Готова к старту"),
    "working": ("go", "В работе"), "blocked": ("bad", "Заблокирована"),
    "submitted": ("wait", "На проверке"), "accepted": ("ok", "Принята"),
    "cancelled": ("", "Отменена"), "outdated": ("bad", "Устарела"),
    "rejected": ("bad", "Возвращена"), "invalidated": ("bad", "Отозвана"),
}
EVENTS = dict(init="Открытие", reserve="Резерв", bind="Подключение", failed="Нет запуска",
              idle="Ожидание", wake="Возврат", retire="Отключение", add="Задача", claim="Взята",
              block="Блокировка", submit="На проверку", approve="Принята", reject="Доработка",
              invalidate="Отзыв", cancel="Отмена", requeue="В очередь", pause="Пауза",
              resume="Продолжение", close="Завершение", ack="Прочитано", dismiss="Запрос снят",
              answer="Ответ", accept="Ответ принят", reassign="Переназначение", outdated="Устарела",
              message="Сообщение", attempt="Попытка доставки", decline="Отказ", stage="Смена этапа",
              parallel="Параллельность", finding="Подтверждённая находка", ready="Готовность",
              handover="Передача учёта", role="Смена специализации")
STAGES = dict(recorded="Записано", attempted="Попытка доставки", read="Прочитано",
              answered="Ждёт приёмки", declined="Отказ", accepted="Ответ принят",
              dismiss="Запрос снят", reassign="Запрос передан")
ROUTES = dict(direct="напрямую", relay="через координатора", resume="возобновление хода")

CSS = """
*{box-sizing:border-box;min-width:0}
:root{color-scheme:light;--text:#172e3e;--muted:#526778;--line:#dce4e9;--base:#f3f6f8;--card:white;
 --tag:#ecf0f4;--accent:#006956;--wash:#e1f4ec;--warn:#923228;--rose:#fff0ec}
body{margin:0;color:var(--text);background:var(--base);font:14px/1.45 'Segoe UI',sans-serif;
 overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{width:min(1440px,95%);margin:0 auto 2rem}
header,.row,.tools,.pager{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header{padding:14px 0;font-size:16px;border-bottom:1px solid var(--line)}
.logo{background:#123444;color:#7ff6cf;padding:4px 8px;border-radius:6px;font:bold 15px Consolas,monospace}
.title{font-weight:680;font-size:clamp(20px,2vw,28px);line-height:1.2;letter-spacing:-.02em;margin:4px 0 14px}
.title summary{color:inherit;font:inherit}
h2{font-size:16px;padding:12px 16px;margin:0}
h3{margin:0 0 4px;font-size:12px;letter-spacing:.06em;text-transform:uppercase}
p,dl{margin:6px 0 0}
time,small,footer,dt,.meta,label,.pager{color:var(--muted);font-size:12px}
code{font:600 13px Consolas,monospace}
a,summary,.accent{color:var(--accent)}
a{text-underline-offset:3px}
summary,button,input[type=checkbox]{cursor:pointer}
summary{font-size:13px;font-weight:600}
details[open]>summary{margin-bottom:6px}
:focus-visible,:target{outline:2px solid var(--accent);outline-offset:3px}
:target{scroll-margin:20px}
.right{margin-left:auto}
.stage{margin-top:12px;font-weight:650}
.stats,.layout,.overview{display:grid;gap:14px;align-items:start;margin-bottom:14px}
.overview{grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch}
.layout{grid-template-columns:minmax(0,1.85fr) minmax(310px,1fr)}
section,.stats,.notice{background:var(--card);border:1px solid var(--line);border-radius:11px}
.layout{margin-top:12px}
aside section+section{margin-top:14px}
.notice{padding:10px 16px;border-left:4px solid currentColor}
.notice details{margin-top:6px}
.notice p,.notice li{color:var(--text)}
.notice ul{padding-left:16px;margin:0}
.stats{grid-template-columns:repeat(5,minmax(0,1fr));gap:0;align-items:stretch;padding:10px 0}
.stat{padding:0 14px;color:var(--muted);font-size:13px}
.stat+.stat{border-left:1px solid var(--line)}
.stat b{display:block;color:var(--text);font-size:22px}
.stat small{display:block}
article,.empty,.tools,.pager{border-top:1px solid var(--line);padding:11px 16px}
.tag{display:inline-block;font-size:12px;font-weight:600;line-height:1.5;
 padding:2px 8px;border-radius:6px;background:var(--tag);color:var(--muted)}
.go{background:#e5efff;color:#124c99}.ok{background:var(--wash);color:var(--accent)}
.bad{background:var(--rose);color:var(--warn)}.wait{background:#fff1ce;color:#834907}
.tasktitle{font-weight:600;margin:5px 0}
.tasktitle summary{font:inherit;color:inherit}
.task .bad:not(.tag){padding:4px 8px;border-radius:6px}
.task details{margin-top:6px}
.prior{border-left:2px solid var(--line);padding-left:12px}
dl{display:grid;grid-template-columns:minmax(95px,22%) minmax(0,1fr);gap:4px 10px;font-size:13px}
dd{margin:0}
.person{padding-block:8px}
.person code{min-width:18%}
button,select,input{font:inherit;accent-color:var(--accent)}
button,select,input:not([type=checkbox]){background:var(--card);border:1px solid var(--line);
 color:var(--text);border-radius:6px;padding:6px 10px;font-size:13px}
button:disabled{opacity:.5;cursor:default}
button:hover:enabled,button[aria-pressed=true]{color:var(--accent);border-color:var(--accent);background:var(--wash)}
.tools label{flex:1}
.tools label:last-of-type{flex:1.4}
.tools select,.tools input{display:block;width:100%;margin-top:3px;height:34px}
.tools{align-items:flex-end}
input[type=number]{width:75px}
.entry{font-size:13px}
.entry p{white-space:pre-wrap}
footer{padding-top:12px}
[hidden]{display:none!important}
@media(max-width:850px){
 .layout{grid-template-columns:minmax(0,1fr)}
 .stats{grid-template-columns:repeat(3,minmax(0,1fr));row-gap:12px}
 .stat+.stat{border:0}
 .tools label,.tools label:last-of-type{flex:1 1 36%}
}
@media(max-width:570px){
 .stats{grid-template-columns:repeat(2,minmax(0,1fr))}
 .overview,dl{grid-template-columns:minmax(0,1fr)}
 header .right{margin:0;flex-basis:100%}
 .tools label,.tools label:last-of-type{flex-basis:100%}
}
@media(prefers-color-scheme:dark){
 :root{color-scheme:dark;--text:#e3edf3;--muted:#acbccb;--card:#16232e;--base:#0e1922;
 --line:#334b5c;--tag:#223341;--accent:#76e6c8;--wash:#164137;--warn:#ffb1ad;--rose:#512c32}
 .go{color:#a7cdff;background:#183c62}.wait{color:#ffda8a;background:#503e1e}
}
"""

# The script and stylesheet are constant. All untrusted rows enter the DOM as text.
SCRIPT = """
(() => {
  const el = id => document.getElementById(id);
  const logs = JSON.parse(el("rows").textContent);
  el("rows").remove();
  const saved = history.state || {};
  const filters = ["kind","actor","subject"];
  const size = 40;
  let mode = saved.mode === "mail" ? "mail" : "events";
  let page = Number(saved.page) || 1;
  let matches = [];

  function remember() {
    const state = {mode, page, query:el("query").value, live:el("live").checked,
      open:Array.from(document.querySelectorAll("details[open]"), node => node.id),
      folded:Array.from(document.querySelectorAll("details:not([open]) details[open]"),
        node => node.parentElement.closest("details:not([open])").id)};
    for (const id of filters) state[id] = el(id).value;
    try {
      history.replaceState(state, "");
    } catch {
      el("live").checked = false;
      el("warning").hidden = false;
    }
  }

  function expand(node) {
    for (let box = node; box; box = box.parentElement.closest("details")) box.open = true;
  }
  for (const id of saved.open || []) {
    const box = el(id);
    if (box && box.tagName === "DETAILS") expand(box);
  }
  for (const id of saved.folded || []) {
    const box = el(id);
    if (box && box.tagName === "DETAILS") box.open = false;
  }
  document.addEventListener("click", event => {
    const link = event.target.closest("a[href^='#rev-']");
    if (!link) return;
    const box = el(link.getAttribute("href").slice(1));
    if (!box) return;
    event.preventDefault();
    expand(box);
    box.querySelector("summary").focus({preventScroll:true});
    box.scrollIntoView({block:"center"});
    remember();
  });

  function add(parent, tag, text, style="") {
    const node = document.createElement(tag);
    node.className = style;
    node.textContent = text;
    parent.append(node);
    return node;
  }
  function entry(row) {
    const article = document.createElement("article");
    article.className = "entry";
    const line = add(article, "div", "", "row");
    add(line, "code", "#" + row.seq);
    add(line, "span", row.kind, "tag");
    add(line, "strong", row.actor);
    if (row.target) add(line, "span", "→ " + row.target);
    if (row.task) {
      const key = "rev-" + row.task + "-" + row.rev;
      const title = row.task + (row.rev == null ? " · ревизия не указана" : " v" + row.rev);
      if (row.rev != null && el(key)) {
        add(line, "a", title).setAttribute("href", "#" + key);
      } else {
        add(line, "span", title, "meta");
      }
    }
    add(line, "time", row.at, "right");
    if (row.body) add(article, "p", row.body);
    if (row.fields) {
      const info = add(article, "dl", "");
      for (const [k,v] of row.fields) {
        add(info, "dt", k);
        add(info, "dd", v);
      }
    }
    return article;
  }
  function show() {
    const count = matches.length;
    const pages = Math.max(1, Math.ceil(count / size));
    page = Math.max(1, Math.min(page, pages));
    el("page").max = pages;
    el("page").value = page;
    el("pages").textContent = "из " + pages;
    el("back").disabled = page === 1;
    el("forward").disabled = page === pages;
    const start = (page - 1) * size;
    const end = Math.min(count, start + size);
    el("found").textContent = count ? (start+1) + "–" + end + " из " + count : "Нет записей";
    el("results").replaceChildren(...matches.slice(start, end).map(entry));
    if (!count) add(el("results"), "p",
      logs[mode].length ? "Нет совпадений" : (mode === "mail" ? "Сообщений пока нет" : "Событий пока нет"), "empty");
  }
  function select(reset=true) {
    const q = el("query").value.trim().toLowerCase();
    const values = filters.map(key => [key, el(key).value]).filter(([, value]) => value);
    matches = logs[mode].filter(row =>
      values.every(([key,value]) => value === row[key]) &&
      (!q || ("#" + row.seq + " " + [row.at,row.actor,row.target,row.kind,row.subject,
        row.body,...(row.fields || []).flat()].join(" ")).toLowerCase().includes(q)));
    if (reset) page = 1;
    show();
  }
  function choose(initial={}) {
    for (const id of ["mail","events"]) el(id).setAttribute("aria-pressed", id === mode);
    for (const id of filters) {
      const choices = new Set(logs[mode].map(row => row[id]).filter(Boolean));
      el(id).replaceChildren(new Option("Все",""));
      for (const v of Array.from(choices).sort()) el(id).add(new Option(v,v));
      if (choices.has(initial[id])) el(id).value = initial[id];
    }
    el("query").value = initial.query || "";
    select(false);
  }

  for (const id of ["mail","events"]) el(id).onclick = () => {
    mode = id;
    page = 1;
    choose();
  };
  el("reset").onclick = () => { page = 1; choose(); };
  for (const id of filters) el(id).onchange = () => select();
  el("query").oninput = () => select();
  el("page").onchange = () => { page = parseInt(el("page").value,10) || 1; show(); };
  el("back").onclick = () => { page--; show(); };
  el("forward").onclick = () => { page++; show(); };
  el("live").checked = !el("live").disabled && saved.live !== false;
  choose(saved);
  let timer;
  function saveSoon() {
    clearTimeout(timer);
    timer = setTimeout(remember, 150);
  }
  for (const name of ["input","change","toggle","click"]) document.addEventListener(name, saveSoon, true);
  window.addEventListener("beforeunload", remember);
  if (!el("live").disabled) setInterval(() => {
    if (el("live").checked && !document.hidden &&
        !document.activeElement.matches("input[type=search],input[type=number],select") && !window.getSelection().toString()) {
      remember();
      if (el("live").checked) location.reload();
    }
  }, 10000);
})();
"""


def esc(value):
    return escape(str(value if value is not None else ""))


def utc(value):
    if not value:
        return "время не записано"
    return value.removesuffix("+00:00").removesuffix("Z").replace("T", " ") + " UTC"


def tag(text, style=""):
    return f'<span class="tag {style}">{esc(text)}</span>'


def badge(state):
    style, title = STATES.get(state, ("", state))
    return tag(title, style)


def compact(text, key, width=110):
    if len(text) <= width:
        return esc(text)
    return (f'<details id="{esc(key)}"><summary>{esc(text[:width])}…</summary>'
            f'<p>{esc(text)}</p></details>')


def heading(title, count):
    return f'<h2 class="row">{title}<span class="tag right">{esc(count)}</span></h2>'


def info(fields):
    return "".join(f"<dt>{k}</dt><dd>{esc(v)}</dd>" for k, v in fields if v)


def revision(item, records):
    record = records.get(item["rev"], item)
    basis = ", ".join(f"{key} v{v['rev']}" for key, v in item.get("basis", {}).items())
    return info([("Исполнитель", item.get("owner")),
                 ("Авторы", ", ".join(item.get("authors", []))),
                 ("Проверяющий", item.get("reviewer")),
                 ("Решение внёс", record.get("recorded_by")), ("Источник", record.get("source")),
                 ("Пересчёт с нуля", item.get("fresh_reason")),
                 ("Только модель занятости", item.get("scope_only")),
                 ("Без входных файлов", item.get("generate")),
                 ("Опоры", basis), ("Результат", item.get("evidence")),
                 ("Примечание", item.get("note")), ("Причина возврата", item.get("reason"))])


def task(item, closed):
    key, rev, state = esc(item["id"]), esc(item["rev"]), item["state"]
    records = {r["rev"]: r for r in item["history"]}
    fields = info([("Зависимости", ", ".join(item["needs"]) or "Нет"),
                   ("Пересчёт", ", ".join(item["checks"])),
                   ("Область записи", ", ".join(item["files"]) or "Только чтение"),
                   ("Входы", ", ".join(item["inputs"])), ("Выходы", ", ".join(item["outputs"])),
                   ("Снимок файлов", item["content"] or "Без снимка"), ("Отпечаток сдачи", item["stamp"])])
    prior = "".join(
        f'<details class="prior" id="rev-{key}-{esc(p["rev"])}">'
        f'<summary>{key} v{esc(p["rev"])} · прежняя ревизия</summary>'
        f'{badge(p["state"])}<dl>{revision(p, records)}</dl></details>'
        for p in reversed(item["prior"]))
    status = tag("Принята при закрытии") if closed and state == "accepted" else badge(state)
    if item["outdated"]:
        status = ("" if state == "accepted" else status) + badge("outdated")
    if item.get("fresh"):
        status += tag(item["fresh"], "ok" if item["fresh"] == "совпадает"
                      and not item.get("affected") else "wait")
        if item.get("affected"):
            status += tag("Требуется проверка", "bad")
    alerts = "".join(f'<p class="bad">{esc(s)}</p>'
                     for s in (item["outdated"], item["independence"]) if s)
    detail = f'<p class="meta">{esc(item["detail"])}</p>' if item.get("detail") else ""
    return (f'<article class="task"><div class="row"><code>{key} v{rev}</code>{status}'
            f'<span class="right">{esc(item["owner"] or "Не назначен")} · {esc(item["role"])}</span></div>'
            f'<div class="tasktitle">{compact(item["title"], f"title-{key}")}</div>{alerts}{detail}'
            f'<details id="rev-{key}-{rev}"><summary>Подробности'
            f'{" и прежние ревизии" if prior else ""}</summary>'
            f'<dl>{revision(item, records)}{fields}</dl>{prior}</details></article>')


def stage(row):
    name = row["stage"]
    if name == "read" and row["action"]:
        return "Прочитано · Нет ответа"
    return STAGES.get(name, name)


def request(row):
    return (f'<article><div class="row"><code>#{esc(row["seq"])} · {esc(row["actor"])}'
            f' → {esc(row["recipient"])}</code>{tag(stage(row), "wait")}</div>'
            f'<p>{esc(row["body"])}</p><p>{esc(row["answer"])}</p></article>')


def journal_row(e, mail=False):
    # Project only display fields. In particular, bind bodies contain private native IDs.
    task_id, rev = e.get("task"), e.get("rev")
    label = task_id and (f"{task_id} v{rev}" if rev is not None else task_id)
    row = dict(seq=e["seq"], at=utc(e["at"]), actor=e["actor"], task=task_id, rev=rev,
               subject=label, body=e.get("body"))
    if not mail:
        if e["kind"] == "bind":
            row["body"] = None
        return dict(row, kind=EVENTS.get(e["kind"], e["kind"]), target=e["target"])
    flags = ", ".join(label for key, label in [
        ("overdue", "Пропущен срок ответа"), ("stale", "Ревизия устарела"),
        ("escalate", "Нужен координатор")] if e.get(key))
    route = ROUTES.get(e["route"], e["route"] or "не записан")
    fields = [("Тип", "Запрос" if e["action"] else "Уведомление"), ("Ключ", e["key"]),
              ("От кого запрос", e.get("requester") if e.get("requester") != e["actor"] else None),
              ("Группа", e["target"] if e["target"] != e["recipient"] else None),
              ("Маршрут", f'{route} · попыток {e["attempts"]}'),
              ("Чтение", "Подтверждено" if e["ack"] == 1 else "Не подтверждено"),
              ("Срок ответа", utc(e["due"]) if e.get("due") else None), ("Внимание", flags),
              ("Вместо запроса", f'#{e["previous"]}' if e.get("previous") else None),
              ("Ответ", e.get("answer")), ("Свидетельство", e.get("evidence")),
              ("Отказ", e.get("refusal")), ("Время ответа", utc(e["replied"]) if e.get("replied") else None),
              ("Решение", e.get("reason")), ("Проверяющий", e.get("reviewer")),
              ("Источник", e.get("source")), ("Обновлено", utc(e.get("updated")))]
    return dict(row, kind=stage(e), target=e["recipient"], fields=[(k, v) for k, v in fields if v])


def journal(data):
    logs = dict(events=[journal_row(e) for e in reversed(data["events"])],
                mail=[journal_row(e, True) for e in reversed(data["mail"])])
    # This is HTML text, not a script, an attribute, or an HTML template.
    rows = escape(json.dumps(logs, ensure_ascii=False, separators=(",", ":")), quote=False)
    return f"""
<section id="journal"><h2 class="row">Журнал
<button id="events">События · {len(logs["events"])}</button>
<button id="mail">Переписка · {len(logs["mail"])}</button>
<small class="right">Новые сверху · переписка по получателям</small></h2>
<div class="tools">
<label>Событие или статус<select id="kind"></select></label>
<label>Отправитель<select id="actor"></select></label>
<label>Задача и ревизия<select id="subject"></select></label>
<label>Поиск<input id="query" type="search" placeholder="Текст, адресат, #номер"></label>
<button id="reset">Сбросить</button></div>
<div class="pager"><span id="found" aria-live="polite"></span>
<button id="back" class="right">Назад</button>
<label>Страница <input type="number" id="page" min="1"></label><span id="pages"></span>
<button id="forward">Вперёд</button></div>
<div id="results"></div><div hidden id="rows">{rows}</div>
<noscript>Для просмотра журнала включите JavaScript или используйте команду events.</noscript>
</section>"""


def issues(data):
    for t in data["tasks"]:
        problems = [t["outdated"], t["independence"]]
        if t["state"] == "blocked":
            problems.append(t.get("note") or "Нет причины блокировки")
        if t.get("affected"):
            problems.append(t["detail"])
        elif t.get("fresh") not in {None, "совпадает"} and t["content"]:
            problems.append(t["fresh"])
        for message in problems:
            if message:
                yield f'{t["id"]} v{t["rev"]} · {message}'
    for r in data["requests"]:
        if r.get("escalate"):
            yield f'Запрос #{r["seq"]} → {r["recipient"]} · {stage(r)} · нужен координатор'


def notice(key, title, rows, empty, style):
    body = compact(rows[0], key + "-first") if rows else empty
    if len(rows) > 1:
        rest = "".join(f"<li>{esc(row)}</li>" for row in rows[1:])
        body += (f'<details id="{key}"><summary>Ещё {len(rows)-1}</summary>'
                 f'<ul>{rest}</ul></details>')
    return f'<div class="notice {style}"><h3>{title}</h3>{body}</div>'


def overview(data, closed):
    tasks, workers = data["tasks"], data["workers"]
    problems = list(issues(data))
    alerts = notice("alerts", "Препятствия", problems, "Нет отмеченных препятствий",
                    "bad" if problems else "")
    step = notice("steps", "Следующее действие", data["next"], "Нет рекомендаций", "accent")
    total = sum(t["state"] != "cancelled" for t in tasks)
    done = sum(t["state"] == "accepted" and not t["outdated"] for t in tasks)
    idle = sum(w["state"] == "idle" for w in workers)
    fresh = any(t.get("fresh") for t in tasks)
    affected = sum(bool(t.get("affected") or (t.get("content") and t.get("fresh")
                                            and t["fresh"] != "совпадает")) for t in tasks)
    figures = [
        ("Принято при закрытии" if closed else "Принято задач", f"{done} / {total}",
         f"Требуют сверки · {affected}" if fresh else f'Устаревшие проверки и задачи · {len(data["outdated"])}'),
        ("Активно / лимит", f'{data["active"]} / {data["parallel"]}',
         f'Свободно мест · {data["capacity"]}'),
        ("Мест в среде", data["environment"] if data.get("environment_source") == "explicit"
         else "неизвестно", f'Занято другими · {data["external"]} · ' +
         ("задано явно" if data.get("environment_source") == "explicit"
          else f'оценка {data["environment"]} из {data.get("environment_source", "старой записи")}')),
        ("Свободных исполнителей", idle, "Уже имеют ID"),
        ("Неиспользованных ID", data["free"],
         f'Выдано {data["used"]} из {data["limit"]} · резерв {data["reserved"]}')]
    stats = "".join(f'<div class="stat">{k}<b>{esc(v)}</b><small>{esc(note)}</small></div>'
                    for k, v, note in figures)
    check = "Сверено сейчас" if fresh and data.get("audit_at") else "Последняя сверка"
    if closed and not fresh:
        check = "После закрытия не сверено · Последняя сверка"
    return (f'<div class="overview">{alerts}{step}</div><div class="stats">{stats}</div>'
            f'<div class="row meta">{check} · {esc(utc(data.get("audit_at")))}'
            f' · Страница не отслеживает изменения файлов.</div>')


def team(data):
    roster = "".join(f'<article class="row person"><code>{esc(w["name"])}</code>'
                     f'<small>{esc(w["role"])}</small><span class="right">{badge(w["state"])}</span></article>'
                     for w in data["workers"]) or '<div class="empty">Пока нет исполнителей</div>'
    waiting = "".join(map(request, data["requests"])) or '<div class="empty">Открытых запросов нет</div>'
    note = "Сообщений пока нет" if not data["mail"] else "По всем получателям, включая запросы"
    return f"""<aside>
<section>{heading("Исполнители", len(data["workers"]))}{roster}</section>
<section>{heading("Непрочитанные сообщения", data["unread"])}<div class="empty meta">{note}</div>
{heading("Неисполненные запросы", data["pending"])}{waiting}</section></aside>"""


def csp_hash(value):
    return "'sha256-" + b64encode(sha256(value.encode()).digest()).decode() + "'"


def render(data: dict) -> str:
    closed = data["status"] == "closed"
    live = data["live"] and data["status"] == "open"
    order = ("blocked", "working", "submitted", "ready", "queued", "accepted", "cancelled")
    queue = sorted(data["tasks"], key=lambda t: -1 if t["outdated"] else order.index(t["state"]))
    jobs = "".join(task(t, closed) for t in queue) or '<div class="empty">Задач пока нет</div>'
    controls = "" if live else "hidden"
    policy = (f"default-src 'none'; script-src {csp_hash(SCRIPT)}; style-src {csp_hash(CSS)}; "
              "base-uri 'none'; form-action 'none'")
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SkynetVS Swarm · {esc(data["goal"])}</title><style>{CSS}</style></head>
<body><main><header><span class="logo">SV</span><strong>SkynetVS Swarm</strong><small>1.0-rc1</small>
{badge(data["status"])}<time class="right">Снимок · {esc(utc(data["captured"]))}</time>
<label {controls}><input type="checkbox" id="live" {"checked" if live else "disabled"}>Обновлять каждые 10 с</label>
<a class="meta" href="#journal">К журналу ↓</a></header>
<p id="warning" class="bad" hidden>Браузер не сохраняет выбор. Обновляйте страницу вручную.</p>
<div class="stage accent">Этап · {compact(data["stage"], "stage", 84)}</div>
<div class="title" role="heading" aria-level="1">{compact(data["goal"], "goal", 88)}</div>
{overview(data, closed)}
<div class="layout"><section>{heading("Задачи", len(queue))}{jobs}</section>{team(data)}</div>
{journal(data)}
<footer>Только чтение · Состояние по записям команды · Лимиты указаны без координатора.</footer>
</main><script>{SCRIPT}</script></body></html>"""
