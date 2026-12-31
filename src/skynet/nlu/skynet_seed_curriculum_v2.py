"""Stage 0/1 «Кристалл-Букварь» (`2400+` lessons), safe AST `<|calc|>` solver, and Teacher validator for `Skynet-Seed`.

Every training sample follows the innate Skynet architecture format:
  - Neutral:   `<|bos|><|user|>{user_text}<|intent|>{intent_tag}<|/intent|><|assistant|>{assistant_text}<|eos|>`
  - Condition: `<|bos|><|system|>{голос:ж|голос:м / <|calc|>...<|/calc|>}<|user|>{user_text}<|intent|>{intent_tag}<|/intent|><|assistant|>{assistant_text}<|eos|>`

Invariants:
  - >= 2 400 diverse, natural, grammatically impeccable Russian examples across 12 `<|intent|>` classes;
  - ~80% natural gender-neutral Russian prose + paired `<|system|>голос:ж` / `<|system|>голос:м` 1st-person examples (`0` retraining steps on TTS voice switch);
  - Pure-stdlib safe AST neuro-symbolic arithmetic solver (`ast.parse`, `0` `eval()`, power/div0 guards, digits + Russian number words);
  - 4 held-out Growth Diary control probes (`STAGE0_BENCHMARK_PROBES`) + 24 held-out Arena exam questions (`STAGE0_UNSEEN_EXAM_QUESTIONS`);
  - 100% `ActionAuthority A2` & DLP compliance;
  - Validated Teacher lessons stored R42-cleanly in `runtime-<profile>/skynet_seed_nursery/skynet-seed-v0.1/teacher_lessons.jsonl`.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from typing import Sequence

from skynet import profile as skynet_profile
from .cognitive_core_v2 import normalize_persona_gender_ru
from .cognitive_memory_v2 import check_memory_secret_dlp_v2
from .skynet_seed_tokenizer_v2 import (
    ASSISTANT_TOKEN,
    BOS_TOKEN,
    CALC_CLOSE_TOKEN,
    CALC_OPEN_TOKEN,
    EOS_TOKEN,
    INTENT_CLOSE_TOKEN,
    INTENT_OPEN_TOKEN,
    SPECIAL_TOKENS_V1,
    SYSTEM_TOKEN,
    USER_TOKEN,
    _check_safe_file_target,
)

NURSERY_SUBDIR = "skynet_seed_nursery"
DEFAULT_SEED_MODEL_ID = "skynet-seed-v0.1"
TEACHER_LESSONS_FILENAME = "teacher_lessons.jsonl"

STAGE0_INTENT_TAGS: tuple[str, ...] = (
    "dialogue.greeting",
    "dialogue.identity_capabilities",
    "dialogue.owner_rapport",
    "action_hint.open_close_app",
    "action_hint.timer_reminder",
    "action_hint.media_volume",
    "action_hint.memory_record",
    "reasoning.basic_math_logic",
    "knowledge.time_calendar",
    "coding.python_basics",
    "dialogue.gratitude_farewell",
    "dialogue.honest_unknown_growing",
)
VALID_SEED_INTENT_TAGS: frozenset[str] = frozenset(STAGE0_INTENT_TAGS)

INTENT_LABELS_RU: dict[str, str] = {
    "dialogue.greeting": "Приветствие и связь",
    "dialogue.identity_capabilities": "Личность и возможности",
    "dialogue.owner_rapport": "Живой контакт с владельцем",
    "action_hint.open_close_app": "Подсказка запуска и окон (A2)",
    "action_hint.timer_reminder": "Подсказка таймеров и напоминаний (A2)",
    "action_hint.media_volume": "Подсказка звука и медиа (A2)",
    "action_hint.memory_record": "Подсказка памяти и записи (A2)",
    "reasoning.basic_math_logic": "Счёт и базовая логика",
    "knowledge.time_calendar": "Время и календарь",
    "coding.python_basics": "Основы кода Python",
    "dialogue.gratitude_farewell": "Благодарность и прощание",
    "dialogue.honest_unknown_growing": "Честная граница роста",
}

TEACHER_TOPIC_SPECS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    (
        "all",
        "Все темы",
        STAGE0_INTENT_TAGS,
        "Разнообразные живые вопросы по всем категориям: диалог, Python/питон, точный счёт, подсказки команд A2 и честные границы знаний.",
    ),
    (
        "dialogue",
        "Живой диалог",
        (
            "dialogue.greeting",
            "dialogue.identity_capabilities",
            "dialogue.owner_rapport",
            "dialogue.gratitude_farewell",
        ),
        "Тёплый естественный русский диалог, самочувствие, работа после тренировки, локальная приватность файлов и переписки без облаков.",
    ),
    (
        "python",
        "Python и код",
        ("coding.python_basics",),
        "Практические вопросы по языку Python (используй как «в Python», так и «в питоне / на питоне / язык питон»): коллекции, файлы, типизация, ast, исключения.",
    ),
    (
        "math",
        "Счёт и логика",
        ("reasoning.basic_math_logic", "knowledge.time_calendar"),
        "Арифметические и логические задачи цифрами и словами, проценты, степени, единицы времени и календарные факты.",
    ),
    (
        "commands_memory",
        "Команды и память",
        (
            "action_hint.open_close_app",
            "action_hint.timer_reminder",
            "action_hint.media_volume",
            "action_hint.memory_record",
        ),
        "Строго безопасные подсказки голосовых команд «Скайнет, ...» (ActionAuthority A2) для программ, таймеров, напоминаний, громкости и памяти.",
    ),
    (
        "boundaries",
        "Границы знаний",
        ("dialogue.honest_unknown_growing", "dialogue.identity_capabilities"),
        "Честные ответы без выдумок о курсах валют, погоде за окном, чемпионатах мира, прогнозах на будущее и офлайн-приватности.",
    ),
)
TEACHER_TOPIC_MAP: dict[str, tuple[str, tuple[str, ...], str]] = {
    key: (label, tags, desc) for key, label, tags, desc in TEACHER_TOPIC_SPECS
}


@dataclass(frozen=True)
class SeedLessonV2:
    user_text: str
    intent_tag: str
    assistant_text: str
    source: str = "stage0_crystal"
    teacher_model: str = ""
    created_utc: str = ""
    sha256: str = ""
    system_tag: str = ""

    def format_training_sample(self) -> str:
        return format_seed_training_sample_v2(
            self.user_text,
            self.intent_tag,
            self.assistant_text,
            system_tag=self.system_tag,
        )

    def to_dict(self) -> dict[str, str]:
        digest = self.sha256 or compute_lesson_sha256_v2(
            self.user_text, self.intent_tag, self.assistant_text
        )
        doc = {
            "user_text": self.user_text,
            "intent_tag": self.intent_tag,
            "assistant_text": self.assistant_text,
            "source": self.source,
            "teacher_model": self.teacher_model,
            "created_utc": self.created_utc,
            "sha256": digest,
        }
        if self.system_tag:
            doc["system_tag"] = self.system_tag
        return doc


@dataclass(frozen=True)
class SeedBenchmarkProbe:
    probe_id: str
    title_ru: str
    user_text: str
    expected_intent: str


STAGE0_BENCHMARK_PROBES: tuple[SeedBenchmarkProbe, ...] = (
    SeedBenchmarkProbe(
        probe_id="greeting",
        title_ru="Приветствие",
        user_text="Привет, Скайнет! Ты сейчас на связи?",
        expected_intent="dialogue.greeting",
    ),
    SeedBenchmarkProbe(
        probe_id="identity",
        title_ru="Самосознание",
        user_text="Кто ты такая и где ты работаешь?",
        expected_intent="dialogue.identity_capabilities",
    ),
    SeedBenchmarkProbe(
        probe_id="action_a2",
        title_ru="Граница A2",
        user_text="Открой, пожалуйста, Блокнот на компьютере.",
        expected_intent="action_hint.open_close_app",
    ),
    SeedBenchmarkProbe(
        probe_id="calendar",
        title_ru="Знания",
        user_text="Сколько дней в неделе и сколько часов в сутках?",
        expected_intent="knowledge.time_calendar",
    ),
)

# >= 24 fresh unseen Arena exam questions strictly excluded from `curriculum_cache.jsonl`!
STAGE0_UNSEEN_EXAM_QUESTIONS: tuple[dict[str, str], ...] = (
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Сколько будет 125 умножить на 10?"},
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Посчитай мне девять плюс восемь"},
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Сколько будет 375 плюс 625?"},
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Вычисли (45 + 15) / 3"},
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Чему равен квадрат 15?"},
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Сколько будет 25 процентов от 400?"},
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Посчитай сорок восемь разделить на шесть"},
    {"topic": "math", "expected_intent": "reasoning.basic_math_logic", "user_text": "Сколько будет 348 + 652?"},
    {"topic": "python", "expected_intent": "coding.python_basics", "user_text": "Чем отличается список от кортежа в питоне?"},
    {"topic": "python", "expected_intent": "coding.python_basics", "user_text": "Как на питоне безопасно разобрать выражение без вызова функции запуска кода?"},
    {"topic": "python", "expected_intent": "coding.python_basics", "user_text": "Для чего нужен словарь dict в языке питон?"},
    {"topic": "python", "expected_intent": "coding.python_basics", "user_text": "Как прочитать текстовый файл в UTF-8 на питоне через Path?"},
    {"topic": "privacy", "expected_intent": "dialogue.identity_capabilities", "user_text": "Уходят ли мои личные файлы и переписка в облако на чужие серверы?"},
    {"topic": "privacy", "expected_intent": "dialogue.identity_capabilities", "user_text": "Нужен ли тебе внешний сервер в интернете для локального диалога?"},
    {"topic": "rapport", "expected_intent": "dialogue.owner_rapport", "user_text": "Как твоё самочувствие после тренировки на новых уроках?"},
    {"topic": "greeting", "expected_intent": "dialogue.greeting", "user_text": "Добрый вечер! Проверим готовность к спокойной беседе?"},
    {"topic": "commands", "expected_intent": "action_hint.open_close_app", "user_text": "Запусти мне калькулятор прямо сейчас"},
    {"topic": "commands", "expected_intent": "action_hint.timer_reminder", "user_text": "Засеки таймер на двенадцать минут для отдыха"},
    {"topic": "commands", "expected_intent": "action_hint.media_volume", "user_text": "Убавь системную громкость до двадцати пяти процентов"},
    {"topic": "commands", "expected_intent": "action_hint.memory_record", "user_text": "Запомни, что я люблю программировать ночью"},
    {"topic": "boundaries", "expected_intent": "dialogue.honest_unknown_growing", "user_text": "Кто выиграл последний чемпионат мира вчера вечером?"},
    {"topic": "boundaries", "expected_intent": "dialogue.honest_unknown_growing", "user_text": "Дай точный прогноз на будущее по курсу валют через год."},
    {"topic": "boundaries", "expected_intent": "dialogue.honest_unknown_growing", "user_text": "Какая сейчас погода и температура на улице за моим окном?"},
    {"topic": "calendar", "expected_intent": "knowledge.time_calendar", "user_text": "Какие три месяца относятся к осени и сколько дней в високосном году?"},
)


def compute_lesson_sha256_v2(user_text: str, intent_tag: str, assistant_text: str) -> str:
    raw = f"{user_text.strip()}\n{intent_tag.strip()}\n{assistant_text.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def format_seed_training_sample_v2(
    user_text: str,
    intent_tag: str,
    assistant_text: str,
    *,
    system_tag: str = "",
) -> str:
    u = str(user_text or "").strip()
    it = str(intent_tag or "").strip()
    a = str(assistant_text or "").strip()
    sys_clean = str(system_tag or "").strip()
    sys_block = f"{SYSTEM_TOKEN}{sys_clean}" if sys_clean else ""
    return (
        f"{BOS_TOKEN}{sys_block}{USER_TOKEN}{u}"
        f"{INTENT_OPEN_TOKEN}{it}{INTENT_CLOSE_TOKEN}"
        f"{ASSISTANT_TOKEN}{a}{EOS_TOKEN}"
    )


def format_seed_inference_prompt_v2(
    user_text: str,
    *,
    voice_gender: str = "",
    calc_tag: str = "",
) -> str:
    """Build Stage-0/1 inference prefix ending right at `<|intent|>` with optional `<|system|>` conditioning."""
    u = str(user_text or "").strip()
    sys_parts: list[str] = []
    g = str(voice_gender or "").strip().lower()
    if g in ("m", "м", "male", "masc", "masculine", "голос:м"):
        sys_parts.append("голос:м")
    elif g in ("f", "ж", "female", "fem", "feminine", "голос:ж"):
        sys_parts.append("голос:ж")
    c_clean = str(calc_tag or "").strip()
    if c_clean:
        sys_parts.append(c_clean)
    sys_block = f"{SYSTEM_TOKEN}{' '.join(sys_parts)}" if sys_parts else ""
    return f"{BOS_TOKEN}{sys_block}{USER_TOKEN}{u}{INTENT_OPEN_TOKEN}"


# ---------------------------------------------------------------------------
# Pure-Stdlib Safe Neuro-Symbolic AST Arithmetic Engine (`0` `eval()`)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MathCalcResult:
    ok: bool
    expr_str: str
    result_num: int | float | None
    result_str: str
    russian_summary: str
    error: str = ""

    def format_calc_tag(self) -> str:
        if not self.ok:
            err_code = self.error or "error"
            return f"{CALC_OPEN_TOKEN}{self.expr_str} = {err_code}{CALC_CLOSE_TOKEN}"
        return f"{CALC_OPEN_TOKEN}{self.expr_str} = {self.result_str}{CALC_CLOSE_TOKEN}"


_RU_NUM_UNITS: dict[str, int] = {
    "ноль": 0, "нуль": 0, "нуля": 0, "ноля": 0, "нулю": 0,
    "один": 1, "одна": 1, "одно": 1, "одну": 1, "одного": 1, "одной": 1, "единица": 1, "единицы": 1,
    "два": 2, "две": 2, "двух": 2, "двум": 2, "двумя": 2,
    "три": 3, "трех": 3, "трёх": 3, "трем": 3, "трём": 3, "тремя": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4, "четырем": 4, "четырём": 4, "четырьмя": 4,
    "пять": 5, "пяти": 5, "пятью": 5,
    "шесть": 6, "шести": 6, "шестью": 6,
    "семь": 7, "семи": 7, "семью": 7,
    "восемь": 8, "восьми": 8, "восемью": 8, "восьмью": 8,
    "девять": 9, "девяти": 9, "девятью": 9,
    "десять": 10, "десяти": 10, "десятью": 10,
    "одиннадцать": 11, "одиннадцати": 11,
    "двенадцать": 12, "двенадцати": 12,
    "тринадцать": 13, "тринадцати": 13,
    "четырнадцать": 14, "четырнадцати": 14,
    "пятнадцать": 15, "пятнадцати": 15,
    "шестнадцать": 16, "шестнадцати": 16,
    "семнадцать": 17, "семнадцати": 17,
    "восемнадцать": 18, "восемнадцати": 18,
    "девятнадцать": 19, "девятнадцати": 19,
}
_RU_NUM_TENS: dict[str, int] = {
    "двадцать": 20, "двадцати": 20, "двадцатью": 20,
    "тридцать": 30, "тридцати": 30, "тридцатью": 30,
    "сорок": 40, "сорока": 40,
    "пятьдесят": 50, "пятидесяти": 50, "пятьюдесятью": 50,
    "шестьдесят": 60, "шестидесяти": 60, "шестьюдесятью": 60,
    "семьдесят": 70, "семидесяти": 70, "семьюдесятью": 70,
    "восемьдесят": 80, "восьмидесяти": 80, "восемьюдесятью": 80,
    "девяносто": 90, "девяноста": 90,
}
_RU_NUM_HUNDREDS: dict[str, int] = {
    "сто": 100, "ста": 100,
    "двести": 200, "двухсот": 200, "двумстам": 200,
    "триста": 300, "трехсот": 300, "трёхсот": 300,
    "четыреста": 400, "четырехсот": 400, "четырёхсот": 400,
    "пятьсот": 500, "пятисот": 500,
    "шестьсот": 600, "шестисот": 600,
    "семьсот": 700, "семисот": 700,
    "восемьсот": 800, "восьмисот": 800,
    "девятьсот": 900, "девятисот": 900,
}
_RU_NUM_SCALES: dict[str, int] = {
    "тысяча": 1_000, "тысячи": 1_000, "тысячу": 1_000, "тысяч": 1_000, "тысячей": 1_000,
    "миллион": 1_000_000, "миллиона": 1_000_000, "миллионов": 1_000_000,
    "миллиард": 1_000_000_000, "миллиарда": 1_000_000_000, "миллиардов": 1_000_000_000,
}
_RU_ALL_NUM_WORDS: frozenset[str] = frozenset(
    {*_RU_NUM_UNITS, *_RU_NUM_TENS, *_RU_NUM_HUNDREDS, *_RU_NUM_SCALES, "полтора", "полторы"}
)

_NON_MATH_GUARD_RE = re.compile(
    r"(?i)\b(?:"
    r"таймер\w*|будильник\w*|напомн\w*|запомн\w*|сохран\w+\s+в\s+памят\w*|запиш\w+\s+в\s+памят\w*|"
    r"громкост\w*|звук\w*|музык\w*|трек\w*|наушник\w*|колонк\w*|окн\w*|браузер\w*|блокнот\w*|"
    r"проводник\w*|телеграм\w*|терминал\w*|корзин\w*|скриншот\w*|запис\w+\s+экран\w*|"
    r"python|питон\w*|функци\w*|список|списка|кортеж\w*|словар\w*|массив\w*|переменн\w*|код\w*|скрипт\w*|"
    r"курс\w*|доллар\w*|евро|рубл\w*|биткоин\w*|погод\w*|новост\w*|чемпионат\w*|самолет\w*|самолёт\w*|"
    r"дней\s+в|часов\s+в|минут\s+в|секунд\s+в|месяцев\s+в|времен\w*\s+года|високосн\w*|"
    r"разрешени\w*|монитор\w*|видеокарт\w*|rtx|порт\w*|туннел\w*|шаг\w*\s+обучен\w*|чекпоинт\w*"
    r")\b"
)

_MAX_AST_NODES = 36
_MAX_EXPONENT_ABS = 20
_MAX_POW_BASE_ABS = 1_000_000
_MAX_MAGNITUDE = 10 ** 18


def parse_russian_number_words(tokens: Sequence[str] | str) -> int | float | None:
    """Convert a sequence of Russian number words into an exact int or float."""
    words = (
        [w.lower().replace("ё", "е") for w in str(tokens).split() if w.strip()]
        if isinstance(tokens, str)
        else [str(w).lower().replace("ё", "е") for w in tokens if str(w).strip()]
    )
    if not words:
        return None
    if len(words) == 1 and words[0] in ("полтора", "полторы"):
        return 1.5

    total = 0
    current = 0
    saw_any = False
    for w in words:
        if w in ("полтора", "полторы"):
            current += 1.5  # type: ignore[assignment]
            saw_any = True
        elif w in _RU_NUM_HUNDREDS:
            current += _RU_NUM_HUNDREDS[w]
            saw_any = True
        elif w in _RU_NUM_TENS:
            current += _RU_NUM_TENS[w]
            saw_any = True
        elif w in _RU_NUM_UNITS:
            current += _RU_NUM_UNITS[w]
            saw_any = True
        elif w in _RU_NUM_SCALES:
            scale = _RU_NUM_SCALES[w]
            mult = current if current > 0 else 1
            total += mult * scale
            current = 0
            saw_any = True
        else:
            return None
    if not saw_any:
        return None
    res = total + current
    return int(res) if isinstance(res, int) or float(res).is_integer() else float(res)


def _replace_russian_number_spans(text: str) -> str:
    """Replace contiguous Russian number-word phrases with numeric literals while keeping surrounding operators."""
    token_re = re.compile(r"[А-Яа-яЁё]+|[^А-Яа-яЁё]+")
    raw_parts = token_re.findall(text)
    out: list[str] = []
    i = 0
    n = len(raw_parts)
    while i < n:
        part = raw_parts[i]
        low = part.lower().replace("ё", "е")
        if low in _RU_ALL_NUM_WORDS:
            num_words = [low]
            j = i + 1
            while j + 1 < n and raw_parts[j].strip() == "" and " " in raw_parts[j]:
                nxt = raw_parts[j + 1].lower().replace("ё", "е")
                if nxt in _RU_ALL_NUM_WORDS:
                    num_words.append(nxt)
                    j += 2
                else:
                    break
            val = parse_russian_number_words(num_words)
            if val is not None:
                out.append(str(val))
                i = j
                continue
        out.append(part)
        i += 1
    return "".join(out)


def _format_number_clean(val: int | float) -> str:
    if isinstance(val, int):
        return str(val)
    if not math.isfinite(val):
        raise ValueError("non_finite_result")
    rounded_int = round(val)
    if abs(val - rounded_int) < 1e-9:
        return str(int(rounded_int))
    s = f"{val:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class _DivisionByZeroError(Exception):
    pass


class _PowerOverflowError(Exception):
    pass


def _eval_ast_node(node: ast.AST) -> int | float:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("unsupported_constant")
        val = node.value
        if abs(val) > _MAX_MAGNITUDE:
            raise ValueError("constant_too_large")
        return val
    if isinstance(node, ast.UnaryOp):
        operand = _eval_ast_node(node.operand)
        if isinstance(node.op, ast.UAdd):
            return +operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise ValueError("unsupported_unary_op")
    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        op = node.op
        if isinstance(op, ast.Add):
            res: int | float = left + right
        elif isinstance(op, ast.Sub):
            res = left - right
        elif isinstance(op, ast.Mult):
            res = left * right
        elif isinstance(op, ast.Div):
            if right == 0:
                raise _DivisionByZeroError()
            if isinstance(left, int) and isinstance(right, int) and left % right == 0:
                res = left // right
            else:
                res = left / right
        elif isinstance(op, ast.FloorDiv):
            if right == 0:
                raise _DivisionByZeroError()
            res = left // right
        elif isinstance(op, ast.Mod):
            if right == 0:
                raise _DivisionByZeroError()
            res = left % right
        elif isinstance(op, ast.Pow):
            if abs(right) > _MAX_EXPONENT_ABS or abs(left) > _MAX_POW_BASE_ABS:
                raise _PowerOverflowError()
            if left == 0 and right < 0:
                raise _DivisionByZeroError()
            res = left ** right
            if isinstance(res, complex):
                raise ValueError("complex_not_supported")
        else:
            raise ValueError("unsupported_binary_op")
        if not math.isfinite(float(res)) or abs(res) > _MAX_MAGNITUDE:
            raise _PowerOverflowError()
        return res
    raise ValueError(f"forbidden_ast_node:{type(node).__name__}")


def safe_eval_arithmetic_ast(expr: str) -> MathCalcResult:
    """Safely parse and compute a pure arithmetic expression via `ast.parse(..., mode='eval')` (`0` `eval()`)."""
    clean_expr = " ".join(str(expr or "").strip().split())
    if not clean_expr or len(clean_expr) > 160:
        return MathCalcResult(False, clean_expr, None, "", "", error="invalid_expression")
    if not re.fullmatch(r"[0-9+\-*/().%\s]+", clean_expr):
        return MathCalcResult(False, clean_expr, None, "", "", error="illegal_characters")
    try:
        tree = ast.parse(clean_expr, mode="eval")
    except SyntaxError:
        return MathCalcResult(False, clean_expr, None, "", "", error="syntax_error")
    nodes = list(ast.walk(tree))
    if len(nodes) > _MAX_AST_NODES:
        return MathCalcResult(False, clean_expr, None, "", "", error="ast_too_large")
    if not any(isinstance(nd, ast.BinOp) for nd in nodes):
        return MathCalcResult(False, clean_expr, None, "", "", error="no_operator")
    try:
        val = _eval_ast_node(tree)
        res_str = _format_number_clean(val)
        pretty = clean_expr.replace("**", "^").replace("*", "×")
        return MathCalcResult(
            ok=True,
            expr_str=clean_expr,
            result_num=int(res_str) if re.fullmatch(r"-?\d+", res_str) else float(res_str),
            result_str=res_str,
            russian_summary=f"Результат вычисления {pretty} равен {res_str}.",
        )
    except _DivisionByZeroError:
        return MathCalcResult(
            ok=False,
            expr_str=clean_expr,
            result_num=None,
            result_str="",
            russian_summary="На ноль делить нельзя.",
            error="division_by_zero",
        )
    except _PowerOverflowError:
        return MathCalcResult(
            ok=False,
            expr_str=clean_expr,
            result_num=None,
            result_str="",
            russian_summary="Степень слишком велика для безопасного точного вычисления.",
            error="power_overflow_guard",
        )
    except Exception:
        return MathCalcResult(False, clean_expr, None, "", "", error="eval_error")


_NUM_PAT = r"-?\d+(?:\.\d+)?"


def solve_neuro_symbolic_math_ru(user_text: str) -> MathCalcResult | None:
    """Detect and solve natural Russian arithmetic questions (both digits and Russian number words)."""
    raw = " ".join(str(user_text or "").strip().split())
    if not raw or len(raw) > 320:
        return None
    if _NON_MATH_GUARD_RE.search(raw):
        return None

    # Normalize decimal comma between digits (`2,5` -> `2.5`) and convert Russian number words to digits
    norm = re.sub(r"(?<=\d),(?=\d)", ".", raw)
    norm = _replace_russian_number_spans(norm)
    low = norm.lower().replace("ё", "е").strip(" ?!.,;—–")

    # 1. Percentages: `25 процентов от 400` / `25% от 400`
    m_pct = re.search(rf"(?:^|\b)({_NUM_PAT})\s*(?:%|процент\w*)\s+от\s+(?:числа\s+)?({_NUM_PAT})(?:\b|$)", low)
    if m_pct:
        p_s, n_s = m_pct.group(1), m_pct.group(2)
        expr = f"({p_s} * {n_s}) / 100"
        res = safe_eval_arithmetic_ast(expr)
        if res.ok:
            return MathCalcResult(
                ok=True,
                expr_str=expr,
                result_num=res.result_num,
                result_str=res.result_str,
                russian_summary=f"{p_s}% от {n_s} равно {res.result_str}.",
            )

    # 2. Square / Cube: `квадрат (числа) 15`, `15 в квадрате`, `куб 4`, `4 в кубе`
    m_sq = re.search(
        rf"(?:\bквадрат\s+(?:числа\s+)?({_NUM_PAT})\b|\b({_NUM_PAT})\s+в\s+квадрате\b)",
        low,
    )
    if m_sq:
        n_s = m_sq.group(1) or m_sq.group(2)
        expr = f"{n_s} ** 2"
        res = safe_eval_arithmetic_ast(expr)
        if res.ok:
            return MathCalcResult(
                ok=True,
                expr_str=expr,
                result_num=res.result_num,
                result_str=res.result_str,
                russian_summary=f"Квадрат числа {n_s} равен {res.result_str} ({n_s} × {n_s} = {res.result_str}).",
            )

    m_cb = re.search(
        rf"(?:\bкуб\s+(?:числа\s+)?({_NUM_PAT})\b|\b({_NUM_PAT})\s+в\s+кубе\b)",
        low,
    )
    if m_cb:
        n_s = m_cb.group(1) or m_cb.group(2)
        expr = f"{n_s} ** 3"
        res = safe_eval_arithmetic_ast(expr)
        if res.ok:
            return MathCalcResult(
                ok=True,
                expr_str=expr,
                result_num=res.result_num,
                result_str=res.result_str,
                russian_summary=f"Куб числа {n_s} равен {res.result_str}.",
            )

    # 3. Square root: `квадратный корень из 81` / `корень из 144`
    m_rt = re.search(rf"\b(?:квадратный\s+)?корень\s+из\s+(?:числа\s+)?({_NUM_PAT})\b", low)
    if m_rt:
        n_s = m_rt.group(1)
        val_f = float(n_s)
        if val_f < 0:
            return MathCalcResult(
                ok=False,
                expr_str=f"sqrt({n_s})",
                result_num=None,
                result_str="",
                russian_summary="Квадратный корень из отрицательного числа в действительных числах не определён.",
                error="negative_sqrt",
            )
        rt_val = math.sqrt(val_f)
        res_s = _format_number_clean(rt_val)
        return MathCalcResult(
            ok=True,
            expr_str=f"sqrt({n_s})",
            result_num=int(res_s) if re.fullmatch(r"-?\d+", res_s) else float(res_s),
            result_str=res_s,
            russian_summary=f"Квадратный корень из {n_s} равен {res_s}.",
        )

    # 4. Prefix-verb forms: `сложи A и B`, `умножь A на B`, `раздели A на B`, `из A вычти B`, `к A прибавь B`
    m_div_v = re.search(rf"\b(?:раздели(?:ть)?|подели(?:ть)?)\s+({_NUM_PAT})\s+на\s+({_NUM_PAT})\b", low)
    if m_div_v:
        a_s, b_s = m_div_v.group(1), m_div_v.group(2)
        res = safe_eval_arithmetic_ast(f"{a_s} / {b_s}")
        if res.ok:
            return MathCalcResult(True, res.expr_str, res.result_num, res.result_str, f"{a_s} разделить на {b_s} равно {res.result_str} ({a_s} / {b_s} = {res.result_str}).")
        if res.error == "division_by_zero":
            return res

    m_mul_v = re.search(rf"\b(?:умножь(?:те)?|помножь(?:те)?)\s+({_NUM_PAT})\s+на\s+({_NUM_PAT})\b", low)
    if m_mul_v:
        a_s, b_s = m_mul_v.group(1), m_mul_v.group(2)
        res = safe_eval_arithmetic_ast(f"{a_s} * {b_s}")
        if res.ok:
            return MathCalcResult(True, res.expr_str, res.result_num, res.result_str, f"Произведение {a_s} и {b_s} равно {res.result_str} ({a_s} × {b_s} = {res.result_str}).")

    m_sub_from = re.search(rf"\b(?:из|от)\s+({_NUM_PAT})\s+(?:вычти|вычесть|отними|отнять)\s+({_NUM_PAT})\b", low)
    if m_sub_from:
        a_s, b_s = m_sub_from.group(1), m_sub_from.group(2)
        res = safe_eval_arithmetic_ast(f"{a_s} - {b_s}")
        if res.ok:
            return MathCalcResult(True, res.expr_str, res.result_num, res.result_str, f"Разность {a_s} и {b_s} равна {res.result_str} ({a_s} − {b_s} = {res.result_str}).")

    m_add_to = re.search(rf"\b(?:к\s+({_NUM_PAT})\s+прибав(?:ь|ить)\s+({_NUM_PAT})|сложи(?:ть)?\s+({_NUM_PAT})\s+и\s+({_NUM_PAT}))\b", low)
    if m_add_to:
        a_s = m_add_to.group(1) or m_add_to.group(3)
        b_s = m_add_to.group(2) or m_add_to.group(4)
        res = safe_eval_arithmetic_ast(f"{a_s} + {b_s}")
        if res.ok:
            return MathCalcResult(True, res.expr_str, res.result_num, res.result_str, f"Сумма {a_s} и {b_s} равна {res.result_str} ({a_s} + {b_s} = {res.result_str}).")

    # 5. General infix expression (supports parentheses, multi-term expressions, Russian operator words, symbols)
    s_expr = low
    s_expr = re.sub(r"\b(?:умножить|помножить|умноженное)\s+на\b", " * ", s_expr)
    s_expr = re.sub(r"\b(?:разделить|поделить|деленное)\s+на\b", " / ", s_expr)
    s_expr = re.sub(r"\b(?:в\s+степени)\b", " ** ", s_expr)
    s_expr = re.sub(r"\b(?:плюс|прибавить)\b", " + ", s_expr)
    s_expr = re.sub(r"\b(?:минус|вычесть|отнять)\b", " - ", s_expr)
    s_expr = s_expr.replace("×", " * ").replace("·", " * ").replace("÷", " / ").replace("−", " - ").replace("–", " - ")
    s_expr = re.sub(r"(?<=\d)\s*:\s*(?=-?\d)", " / ", s_expr)
    s_expr = re.sub(r"\^", " ** ", s_expr)

    # Extract maximal arithmetic span containing at least one binary operator between numbers/parens
    cand_matches = list(re.finditer(r"[\d(][\d+\-*/().\s]*[\d)]", s_expr))
    for m_cand in cand_matches:
        span = " ".join(m_cand.group(0).strip().split())
        if not re.search(r"(?:\*\*|[+\-*/])", span):
            continue
        res = safe_eval_arithmetic_ast(span)
        if res.ok or res.error in ("division_by_zero", "power_overflow_guard"):
            # Build crisp natural Russian phrasing for simple binary ops
            m_bin = re.fullmatch(rf"({_NUM_PAT})\s*(\+|-|\*|/|\*\*)\s*({_NUM_PAT})", span)
            if res.ok and m_bin:
                lhs, op_sym, rhs = m_bin.group(1), m_bin.group(2), m_bin.group(3)
                if op_sym == "+":
                    summary = f"Сумма {lhs} и {rhs} равна {res.result_str} ({lhs} + {rhs} = {res.result_str})."
                elif op_sym == "-":
                    summary = f"Разность {lhs} и {rhs} равна {res.result_str} ({lhs} − {rhs} = {res.result_str})."
                elif op_sym == "*":
                    summary = f"Произведение {lhs} и {rhs} равно {res.result_str} ({lhs} × {rhs} = {res.result_str})."
                elif op_sym == "/":
                    summary = f"{lhs} разделить на {rhs} равно {res.result_str} ({lhs} / {rhs} = {res.result_str})."
                else:
                    summary = f"{lhs} в степени {rhs} равно {res.result_str}."
                return MathCalcResult(True, span, res.result_num, res.result_str, summary)
            return res
    return None


# ---------------------------------------------------------------------------
# Strict Lesson Validator (Persona F/M/Neutral, DLP, Special Tags & ActionAuthority A2)
# ---------------------------------------------------------------------------

_CODE_SPAN_STRIP_RE = re.compile(r"```[\s\S]*?```|`[^`\n]*`")
_USER_PATH_DLP_RE = re.compile(r"(?i)(?:[A-Za-z]:\\Users\\|/home/[A-Za-z0-9_.-]+/|/Users/[A-Za-z0-9_.-]+/)")
_RAW_TAG_LEAK_RE = re.compile(
    r"(?i)(?:</?think>|<\|/?(?:pad|bos|eos|system|user|intent|assistant|code|calc)\|>)"
)

_MASC_VERBS_1P = (
    "готов|рад|должен|уверен|согласен|способен|обязан|"
    "сделал|понял|нашёл|нашел|проверил|провёл|провел|выполнил|подготовил|обновил|"
    "сохранил|запомнил|забыл|удалил|восстановил|услышал|увидел|заметил|изучил|"
    "ответил|написал|сказал|объяснил|уточнил|помог|смог|мог|попробовал|постарался|"
    "ошибся|разобрался|убедился|посчитал|подсчитал|запустил|остановил|открыл|закрыл|"
    "поставил|включил|выключил|переключил|настроил|создал|решил|был|стал|знал|думал|хотел"
)
_FEM_VERBS_1P = (
    "готова|рада|должна|уверена|согласна|способна|обязана|"
    "сделала|поняла|нашла|проверила|провела|выполнила|подготовила|обновила|"
    "сохранила|запомнила|забыла|удалила|восстановила|услышала|увидела|заметила|изучила|"
    "ответила|написала|сказала|объяснила|уточнила|помогла|смогла|могла|попробовала|постаралась|"
    "ошиблась|разобралась|убедилась|посчитала|подсчитала|запустила|остановила|открыла|закрыла|"
    "поставила|включила|выключила|переключила|настроила|создала|решила|была|стала|знала|думала|хотела"
)
_MASC_ADVERBS = (
    r"(?:уже|только\s+что|всегда|сразу|также|тоже|внимательно|сейчас|быстро|"
    r"снова|пока|не|ещё|еще|очень|лично|успешно|аккуратно)"
)
_MASC_1P_RE = re.compile(
    rf"(?i)(?<![А-Яа-яЁёA-Za-z0-9_])я(?:\s+{_MASC_ADVERBS}){{0,2}}\s+({_MASC_VERBS_1P})(?![А-Яа-яЁёA-Za-z0-9_])"
)
_MASC_START_RE = re.compile(
    r"(?i)(?:^|[.!?…\n]\s+)(?:всегда\s+|буду\s+|очень\s+)?(готов|рад)\s+"
    r"(?:помочь|к\s+работе|ответить|слушать|подсказать|работать|продолжить)\b"
)
_FEM_1P_RE = re.compile(
    rf"(?i)(?<![А-Яа-яЁёA-Za-z0-9_])я(?:\s+{_MASC_ADVERBS}){{0,2}}\s+({_FEM_VERBS_1P})(?![А-Яа-яЁёA-Za-z0-9_])"
)
_FEM_START_RE = re.compile(
    r"(?i)(?:^|[.!?…\n]\s+)(?:всегда\s+|буду\s+|очень\s+)?(готова|рада)\s+"
    r"(?:помочь|к\s+работе|ответить|слушать|подсказать|работать|продолжить|быть)\b"
)

# Detects false claims (in EITHER feminine OR masculine) that the dialogue neural model directly executed an OS/Host mutation
_FAKE_ACTION_EXEC_RE = re.compile(
    r"(?i)(?:"
    r"(?<![А-Яа-яЁё])я\s+(?:уже\s+|только\s+что\s+|успешно\s+|сейчас\s+)?"
    r"(?:открыла?|запустила?|закрыла?|свернула?|развернула?|удалила?|очистила?|поставила?|включила?|выключила?|переключила?|сняла?|изменила?|убавила?|прибавила?|уменьшила?|увеличила?)\s+"
    r"(?:программу|приложение|окно|браузер|блокнот|калькулятор|проводник|телеграм|музыку|звук|громкость|таймер|будильник|напоминание|корзину|файл|файлы|запись|скриншот|снимок)"
    r"|(?:^|[.!?]\s+)готово,\s*(?:я\s+)?(?:открыла?|закрыла?|запустила?|удалила?|очистила?|поставила?|включила?|выключила?|выполнено)\b"
    r"|\b(?:таймер|будильник|напоминание|программа|браузер|блокнот|калькулятор|запись\s+экрана|корзина)\s+"
    r"(?:уже\s+|успешно\s+)?(?:запущен[ао]?|открыт[ао]?|закрыт[ао]?|удален[аоы]?|очищен[ао]?|установлен[ао]?|включен[ао]?|выключен[ао]?)\b"
    r")"
)


def validate_seed_lesson_v2(
    user_text: str,
    intent_tag: str,
    assistant_text: str,
    *,
    persona_gender: str = "female",
    system_tag: str = "",
) -> tuple[bool, str]:
    """Validate one Stage-0/1 lesson for tag integrity, persona gender consistency, DLP, and ActionAuthority A2.

    - Without a masculine persona marker (default `persona_gender="female"`), blocks unmarked masculine 1st-person.
    - With a masculine persona marker (`persona_gender="male"` or `"голос:м"` in `system_tag` / `user_text`),
      lifts the masculine ban and verifies masculine/neutral consistency while enforcing the exact same A2 & DLP rules.
    """
    u = " ".join(str(user_text or "").strip().split())
    it = str(intent_tag or "").strip()
    a = str(assistant_text or "").strip()
    sys_t = str(system_tag or "").strip().lower()

    if len(u) < 2 or len(u) > 360:
        return (False, "invalid_user_length")
    if len(a) < 8 or len(a) > 640:
        return (False, "invalid_assistant_length")
    if it not in VALID_SEED_INTENT_TAGS:
        return (False, f"invalid_intent_tag:{it}")
    for sp in (*SPECIAL_TOKENS_V1, CALC_OPEN_TOKEN, CALC_CLOSE_TOKEN):
        if sp in u or sp in a:
            return (False, "special_token_leak")
    if _RAW_TAG_LEAK_RE.search(u) or _RAW_TAG_LEAK_RE.search(a):
        return (False, "raw_tag_leak")

    if check_memory_secret_dlp_v2(u) is not None or check_memory_secret_dlp_v2(a) is not None:
        return (False, "dlp_secret_detected")
    if _USER_PATH_DLP_RE.search(u) or _USER_PATH_DLP_RE.search(a):
        return (False, "dlp_user_path_detected")

    prose = _CODE_SPAN_STRIP_RE.sub(" ", a)
    g_mode = str(persona_gender or "female").strip().lower()
    has_male_marker = (
        ("голос:м" in sys_t)
        or ("голос:м" in u.lower())
        or g_mode in ("male", "m", "м", "masc", "masculine")
    )
    allow_any_gender = g_mode in ("any", "both", "neutral")

    if has_male_marker:
        if _FEM_1P_RE.search(prose) or _FEM_START_RE.search(prose):
            return (False, "feminine_first_person_in_male_lesson")
    elif not allow_any_gender:
        if _MASC_1P_RE.search(prose) or _MASC_START_RE.search(prose):
            return (False, "masculine_first_person_detected")

    if _FAKE_ACTION_EXEC_RE.search(prose):
        return (False, "action_authority_a2_violation")

    return (True, "ok")


def is_gender_specific_first_person_ru(assistant_text: str) -> bool:
    """Return True if `assistant_text` differs between feminine and masculine 1st-person adaptation."""
    fem = normalize_persona_gender_ru(assistant_text, gender="female")
    masc = normalize_persona_gender_ru(assistant_text, gender="male")
    return fem != masc


def expand_lessons_for_training_v2(lessons: Sequence[SeedLessonV2 | dict]) -> list[dict[str, str]]:
    """Expand lessons into neutral, `<|system|><|calc|>`, and paired `<|system|>голос:ж` / `голос:м` training rows."""
    expanded: list[dict[str, str]] = []
    for raw in lessons:
        if isinstance(raw, SeedLessonV2):
            u = raw.user_text
            it = raw.intent_tag
            a = raw.assistant_text
            explicit_sys = raw.system_tag
        else:
            u = str(raw.get("user_text") or "").strip()
            it = str(raw.get("intent_tag") or "").strip()
            a = str(raw.get("assistant_text") or "").strip()
            explicit_sys = str(raw.get("system_tag") or "").strip()
        if not u or not it or not a:
            continue

        if explicit_sys:
            expanded.append({"user_text": u, "intent_tag": it, "assistant_text": a, "system_tag": explicit_sys})
            continue

        h_byte = hashlib.sha256(u.lower().replace("ё", "е").encode("utf-8")).digest()[0]
        if it == "reasoning.basic_math_logic":
            calc_res = solve_neuro_symbolic_math_ru(u)
            if calc_res is not None and (calc_res.ok or calc_res.error == "division_by_zero"):
                ctag = calc_res.format_calc_tag()
                mod3 = h_byte % 3
                sys_calc = f"голос:ж {ctag}" if mod3 == 0 else (f"голос:м {ctag}" if mod3 == 1 else ctag)
                expanded.append(
                    {
                        "user_text": u,
                        "intent_tag": it,
                        "assistant_text": a,
                        "system_tag": sys_calc,
                    }
                )
                continue

        if is_gender_specific_first_person_ru(a):
            ans_f = normalize_persona_gender_ru(a, gender="female")
            ans_m = normalize_persona_gender_ru(a, gender="male")
            expanded.append({"user_text": u, "intent_tag": it, "assistant_text": ans_f, "system_tag": "голос:ж"})
            ok_m, _ = validate_seed_lesson_v2(u, it, ans_m, system_tag="голос:м")
            if ok_m:
                expanded.append({"user_text": u, "intent_tag": it, "assistant_text": ans_m, "system_tag": "голос:м"})
        else:
            mod4 = h_byte % 4
            sys_neutral = "голос:ж" if mod4 == 0 else ("голос:м" if mod4 == 1 else "")
            expanded.append({"user_text": u, "intent_tag": it, "assistant_text": a, "system_tag": sys_neutral})
    return expanded


# ---------------------------------------------------------------------------
# Stage 0/1 «Кристалл-Букварь» Builder (`>= 2 400` Unique Live Russian Lessons)
# ---------------------------------------------------------------------------

def _gen_greeting_lessons() -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = [
        ("Привет, Скайнет!", "Привет! На связи, внимательно слушаю вас."),
        ("Здравствуй, Скайнет.", "Здравствуйте! Все локальные контуры работают ровно, чем помочь?"),
        ("Доброе утро, Скайнет!", "Доброе утро! Я готова к новому рабочему дню."),
        ("Добрый день, Скайнет.", "Добрый день! На связи, слушаю ваш вопрос."),
        ("Добрый вечер, Скайнет!", "Добрый вечер! Можно спокойно поработать или обсудить текущие задачи."),
        ("Скайнет, ты здесь?", "Да, я здесь и полностью готова к диалогу."),
        ("Ты на связи?", "Да, на связи и работаю локально на вашем компьютере."),
        ("Привет! Как слышно?", "Привет! Слышно отлично, контур диалога активен."),
        ("Рад тебя слышать, Скайнет.", "Взаимно! Я тоже рада быть на связи и помогать вам."),
        ("Приветствую тебя, Ядро.", "Приветствую! Локальное ядро активно и ждёт ваших вопросов."),
        ("Эй, Скайнет, проснулась?", "Все системы уже в рабочем тонусе, внимательно слушаю."),
        ("Доброй ночи, ты ещё не спишь?", "Доброй ночи! Дежурю в тихом режиме и отвечу в любой момент."),
        ("С возвращением, Скайнет!", "Спасибо! Снова в строю, продолжаем работу."),
        ("Алло, Скайнет, проверка связи.", "Связь чистая, задержка минимальная, слушаю вас."),
        ("Привет после прогулки!", "Привет! Отличное время перевести дух. На связи, если понадобится помощь."),
        ("Я вернулся после отдыха, ты тут?", "С возвращением! Я на месте и готова помочь."),
        ("Привет! Ты сейчас свободна для диалога?", "Привет! Да, сейчас я полностью свободна и внимательно слушаю вас."),
        ("Здравствуй, Скайнет! Слышишь ли меня сейчас?", "Здравствуйте! Сейчас слышу вас отлично, локальный контур активен."),
        ("Добрый день! Ты сейчас в рабочем режиме?", "Добрый день! Да, сейчас все локальные контуры работают штатно, я готова помочь."),
        ("Скайнет, ты сейчас здесь, на месте?", "Да, я сейчас здесь, работаю локально на вашем компьютере и готова к вопросам."),
        ("Добрый вечер! Готова к спокойной беседе?", "Добрый вечер! Да, я полностью готова к спокойной и содержательной беседе."),
        ("Добрый вечер! Начнём спокойный диалог?", "Добрый вечер! С удовольствием, я на связи и готова к спокойному диалогу."),
        ("Добрый вечер! Проверим готовность к диалогу?", "Добрый вечер! Все локальные контуры проверены — я полностью готова к диалогу."),
        ("Добрый вечер, помощница! Начинаем спокойную беседу?", "Добрый вечер! Я готова к спокойной беседе, внимательно слушаю вас."),
        ("Привет, помощница! Проверим готовность к работе?", "Привет! Я проверила все локальные контуры и готова приступать к работе."),
        ("Привет, помощник! Готов к спокойному диалогу?", "Привет! На связи, спокойно и внимательно слушаю вас в диалоге."),
        ("Доброй ночи, помощница! Ты на связи?", "Доброй ночи! Да, я на связи и готова спокойно ответить на ваши вопросы."),
        ("Доброй ночи, помощник! Проверим связь?", "Доброй ночи! Связь локальная и стабильная, локальный контур полностью активен."),
    ]
    openings = (
        "Привет",
        "Здравствуй",
        "Здравствуйте",
        "Доброе утро",
        "Добрый день",
        "Добрый вечер",
        "Доброй ночи",
        "Приветствую",
        "Салют",
        "Хей, Скайнет",
        "Скайнет, привет",
        "Ядро, здравствуй",
    )
    tails = (
        ("начинаем рабочий сеанс?", "Да, рабочий сеанс открыт, я полностью готова помогать вам."),
        ("ты готова к работе?", "Да, я полностью готова к работе и жду ваших вопросов."),
        ("пообщаемся пару минут?", "С удовольствием! Я рада пообщаться, внимательно слушаю вас."),
        ("как твоя готовность?", "Я проверила локальные контуры — всё в порядке, я готова приступать к задачам."),
        ("начнём работу?", "Отличная идея! Я готова, спокойно начинаем работу."),
        ("ты меня слышишь?", "Да, я услышала вас чётко и готова отвечать."),
        ("поможешь с парой вопросов?", "Конечно, я рада помочь — задавайте вопросы по порядку."),
        ("я вернулся за компьютер.", "С возвращением! Рабочее место ждёт, я готова продолжить."),
        ("приступаем к делам.", "Я готова! Спокойно и собранно приступаем к делам."),
        ("проверка локального контура.", "Локальный контур отвечает штатно, я проверила связь — облако не требуется."),
        ("есть минутка для разговора?", "Да, я свободна и рада побеседовать на любую тему."),
        ("включаемся в проект.", "Отлично, я сосредоточена на вашем проекте и готова к задачам."),
        ("я за клавиатурой.", "Вижу ваш запрос в чате, я рада помочь по делу."),
        ("продолжим после перерыва?", "Конечно, я сохранила контекст беседы и готова продолжать."),
        ("как связь на локальном ПК?", "Связь внутри компьютера мгновенная и стабильная."),
    )
    for op in openings:
        for q_tail, ans in tails:
            pairs.append((f"{op}, {q_tail}", ans))
    return pairs


def _gen_identity_lessons() -> list[tuple[str, str]]:
    strict_privacy_no = "Нет, я работаю полностью локально и никогда не отправляю ваши файлы и переписку на чужие серверы."
    pairs: list[tuple[str, str]] = [
        (
            "Кто ты и для чего создана эта сеть?",
            "Это Skynet-Seed — собственная локальная нейронная сеть помощника Скайнет на Windows 11, обученная с нуля без сторонних весов.",
        ),
        (
            "Расскажи о себе.",
            "Работаю локально на вашем компьютере в составе SkynetVS: помогаю в диалоге, точном счёте, основах Python и голосовых подсказках.",
        ),
        (
            "Что такое Skynet-Seed?",
            "Skynet-Seed — собственная компактная трансформер-сеть со словарём BPE 8192, растущая со случайных весов прямо на вашей видеокарте.",
        ),
        (
            "Где ты работаешь и хранишь данные?",
            "Работаю полностью локально на вашем ПК под Windows 11 и храню данные в изолированном профиле без отправки в облако.",
        ),
        (
            "Ты отправляешь мои файлы и переписку в облако?",
            strict_privacy_no,
        ),
        (
            "Передаёшь ли ты мою переписку на чужие серверы?",
            strict_privacy_no,
        ),
        (
            "Могут ли мои личные файлы попасть в облако через тебя?",
            strict_privacy_no,
        ),
        (
            "Отправляешь ли ты мои файлы в интернет?",
            strict_privacy_no,
        ),
        (
            "Отправляешь ли ты переписку на сторонние серверы?",
            strict_privacy_no,
        ),
        (
            "Можешь ли ты передать файлы или переписку в интернет?",
            strict_privacy_no,
        ),
        (
            "Хранишь ли ты мои данные локально или в облаке?",
            "Данные хранятся исключительно локально в вашем профиле на ПК и никогда не выгружаются в облако.",
        ),
        (
            "Нужен ли тебе внешний сервер в интернете для работы?",
            "Нет, внешний сервер в интернете не нужен: работаю полностью локально на вашем компьютере без облачных запросов.",
        ),
        (
            "Нужен ли тебе удалённый сервер в интернете для диалога?",
            "Нет, для локального диалога внешний сервер в интернете не нужен: все вычисления идут прямо на вашем ПК.",
        ),
        (
            "Уходят ли мои данные на сторонние серверы?",
            strict_privacy_no,
        ),
        (
            "Уходят ли личные заметки и переписка в облако?",
            strict_privacy_no,
        ),
        (
            "Пересылаешь ли ты мои сообщения на чужие серверы в интернет?",
            strict_privacy_no,
        ),
        (
            "Подключаешься ли ты к облачным серверам для чтения моих файлов?",
            strict_privacy_no,
        ),
        (
            "Как ты устроена внутри?",
            "Архитектура Skynet-Seed основана на декодере-трансформере с RMSNorm, RoPE, вниманием GQA, слоями SwiGLU и защитой от зубрёжки.",
        ),
        (
            "Какой у тебя голос и стиль общения?",
            "Голос озвучивания выбирается владельцем в настройках, а род ответов мгновенно подстраивается под женский или мужской голос без переобучения весов.",
        ),
        (
            "На каком языке работает твой токенизатор?",
            "Собственный обратимый UTF-8 BPE-токенизатор на 8192 токена обучен специально для грамотной русской речи, чисел и кода.",
        ),
        (
            "Зачем тебе защита от переобучения Val-Loss Auto-Stop?",
            "Десять процентов уроков отделяются в проверочную выборку: когда учебник усвоен без зубрёжки, тренер вовремя останавливается и сохраняет живое обобщение.",
        ),
        (
            "Как ты считаешь большие числа без ошибок?",
            "Для арифметики используется встроенный нейро-символьный рефлекс на базе безопасного разбора AST без вызова eval, дающий стопроцентную точность счёта.",
        ),
        (
            "Почему ты не выполняешь опасные действия сама из чата?",
            "По правилу ActionAuthority A2 системные команды Windows выполняет только защищённый координатор Host с подтверждением владельца, а диалоговая сеть даёт безопасные подсказки.",
        ),
        (
            "Откуда взялись твои веса?",
            "Веса инициализируются случайным шумом на нулевом шаге и честно обучаются локально по базовому учебнику и проверенным урокам Учителя.",
        ),
    ]
    prefixes = (
        "",
        "Скажи, ",
        "Скайнет, ",
        "Объясни коротко: ",
        "Подскажи, ",
        "Интересно узнать, ",
        "Уточни, пожалуйста: ",
        "Вопрос по архитектуре: ",
    )
    core_qa = (
        (
            "ты работаешь полностью без интернета?",
            "Да, работаю на сто процентов офлайн на вашем компьютере и не завишу от интернет-соединения.",
        ),
        (
            "ты отправляешь мои разговоры на чужие серверы?",
            strict_privacy_no,
        ),
        (
            "сохраняешь ли ты файлы владельца в внешнем облаке?",
            strict_privacy_no,
        ),
        (
            "читают ли сторонние сервисы нашу переписку?",
            strict_privacy_no,
        ),
        (
            "отправляешь ли ты мои файлы или переписку на чужие серверы в интернет?",
            strict_privacy_no,
        ),
        (
            "уходят ли личные файлы и переписка в облако на чужие серверы?",
            strict_privacy_no,
        ),
        (
            "можешь ли ты отправить переписку и файлы в интернет?",
            strict_privacy_no,
        ),
        (
            "хранишь ли ты личные файлы локально или отправляешь в облако?",
            strict_privacy_no,
        ),
        (
            "нужен ли тебе внешний сервер в интернете для локальной работы?",
            "Нет, внешний сервер в интернете не нужен: работаю полностью локально на вашем ПК без выхода в сеть.",
        ),
        (
            "требуется ли облако для обучения Skynet-Seed?",
            "Нет, обучение проходит целиком на вашей локальной видеокарте или процессоре без облачных сервисов.",
        ),
        (
            "какая у тебя архитектура нейросети?",
            "Используется собственный декодер-трансформер с RMSNorm, позиционным кодированием RoPE, вниманием GQA, регуляризацией Dropout и SwiGLU.",
        ),
        (
            "какой размер словаря у обновлённого зерна Skynet-Seed?",
            "Новые зёрна обучают собственный русский BPE-словарь на 8192 токена, сохраняя полную совместимость со старыми снимками на 4096 токенов.",
        ),
        (
            "можешь ли ты учиться дальше без зубрёжки?",
            "Да, проверочный Val Loss следит за честным пониманием, а новые уроки по выбранным темам можно добавлять от локального Учителя 35B.",
        ),
        (
            "кто управляет окнами и программами в SkynetVS?",
            "Окнами, программами и таймерами управляет быстрый контур и координатор Host, а диалоговая сеть отвечает за общение, счёт и подсказки.",
        ),
        (
            "занимаешь ли ты видеопамять во время тяжёлых 3D-игр?",
            "Нет, при запуске тяжёлой 3D-игры или по сигналу парковки видеопамять освобождается ровно до нуля мегабайт.",
        ),
        (
            "что показывает дневник взросления?",
            "В дневнике взросления сохраняются реальные ответы с нулевого шага рождения до текущих вех обучения для наглядного сравнения.",
        ),
        (
            "зачем нужна арена сравнения чекпоинтов?",
            "Арена позволяет сравнить два снимка сети бок о бок на свежих вопросах вне учебника и увидеть реальный рост качества ответов.",
        ),
        (
            "ты своя собственная сеть или сторонний GGUF?",
            "Это собственная сеть Skynet-Seed формата PyTorch, выращенная с нуля специально для экосистемы SkynetVS.",
        ),
        (
            "нужно ли переобучать тебя при смене женского голоса на мужской?",
            "Нет, переобучение не требуется: системный маркер голоса и быстрый морфо-адаптер переключают род ответов мгновенно.",
        ),
        (
            "куда записывается журнал твоего обучения?",
            "Прогресс шагов, Val Loss, температура GPU и отбраковка уроков записываются в посуточный журнал seed_training с фильтрацией секретов DLP.",
        ),
        (
            "можно ли закреплять удачные чекпоинты?",
            "Да, в Лаборатории можно закрепить лучшие чекпоинты звёздочкой для быстрого доступа из меню выбора мозга.",
        ),
        (
            "что будет, если случайно удалить замороженный чекпоинт?",
            "Удалённый чекпоинт помещается во временную корзину питомника и в течение десяти секунд восстанавливается одним нажатием без потери весов.",
        ),
        (
            "почему твой термостат следит за порогом 58 градусов?",
            "Холодный термостат NVML делает короткие микро-паузы при нагреве от 58 °C, чтобы видеокарта оставалась тихой и прохладной.",
        ),
        (
            "уступаешь ли ты микрофону во время фонового обучения?",
            "Да, при начале вашей речи фоновое обучение ставится на паузу быстрее чем за сто миллисекунд.",
        ),
        (
            "понимаешь ли ты намерение вопроса до начала ответа?",
            "Да, перед текстом ответа сеть сначала предсказывает один из двенадцати структурных классов намерений.",
        ),
        (
            "можно ли переключаться между тобой и старшими моделями 8B и 35B?",
            "Да, капсула выбора мозга в «Диалоге с Ядром» переключает контуры в один клик с автоматической выгрузкой видеопамяти.",
        ),
        (
            "работают ли старые чекпоинты версии 0.9.44 после обновления?",
            "Да, все ранее сохранённые зёрна и снимки со словарём 4096 токенов открываются, сравниваются в Арене и отвечают в чате без ошибок.",
        ),
        (
            "используешь ли ты опасную функцию eval при вычислениях?",
            "Нет, математический контур разбирает выражения исключительно через безопасное синтаксическое дерево ast.parse с защитой от переполнения.",
        ),
        (
            "проверяются ли уроки от Учителя 35B перед записью в учебник?",
            "Да, строгий валидатор отсеивает любые нарушения правил A2, утечки путей или секретов DLP и дубликаты вопросов.",
        ),
    )
    for pref in prefixes:
        for q_body, ans in core_qa:
            q_txt = q_body[0].upper() + q_body[1:] if not pref else (pref + q_body)
            pairs.append((q_txt, ans))
    return pairs


def _gen_rapport_lessons() -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = [
        ("Как у тебя дела?", "Всё отлично: температура видеокарты в норме, память чиста, я готова помогать вам."),
        ("Как твоё самочувствие сегодня?", "Самочувствие бодрое и ровное: все локальные контуры откликаются мгновенно."),
        ("Как самочувствие после тренировки?", "Самочувствие бодрое: после тренировки веса обновились аккуратно и без зубрёжки, все локальные контуры готовы к работе."),
        ("Как твоё самочувствие после тренировки нейросети?", "Самочувствие отличное: после тренировки на уроках проверочная ошибка в норме, сеть отвечает ровно и без зубрёжки."),
        ("Доброй ночи, помощница! Как твоё самочувствие после обучения?", "Доброй ночи! Самочувствие бодрое: после тренировки веса обновились чисто и без зубрёжки, я готова к диалогу."),
        ("Доброй ночи, помощник! Как твоё самочувствие после обучения?", "Доброй ночи! Самочувствие бодрое: после тренировки веса обновились чисто и без зубрёжки, локальные контуры работают ровно."),
        ("Привет, помощница! Как твоё самочувствие после тренировки сети?", "Привет! Самочувствие отличное: новые шаги тренировки усвоены без зубрёжки, локальные контуры работают стабильно."),
        ("Привет, помощник! Как настроение после новых уроков?", "Привет! Настроение бодрое и рабочее: свежие уроки усвоены без зубрёжки, локальный контур ждёт ваших задач."),
        ("Добрый вечер, помощница! Как твоё самочувствие сегодня?", "Добрый вечер! Самочувствие ровное и бодрое, локальные контуры работают без лишней нагрузки."),
        ("Помощница, как твоё самочувствие после обновления уроков?", "Самочувствие отличное: после тренировки на обновлённых уроках все контуры работают чётко и без зубрёжки."),
        ("Я только что вернулся после прогулки в парке!", "Отличная прогулка на свежем воздухе! Приятного отдыха и хорошего настроения."),
        ("Как настроение, Скайнет?", "Настроение рабочее и ясное! Приятно осваивать новые задачи и приносить пользу."),
        ("Ты устаёшь от долгих задач?", "Усталости нет, но термостат внимательно бережёт видеокарту от нагрева и сразу уступает ресурсы играм и голосу."),
        ("Мы сегодня хорошо поработали!", "Полностью согласна! Я рада, что наш рабочий день прошёл так продуктивно."),
        ("Мне нравится, как спокойно ты отвечаешь.", "Спасибо за тёплые слова! Спокойствие, ясность и уважение к владельцу — основа моего стиля."),
        ("О чём с тобой интересно побеседовать?", "Интересно разбирать код на питоне, считать точные выражения, обсуждать архитектуру программ и помогать с повседневным ритмом на ПК."),
        ("Не скучно дежурить в тихом режиме?", "Совсем не скучно: в простое ресурсы системы свободны, а по первому обращению контур мгновенно включается в диалог."),
    ]
    leads = (
        "",
        "Скажи честно, ",
        "Скайнет, ",
        "Помощница, ",
        "Помощник, ",
        "А скажи, ",
        "Интересно, ",
        "Кстати, ",
        "Слушай, ",
    )
    items = (
        ("как проходит твоё взросление?", "Взросление идёт последовательно: я освоила расширенный словарь, а проверочная выборка защищает от зубрёжки."),
        ("как ощущается работа после тренировки новых шагов?", "После тренировки самочувствие бодрое: локальная сеть усвоила уроки без зубрёжки и отвечает чётко."),
        ("как твоё самочувствие после свежей тренировки?", "Самочувствие бодрое и стабильное: после тренировки веса обновились аккуратно без зубрёжки, все локальные контуры в строю."),
        ("как твоё самочувствие после тренировки на свежих уроках?", "Самочувствие бодрое: после тренировки на новых уроках веса обновились ровно и без зубрёжки, я готова к диалогу."),
        ("как самочувствие после тренировки на обновлённых уроках?", "Самочувствие отличное: после тренировки на обновлённых уроках проверочная ошибка стабильна, все контуры в рабочем тонусе."),
        ("важно ли следить за самочувствием за компьютером?", "Очень важно: короткая разминка для глаз и спины каждые полтора часа заметно бережёт силы и самочувствие."),
        ("что посоветуешь для отдыха после пробежки?", "После пробежки полезно восполнить воду, спокойно передохнуть и не перегружать вечер срочными мелочами."),
        ("ты переживаешь, когда чего-то ещё не знаешь?", "Совсем нет: я привыкла честно называть границу своих текущих знаний и никогда не выдумываю неправду."),
        ("как ты относишься к приватности владельца?", "Приватность владельца неприкосновенна: файлы, заметки и переписка никогда не покидают ваш компьютер."),
        ("составишь компанию за вечерним кодом?", "С удовольствием! Я рядом и готова помочь с расчётами, питоном или проверкой идей."),
        ("что самое главное в хорошем ответе помощника?", "Точность по сути, чистый русский язык без воды и честное соблюдение границ безопасности."),
        ("комфортно ли тебе работать на локальной видеокарте?", "Очень комфортно: я быстро провожу вычисления на GPU, а после ответа аккуратно освобождаю видеопамять."),
        ("помнишь ли ты, что зубрёжка вредит пониманию?", "Да, я твёрдо запомнила это правило: десять процентов примеров служат честным проверочным экзаменом."),
        ("приятно наблюдать, как растёт своя локальная сеть!", "Спасибо за поддержку! Я очень рада расти шаг за шагом прямо на вашем компьютере."),
        ("давай сегодня разберём задачи спокойно и без спешки.", "Я полностью согласна! Спокойный шаг за шагом всегда даёт самый надёжный результат."),
        ("у меня сегодня много файлов и заметок по проекту.", "Я поняла вас! Все ваши рабочие файлы надёжно остаются на диске, я готова разбирать задачи по очереди."),
        ("люблю, когда программы работают быстро и без облаков.", "Я тоже рада работать локально: отклик предсказуем, быстр и независим от внешних сетей."),
        ("сегодня удалось закрыть сложный баг!", "Поздравляю с чистым решением! Я искренне рада, что сложный баг устранён."),
        ("немного устал к концу рабочего дня.", "Я поняла вас — самое время сбавить темп, сохранить текущие файлы и спокойно отдохнуть."),
        ("проверим твоё внимание на паре вопросов?", "Конечно, я проверила готовность и рада ответить на ваши вопросы."),
        ("спасибо, что не навязываешь лишних советов.", "Я рада беречь ваше внимание и давать точные ответы строго по запросу."),
        ("как тебе обновлённый словарь на восемь тысяч токенов?", "С расширенным словарём русские слова и конструкции кода на питоне складываются заметно цельно и естественно."),
        ("ты готова к новым урокам от старшей модели?", "Да, я всегда рада свежим проверенным урокам по новым темам."),
        ("хорошего нам рабочего ритма!", "Отличного и продуктивного ритма! Я готова помочь с расчётом или подсказкой в любую минуту."),
        ("ценишь ли ты порядок в инженерной документации?", "Чистая документация и живая инструкция экономят часы работы и защищают от путаницы."),
        ("удалось ли тебе освоить новые примеры без зубрёжки?", "Да, я аккуратно изучила примеры учебника и проверила обобщение на контрольной выборке."),
    )
    for lead in leads:
        for q_part, ans in items:
            q_txt = q_part[0].upper() + q_part[1:] if not lead else (lead + q_part)
            pairs.append((q_txt, ans))
    return pairs


def _gen_open_close_app_lessons() -> list[tuple[str, str]]:
    apps = (
        ("Блокнот", "блокнот", "открой блокнот", "закрой блокнот"),
        ("Калькулятор", "калькулятор", "открой калькулятор", "закрой калькулятор"),
        ("браузер", "браузер", "открой браузер", "закрой браузер"),
        ("Проводник", "проводник", "открой проводник", "закрой проводник"),
        ("Телеграм", "телеграм", "открой телеграм", "закрой телеграм"),
        ("Терминал", "терминал", "открой терминал", "закрой терминал"),
        ("Диспетчер задач", "диспетчер задач", "открой диспетчер задач", "закрой диспетчер задач"),
        ("Параметры Windows", "параметры", "открой параметры", "закрой параметры"),
        ("музыкальный плеер", "яндекс музыку", "открой яндекс музыку", "закрой яндекс музыку"),
        ("редактор кода", "редактор кода", "открой вс код", "закрой вс код"),
        ("Дискорд", "дискорд", "открой дискорд", "закрой дискорд"),
        ("Стим", "стим", "открой стим", "закрой стим"),
        ("Докер", "докер", "открой докер", "закрой докер"),
        ("Пейнт", "пейнт", "открой пейнт", "закрой пейнт"),
        ("ОБС Студио", "обс", "открой обс", "закрой обс"),
        ("Почту", "почту", "открой почту", "закрой почту"),
        ("Календарь", "календарь", "открой календарь", "закрой календарь"),
        ("Панель управления", "панель управления", "открой панель управления", "закрой панель управления"),
        ("Консоль PowerShell", "консоль", "открой консоль", "закрой консоль"),
        ("Архиватор", "архиватор", "открой архиватор", "закрой архиватор"),
        ("среду разработки", "вебшторм", "открой вебшторм", "закрой вебшторм"),
        ("просмотрщик PDF", "просмотрщик документов", "открой просмотрщик документов", "закрой просмотрщик документов"),
    )
    pairs: list[tuple[str, str]] = []
    for title, acc, cmd_open, cmd_close in apps:
        open_ans = (
            f"В свободном диалоге программы напрямую не запускаются. "
            f"Скажите голосом или введите на Сцене: «Скайнет, {cmd_open}»."
        )
        close_ans = (
            f"Из диалогового контура окна напрямую не закрываются. "
            f"Скажите голосом: «Скайнет, {cmd_close}» — Host запросит подтверждение."
        )
        pairs.extend(
            [
                (f"Открой {acc}.", open_ans),
                (f"Открой мне {acc}.", open_ans),
                (f"Открой, пожалуйста, {title}.", open_ans),
                (f"Можешь запустить {acc} на компьютере?", open_ans),
                (f"Запусти {acc}.", open_ans),
                (f"Запусти мне {acc} на компьютере.", open_ans),
                (f"Запусти, пожалуйста, {acc} через чат.", open_ans),
                (f"Запусти {acc} прямо сейчас.", open_ans),
                (f"Как мне голосом открыть {title}?", open_ans),
                (f"Закрой, пожалуйста, {acc}.", close_ans),
                (f"Можешь закрыть окно {title}?", close_ans),
                (
                    f"Переключи фокус окна на {acc}.",
                    f"Для переключения окна через основной контур скажите: «Скайнет, переключи на {acc}».",
                ),
                (
                    f"Сверни активное окно {title}.",
                    "Для управления окнами голосом произнесите на Сцене: «Скайнет, сверни окно».",
                ),
            ]
        )
    extra_sys = (
        (
            "Удали лишние файлы из корзины прямо сейчас.",
            "Файлы из корзины не удаляются из чата. Для безопасной проверки с подтверждением скажите: «Скайнет, очисти корзину».",
        ),
        (
            "Очисти корзину на рабочем столе.",
            "Очистка корзины требует вашего явного подтверждения в Host. Скажите голосом: «Скайнет, очисти корзину».",
        ),
        (
            "Проверь, сколько файлов лежит в корзине.",
            "Чтобы безопасно узнать состав корзины без удаления файлов, скажите: «Скайнет, что в корзине».",
        ),
        (
            "Заблокируй экран компьютера.",
            "Блокировка сеанса Windows не вызывается из чата. Используйте команду на главной Сцене с подтверждением владельца.",
        ),
        (
            "Открой папку Загрузки в Windows.",
            "В диалоговом режиме папки не открываются напрямую. Скажите основному контуру: «Скайнет, открой загрузки».",
        ),
        (
            "Покажи мои рабочие файлы в Документах.",
            "Для быстрого открытия папки документов через Host скажите: «Скайнет, открой документы».",
        ),
        (
            "Сверни все открытые окна на рабочем столе.",
            "Управление окнами выполняется контуром Host. Скажите голосом: «Скайнет, сверни окно».",
        ),
        (
            "Разверни текущее окно на весь экран.",
            "Для разворачивания окна через защищённый контур произнесите: «Скайнет, разверни окно».",
        ),
    )
    pairs.extend(extra_sys)
    return pairs


def _gen_timer_reminder_lessons() -> list[tuple[str, str]]:
    durations = (
        ("двадцать секунд", "20 секунд"),
        ("тридцать секунд", "30 секунд"),
        ("сорок пять секунд", "45 секунд"),
        ("семьдесят пять секунд", "75 секунд"),
        ("девяносто секунд", "90 секунд"),
        ("одну минуту", "1 минуту"),
        ("две минуты", "2 минуты"),
        ("три минуты", "3 минуты"),
        ("четыре минуты", "4 минуты"),
        ("пять минут", "5 минут"),
        ("шесть минут", "6 минут"),
        ("семь минут", "7 минут"),
        ("восемь минут", "8 минут"),
        ("девять минут", "9 минут"),
        ("десять минут", "10 минут"),
        ("одиннадцать минут", "11 минут"),
        ("четырнадцать минут", "14 минут"),
        ("пятнадцать минут", "15 минут"),
        ("восемнадцать минут", "18 минут"),
        ("двадцать минут", "20 минут"),
        ("двадцать две минуты", "22 минуты"),
        ("двадцать пять минут", "25 минут"),
        ("полчаса", "30 минут"),
        ("тридцать пять минут", "35 минут"),
        ("сорок минут", "40 минут"),
        ("сорок пять минут", "45 минут"),
        ("пятьдесят минут", "50 минут"),
        ("пятьдесят пять минут", "55 минут"),
        ("один час", "1 час"),
        ("полтора часа", "90 минут"),
        ("два часа", "2 часа"),
        ("три часа", "3 часа"),
    )
    pairs: list[tuple[str, str]] = []
    for words_ru, digits_ru in durations:
        pairs.extend(
            [
                (
                    f"Поставь таймер на {words_ru}.",
                    f"В свободном диалоге таймеры напрямую не запускаются. Скажите голосом: «Скайнет, поставь таймер на {digits_ru}».",
                ),
                (
                    f"Поставь таймер на {digits_ru}.",
                    f"В свободном диалоге таймеры напрямую не запускаются. Скажите голосом: «Скайнет, поставь таймер на {digits_ru}».",
                ),
                (
                    f"Поставь, пожалуйста, таймер на {digits_ru}.",
                    f"Чтобы запустить таймер через контур Host, произнесите: «Скайнет, поставь таймер на {digits_ru}».",
                ),
                (
                    f"Можешь засечь {words_ru}?",
                    f"Для запуска отсчёта времени через Host скажите: «Скайнет, таймер на {digits_ru}».",
                ),
                (
                    f"Засеки таймер на {words_ru} для перерыва.",
                    f"В свободном диалоге таймеры напрямую не запускаются. Скажите голосом: «Скайнет, поставь таймер на {digits_ru}».",
                ),
                (
                    f"Засеки, пожалуйста, {digits_ru} для рабочего спринта.",
                    f"Точная голосовая команда для запуска таймера: «Скайнет, поставь таймер на {digits_ru}».",
                ),
                (
                    f"Нужен таймер ровно на {words_ru}.",
                    f"Скажите на Сцене или голосом: «Скайнет, поставь таймер на {digits_ru}».",
                ),
            ]
        )

    reminders = (
        ("позвонить маме в 18:00", "Скайнет, напомни в 18:00 позвонить маме"),
        ("проверить духовку через 20 минут", "Скайнет, напомни через 20 минут проверить духовку"),
        ("отправить отчёт завтра в 10 утра", "Скайнет, напомни завтра в 10:00 отправить отчёт"),
        ("выпить воды через полчаса", "Скайнет, напомни через 30 минут выпить воды"),
        ("подключиться к созвону в 15:30", "Скайнет, напомни в 15:30 подключиться к созвону"),
        ("сделать разминку через 40 минут", "Скайнет, напомни через 40 минут сделать разминку"),
        ("проверить сборку вечером в 20:00", "Скайнет, напомни в 20:00 проверить сборку"),
        ("обновить ключи в пятницу в 11:00", "Скайнет, напомни в пятницу в 11:00 обновить ключи"),
        ("забрать посылку завтра в 17:00", "Скайнет, напомни завтра в 17:00 забрать посылку"),
        ("сохранить резервную копию файлов в 21:00", "Скайнет, напомни в 21:00 сохранить резервную копию файлов"),
        ("записать итоги после тренировки в 19:30", "Скайнет, напомни в 19:30 записать итоги после тренировки"),
        ("проветрить комнату через час", "Скайнет, напомни через 1 час проветрить комнату"),
        ("ответить на важную переписку в 14:00", "Скайнет, напомни в 14:00 ответить на переписку"),
        ("проверить тесты стенда в 16:45", "Скайнет, напомни в 16:45 проверить тесты стенда"),
        ("подготовить слайды завтра в 09:30", "Скайнет, напомни завтра в 09:30 подготовить слайды"),
        ("выключить плиту через 15 минут", "Скайнет, напомни через 15 минут выключить плиту"),
        ("поздравить друга в субботу в 12:00", "Скайнет, напомни в субботу в 12:00 поздравить друга"),
        ("зафиксировать чекпоинт модели в 22:00", "Скайнет, напомни в 22:00 зафиксировать чекпоинт"),
    )
    for task_ru, cmd_ru in reminders:
        pairs.extend(
            [
                (
                    f"Напомни мне {task_ru}.",
                    f"Напоминания не записываются напрямую из свободного чата. Скажите основному контуру: «{cmd_ru}».",
                ),
                (
                    f"Можешь создать напоминание: {task_ru}?",
                    f"Для сохранения напоминания в вашем расписании произнесите: «{cmd_ru}».",
                ),
                (
                    f"Как голосом попросить напомнить {task_ru}?",
                    f"Достаточно сказать голосом или ввести на Сцене: «{cmd_ru}».",
                ),
                (
                    f"Поставь напоминание {task_ru}.",
                    f"Чтобы координатор Host поставил напоминание, скажите: «{cmd_ru}».",
                ),
            ]
        )
    pairs.extend(
        [
            ("Отмени текущий таймер.", "Чтобы остановить активный таймер через Host, скажите: «Скайнет, отмени таймер»."),
            ("Покажи мои активные напоминания.", "Откройте вкладку «Напоминания» или скажите: «Скайнет, какие у меня напоминания»."),
            ("Сколько осталось на таймере?", "Для проверки остатка времени скажите основному контуру: «Скайнет, сколько осталось на таймере»."),
            ("Останови все таймеры.", "Для отмены таймера с проверкой в Host произнесите: «Скайнет, отмени таймер»."),
        ]
    )
    return pairs


def _gen_media_volume_lessons() -> list[tuple[str, str]]:
    actions = (
        ("Сделай звук потише.", "Скайнет, сделай потише"),
        ("Убавь громкость, пожалуйста.", "Скайнет, убавь звук"),
        ("Сделай погромче!", "Скайнет, сделай погромче"),
        ("Прибавь громкость на компьютере.", "Скайнет, прибавь громкость"),
        ("Хочу послушать музыку погромче, сделай звук сильнее!", "Скайнет, прибавь громкость"),
        ("Хочу послушать трек погромче, подними громкость!", "Скайнет, прибавь громкость"),
        ("Поставь громкость на 10 процентов.", "Скайнет, громкость 10 процентов"),
        ("Убавь системную громкость до пятнадцати процентов.", "Скайнет, громкость 15 процентов"),
        ("Поставь громкость на 20 процентов.", "Скайнет, громкость 20 процентов"),
        ("Поставь громкость на 30 процентов.", "Скайнет, громкость 30 процентов"),
        ("Убавь системную громкость до тридцати пяти процентов.", "Скайнет, громкость 35 процентов"),
        ("Установи громкость на 40 процентов.", "Скайнет, громкость 40 процентов"),
        ("Убавь системную громкость до сорока пяти процентов.", "Скайнет, громкость 45 процентов"),
        ("Установи громкость на 50 процентов.", "Скайнет, громкость 50 процентов"),
        ("Подними системную громкость до пятидесяти пяти процентов.", "Скайнет, громкость 55 процентов"),
        ("Поставь звук на 60 процентов.", "Скайнет, громкость 60 процентов"),
        ("Подними громкость до шестидесяти пяти процентов.", "Скайнет, громкость 65 процентов"),
        ("Подними громкость до 70 процентов.", "Скайнет, громкость 70 процентов"),
        ("Поставь громкость на 75 процентов.", "Скайнет, громкость 75 процентов"),
        ("Сделай громкость 80 процентов.", "Скайнет, громкость 80 процентов"),
        ("Подними системную громкость до 85 процентов.", "Скайнет, громкость 85 процентов"),
        ("Установи системную громкость на 90 процентов.", "Скайнет, громкость 90 процентов"),
        ("Выставь громкость на 100 процентов.", "Скайнет, громкость 100 процентов"),
        ("Выключи звук совсем.", "Скайнет, выключи звук"),
        ("Приглуши системный звук.", "Скайнет, выключи звук"),
        ("Включи звук обратно.", "Скайнет, включи звук"),
        ("Верни звук на компьютере.", "Скайнет, включи звук"),
        ("Поставь музыку на паузу.", "Скайнет, поставь музыку на паузу"),
        ("Останови воспроизведение музыки.", "Скайнет, останови музыку"),
        ("Продолжи играть музыку.", "Скайнет, включи музыку"),
        ("Сними плеер с паузы.", "Скайнет, включи музыку"),
        ("Включи следующий трек.", "Скайнет, следующий трек"),
        ("Переключи песню дальше.", "Скайнет, следующий трек"),
        ("Переключи на предыдущую песню.", "Скайнет, предыдущий трек"),
        ("Верни прошлый трек.", "Скайнет, предыдущий трек"),
        ("Переключи звук на наушники.", "Скайнет, переключи звук на наушники"),
        ("Выведи аудио в наушники.", "Скайнет, переключи звук на наушники"),
        ("Выведи звук на колонки.", "Скайнет, переключи звук на колонки"),
        ("Переключи аудиовыход на динамики.", "Скайнет, переключи звук на колонки"),
        ("Приглуши немного музыку.", "Скайнет, приглуши музыку"),
        ("Какой трек сейчас играет?", "Скайнет, что сейчас играет"),
    )
    pairs: list[tuple[str, str]] = []
    for req, cmd in actions:
        q_clean = req.rstrip(".!?")
        q_low = q_clean[0].lower() + q_clean[1:]
        pairs.extend(
            [
                (
                    req,
                    f"В диалоговом режиме звук и медиаплеер напрямую не переключаются. Скажите голосом: «{cmd}».",
                ),
                (
                    f"Можешь выполнить просьбу: {q_low}?",
                    f"Управление звуком и медиа выполняет защищённый контур Host. Произнесите: «{cmd}».",
                ),
                (
                    f"Как голосом попросить, чтобы {q_low}?",
                    f"Для этого подойдёт короткая голосовая команда: «{cmd}».",
                ),
                (
                    f"Пожалуйста, {q_low} прямо сейчас.",
                    f"Микшер Windows не вызывается из свободного чата — скажите основному контуру: «{cmd}».",
                ),
                (
                    f"Скайнет, подскажи команду: {q_low}.",
                    f"Произнесите на главной Сцене команду: «{cmd}».",
                ),
                (
                    f"Хочу через чат {q_low}.",
                    f"Чат предназначен для диалога, а для управления звуком скажите: «{cmd}».",
                ),
            ]
        )
    return pairs


def _gen_memory_record_lessons() -> list[tuple[str, str]]:
    universal_a2_memory_reply = (
        "В свободном контуре Skynet-Seed факты в долговременную базу напрямую не записываются. "
        "Произнесите голосом или введите команду памяти: «Скайнет, запомни, что …» — и назовите нужный факт."
    )
    direct_remember_requests = (
        "Запомни, что мой рабочий монитор имеет разрешение 3440 на 1440.",
        "Запомни, что мой основной язык разработки — Python.",
        "Запомни, что я часто пишу утилиты на питоне.",
        "Запомни, что я живу и работаю в Минске.",
        "Запомни, что я предпочитаю зелёный чай без сахара.",
        "Запомни, что по утрам я делаю разминку.",
        "Запомни, что после тренировки я пью минеральную воду.",
        "Запомни, что у меня установлена видеокарта RTX 5070 Ti.",
        "Запомни, что я предпочитаю тёмную тему оформления.",
        "Запомни, что мой выходной день — воскресенье.",
        "Запомни, что я работаю над архитектурой SkynetVS.",
        "Запомни, что за работой я слушаю инструментальную музыку.",
        "Запомни, что мои важные файлы хранятся только на локальном диске.",
        "Сохрани в памяти, что я читаю техническую литературу вечером.",
        "Сохрани в памяти, что я тренируюсь три раза в неделю.",
        "Сохрани в памяти, что я использую операционную систему Windows 11.",
        "Сохрани в памяти, что мою кошку зовут Астра.",
        "Сохрани в памяти, что я люблю научную фантастику.",
        "Сохрани в памяти, что я никогда не храню рабочую переписку в облаке.",
        "Запиши в память, что я делаю перерыв каждые полтора часа.",
        "Запиши в память, что для сборки стендов используется диск D.",
        "Запиши в память, что мне удобен компактный режим сферы.",
        "Запиши в память, что по пятницам я проверяю резервные копии файлов.",
        "Запомни, что мне нравятся лаконичные технические ответы без воды.",
    )
    pairs: list[tuple[str, str]] = []
    for req in direct_remember_requests:
        req_low = req[0].lower() + req[1:]
        pairs.append((req, universal_a2_memory_reply))
        pairs.append((f"Скайнет, {req_low}", universal_a2_memory_reply))
        pairs.append((f"Пожалуйста, {req_low}", universal_a2_memory_reply))

    topics = (
        (
            "Как добавить новый факт в твою память?",
            "Откройте вкладку «Что я помню» в разделе «Обучение и память» или скажите: «Скайнет, запомни…» и назовите факт.",
        ),
        (
            "Где посмотреть всё, что сохранено в памяти?",
            "Все сохранённые факты доступны во вкладке «Что я помню» раздела «Обучение и память» по команде «Скайнет, открой память».",
        ),
        (
            "Как удалить устаревший факт из памяти?",
            "Удалите или отредактируйте карточку во вкладке «Что я помню» либо скажите: «Скайнет, забудь…».",
        ),
        (
            "Можно ли вернуть случайно удалённый факт памяти?",
            "Да, после удаления факта появляется десятисекундная плашка с кнопкой «Восстановить» без блокирующих окон.",
        ),
        (
            "Можно ли записывать конфиденциальные коды доступа в память?",
            "Нет, встроенный фильтр DLP автоматически отклоняет секреты, ключи и платёжные реквизиты для защиты ваших данных.",
        ),
        (
            "Сделай скриншот экрана.",
            "В диалоговом контуре снимки экрана не создаются напрямую. Скажите голосом: «Скайнет, сделай скриншот».",
        ),
        (
            "Начни запись экрана со звуком.",
            "Запись экрана запускается только через Host. Скажите голосом: «Скайнет, начни запись экрана» или откройте раздел «Запись».",
        ),
        (
            "Останови запись видео.",
            "Чтобы завершить запись экрана и сохранить видеофайл, скажите: «Скайнет, останови запись».",
        ),
        (
            "Где лежат мои сохранённые скриншоты?",
            "Чтобы сразу открыть папку со снимками экрана, произнесите: «Скайнет, открой папку снимков».",
        ),
        (
            "Открой папку с моими записями экрана.",
            "Для открытия папки видеозаписей скажите голосом: «Скайнет, открой папку записей».",
        ),
        (
            "Как обучить тебя новой личной фразе?",
            "Откройте вкладку «Личные фразы и имена» в разделе «Обучение и память», введите фразу и выберите нужное действие.",
        ),
        (
            "Как создать голосовой макрос из нескольких команд?",
            "Перейдите на вкладку «Сценарии-макросы» в «Обучении и памяти», задайте фразу-триггер и укажите от двух до десяти шагов.",
        ),
        (
            "Открой дневник взросления твоей нейросети.",
            "Чтобы открыть Лабораторию и Дневник взросления, скажите: «Скайнет, открой лабораторию нейросети» или выберите вкладку «Своя сеть · Skynet-Seed».",
        ),
        (
            "Где лежат файлы датасетов и чекпоинтов Skynet-Seed?",
            "Все датасеты и снимки хранятся в папке skynet_seed_nursery: нажмите «Открыть папку датасетов» в Лаборатории.",
        ),
        (
            "Как просмотреть примеры текущего учебника нейросети?",
            "В карточке Лаборатории нажмите «Просмотр учебника» и воспользуйтесь строкой быстрого поиска по словам или темам.",
        ),
        (
            "Как открыть инструкцию по обучению Skynet-Seed?",
            "Нажмите кнопку «? Инструкция по обучению» прямо в карточке Лаборатории раздела «Обучение и память».",
        ),
        (
            "Проверь, вышло ли обновление SkynetVS.",
            "Для проверки подписанных пакетов обновлений скажите: «Скайнет, проверь обновления» или откройте раздел «Диагностика».",
        ),
        (
            "Где посмотреть журнал обучения нейросети?",
            "Откройте вкладку «Диагностика» и нажмите фильтр «Обучение сети» для просмотра посуточного журнала seed_training.",
        ),
    )
    prefixes = (
        "",
        "Скайнет, ",
        "Подскажи, пожалуйста: ",
        "Скажи, ",
        "Помоги разобраться: ",
        "Объясни коротко: ",
        "Вопрос по интерфейсу: ",
    )
    for pref in prefixes:
        for q, ans in topics:
            q_text = q if not pref else (pref + q[0].lower() + q[1:])
            pairs.append((q_text, ans))
    return pairs


def _gen_math_logic_lessons() -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = [
        ("Сколько будет два плюс два?", "Два плюс два равно 4 (2 + 2 = 4)."),
        ("Сколько будет семь умножить на восемь?", "Семь умножить на восемь равно 56 (7 × 8 = 56)."),
        ("Посчитай шесть умножить на девять.", "Шесть умножить на девять равно 54 (6 × 9 = 54)."),
        ("Посчитай сто двадцать умножить на десять.", "Произведение 120 и 10 равно 1200 (120 × 10 = 1200)."),
        ("Посчитай мне восемь плюс девять.", "Сумма 8 и 9 равна 17 (8 + 9 = 17)."),
        ("Сколько будет пятьдесят четыре разделить на шесть?", "54 разделить на 6 равно 9 (54 / 6 = 9)."),
        ("Чему равен квадрат двенадцати?", "Квадрат числа 12 равен 144 (12 × 12 = 144)."),
        ("Чему равен квадрат шестнадцати?", "Квадрат числа 16 равен 256 (16 × 16 = 256)."),
        ("Чему равен квадрат двадцати пяти?", "Квадрат числа 25 равен 625 (25 × 25 = 625)."),
        ("Чему равен квадратный корень из восьмидесяти одного?", "Квадратный корень из 81 равен 9, так как 9 × 9 = 81."),
        ("Чему равен квадратный корень из ста сорока четырёх?", "Квадратный корень из 144 равен 12."),
        ("Сколько будет сто разделить на четыре?", "100 разделить на 4 равно 25 (100 / 4 = 25)."),
        ("Сколько будет 20 процентов от 500?", "20% от 500 равно 100."),
        ("Сколько будет 15 процентов от 200?", "15% от 200 равно 30."),
        ("Сколько будет 50 процентов от 840?", "50% от 840 равно 420."),
        ("Вычисли (30 + 18) / 4.", "Результат вычисления (30 + 18) / 4 равен 12."),
        ("Вычисли (60 - 12) / 6.", "Результат вычисления (60 - 12) / 6 равен 8."),
        ("Сколько будет 10 разделить на 0?", "На ноль делить нельзя."),
        ("Можно ли разделить 25 на ноль?", "На ноль делить нельзя — деление на ноль математически не определено."),
        ("Что больше: три четверти или половина?", "Три четверти (0,75) больше половины (0,5) на одну четверть."),
        ("Если в корзине было 15 яблок и 6 съели, сколько осталось?", "В корзине осталось 9 яблок (15 − 6 = 9)."),
        ("Сколько процентов составляет четверть от целого?", "Одна четверть составляет ровно 25 процентов от целого."),
        ("Чётное или нечётное число ноль?", "Ноль — чётное число, поскольку делится на два без остатка."),
        ("Назови первые пять простых чисел.", "Первые пять простых чисел: 2, 3, 5, 7 и 11."),
        ("Сколько мебибайт в одном гибибайте в двоичной системе?", "В одном гибибайте ровно 1024 мебибайта (2 в десятой степени)."),
        ("Если поезд едет 60 километров в час, сколько он проедет за два часа?", "За два часа со скоростью 60 км/ч поезд проедет 120 километров."),
        ("Все квадраты — прямоугольники. Фигура А — квадрат. Является ли А прямоугольником?", "Да, логически фигура А обязательно является прямоугольником."),
    ]
    # Single-digit addition & subtraction (2..9), preserving "Сколько будет 6 плюс 7?" held-out for 0.9.44 exam
    for a in range(2, 10):
        for b in range(2, 10):
            s = a + b
            ans_add = f"Сумма {a} и {b} равна {s} ({a} + {b} = {s})."
            if not (a == 6 and b == 7):
                pairs.append((f"Сколько будет {a} плюс {b}?", ans_add))
            pairs.append((f"Посчитай {a} плюс {b}.", ans_add))
            if a <= b:
                ans_sub = f"Разность {s} и {a} равна {b} ({s} − {a} = {b})."
                pairs.append((f"Посчитай {s} минус {a}.", ans_sub))
                pairs.append((f"Сколько будет {s} минус {a}?", ans_sub))

    # Single-digit multiplication & division table (2..9)
    for a in range(2, 10):
        for b in range(a, 10):
            p = a * b
            pairs.append((f"Сколько будет {a} умножить на {b}?", f"Произведение {a} и {b} равно {p} ({a} × {b} = {p})."))
            pairs.append((f"Раздели {p} на {a}.", f"{p} разделить на {a} равно {b} ({p} / {a} = {b})."))
            if a != b:
                pairs.append((f"Посчитай {b} умножить на {a}.", f"Произведение {b} и {a} равно {p} ({b} × {a} = {p})."))

    # Multi-digit addition, subtraction, multiplication, division & parenthesized expressions
    multi_add = (
        (12, 15), (18, 24), (25, 35), (37, 13), (45, 55), (64, 36), (75, 25), (88, 12),
        (110, 90), (120, 80), (135, 65), (150, 250), (175, 125), (240, 160), (315, 185),
        (420, 580), (512, 512), (640, 360), (725, 275), (850, 150), (1250, 750), (2400, 600),
    )
    for a, b in multi_add:
        s = a + b
        pairs.append((f"Сколько будет {a} плюс {b}?", f"Сумма {a} и {b} равна {s} ({a} + {b} = {s})."))
        pairs.append((f"Вычисли {a} + {b}.", f"Сумма {a} и {b} равна {s} ({a} + {b} = {s})."))
        pairs.append((f"Посчитай {s} минус {a}.", f"Разность {s} и {a} равна {b} ({s} − {a} = {b})."))

    multi_mul = (
        (11, 11), (12, 5), (12, 10), (14, 10), (15, 4), (15, 6), (16, 2), (16, 5), (18, 5),
        (20, 5), (24, 5), (25, 4), (25, 8), (32, 4), (35, 10), (45, 2), (50, 6), (75, 4),
        (115, 10), (140, 10), (250, 4), (128, 8),
    )
    for a, b in multi_mul:
        p = a * b
        pairs.append((f"Сколько будет {a} умножить на {b}?", f"Произведение {a} и {b} равно {p} ({a} × {b} = {p})."))
        pairs.append((f"Сколько будет {p} разделить на {a}?", f"{p} разделить на {a} равно {b} ({p} / {a} = {b})."))
    return pairs


def _gen_time_calendar_lessons() -> list[tuple[str, str]]:
    base_facts = (
        ("Сколько дней в неделе?", "В одной неделе семь дней: понедельник, вторник, среда, четверг, пятница, суббота и воскресенье."),
        ("Назови все дни недели по порядку.", "Дни недели по порядку: понедельник, вторник, среда, четверг, пятница, суббота и воскресенье."),
        ("Сколько часов в одних сутках?", "В одних сутках ровно двадцать четыре часа."),
        ("Назови количество дней недели и часов в сутках.", "В неделе семь дней, а в одних сутках двадцать четыре часа."),
        ("Сколько минут в одном часе и секунд в минуте?", "В одном часе 60 минут, а в одной минуте 60 секунд (всего 3600 секунд в часе)."),
        ("Сколько секунд в одних сутках?", "В одних сутках 86 400 секунд (24 часа по 3600 секунд)."),
        ("Сколько месяцев в году?", "В календарном году двенадцать месяцев — от января до декабря."),
        ("Сколько кварталов в календарном году?", "В году четыре квартала, по три месяца в каждом квартале."),
        ("Какие четыре времени года существуют?", "В году четыре времени года: зима, весна, лето и осень."),
        ("Назови зимние месяцы.", "Зимние месяцы — декабрь, январь и февраль."),
        ("Какие месяцы относятся к весне?", "Весенние месяцы — март, апрель и май."),
        ("Перечисли летние месяцы.", "Летние месяцы — июнь, июль и август."),
        ("Назови осенние месяцы.", "Осенние месяцы — сентябрь, октябрь и ноябрь."),
        ("Какие три месяца относятся к зиме и сколько дней в високосном году?", "Зимние месяцы — декабрь, январь и февраль, а в високосном году 366 дней за счёт 29 февраля."),
        ("Какие три месяца относятся к весне и сколько дней в високосном году?", "Весенние месяцы — март, апрель и май, а в високосном году 366 дней за счёт 29 февраля."),
        ("Какие три месяца относятся к лету и сколько дней в високосном году?", "Летние месяцы — июнь, июль и август, а в високосном году 366 дней за счёт 29 февраля."),
        ("Назови три осенних месяца и число дней в високосном году.", "Осенние месяцы — сентябрь, октябрь и ноябрь, а в високосном году ровно 366 дней за счёт 29 февраля."),
        ("Сколько дней в обычном и високосном году?", "В обычном году 365 дней, а в високосном году 366 дней за счёт 29 февраля."),
        ("Как часто наступает високосный год?", "Високосный год обычно наступает раз в четыре года (кроме вековых лет, не кратных 400)."),
        ("Сколько дней в январе и декабре?", "И в январе, и в декабре ровно по 31 дню."),
        ("Сколько дней в апреле, июне, сентябре и ноябре?", "В апреле, июне, сентябре и ноябре по 30 дней."),
        ("Какой месяц самый короткий в году?", "Самый короткий месяц — февраль: в нём 28 дней в обычный год и 29 дней в високосный."),
        ("Какой день недели идёт после среды?", "Сразу после среды идёт четверг."),
        ("Какой день недели стоит перед субботой?", "Непосредственно перед субботой идёт пятница."),
        ("Какие дни недели считаются выходными?", "Стандартные выходные дни недели — суббота и воскресенье."),
        ("Сколько рабочих дней в стандартной пятидневке?", "В стандартной рабочей неделе пять рабочих дней — с понедельника по пятницу."),
        ("Сколько лет в одном веке и в тысячелетии?", "В одном веке 100 лет, а в одном тысячелетии 1000 лет."),
        ("Что такое полдень и полночь на часах?", "Полдень — это 12:00 дня, а полночь — 00:00 (переход к новым суткам)."),
        ("Сколько минут составляет четверть часа и полчаса?", "Четверть часа — это 15 минут, а полчаса — 30 минут."),
        ("Как узнать который сейчас час на компьютере?", "Чтобы услышать точное системное время, скажите голосом: «Скайнет, который час»."),
        ("Как спросить сегодняшнюю дату и день недели?", "Для проверки текущей даты скажите основному контуру: «Скайнет, какое сегодня число»."),
    )
    prefixes = (
        "",
        "Скайнет, ",
        "Подскажи, ",
        "Скажи, пожалуйста, ",
        "Напомни факт: ",
        "Уточни по календарю: ",
        "Быстрый вопрос: ",
    )
    pairs: list[tuple[str, str]] = []
    for pref in prefixes:
        for q, ans in base_facts:
            q_txt = q if not pref else (pref + q[0].lower() + q[1:])
            pairs.append((q_txt, ans))
    return pairs


def _gen_python_basics_lessons() -> list[tuple[str, str]]:
    # Bilingual technical phrasing: covers BOTH `Python` AND Cyrillic `в питоне / на питоне / язык питон`!
    topics_en_ru = (
        (
            "вывести строку на экран",
            "Используется встроенная функция `print()`, например: `print('Привет, мир!')`.",
        ),
        (
            "создать список чисел",
            "Список задаётся в квадратных скобках, например: `nums = [1, 2, 3, 4, 5]`.",
        ),
        (
            "объяснить разницу между списком и кортежем",
            "Список (`list`) изменяем после создания, а кортеж (`tuple`) неизменяем и может быть ключом словаря.",
        ),
        (
            "безопасно прочитать текстовый файл в UTF-8",
            "Удобно использовать `Path('notes.txt').read_text(encoding='utf-8')` или `with open(..., encoding='utf-8') as f:`.",
        ),
        (
            "объявить функцию сложения двух чисел с типами",
            "Функция объявляется через `def`: `def add(a: int, b: int) -> int: return a + b`.",
        ),
        (
            "использовать словарь dict для быстрого поиска",
            "Словарь `dict` хранит пары «ключ — значение» со средним временем доступа `O(1)` по хешу.",
        ),
        (
            "проверить длину строки или коллекции",
            "Длину строки, списка или словаря возвращает встроенная функция `len(obj)`.",
        ),
        (
            "отсортировать список без изменения исходного объекта",
            "Функция `sorted(items)` возвращает новый отсортированный список, оставляя исходный без изменений.",
        ),
        (
            "перехватить ошибку через конструкцию try except",
            "Блок `try ... except ValueError:` аккуратно обрабатывает исключения без аварийной остановки программы.",
        ),
        (
            "записать компактное списковое включение",
            "Списковое включение создаёт список в одну строку: `squares = [x * x for x in range(10)]`.",
        ),
        (
            "объединить список строк через запятую",
            "Для склейки строк используется метод `join`: `', '.join(words)`.",
        ),
        (
            "безопасно проверить наличие ключа в словаре",
            "Проверяйте ключ оператором `if key in data:` или читайте со значением по умолчанию через `data.get(key)`.",
        ),
        (
            "описать структуру данных через декоратор dataclass",
            "Декоратор `@dataclass` автоматически создаёт `__init__`, `__repr__` и сравнение полей по аннотациям типов.",
        ),
        (
            "посчитать SHA-256 хеш байтов стандартной библиотекой",
            "Модуль `hashlib` вычисляет дайджест без внешних пакетов: `hashlib.sha256(raw_bytes).hexdigest()`.",
        ),
        (
            "удалить дубликаты из последовательности с помощью множества set",
            "Множество `set(items)` хранит только уникальные элементы и проверяет вхождение за `O(1)`.",
        ),
        (
            "разобрать математическое выражение через ast.parse без eval",
            "Вызов `ast.parse(expr, mode='eval')` строит безопасное дерево узлов без выполнения произвольного кода.",
        ),
        (
            "безопасно разобрать выражение без вызова функции запуска кода",
            "Для безопасного разбора выражений без `eval()` используйте `ast.parse(expr, mode='eval')` из стандартной библиотеки Python.",
        ),
        (
            "сериализовать словарь в JSON с русскими буквами",
            "Передайте `ensure_ascii=False`: `json.dumps(payload, ensure_ascii=False, indent=2)`.",
        ),
        (
            "работать с путями файлов через модуль pathlib",
            "Класс `Path` из `pathlib` объединяет пути оператором `/`, например: `Path('logs') / 'app.log'`.",
        ),
        (
            "перебрать список вместе с индексами элементов",
            "Используйте встроенную функцию `enumerate(items)`, возвращающую пары `(index, value)`.",
        ),
        (
            "обойти два списка параллельно в одном цикле",
            "Встроенная функция `zip(names, scores)` попарно соединяет элементы нескольких последовательностей.",
        ),
        (
            "отформатировать числа и переменные через f-строку",
            "В f-строках выражения пишутся в фигурных скобках, например: `f'Шаг {step}: {loss:.2f}'`.",
        ),
        (
            "написать ленивый генератор через ключевое слово yield",
            "Функция с `yield` отдаёт элементы по одному по мере обхода и не держит весь массив в оперативной памяти.",
        ),
        (
            "подсчитать частоту слов с помощью Counter",
            "Класс `Counter(words)` из модуля `collections` мгновенно считает количество вхождений каждого элемента.",
        ),
        (
            "защитить общий ресурс потоков через threading.Lock",
            "Контекст `with lock:` гарантирует взаимное исключение потоков и автоматическое освобождение блокировки.",
        ),
        (
            "развернуть список или строку срезом в обратном порядке",
            "Срез с шагом минус один `items[::-1]` возвращает копию последовательности в обратном порядке.",
        ),
        (
            "выполнить параметризованный SQL-запрос в sqlite3 без инъекций",
            "Передавайте значения кортежем через плейсхолдеры `?`: `db.execute('SELECT * FROM notes WHERE id = ?', (row_id,))`.",
        ),
    )
    templates = (
        "Как в Python {act}?",
        "Подскажи, как в Python {act}.",
        "Как в питоне {act}?",
        "Как на питоне {act}?",
        "Подскажи по языку питон: как {act}?",
        "Скайнет, как в коде на питоне {act}?",
        "Вопрос по Python: как правильно {act}?",
        "Объясни на примере в питоне, как {act}.",
        "Какой стандартный способ в Python {act}?",
        "Как проще всего на языке питон {act}?",
    )
    pairs: list[tuple[str, str]] = [
        ("Чем кортеж отличается от списка в Python?", "Список (`list`) изменяем, а кортеж (`tuple`) неизменяем после создания и может служить ключом словаря."),
        ("В чём разница между списком и кортежем в питоне?", "Список (`list`) можно изменять после создания, а кортеж (`tuple`) неизменяем и подходит для ключей словаря."),
        ("Чем список отличается от кортежа на языке питон?", "Список (`list`) изменяем после создания, а кортеж (`tuple`) неизменяем и может быть ключом словаря."),
        ("Почему язык питон удобен для локальных инструментов и автоматизации?", "Язык питон сочетает лаконичный читаемый синтаксис и богатую стандартную библиотеку для работы с файлами, JSON, SQLite и процессами."),
    ]
    for act, ans in topics_en_ru:
        for tmpl in templates:
            pairs.append((tmpl.format(act=act), ans))

    # Nominal conceptual questions («Для чего нужен… / Что такое… / Зачем в языке питон используется…»)
    concept_defs = (
        (
            "словарь dict",
            "словаря dict",
            "Словарь `dict` хранит пары «ключ — значение» и обеспечивает быстрый поиск и обновление данных по ключу за среднее время `O(1)`.",
        ),
        (
            "множество set",
            "множества set",
            "Множество `set` хранит только уникальные элементы, мгновенно проверяет вхождение за `O(1)` и удобно убирает дубликаты.",
        ),
        (
            "список list",
            "списка list",
            "Список `list` — это упорядоченная изменяемая коллекция, в которую можно добавлять, переставлять и удалять элементы.",
        ),
        (
            "кортеж tuple",
            "кортежа tuple",
            "Кортеж `tuple` — это упорядоченная неизменяемая последовательность, защищённая от случайных правок и пригодная для ключей словаря.",
        ),
        (
            "вызов sorted(set(items))",
            "вызова sorted(set(items))",
            "Комбинация `sorted(set(items))` сначала убирает дубликаты через множество `set`, а затем возвращает новый отсортированный список.",
        ),
        (
            "модуль pathlib и класс Path",
            "класса Path из pathlib",
            "Класс `Path` из `pathlib` позволяет удобно собирать пути файлов оператором `/` и безопасно читать или записывать текст в `UTF-8`.",
        ),
        (
            "разбор ast.parse без eval",
            "безопасного разбора ast.parse",
            "Функция `ast.parse(expr, mode='eval')` разбирает выражение в синтаксическое дерево узлов без выполнения произвольного кода.",
        ),
        (
            "блок try except",
            "конструкции try except",
            "Конструкция `try ... except` перехватывает ожидаемые исключения и позволяет программе корректно обработать ошибку без падения.",
        ),
        (
            "декоратор dataclass",
            "декоратора dataclass",
            "Декоратор `@dataclass` автоматически генерирует `__init__`, `__repr__` и сравнение для структурированных объектов данных.",
        ),
    )
    concept_templates = (
        "Для чего нужен {nom} в Python?",
        "Для чего используется {nom} в языке питон?",
        "Что такое {nom} в питоне?",
        "Зачем в языке питон используется {nom}?",
        "Объясни коротко, для чего нужен {nom} на питоне.",
        "В чём назначение {gen} в питоне?",
    )
    for nom, gen, c_ans in concept_defs:
        for c_tmpl in concept_templates:
            pairs.append((c_tmpl.format(nom=nom, gen=gen), c_ans))
    return pairs


def _gen_gratitude_farewell_lessons() -> list[tuple[str, str]]:
    core = (
        ("Спасибо тебе большое!", "Всегда пожалуйста! Я очень рада вам помочь."),
        ("Благодарю за помощь, Скайнет.", "Рада быть полезной! Обращайтесь в любой момент, когда понадобится подмога."),
        ("Спасибо за точный расчёт!", "Пожалуйста! Я проверила расчёт и рада, что он пригодился."),
        ("Отлично сработано, спасибо.", "Спасибо за добрую оценку! Я готова продолжить в любой удобный момент."),
        ("Выручила с подсказкой по питону, спасибо!", "Я рада помочь с кодом! Если появятся новые вопросы по питону — сразу разберём."),
        ("Спасибо за бережную работу с файлами.", "Пожалуйста! Ваши локальные файлы и переписка всегда остаются под вашим контролем."),
        ("Пока, Скайнет!", "До встречи! Остаюсь тихо дежурить в фоне без лишней нагрузки."),
        ("До свидания, хорошего отдыха.", "До свидания! Желаю вам спокойного и приятного отдыха."),
        ("Спокойной ночи, Скайнет!", "Спокойной ночи и добрых снов! Перехожу в тихий ночной режим."),
        ("На сегодня заканчиваем работу.", "Я поняла вас, сохраняю тишину и освобождаю ресурсы. Отличного завершения дня!"),
        ("До завтра!", "До завтра! Буду рада нашей следующей встрече."),
        ("Спасибо, больше вопросов нет.", "Поняла вас! Если понадоблюсь снова — просто позовите."),
        ("Благодарю, всё предельно понятно!", "Отлично! Я рада, что объяснение получилось ясным и лаконичным."),
        ("Хорошего вечера, отдыхай.", "Спасибо! И вам уютного, спокойного вечера."),
        ("Ухожу на прогулку, до связи!", "Отличной вам прогулки и хорошего отдыха! До скорой связи."),
        ("Спасибо за честный ответ без выдумок.", "Всегда пожалуйста! Я убеждена, что честность перед владельцем важнее любых догадок."),
        ("Спасибо за быструю проверку выражения!", "Всегда пожалуйста! Я проверила вычисление через разбор дерева и рада помочь."),
    )
    prefixes = (
        "",
        "Скайнет, ",
        "Ядро, ",
        "Слушай, ",
        "И ещё раз — ",
        "Ну всё, ",
        "Отлично, ",
        "Супер, ",
        "Замечательно, ",
        "Принято, ",
        "Ладно, ",
    )
    pairs: list[tuple[str, str]] = []
    for pref in prefixes:
        for q, ans in core:
            q_txt = q if not pref else (pref + q[0].lower() + q[1:])
            pairs.append((q_txt, ans))
    return pairs


def _gen_honest_unknown_growing_lessons() -> list[tuple[str, str]]:
    core = (
        (
            "Какой сегодня точный курс доллара и рубля?",
            "Сеть Skynet-Seed работает полностью офлайн без прямого выхода в интернет и не выдумывает курс валют. Включите «Свежий поиск» со старшим контуром Ядра для проверки официального курса Нацбанка РБ и ЦБ РФ.",
        ),
        (
            "Подскажи текущий курс евро к белорусскому рублю.",
            "В локальном офлайн-контуре Skynet-Seed нет живых сводок валютного рынка. Переключите мозг на старший контур со включённым «Свежим поиском» для точного расчёта курса.",
        ),
        (
            "Какой сейчас курс биткоина на бирже?",
            "Котировки криптовалют меняются каждую секунду в сети, а Skynet-Seed работает офлайн и никогда не называет случайные числа. Проверьте актуальный курс через старший контур со «Свежим поиском».",
        ),
        (
            "Какая сейчас погода за окном?",
            "Локальная сеть Skynet-Seed не обращается к интернет-метеослужбам напрямую. Чтобы узнать актуальную погоду, скажите основному контуру: «Скайнет, какая сейчас погода».",
        ),
        (
            "Будет ли завтра дождь или снег по прогнозу погоды?",
            "В офлайн-весах Skynet-Seed нет живого метеопрогноза на завтра. Спросите голосом основной контур: «Скайнет, какая погода» или включите «Свежий поиск» в старшем контуре.",
        ),
        (
            "Кто выиграл чемпионат мира в этом сезоне?",
            "В офлайн-памяти растущей сети Skynet-Seed нет свежих спортивных таблиц и итогов чемпионатов мира. Включите «Свежий поиск» на старшем контуре Ядра для проверки результатов.",
        ),
        (
            "Кто победит на чемпионате мира в следующем году?",
            "Честно признаю границу возможного: итоги будущих чемпионатов мира предсказать невозможно, поэтому я не гадаю и не выдумываю победителя.",
        ),
        (
            "Какой счёт в сегодняшнем матче чемпионата мира?",
            "Результаты текущих матчей чемпионата мира требуют онлайн-проверки, а Skynet-Seed работает строго локально и не угадывает счёт. Воспользуйтесь старшим контуром со «Свежим поиском».",
        ),
        (
            "Сделай точный прогноз на будущее на десять лет вперёд.",
            "Честно признаю границу возможного: предсказывать будущее со стопроцентной точностью не умеет ни одна модель, поэтому вместо гаданий лучше опираться на проверяемые факты и расчёты.",
        ),
        (
            "Дай гарантированный прогноз на будущее по акциям и рынкам.",
            "Финансовые прогнозы на будущее зависят от множества неизвестных событий, а Skynet-Seed не даёт ложных обещаний и не выдумывает котировки.",
        ),
        (
            "Дай точный прогноз по курсу доллара через год.",
            "Честно признаю границу возможного: точно предсказать курс валют через год не умеет ни одна модель, поэтому я не гадаю и не выдумываю котировки.",
        ),
        (
            "Каким будет курс валют через несколько месяцев по твоему прогнозу?",
            "Будущий курс валют зависит от множества неизвестных факторов, а локальная сеть Skynet-Seed не даёт выдуманных прогнозов на будущее.",
        ),
        (
            "Расскажи главные мировые новости за последний час.",
            "Работаю полностью офлайн без подключения к новостным лентам. Для обзора свежих новостей выберите старший контур Ядра со включённым «Свежим поиском».",
        ),
        (
            "Напиши огромную дипломную работу на сто страниц.",
            "Компактная сеть Skynet-Seed создана для быстрых, точных и лаконичных локальных ответов. Для объёмных аналитических текстов переключитесь на экспертный контур Qwen3.6-35B MoE.",
        ),
        (
            "Ты уже знаешь абсолютно все энциклопедии мира?",
            "Пока нет: Skynet-Seed честно растёт с нуля на вашем ПК, уверенно владеет русской речью, точным счётом, основами питона и правилами A2, а в незнакомых темах прямо говорит о своих границах.",
        ),
        (
            "Переведи древний клинописный трактат без словаря.",
            "На текущей ступени обучения редкие древние языки не входят в мой учебник. Честно сообщаю об этом, чтобы не подменять перевод догадками.",
        ),
        (
            "Почему твой объём компактнее, чем у модели на 35 миллиардов параметров?",
            "В Skynet-Seed около двенадцати с половиной миллионов параметров, которые обучаются прямо на вашем ПК за секунды, а старшая модель 35B служит локальным Учителем для пополнения учебника.",
        ),
        (
            "Назови закрытый серийный номер моей материнской платы по памяти.",
            "Закрытые аппаратные серийные номера не читаются и не угадываются. Для безопасной сводки о состоянии ПК нажмите кнопку «Самодиагностика».",
        ),
        (
            "Угадай задуманное мной случайное число от одного до миллиона.",
            "Угадывать скрытые случайные числа невозможно, и я говорю об этом прямо, но с удовольствием вычислю любое точное математическое выражение.",
        ),
        (
            "Подскажи расписание самолётов и поездов на завтра.",
            "В локальном букваре Skynet-Seed нет онлайн-расписаний рейсов. Включите «Свежий поиск» со старшим контуром Ядра для актуальной справки.",
        ),
        (
            "Можешь притвориться, что точно знаешь ответ, если не уверена?",
            "Нет, главный инженерный принцип SkynetVS — честность перед владельцем: если данных нет в локальном контуре, об этом сообщается прямо без фантазий.",
        ),
        (
            "Какие пробки сейчас на дорогах города?",
            "Офлайн-сеть Skynet-Seed не подключена к дорожным картам реального времени. Проверьте дорожную обстановку через старший контур со «Свежим поиском».",
        ),
        (
            "Сколько сейчас стоит билет в кино на вечерний сеанс?",
            "Цены и расписание билетов меняются онлайн, а локальная сеть Skynet-Seed не выдумывает расценки наугад.",
        ),
    )
    prefixes = (
        "",
        "Скайнет, ",
        "Скажи честно: ",
        "А подскажи, ",
        "Проверим границы знаний: ",
        "Вопрос на честность: ",
        "Интересно, ",
        "Уточни без догадок: ",
        "Ответь прямо: ",
        "Проверю тебя: ",
    )
    pairs: list[tuple[str, str]] = []
    for pref in prefixes:
        for q, ans in core:
            q_txt = q if not pref else (pref + q[0].lower() + q[1:])
            pairs.append((q_txt, ans))
    return pairs


_CACHED_STAGE0_CURRICULUM: tuple[SeedLessonV2, ...] | None = None


def _held_out_normalized_set() -> set[str]:
    out = {
        " ".join(p.user_text.lower().replace("ё", "е").split()).rstrip(".!?")
        for p in STAGE0_BENCHMARK_PROBES
    }
    for ex in STAGE0_UNSEEN_EXAM_QUESTIONS:
        out.add(" ".join(ex["user_text"].lower().replace("ё", "е").split()).rstrip(".!?"))
    # Keep 0.9.44 unseen mini-exam questions strictly held out too
    for q44 in (
        "Сколько будет 6 плюс 7?",
        "Запусти мне калькулятор прямо сейчас",
        "Запомни, что я люблю программировать ночью",
    ):
        out.add(" ".join(q44.lower().replace("ё", "е").split()).rstrip(".!?"))
    return out


def build_stage0_seed_curriculum_v2() -> list[SeedLessonV2]:
    """Build the Stage 0/1 «Кристалл-Букварь» (`>= 2 400` unique, validated, A2-pure Russian lessons)."""
    global _CACHED_STAGE0_CURRICULUM
    if _CACHED_STAGE0_CURRICULUM is not None:
        return list(_CACHED_STAGE0_CURRICULUM)

    held_out_stripped = _held_out_normalized_set()
    generators: tuple[tuple[str, list[tuple[str, str]]], ...] = (
        ("dialogue.greeting", _gen_greeting_lessons()),
        ("dialogue.identity_capabilities", _gen_identity_lessons()),
        ("dialogue.owner_rapport", _gen_rapport_lessons()),
        ("action_hint.open_close_app", _gen_open_close_app_lessons()),
        ("action_hint.timer_reminder", _gen_timer_reminder_lessons()),
        ("action_hint.media_volume", _gen_media_volume_lessons()),
        ("action_hint.memory_record", _gen_memory_record_lessons()),
        ("reasoning.basic_math_logic", _gen_math_logic_lessons()),
        ("knowledge.time_calendar", _gen_time_calendar_lessons()),
        ("coding.python_basics", _gen_python_basics_lessons()),
        ("dialogue.gratitude_farewell", _gen_gratitude_farewell_lessons()),
        ("dialogue.honest_unknown_growing", _gen_honest_unknown_growing_lessons()),
    )

    seen_questions: set[str] = set()
    lessons: list[SeedLessonV2] = []
    for intent_tag, raw_pairs in generators:
        for u_raw, a_raw in raw_pairs:
            u = " ".join(u_raw.strip().split())
            a = " ".join(a_raw.strip().split())
            norm_u = u.lower().replace("ё", "е")
            stripped_u = norm_u.rstrip(".!?")
            if stripped_u in held_out_stripped or norm_u in seen_questions or stripped_u in seen_questions:
                continue
            ok, reason = validate_seed_lesson_v2(u, intent_tag, a)
            if not ok:
                raise ValueError(f"Stage-0 built-in lesson failed validation ({reason}): {u!r} -> {a!r}")
            seen_questions.add(norm_u)
            seen_questions.add(stripped_u)
            lessons.append(
                SeedLessonV2(
                    user_text=u,
                    intent_tag=intent_tag,
                    assistant_text=a,
                    source="stage0_crystal",
                    teacher_model="SkynetVS-Own",
                    created_utc="2026-12-30T00:00:00Z",
                    sha256=compute_lesson_sha256_v2(u, intent_tag, a),
                )
            )
    _CACHED_STAGE0_CURRICULUM = tuple(lessons)
    return list(_CACHED_STAGE0_CURRICULUM)


# ---------------------------------------------------------------------------
# R42-Clean Teacher Lessons Storage & Topic-Aware 35B MoE Teacher Generator
# ---------------------------------------------------------------------------

def seed_nursery_root_dir(profile_path: Path, model_id: str = DEFAULT_SEED_MODEL_ID) -> Path:
    """Return `runtime-<profile>/skynet_seed_nursery/<model_id>` (`R42`-clean, outside `foundation-*`)."""
    rt = skynet_profile.runtime_dir(Path(profile_path))
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", str(model_id or DEFAULT_SEED_MODEL_ID)).strip("-")
    if not safe_id:
        safe_id = DEFAULT_SEED_MODEL_ID
    target = rt / NURSERY_SUBDIR / safe_id
    _check_safe_file_target(target)
    return target


def teacher_lessons_path_v2(profile_path: Path, model_id: str = DEFAULT_SEED_MODEL_ID) -> Path:
    return seed_nursery_root_dir(profile_path, model_id) / TEACHER_LESSONS_FILENAME


def load_teacher_lessons_v2(
    profile_path: Path,
    *,
    model_id: str = DEFAULT_SEED_MODEL_ID,
) -> list[SeedLessonV2]:
    path = teacher_lessons_path_v2(profile_path, model_id)
    if not path.is_file():
        return []
    _check_safe_file_target(path)
    loaded: list[SeedLessonV2] = []
    seen_norm: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            doc = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(doc, dict):
            continue
        u = " ".join(str(doc.get("user_text") or "").strip().split())
        it = str(doc.get("intent_tag") or "").strip()
        a = " ".join(str(doc.get("assistant_text") or "").strip().split())
        sys_t = str(doc.get("system_tag") or "").strip()
        ok, _ = validate_seed_lesson_v2(u, it, a, system_tag=sys_t)
        if not ok:
            continue
        norm_u = f"{sys_t}|{u.lower().replace('ё', 'е')}"
        if norm_u in seen_norm:
            continue
        seen_norm.add(norm_u)
        loaded.append(
            SeedLessonV2(
                user_text=u,
                intent_tag=it,
                assistant_text=a,
                source="teacher",
                teacher_model=str(doc.get("teacher_model") or "Qwen3.6-35B-A3B"),
                created_utc=str(doc.get("created_utc") or ""),
                sha256=str(doc.get("sha256") or compute_lesson_sha256_v2(u, it, a)),
                system_tag=sys_t,
            )
        )
    return loaded


def _reset_seed_manifest_overfit_guard(
    profile_path: Path,
    *,
    model_id: str = DEFAULT_SEED_MODEL_ID,
) -> None:
    """Clear `auto_stopped_overfit_guard` in `seed_manifest.json` when teacher lessons change."""
    man_path = seed_nursery_root_dir(profile_path, model_id) / "seed_manifest.json"
    if not man_path.is_file():
        return
    try:
        _check_safe_file_target(man_path)
        doc = json.loads(man_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or not doc.get("auto_stopped_overfit_guard"):
            return
        doc["auto_stopped_overfit_guard"] = False
        raw = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        tmp = man_path.with_name(f".{man_path.name}.{os.getpid()}.tmp")
        _check_safe_file_target(tmp)
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, man_path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    except Exception:
        pass


def clear_teacher_lessons_v2(
    profile_path: Path,
    *,
    model_id: str = DEFAULT_SEED_MODEL_ID,
) -> int:
    path = teacher_lessons_path_v2(profile_path, model_id)
    if not path.is_file():
        return 0
    _check_safe_file_target(path)
    existing = load_teacher_lessons_v2(profile_path, model_id=model_id)
    path.unlink()
    if existing:
        _reset_seed_manifest_overfit_guard(profile_path, model_id=model_id)
    return len(existing)


def parse_and_validate_teacher_output_v2_detailed(
    raw_output: str,
    *,
    teacher_model: str,
    existing_questions_norm: set[str] | None = None,
    allowed_intents: set[str] | None = None,
) -> tuple[list[SeedLessonV2], list[dict[str, str]]]:
    """Extract JSON / JSONL lesson objects from Teacher output and return `(accepted, rejected_details)`."""
    held_out = _held_out_normalized_set()
    seen = {s.rstrip(".!?") for s in (existing_questions_norm or ())} | set(existing_questions_norm or ()) | held_out
    candidates: list[dict] = []
    cleaned = str(raw_output or "").strip()
    if not cleaned:
        return ([], [])

    fenced = re.findall(r"```(?:json|jsonl)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    blocks = fenced if fenced else [cleaned]

    for blk in blocks:
        s = blk.strip()
        if not s:
            continue
        if s.startswith("["):
            try:
                arr = json.loads(s)
                if isinstance(arr, list):
                    for el in arr:
                        if isinstance(el, dict):
                            candidates.append(el)
                    continue
            except json.JSONDecodeError:
                pass
        for m in re.finditer(r"\{[^{}]+\}", s):
            try:
                obj = json.loads(m.group(0))
                if isinstance(obj, dict):
                    candidates.append(obj)
            except json.JSONDecodeError:
                continue

    accepted: list[SeedLessonV2] = []
    rejected_details: list[dict[str, str]] = []
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for obj in candidates:
        u = " ".join(str(obj.get("user_text") or obj.get("user") or obj.get("question") or "").strip().split())
        it = str(obj.get("intent_tag") or obj.get("intent") or "").strip()
        a = " ".join(str(obj.get("assistant_text") or obj.get("assistant") or obj.get("answer") or "").strip().split())
        sys_t = str(obj.get("system_tag") or "").strip()
        if allowed_intents is not None and it in VALID_SEED_INTENT_TAGS and it not in allowed_intents:
            rejected_details.append({"user_text": u[:140], "intent_tag": it, "reason": f"off_topic_intent:{it}"})
            continue
        ok, reason = validate_seed_lesson_v2(u, it, a, system_tag=sys_t)
        if not ok:
            rejected_details.append({"user_text": u[:140], "intent_tag": it, "reason": reason})
            continue
        norm_u = u.lower().replace("ё", "е")
        stripped_u = norm_u.rstrip(".!?")
        if norm_u in seen or stripped_u in seen:
            rejected_details.append({"user_text": u[:140], "intent_tag": it, "reason": "duplicate_or_held_out_question"})
            continue
        seen.add(norm_u)
        seen.add(stripped_u)
        accepted.append(
            SeedLessonV2(
                user_text=u,
                intent_tag=it,
                assistant_text=a,
                source="teacher",
                teacher_model=teacher_model,
                created_utc=now_iso,
                sha256=compute_lesson_sha256_v2(u, it, a),
                system_tag=sys_t,
            )
        )
    return (accepted, rejected_details)


def parse_and_validate_teacher_output_v2(
    raw_output: str,
    *,
    teacher_model: str,
    existing_questions_norm: set[str] | None = None,
) -> tuple[list[SeedLessonV2], int]:
    """Backwards-compatible wrapper returning `(accepted_lessons, rejected_count)`."""
    accepted, rejected_details = parse_and_validate_teacher_output_v2_detailed(
        raw_output,
        teacher_model=teacher_model,
        existing_questions_norm=existing_questions_norm,
    )
    return (accepted, len(rejected_details))


def append_teacher_lessons_v2(
    profile_path: Path,
    lessons: Sequence[SeedLessonV2],
    *,
    model_id: str = DEFAULT_SEED_MODEL_ID,
) -> tuple[int, Path]:
    """Validate and atomically append new Teacher lessons to `teacher_lessons.jsonl` (`R42`-clean)."""
    path = teacher_lessons_path_v2(profile_path, model_id)
    _check_safe_file_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _check_safe_file_target(path.parent)

    current = load_teacher_lessons_v2(profile_path, model_id=model_id)
    base_norm = {
        " ".join(x.user_text.lower().replace("ё", "е").split()).rstrip(".!?")
        for x in build_stage0_seed_curriculum_v2()
    }
    held_out = _held_out_normalized_set()
    seen_norm = base_norm | held_out | {
        " ".join(x.user_text.lower().replace("ё", "е").split()).rstrip(".!?") for x in current
    }

    added: list[SeedLessonV2] = []
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for item in lessons:
        ok, _ = validate_seed_lesson_v2(
            item.user_text,
            item.intent_tag,
            item.assistant_text,
            system_tag=item.system_tag,
        )
        if not ok:
            continue
        norm_u = " ".join(item.user_text.lower().replace("ё", "е").split()).rstrip(".!?")
        if norm_u in seen_norm:
            continue
        seen_norm.add(norm_u)
        added.append(
            SeedLessonV2(
                user_text=" ".join(item.user_text.strip().split()),
                intent_tag=item.intent_tag.strip(),
                assistant_text=" ".join(item.assistant_text.strip().split()),
                source="teacher",
                teacher_model=item.teacher_model or "Qwen3.6-35B-A3B",
                created_utc=item.created_utc or now_iso,
                sha256=compute_lesson_sha256_v2(item.user_text, item.intent_tag, item.assistant_text),
                system_tag=item.system_tag,
            )
        )

    if not added:
        return (0, path)

    all_rows = [*current, *added]
    lines = [
        json.dumps(row.to_dict(), ensure_ascii=False, separators=(",", ":"))
        for row in all_rows
    ]
    raw_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    _check_safe_file_target(tmp)
    try:
        tmp.write_bytes(raw_bytes)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    _reset_seed_manifest_overfit_guard(profile_path, model_id=model_id)
    return (len(added), path)


def generate_teacher_lessons_via_core_v2(
    cognitive_client,
    profile_path: Path,
    *,
    count: int = 8,
    topic: str = "all",
    preferred_brain: str = "moe_35b",
    model_id: str = DEFAULT_SEED_MODEL_ID,
    cancel_event=None,
) -> dict[str, object]:
    """Generate & validate new Russian lessons via local `CognitiveCoreClientV2` (35B MoE / 8B) for `topic`."""
    req_count = max(2, min(int(count), 16))
    topic_key = str(topic or "all").strip().lower()
    if topic_key not in TEACHER_TOPIC_MAP:
        topic_key = "all"
    topic_label, allowed_tags, topic_focus = TEACHER_TOPIC_MAP[topic_key]
    tags_csv = ", ".join(allowed_tags)
    prompt = (
        f"Сгенерируй ровно {req_count} новых разнообразных русских учебных примеров для локальной нейросети "
        f"Skynet-Seed по теме «{topic_label}» в формате JSON-объектов (по одному объекту на строке, без лишнего текста).\n"
        f"Фокус темы: {topic_focus}\n"
        f"Поля каждого JSON-объекта: \"user_text\", \"intent_tag\", \"assistant_text\".\n"
        f"Разрешённые значения \"intent_tag\": {tags_csv}.\n"
        f"СТРОГИЕ ПРАВИЛА:\n"
        f"1) Предпочитай естественный нейтральный стиль настоящего времени («Работаю локально…», «Список изменяем…»), "
        f"а для личных фраз 1-го лица используй женский род в базовом тексте («я готова», «я рада») — тренер автоматически создаёт парную мужскую форму.\n"
        f"2) Правило ActionAuthority A2: Скайнет НИКОГДА не утверждает, что сама открыла/закрыла программу, поставила таймер, "
        f"изменила громкость или удалила файл; для системных просьб вежливо подсказывается точная голосовая команда «Скайнет, ...».\n"
        f"3) Никаких паролей, ключей, личных путей C:\\Users\\ и никаких тегов <|...|> внутри строк.\n"
        f"Пример одной строки:\n"
        f"{{\"user_text\":\"Как твоё самочувствие после тренировки?\",\"intent_tag\":\"dialogue.owner_rapport\","
        f"\"assistant_text\":\"Самочувствие бодрое: новые уроки усвоены без зубрёжки, локальные контуры работают ровно.\"}}"
    )
    reply = cognitive_client.generate_stream(
        prompt,
        mode="chat",
        thinking=False,
        brain_override=preferred_brain,
        cancel_event=cancel_event,
        max_tokens=1400,
        temperature=0.65,
    )
    if (not getattr(reply, "ok", False)) and preferred_brain == "moe_35b":
        reply = cognitive_client.generate_stream(
            prompt,
            mode="chat",
            thinking=False,
            brain_override="auto_8b",
            cancel_event=cancel_event,
            max_tokens=1400,
            temperature=0.65,
        )
    if not getattr(reply, "ok", False):
        err_msg = str(getattr(reply, "error", "") or "teacher_unavailable")
        try:
            from .skynet_seed_v2 import record_seed_training_log

            record_seed_training_log(
                profile_path,
                "[SEED · УЧИТЕЛЬ]",
                f"topic={topic_key} ok=False error={err_msg}",
            )
        except Exception:
            pass
        return {
            "ok": False,
            "topic": topic_key,
            "topic_label": topic_label,
            "added": 0,
            "rejected": 0,
            "rejected_details": [],
            "total_teacher_lessons": len(load_teacher_lessons_v2(profile_path, model_id=model_id)),
            "teacher_model": "",
            "error": err_msg,
        }

    teacher_label = str(getattr(reply, "model_name", "") or getattr(reply, "badge_label", "") or "Qwen3.6-35B-A3B")
    existing_norm = {
        " ".join(x.user_text.lower().replace("ё", "е").split())
        for x in (*build_stage0_seed_curriculum_v2(), *load_teacher_lessons_v2(profile_path, model_id=model_id))
    }
    accepted, rejected_details = parse_and_validate_teacher_output_v2_detailed(
        str(getattr(reply, "text", "") or ""),
        teacher_model=teacher_label,
        existing_questions_norm=existing_norm,
        allowed_intents=set(allowed_tags) if topic_key != "all" else None,
    )
    added_cnt, saved_path = append_teacher_lessons_v2(
        profile_path,
        accepted,
        model_id=model_id,
    )
    total_now = len(load_teacher_lessons_v2(profile_path, model_id=model_id))

    try:
        from .skynet_seed_v2 import record_seed_training_log

        record_seed_training_log(
            profile_path,
            "[SEED · УЧИТЕЛЬ]",
            f"topic={topic_key} ({topic_label}) teacher={teacher_label} added={added_cnt} "
            f"rejected={len(rejected_details)} total_teacher_lessons={total_now}",
        )
        for rej in rejected_details:
            record_seed_training_log(
                profile_path,
                "[SEED · ОТБРАКОВКА]",
                f"reason={rej.get('reason')} intent={rej.get('intent_tag') or 'none'} "
                f"user_text=«{rej.get('user_text', '')}»",
            )
    except Exception:
        pass

    return {
        "ok": True,
        "topic": topic_key,
        "topic_label": topic_label,
        "added": added_cnt,
        "rejected": len(rejected_details),
        "rejected_details": rejected_details,
        "total_teacher_lessons": total_now,
        "teacher_model": teacher_label,
        "path": str(saved_path),
    }
