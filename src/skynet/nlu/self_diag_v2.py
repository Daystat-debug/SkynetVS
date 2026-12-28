"""Read-only self-diagnosis over the 4 daily Flight Recorder operational logs (R42 clean).

Strictly reads ONLY `runtime-<profile>/logs/{voice_nlu_trace,perf_trace,actions_windows,system_health}_YYYY-MM-DD.log`
and live telemetry snapshot; NEVER reads `foundation-*` profile DBs, reminders, or owner settings.
Includes strict DLP sanitizer (`<= 2400` chars) and deterministic offline Russian report when `llm_mode == "off"`.
"""
from __future__ import annotations

from datetime import date
import os
from pathlib import Path
import re

from .. import profile as skynet_profile

MAX_DIAG_CONTEXT_CHARS = 2400

_SELF_DIAG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bпочему\b.{0,40}\b(?:команд[аыуе]|прошл\w+|последн\w+|не\s+сработал\w*|не\s+выполн\w*|не\s+понял\w*|отклон\w*|отказал\w*|сломал\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bпочему\b.{0,28}\b(?:долго\s+(?:думал\w*|отвечал\w*|ждал\w*|работал\w*)|тормоз\w*|завис\w*|медленн\w*|задержк\w*)",
        re.IGNORECASE,
    ),
    re.compile(r"\bчто\s+пошло\s+не\s+так\b", re.IGNORECASE),
    re.compile(r"\b(?:какие|есть\s+ли|были\s+ли)\s+(?:ошибк\w*|сбо[ийея]\w*|проблем\w*)", re.IGNORECASE),
    re.compile(r"\b(?:проверь|посмотри|покажи|проанализируй|разбери)\s+(?:свои\s+)?(?:логи|журналы|сбои|ошибки)\b", re.IGNORECASE),
    re.compile(r"\bсамодиагностик\w*\b", re.IGNORECASE),
    re.compile(r"\b(?:статус|состояние|диагностик\w*)\s+(?:систем\w*|ядра|движк\w*|скайнет\w*)\b", re.IGNORECASE),
    re.compile(r"\bпочему\s+не\s+сработал\w*\b", re.IGNORECASE),
)

_SECRET_KV_RE = re.compile(
    r"(?i)\b(token|api[_-]?key|apikey|secret|password|passwd|pwd|auth(?:orization)?|bearer|session[_-]?id|cookie)\s*([:=]\s*)([^\s,;\"'<>]{4,})"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b")
_API_PREFIX_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pou]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|AIza[0-9A-Za-z_-]{20,}|xox[baprs]-[A-Za-z0-9-]{12,})\b")
_URL_QUERY_RE = re.compile(r"(https?://[^\s?\"'<>]+)\?[^\s\"'<>#]+")
_WIN_USER_PATH_RE = re.compile(r"(?i)[A-Z]:\\Users\\[^\\\s\"'<>]+(?:\\[^\s\"'<>]*)?")
_FOUNDATION_PROFILE_RE = re.compile(r"(?i)\bfoundation-[a-z0-9_-]+\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

_LOG_SPECS: tuple[tuple[str, str, int], ...] = (
    ("voice_nlu_trace", "voice_nlu_trace_{day}.log", 18),
    ("perf_trace", "perf_trace_{day}.log", 12),
    ("actions_windows", "actions_windows_{day}.log", 12),
    ("system_health", "system_health_{day}.log", 15),
)

_HEALTH_FAULT_RE = re.compile(
    r"(?i)(?:ошибк|сбой|error|fail|denied|refused|timeout|crash|exception|fallback|не\s+удалось|превышен|упал)"
)
_REJECTED_LINE_RE = re.compile(
    r"(?i)(?:REFUSED|DENIED|IGNORED|FAILED|Не\s+распознано|отказ|ошибк|сбой|цепочка\s+не\s+разбилась|не\s+удалось)"
)
_TOTAL_MS_RE = re.compile(r"(?i)(?:итого|total|ttfa)\s*[=:]\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:мс|ms)")


def is_self_diagnosis_query_v2(text: str) -> bool:
    """Return True if user asks about SkynetVS faults, latency, logs, or system health."""
    clean = " ".join(str(text or "").lower().replace("ё", "е").split()).strip(" ?!.,;:-—–\"'«»")
    if len(clean) < 6:
        return False
    return any(pat.search(clean) is not None for pat in _SELF_DIAG_PATTERNS)


def sanitize_diag_context_v2(text: str, *, max_chars: int = MAX_DIAG_CONTEXT_CHARS) -> str:
    """Strictly strip tokens, secrets, URL query params, user paths, and profile IDs before LLM input."""
    s = str(text or "")
    if not s:
        return ""
    s = _BEARER_RE.sub("Bearer <REDACTED>", s)
    s = _JWT_RE.sub("<REDACTED_JWT>", s)
    s = _API_PREFIX_RE.sub("<REDACTED_KEY>", s)
    s = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<REDACTED>", s)
    s = _URL_QUERY_RE.sub(r"\1?<REDACTED>", s)
    s = _WIN_USER_PATH_RE.sub("<USER_PATH>", s)
    s = _FOUNDATION_PROFILE_RE.sub("<PROFILE>", s)
    s = _IPV4_RE.sub(lambda m: m.group(0) if m.group(0) == "127.0.0.1" else "<IP>", s)
    lim = max(128, int(max_chars))
    if len(s) > lim:
        s = s[: lim - 15].rstrip() + "\n…[усечено]"
    return s


def _has_reparse_flag(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junc = getattr(path, "is_junction", None)
        if callable(is_junc) and is_junc():
            return True
        lst = os.lstat(path)
        return bool(getattr(lst, "st_file_attributes", 0) & 0x400)
    except OSError:
        return True


def _is_safe_log_file(logs_dir: Path, file_path: Path) -> bool:
    try:
        if not os.path.lexists(file_path) or _has_reparse_flag(file_path) or not file_path.is_file():
            return False
        res_dir = logs_dir.resolve()
        res_file = file_path.resolve()
        return res_file.parent == res_dir
    except OSError:
        return False


def _read_tail_lines(path: Path, max_lines: int, max_read_bytes: int = 96 * 1024) -> list[str]:
    try:
        sz = path.stat().st_size
        with path.open("rb") as fh:
            if sz > max_read_bytes:
                fh.seek(sz - max_read_bytes)
                raw = fh.read()
                nl = raw.find(b"\n")
                if nl >= 0:
                    raw = raw[nl + 1 :]
            else:
                raw = fh.read()
        lines = [ln.strip() for ln in raw.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        return lines[-max_lines:]
    except OSError:
        return []


def _extract_ms_metric(line: str) -> float:
    best = 0.0
    for m in _TOTAL_MS_RE.finditer(line):
        try:
            val = float(m.group(1).replace(",", "."))
            if val > best:
                best = val
        except ValueError:
            pass
    return best


def _format_hw_summary(live_hw_snapshot: dict | None) -> str:
    if not isinstance(live_hw_snapshot, dict) or not live_hw_snapshot:
        return "Телеметрия железа не передана."
    tier = live_hw_snapshot.get("hardware_tier")
    cpu_name = str(live_hw_snapshot.get("pc_cpu_name") or "").strip()
    cpu_pct = live_hw_snapshot.get("pc_cpu_percent")
    ram_used = live_hw_snapshot.get("pc_ram_used_gb")
    ram_tot = live_hw_snapshot.get("pc_ram_total_gb")
    gpu_name = str(live_hw_snapshot.get("gpu_name") or "").strip()
    gpu_vram_u = live_hw_snapshot.get("gpu_vram_used_mb")
    gpu_vram_t = live_hw_snapshot.get("gpu_vram_total_mb")
    ai_vram = live_hw_snapshot.get("vram_total_mb")
    gpu_mode = str(live_hw_snapshot.get("gpu_mode") or "").strip()
    stack_lbl = str(live_hw_snapshot.get("stack_label") or "").strip()
    llm_lbl = str(live_hw_snapshot.get("llm_status") or "").strip()

    parts: list[str] = []
    if tier is not None:
        parts.append(f"Tier {tier}")
    if cpu_name:
        parts.append(f"CPU {cpu_name}" + (f" ({float(cpu_pct):.0f}%)" if isinstance(cpu_pct, (int, float)) else ""))
    elif isinstance(cpu_pct, (int, float)):
        parts.append(f"CPU {float(cpu_pct):.0f}%")
    if isinstance(ram_used, (int, float)) and isinstance(ram_tot, (int, float)) and float(ram_tot) > 0:
        parts.append(f"ОЗУ {float(ram_used):.1f}/{float(ram_tot):.0f} ГБ")
    if gpu_name:
        g_part = f"GPU {gpu_name}"
        if isinstance(gpu_vram_u, (int, float)) and isinstance(gpu_vram_t, (int, float)) and float(gpu_vram_t) > 0:
            g_part += f" (VRAM {float(gpu_vram_u)/1024.0:.1f}/{float(gpu_vram_t)/1024.0:.1f} ГБ)"
        parts.append(g_part)
    if isinstance(ai_vram, (int, float)):
        parts.append(f"VRAM ИИ {float(ai_vram):.0f} МБ ({gpu_mode or 'parked'})")
    if stack_lbl:
        parts.append(f"Стек {stack_lbl}")
    if llm_lbl:
        parts.append(f"LLM {llm_lbl}")
    return " · ".join(parts) if parts else "Телеметрия железа не передана."


def collect_flight_recorder_context_v2(
    profile_path: Path | None,
    *,
    live_hw_snapshot: dict | None = None,
    day: str | None = None,
    max_chars: int = MAX_DIAG_CONTEXT_CHARS,
) -> dict:
    """Collect read-only tails of all 4 daily Flight Recorder logs outside `foundation-*`."""
    today_str = str(day or date.today().isoformat()).strip()
    logs: dict[str, list[str]] = {k: [] for k, _, _ in _LOG_SPECS}
    sources: list[str] = []

    if profile_path is not None:
        prof = Path(profile_path)
        rt_dir = skynet_profile.runtime_dir(prof)
        logs_dir = rt_dir / "logs"
        if (
            os.path.lexists(rt_dir)
            and not _has_reparse_flag(rt_dir)
            and os.path.lexists(logs_dir)
            and not _has_reparse_flag(logs_dir)
            and logs_dir.is_dir()
        ):
            for key, pattern, limit in _LOG_SPECS:
                fname = pattern.format(day=today_str)
                fpath = logs_dir / fname
                if _is_safe_log_file(logs_dir, fpath):
                    tail = _read_tail_lines(fpath, limit)
                    logs[key] = tail
                    sources.append(fname)

    # Fallback to in-memory Flight Recorder ring buffer ONLY when disk files are absent
    if not any(logs.values()):
        try:
            from ..voice import get_voice_trace

            tr = get_voice_trace()
            cat_map = (
                ("voice_nlu_trace", "all", 14),
                ("perf_trace", "perf", 10),
                ("actions_windows", "actions", 10),
                ("system_health", "system", 12),
            )
            for key, cat, lim in cat_map:
                lines = tr.tail(lim, category=cat)
                if lines:
                    logs[key] = list(lines)
                    sources.append(f"memory:{cat}")
        except Exception:
            pass

    health_lines = logs["system_health"]
    health_faults = [ln for ln in health_lines if _HEALTH_FAULT_RE.search(ln)]
    last_error_line = health_faults[-1] if health_faults else ""

    rejected_candidates = [
        ln
        for ln in (*logs["voice_nlu_trace"], *logs["actions_windows"])
        if _REJECTED_LINE_RE.search(ln)
    ]
    last_rejected = rejected_candidates[-1] if rejected_candidates else ""

    perf_lines = logs["perf_trace"]
    last_perf = perf_lines[-1] if perf_lines else ""
    slowest_perf = ""
    slowest_ms = 0.0
    for ln in perf_lines:
        ms = _extract_ms_metric(ln)
        if ms > slowest_ms:
            slowest_ms = ms
            slowest_perf = ln

    hw_summary = _format_hw_summary(live_hw_snapshot)

    raw_sections: list[str] = [
        f"Дата журналов: {today_str}",
        f"Оборудование и движки: {hw_summary}",
        f"Сводка system_health: записей={len(health_lines)}, сбоев/предупреждений={len(health_faults)}",
    ]
    if last_error_line:
        raw_sections.append(f"Последний сбой system_health: {last_error_line}")
    if last_rejected:
        raw_sections.append(f"Последняя отклонённая/нераспознанная команда: {last_rejected}")
    if last_perf:
        raw_sections.append(f"Последний тайминг [БЫСТРОДЕЙСТВИЕ]: {last_perf}")
    if slowest_perf and slowest_perf != last_perf:
        raw_sections.append(f"Самый долгий отклик [БЫСТРОДЕЙСТВИЕ]: {slowest_perf}")

    for key, title, tail_keep in (
        ("system_health", "Журнал system_health (хвост)", 6),
        ("actions_windows", "Журнал actions_windows (хвост)", 5),
        ("perf_trace", "Журнал perf_trace (хвост)", 5),
        ("voice_nlu_trace", "Журнал voice_nlu_trace (хвост)", 6),
    ):
        subset = logs[key][-tail_keep:]
        if subset:
            raw_sections.append(f"{title}:\n" + "\n".join(subset))

    sanitized_prompt = sanitize_diag_context_v2("\n".join(raw_sections), max_chars=max_chars)

    return {
        "day": today_str,
        "sources": sources,
        "counts": {k: len(v) for k, v in logs.items()},
        "health_error_count": len(health_faults),
        "last_error_line": sanitize_diag_context_v2(last_error_line, max_chars=260),
        "last_rejected_line": sanitize_diag_context_v2(last_rejected, max_chars=260),
        "last_perf_line": sanitize_diag_context_v2(last_perf, max_chars=260),
        "slowest_perf_line": sanitize_diag_context_v2(slowest_perf, max_chars=260),
        "slowest_perf_ms": round(slowest_ms, 1),
        "hw_summary": sanitize_diag_context_v2(hw_summary, max_chars=360),
        "sanitized_prompt_context": sanitized_prompt,
    }


def format_offline_self_diagnosis_ru(ctx: dict, *, voice_concise: bool = False) -> str:
    """Deterministic Russian self-diagnosis report working even when `llm_mode == 'off'`."""
    err_cnt = int(ctx.get("health_error_count") or 0)
    last_err = str(ctx.get("last_error_line") or "").strip()
    last_rej = str(ctx.get("last_rejected_line") or "").strip()
    last_perf = str(ctx.get("last_perf_line") or "").strip()
    slow_perf = str(ctx.get("slowest_perf_line") or "").strip()
    hw = str(ctx.get("hw_summary") or "").strip()
    sources = list(ctx.get("sources") or ())

    if voice_concise:
        parts: list[str] = []
        if err_cnt > 0:
            parts.append(f"В журнале сбоев за сегодня найдено {err_cnt} событий; последнее связано с: {last_err[:120]}.")
        else:
            parts.append("По журналам Flight Recorder за сегодня системных сбоев не зафиксировано.")
        if last_rej:
            parts.append("Последняя отклонённая или нераспознанная команда отмечена в логе — при желании её фразу можно привязать во вкладке Обучение.")
        elif last_perf:
            parts.append("Тайминги быстродействия в норме.")
        return " ".join(parts)[:320]

    lines: list[str] = [f"Самодиагностика по 4 журналам Flight Recorder ({ctx.get('day', 'сегодня')}):"]
    if err_cnt > 0:
        lines.append(f"• Сбои (system_health): зафиксировано {err_cnt}. Последний: {last_err}")
    else:
        lines.append("• Сбои (system_health): 0 ошибок и сбоев за сегодня.")
    if last_rej:
        lines.append(f"• Последняя отклонённая / нераспознанная команда: {last_rej}")
        lines.append("  Совет: если это ваша регулярная фраза, закрепите её во вкладке «Обучение».")
    else:
        lines.append("• Команды и действия (voice_nlu_trace / actions_windows): отказов в хвосте не обнаружено.")
    if slow_perf and slow_perf != last_perf:
        lines.append(f"• Быстродействие (perf_trace): самый долгий отклик — {slow_perf}")
    elif last_perf:
        lines.append(f"• Быстродействие (perf_trace): последний водопад — {last_perf}")
    else:
        lines.append("• Быстродействие (perf_trace): записей водопада пока нет.")
    if hw:
        lines.append(f"• Оборудование и стек: {hw}")
    if sources:
        lines.append(f"• Прочитанные источники (read-only): {', '.join(sources)}")
    return "\n".join(lines)
