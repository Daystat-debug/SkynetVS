"""Only observed intervals. No estimates of API work, cost or remaining time."""
from collections import Counter
from datetime import datetime


def limits(run, stats):
    s = run.s
    source = s.get("environment_source", "unknown")
    occupied = stats["active"] + stats["reserved"]
    return dict(limit=s["limit"], parallel=s["parallel"], environment=s["environment"],
                source=source, external=s["external"], local_free=s["parallel"] - occupied,
                environment_free=(s["environment"] - s["external"] - occupied
                                  if source == "explicit" else None))


def action(run, stats, t, allowed):
    bounds = limits(run, stats)
    role = t["role"]
    waiting = [n for n, w in run.workers.items() if w["state"] == "reserved"]
    if waiting:
        return "сверить резерв " + ", ".join(waiting) + " и привязать запущенные ID"
    if role == "lead":
        return "дождаться освобождения координатора"
    idle = [n for n, w in run.workers.items() if w["state"] == "idle"]
    reuse = [n for n in idle if n in allowed]
    if reuse:
        move = "wake " + reuse[0]
    elif changes := run.reassignable(t):
        move = f"role {changes[0]} {role}, затем wake {changes[0]}"
    elif stats["free"]:
        move = "зарезервировать исполнителя роли " + role
    else:
        return f"нет новых ID, завершить назначение и проверить смену роли на {role}"
    if bounds["environment_free"] is None:
        return "ёмкость неизвестна, сверить --environment и --external перед действием " + move
    if not bounds["environment_free"]:
        return f"среда занята, сверить внешние ходы и освободить место для роли {role}"
    if not bounds["local_free"]:
        if bounds["parallel"] == bounds["limit"]:
            return f"достигнут предел цели, дождаться освобождения для роли {role}"
        return f"локальный предел, можно parallel {bounds['parallel'] + 1}, затем " + move
    return move


def agenda(run, stats):
    notes, queue = [], []
    if run.s["status"] != "open":
        return dict(next=["Проверить точку продолжения" if run.s["status"] == "paused"
                          else "Архив. Для новой сверки выполните verify"], queue=[])
    for key, reason in run.outdated().items():
        notes.append(f"{key} · остановить зависимую работу, {reason}")
    for q in run.waiting():
        flag = "передать координатору" if q.get("escalate") else "проверить"
        notes.append(f"#{q['seq']} → {q['recipient']} · {flag} ({q['stage']})")
    busy = {t["owner"] for t in run.tasks.values() if t["state"] == "working"}
    for t in run.tasks.values():
        key = t["id"]
        if t["state"] in {"accepted", "cancelled"}:
            continue
        reason = run.independence(t)
        if reason:
            notes.append(f"{key} · {reason}")
        if t["state"] == "submitted" and not t["outdated"]:
            notes.append(f"{key} v{t['rev']} · проверить сдачу")
        if t["state"] == "blocked":
            notes.append(f"{key} · {t['note']}")
        if t["state"] not in {"queued", "ready"}:
            continue
        deps = [k for k in t["needs"] if run.tasks[k]["state"] != "accepted"
                or run.tasks[k]["outdated"]]
        conflict = run.conflicts(t)
        excluded = run.excluded(t)
        allowed = run.assignments(t) - busy
        available = [n for n, w in run.workers.items() if w["state"] in {"active", "idle"}
                     and n in allowed
                     and (w["state"] == "active" or stats["capacity"])]
        if "lead" in allowed:
            available.append("lead")
        queue.append(dict(task=key, needs=deps, conflicts=conflict, available=available,
                          excluded=sorted(excluded), independence=reason))
        if deps or conflict:
            why = []
            if deps:
                why.append("ждёт " + ", ".join(deps))
            if conflict:
                why.append("пересечение записи с " + ", ".join(conflict))
            notes.append(f"{key} · " + ", ".join(why))
        elif not reason:
            current = [n for n in available if n == "lead" or run.workers[n]["state"] == "active"]
            if current:
                notes.append(f"{key} · готовы к назначению " + ", ".join(current))
            else:
                notes.append(f"{key} · " + action(run, stats, t, allowed))
    return dict(next=notes or ["Сверить активные ходы и условия закрытия"], queue=queue)


def metrics(events, mail):
    """Sweep a single board, without counting imported turns a second time."""
    counters = Counter()
    active, ready, jobs = {}, {}, {}
    samples, waits, stages, work = [], [], [], []
    peak = 0
    start = end = stage = previous = None
    clock_ok = True
    overlap = union = 0.
    for e in events:
        k, key = e["kind"], e["target"]
        at = datetime.fromisoformat(e["at"])
        if previous is not None:
            delta = (at - previous).total_seconds()
            clock_ok &= delta >= 0
            if active:
                union += delta
                overlap += delta if len(active) > 1 else 0
        previous = at
        counters[k] += 1
        if k == "init":
            start = at
        if k in {"init", "stage", "close"}:
            if stage:
                stages.append(dict(name=stage[0], seconds=(at-stage[1]).total_seconds()))
            if k == "close":
                end = at
                stage = None
            else:
                stage = (e["body"] if k == "stage" else "Старт", at)
        if k in {"bind", "wake"}:
            active[key] = at
            peak = max(peak, len(active))
        if k in {"idle", "retire"} and key in active:
            samples.append((at-active.pop(key)).total_seconds())
        if k == "ready":
            ready[key] = at
        if k == "claim":
            if key in ready:
                waits.append([key, e["rev"], (at-ready.pop(key)).total_seconds()])
            jobs[key] = at
        if k in {"invalidate", "requeue", "reject", "cancel", "defer"}:
            ready.pop(key, None)
        if k in {"submit", "requeue"} and key in jobs:
            work.append([key, e["rev"], (at-jobs.pop(key)).total_seconds()])
    if stage:
        stages.append(dict(name=stage[0], seconds=None))
    return dict(events=len(events), kinds=dict(counters), lead_records=sum(e["actor"] == "lead" for e in events),
                clock_ok=clock_ok, peak=peak, wakes=counters["wake"], findings=counters["finding"],
                returns=sum(counters[k] for k in ("reject", "requeue", "invalidate")),
                overdue=sum(bool(x.get("overdue")) for x in mail), tokens=None,
                wall_seconds=(end-start).total_seconds() if clock_ok and start and end else None,
                stages=stages if clock_ok else None, ready_to_claim=waits if clock_ok else None,
                claim_to_submit_or_return=work if clock_ok else None,
                turn_seconds=sum(samples) if clock_ok and not active else None,
                occupied_seconds=union if clock_ok and not active else None,
                parallel_seconds=overlap if clock_ok and not active else None,
                open_turns=len(active), open_jobs=len(jobs), ready=len(ready))
