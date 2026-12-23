"""Personal voice scenarios / macros (2–10 steps) persisted in runtime-foundation-*.

100% offline, Python stdlib only, active strictly when `policy == "ergonomic"`.
- Stored outside `foundation-*` in `profile.runtime_dir(profile_path) / "scenarios_v2.json"` (R42).
- Atomic writes (`.tmp` + `flush` + `os.fsync` + `os.replace`) with reparse-point checks.
- Every step is validated via `canonicalize_ergonomic_command`; dangerous/forbidden skills
  (`DENY`, `RECORDING_MENTION`, `EMPTY_RECYCLE_BIN`, `EXIT_SKYNETVS`, `RESTART_SKYNETVS`)
  are blocked at save time.
- Runtime execution feeds steps into standard `start_command_queue(...)`, so any Level-2
  step (`CLOSE_APP`, `CLOSE_ACTIVE_WINDOW`, `LOCK_SCREEN`) ALWAYS pauses on a Host `ASK` card.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import secrets
import time
from typing import Iterable

from .. import language as skynet_language
from .. import profile as skynet_profile
from .. import search as skynet_search
from .morphology import (
    _SHIELD_NEGATION_RE,
    _clean_clause,
    _strip_clause_wrappers,
    canonicalize_ergonomic_command,
    needs_current_volume,
)

SCENARIOS_SCHEMA = "sv-scenarios-v2"
SCENARIOS_FILENAME = "scenarios_v2.json"
MAX_SCENARIOS = 64
MIN_SCENARIO_STEPS = 2
MAX_SCENARIO_STEPS = 10
SCENARIO_CONTEXTS = ("any", "home", "work")
SCENARIO_TRACE_TAG = "[NLU v2 · СЦЕНАРИЙ]"

FORBIDDEN_SCENARIO_SKILLS = frozenset({
    "DENY",
    "RECORDING_MENTION",
    "EMPTY_RECYCLE_BIN",
    "EXIT_SKYNETVS",
    "RESTART_SKYNETVS",
})

_TRIGGER_RU_RE = re.compile(r"^[а-я]+(?: [а-я]+){1,7}$")
_TRIGGER_STOPWORDS_RE = re.compile(
    r"\b(?:да|нет|не|ни|никогда|нельзя|отмена|отменить|отбой|стоп|хватит|"
    r"подтверждаю|подтвердить|принять|спасибо|скайнет|скай|замолчи|"
    r"потом|затем|далее|дальше|если|вместо|или|либо|кроме|чтобы|"
    r"сказал\w*|говорил\w*|просил\w*|написал\w*|цитат\w*|пример\w*|передумал\w*)\b",
    re.I,
)
_SCENARIO_HEAD_RE = re.compile(
    r"^(?:(?:включи|включить|запусти|запустить|активируй|активировать|выполни|выполнить)\s+)?"
    r"(?:(?:сценарий|макрос)\s+)?(?P<trig>.+)$",
    re.I,
)
_SCENARIO_EXPLICIT_HEAD_RE = re.compile(
    r"^(?:включи|включить|запусти|запустить|активируй|активировать|выполни|выполнить)\s+"
    r"(?:(?:сценарий|макрос)\s+)?(?P<trig>.+)$",
    re.I,
)
_SCENARIO_PREFIX_ONLY_RE = re.compile(r"^(?:сценарий|макрос)\s+(?P<trig>.+)$", re.I)
_STEP_SPLIT_RE = re.compile(
    r"(?:\r?\n+|\s*;\s*|\s+(?:(?:а|и)\s+)?(?:затем|потом)\s+)",
    re.I,
)
_HEX16_RE = re.compile(r"^[0-9a-f]{16}$")


@dataclass(frozen=True)
class PersonalScenarioV2:
    id: str
    trigger: str
    title: str
    context: str  # "any" | "home" | "work"
    steps: tuple[str, ...]
    enabled: bool = True
    created_at: int = 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "trigger": self.trigger,
            "title": self.title,
            "context": self.context,
            "steps": list(self.steps),
            "enabled": bool(self.enabled),
            "created_at": int(self.created_at),
        }


def _check_safe_runtime_path(profile_path: Path, target_path: Path) -> None:
    prof = Path(profile_path).resolve(strict=False)
    tgt = Path(target_path)
    if not tgt.is_absolute() or ".." in tgt.parts:
        raise ValueError("invalid_scenario_path")
    # Strict R42: never write inside foundation-* profile folder.
    try:
        if tgt.resolve(strict=False).is_relative_to(prof):
            raise ValueError("r42_forbidden_inside_profile")
    except ValueError as exc:
        if str(exc) == "r42_forbidden_inside_profile":
            raise
    for p in (*reversed(tgt.parents), tgt):
        if os.path.lexists(p):
            st = p.lstat()
            if p.is_symlink() or (getattr(st, "st_file_attributes", 0) & 1024):
                raise ValueError("reparse_point_forbidden")


def scenarios_path(profile_path: Path) -> Path:
    """Return `runtime-foundation-<name>/scenarios_v2.json` outside `foundation-*`."""
    return skynet_profile.runtime_dir(Path(profile_path)) / SCENARIOS_FILENAME


def normalize_scenario_trigger(raw_trigger: str) -> str:
    if type(raw_trigger) is not str or not raw_trigger.isprintable():
        return ""
    s = raw_trigger.lower().replace("ё", "е")
    s = re.sub(r"[,!?;:.…«»\"'„“—–-]+", " ", s)
    return " ".join(s.split()).strip()


def validate_scenario_trigger(raw_trigger: str, *, now: float | None = None) -> tuple[bool, str, str]:
    """Validate and normalize a scenario trigger phrase.

    Returns `(ok, normalized_trigger, error_message)`.
    """
    norm = normalize_scenario_trigger(raw_trigger)
    if not norm:
        return (False, "", "Введите фразу-триггер из 2–8 русских слов.")
    if re.search(r"\d", norm):
        return (False, "", "Фраза-триггер не должна содержать цифры.")
    if not (4 <= len(norm) <= 96) or not _TRIGGER_RU_RE.fullmatch(norm):
        return (False, "", "Фраза-триггер должна содержать 2–8 русских слов без цифр и символов.")
    if _TRIGGER_STOPWORDS_RE.search(norm) or _SHIELD_NEGATION_RE.search(norm):
        return (False, "", "Фраза-триггер не может содержать отрицания, условия или служебные стоп-слова.")
    if skynet_search.protected(norm):
        return (False, "", "Эта фраза зарезервирована защитой поиска.")
    if skynet_language.parse(norm, now).skill != "DENY":
        return (False, "", "Фраза совпадает со встроенной командой. Выберите другое название.")
    # Reject conflicts with deterministic built-in NLU v2 single commands (rules/atlas/shell).
    built_in = canonicalize_ergonomic_command(norm, now=now, current_volume=50, use_model=False)
    if built_in.ok:
        return (False, "", f"Фраза конфликтует со встроенной командой ({built_in.skill}). Выберите другую.")
    return (True, norm, "")


def split_raw_scenario_steps(raw_steps: str | Iterable[str]) -> list[str]:
    if isinstance(raw_steps, str):
        parts = _STEP_SPLIT_RE.split(raw_steps.strip())
    else:
        parts = [str(s) for s in raw_steps]
    return [" ".join(p.strip().rstrip(",;").split()).strip() for p in parts if str(p).strip()]


def validate_scenario_steps(
    raw_steps: str | Iterable[str],
    *,
    now: float | None = None,
) -> tuple[bool, tuple[str, ...], str]:
    """Validate 2..10 scenario steps through NLU v2 (`canonicalize_ergonomic_command`).

    Returns `(ok, canonical_steps_tuple, error_message)`.
    """
    steps_raw = split_raw_scenario_steps(raw_steps)
    if not (MIN_SCENARIO_STEPS <= len(steps_raw) <= MAX_SCENARIO_STEPS):
        return (
            False,
            (),
            f"Сценарий должен содержать от {MIN_SCENARIO_STEPS} до {MAX_SCENARIO_STEPS} шагов "
            f"(сейчас: {len(steps_raw)}).",
        )
    validated: list[str] = []
    for idx, step in enumerate(steps_raw, 1):
        if len(step) > 200 or not step.isprintable():
            return (False, (), f"Шаг #{idx} содержит недопустимые символы или слишком длинный.")
        cmd = canonicalize_ergonomic_command(step, now=now, current_volume=50)
        if not cmd.ok or cmd.skill in FORBIDDEN_SCENARIO_SKILLS:
            if cmd.skill in FORBIDDEN_SCENARIO_SKILLS and cmd.skill != "DENY":
                return (
                    False,
                    (),
                    f"Шаг #{idx} «{step}» запрещён в личных сценариях ({cmd.skill}).",
                )
            return (False, (), f"Шаг #{idx} «{step}» не распознан как валидная команда NLU v2.")
        # Preserve raw phrasing for relative-volume steps so runtime recalculates from live volume.
        validated.append(step if needs_current_volume(step) else cmd.canonical_text)
    return (True, tuple(validated), "")


def make_personal_scenario_v2(
    trigger: str,
    raw_steps: str | Iterable[str],
    *,
    title: str = "",
    context: str = "any",
    enabled: bool = True,
    created_at: int | None = None,
    scenario_id: str | None = None,
    now: float | None = None,
) -> PersonalScenarioV2:
    """Create and strictly validate a `PersonalScenarioV2` instance."""
    if context not in SCENARIO_CONTEXTS:
        raise ValueError("Недопустимый контекст сценария (ожидается any/home/work).")
    ok_t, norm_trig, err_t = validate_scenario_trigger(trigger, now=now)
    if not ok_t:
        raise ValueError(err_t)
    ok_s, steps, err_s = validate_scenario_steps(raw_steps, now=now)
    if not ok_s:
        raise ValueError(err_s)
    clean_title = " ".join(str(title or "").split()).strip()
    if not clean_title:
        clean_title = norm_trig[0].upper() + norm_trig[1:]
    if not (2 <= len(clean_title) <= 80) or not clean_title.isprintable():
        raise ValueError("Недопустимое название сценария.")
    sid = str(scenario_id or secrets.token_hex(8)).lower()
    if not _HEX16_RE.fullmatch(sid):
        raise ValueError("Недопустимый идентификатор сценария.")
    ts = int(time.time() if created_at is None else created_at)
    return PersonalScenarioV2(
        id=sid,
        trigger=norm_trig,
        title=clean_title,
        context=context,
        steps=steps,
        enabled=bool(enabled),
        created_at=ts,
    )


def _deserialize_scenario(row: object) -> PersonalScenarioV2 | None:
    if not isinstance(row, dict):
        return None
    try:
        sid = str(row.get("id") or "").lower()
        if not _HEX16_RE.fullmatch(sid):
            return None
        ctx = str(row.get("context") or "any")
        if ctx not in SCENARIO_CONTEXTS:
            return None
        trig = normalize_scenario_trigger(str(row.get("trigger") or ""))
        if not trig or not _TRIGGER_RU_RE.fullmatch(trig):
            return None
        if _TRIGGER_STOPWORDS_RE.search(trig) or _SHIELD_NEGATION_RE.search(trig):
            return None
        raw_steps = row.get("steps")
        if not isinstance(raw_steps, list) or not (MIN_SCENARIO_STEPS <= len(raw_steps) <= MAX_SCENARIO_STEPS):
            return None
        steps = tuple(" ".join(str(s).split()).strip() for s in raw_steps)
        if any(not s or len(s) > 256 or not s.isprintable() for s in steps):
            return None
        title = " ".join(str(row.get("title") or "").split()).strip() or (trig[0].upper() + trig[1:])
        if len(title) > 80 or not title.isprintable():
            return None
        enabled = bool(row.get("enabled", True))
        created_at = int(row.get("created_at", 0))
        return PersonalScenarioV2(
            id=sid,
            trigger=trig,
            title=title,
            context=ctx,
            steps=steps,
            enabled=enabled,
            created_at=created_at,
        )
    except Exception:
        return None


def load_scenarios_v2(profile_path: Path) -> list[PersonalScenarioV2]:
    """Load personal scenarios from `runtime-foundation-<name>/scenarios_v2.json` safely."""
    path = scenarios_path(profile_path)
    try:
        _check_safe_runtime_path(profile_path, path)
    except ValueError:
        return []
    if not os.path.lexists(path):
        return []
    try:
        st = path.lstat()
        if (getattr(st, "st_file_attributes", 0) & 1024) or not path.is_file() or st.st_size > 512 * 1024:
            return []
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(doc, dict) or doc.get("schema") != SCENARIOS_SCHEMA:
        return []
    items = doc.get("scenarios")
    if not isinstance(items, list):
        return []
    out: list[PersonalScenarioV2] = []
    seen_ids: set[str] = set()
    for row in items[:MAX_SCENARIOS]:
        sc = _deserialize_scenario(row)
        if sc is not None and sc.id not in seen_ids:
            seen_ids.add(sc.id)
            out.append(sc)
    return out


def save_scenarios_v2(profile_path: Path, scenarios: Iterable[PersonalScenarioV2]) -> Path:
    """Atomically write personal scenarios to `runtime-foundation-<name>/scenarios_v2.json`."""
    items = list(scenarios)
    if len(items) > MAX_SCENARIOS:
        raise ValueError(f"Превышен лимит личных сценариев (максимум {MAX_SCENARIOS}).")
    path = scenarios_path(profile_path)
    _check_safe_runtime_path(profile_path, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_safe_runtime_path(profile_path, path)
    payload = {
        "schema": SCENARIOS_SCHEMA,
        "scenarios": [sc.to_dict() for sc in items],
    }
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    tmp = path.parent / f".scenarios_v2.{os.getpid()}.{time.monotonic_ns()}.tmp"
    try:
        with tmp.open("wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return path


def add_scenario_v2(
    profile_path: Path,
    trigger: str,
    raw_steps: str | Iterable[str],
    *,
    title: str = "",
    context: str = "any",
    now: float | None = None,
) -> PersonalScenarioV2:
    """Validate and atomically append a new personal scenario to the profile's runtime store."""
    existing = load_scenarios_v2(profile_path)
    if len(existing) >= MAX_SCENARIOS:
        raise ValueError(f"Достигнут лимит личных сценариев ({MAX_SCENARIOS}).")
    sc = make_personal_scenario_v2(
        trigger,
        raw_steps,
        title=title,
        context=context,
        enabled=True,
        created_at=int(now) if now is not None else None,
        now=now,
    )
    for other in existing:
        if other.trigger == sc.trigger and (
            other.context == sc.context or other.context == "any" or sc.context == "any"
        ):
            raise ValueError(f"Сценарий с триггером «{sc.trigger}» уже существует в этом контексте.")
    existing.append(sc)
    save_scenarios_v2(profile_path, existing)
    return sc


def toggle_scenario_v2(profile_path: Path, scenario_id: str) -> PersonalScenarioV2 | None:
    existing = load_scenarios_v2(profile_path)
    updated: list[PersonalScenarioV2] = []
    changed: PersonalScenarioV2 | None = None
    for sc in existing:
        if sc.id == scenario_id:
            changed = PersonalScenarioV2(
                id=sc.id,
                trigger=sc.trigger,
                title=sc.title,
                context=sc.context,
                steps=sc.steps,
                enabled=not sc.enabled,
                created_at=sc.created_at,
            )
            updated.append(changed)
        else:
            updated.append(sc)
    if changed is not None:
        save_scenarios_v2(profile_path, updated)
    return changed


def delete_scenario_v2(profile_path: Path, scenario_id: str) -> bool:
    existing = load_scenarios_v2(profile_path)
    kept = [sc for sc in existing if sc.id != scenario_id]
    if len(kept) == len(existing):
        return False
    save_scenarios_v2(profile_path, kept)
    return True


def match_personal_scenario_v2(
    text: str,
    scenarios: Iterable[PersonalScenarioV2],
    *,
    active_context: str = "home",
) -> PersonalScenarioV2 | None:
    """Match an utterance against enabled personal scenarios for `active_context`."""
    from ..voice import address

    if type(text) is not str or not text.isprintable():
        return None
    raw = " ".join(text.split()).strip()
    if not raw or len(raw) > 256:
        return None

    active = [sc for sc in scenarios if sc.enabled and sc.context in ("any", active_context)]
    if not active:
        return None

    body_opt = address(raw, ergonomic=True)
    if body_opt == "":
        return None
    body = body_opt.strip() if body_opt is not None else raw
    if not body:
        return None

    clause = _clean_clause(body)
    if not clause:
        return None
    stripped, _ = _strip_clause_wrappers(clause)
    if not stripped:
        return None

    # Never fire personal scenarios on negated/conditional/quoted utterances!
    if _SHIELD_NEGATION_RE.search(stripped):
        return None
    if re.search(r"\b(?:сказал\w*|говорил\w*|цитат\w*|пример\w*|если|вместо|кроме|или|либо|никогда)\b", clause):
        return None
    if skynet_search.protected(clause) or skynet_search.protected(stripped):
        return None

    candidates: list[str] = []
    for base in (stripped, clause):
        norm_b = normalize_scenario_trigger(base)
        if norm_b and norm_b not in candidates:
            candidates.append(norm_b)
        m_exp = _SCENARIO_EXPLICIT_HEAD_RE.fullmatch(base)
        if m_exp:
            t = normalize_scenario_trigger(m_exp.group("trig"))
            if t and t not in candidates:
                candidates.append(t)
        m_pref = _SCENARIO_PREFIX_ONLY_RE.fullmatch(base)
        if m_pref:
            t = normalize_scenario_trigger(m_pref.group("trig"))
            if t and t not in candidates:
                candidates.append(t)

    # Prefer exact context match over "any"
    by_exact_ctx = {sc.trigger: sc for sc in active if sc.context == active_context}
    by_any_ctx = {sc.trigger: sc for sc in active if sc.context == "any"}
    for cand in candidates:
        if cand in by_exact_ctx:
            return by_exact_ctx[cand]
        if cand in by_any_ctx:
            return by_any_ctx[cand]
    return None


def format_scenario_trace_v2(raw_input: str, scenario: PersonalScenarioV2) -> str:
    steps_s = "; ".join(scenario.steps)
    return f"«{raw_input}» -> сценарий «{scenario.title}» ({len(scenario.steps)} шагов): {steps_s}"
