"""Short-term 60-second in-memory dialogue context for ergonomic NLU v2.

100% offline, Python stdlib only, active strictly when `policy == "ergonomic"`.
- Automatically resets after 60.0 s TTL, on profile close, on context switch (`home`/`work`), or `reset()`.
- Resolves app/window anaphora, weather city ellipsis, relative «ещё» volume continuations,
  and explicit parameter corrections («нет, на 10 минут», «лучше на 40 процентов»).
- Standalone negations («нет», «не надо», «отмена») and action negations («не закрывай его»)
  are 100% blocked.
- Never bypasses Host or Level-2 `ASK` cards (e.g. `CLOSE_APP` always triggers Level-2 `ASK`).
"""
from __future__ import annotations

from dataclasses import dataclass, replace as dc_replace
import re
import threading
import time

from .. import search as skynet_search
from .morphology import (
    CanonicalCommand,
    _SHIELD_NEGATION_RE,
    _WEATHER_FORBID_RE,
    _clean_clause,
    _expand_duration_span,
    _parse_int_1_100,
    _strip_clause_wrappers,
    _verify_intent,
    canonicalize_ergonomic_command,
)

DIALOGUE_CONTEXT_TTL_S = 60.0
CONTEXT_TRACE_TAG = "[NLU v2 · КОНТЕКСТ 60с]"

_CLASSIC_CODE_TO_RU: dict[str, str] = {
    "notepad": "блокнот",
    "editor": "блокнот",
    "calc": "калькулятор",
    "chrome": "хром",
    "browser": "хром",
    "discord": "дискорд",
    "explorer": "проводник",
}
_CLASSIC_RU_TO_CODE: dict[str, str] = {
    "блокнот": "notepad",
    "notepad": "notepad",
    "редактор": "notepad",
    "калькулятор": "calc",
    "calc": "calc",
    "calculator": "calc",
    "хром": "chrome",
    "гугл хром": "chrome",
    "google chrome": "chrome",
    "chrome": "chrome",
    "браузер": "chrome",
    "дискорд": "discord",
    "discord": "discord",
    "проводник": "explorer",
    "explorer": "explorer",
}
_DYN_APP_TARGET_RE = re.compile(r"^dyn:[a-z0-9_]{1,64}$")

_CLOSE_ANAPHORA_RE = re.compile(
    r"^(?:"
    r"(?:закрой|закрыть|выруби|вырубить|выключи|выключить|заверши|завершить|прикрой|прикрыть)\s+"
    r"(?:его|ее|это\s+приложение|эту\s+программу|эту\s+игру|эту\s+игрушку)|"
    r"(?:его|ее|это\s+приложение|эту\s+программу|эту\s+игру|эту\s+игрушку)\s+"
    r"(?:закрой|закрыть|выруби|вырубить|выключи|выключить|заверши|завершить|прикрой|прикрыть)"
    r")$",
    re.I,
)
_REOPEN_ANAPHORA_RE = re.compile(
    r"^(?:"
    r"(?:открой|открыть|запусти|запустить|включи|включить|вруби|врубить)\s+"
    r"(?:его|ее|это\s+приложение|эту\s+программу|эту\s+игру|эту\s+игрушку)"
    r"(?:\s+(?:снова|опять|заново|обратно|еще\s+раз))?|"
    r"(?:снова|опять|заново)\s+(?:открой|открыть|запусти|запустить|включи|включить|вруби|врубить)\s+"
    r"(?:его|ее|это\s+приложение|эту\s+программу|эту\s+игру|эту\s+игрушку)|"
    r"(?:верни|восстанови)\s+(?:его|ее)(?:\s+обратно)?"
    r")$",
    re.I,
)

_WEATHER_TAIL_WORDS: frozenset[str] = frozenset({
    "какая",
    "какой",
    "какое",
    "погода",
    "погодой",
    "сейчас",
    "сегодня",
    "там",
    "что",
    "как",
    "с",
})
_WEATHER_CITY_TOKEN_RE = (
    r"(?!(?:какая|какой|какое|погода|погодой|сейчас|сегодня|там|что|как)\b)[а-яa-z-]{2,40}"
)
_WEATHER_CITY_GROUP_RE = (
    rf"(?P<city>{_WEATHER_CITY_TOKEN_RE}(?:\s+{_WEATHER_CITY_TOKEN_RE})?)"
)
_WEATHER_TAIL_OPT_RE = (
    r"(?:"
    r"какая(?:\s+погода)?(?:\s+(?:сейчас|сегодня|там))?|"
    r"что(?:\s+там)?\s+с\s+погодой(?:\s+(?:сейчас|сегодня))?|"
    r"как(?:\s+там)?\s+погода(?:\s+(?:сейчас|сегодня))?|"
    r"(?:сейчас|сегодня|там)(?:\s+какая(?:\s+погода)?)?"
    r")"
)
_WEATHER_EXPLICIT_Q_TAIL_RE = (
    r"(?:"
    r"какая(?:\s+погода)?(?:\s+(?:сейчас|сегодня|там))?|"
    r"что(?:\s+там)?\s+с\s+погодой(?:\s+(?:сейчас|сегодня))?|"
    r"как(?:\s+там)?\s+погода(?:\s+(?:сейчас|сегодня))?"
    r")"
)
_WEATHER_ELLIPSIS_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Explicit leading discourse conjunction («а/и/ну в <city> [tail]»)
    re.compile(
        rf"^(?:а|и|ну)\s+(?:в|во)\s+{_WEATHER_CITY_GROUP_RE}(?:\s+{_WEATHER_TAIL_OPT_RE})?$",
        re.I,
    ),
    # Explicit weather question tail without mandatory leading conjunction («в <city> какая [погода]» / «что с погодой»)
    re.compile(
        rf"^(?:(?:а|и|ну)\s+)?(?:в|во)\s+{_WEATHER_CITY_GROUP_RE}\s+{_WEATHER_EXPLICIT_Q_TAIL_RE}$",
        re.I,
    ),
    # Explicit leading weather question («[а] какая [погода] [сейчас|сегодня] в <city>»)
    re.compile(
        rf"^(?:(?:а|и|ну)\s+)?какая(?:\s+погода)?(?:\s+(?:сейчас|сегодня|там))?\s+(?:в|во)\s+"
        rf"{_WEATHER_CITY_GROUP_RE}(?:\s+(?:сейчас|сегодня|там))?$",
        re.I,
    ),
)
_WEATHER_NON_CITY_TOKEN_RE = re.compile(
    r"^(?:"
    r"дом\w*|комнат\w*|квартир\w*|окн\w*|улиц\w*|город\w*|"
    r"этом|том|нем|ней|этой|той|них|"
    r"корзин\w*|настройк\w*|параметр\w*|папк\w*|файл\w*|"
    r"блокнот\w*|браузер\w*|программ\w*|приложени\w*|игр\w*|"
    r"систем\w*|экран\w*|звук\w*|музык\w*|чат\w*|интернет\w*|сет\w*|"
    r"холодно|жарко|тепло|прохладно|пусто|тихо|громко|темно|светло"
    r")$",
    re.I,
)

_MORE_VOL_UP_RE = re.compile(
    r"^(?:"
    r"еще(?:\s+(?:немного|чуть|чуть-?чуть|погромче|громче|прибавь|добавь|выше))?|"
    r"(?:погромче|громче|немного|чуть|чуть-?чуть)\s+еще"
    r")$",
    re.I,
)
_MORE_VOL_DOWN_RE = re.compile(
    r"^(?:"
    r"еще(?:\s+(?:немного|чуть|чуть-?чуть|потише|тише|убавь|уменьши|ниже))?|"
    r"(?:потише|тише|немного|чуть|чуть-?чуть)\s+еще"
    r")$",
    re.I,
)

_CORRECTION_HEAD_RE = re.compile(
    r"^(?:нет[\s,]+(?:лучше[\s,]+|давай(?:\s+лучше)?[\s,]+)?|лучше[\s,]+|тогда[\s,]+|давай\s+лучше[\s,]+)(?P<rest>.+)$",
    re.I,
)
_CORRECTION_VOL_RE = re.compile(
    r"^(?:(?:поставь|сделай|установи|выставь)\s+)?(?:(?:звук|громкость)\s+)?"
    r"(?:(?:на|до)\s+)?(?P<n>[а-я0-9 ]+?)(?:\s*(?:%|процент(?:а|ов)?))?$",
    re.I,
)
_CORRECTION_TIMER_LEAD_RE = re.compile(
    r"^(?:(?:поставь|установи|запусти|заведи|сделай)\s+)?(?:таймер\s+)?(?:на\s+)?(?P<dur>.+)$",
    re.I,
)
_TIMER_SECS_RE = re.compile(r"\b(\d+)\s+секунд", re.I)


def normalize_app_target_v2(raw_target: str) -> str:
    """Normalize a classic app code, Russian alias, app_label, or `dyn:<key>` into canonical app target."""
    if type(raw_target) is not str:
        return ""
    s = " ".join(raw_target.strip().split())
    if not s:
        return ""
    low = s.lower().replace("ё", "е")
    if low == "skynetvs" or low == "скайнет" or low == "taskmgr" or low == "диспетчер задач":
        return ""
    if low.startswith("приложение "):
        low = low.removeprefix("приложение ").strip()
    if _DYN_APP_TARGET_RE.fullmatch(low):
        return low
    if low in _CLASSIC_CODE_TO_RU:
        return _CLASSIC_RU_TO_CODE.get(_CLASSIC_CODE_TO_RU[low], low)
    if low in _CLASSIC_RU_TO_CODE:
        return _CLASSIC_RU_TO_CODE[low]
    from .app_atlas import resolve_app_alias

    res = resolve_app_alias(low)
    if res is not None:
        return f"dyn:{res.key}"
    return ""


def _build_app_anaphora_cmd(
    raw_body: str,
    target: str,
    *,
    is_close: bool,
    now: float | None,
) -> CanonicalCommand | None:
    norm_t = normalize_app_target_v2(target)
    if not norm_t:
        return None
    verb = "закрой" if is_close else "открой"
    skill = "CLOSE_APP" if is_close else "OPEN_APP"
    if norm_t.startswith("dyn:"):
        return CanonicalCommand(
            raw_text=raw_body,
            canonical_text=f"{verb} приложение {norm_t}",
            kind="intent",
            skill=skill,
            value=norm_t,
            transformed=True,
            healed=False,
            reason="context_60s",
        )
    ru_name = _CLASSIC_CODE_TO_RU.get(norm_t)
    if not ru_name:
        return None
    cmd = _verify_intent(
        raw_body,
        f"{verb} {ru_name}",
        now=now,
        transformed=True,
        healed=False,
        reason="context_60s",
    )
    if cmd is not None and cmd.skill == skill:
        return cmd
    return None


@dataclass
class DialogueContextSnapshot:
    last_skill: str
    last_app_target: str
    last_city: str
    last_timer_seconds: int | None
    last_volume: int | None
    updated_at: float
    age_s: float


class DialogueContextV2:
    """Thread-safe 60-second in-memory session context (ergonomic policy only)."""

    def __init__(self, *, ttl_s: float = DIALOGUE_CONTEXT_TTL_S) -> None:
        self._lock = threading.RLock()
        self.ttl_s: float = float(ttl_s)
        self.last_skill: str = ""
        self.last_app_target: str = ""
        self.last_city: str = ""
        self.last_timer_seconds: int | None = None
        self.last_volume: int | None = None
        self.updated_at: float | None = None

    def reset(self) -> None:
        with self._lock:
            self.last_skill = ""
            self.last_app_target = ""
            self.last_city = ""
            self.last_timer_seconds = None
            self.last_volume = None
            self.updated_at = None

    def _expire_if_stale_locked(self, current: float) -> float | None:
        if self.updated_at is None or not self.last_skill:
            return None
        age = float(current) - float(self.updated_at)
        if age < 0.0 or age > self.ttl_s:
            self.last_skill = ""
            self.last_app_target = ""
            self.last_city = ""
            self.last_timer_seconds = None
            self.last_volume = None
            self.updated_at = None
            return None
        return age

    def age(self, now: float | None = None) -> float | None:
        current = float(time.time() if now is None else now)
        with self._lock:
            return self._expire_if_stale_locked(current)

    def is_fresh(self, now: float | None = None) -> bool:
        return self.age(now=now) is not None

    def snapshot(self, now: float | None = None) -> DialogueContextSnapshot | None:
        current = float(time.time() if now is None else now)
        with self._lock:
            age = self._expire_if_stale_locked(current)
            if age is None or self.updated_at is None:
                return None
            return DialogueContextSnapshot(
                last_skill=self.last_skill,
                last_app_target=self.last_app_target,
                last_city=self.last_city,
                last_timer_seconds=self.last_timer_seconds,
                last_volume=self.last_volume,
                updated_at=self.updated_at,
                age_s=age,
            )

    def record(
        self,
        *,
        skill: str,
        app_target: str = "",
        city: str = "",
        timer_seconds: int | None = None,
        volume: int | None = None,
        now: float | None = None,
    ) -> None:
        sk = str(skill or "").strip()
        if not sk or sk == "DENY":
            return
        ts = float(time.time() if now is None else now)
        norm_app = normalize_app_target_v2(app_target) if app_target else ""
        clean_city = " ".join(str(city or "").split()).strip()
        t_sec = int(timer_seconds) if (timer_seconds is not None and int(timer_seconds) > 0) else None
        vol = int(volume) if (volume is not None and 0 <= int(volume) <= 100) else None
        with self._lock:
            self.last_skill = sk
            self.last_app_target = norm_app
            self.last_city = clean_city
            self.last_timer_seconds = t_sec
            self.last_volume = vol
            self.updated_at = ts

    def update_from_turn(
        self,
        skill: str,
        value: object = "",
        *,
        app_label: str = "",
        now: float | None = None,
    ) -> None:
        sk = str(skill or "").strip()
        if not sk or sk == "DENY":
            return
        app_target = ""
        city = ""
        timer_seconds: int | None = None
        volume: int | None = None
        if sk in ("OPEN_APP", "CLOSE_APP"):
            app_target = normalize_app_target_v2(str(value or "")) or normalize_app_target_v2(app_label)
        elif sk == "ACTIVE_WINDOW_INFO":
            app_target = normalize_app_target_v2(app_label) or normalize_app_target_v2(str(value or ""))
        elif sk == "WEATHER":
            city = " ".join(str(value or "").split()).strip()
        elif sk == "SET_TIMER":
            if isinstance(value, int) and value > 0:
                timer_seconds = value
            elif isinstance(value, str):
                m_s = _TIMER_SECS_RE.search(value)
                if m_s:
                    timer_seconds = int(m_s.group(1))
        elif sk == "SET_VOLUME":
            try:
                v_int = int(str(value).strip())
                if 0 <= v_int <= 100:
                    volume = v_int
            except (TypeError, ValueError):
                pass
        self.record(
            skill=sk,
            app_target=app_target,
            city=city,
            timer_seconds=timer_seconds,
            volume=volume,
            now=now,
        )


def format_context_trace_v2(
    raw_input: str,
    cmd: CanonicalCommand,
    anchor_skill: str,
    age_s: float,
) -> str:
    return (
        f"«{raw_input}» (опора: {anchor_skill}, age={age_s:.1f} с) "
        f"-> канон «{cmd.canonical_text}» -> {cmd.label}"
    )


def resolve_contextual_followup_v2(
    raw_text: str,
    ctx: DialogueContextV2 | None,
    *,
    now: float | None = None,
    current_volume: int | float | None = None,
) -> CanonicalCommand | None:
    """Resolve a contextual follow-up utterance against a fresh (<= 60 s) DialogueContextV2.

    Returns a verified `CanonicalCommand` with `reason="context_60s"`, or `None` if the
    context has expired, does not match, or the utterance is negated / unrelated.
    """
    from ..kernel.language import parse as kparse
    from ..voice import address

    if ctx is None or type(raw_text) is not str or not raw_text.isprintable():
        return None
    raw = " ".join(raw_text.split()).strip()
    if not raw or len(raw) > 256:
        return None

    snap = ctx.snapshot(now=now)
    if snap is None:
        return None

    body_opt = address(raw, ergonomic=True)
    if body_opt == "":
        return None
    body = body_opt.strip() if body_opt is not None else raw
    if not body:
        return None

    # 1. Quick parameter/command correction: «нет, на 10 минут», «лучше на 40 процентов», «тогда ...»
    #    Checked BEFORE generic negation shield so explicit correction prefix «нет, ...» works,
    #    while standalone «нет»/«не надо»/«отмена» and ANY negation inside <rest> are 100% blocked!
    body_corr = body.replace("ё", "е").replace("Ё", "Е").strip()
    m_corr = _CORRECTION_HEAD_RE.fullmatch(body_corr)
    if m_corr:
        rest_raw = m_corr.group("rest").strip(" .,!?;:—–-")
        rest_clean = _clean_clause(rest_raw)
        if not rest_clean:
            return None
        rest_shield = re.sub(r"\bбатт?л\s+нет\b", "батлнет", rest_clean, flags=re.I)
        if _SHIELD_NEGATION_RE.search(rest_shield):
            return None

        # 1a. Timer duration correction
        if snap.last_skill == "SET_TIMER":
            m_td = _CORRECTION_TIMER_LEAD_RE.fullmatch(rest_clean)
            if m_td:
                dur_raw = m_td.group("dur").strip()
                exp_dur, _ = _expand_duration_span(dur_raw)
                if exp_dur:
                    canon_t = f"поставь таймер на {exp_dur}"
                    cmd = _verify_intent(
                        body,
                        canon_t,
                        now=now,
                        transformed=True,
                        healed=False,
                        reason="context_60s",
                    )
                    if cmd is not None and cmd.skill == "SET_TIMER" and cmd.value:
                        try:
                            if kparse(str(cmd.value)).act == "set":
                                return cmd
                        except Exception:
                            pass

        # 1b. Volume level correction
        if snap.last_skill in ("SET_VOLUME", "VOLUME_UP", "VOLUME_DOWN"):
            vol_val: int | None = None
            if re.fullmatch(r"(?:на\s*)?(?:половину|середину|пополам)", rest_clean):
                vol_val = 50
            elif re.fullmatch(r"(?:на\s+)?(?:максимум|полную(?:\s+мощность)?|всю)", rest_clean):
                vol_val = 100
            elif re.fullmatch(r"(?:на\s+)?(?:самый\s+)?минимум", rest_clean):
                vol_val = 10
            else:
                m_vol = _CORRECTION_VOL_RE.fullmatch(rest_clean)
                if m_vol:
                    vol_val = _parse_int_1_100(m_vol.group("n"), allow_zero=True)
            if vol_val is not None:
                cmd = _verify_intent(
                    body,
                    f"поставь громкость {vol_val}",
                    now=now,
                    transformed=True,
                    healed=False,
                    reason="context_60s",
                )
                if cmd is not None and cmd.skill == "SET_VOLUME":
                    return cmd

        # 1c. Full valid standalone command inside <rest>
        sub = canonicalize_ergonomic_command(rest_raw, now=now, current_volume=current_volume)
        if sub.ok:
            return dc_replace(
                sub,
                raw_text=body,
                transformed=True,
                reason="context_60s",
            )
        return None

    # Clean clause & strip polite wrappers for categories 2..4; HARD negation shield applies!
    clause = _clean_clause(body)
    if not clause:
        return None
    stripped, _ = _strip_clause_wrappers(clause)
    if not stripped:
        return None
    if _SHIELD_NEGATION_RE.search(stripped):
        return None
    if re.search(r"\b(?:сказал\w*|говорил\w*|цитат\w*|пример\w*|если|вместо|кроме|или|либо|никогда)\b", clause):
        return None
    if skynet_search.protected(clause) or skynet_search.protected(stripped):
        return None

    # 2. App / window anaphora
    if snap.last_app_target:
        if snap.last_skill in ("OPEN_APP", "ACTIVE_WINDOW_INFO") and _CLOSE_ANAPHORA_RE.fullmatch(stripped):
            return _build_app_anaphora_cmd(body, snap.last_app_target, is_close=True, now=now)
        if snap.last_skill in ("CLOSE_APP", "OPEN_APP") and _REOPEN_ANAPHORA_RE.fullmatch(stripped):
            # After OPEN_APP require explicit «снова/опять/заново/еще раз/обратно»; after CLOSE_APP allow both.
            has_repeat_cue = bool(re.search(r"\b(?:снова|опять|заново|обратно|еще\s+раз|верни|восстанови)\b", stripped))
            if snap.last_skill == "CLOSE_APP" or has_repeat_cue:
                return _build_app_anaphora_cmd(body, snap.last_app_target, is_close=False, now=now)

    # Guard for non-correction / non-anaphora branches: never hijack a valid deterministic standalone command.
    if canonicalize_ergonomic_command(
        body,
        now=now,
        current_volume=current_volume,
        use_model=False,
    ).ok:
        return None

    # 3. Weather city ellipsis («а в Питере», «а в Санкт-Петербурге», «а в Казани какая», «в Сочи что с погодой»)
    if snap.last_skill == "WEATHER":
        if not _WEATHER_FORBID_RE.search(clause):
            for rx in _WEATHER_ELLIPSIS_PATTERNS:
                mw = rx.fullmatch(clause) or rx.fullmatch(stripped)
                if mw:
                    city = " ".join(mw.group("city").strip(" -").split())
                    if not city or _WEATHER_FORBID_RE.search(city):
                        continue
                    city_tokens = city.lower().split()
                    if not city_tokens or any(
                        tok in _WEATHER_TAIL_WORDS or _WEATHER_NON_CITY_TOKEN_RE.fullmatch(tok)
                        for tok in city_tokens
                    ):
                        continue
                    cmd = _verify_intent(
                        body,
                        f"какая погода в {city}",
                        now=now,
                        transformed=True,
                        healed=False,
                        reason="context_60s",
                    )
                    if cmd is not None and cmd.skill == "WEATHER":
                        return cmd

    # 4. Relative volume continuation («ещё», «ещё немного», «ещё чуть-чуть», «ещё погромче» / «ещё потише»)
    if snap.last_skill == "VOLUME_UP" and _MORE_VOL_UP_RE.fullmatch(stripped):
        cmd = _verify_intent(
            body,
            "громче",
            now=now,
            transformed=True,
            healed=False,
            reason="context_60s",
        )
        if cmd is not None and cmd.skill == "VOLUME_UP":
            return cmd
    if snap.last_skill == "VOLUME_DOWN" and _MORE_VOL_DOWN_RE.fullmatch(stripped):
        cmd = _verify_intent(
            body,
            "тише",
            now=now,
            transformed=True,
            healed=False,
            reason="context_60s",
        )
        if cmd is not None and cmd.skill == "VOLUME_DOWN":
            return cmd

    return None
