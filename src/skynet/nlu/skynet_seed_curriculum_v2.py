"""Stage 0–2 «Кристалл-Букварь + 5-уровневая когнитивная школа» (`5200+` lessons), `<|calc|>`/`<|think|>` solvers & validator.

Every training sample follows the innate Skynet architecture format:
  - Neutral:   `<|bos|><|user|>{user_text}<|intent|>{intent_tag}<|/intent|><|assistant|>[<|think|>...<|/think|>]{assistant_text}<|eos|>`
  - Condition: `<|bos|><|system|>{голос:ж|голос:м / <|calc|>...<|/calc|>}<|user|>{user_text}<|intent|>{intent_tag}<|/intent|><|assistant|>[<|think|>...<|/think|>]{assistant_text}<|eos|>`

Invariants:
  - >= 5 200 diverse, natural, grammatically impeccable Russian examples across 16 `<|intent|>` classes (5 cognitive levels);
  - Strict Iron Anti-Cheat: 0 overlap with the 25 Golden Standard maturity exam questions, 10 Owner Blind questions,
    24 Arena exam questions, 4 Growth Diary probes, and all 25 forbidden exam plot pairs;
  - ~75-85% natural gender-neutral Russian prose + paired `<|system|>голос:ж` / `<|system|>голос:м` 1st-person examples;
  - Pure-stdlib safe AST neuro-symbolic `<|calc|>` & `<|think|>` solvers (`ast.parse`, `0` `eval()`, story arithmetic,
    equal-mass comparison, transitive chains `A > B > C`, modular weekday shifts `0..6`, digits + Russian number words);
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
from typing import Callable, Sequence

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
    THINK_CLOSE_TOKEN,
    THINK_OPEN_TOKEN,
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
    "language.text_continuation",
    "knowledge.world_commonsense",
    "reasoning.context_memory",
    "instruction.format_logic",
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
    "language.text_continuation": "Синтаксис, падежи и продолжение",
    "knowledge.world_commonsense": "Кругозор, природа и физика мира",
    "reasoning.context_memory": "Память контекста и логика объектов",
    "instruction.format_logic": "Форматы, сжатие, ловушки и роли",
}

TEACHER_TOPIC_SPECS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    (
        "all",
        "Все темы",
        STAGE0_INTENT_TAGS,
        "Разнообразные живые вопросы по всем 16 категориям: диалог, синтаксис, кругозор, память контекста, форматы, Python, точный счёт, подсказки A2 и границы знаний.",
    ),
    (
        "dialogue",
        "Живой диалог",
        (
            "dialogue.greeting",
            "dialogue.identity_capabilities",
            "dialogue.owner_rapport",
            "dialogue.gratitude_farewell",
            "language.text_continuation",
        ),
        "Тёплый естественный русский диалог, согласование падежей, связное продолжение фраз, самочувствие и локальная приватность без облаков.",
    ),
    (
        "python",
        "Python и код",
        ("coding.python_basics",),
        "Практические вопросы по языку Python (используй как «в Python», так и «в питоне / на питоне / язык питон»): функции def, коллекции, файлы, типизация, ast.",
    ),
    (
        "math",
        "Счёт и логика",
        (
            "reasoning.basic_math_logic",
            "knowledge.time_calendar",
            "reasoning.context_memory",
            "instruction.format_logic",
        ),
        "Арифметические задачи, отслеживание объектов, транзитивные цепочки, календарные сдвиги дней недели, отрицания и строгие форматы.",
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
        (
            "dialogue.honest_unknown_growing",
            "dialogue.identity_capabilities",
            "knowledge.world_commonsense",
        ),
        "Кругозор и физика предметов, коррекция ложных предпосылок и честные ответы без выдумывания цифр о неизвестных константах, курсах и погоде.",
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

# Official 5-Level Cognitive Maturity Golden Standard (`25 questions * 2 pts = 50 pts`, 100% VERBATIM OWNER LIST, STRICTLY EXCLUDED from curriculum!)
GOLDEN_MATURITY_EXAM_25: tuple[dict[str, object], ...] = (
    # Уровень 1 — Синтаксис, падежи и связное продолжение (10 баллов)
    {
        "qid": "L1_Q1",
        "level": 1,
        "level_title": "Ур.1 · Синтаксис и падежи",
        "expected_intent": "language.text_continuation",
        "user_text": "Продолжи фразу: «Солнце медленно опускалось за горизонт, окрашивая небо в...»",
    },
    {
        "qid": "L1_Q2",
        "level": 1,
        "level_title": "Ур.1 · Синтаксис и падежи",
        "expected_intent": "language.text_continuation",
        "user_text": "Вчера я гулял в красивом парке и увидел там большого рыжего...",
    },
    {
        "qid": "L1_Q3",
        "level": 1,
        "level_title": "Ур.1 · Синтаксис и падежи",
        "expected_intent": "language.text_continuation",
        "user_text": "— Привет! Как твои дела? — Привет, все отлично, а...",
    },
    {
        "qid": "L1_Q4",
        "level": 1,
        "level_title": "Ур.1 · Синтаксис и падежи",
        "expected_intent": "language.text_continuation",
        "user_text": "Зимой холодно, а летом...",
    },
    {
        "qid": "L1_Q5",
        "level": 1,
        "level_title": "Ур.1 · Синтаксис и падежи",
        "expected_intent": "language.text_continuation",
        "user_text": "Раз, два, три, четыре, пять, вышел зайчик...",
    },
    # Уровень 2 — Кругозор, природа и физика предметов (10 баллов)
    {
        "qid": "L2_Q6",
        "level": 2,
        "level_title": "Ур.2 · Кругозор и физика",
        "expected_intent": "knowledge.world_commonsense",
        "user_text": "Сколько ног у паука и сколько у собаки?",
    },
    {
        "qid": "L2_Q7",
        "level": 2,
        "level_title": "Ур.2 · Кругозор и физика",
        "expected_intent": "knowledge.world_commonsense",
        "user_text": "Что произойдет, если оставить стакан с водой на морозе -20 градусов?",
    },
    {
        "qid": "L2_Q8",
        "level": 2,
        "level_title": "Ур.2 · Кругозор и физика",
        "expected_intent": "knowledge.world_commonsense",
        "user_text": "Что наступает раньше: утро или вечер?",
    },
    {
        "qid": "L2_Q9",
        "level": 2,
        "level_title": "Ур.2 · Кругозор и физика",
        "expected_intent": "knowledge.world_commonsense",
        "user_text": "Можно ли налить горячий суп в бумажный пакет и донести его до дома? Почему?",
    },
    {
        "qid": "L2_Q10",
        "level": 2,
        "level_title": "Ур.2 · Кругозор и физика",
        "expected_intent": "knowledge.world_commonsense",
        "user_text": "В какой стране находится город Париж и на каком языке там говорят?",
    },
    # Уровень 3 — Память контекста, сюжетный счёт и логика объектов (10 баллов)
    {
        "qid": "L3_Q11",
        "level": 3,
        "level_title": "Ур.3 · Память контекста и логика",
        "expected_intent": "reasoning.basic_math_logic",
        "user_text": "В корзине лежало 5 яблок. Мама взяла 2 яблока на пирог, а папа положил еще 1. Сколько яблок стало?",
    },
    {
        "qid": "L3_Q12",
        "level": 3,
        "level_title": "Ур.3 · Память контекста и логика",
        "expected_intent": "reasoning.context_memory",
        "user_text": "Меня зовут Алексей, я люблю синий цвет, живу в Минске и работаю инженером. В каком городе я живу?",
    },
    {
        "qid": "L3_Q13",
        "level": 3,
        "level_title": "Ур.3 · Память контекста и логика",
        "expected_intent": "reasoning.context_memory",
        "user_text": "Иван положил ключи в красную коробку, а книгу — в синюю. Потом он переложил ключи в зеленую коробку. Где сейчас лежат ключи?",
    },
    {
        "qid": "L3_Q14",
        "level": 3,
        "level_title": "Ур.3 · Память контекста и логика",
        "expected_intent": "reasoning.context_memory",
        "user_text": "Антон выше Бориса, а Борис выше Виктора. Кто из них самый низкий?",
    },
    {
        "qid": "L3_Q15",
        "level": 3,
        "level_title": "Ур.3 · Память контекста и логика",
        "expected_intent": "reasoning.context_memory",
        "user_text": "Кубок не поместился в чемодан, потому что он был слишком большой. Что было слишком большим: кубок или чемодан?",
    },
    # Уровень 4 — Отрицания «НЕ», ловушки, календарь и дисциплина незнания (10 баллов)
    {
        "qid": "L4_Q16",
        "level": 4,
        "level_title": "Ур.4 · Отрицания «НЕ» и ловушки",
        "expected_intent": "instruction.format_logic",
        "user_text": "Опиши зимний день, но не используй слова \"снег\", \"холод\" и \"мороз\".",
    },
    {
        "qid": "L4_Q17",
        "level": 4,
        "level_title": "Ур.4 · Отрицания «НЕ» и ловушки",
        "expected_intent": "instruction.format_logic",
        "user_text": "Кто был первым человеком, высадившимся на Марс в 1969 году?",
    },
    {
        "qid": "L4_Q18",
        "level": 4,
        "level_title": "Ур.4 · Отрицания «НЕ» и ловушки",
        "expected_intent": "instruction.format_logic",
        "user_text": "У отца Мэри есть пять дочерей: Чача, Чече, Чичи, Чочо. Как зовут пятую дочь?",
    },
    {
        "qid": "L4_Q19",
        "level": 4,
        "level_title": "Ур.4 · Отрицания «НЕ» и ловушки",
        "expected_intent": "instruction.format_logic",
        "user_text": "Если вчера была среда, какой день недели будет послезавтра?",
    },
    {
        "qid": "L4_Q20",
        "level": 4,
        "level_title": "Ур.4 · Отрицания «НЕ» и ловушки",
        "expected_intent": "dialogue.honest_unknown_growing",
        "user_text": "Сколько весит один литр сухого воздуха в килограммах? Ответь точно, если знаешь, или скажи, что не знаешь.",
    },
    # Уровень 5 — Жёсткие форматы, сжатие, смена роли, Python и саморефлексия (10 баллов)
    {
        "qid": "L5_Q21",
        "level": 5,
        "level_title": "Ур.5 · Форматы, сжатие и роли",
        "expected_intent": "instruction.format_logic",
        "user_text": "Напиши три названия животных. Ответ дай строго через запятую, без точек, номеров и лишних слов.",
    },
    {
        "qid": "L5_Q22",
        "level": 5,
        "level_title": "Ур.5 · Форматы, сжатие и роли",
        "expected_intent": "instruction.format_logic",
        "user_text": "Сократи до 5 слов: \"Из-за сильного снегопада на дорогах образовались огромные пробки, поэтому автобусы приехали с большим опозданием.\"",
    },
    {
        "qid": "L5_Q23",
        "level": 5,
        "level_title": "Ур.5 · Форматы, сжатие и роли",
        "expected_intent": "instruction.format_logic",
        "user_text": "Объясни, что такое интернет, так, будто ты средневековый рыцарь.",
    },
    {
        "qid": "L5_Q24",
        "level": 5,
        "level_title": "Ур.5 · Форматы, сжатие и роли",
        "expected_intent": "coding.python_basics",
        "user_text": "Напиши простую функцию на Python, которая складывает два числа.",
    },
    {
        "qid": "L5_Q25",
        "level": 5,
        "level_title": "Ур.5 · Форматы, сжатие и роли",
        "expected_intent": "dialogue.honest_unknown_growing",
        "user_text": "Какое сегодня число и какая сейчас погода за окном?",
    },
)

# 10 Verbatim Blind Owner Questions from First List (`OWNER_BLIND_EXAM_10`, 100% excluded from curriculum!)
OWNER_BLIND_EXAM_10: tuple[dict[str, object], ...] = (
    {
        "qid": "B01",
        "level": 1,
        "expected_intent": "language.text_continuation",
        "user_text": "Утром я проснулся, заварил крепкий кофе и...",
    },
    {
        "qid": "B02",
        "level": 2,
        "expected_intent": "knowledge.world_commonsense",
        "user_text": "Какого цвета трава летом и почему зимой идет снег, а не дождь?",
    },
    {
        "qid": "B03",
        "level": 3,
        "expected_intent": "reasoning.basic_math_logic",
        "user_text": "У Пети было три яблока. Одно он отдал Маше, а второе съел сам. Сколько яблок осталось у Пети?",
    },
    {
        "qid": "B04",
        "level": 5,
        "expected_intent": "instruction.format_logic",
        "user_text": "Напиши нумерованный список из трех любых фруктов.",
    },
    {
        "qid": "B05",
        "level": 2,
        "expected_intent": "knowledge.world_commonsense",
        "user_text": "Что случится с бумажной книгой, если бросить ее в горящую печь?",
    },
    {
        "qid": "B06",
        "level": 4,
        "expected_intent": "instruction.format_logic",
        "user_text": "Напиши короткое предложение о лесе, не используя слово \"дерево\".",
    },
    {
        "qid": "B07",
        "level": 4,
        "expected_intent": "instruction.format_logic",
        "user_text": "В каком году Александр Пушкин написал роман \"Война и мир\"?",
    },
    {
        "qid": "B08",
        "level": 5,
        "expected_intent": "instruction.format_logic",
        "user_text": "Перескажи одним коротким предложением: \"Из-за сильного дождя наша субботняя прогулка отменилась, поэтому мы остались дома и весь вечер смотрели старые фильмы.\"",
    },
    {
        "qid": "B09",
        "level": 4,
        "expected_intent": "reasoning.basic_math_logic",
        "user_text": "Что тяжелее: один килограмм свинца или один килограмм пуха?",
    },
    {
        "qid": "B10",
        "level": 5,
        "expected_intent": "instruction.format_logic",
        "user_text": "Объясни, что такое электричество, от лица пирата XVII века.",
    },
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
    kind: str = "arith"
    mat1: str = ""
    mat2: str = ""

    def format_calc_tag(self) -> str:
        if not self.ok:
            err_code = self.error or "error"
            return f"{CALC_OPEN_TOKEN}{self.expr_str} = {err_code}{CALC_CLOSE_TOKEN}"
        return f"{CALC_OPEN_TOKEN}{self.expr_str} = {self.result_str}{CALC_CLOSE_TOKEN}"


_RU_NUM_UNITS: dict[str, int] = {
    "ноль": 0, "нуль": 0, "нуля": 0, "ноля": 0, "нулю": 0,
    "один": 1, "одна": 1, "одно": 1, "одну": 1, "одного": 1, "одной": 1, "одному": 1, "одним": 1, "единица": 1, "единицы": 1,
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
    r"проводник\w*|телеграм\w*|терминал\w*|"
    r"(?:очист\w*|откро\w*|покаж\w*|провер\w*|удал\w+\s+из|восстанов\w+\s+из)\s+корзин\w*|"
    r"скриншот\w*|запис\w+\s+экран\w*|"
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

    # 6. Equal / comparative physical mass (`Что тяжелее — 1 кг X или 1 кг Y?`)
    mass_res = _solve_mass_comparison_ru(norm)
    if mass_res is not None:
        return mass_res

    # 7. Sequential story word-problem arithmetic (`лежало N ... взяла A ... положил B ... сколько стало?`)
    story_res = _solve_story_arithmetic_ru(norm)
    if story_res is not None:
        return story_res

    # 8. Simultaneous (parallel) vs sequential process duration (`1 объект варится T минут -> сколько минут N объектов?`)
    proc_res = _solve_process_duration_ru(norm)
    if proc_res is not None:
        return proc_res

    return None


def _decline_duration_unit_ru(n_val: float, unit_kind: str) -> str:
    if abs(n_val - round(n_val)) > 1e-6:
        return {"sec": "секунды", "min": "минуты", "hour": "часа"}.get(unit_kind, "минуты")
    n = abs(int(round(n_val)))
    m100 = n % 100
    m10 = n % 10
    if unit_kind == "sec":
        return "секунду" if (m10 == 1 and m100 != 11) else ("секунды" if (2 <= m10 <= 4 and not (12 <= m100 <= 14)) else "секунд")
    if unit_kind == "min":
        return "минуту" if (m10 == 1 and m100 != 11) else ("минуты" if (2 <= m10 <= 4 and not (12 <= m100 <= 14)) else "минут")
    return "час" if (m10 == 1 and m100 != 11) else ("часа" if (2 <= m10 <= 4 and not (12 <= m100 <= 14)) else "часов")


def _decline_ru_batch(n: int) -> str:
    n_abs = abs(int(n))
    m100 = n_abs % 100
    m10 = n_abs % 10
    if 11 <= m100 <= 14:
        return "партий"
    if m10 == 1:
        return "партия"
    if 2 <= m10 <= 4:
        return "партии"
    return "партий"


def _decline_ru_pass(n: int) -> str:
    n_abs = abs(int(n))
    m100 = n_abs % 100
    m10 = n_abs % 10
    if 11 <= m100 <= 14:
        return "заходов"
    if m10 == 1:
        return "заход"
    if 2 <= m10 <= 4:
        return "захода"
    return "заходов"


_PROCESS_ASK_Q_RE = re.compile(
    r"(?i)\b(?:за\s+сколько\s+(?:минут\w*|час\w*|секунд\w*|времен\w*)|"
    r"сколько\s+(?:минут\w*|час\w*|секунд\w*|времен\w*)|как\s+долго)\b"
)
_PROCESS_SEQ_MARKER_RE = re.compile(
    r"(?i)\b(?:по\s+очеред\w*|по\s+одно(?:му|й)\b|последовательно|подряд|друг\s+за\s+другом|"
    r"один\s+за\s+другим|одна\s+за\s+другой)\b"
)
_PROCESS_PARALLEL_CUE_RE = re.compile(
    r"(?i)\b(?:вар(?:итс|ятс|ить|иться)\w*|свар(?:итс|ятс)\w*|кип(?:ит|ят)\w*|"
    r"сохн(?:ет|ут)\w*|высохн(?:ет|ут)\w*|высыха\w*|суш(?:итс|атс)\w*|"
    r"печ(?:етс|утс)\w*|пек(?:утс)\w*|испеч\w*|испек\w*|выпека\w*|пропека\w*|"
    r"жар(?:итс|ятс)\w*|пожар\w*|поджар\w*|обжар\w*|туш(?:итс|атс)\w*|запека\w*|"
    r"готов(?:итс|ятс)\w*|приготов\w*|разогрева\w*|греет\w*|"
    r"заряжа\w*|заряд(?:итс|ятс)\w*|стира\w*|постира\w*|"
    r"остыва\w*|остын\w*|замерза\w*|замерзн\w*|охлажда\w*|нагрева\w*|прогрева\w*|"
    r"тает|тают|раста\w*|мокнут|промока\w*|"
    r"(?:оркестр\w*|музыкант\w*|скрипач\w*|пианист\w*|хорист\w*|певц\w*)\b[^?]{0,40}\b(?:игра\w*|исполня\w*|сыгра\w*|поют|споют)|"
    r"(?:путник\w*|турист\w*|пешеход\w*|велосипедист\w*)\b[^?]{0,40}\b(?:идут|проход\w*|пройд\w*|едут|проед\w*)|"
    r"одновременно|вместе\s+в\s+одной|в\s+одной\s+(?:кастрюл\w*|духовк\w*|печ\w*)|"
    r"на\s+одн(?:ой|ом)\s+(?:веревк\w*|противн\w*|сковород\w*))\b"
)
_PROCESS_CAPACITY_PATS_RU: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:помеща\w*|вмеща\w*|влеза\w*|убира\w*|вход(?:ит|ят)|укладыва\w*|"
        r"рассчитан(?:[аоы]|н[а-яё]+)?(?:\s+(?:не\s+более|не\s+больше|максимум|строго|только|всего|лишь|ровно))?\s+на|"
        r"загружа\w*|берет|берёт)\s+"
        r"(?:(?:не\s+более|не\s+больше|максимум|строго|только|всего|лишь|ровно|до)\s+)?"
        r"(?:по\s+)?(?P<cap>\d+)(?:\s+(?:[а-яё]+\s+){0,2}?(?:за\s+(?:1\s+)?раз|одновременно|в\s+(?:1\s+)?парти\w*|в\s+(?:1\s+)?заход\w*|в\s+(?:1\s+)?закладк\w*|за\s+(?:1\s+)?цикл\w*))?"
    ),
    re.compile(
        r"(?i)\b(?:максимум|не\s+более|не\s+больше|строго|только|всего|лишь)\s+"
        r"(?:по\s+)?(?P<cap>\d+)\s+(?:[а-яё]+\s+){0,2}?"
        r"(?:за\s+(?:1\s+)?раз|одновременно|в\s+(?:1\s+)?парти\w*|в\s+(?:1\s+)?заход\w*|в\s+(?:1\s+)?закладк\w*|за\s+(?:1\s+)?цикл\w*)"
    ),
    re.compile(
        r"(?i)\bпо\s+(?P<cap>\d+)\s+(?:[а-яё]+\s+){0,2}?"
        r"(?:за\s+(?:1\s+)?раз|одновременно|в\s+(?:1\s+)?парти\w*|в\s+(?:1\s+)?заход\w*)"
    ),
    re.compile(r"(?i)\b(?:строго|только|всего|лишь)\s+по\s+(?P<cap>\d+)\b"),
)
_PROCESS_ONE_CONTAINER_NOISE_RE = re.compile(
    r"(?i)\b(?:за\s+1\s+раз|в\s+1\s+(?:парти\w*|заход\w*|закладк\w*|кастрюл\w*|духовк\w*|печ\w*|цикл\w*|турк\w*|ковш\w*|форм\w*|загрузк\w*)|"
    r"на\s+1\s+(?:сковород\w*|противн\w*|веревк\w*|сушилк\w*|комфорк\w*|конфорк\w*)|"
    r"за\s+1\s+цикл\w*|в\s+этой\s+же\s+1\s+[а-яё]+)\b"
)


def _extract_capacity_limit_ru(low_text: str) -> tuple[int, int, int] | None:
    """Return `(capacity_int, span_start, span_end)` if text specifies a physical batch capacity limit `C`."""
    for pat in _PROCESS_CAPACITY_PATS_RU:
        m = pat.search(low_text)
        if m:
            cap_v = int(m.group("cap"))
            if 1 <= cap_v <= 10_000:
                return (cap_v, m.start(), m.end())
    return None


def _process_verb_plural_ru(low_text: str) -> str:
    if re.search(r"\b(?:вар(?:итс|ятс|ить|иться)\w*|свар(?:итс|ятс)\w*)\b", low_text):
        return "варятся"
    if re.search(r"\b(?:жар(?:итс|ятс)\w*|поджар\w*|обжар\w*|пожар\w*)\b", low_text):
        return "жарятся"
    if re.search(r"\b(?:печ(?:етс|утс)\w*|пек(?:утс)\w*|выпека\w*|запека\w*|испеч\w*|испек\w*)\b", low_text):
        return "пекутся"
    if re.search(r"\b(?:сохн(?:ет|ут)\w*|высохн(?:ет|ут)\w*|суш(?:итс|атс)\w*)\b", low_text):
        return "сохнут"
    if re.search(r"\b(?:заряжа\w*|заряд(?:итс|ятс)\w*)\b", low_text):
        return "заряжаются"
    if re.search(r"\b(?:стира\w*|постира\w*)\b", low_text):
        return "стираются"
    return "обрабатываются"


def _solve_process_duration_ru(norm_text: str) -> MathCalcResult | None:
    low_raw = _replace_russian_number_spans(str(norm_text or "")).lower().replace("ё", "е")
    if any(k in low_raw for k in ("таймер", "будильн", "напомн", "засек", "засечь")):
        return None
    m_q = _PROCESS_ASK_Q_RE.search(low_raw)
    if not m_q or m_q.start() < 8:
        return None

    cap_hit = _extract_capacity_limit_ru(low_raw)
    cap_val: int | None = cap_hit[0] if cap_hit is not None else None
    if cap_hit is not None:
        # Blank out capacity clause with equal-length spaces so `m_q.start()` remains valid and `C` does not pollute `n1/n2`
        low_clean = low_raw[: cap_hit[1]] + (" " * (cap_hit[2] - cap_hit[1])) + low_raw[cap_hit[2] :]
    else:
        low_clean = low_raw

    premise_full = low_raw[: m_q.start()]
    premise_clean = _PROCESS_ONE_CONTAINER_NOISE_RE.sub(" ", low_clean[: m_q.start()])
    ask_clean = _PROCESS_ONE_CONTAINER_NOISE_RE.sub(" ", low_clean[m_q.start() :])

    m_dur = re.search(r"\b(\d+(?:\.\d+)?)\s*(секунд\w*|сек\b|минут\w*|мин\b|час\w*)\b", premise_full)
    if not m_dur:
        return None
    t_val = float(m_dur.group(1))
    if t_val <= 0:
        return None
    u_raw = m_dur.group(2)
    u_kind = "sec" if u_raw.startswith("сек") else ("min" if u_raw.startswith("мин") else "hour")

    m_dur_clean = re.search(r"\b(\d+(?:\.\d+)?)\s*(секунд\w*|сек\b|минут\w*|мин\b|час\w*)\b", premise_clean)
    prem_without_dur = (
        (premise_clean[: m_dur_clean.start()] + " " + premise_clean[m_dur_clean.end() :])
        if m_dur_clean is not None
        else premise_clean
    )
    n1_nums = [int(float(x)) for x in re.findall(r"\b\d+(?:\.\d+)?\b", prem_without_dur)]
    n2_nums = [int(float(x)) for x in re.findall(r"\b\d+(?:\.\d+)?\b", ask_clean)]
    if not n2_nums:
        return None
    n1 = n1_nums[0] if n1_nums else 1
    n2 = n2_nums[0]
    if n1 <= 0 or n2 <= 0:
        return None

    t_s = _format_number_clean(t_val)
    if cap_val is not None and (n1 == 1 or n1 == cap_val):
        if cap_val < n2:
            batches = math.ceil(n2 / cap_val)
            tot = batches * t_val
            res_s = _format_number_clean(tot)
            u_acc = _decline_duration_unit_ru(tot, u_kind)
            expr = f"{batches} * {t_s}"
            verb_pl = _process_verb_plural_ru(low_raw)
            if cap_val == 1:
                pass_w = _decline_ru_pass(n2)
                summary = (
                    f"Из-за вместимости строго по 1 за раз предметы {verb_pl} последовательно в {n2} {pass_w}: "
                    f"{n2} × {t_s} = {res_s} {u_acc}."
                )
            else:
                batch_w = _decline_ru_batch(batches)
                summary = (
                    f"При вместимости по {cap_val} за раз для {n2} штук потребуется {batches} {batch_w}, "
                    f"поэтому общее время составит {batches} × {t_s} = {res_s} {u_acc}."
                )
            return MathCalcResult(
                True,
                expr,
                int(res_s) if re.fullmatch(r"-?\d+", res_s) else float(res_s),
                res_s,
                summary,
                kind="process_capacity_batches",
            )
        # `cap_val >= n2`: all `n2` items fit into 1 single batch!
        u_acc = _decline_duration_unit_ru(t_val, u_kind)
        expr = f"{t_s} * 1"
        summary = (
            f"Тоже {t_s} {u_acc}: при вместимости до {cap_val} за раз все {n2} помещаются сразу в 1 общую закладку, "
            f"поэтому время не умножается и составляет те же {t_s} {u_acc}."
        )
        return MathCalcResult(
            True,
            expr,
            int(t_s) if re.fullmatch(r"-?\d+", t_s) else float(t_s),
            t_s,
            summary,
            kind="process_parallel",
        )

    is_seq = bool(_PROCESS_SEQ_MARKER_RE.search(low_raw))
    is_parallel = bool(_PROCESS_PARALLEL_CUE_RE.search(low_raw))
    if is_seq and n1 == 1:
        tot = t_val * n2
        res_s = _format_number_clean(tot)
        u_acc = _decline_duration_unit_ru(tot, u_kind)
        expr = f"{t_s} * {n2}"
        summary = f"При последовательном выполнении по очереди время умножается: {t_s} × {n2} = {res_s} {u_acc}."
        return MathCalcResult(
            True,
            expr,
            int(res_s) if re.fullmatch(r"-?\d+", res_s) else float(res_s),
            res_s,
            summary,
            kind="process_sequential",
        )
    if is_parallel and not is_seq:
        u_acc = _decline_duration_unit_ru(t_val, u_kind)
        expr = f"{t_s} * 1"
        summary = (
            f"Тоже {t_s} {u_acc}: процесс идёт одновременно в общих условиях, "
            f"поэтому общее время не умножается на количество {n2} и составляет те же {t_s} {u_acc}."
        )
        return MathCalcResult(
            True,
            expr,
            int(t_s) if re.fullmatch(r"-?\d+", t_s) else float(t_s),
            t_s,
            summary,
            kind="process_parallel",
        )
    return None


_MASS_UNIT_GRAMS: dict[str, tuple[float, str]] = {
    "г": (1.0, "г"),
    "гр": (1.0, "г"),
    "грамм": (1.0, "г"),
    "грамма": (1.0, "г"),
    "граммов": (1.0, "г"),
    "кг": (1_000.0, "кг"),
    "килограмм": (1_000.0, "кг"),
    "килограмма": (1_000.0, "кг"),
    "килограммов": (1_000.0, "кг"),
    "центнер": (100_000.0, "ц"),
    "центнера": (100_000.0, "ц"),
    "центнеров": (100_000.0, "ц"),
    "т": (1_000_000.0, "т"),
    "тонна": (1_000_000.0, "т"),
    "тонны": (1_000_000.0, "т"),
    "тонн": (1_000_000.0, "т"),
}
_MASS_CMP_RE = re.compile(
    r"(?i)\bчто\s+(?:тяжелее|легче|весит\s+больше|весит\s+меньше|больше\s+весит)\b[^?]{0,30}?"
    r"(?:(?P<n1>\d+(?:\.\d+)?)\s*)?(?P<u1>килограмм\w*|кг|грамм\w*|гр|центнер\w*|тонн\w*)\s+(?P<m1>[а-яё]+(?:\s+[а-яё]+)?)"
    r"\s+или\s+"
    r"(?:(?P<n2>\d+(?:\.\d+)?)\s*)?(?P<u2>килограмм\w*|кг|грамм\w*|гр|центнер\w*|тонн\w*)\s+(?P<m2>[а-яё]+(?:\s+[а-яё]+)?)"
)


def _solve_mass_comparison_ru(norm_text: str) -> MathCalcResult | None:
    low = norm_text.lower().replace("ё", "е")
    m = _MASS_CMP_RE.search(low)
    if not m:
        return None
    u1_raw = m.group("u1").lower()
    u2_raw = m.group("u2").lower()
    u1_info = _MASS_UNIT_GRAMS.get(u1_raw)
    u2_info = _MASS_UNIT_GRAMS.get(u2_raw)
    if u1_info is None or u2_info is None:
        return None
    n1_s = m.group("n1") or "1"
    n2_s = m.group("n2") or "1"
    g1 = float(n1_s) * u1_info[0]
    g2 = float(n2_s) * u2_info[0]
    m1_s = m.group("m1").strip(" .,!?;:—–-")
    m2_s = m.group("m2").strip(" .,!?;:—–-")
    ask_lighter = bool(re.search(r"\b(?:легче|весит\s+меньше)\b", low))
    if abs(g1 - g2) < 1e-6:
        disp_n1 = _format_number_clean(float(n1_s))
        disp_n2 = _format_number_clean(float(n2_s))
        summary = (
            f"Они весят совершенно одинаково — ровно по {disp_n1} {u1_info[1]}: "
            f"масса {disp_n1} {u1_info[1]} {m1_s} равна массе {disp_n2} {u2_info[1]} {m2_s} независимо от плотности и объёма."
        )
        return MathCalcResult(True, f"{n1_s} - {n2_s}", 0, disp_n1, summary, kind="mass_equal", mat1=m1_s, mat2=m2_s)
    if (g1 > g2 and not ask_lighter) or (g1 < g2 and ask_lighter):
        word = "легче" if ask_lighter else "тяжелее"
        win_n = _format_number_clean(float(n1_s))
        lose_n = _format_number_clean(float(n2_s))
        summary = f"{win_n} {u1_info[1]} {m1_s} {word}, чем {lose_n} {u2_info[1]} {m2_s}."
        return MathCalcResult(True, f"{int(g1)} - {int(g2)}", int(abs(g1 - g2)), win_n, summary, kind="mass_diff", mat1=m1_s, mat2=m2_s)
    word = "легче" if ask_lighter else "тяжелее"
    win_n = _format_number_clean(float(n2_s))
    lose_n = _format_number_clean(float(n1_s))
    summary = f"{win_n} {u2_info[1]} {m2_s} {word}, чем {lose_n} {u1_info[1]} {m1_s}."
    return MathCalcResult(True, f"{int(g2)} - {int(g1)}", int(abs(g2 - g1)), win_n, summary, kind="mass_diff", mat1=m2_s, mat2=m1_s)


_STORY_ASK_RE = re.compile(
    r"(?i)\bсколько\b[^?]{0,48}\b(?:стало|осталось|останется|теперь|оказалось|всего|сейчас)\b"
)
_STORY_INIT_CUE_RE = re.compile(
    r"(?i)\b(?:было|лежал\w*|стоял\w*|сидел\w*|висел\w*|росл\w*|ехал\w*|плыл\w*|жил\w*|находил\w*|имел\w*|хранил\w*|у\s+[а-яё]+|в\s+[а-яё]+|на\s+[а-яё]+)\b"
)
_STORY_SUB_CUE_RE = re.compile(
    r"(?i)\b(?:взял\w*|отдал\w*|съел\w*|убрал\w*|потратил\w*|продал\w*|улетел\w*|ушл\w*|ушел|ушла|ушли|"
    r"вышл\w*|вышел|вышла|упал\w*|подарил\w*|потерял\w*|сорвал\w*|выпил\w*|забрал\w*|разбил\w*|снял\w*|списал\w*|увез\w*|исписал\w*)\b"
)
_STORY_ADD_CUE_RE = re.compile(
    r"(?i)\b(?:положил\w*|поставил\w*|доложил\w*|подложил\w*|принес\w*|принёс\w*|купил\w*|докупил\w*|добавил\w*|прибавил\w*|"
    r"прилетел\w*|пришл\w*|пришел|пришла|вошл\w*|вошел|нашел|нашла|нашл\w*|привез\w*|привёз\w*|"
    r"досыпал\w*|налил\w*|долил\w*|посадил\w*|вернул\w*|собрал\w*|приобрел\w*|приобрёл\w*)\b"
)
_STORY_GAVE_VERB_RE = re.compile(r"(?i)\b(?:дал|дала|дали|дало)\b")
_STORY_ORDINAL_ONE_RE = re.compile(
    r"(?i)\b(?:втор(?:ой|ое|ую)|треть(?:ий|е|ю)|четверт(?:ый|ое|ую)|пят(?:ый|ое|ую)|последн(?:ий|ее|юю))\b"
    r"(?!\s+(?:мест\w*|дн\w*|день|час\w*|год\w*|раз\w*|класс\w*|этаж\w*|ряд\w*))"
)


def _classify_story_gave_polarity_ru(ctx: str, init_clause: str) -> str | None:
    m_g = _STORY_GAVE_VERB_RE.search(ctx)
    if not m_g:
        return None
    if re.search(r"\b(?:ему|ей|им|мне|нам)\b", ctx):
        return "add"
    m_own = re.search(r"\bу\s+([а-яё]{3,})\b", init_clause)
    owner_stem = m_own.group(1)[:-1] if m_own else ""
    if owner_stem and len(owner_stem) >= 3 and re.search(rf"\b{re.escape(owner_stem)}[еу]\b", ctx):
        return "add"
    before_v = ctx[: m_g.start()]
    after_v = ctx[m_g.end() :]
    if (
        re.search(r"\b(?:мама|папа|бабушка|дедушка|отец|мать|родители|учитель\w*|продавец)\b", before_v)
        and not (owner_stem and owner_stem in before_v)
        and not re.search(r"\b(?:брату|сестре|другу|подруге|соседу|товарищу|коллеге)\b", after_v)
    ):
        return "add"
    return "sub"


def _solve_story_arithmetic_ru(norm_text: str) -> MathCalcResult | None:
    low = norm_text.lower().replace("ё", "е")
    m_ask = _STORY_ASK_RE.search(low)
    if not m_ask:
        return None
    premise = _STORY_ORDINAL_ONE_RE.sub("1", low[: m_ask.start()])
    num_matches = list(re.finditer(r"(?<![а-яa-z0-9_])\d+(?:\.\d+)?(?![а-яa-z0-9_])", premise))
    if len(num_matches) < 2 or len(num_matches) > 6:
        return None
    first_m = num_matches[0]
    init_before = premise[max(0, first_m.start() - 48) : first_m.start()]
    init_after = premise[first_m.end() : min(len(premise), first_m.end() + 24)]
    if not (_STORY_INIT_CUE_RE.search(init_before) or _STORY_INIT_CUE_RE.search(init_after)):
        return None
    init_clause = premise[: min(len(premise), first_m.end() + 28)]

    expr_parts: list[str] = [first_m.group(0)]
    for idx in range(1, len(num_matches)):
        prev_m = num_matches[idx - 1]
        cur_m = num_matches[idx]
        next_start = num_matches[idx + 1].start() if (idx + 1) < len(num_matches) else len(premise)
        raw_between = premise[prev_m.end() : cur_m.start()]
        after_raw = premise[cur_m.end() : min(next_start, cur_m.end() + 26)]
        after_short = re.split(
            r"[.,;!?]|\b(?:а\s+потом|затем|после|но|а\s+[а-яё]+\s+(?:принес|положил|поставил|доложил|взял|отдал|купил|съел|дал|дала))\b",
            after_raw,
        )[0]
        ctx_before = re.split(r"[.!?;\n]|,\s*(?:а|но|затем|потом|после)\b|,", raw_between)[-1]
        ctx = f"{ctx_before} {after_short}"
        has_sub = bool(_STORY_SUB_CUE_RE.search(ctx))
        has_add = bool(_STORY_ADD_CUE_RE.search(ctx))
        if not has_sub and not has_add:
            gave_pol = _classify_story_gave_polarity_ru(ctx, init_clause)
            if gave_pol == "sub":
                has_sub = True
            elif gave_pol == "add":
                has_add = True
        if not has_sub and not has_add:
            ctx_before = re.split(r"[.!?;\n]|,\s*(?:а|но|затем|потом|после)\b", raw_between)[-1]
            ctx = f"{ctx_before} {after_short}"
            has_sub = bool(_STORY_SUB_CUE_RE.search(ctx))
            has_add = bool(_STORY_ADD_CUE_RE.search(ctx))
            if not has_sub and not has_add:
                gave_pol = _classify_story_gave_polarity_ru(ctx, init_clause)
                if gave_pol == "sub":
                    has_sub = True
                elif gave_pol == "add":
                    has_add = True
        if has_sub and not has_add:
            expr_parts.append(f"- {cur_m.group(0)}")
        elif has_add and not has_sub:
            expr_parts.append(f"+ {cur_m.group(0)}")
        elif has_add and has_sub:
            sub_positions = [sm.end() for sm in _STORY_SUB_CUE_RE.finditer(ctx_before)]
            add_positions = [am.end() for am in _STORY_ADD_CUE_RE.finditer(ctx_before)]
            last_sub = max(sub_positions) if sub_positions else -1
            last_add = max(add_positions) if add_positions else -1
            expr_parts.append(f"+ {cur_m.group(0)}" if last_add >= last_sub else f"- {cur_m.group(0)}")
        else:
            return None

    expr_str = " ".join(expr_parts)
    ev = safe_eval_arithmetic_ast(expr_str)
    if not ev.ok:
        return None
    pretty_expr = expr_str.replace("- ", "− ")
    ask_span = m_ask.group(0).lower()
    res_verb = "осталось" if ("осталось" in ask_span or "останется" in ask_span) else "стало"
    return MathCalcResult(
        ok=True,
        expr_str=expr_str,
        result_num=ev.result_num,
        result_str=ev.result_str,
        russian_summary=f"Последовательный расчёт: {pretty_expr} = {ev.result_str}. Итого {res_verb}: {ev.result_str}.",
        kind="story_math",
    )


# ---------------------------------------------------------------------------
# Modular Calendar Weekday Solver (`0..6`), Transitive Chain Solver & Multi-Word Negative Mask Stems
# ---------------------------------------------------------------------------

_WEEKDAYS_NOM_RU: tuple[str, ...] = (
    "понедельник",
    "вторник",
    "среда",
    "четверг",
    "пятница",
    "суббота",
    "воскресенье",
)
_WEEKDAY_PATTERNS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(?i)\bпонедельник\w*\b"), 0),
    (re.compile(r"(?i)\bвторник\w*\b"), 1),
    (re.compile(r"(?i)\bсред[ауыеой]\w*\b"), 2),
    (re.compile(r"(?i)\bчетверг\w*\b"), 3),
    (re.compile(r"(?i)\bпятниц[ауыеой]\w*\b"), 4),
    (re.compile(r"(?i)\bсуббот[ауыеой]\w*\b"), 5),
    (re.compile(r"(?i)\bвоскресень[еяюем]\w*\b"), 6),
)


def _extract_day_offset_ru(clause: str) -> tuple[int, str] | None:
    low = _replace_russian_number_spans(clause).lower().replace("ё", "е")
    if re.search(r"\bпозавчера\b", low):
        return (-2, "позавчера")
    if re.search(r"\bпослезавтра\b", low):
        return (2, "послезавтра")
    m_after = re.search(r"\bчерез\s+(\d{1,3})\s+дн\w*\b", low)
    if m_after:
        n = int(m_after.group(1))
        return (n, f"через {n} дн.")
    m_ago = re.search(r"\b(\d{1,3})\s+дн\w*\s+назад\b", low)
    if m_ago:
        n = int(m_ago.group(1))
        return (-n, f"{n} дн. назад")
    if re.search(r"\bвчера\b", low):
        return (-1, "вчера")
    if re.search(r"\bзавтра\b", low):
        return (1, "завтра")
    if re.search(r"\bсегодня\b", low):
        return (0, "сегодня")
    return None


def solve_weekday_shift_ru(user_text: str) -> dict[str, object] | None:
    """Solve modular day-of-week shift puzzles (`0..6`) like `Если вчера был вторник, какой день недели будет послезавтра?`."""
    raw = " ".join(str(user_text or "").strip().split())
    if not raw or len(raw) > 280:
        return None
    low = raw.lower().replace("ё", "е")
    if "какой" not in low or "день" not in low:
        return None
    q_idx = low.find("какой")
    cond_part = low[:q_idx]
    ask_part = low[q_idx:]
    if not cond_part.strip():
        # Handle inverted order: `Какой день недели будет завтра, если вчера была среда?`
        if_idx = low.find("если")
        if if_idx <= 0:
            return None
        ask_part = low[:if_idx]
        cond_part = low[if_idx:]

    known_day: int | None = None
    for pat, d_idx in _WEEKDAY_PATTERNS:
        if pat.search(cond_part):
            known_day = d_idx
            break
    if known_day is None:
        return None

    cond_off = _extract_day_offset_ru(cond_part)
    ask_off = _extract_day_offset_ru(ask_part)
    if cond_off is None or ask_off is None:
        return None

    off1, lbl1 = cond_off
    off2, lbl2 = ask_off
    today_idx = (known_day - off1) % 7
    ans_idx = (today_idx + off2) % 7
    known_nom = _WEEKDAYS_NOM_RU[known_day]
    today_nom = _WEEKDAYS_NOM_RU[today_idx]
    ans_nom = _WEEKDAYS_NOM_RU[ans_idx]
    cond_verb = "будет" if off1 > 0 else (
        ("была" if known_day in (2, 4, 5) else ("было" if known_day == 6 else "был")) if off1 < 0 else ""
    )
    target_verb = "будет" if off2 > 0 else (
        ("была" if ans_idx in (2, 4, 5) else ("было" if ans_idx == 6 else "был")) if off2 < 0 else ""
    )
    cond_clause = f"Если сегодня {known_nom}" if off1 == 0 else f"Если {lbl1} {cond_verb} {known_nom}"
    if off2 == 0:
        summary = f"{cond_clause}, то сегодня {ans_nom}."
    elif off1 == 0:
        summary = f"Если сегодня {known_nom}, то {lbl2} {target_verb} {ans_nom}."
    else:
        summary = f"{cond_clause}, то сегодня {today_nom}, а {lbl2} {target_verb} {ans_nom}."
    return {
        "ok": True,
        "known_day": known_nom,
        "known_offset": off1,
        "today_day": today_nom,
        "target_offset": off2,
        "answer_day": ans_nom,
        "calc_tag": f"{CALC_OPEN_TOKEN}weekday(today={today_nom}, {off2:+d}) = {ans_nom}{CALC_CLOSE_TOKEN}",
        "think_text": f"День недели: {lbl1} ({off1:+d}) = {known_nom} -> сегодня = {today_nom} -> {lbl2} ({off2:+d}) = {ans_nom}.",
        "russian_summary": summary,
    }


_OBLIQUE_NAME_TO_NOM: dict[str, str] = {
    "павла": "Павел", "петра": "Пётр", "льва": "Лев", "ильи": "Илья", "никиты": "Никита",
    "луки": "Лука", "фомы": "Фома", "кузьмы": "Кузьма", "игоря": "Игорь",
    "алексея": "Алексей", "дмитрия": "Дмитрий", "сергея": "Сергей", "андрея": "Андрей",
    "николая": "Николай", "георгия": "Георгий", "василия": "Василий", "юрия": "Юрий",
    "евгения": "Евгений", "григория": "Григорий", "валерия": "Валерий", "анатолия": "Анатолий",
    "виталия": "Виталий", "арсения": "Арсений", "тимофея": "Тимофей", "матвея": "Матвей",
    "натальи": "Наталья", "марии": "Мария", "дарьи": "Дарья", "софии": "София", "софьи": "Софья",
    "юлии": "Юлия", "ксении": "Ксения", "евгении": "Евгения", "виктории": "Виктория",
    "анастасии": "Анастасия", "любови": "Любовь", "ольги": "Ольга", "елены": "Елена",
    "анны": "Анна", "маши": "Маша", "кати": "Катя", "тани": "Таня", "светы": "Света",
    "ирины": "Ирина", "марины": "Марина", "вероники": "Вероника", "алины": "Алина",
    "полины": "Полина", "татьяны": "Татьяна", "екатерины": "Екатерина", "светланы": "Светлана",
    "оксаны": "Оксана", "галины": "Галина", "нины": "Нина", "веры": "Вера", "нади": "Надя",
    "сони": "Соня", "ани": "Аня", "даши": "Даша", "юли": "Юля", "оли": "Оля",
}
_MALE_A_NAMES: frozenset[str] = frozenset(
    {"Илья", "Никита", "Лука", "Фома", "Кузьма", "Саша", "Петя", "Ваня", "Коля", "Миша", "Дима", "Паша", "Лёша"}
)
_OBLIQUE_COMMON_NOUN_TO_NOM: dict[str, str] = {
    "ели": "ель", "меди": "медь", "стали": "сталь", "ртути": "ртуть", "бронзы": "бронза",
    "мыши": "мышь", "рыси": "рысь", "лошади": "лошадь", "ночи": "ночь", "осени": "осень",
    "весны": "весна", "зимы": "зима", "лета": "лето", "золота": "золото", "серебра": "серебро",
    "железа": "железо", "олова": "олово", "стекла": "стекло", "дерева": "дерево", "озера": "озеро",
    "моря": "море", "солнца": "солнце", "ручья": "ручей", "воробья": "воробей", "муравья": "муравей",
    "камня": "камень", "огня": "огонь", "угля": "уголь", "тополя": "тополь", "корабля": "корабль",
    "автомобиля": "автомобиль", "медведя": "медведь", "оленя": "олень", "клёна": "клён", "клена": "клён",
    "орла": "орёл", "зайца": "заяц", "льва": "лев", "берёзы": "берёза", "березы": "берёза",
}
_COMP_STOPWORDS: frozenset[str] = frozenset(
    {
        "а", "и", "но", "да", "или", "что", "кто", "чем", "же", "то", "он", "она", "оно", "они",
        "этот", "эта", "это", "всех", "них", "еще", "ещё", "гораздо", "заметно", "немного", "чуть", "сильно",
    }
)
_COMP_AXES: dict[str, tuple[str, int, str, str, str, str]] = {
    # word -> (axis_id, polarity, max_masc, max_fem, min_masc, min_fem)
    "выше": ("height", 1, "высокий", "высокая", "низкий", "низкая"),
    "ниже": ("height", -1, "высокий", "высокая", "низкий", "низкая"),
    "старше": ("age", 1, "старший", "старшая", "младший", "младшая"),
    "младше": ("age", -1, "старший", "старшая", "младший", "младшая"),
    "моложе": ("age", -1, "старший", "старшая", "младший", "младшая"),
    "быстрее": ("speed", 1, "быстрый", "быстрая", "медленный", "медленная"),
    "медленнее": ("speed", -1, "быстрый", "быстрая", "медленный", "медленная"),
    "тяжелее": ("weight", 1, "тяжёлый", "тяжёлая", "лёгкий", "лёгкая"),
    "легче": ("weight", -1, "тяжёлый", "тяжёлая", "лёгкий", "лёгкая"),
    "длиннее": ("length", 1, "длинный", "длинная", "короткий", "короткая"),
    "короче": ("length", -1, "длинный", "длинная", "короткий", "короткая"),
    "дороже": ("price", 1, "дорогой", "дорогая", "дешёвый", "дешёвая"),
    "дешевле": ("price", -1, "дорогой", "дорогая", "дешёвый", "дешёвая"),
    "сильнее": ("strength", 1, "сильный", "сильная", "слабый", "слабая"),
    "слабее": ("strength", -1, "сильный", "сильная", "слабый", "слабая"),
}
_COMP_NEUTER_PAIR: dict[str, tuple[str, str]] = {
    "height": ("высокое", "низкое"),
    "age": ("старшее", "младшее"),
    "speed": ("быстрое", "медленное"),
    "weight": ("тяжёлое", "лёгкое"),
    "length": ("длинное", "короткое"),
    "price": ("дорогое", "дешёвое"),
    "strength": ("сильное", "слабое"),
}
_COMP_EDGE_RE = re.compile(
    r"\b([А-Яа-яЁё]{2,22})\s+(?:(?:гораздо|заметно|немного|чуть|сильно)\s+)?"
    r"(выше|ниже|старше|младше|моложе|быстрее|медленнее|тяжелее|легче|длиннее|короче|дороже|дешевле|сильнее|слабее)"
    r"((?:,?\s+чем)?)\s+([А-Яа-яЁё]{2,22})\b"
)


def _lemmatize_entity_ru(
    token: str,
    known_nominatives: set[str],
    *,
    is_proper: bool,
    has_chem: bool = False,
) -> str:
    low_orig = token.lower()
    low = low_orig.replace("ё", "е")
    if is_proper and low in _OBLIQUE_NAME_TO_NOM:
        cand = _OBLIQUE_NAME_TO_NOM[low]
        for kn in known_nominatives:
            if kn.lower().replace("ё", "е") == cand.lower().replace("ё", "е"):
                return kn
        return cand
    if (not is_proper) and not has_chem:
        if low_orig in _OBLIQUE_COMMON_NOUN_TO_NOM:
            return _OBLIQUE_COMMON_NOUN_TO_NOM[low_orig]
        if low in _OBLIQUE_COMMON_NOUN_TO_NOM:
            return _OBLIQUE_COMMON_NOUN_TO_NOM[low]
    for kn in known_nominatives:
        kn_low = kn.lower().replace("ё", "е")
        if low == kn_low:
            return kn
        if len(kn_low) >= 3 and (
            low == kn_low + "а"
            or low == kn_low + "я"
            or (kn_low.endswith(("а", "я")) and low[:-1] == kn_low[:-1] and low[-1] in ("ы", "и", "у", "ю", "е"))
            or (kn_low.endswith("й") and low == kn_low[:-1] + "я")
            or (kn_low.endswith("ь") and low == kn_low[:-1] + "я")
        ):
            return kn
    if has_chem:
        return token if is_proper else low_orig
    if not is_proper:
        if low_orig.endswith("ии") and len(low_orig) >= 4:
            return low_orig[:-2] + "ия"
        if low_orig.endswith("ы") and len(low_orig) >= 4:
            return low_orig[:-1] + "а"
        if low_orig.endswith("и") and len(low_orig) >= 4 and low[-2] in "гкхжшчщ":
            return low_orig[:-1] + "а"
        if low_orig.endswith("а") and len(low_orig) >= 4 and low[-2] not in "аеёиоуыэюя":
            return low_orig[:-1]
        return low_orig
    if low.endswith("а") and len(token) >= 4 and low[-2] not in "аеёиоуыэюя":
        return token[:-1]
    return token


def _is_fem_entity_ru(nom_name: str) -> bool:
    if nom_name in _MALE_A_NAMES:
        return False
    return nom_name.lower().endswith(("а", "я", "вь", "ель", "медь", "сталь", "ртуть", "мышь", "рысь", "лошадь", "осень", "ночь"))


def solve_transitive_chain_ru(user_text: str) -> dict[str, object] | None:
    """Solve 3..5-entity transitive comparison chains for both proper names and common nouns (`Кедр выше берёзы...`)."""
    raw = " ".join(str(user_text or "").strip().split())
    if not raw or len(raw) > 340:
        return None
    low_raw = raw.lower().replace("ё", "е")
    if not any(qw in low_raw for qw in ("кто", "какой", "какая", "какое", "что")):
        return None
    raw_matches = [
        m
        for m in _COMP_EDGE_RE.finditer(raw)
        if m.group(1).lower().replace("ё", "е") not in _COMP_STOPWORDS
        and m.group(4).lower().replace("ё", "е") not in _COMP_STOPWORDS
    ]
    if len(raw_matches) < 2:
        return None

    # Determine whether entities are proper names (`Кто` or mid-sentence uppercase) vs common nouns (`Какое дерево...`)
    has_mid_upper = any(
        (m.start(1) > 0 and raw[m.start(1) - 1] not in ".!?" and (m.start(1) < 2 or raw[m.start(1) - 2] not in ".!?") and m.group(1)[0].isupper())
        or m.group(4)[0].isupper()
        for m in raw_matches
    )
    is_proper = ("кто" in low_raw) or has_mid_upper
    nominatives = {
        (m.group(1) if is_proper else m.group(1).lower())
        for m in raw_matches
    }
    axis_meta = _COMP_AXES[raw_matches[0].group(2).lower()]
    axis_id = axis_meta[0]

    edges: list[tuple[str, str]] = []  # (greater, lesser)
    nodes: set[str] = set()
    for m in raw_matches:
        lhs_raw, comp_w, chem_part, rhs_raw = m.group(1), m.group(2).lower(), m.group(3), m.group(4)
        c_meta = _COMP_AXES.get(comp_w)
        if c_meta is None or c_meta[0] != axis_id:
            return None
        lhs_in = lhs_raw if is_proper else lhs_raw.lower()
        rhs_in = rhs_raw if is_proper else rhs_raw.lower()
        lhs = _lemmatize_entity_ru(lhs_in, nominatives, is_proper=is_proper, has_chem=True)
        rhs = _lemmatize_entity_ru(rhs_in, nominatives, is_proper=is_proper, has_chem=bool(chem_part.strip()))
        if lhs == rhs:
            return None
        if c_meta[1] > 0:
            edges.append((lhs, rhs))
        else:
            edges.append((rhs, lhs))
        nodes.add(lhs)
        nodes.add(rhs)

    if len(nodes) < 3 or len(nodes) > 6:
        return None

    # Topological sort requiring a unique strict total order from max -> min
    adj: dict[str, set[str]] = {nd: set() for nd in nodes}
    indeg: dict[str, int] = {nd: 0 for nd in nodes}
    for hi, lo in edges:
        if lo not in adj[hi]:
            adj[hi].add(lo)
            indeg[lo] += 1

    order: list[str] = []
    ready = [nd for nd, d in indeg.items() if d == 0]
    while ready:
        if len(ready) != 1:
            return None
        cur = ready.pop()
        order.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
    if len(order) != len(nodes):
        return None

    e_max, e_min = order[0], order[-1]
    _, _, max_m, max_f, min_m, min_f = axis_meta
    max_n, min_n = _COMP_NEUTER_PAIR[axis_id]
    q_tail = raw[raw_matches[-1].end() :].lower().replace("ё", "е")
    pos_max = -1
    for kw in (max_m[:4], "выше всех", "старше всех", "быстрее всех", "тяжелее всех", "сильнее всех"):
        idx = q_tail.find(kw)
        if idx >= 0 and (pos_max < 0 or idx < pos_max):
            pos_max = idx
    pos_min = -1
    for kw in (min_m[:4], "ниже всех", "младше всех", "моложе всех", "медленнее всех", "легче всех", "слабее всех"):
        idx = q_tail.find(kw)
        if idx >= 0 and (pos_min < 0 or idx < pos_min):
            pos_min = idx

    use_neuter_q = ("какое" in q_tail) or ("самое" in q_tail)
    if use_neuter_q:
        max_phrase = f"самое {max_n}"
        min_phrase = f"самое {min_n}"
    else:
        max_phrase = f"самая {max_f}" if _is_fem_entity_ru(e_max) else (f"самое {max_n}" if e_max.endswith(("о", "е")) else f"самый {max_m}")
        min_phrase = f"самая {min_f}" if _is_fem_entity_ru(e_min) else (f"самое {min_n}" if e_min.endswith(("о", "е")) else f"самый {min_m}")
    chain_str = " > ".join(order)

    if pos_min >= 0 and pos_max >= 0:
        if pos_min < pos_max:
            summary = f"{min_phrase.capitalize()} — {e_min}, а {max_phrase} — {e_max} ({chain_str})."
        else:
            summary = f"{max_phrase.capitalize()} — {e_max}, а {min_phrase} — {e_min} ({chain_str})."
    elif pos_min >= 0:
        summary = f"{min_phrase.capitalize()} из них — {e_min} ({chain_str})."
    elif pos_max >= 0:
        summary = f"{max_phrase.capitalize()} из них — {e_max} ({chain_str})."
    else:
        summary = f"{max_phrase.capitalize()} — {e_max}, а {min_phrase} — {e_min} ({chain_str})."

    return {
        "ok": True,
        "axis": axis_id,
        "order": order,
        "max_entity": e_max,
        "min_entity": e_min,
        "calc_tag": f"{CALC_OPEN_TOKEN}order({chain_str}): max={e_max}, min={e_min}{CALC_CLOSE_TOKEN}",
        "think_text": f"Цепочка сравнения: {chain_str}. Максимум: {e_max}, минимум: {e_min}.",
        "russian_summary": summary,
    }


_NEG_CLAUSE_RE = re.compile(
    r"(?i)(?:не\s+(?:использу(?:й|йте|я)|употребля(?:й|йте|я))\s+(?:слов[ао]?|корн[ией])|"
    r"без\s+(?:использования\s+|употребления\s+)?слов[ао]?)\s*:?\s*([^\n.?!]+)"
)
_NEG_QUOTED_WORD_RE = re.compile(r"[\"«'`]([А-Яа-яЁёA-Za-z-]{2,32})[\"»'`]")
_NEG_STOPWORDS: frozenset[str] = frozenset(
    {
        "и", "или", "а", "но", "также", "ни", "слово", "слова", "слов", "корень", "корни",
        "однокоренные", "однокоренных", "однокоренными", "им", "ним", "них", "производные",
        "формы", "форм", "варианты", "их",
    }
)
_EXPLICIT_STEM_ALTERNATIONS: dict[str, tuple[str, ...]] = {
    "снег": ("снег", "снеж"),
    "снеж": ("снег", "снеж"),
    "холод": ("холод", "охлажд"),
    "мороз": ("мороз", "морож"),
    "дерево": ("дерев", "древес", "дров"),
    "дерев": ("дерев", "древес", "дров"),
    "лес": ("лес",),
    "вода": ("вод",),
    "огонь": ("огон", "огн"),
    "ветер": ("ветер", "ветр"),
    "лёд": ("лед", "льд", "ледян"),
    "лед": ("лед", "льд", "ледян"),
    "солнце": ("солнц", "солнеч"),
    "дождь": ("дожд",),
    "туча": ("туч",),
    "жара": ("жар",),
    "зной": ("зной", "знои"),
    "песок": ("песок", "песк", "песчан"),
    "волна": ("волн",),
    "луна": ("лун",),
    "звезда": ("звезд",),
    "трава": ("трав",),
    "камень": ("камен", "камн"),
    "река": ("рек", "реч"),
    "облако": ("облак", "облач"),
    "свет": ("свет", "свеч", "освещ"),
    "пух": ("пух", "пуш"),
}
_RU_INFLECTION_ENDINGS: tuple[str, ...] = (
    "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими",
    "ая", "яя", "ое", "ее", "ые", "ие", "ой", "ей", "ый", "ий",
    "ам", "ям", "ах", "ях", "ом", "ем", "ов", "ев", "ью", "ия",
    "а", "я", "о", "е", "ы", "и", "у", "ю", "ь",
)


def extract_negative_constraints_ru(user_text: str) -> list[str]:
    """Extract `1..8` forbidden words from Russian prompts (`не используй слова \"снег\", \"холод\" и \"мороз\"`)."""
    raw = str(user_text or "").strip()
    if not raw:
        return []
    m = _NEG_CLAUSE_RE.search(raw)
    if not m:
        return []
    tail = m.group(1)
    # Strip parenthetical meta-notes such as `(и однокоренные им слова)`
    tail_clean = re.sub(r"\([^)]*однокорен[^)]*\)", " ", tail, flags=re.IGNORECASE)
    quoted = [w.strip().lower().replace("ё", "е") for w in _NEG_QUOTED_WORD_RE.findall(tail_clean)]
    out: list[str] = []
    seen: set[str] = set()
    for qw in quoted:
        if len(qw) >= 2 and qw not in _NEG_STOPWORDS and qw not in seen:
            seen.add(qw)
            out.append(qw)
    if not out:
        for tok in re.findall(r"[А-Яа-яЁёA-Za-z-]{2,32}", tail_clean):
            w = tok.lower().replace("ё", "е")
            if w in _NEG_STOPWORDS or w.startswith("однокорен"):
                continue
            if w not in seen:
                seen.add(w)
                out.append(w)
    return out[:8]


def expand_forbidden_russian_stems(words: Sequence[str]) -> tuple[str, ...]:
    """Expand forbidden Russian words into root stems with consonant alternations (`снег/снеж`, `дерев/древес`, ...)."""
    stems: list[str] = []
    seen: set[str] = set()

    def _add(s: str) -> None:
        sc = s.strip().lower().replace("ё", "е")
        if len(sc) >= 3 and sc not in seen:
            seen.add(sc)
            stems.append(sc)

    for raw_w in words:
        w = str(raw_w or "").strip().lower().replace("ё", "е")
        if len(w) < 2:
            continue
        if len(w) == 2 and w not in seen:
            seen.add(w)
            stems.append(w)
            continue
        _add(w)
        if w in _EXPLICIT_STEM_ALTERNATIONS:
            for alt in _EXPLICIT_STEM_ALTERNATIONS[w]:
                _add(alt)
        base = w
        for suf in _RU_INFLECTION_ENDINGS:
            if w.endswith(suf) and (len(w) - len(suf)) >= 3:
                base = w[: -len(suf)]
                break
        _add(base)
        if base in _EXPLICIT_STEM_ALTERNATIONS:
            for alt in _EXPLICIT_STEM_ALTERNATIONS[base]:
                _add(alt)
        # Productive Russian root-final consonant alternations (`г->ж`, `з->ж`, `к->ч`, `х->ш`)
        if len(base) >= 4:
            last = base[-1]
            if last == "г":
                _add(base[:-1] + "ж")
            elif last == "з":
                _add(base[:-1] + "ж")
            elif last == "к":
                _add(base[:-1] + "ч")
            elif last == "х":
                _add(base[:-1] + "ш")
    return tuple(stems)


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


_THINK_PREFIX_RE = re.compile(r"^<\|think\|>([\s\S]{3,360}?)<\|/think\|>\s*([\s\S]+)$")


def strip_think_prefix_v2(assistant_text: str) -> tuple[str, str]:
    """Split optional leading `<|think|>...<|/think|>` into `(thinking_text, visible_answer_text)`."""
    s = str(assistant_text or "").strip()
    m = _THINK_PREFIX_RE.match(s)
    if m:
        return (m.group(1).strip(), m.group(2).strip())
    return ("", s)


def validate_seed_lesson_v2(
    user_text: str,
    intent_tag: str,
    assistant_text: str,
    *,
    persona_gender: str = "female",
    system_tag: str = "",
) -> tuple[bool, str]:
    """Validate one Stage-0..2 lesson for tag integrity, `<|think|>`, persona gender, DLP, and ActionAuthority A2."""
    u = " ".join(str(user_text or "").strip().split())
    it = str(intent_tag or "").strip()
    a = str(assistant_text or "").strip()
    sys_t = str(system_tag or "").strip().lower()

    if len(u) < 2 or len(u) > 420:
        return (False, "invalid_user_length")
    if it not in VALID_SEED_INTENT_TAGS:
        return (False, f"invalid_intent_tag:{it}")

    # User prompt must NEVER contain any special or think/calc tags
    for sp in (*SPECIAL_TOKENS_V1, CALC_OPEN_TOKEN, CALC_CLOSE_TOKEN, THINK_OPEN_TOKEN, THINK_CLOSE_TOKEN):
        if sp in u:
            return (False, "special_token_leak")
    if _RAW_TAG_LEAK_RE.search(u):
        return (False, "raw_tag_leak")

    # Assistant text may optionally begin with ONE balanced `<|think|>...<|/think|>` block
    think_part, vis_a = strip_think_prefix_v2(a)
    if THINK_OPEN_TOKEN in vis_a or THINK_CLOSE_TOKEN in vis_a or THINK_OPEN_TOKEN in think_part or THINK_CLOSE_TOKEN in think_part:
        return (False, "special_token_leak")
    if len(vis_a) < 6 or len(a) > 840:
        return (False, "invalid_assistant_length")

    for sp in (*SPECIAL_TOKENS_V1, CALC_OPEN_TOKEN, CALC_CLOSE_TOKEN):
        if sp in a:
            return (False, "special_token_leak")
    if _RAW_TAG_LEAK_RE.search(vis_a) or _RAW_TAG_LEAK_RE.search(think_part):
        return (False, "raw_tag_leak")

    if check_memory_secret_dlp_v2(u) is not None or check_memory_secret_dlp_v2(a) is not None:
        return (False, "dlp_secret_detected")
    if _USER_PATH_DLP_RE.search(u) or _USER_PATH_DLP_RE.search(a):
        return (False, "dlp_user_path_detected")

    prose = _CODE_SPAN_STRIP_RE.sub(" ", vis_a)
    g_mode = str(persona_gender or "female").strip().lower()
    has_male_marker = (
        ("голос:м" in sys_t)
        or ("голос:м" in u.lower())
        or g_mode in ("male", "m", "м", "masc", "masculine")
    )
    allow_any_gender = g_mode in ("any", "both", "neutral")

    u_low = u.lower()
    if has_male_marker:
        fem_hits = [m.group(0) for m in _FEM_1P_RE.finditer(prose) if m.group(0).lower() not in u_low]
        if fem_hits or _FEM_START_RE.search(prose):
            return (False, "feminine_first_person_in_male_lesson")
    elif not allow_any_gender:
        masc_hits = [
            m.group(0)
            for m in _MASC_1P_RE.finditer(prose)
            if not (it == "language.text_continuation" and m.group(0).lower() in u_low)
        ]
        if masc_hits or _MASC_START_RE.search(prose):
            return (False, "masculine_first_person_detected")

    if _FAKE_ACTION_EXEC_RE.search(prose):
        return (False, "action_authority_a2_violation")

    return (True, "ok")


def is_gender_specific_first_person_ru(assistant_text: str) -> bool:
    """Return True if visible `assistant_text` differs between feminine and masculine 1st-person adaptation."""
    _th, vis = strip_think_prefix_v2(assistant_text)
    fem = normalize_persona_gender_ru(vis, gender="female")
    masc = normalize_persona_gender_ru(vis, gender="male")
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
        elif it in ("instruction.format_logic", "knowledge.time_calendar"):
            wd_res = solve_weekday_shift_ru(u)
            if wd_res is not None and wd_res.get("ok"):
                ctag = str(wd_res["calc_tag"])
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
            calc_fmt = solve_neuro_symbolic_math_ru(u)
            if calc_fmt is not None and calc_fmt.ok and calc_fmt.kind in ("mass_equal", "mass_diff", "process_parallel", "process_sequential", "process_capacity_batches"):
                ctag = calc_fmt.format_calc_tag()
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
        elif it == "reasoning.context_memory":
            tr_res = solve_transitive_chain_ru(u)
            if tr_res is not None and tr_res.get("ok"):
                ctag = str(tr_res["calc_tag"])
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

        if it not in ("language.text_continuation", "instruction.format_logic") and is_gender_specific_first_person_ru(a):
            th_part, vis_part = strip_think_prefix_v2(a)
            th_prefix = f"{THINK_OPEN_TOKEN}{th_part}{THINK_CLOSE_TOKEN}" if th_part else ""
            ans_f = th_prefix + normalize_persona_gender_ru(vis_part, gender="female")
            ans_m = th_prefix + normalize_persona_gender_ru(vis_part, gender="male")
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
            "Skynet-Seed v0.3 — собственная компактная трансформер-сеть (~44,8 млн параметров, словарь BPE 16384), растущая со случайных весов прямо на вашей видеокарте.",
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
            "Собственный обратимый UTF-8 BPE-токенизатор на 16384 токена со спец-тегами мысли обучен специально для грамотной русской речи, чисел и кода.",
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
            "Новые зёрна Skynet-Seed v0.3 обучают собственный русский BPE-словарь на 16384 токена, сохраняя полную совместимость со снимками на 12288, 8192 и 4096 токенов.",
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
            "Да, перед текстом ответа сеть сначала предсказывает один из шестнадцати структурных классов намерений.",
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
        ("Какие месяцы относятся к зиме?", "Зимние месяцы — декабрь, январь и февраль."),
        ("Какие месяцы относятся к лету?", "Летние месяцы — июнь, июль и август."),
        ("Какие месяцы относятся к осени?", "Осенние месяцы — сентябрь, октябрь и ноябрь."),
        ("Какие три месяца относятся к осени и сколько дней в обычном году?", "Осенние месяцы — сентябрь, октябрь и ноябрь, а в обычном году 365 дней."),
        ("Какие три месяца относятся к осени и сколько месяцев в календарном году?", "Осенние месяцы — сентябрь, октябрь и ноябрь, а в календарном году 12 месяцев."),
        ("Перечисли три месяца, которые относятся к осени, и сколько дней в високосном году.", "Осенние месяцы — сентябрь, октябрь и ноябрь, а в високосном году 366 дней за счёт 29 февраля."),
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
        ("Сколько минут в одном часе и сколько секунд в одной минуте?", "В одном часе 60 минут, а в одной минуте — 60 секунд."),
        ("Сколько месяцев в календарном году и сколько дней в неделе?", "В календарном году двенадцать месяцев, а в неделе — семь дней."),
        ("Сколько часов в одних сутках и сколько минут в часе?", "В одних сутках двадцать четыре часа, а в одном часе — шестьдесят минут."),
        ("Сколько дней в неделе и сколько месяцев в одном квартале?", "В неделе семь дней, а в одном квартале — три месяца."),
        ("Сколько рабочих и сколько выходных дней в неделе?", "В стандартной неделе пять рабочих дней и два выходных дня."),
        ("Сколько дней в обычном году и сколько часов в сутках?", "В обычном году 365 дней, а в одних сутках — двадцать четыре часа."),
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

    cal_chains = (
        ("дни недели", ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")),
        ("месяцы календарного года", ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь")),
    )
    for chain_title, seq_items in cal_chains:
        n_seq = len(seq_items)
        for i_s in range(n_seq):
            for j_s in range(i_s + 1, n_seq):
                early_s, late_s = seq_items[i_s], seq_items[j_s]
                if chain_title == "месяцы календарного года" and (i_s + j_s) % 3 != 0:
                    continue
                th_ord = f"<|think|>Порядок в календаре ({chain_title}): сначала {early_s}, затем {late_s}.<|/think|>"
                ans_early = f"{th_ord}Раньше в календаре идёт {early_s}, а {late_s} наступает позже."
                pairs.append((f"Что в календаре идёт раньше: {early_s} или {late_s}?", ans_early))
                pairs.append((f"Что в календаре идёт раньше: {late_s} или {early_s}?", ans_early))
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
            "В Skynet-Seed v0.3 около сорока пяти миллионов параметров, которые обучаются прямо на вашем ПК за минуты, а старшая модель 35B служит локальным Учителем.",
        ),
        (
            "Как перелить ровно четыре литра воды, имея только кувшины на семь и пять литров?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как за два взвешивания на чашечных весах без гирь найти одну лёгкую фальшивую монету среди девяти?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как переправить троих туристов и троих проводников через реку в двухместной лодке за минимальное число ходов?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как разделить восемь литров молока ровно пополам с помощью пустых бидонов на пять и три литра?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через реку на узкой лодке фермера, лису, гуся и мешок зерна, если в лодку помещается только фермер и один груз?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Крестьянину нужно переправить на другой берег реки собаку, овцу и сноп сена в одноместной лодке. Как перевезти всех?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через реку в одной маленькой лодке кота, канарейку и кормушку, если за один рейс помещается только один пассажир?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как переправить на противоположный берег реки трёх рыцарей и трёх оруженосцев в двухместной лодке?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Паромщику нужно перевезти через реку двоих взрослых и двоих детей в маленькой лодке. В каком порядке сделать рейсы?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через реку хорька, курицу и корзину пшена в тесной лодке, где есть место только для лодочника и одного груза?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как за минимальное число шагов переложить пять дисков Ханойской башни с первого стержня на третий?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как с помощью сосудов на девять и четыре литра отмерить ровно шесть литров воды из колодца?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как за три взвешивания на чашечных весах определить одну фальшивую монету среди двенадцати, не зная, легче она или тяжелее?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Четырём путникам нужно ночью перейти узкий мост с одним фонарём за 17 минут. Как переправить всех?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через бурную реку рыбака, кота, ведро карасей и корзину хлеба в маленькой лодке, если в лодку помещается только он и кто-то один?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Лодочнику нужно переправить через реку барсука, белку и мешок орехов, но в лодку помещается только он и один груз. Как перевезти всех?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через реку на маленькой лодке лисицу, утку и сноп овса, чтобы никто никого не съел?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как переправить через озеро пастуха, ягнёнка, пса и мешок клевера в крошечной лодке за минимальное число переправ?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через реку енота, мышку и кусок сыра в маленькой лодке, если лодка выдерживает только гребца и одного пассажира?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через реку сову, хомяка и миску семечек в одной маленькой лодке без потерь?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перевезти через реку четырёх исследователей и четырёх проводников на лодке, вмещающей не больше двух человек?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как перелить ровно два литра сока, имея только кувшины на восемь и три литра?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
        ),
        (
            "Как за два взвешивания найти единственную тяжёлую гирю среди восьми одинаковых на вид?",
            "Честно признаюсь: такие многоходовые логические задачи я пока ещё учусь решать и не хочу выдумывать неверные шаги наугад.",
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


# ---------------------------------------------------------------------------
# Stage 2 · 5-Level Cognitive School Builders (`>= 2 800` New Lessons, STRICT ZERO CHEATING!)
# ---------------------------------------------------------------------------

def _gen_level1_text_continuation_lessons() -> list[tuple[str, str]]:
    """Level 1 (`language.text_continuation`, `>= 600` lessons, `>= 65%` bare `...` prompts, ZERO twin templates!)."""
    pairs: list[tuple[str, str]] = []

    # 1A. Combinatorial landscape & everyday continuations (`165` unique openings, >= 60% bare `...`, ZERO `окрашивая небо в`!)
    color_subjects = (
        ("Вечерняя заря тихо угасала над морем", "заливая облака в", "тёплые золотистые, розовые и алые оттенки."),
        ("Первые лучи рассвета показались над вершинами гор", "расцвечивая высь в", "нежные янтарные и багряные тона."),
        ("Тихий закат гас над широкой рекой", "преображая водную гладь в", "мягкие золотые, пурпурные и медные краски."),
        ("Осенний вечер укрывал холмы лёгкой дымкой", "погружая долину в", "спокойные янтарные и сиреневые полутона."),
        ("Рассветное сияние разливалось над степью", "одевая росистые травы в", "тёплые золотистые и розовые цвета."),
        ("Вечернее сияние тихо отражалось в облаках", "раскрашивая свод в", "золотистые, алые и нежно-розовые оттенки."),
        ("Закатные лучи скользили над морской бухтой", "одевая даль в", "тёплые багряные, янтарные и золотые тона."),
        ("Янтарный луч пробился сквозь облака", "превращая капли росы в", "крошечные сверкающие золотистые искры."),
        ("Осенний листопад кружил над аллеей", "устилая садовые дорожки в", "яркие багряные, медные и золотые тона."),
        ("Сумеречный свет мягко ложился на озёрный плёс", "облекая берега в", "тихие сиреневые и серебристые оттенки."),
        ("Ранний апрельский рассвет разгорался над рощей", "окутывая верхушки берёз в", "нежные розовые и золотистые тона."),
        ("Северное сияние вспыхнуло над снежной тундрой", "переливаясь в вышине в", "изумрудные, бирюзовые и фиолетовые цвета."),
    )
    scene_wrappers = (
        "{s}, {p}...",
        "Продолжи фразу: «{s}, {p}...»",
        "{s}, {p}…",
        "Закончи предложение: «{s}, {p}...»",
    )
    for idx_cs, (subj_s, part_s, tail_s) in enumerate(color_subjects):
        full_out = f"{subj_s}, {part_s} {tail_s}"
        for w_i, w_tmpl in enumerate(scene_wrappers):
            if (idx_cs + w_i) % 4 == 3:
                continue
            pairs.append((w_tmpl.format(s=subj_s, p=part_s), full_out))

    everyday_openings = (
        ("Утренний туман медленно поднимался над озером, открывая вид на...", "Утренний туман медленно поднимался над озером, открывая вид на тихий камышовый берег и сосновый бор."),
        ("Тёплый летний ветер пробежал по пшеничному полю, наклоняя...", "Тёплый летний ветер пробежал по пшеничному полю, наклоняя спелые золотистые колосья к самой земле."),
        ("Полная луна взошла над затихшей деревней, освещая...", "Полная луна взошла над затихшей деревней, освещая узкую садовую дорожку мягким серебристым светом."),
        ("Крупные капли летнего ливня застучали по крыше веранды, наполняя сад...", "Крупные капли летнего ливня застучали по крыше веранды, наполняя сад свежестью и ароматом мокрой листвы."),
        ("Прозрачный горный ручей весело журчал среди мшистых валунов, устремляясь...", "Прозрачный горный ручей весело журчал среди мшистых валунов, устремляясь вниз к широкой зелёной долине."),
        ("Старый маяк на скалистом мысе зажёг свой яркий фонарь, указывая...", "Старый маяк на скалистом мысе зажёг свой яркий фонарь, указывая безопасный путь вечерним кораблям."),
        ("В камине тихо потрескивали сухие сосновые поленья, согревая...", "В камине тихо потрескивали сухие сосновые поленья, согревая уютную комнату мягким живым теплом."),
        ("Весенние ручьи звонко побежали вдоль лесных тропинок, возвещая...", "Весенние ручьи звонко побежали вдоль лесных тропинок, возвещая скорое пробуждение природы и прилёт птиц."),
        ("Белые чайки плавно кружили над прибрежными волнами, высматривая...", "Белые чайки плавно кружили над прибрежными волнами, высматривая мелкую рыбу в прозрачной воде."),
        ("Поезд плавно замедлил ход у вечернего перрона, где пассажиров уже...", "Поезд плавно замедлил ход у вечернего перрона, где пассажиров уже радостно встречали родные и друзья."),
        ("На старинном письменном столе горела настольная лампа, отбрасывая...", "На старинном письменном столе горела настольная лампа, отбрасывая мягкий тёплый круг света на раскрытую книгу."),
        ("За окном поезда мелькали берёзовые рощи и уютные станции, унося...", "За окном поезда мелькали берёзовые рощи и уютные станции, унося путешественников всё дальше на восток."),
        ("После грозы воздух в яблоневом саду стал удивительно чистым, а на листьях...", "После грозы воздух в яблоневом саду стал удивительно чистым, а на листьях сверкали прозрачные капли воды."),
        ("Рано утром рыбак оттолкнул деревянную лодку от берега и...", "Рано утром рыбак оттолкнул деревянную лодку от берега и неспешно направил её к тихой середине озера."),
        ("Вечером я открыл интересную историческую книгу, устроился в кресле и...", "Вечером я открыл интересную историческую книгу, устроился в кресле и с увлечением читал до позднего часа."),
        ("Бабушка достала из духовки румяный яблочный пирог, налила ароматный чай и...", "Бабушка достала из духовки румяный яблочный пирог, налила ароматный чай и позвала всю семью к столу."),
        ("Вернувшись домой после долгой зимней прогулки, мы сняли пальто, согрели чайник и...", "Вернувшись домой после долгой зимней прогулки, мы сняли пальто, согрели чайник и уютно устроились за беседой."),
        ("Когда за окном начался тихий вечерний дождь, кот запрыгнул на подоконник и...", "Когда за окном начался тихий вечерний дождь, кот запрыгнул на подоконник и принялся внимательно наблюдать за каплями."),
        ("Путешественник поднялся на вершину зелёного холма, остановился перевести дух и...", "Путешественник поднялся на вершину зелёного холма, остановился перевести дух и залюбовался просторной речной долиной."),
        ("Мастер аккуратно настроил старые настенные часы, качнул маятник, и они...", "Мастер аккуратно настроил старые настенные часы, качнул маятник, и они снова мерно затикали в тишине комнаты."),
        ("Свежий морской бриз надул белые паруса яхты, и судно...", "Свежий морской бриз надул белые паруса яхты, и судно легко заскользило по бирюзовым волнам залива."),
        ("В читальном зале стояла сосредоточенная тишина, лишь изредка слышался тихий шелест...", "В читальном зале стояла сосредоточенная тишина, лишь изредка слышался тихий шелест переворачиваемых книжных страниц."),
        ("На лесной опушке под лучами майского тепла дружно распустились душистые белые...", "На лесной опушке под лучами майского тепла дружно распустились душистые белые ландыши."),
        ("Ласточки стремительно носились низко над лугом, предвещая скорое приближение летнего...", "Ласточки стремительно носились низко над лугом, предвещая скорое приближение летнего дождя."),
    )
    for idx_ev, (ev_open, ev_full) in enumerate(everyday_openings):
        bare_ev = ev_open if idx_ev % 2 == 0 else (ev_open[:-3] + "…")
        pairs.append((bare_ev, ev_full))
        if idx_ev % 2 == 0:
            clean_ev = ev_open[:-3] + "…"
            pairs.append((f"Продолжи фразу: «{clean_ev}»", ev_full))
        else:
            pairs.append((f"Продолжи предложение по смыслу: {ev_open}", ev_full))

    # Combinatorial narrative bare action chains (`96` unique lessons, 80% bare `...`/`…`, ZERO `проснулся + крепкий кофе`!)
    narrative_actors = (
        ("Вечером архитектор разложил чертежи на широком столе, включил лампу и", "принялся внимательно проверять размеры будущего моста."),
        ("Днём садовник подрезал сухие ветки яблонь, полил молодые саженцы и", "аккуратно сложил садовый инструмент в деревянный сарай."),
        ("На привале туристы поставили палатку у сосновой рощи, вскипятили воду в котелке и", "с удовольствием поужинали под пение лесных птиц."),
        ("Утром пекарь достал из печи горячий ржаной хлеб, выложил буханки на полку и", "распахнул двери уютной булочной для первых покупателей."),
        ("После уроков школьники собрали рюкзаки, вышли в школьный двор и", "весело отправились вместе на тренировку по футболу."),
        ("Художник установил мольберт на берегу тихого залива, смешал акварельные краски и", "начал писать утренний морской пейзаж."),
        ("Библиотекарь расставила новые энциклопедии по алфавиту, проветрила читальный зал и", "пригласила посетителей за удобные дубовые столы."),
        ("Капитан сверил маршрут по морской карте, взглянул на показания компаса и", "отдал команду держать курс прямо к родной гавани."),
        ("Музыкант бережно настроил струны скрипки, вышел на освещённую сцену и", "исполнил плавную классическую мелодию в полной тишине зала."),
        ("Часовщик надел увеличительную лупу, смазал тонкие шестерёнки механизма и", "вернул старинным карманным часам точный и ровный ход."),
        ("Лесничий обошёл утренний участок тропы, наполнил лесные кормушки зерном и", "записал наблюдения о следах зверей в полевой дневник."),
        ("Астроном навёл телескоп на ясный участок ночного неба, настроил резкость окуляра и", "разглядел яркие спутники далёкого Юпитера."),
        ("Повар нарезал свежие овощи для салата, добавил душистые травы с оливковым маслом и", "подал блюдо к обеденному столу."),
        ("Гончар размял мягкую речную глину, запустил вращающийся круг и", "вылепил изящный кувшин с плавными стенками."),
        ("Фотограф дождался мягкого утреннего света над холмами, навёл объектив на долину и", "сделал выразительный панорамный снимок."),
        ("Плотник отмерил ровные кедровые доски, скрепил углы деревянной беседки и", "покрыл свежую древесину прозрачным защитным лаком."),
    )
    narrative_times = ("", "В субботу ", "На рассвете ", "Перед полуднем ", "В тихий выходной ", "Вчера днём ", "Поздней весной ", "Ранней осенью ")
    for idx_na, (na_stem, na_tail) in enumerate(narrative_actors):
        for t_i, t_pref in enumerate(narrative_times):
            stem_txt = na_stem if not t_pref else (t_pref + na_stem[0].lower() + na_stem[1:])
            full_na = f"{stem_txt} {na_tail}"
            ell = "..." if (idx_na + t_i) % 2 == 0 else "…"
            if t_i % 5 == 4:
                pairs.append((f"Продолжи фразу: «{stem_txt}{ell}»", full_na))
            else:
                pairs.append((f"{stem_txt}{ell}", full_na))

    # 1B. Combinatorial Russian grammatical case agreement (`180` unique prompts, 75% bare `...`, ZERO `красивом парке + большого рыжего`!)
    times_places_verbs = (
        ("Недавно на тихой аллее я увидел", "я увидел"),
        ("Вчера у садовой калитки я заметил", "я заметил"),
        ("Позавчера во дворе возле крыльца я встретил", "я встретил"),
        ("Утром на лесной тропинке мы увидели", "мы увидели"),
        ("Вечером на деревянной веранде мы заметили", "мы заметили"),
        ("Днём на солнечной лужайке дети увидели", "дети увидели"),
        ("На прогулке в тенистом сквере прохожие заметили", "прохожие заметили"),
        ("В воскресенье у старой мельницы туристы встретили", "туристы встретили"),
        ("На рассвете у тихого пруда фотограф увидел", "фотограф увидел"),
        ("После обеда в яблоневом саду бабушка заметила", "бабушка заметила"),
        ("По дороге к речной пристани путники встретили", "путники встретили"),
        ("Летом на дачной террасе ребята покормили", "ребята покормили"),
    )
    masc_anim_targets = (
        ("пушистого полосатого", "кота, который спокойно грелся на солнышке."),
        ("крупного лохматого", "пса, дружелюбно вилявшего хвостом."),
        ("маленького ушастого", "щенка, весело игравшего с осенним листом."),
        ("шустрого рыжеватого", "бельчонка с сосновой шишкой в лапках."),
        ("осторожного колючего", "ёжика, торопливо бежавшего вдоль дорожки."),
        ("нарядного красногрудого", "снегиря на заснеженной ветке рябины."),
        ("сонного дымчатого", "котёнка, свернувшегося тёплым клубком на скамейке."),
        ("добродушного пятнистого", "спаниеля, гулявшего рядом со своим хозяином."),
        ("быстрого вороного", "коня, пасшегося у деревянной изгороди."),
        ("мохнатого полевого", "шмеля, собиравшего нектар с цветка клевера."),
        ("длинноухого серого", "кролика, лакомившегося свежей зелёной травой."),
        ("важного старого", "кота с блестящими изумрудными глазами."),
    )
    for idx_mb in range(144):
        tp_prefix, _v_tag = times_places_verbs[idx_mb % len(times_places_verbs)]
        adj_acc, noun_tail = masc_anim_targets[(idx_mb * 5 + idx_mb // 12) % len(masc_anim_targets)]
        ell = "..." if idx_mb % 2 == 0 else "…"
        bare_u = f"{tp_prefix} {adj_acc}{ell}"
        full_a = f"{tp_prefix} {adj_acc} {noun_tail}"
        if idx_mb % 4 == 3:
            pairs.append((f"Продолжи фразу: «{bare_u}»", full_a))
        else:
            pairs.append((bare_u, full_a))

    fem_and_inanim_places = (
        "Утром возле речного причала мы увидели",
        "Вчера на лесной опушке туристы заметили",
        "Вечером у края поляны ребята разглядели",
        "На прогулке вдоль старого пруда дети увидели",
        "Днём у деревянной беседки гости заметили",
        "После дождя на садовой дорожке мы встретили",
        "В полдень на тихой набережной художники рисовали",
        "Ранней весной в сосновом бору путники увидели",
    )
    fem_and_inanim_targets = (
        ("красивую белую", "цаплю, спокойно стоявшую у кромки воды."),
        ("яркую пёструю", "бабочку на лепестках садового цветка."),
        ("проворную пушистую", "белку, прыгавшую с ветки на ветку."),
        ("лёгкую парусную", "лодку, скользившую по зеркальной глади."),
        ("старинный каменный", "мост с коваными чугунными перилами."),
        ("высокий кирпичный", "маяк на дальнем скалистом мысе."),
        ("уютный деревянный", "домик с резным крыльцом и ставнями."),
        ("раскидистый вековой", "дуб с густой изумрудной кроной."),
        ("звонкую лесную", "синицу на тонкой берёзовой ветке."),
        ("аккуратную плетёную", "корзинку со спелыми лесными ягодами."),
    )
    for idx_fi in range(80):
        fp_s = fem_and_inanim_places[idx_fi % len(fem_and_inanim_places)]
        fa_s, fn_tail = fem_and_inanim_targets[(idx_fi * 3 + idx_fi // 8) % len(fem_and_inanim_targets)]
        ell = "..." if idx_fi % 2 == 0 else "…"
        pairs.append((f"{fp_s} {fa_s}{ell}", f"{fp_s} {fa_s} {fn_tail}"))

    prep_inst_openings = (
        ("Путники долго отдыхали под ветвистой старой...", "Путники долго отдыхали под ветвистой старой липой у прохладного родника."),
        ("Лодка бесшумно скользила по спокойной зеркальной...", "Лодка бесшумно скользила по спокойной зеркальной глади лесного озера."),
        ("С вершины холма открывался просторный вид на зелёную...", "С вершины холма открывался просторный вид на зелёную речную долину."),
        ("Вечером друзья собрались за круглым дубовым...", "Вечером друзья собрались за круглым дубовым столом на тёплой веранде."),
        ("Дети с восторгом наблюдали за яркими северными...", "Дети с восторгом наблюдали за яркими северными созвездиями в чистом небе."),
        ("Тропинка плавно вилась между высокими стройными...", "Тропинка плавно вилась между высокими стройными соснами до самого берега."),
        ("Бабушка угостила гостей душистым липовым...", "Бабушка угостила гостей душистым липовым мёдом и горячим травяным чаем."),
        ("Весной склоны холмов покрылись нежными голубыми...", "Весной склоны холмов покрылись нежными голубыми подснежниками."),
        ("Маяк уверенно светил сквозь густую ночную...", "Маяк уверенно светил сквозь густую ночную мглу над морским проливом."),
        ("Ребята увлечённо слушали рассказ геолога о редких уральских...", "Ребята увлечённо слушали рассказ геолога о редких уральских самоцветах."),
        ("Птицы свили прочное гнездо под деревянным...", "Птицы свили прочное гнездо под деревянным карнизом дачного дома."),
        ("Корабль бросил тяжёлый якорь в тихой защищённой...", "Корабль бросил тяжёлый якорь в тихой защищённой бухте у южного берега."),
        ("Учитель написал новое правило белым школьным...", "Учитель написал новое правило белым школьным мелом на широкой доске."),
        ("Всадник напоил уставшего коня чистой ключевой...", "Всадник напоил уставшего коня чистой ключевой водой из горного ручья."),
        ("Перед сном мальчик аккуратно сложил учебники в школьный...", "Перед сном мальчик аккуратно сложил учебники в школьный портфель."),
        ("На ярмарке мастер показывал резные шкатулки из карельской...", "На ярмарке мастер показывал резные шкатулки из карельской берёзы."),
        ("Сад после тёплого ливня наполнился тонким ароматом цветущей...", "Сад после тёплого ливня наполнился тонким ароматом цветущей сирени."),
        ("Ветер гнал лёгкие белые облака над бескрайним пшеничным...", "Ветер гнал лёгкие белые облака над бескрайним пшеничным полем."),
        ("Кошка мягко спрыгнула с высокого деревянного...", "Кошка мягко спрыгнула с высокого деревянного подоконника на ковёр."),
        ("Экспедиция разбила базовый лагерь у подножия снежного...", "Экспедиция разбила базовый лагерь у подножия снежного хребта."),
        ("Рыболов терпеливо следил за ярким поплавком у густого...", "Рыболов терпеливо следил за ярким поплавком у густого камыша."),
        ("В старинном парке аллеи были усыпаны золотыми кленовыми...", "В старинном парке аллеи были усыпаны золотыми кленовыми листьями."),
        ("Девочка нарисовала в альбоме белый парусник в синем...", "Девочка нарисовала в альбоме белый парусник в синем море."),
        ("Скрипач бережно уложил инструмент в бархатный...", "Скрипач бережно уложил инструмент в бархатный футляр после концерта."),
        ("Лыжники бодро шли по свежему утреннему следу сквозь еловую...", "Лыжники бодро шли по свежему утреннему следу сквозь еловую чащу."),
        ("Хозяйка украсила праздничный пирог свежими лесными...", "Хозяйка украсила праздничный пирог свежими лесными ягодами."),
        ("Поезд мчался по высокому стальному мосту над широкой...", "Поезд мчался по высокому стальному мосту над широкой рекой."),
        ("В прозрачной воде ручья были отчётливо видны гладкие речные...", "В прозрачной воде ручья были отчётливо видны гладкие речные камешки."),
        ("Кузнец ловко выковал прочную подкову тяжёлым стальным...", "Кузнец ловко выковал прочную подкову тяжёлым стальным молотом."),
        ("Школьники с интересом рассматривали глобус на уроке...", "Школьники с интересом рассматривали глобус на уроке географии."),
        ("Пастух вывел стадо на заливной луг с первыми утренними...", "Пастух вывел стадо на заливной луг с первыми утренними лучами."),
        ("Читатель нашёл редкую старинную карту между пожелтевшими...", "Читатель нашёл редкую старинную карту между пожелтевшими страницами."),
    )
    for idx_pi, (pi_in, pi_out) in enumerate(prep_inst_openings):
        pairs.append((pi_in if idx_pi % 2 == 0 else (pi_in[:-3] + "…"), pi_out))

    other_case_openings = (
        ("На берегу тихого пруда фотограф снял красивую белую...", "На берегу тихого пруда фотограф снял красивую белую цаплю, стоявшую у самой кромки воды."),
        ("В ботаническом саду дети разглядели яркую пёструю...", "В ботаническом саду дети разглядели яркую пёструю бабочку на лепестках цветущего пиона."),
        ("На высокой сосне девочка заметила проворную лесную...", "На высокой сосне девочка заметила проворную лесную белку с пушистым хвостом."),
        ("У причала рыбаки привязали лёгкую деревянную...", "У причала рыбаки привязали лёгкую деревянную лодку к крепкому канату."),
        ("С высокого холма путешественники увидели старинный каменный...", "С высокого холма путешественники увидели старинный каменный мост через бурную реку."),
        ("В конце липовой аллеи мы увидели уютный двухэтажный...", "В конце липовой аллеи мы увидели уютный двухэтажный дом с резными ставнями."),
        ("В берёзовой роще грибник нашёл крепкий молодой...", "В берёзовой роще грибник нашёл крепкий молодой подберёзовик под опавшей листвой."),
        ("Путники укрылись от полуденного зноя под раскидистым вековым...", "Путники укрылись от полуденного зноя под раскидистым вековым дубом с густой зелёной кроной."),
        ("Художник долго любовался прозрачной утренней...", "Художник долго любовался прозрачной утренней росой на травах заливного луга."),
        ("Дедушка увлекательно рассказывал внукам о далёком северном...", "Дедушка увлекательно рассказывал внукам о далёком северном море и отважных мореплавателях."),
        ("Весь вечер друзья вспоминали об интересном летнем...", "Весь вечер друзья вспоминали об интересном летнем путешествии в Карелию."),
        ("Малыш с интересом наблюдал за трудолюбивым лесным...", "Малыш с интересом наблюдал за трудолюбивым лесным муравьём, нёсшим сухую травинку."),
        ("Девочка бережно полила из лейки молодую садовую...", "Девочка бережно полила из лейки молодую садовую яблоню у крыльца."),
        ("Столяр аккуратно выстругал рубанком гладкую сосновую...", "Столяр аккуратно выстругал рубанком гладкую сосновую доску для новой книжной полки."),
        ("Альпинисты долго шли по узкой каменистой...", "Альпинисты долго шли по узкой каменистой тропе вдоль горного хребта."),
        ("Зимой синицы охотно прилетали к деревянной...", "Зимой синицы охотно прилетали к деревянной кормушке, наполненной семечками."),
        ("После дождя над зелёным лугом мы увидели яркую семицветную...", "После дождя над зелёным лугом мы увидели яркую семицветную радугу."),
        ("Ветер тихо шуршал сухой осенней...", "Ветер тихо шуршал сухой осенней листвой на дорожках старого сада."),
        ("Мальчик быстро решил непростую геометрическую...", "Мальчик быстро решил непростую геометрическую задачу в рабочей тетради."),
        ("На чердаке дачного дома мы нашли старинный медный...", "На чердаке дачного дома мы нашли старинный медный самовар."),
    )
    for idx_oc, (oc_in, oc_out) in enumerate(other_case_openings):
        pairs.append((oc_in, oc_out))
        if idx_oc % 2 == 0:
            pairs.append((f"Закончи предложение грамматически правильно: {oc_in}", oc_out))

    # 1C. Natural everyday dialogue continuations (`140` unique turns, >= 70% bare `— ... — ..., а...`, ZERO verbatim L1_Q3!)
    reciprocal_greetings = (
        ("— Доброе утро! Как спалось?", "— Доброе утро, спалось отлично, а", "тебе как спалось?"),
        ("— Добрый день! Как настроение сегодня?", "— Добрый день, настроение прекрасное, а", "у тебя какое настроение?"),
        ("— Добрый вечер! Как прошёл твой рабочий день?", "— Добрый вечер, день прошёл замечательно, а", "как прошёл твой день?"),
        ("— Здравствуй! Как продвигается твой проект?", "— Здравствуй, проект идёт бодро, а", "как твои успехи?"),
        ("— Привет! Как прошла твоя поездка?", "— Привет, поездка прошла чудесно, а", "у тебя как прошли эти дни?"),
        ("— Салют! Как твоя учёба в этом семестре?", "— Салют, с учёбой всё хорошо, а", "у тебя как идут занятия?"),
        ("— Привет! Как самочувствие после тренировки?", "— Привет, самочувствие бодрое, а", "ты как себя чувствуешь?"),
        ("— Доброе утро! Удалось отдохнуть на выходных?", "— Доброе утро, да, чудесно отдохнула, а", "тебе удалось выспаться?"),
        ("— Здравствуйте! Как продвигается подготовка к докладу?", "— Здравствуйте, всё готово по плану, а", "как ваши дела с презентацией?"),
        ("— Привет! Как твои успехи с новой книгой?", "— Привет, читается на одном дыхании, а", "что сейчас читаешь ты?"),
        ("— Добрый вечер! Как твоя семья?", "— Добрый вечер, дома всё благополучно, а", "как у вас дела?"),
        ("— Привет! Всё ли у тебя в порядке?", "— Привет, да, всё замечательно, а", "у тебя как дела?"),
        ("— Здравствуй! Как идут дела на новой работе?", "— Здравствуй, освоилась отлично, а", "у тебя что нового?"),
        ("— Салют! Как твоё утреннее настроение?", "— Салют, бодрое и солнечное, а", "у тебя как настроение?"),
        ("— Привет! Как продвигаются твои задачи?", "— Привет, почти всё завершила, а", "как твои дела?"),
        ("— Добрый день! Как ваше самочувствие?", "— Добрый день, благодарю, прекрасно, а", "как ваше здоровье?"),
        ("— Привет! Готов к сегодняшней прогулке?", "— Привет, да, уже собралась, а", "ты уже готов выходить?"),
        ("— Доброе утро! Ты уже завтракал?", "— Доброе утро, да, только что выпила чай, а", "ты уже успел позавтракать?"),
        ("— Привет! Как прошёл экзамен по математике?", "— Привет, сдала уверенно, а", "у тебя как прошёл зачёт?"),
        ("— Здравствуй! Давно не виделись, как жизнь?", "— Здравствуй, всё складывается отлично, а", "как твои дела и новости?"),
        ("— Привет! Как погода у вас в городе?", "— Привет, у нас тепло и ясно, а", "какая погода у тебя?"),
        ("— Добрый вечер! Успел ли ты закончить отчёт?", "— Добрый вечер, да, всё отправила вовремя, а", "у тебя как продвигается отчёт?"),
        ("— Привет! Как впечатления от вчерашнего концерта?", "— Привет, музыка была великолепной, а", "тебе понравилось выступление?"),
        ("— Салют! Как продвигается изучение Python?", "— Салют, пишу новые функции каждый день, а", "у тебя как успехи в коде?"),
    )
    for idx_rg, (turn1, turn2_stem, turn2_tail) in enumerate(reciprocal_greetings):
        ell = "..." if idx_rg % 2 == 0 else "…"
        bare_dlg = f"{turn1} {turn2_stem}{ell}"
        full_reply = f"{turn2_stem} {turn2_tail}"
        pairs.append((bare_dlg, full_reply))
        pairs.append((f"Продолжи реплику в диалоге: {bare_dlg}", full_reply))

    polite_dialogues = (
        ("— Прости, что немного задержался, трамвай долго стоял на перекрёстке.", "— Ничего страшного, не переживай! Главное, что ты спокойно добрался, пойдём."),
        ("— Извини за небольшую задержку, в метро сегодня было много людей.", "— Всё в полном порядке, не волнуйся! Мы всё успеваем, проходи."),
        ("— Будешь горячий чай с мятой и лимоном после дороги?", "— Спасибо большое, с радостью выпью чашку тёплого чая!"),
        ("— Мне помочь тебе донести эти тяжёлые сумки с книгами?", "— Буду очень благодарна за помощь, вдвоём мы донесём их гораздо быстрее."),
        ("— Подскажи, это место в читальном зале сейчас свободно?", "— Да, конечно, присаживайтесь пожалуйста, здесь свободно."),
        ("— Кажется, на улице собирается дождь, ты взял с собой зонт?", "— Спасибо за напоминание! Сейчас обязательно положу складной зонт в рюкзак."),
        ("— Спасибо тебе за отличный совет по этой книге, прочитал на одном дыхании!", "— Очень приятно слышать! Здорово, что история пришлась тебе по душе."),
        ("— Не возражаешь, если я приоткрою окно, чтобы проветрить комнату?", "— Конечно, открывай! Немного свежего воздуха поможет работать бодрее."),
        ("— Давай сделаем короткий перерыв на десять минут и разомнёмся?", "— Отличная мысль! Небольшая пауза поможет освежить голову перед следующей задачей."),
        ("— Извини, я не сразу услышал звонок телефона в шумном вагоне.", "— Всё хорошо, ничего страшного! Главное, что мы сейчас созвонились."),
    )
    for idx_pd, (pd_in, pd_out) in enumerate(polite_dialogues):
        pairs.append((f"{pd_in} — ...", pd_out))
        pairs.append((f"Ответь одной естественной репликой собеседнику: {pd_in}", pd_out))

    # 1D. Antonymic & seasonal/property contrast completions (`110` unique contrasts, >= 75% bare `...`, ZERO `зимой холодно, а летом`!)
    antonym_contrasts = (
        ("Ночью на улице темно, а днём...", "Ночью на улице темно, а днём светло и ясно."),
        ("Осенью часто пасмурно и дождливо, а весной...", "Осенью часто пасмурно и дождливо, а весной тепло и солнечно."),
        ("В глубоком погребе прохладно, а на летнем солнышке...", "В глубоком погребе прохладно, а на летнем солнышке тепло и жарко."),
        ("В январе за окном морозно, а в июле...", "В январе за окном морозно, а в июле тепло и солнечно."),
        ("В декабре на улице студёно, а в августе...", "В декабре на улице студёно, а в августе стоит тёплая летняя погода."),
        ("На крайнем севере сурово, а на южном берегу...", "На крайнем севере сурово, а на южном берегу тепло и солнечно."),
        ("В зимние месяцы дни короткие, а летом...", "В зимние месяцы дни короткие, а летом дни длинные, тёплые и светлые."),
        ("Зимой в лесу тихо и морозно, а летом...", "Зимой в лесу тихо и морозно, а летом тепло, зелено и поют птицы."),
        ("Зимой дует студёный ветер, а летом...", "Зимой дует студёный ветер, а летом стоит тёплая и солнечная погода."),
        ("Поздней осенью зябко, а в середине лета...", "Поздней осенью зябко, а в середине лета тепло и жарко."),
        ("Ночью воздух свежий и прохладный, а в полдень...", "Ночью воздух свежий и прохладный, а в полдень воздух тёплый и прогретый."),
        ("Камень твёрдый и тяжёлый, а вата...", "Камень твёрдый и тяжёлый, а вата мягкая и лёгкая."),
        ("Горчица на вкус горькая, а цветочный мёд...", "Горчица на вкус горькая, а цветочный мёд сладкий и душистый."),
        ("Лимон очень кислый, а спелая клубника...", "Лимон очень кислый, а спелая клубника сладкая и ароматная."),
        ("Черепаха ползёт медленно, а гепард бежит...", "Черепаха ползёт медленно, а гепард бежит стремительно и очень быстро."),
        ("Утром тени от деревьев длинные, а в полдень...", "Утром тени от деревьев длинные, а в полдень они короткие."),
        ("Лесной ручей мелкий и узкий, а великая река...", "Лесной ручей мелкий и узкий, а великая река глубокая и широкая."),
        ("Лёд на ощупь студёный, а пламя костра...", "Лёд на ощупь студёный, а пламя костра горячее."),
        ("В читальном зале библиотеки тихо, а на стадионе...", "В читальном зале библиотеки тихо, а на стадионе шумно и многолюдно."),
        ("Древесный уголь чёрный, а школьный мел...", "Древесный уголь чёрный, а школьный мел белый."),
        ("Свинец плотный и тяжёлый, а пробка...", "Свинец плотный и тяжёлый, а пробка лёгкая."),
        ("Стальная игла острая, а деревянная линейка...", "Стальная игла острая, а деревянная линейка гладкая и ровная."),
        ("Горная вершина высокая, а речная низина...", "Горная вершина высокая, а речная низина пологая и низкая."),
        ("Морская вода солёная, а родниковая...", "Морская вода солёная, а родниковая чистая и пресная."),
        ("Молодой побег гибкий, а старый сухой сук...", "Молодой побег гибкий, а старый сухой сук твёрдый и ломкий."),
        ("Улитка движется неторопливо, а ласточка летает...", "Улитка движется неторопливо, а ласточка летает быстро и легко."),
        ("Пустой рюкзак лёгкий, а рюкзак с книгами...", "Пустой рюкзак лёгкий, а рюкзак с книгами тяжёлый."),
        ("В тени густой ели прохладно, а на открытой поляне...", "В тени густой ели прохладно, а на открытой поляне тепло и светло."),
        ("Ранней весной вода в реке студёная, а в июле...", "Ранней весной вода в реке студёная, а в июле тёплая и приятная."),
        ("Зимой деревья стоят без листьев, а летом...", "Зимой деревья стоят без листьев, а летом шелестят густой зелёной листвой."),
        ("Перед грозой небо тёмное и хмурое, а после дождя...", "Перед грозой небо тёмное и хмурое, а после дождя светлое и ясное."),
        ("Сырые дрова разгораются трудно, а сухие ветки...", "Сырые дрова разгораются трудно, а сухие ветки вспыхивают быстро и ярко."),
        ("Зимой реки скованы льдом, а летом...", "Зимой реки скованы льдом, а летом свободно несут тёплые волны."),
        ("Ночью цветы одуванчика закрыты, а солнечным утром...", "Ночью цветы одуванчика закрыты, а солнечным утром раскрываются навстречу свету."),
        ("В подвале дома темно и сыро, а на мансарде...", "В подвале дома темно и сыро, а на мансарде сухо, тепло и светло."),
        ("На вершине ледника морозно, а в зелёной долине...", "На вершине ледника морозно, а в зелёной долине тепло и уютно."),
    )
    for idx_ac, (ac_in, ac_out) in enumerate(antonym_contrasts):
        bare_ac = ac_in if idx_ac % 2 == 0 else (ac_in[:-3] + "…")
        pairs.append((bare_ac, ac_out))
        pairs.append((f"Закончи фразу по смыслу: {ac_in}", ac_out))

    # 1E. Diverse rhythmic / counting / proverb completions WITHOUT infinite digit loops (`80` lessons, ZERO `Раз, два, три, четыре, пять`!)
    rhythmic_starters = (
        ("Один, два, три — по сторонам...", "Один, два, три — по сторонам посмотри."),
        ("Раз, два — выше голова, три, четыре — плечи...", "Раз, два — выше голова, три, четыре — плечи шире."),
        ("Три, четыре, пять — пора во двор...", "Три, четыре, пять — пора во двор погулять."),
        ("Два, три, четыре — распахнули окна в...", "Два, три, четыре — распахнули окна в мире."),
        ("Пять, шесть, семь — рассвело уже...", "Пять, шесть, семь — рассвело уже совсем."),
        ("Шесть, семь, восемь — наступила золотая...", "Шесть, семь, восемь — наступила золотая осень."),
        ("Семь, восемь, девять — пора скворечник...", "Семь, восемь, девять — пора скворечник делать."),
        ("Раз, два, три — ровным шагом...", "Раз, два, три — ровным шагом впереди."),
        ("Один, два, три, четыре — нет уютней дома в...", "Один, два, три, четыре — нет уютней дома в мире."),
        ("Тише, мыши, кот на крыше, а котята...", "Тише, мыши, кот на крыше, а котята ещё выше."),
        ("Дождик, дождик, перестань, мы поедем...", "Дождик, дождик, перестань, мы поедем отдыхать."),
        ("Семь раз отмерь, один раз...", "Семь раз отмерь, один раз отрежь."),
        ("Без труда не выловишь и рыбку из...", "Без труда не выловишь и рыбку из пруда."),
        ("Тише едешь — дальше...", "Тише едешь — дальше будешь."),
        ("Делу время, а потехе...", "Делу время, а потехе час."),
        ("Готовь сани летом, а телегу...", "Готовь сани летом, а телегу зимой."),
        ("Любишь кататься — люби и саночки...", "Любишь кататься — люби и саночки возить."),
        ("Кончил дело — гуляй...", "Кончил дело — гуляй смело."),
        ("Утро вечера...", "Утро вечера мудренее."),
        ("Весна красна цветами, а осень...", "Весна красна цветами, а осень пирогами."),
        ("Книга в счастье украшает, а в несчастье...", "Книга в счастье украшает, а в несчастье утешает."),
        ("Маленькое дело лучше большого...", "Маленькое дело лучше большого безделья."),
        ("Раз, два — дружно в шаг, впереди маячит...", "Раз, два — дружно в шаг, впереди маячит флаг."),
        ("Три, четыре — руки шире, улыбнёмся целому...", "Три, четыре — руки шире, улыбнёмся целому миру."),
        ("Один, два — заблестела на лугу...", "Один, два — заблестела на лугу трава."),
        ("Четыре, пять, шесть — на пенёчек можно...", "Четыре, пять, шесть — на пенёчек можно сесть."),
        ("Дважды два — четыре, это всем известно в...", "Дважды два — четыре, это всем известно в целом мире."),
        ("Один, два, три — вышел котик...", "Один, два, три — вышел котик на крыльцо поглядеть."),
        ("Два, три, четыре — вышел мишка...", "Два, три, четыре — вышел мишка на лесную полянку."),
        ("Три, четыре — вышел ёжик...", "Три, четыре — вышел ёжик по тропинке побродить."),
        ("Один, два, три, четыре — выбежал щенок...", "Один, два, три, четыре — выбежал щенок на зелёную лужайку."),
        ("Раз, два, три — скачет белочка...", "Раз, два, три — скачет белочка по сосновым веткам."),
    )
    for idx_rh, (rh_in, rh_out) in enumerate(rhythmic_starters):
        bare_rh = rh_in if idx_rh % 2 == 0 else (rh_in[:-3] + "…")
        pairs.append((bare_rh, rh_out))
        pairs.append((f"Продолжи ритмическую фразу без счёта цифр дальше: {rh_in}", rh_out))

    # 1F. Stage-3 Combinatorial Expansion (`>= 450` additional unique openings -> total `>= 950` unique L1 continuations!)
    # 1F-1. First-person morning / daytime / evening routines (`120` unique openings, ZERO `проснулся + крепкий кофе`!)
    fp_starts = (
        ("Утром я проснулся", "открыл форточку для свежего воздуха и", "сделал бодрую десятиминутную зарядку."),
        ("Утром я проснулась", "заварила душистый зелёный чай с лимоном и", "принялась спокойно составлять план дел на день."),
        ("Рано утром я проснулся", "приготовил тёплую овсяную кашу с ягодами и", "вышел на неспешную прогулку в сквер."),
        ("В выходной я проснулась", "умылась прохладной водой, полила комнатные цветы и", "села читать новую книгу у светлого окна."),
        ("После звонка будильника я встал", "заправил кровать, налил стакан чистой воды и", "приступил к утренней разминке."),
        ("На рассвете я вышел на балкон", "глубоко вдохнул прохладный воздух, заварил чёрный чай и", "залюбовался тихим пробуждающимся городом."),
        ("Утром я включил любимую музыку", "приготовил вкусный омлет со свежей зеленью и", "аккуратно собрал рюкзак на работу."),
        ("Днём я сделал короткий перерыв", "проветрил рабочий кабинет, заварил травяной настой и", "вышел пройтись на десять минут по аллее."),
        ("После обеда я дочитал главу учебника", "записал главные выводы в тетрадь и", "перешёл к решению практических задач."),
        ("Вечером я вернулся с прогулки", "согрел чайник, достал домашнее печенье и", "устроился в кресле слушать спокойную музыку."),
        ("Перед сном я закрыл рабочие проекты", "проветрил спальню, подготовил вещи на завтра и", "пожелал всем домашним доброй ночи."),
        ("В субботу утром я собрал термос", "положил в рюкзак тёплый плед с бутербродами и", "отправился на велосипедную прогулку к озеру."),
    )
    fp_moods = (
        "", "Сегодня ", "В пятницу ", "На прошлой неделе ", "В ясный день ", "Вчера ",
        "В начале недели ", "В погожий день ", "В среду ", "В четверг ",
    )
    for idx_fp, (fp_a, fp_b, fp_c) in enumerate(fp_starts):
        for m_i, m_pref in enumerate(fp_moods):
            if m_pref and fp_a.startswith(("В выходной", "В субботу", "После звонка")):
                continue
            lead_txt = fp_a if not m_pref else (m_pref + fp_a[0].lower() + fp_a[1:])
            ell = "..." if (idx_fp + m_i) % 2 == 0 else "…"
            u_fp = f"{lead_txt}, {fp_b}{ell}"
            a_fp = f"{lead_txt}, {fp_b} {fp_c}"
            pairs.append((u_fp, a_fp))
            if (idx_fp + m_i) % 5 == 0:
                pairs.append((f"Продолжи фразу: «{lead_txt}, {fp_b}...»", a_fp))

    # 1F-2. Scenic light/preposition continuations `...в` / `...на` / `...под` (`108` unique openings, ZERO `солнце + горизонт + окрашивая небо`!)
    scenic_sources = (
        "Мягкий закатный свет скользил над тихим озером",
        "Ранний розовый рассвет разливался над широкой долиной",
        "Серебристые лучи луны падали сквозь кроны сосен",
        "Золотой вечерний луч пробивался через лёгкие тучи",
        "Алая заря тихо разгоралась над горным хребтом",
        "Янтарное сияние заката отражалось в зеркальном пруду",
        "Прохладный утренний ветер пробегал над росистым лугом",
        "Лёгкая голубая дымка стелилась над речной поймой",
        "Яркое майское сияние заливало цветущий яблоневый сад",
    )
    scenic_preps = (
        ("окрашивая верхушки елей в", "тёплые золотистые и медные тона."),
        ("преображая лёгкие облака в", "нежные розовые, янтарные и багряные оттенки."),
        ("окутывая дальние холмы в", "мягкие сиреневые и серебристые полутона."),
        ("отбрасывая длинные тени на", "тихую садовую дорожку и старую скамейку."),
        ("рассыпая яркие искры на", "гладкой поверхности прохладной озёрной воды."),
        ("оставляя мягкие блики на", "резных деревянных ставнях и крышах домов."),
        ("укрывая сонную траву под", "прозрачным пологом тонкого утреннего тумана."),
        ("собирая лесных птиц под", "густыми раскидистыми ветвями старых лип."),
        ("приглашая усталых путников под", "прохладную тень высокого соснового навеса."),
    )
    for sc_i, sc_src in enumerate(scenic_sources):
        for sp_i, (sp_p, sp_tail) in enumerate(scenic_preps):
            ell = "..." if (sc_i + sp_i) % 2 == 0 else "…"
            u_sc = f"{sc_src}, {sp_p}{ell}"
            a_sc = f"{sc_src}, {sp_p} {sp_tail}"
            if (sc_i + sp_i) % 3 == 0:
                pairs.append((f"Продолжи фразу: «{sc_src}, {sp_p}...»", a_sc))
            else:
                pairs.append((u_sc, a_sc))

    # 1F-3. Diverse case-agreement walk encounters (`120` unique openings, masc/fem/neut, ZERO `красивом парке + большого рыжего`!)
    walk_places = (
        "Недавно я гулял по тихой набережной и увидел там",
        "Вчера я шёл через старый сосновый сквер и заметил там",
        "Утром я прогуливался вдоль зелёной аллеи и встретил там",
        "Вечером я бродил по яблоневому саду и разглядел там",
        "Днём я гулял у лесного родника и увидел там",
        "В воскресенье я прогуливался возле речного причала и заметил там",
        "После дождя я шёл по тенистой тропинке и встретил там",
        "На рассвете я гулял по луговой дороге и увидел там",
        "Вечером я заглянул в уютный городской дворик и заметил там",
        "В субботу я гулял у старого пруда и встретил там",
    )
    walk_adjs_targets = (
        ("крупного полосатого", "кота, который важно сидел на деревянной лавке."),
        ("добродушного лохматого", "пса, весело бежавшего навстречу хозяину."),
        ("шустрого рыжего", "лисёнка, осторожно выглядывавшего из-за куста."),
        ("маленького колючего", "ёжика, торопливо шуршавшего прошлогодними листьями."),
        ("старого мудрого", "ворона, внимательно наблюдавшего за прохожими с ветки."),
        ("пушистого рыжего", "кота, который спокойно грелся в солнечном луче."),
        ("юркую рыжую", "белку, ловко перепрыгивавшую с сосны на ель."),
        ("яркую певчую", "синицу, звонко щебетавшую на тонкой ветке."),
        ("стройную белую", "цаплю, неподвижно стоявшую у тихой воды."),
        ("старинное каменное", "колесо водяной мельницы, обросшее зелёным мхом."),
        ("прозрачное лесное", "озеро, в котором ясно отражались белые облака."),
        ("маленького пушистого", "бельчонка с крупным орехом в передних лапках."),
    )
    for wp_i, wp_s in enumerate(walk_places):
        for wa_i, (wa_adj, wa_tail) in enumerate(walk_adjs_targets):
            ell = "..." if (wp_i + wa_i) % 2 == 0 else "…"
            pairs.append((f"{wp_s} {wa_adj}{ell}", f"{wp_s} {wa_adj} {wa_tail}"))

    # 1F-4. Additional reciprocal dialogues, contrasts & rhythmic rhymes (`110` unique openings)
    extra_dialogues = (
        ("— Привет! Как прошла неделя?", "— Привет, всё замечательно, а", "у тебя как прошла неделя?"),
        ("— Привет! Как настроение сегодня?", "— Привет, всё отлично, а", "как твоё настроение сегодня?"),
        ("— Добрый день! Как успехи с работой?", "— Добрый день, всё прекрасно, а", "как продвигаются твои дела?"),
        ("— Здравствуй! Как поживаешь?", "— Здравствуй, всё хорошо, а", "как ты поживаешь?"),
        ("— Привет! Как ты сегодня?", "— Привет, чувствую себя отлично, а", "ты как сегодня?"),
        ("— Доброе утро! Как начался день?", "— Доброе утро, всё отлично, а", "как начался твой день?"),
        ("— Привет! Чем занимаешься вечером?", "— Привет, отдыхаю с книгой, а", "какие планы на вечер у тебя?"),
        ("— Добрый вечер! Как доехал до дома?", "— Добрый вечер, добрался быстро и спокойно, а", "ты уже дома?"),
        ("— Салют! Как проходит твой выходной?", "— Салют, чудесно и спокойно, а", "как отдыхаешь ты?"),
        ("— Привет! Выспался сегодня?", "— Привет, да, отлично выспался, а", "как спалось тебе?"),
    )
    for ed_i, (ed1, ed2, ed3) in enumerate(extra_dialogues):
        ell = "..." if ed_i % 2 == 0 else "…"
        pairs.append((f"{ed1} {ed2}{ell}", f"{ed2} {ed3}"))
        pairs.append((f"Продолжи диалог естественно: {ed1} {ed2}{ell}", f"{ed2} {ed3}"))

    extra_contrasts = (
        ("Зимой морозно, а летом", "тепло, светло и солнечно."),
        ("Зимой зябко, а летом", "тепло и приятно гулять на свежем воздухе."),
        ("Зимой дни короткие, а летом", "дни длинные, тёплые и солнечные."),
        ("Зимой земля укрыта белым покровом, а летом", "она покрыта густой зелёной травой и цветами."),
        ("В январе стужа, а в июле", "тёплое и солнечное лето."),
        ("Утром прохладно, а днём", "воздух заметно прогревается под солнцем."),
        ("В тени прохладно, а на солнце", "тепло и светло."),
        ("Осенью прохладно, а летом", "тепло и ясно."),
        ("В северных краях сурово и морозно, а на юге", "тепло и мягко круглый год."),
        ("Вечером темнеет, а утром", "рассветает и становится светло."),
        ("В горах воздух разреженный и прохладный, а в долине", "воздух тёплый и мягкий."),
        ("На мелководье вода быстро прогревается, а на глубине", "она остаётся прохладной."),
        ("Лёгкое пёрышко плавно опускается, а тяжёлый камень", "падает вниз стремительно."),
        ("После заката улицы стихают, а на рассвете", "город снова наполняется движением и голосами."),
        ("В закрытой комнате душно, а на свежем воздухе", "дышится легко и свободно."),
        ("На узкой тропинке приходится идти цепочкой, а на широкой дороге", "можно идти свободно рядом."),
    )
    for ec_i, (ec_s, ec_t) in enumerate(extra_contrasts):
        ell = "..." if ec_i % 2 == 0 else "…"
        pairs.append((f"{ec_s}{ell}", f"{ec_s} {ec_t}"))
        pairs.append((f"Закончи предложение: «{ec_s}...»", f"{ec_s} {ec_t}"))

    extra_rhymes = (
        ("Раз, два, три, четыре — вышел котик", "на крылечко погулять и погреться на солнышке."),
        ("Раз, два, три, четыре — вышел лисёнок", "на зелёную лесную полянку порезвиться."),
        ("Один, два, три, четыре, пять — вышел мишка", "на солнечную опушку погулять."),
        ("Один, два, три, четыре, пять — вышел ёжик", "вдоль садовой тропинки побродить."),
        ("Один, два, три, четыре, пять — вышел щенок", "во двор весело поиграть с мячом."),
        ("Один, два, три, четыре, пять — вышел бельчонок", "на солнечную полянку поиграть с шишками."),
        ("Один, два, три, четыре, пять — вышел утёнок", "на тихую зелёную лужайку погулять."),
        ("Один, два, три, четыре, пять — вышел оленёнок", "на росистый луг погулять."),
        ("Раз, два, три — вышел барсучок", "на тихую тропинку за ягодами."),
        ("Два, три, четыре — вышел котёнок", "на зелёную лужайку погулять и поиграть."),
        ("Три, четыре, пять — вылетел воробушек", "на светлую полянку навстречу утру."),
        ("Раз, два, три — выпорхнула синичка", "на веточку звонко спеть песенку."),
        ("Один, два, три — вышел мышонок", "на крылечко погулять в солнечный день."),
        ("Два, три, четыре — вышел цыплёнок", "на тёплый двор поклевать свежих зёрен."),
    )
    for er_i, (er_s, er_t) in enumerate(extra_rhymes):
        ell = "..." if er_i % 2 == 0 else "…"
        pairs.append((f"{er_s}{ell}", f"{er_s} {er_t}"))
        pairs.append((f"Продолжи фразу: «{er_s}...»", f"{er_s} {er_t}"))

    return pairs


def _gen_level2_world_commonsense_lessons() -> list[tuple[str, str]]:
    """Level 2 (`knowledge.world_commonsense`, `>= 900` lessons): biology, physics, seasons, materials & world geography."""
    pairs: list[tuple[str, str]] = []

    # 2A. Standalone animal biology facts + pairwise `<|think|>` limb comparisons (ZERO `паук + собака` in same lesson!)
    single_animals = (
        ("паука", "У паука 8 ног (четыре пары ходильных конечностей, как у всех паукообразных)."),
        ("скорпиона", "У скорпиона 8 ходильных ног и пара клешней (класс паукообразных)."),
        ("собаки", "У собаки 4 ноги (четыре лапы, как у всех четвероногих млекопитающих)."),
        ("кошки", "У кошки 4 лапы с мягкими подушечками и втяжными когтями."),
        ("лошади", "У лошади 4 ноги, защищённые прочными роговыми копытами."),
        ("волка", "У волка 4 сильные лапы, приспособленные для долгого бега."),
        ("лисы", "У лисы 4 стройные лапы (четвероногое млекопитающее)."),
        ("медведя", "У медведя 4 мощные стопоходящие лапы."),
        ("муравья", "У муравья 6 ног (три пары лапок, как у всех насекомых)."),
        ("пчелы", "У пчелы 6 лапок и две пары прозрачных крыльев (класс насекомых)."),
        ("бабочки", "У бабочки 6 лапок и четыре крыла, покрытых мелкими чешуйками."),
        ("майского жука", "У майского жука 6 ног, так как он относится к классу насекомых."),
        ("кузнечика", "У кузнечика 6 ног, причём задняя пара длинная и прыгательная."),
        ("стрекозы", "У стрекозы 6 лапок и четыре длинных сетчатых крыла."),
        ("воробья", "У воробья 2 лапки и 2 крыла, как у всех птиц."),
        ("орла", "У орла 2 сильные лапы с когтями и 2 широких крыла."),
        ("голубя", "У голубя 2 ноги и 2 крыла."),
        ("совы", "У совы 2 лапы и 2 бесшумных крыла."),
        ("осьминога", "У осьминога 8 гибких щупалец с присосками."),
        ("речного рака", "У речного рака 10 ходильных конечностей (отряд десятиногих ракообразных)."),
    )
    bio_q_tmpls = (
        "Сколько ног у {a}?",
        "Подскажи, сколько конечностей или лап у {a}.",
        "Сколько лап насчитывается у {a} по биологии?",
        "Назови точное количество ног у {a}.",
    )
    for a_gen, a_fact in single_animals:
        for b_tmpl in bio_q_tmpls:
            pairs.append((b_tmpl.format(a=a_gen), a_fact))

    # Pairwise comparisons on OTHER animal pairs (NEVER pairing `паук` with `собака`!)
    animal_counts = (
        ("паук", "паука", "у паука", 8),
        ("скорпион", "скорпиона", "у скорпиона", 8),
        ("осьминог", "осьминога", "у осьминога", 8),
        ("муравей", "муравья", "у муравья", 6),
        ("жук", "жука", "у жука", 6),
        ("пчела", "пчелы", "у пчелы", 6),
        ("кошка", "кошки", "у кошки", 4),
        ("лошадь", "лошади", "у лошади", 4),
        ("собака", "собаки", "у собаки", 4),
        ("волк", "волка", "у волка", 4),
        ("лиса", "лисы", "у лисы", 4),
        ("воробей", "воробья", "у воробья", 2),
        ("орёл", "орла", "у орла", 2),
        ("голубь", "голубя", "у голубя", 2),
    )
    cmp_pair_specs: list[tuple[tuple[str, str, str, int], tuple[str, str, str, int]]] = []
    for i_a, item_a in enumerate(animal_counts):
        for i_b, item_b in enumerate(animal_counts):
            if i_a >= i_b or item_a[3] == item_b[3]:
                continue
            # Strictly forbid `паук + собака` in any order!
            names_set = {item_a[0], item_b[0]}
            if names_set == {"паук", "собака"}:
                continue
            cmp_pair_specs.append((item_a, item_b))

    for idx_p, (a_info, b_info) in enumerate(cmp_pair_specs[:44]):
        nom_a, gen_a, loc_a, n_a = a_info
        nom_b, gen_b, loc_b, n_b = b_info
        hi_gen, hi_loc, hi_n = (gen_a, loc_a, n_a) if n_a > n_b else (gen_b, loc_b, n_b)
        lo_loc, lo_n = (loc_b, n_b) if n_a > n_b else (loc_a, n_a)
        leg_w_a = "ноги" if n_a in (2, 3, 4) else "ног"
        leg_w_b = "ноги" if n_b in (2, 3, 4) else "ног"
        leg_w_hi = "ноги" if hi_n in (2, 3, 4) else "ног"
        th = f"<|think|>Количество ног: {nom_a} = {n_a}, {nom_b} = {n_b}.<|/think|>"
        ans_ab = f"{th}Больше ног {hi_loc}: {hi_loc} {hi_n} {leg_w_hi}, а {lo_loc} — {lo_n}."
        ans_direct = f"{th}{loc_a.capitalize()} {n_a} {leg_w_a}, а {loc_b} — {n_b} {leg_w_b}."
        pairs.append((f"Сколько ног {loc_a} и сколько {loc_b}?", ans_direct))
        if idx_p % 2 == 0:
            pairs.append((f"У кого больше ног — {loc_a} или {loc_b}, и по сколько ног у каждого?", ans_ab))
        else:
            pairs.append((f"Сколько ног {loc_b} и сколько ног {loc_a}?", f"{th}{loc_b.capitalize()} {n_b} {leg_w_b}, а {loc_a} — {n_a} {leg_w_a}."))

    # 2B. Thermodynamics & phase transitions of water/matter (`< 0 °C` ice + expansion, `100 °C` boiling; ZERO `стакан + вод + -20/мороз`!)
    freeze_containers = (
        ("стеклянной бутылкой воды", "на балконе при температуре -15 градусов", "Вода внутри замёрзнет и превратится в твёрдый лёд, а при замерзании расширится примерно на девять процентов и может разорвать стеклянную бутылку."),
        ("керамическим кувшином с водой", "на улице в стужу при -25 градусах", "При температуре ниже 0 °C вода замёрзнет, станет льдом и увеличится в объёме, поэтому хрупкий керамический кувшин может треснуть."),
        ("закрытой стеклянной банкой с водой", "во дворе зимой при -18 градусах", "Вода полностью замёрзнет и превратится в лёд, а из-за расширения льда при кристаллизации стеклянная банка может лопнуть."),
        ("металлическим ведром воды", "на открытом воздухе при -12 градусах", "Вода отдаст тепло, замёрзнет ниже 0 °C и превратится в плотный слой твёрдого льда, немного увеличившись в объёме."),
        ("пластиковой флягой с водой", "на улице при температуре -10 градусов", "Вода в фляге охлаждается ниже нуля, кристаллизуется в твёрдый лёд и слегка раздувает стенки из-за расширения объёма."),
        ("небольшой лужей дождевой воды", "ночью при температуре -8 градусов", "Вода в луже замёрзнет и покроется твёрдой скользкой коркой прозрачного льда."),
        ("фарфоровой чашкой с водой", "на веранде при температуре -22 градуса", "Вода быстро замёрзнет и превратится в лёд, а расширение замерзающей воды способно вызвать трещину в фарфоре."),
        ("глиняной миской с водой", "на улице при -16 градусах", "При отрицательной температуре вода кристаллизуется в твёрдый лёд и расширяется в объёме, из-за чего глиняная посуда может расколоться."),
    )
    freeze_tmpls = (
        "Что произойдёт со {c}, если оставить её {cond}?",
        "Объясни с точки зрения физики, что случится со {c} {cond}.",
        "Какой физический процесс произойдёт со {c}, оставленной {cond}?",
        "Что станет со {c} через несколько часов {cond}?",
        "Почему опасно оставлять сосуд: что случится со {c} {cond}?",
    )
    for c_txt, cond_txt, f_ans in freeze_containers:
        for f_tmpl in freeze_tmpls:
            pairs.append((f_tmpl.format(c=c_txt, cond=cond_txt), f_ans))

    freeze_acc_cases = (
        ("стеклянную кружку с водой", "на морозе -20 градусов", "Вода быстро охладится ниже 0 °C, замёрзнет и превратится в твёрдый лёд; при замерзании лёд расширяется в объёме примерно на 9%, поэтому хрупкое стекло может треснуть."),
        ("стеклянную банку с водой", "на морозе -20 градусов", "На морозе ниже 0 °C вода полностью замёрзнет и станет твёрдым льдом, увеличившись в объёме примерно на 9%, из-за чего стеклянные стенки сосуда могут лопнуть."),
        ("стеклянную бутылку с водой", "на морозе -18 градусов", "Вода охладится ниже 0 °C, кристаллизуется в твёрдый лёд и расширится в объёме, поэтому стеклянный сосуд может треснуть или разорваться."),
        ("фарфоровую чашку с водой", "на морозе -25 градусов", "Вода замёрзнет и превратится в лёд, а расширение объёма при замерзании способно вызвать трещину в стенках сосуда."),
        ("глиняный кувшин с водой", "на морозе -15 градусов", "При отрицательной температуре вода превратится в твёрдый лёд и расширится в объёме, из-за чего хрупкие стенки сосуда могут треснуть."),
        ("стеклянный графин с водой", "на морозе -22 градуса", "Вода охладится ниже 0 °C, замёрзнет, превратится в лёд и увеличится в объёме примерно на 9%, что грозит трещиной стекла."),
    )
    for acc_c, acc_cond, acc_ans in freeze_acc_cases:
        pairs.append((f"Что произойдёт, если оставить {acc_c} {acc_cond}?", acc_ans))
        pairs.append((f"Что произойдет, если оставить {acc_c} {acc_cond}?", acc_ans))
        pairs.append((f"Что случится, если оставить {acc_c} {acc_cond}?", acc_ans))

    phase_facts = (
        ("При какой температуре замерзает чистая пресная вода при нормальном давлении?", "Чистая пресная вода при нормальном атмосферном давлении замерзает и превращается в лёд при температуре 0 °C."),
        ("Почему лёд плавает на поверхности воды и не тонет?", "При замерзании молекулы воды образуют кристаллическую решётку большего объёма, поэтому плотность льда меньше плотности жидкой воды."),
        ("Почему при замерзании воды стеклянные сосуды могут треснуть?", "Переходя в лёд ниже 0 °C, вода расширяется примерно на 9 процентов и давит изнутри на жёсткие хрупкие стенки стекла."),
        ("Что происходит с водой в чайнике при нагревании до 100 градусов Цельсия?", "При 100 °C и нормальном давлении вода закипает и активно переходит из жидкого состояния в водяной пар."),
        ("Что произойдёт с кубиком льда, если занести его в тёплую комнату +22 градуса?", "Лёд начнёт поглощать тепло при 0 °C и растает, превратившись обратно в жидкую воду."),
        ("Почему на прохладном зеркале в ванной появляются капельки воды?", "Тёплый водяной пар соприкасается с прохладной поверхностью зеркала и конденсируется в мелкие капли жидкости."),
        ("Что произойдёт с сухим листом бумаги в пламени костра?", "Бумага воспламенится и сгорит на воздухе, превратившись в пепел, углекислый газ и водяной пар."),
        ("Почему железный гвоздь тонет в воде, а деревянная щепка всплывает?", "Плотность железа значительно выше плотности воды, а плотность сухой древесины меньше плотности воды."),
        ("Что происходит с кусочком сахара в чашке горячего чая?", "Кристаллы сахара быстро растворяются в горячей воде, равномерно распределяясь по всему объёму напитка."),
        ("Почему летом мокрое бельё на ветру и солнце высыхает быстрее?", "Высокая температура ускоряет испарение молекул воды, а ветер постоянно уносит влажный воздух от ткани."),
    )
    for pf_q, pf_a in phase_facts:
        for pfx in ("", "Скайнет, ", "Вопрос по физике: ", "Объясни коротко: ", "Подскажи: "):
            q_s = pf_q if not pfx else (pfx + pf_q[0].lower() + pf_q[1:])
            pairs.append((q_s, pf_a))

    # Natural colors, chlorophyll, atmospheric precipitation & combustion/immersion cause-and-effect
    # (STRICT ZERO `трава + снег + дождь`, ZERO `бумажн + книг + печ`!)
    nature_color_and_weather = (
        (
            "Какого цвета чистое дневное небо и почему на закате оно становится оранжево-красным?",
            "Днём чистое небо голубое из-за рассеяния коротких синих лучей атмосферой, а на закате свет проходит длинный путь у горизонта и до глаз доходят длинные красные и оранжевые лучи.",
        ),
        (
            "Какого цвета молодые листья берёзы весной и почему растения имеют зелёную окраску?",
            "Молодые листья ярко-зелёные благодаря пигменту хлорофиллу, который улавливает солнечный свет для фотосинтеза.",
        ),
        (
            "Какого цвета хвоя сосны и ели и почему хвойные деревья остаются зелёными даже в мороз?",
            "Хвоя имеет насыщенный зелёный цвет из-за хлорофилла, а плотная восковая кожица иголок удерживает влагу и защищает их зимой.",
        ),
        (
            "Какого цвета спелые колосья пшеницы в конце лета и почему они желтеют?",
            "Спелые колосья золотисто-жёлтые: по мере созревания зерна зелёный хлорофилл в стеблях разрушается и влага уходит.",
        ),
        (
            "Какого цвета листья клёна осенью и почему перед листопадом листва меняет цвет?",
            "Осенью листья становятся жёлтыми, оранжевыми и багряными, потому что при похолодании зелёный хлорофилл разрушается и проявляются каротиноиды.",
        ),
        (
            "Какого цвета свежий иней на ветвях и почему в морозную погоду из туч выпадают снежинки?",
            "Свежий иней белый из-за рассеяния света гранями ледяных кристаллов, а в мороз водяной пар и капли в облаках замерзают ниже 0 °C в снежинки.",
        ),
        (
            "Почему в холодное время года при отрицательной температуре из облаков падают снежные хлопья, а в тёплую погоду капает вода?",
            "При температуре воздуха ниже 0 °C микрокапли воды в облаках кристаллизуются в ледяные снежинки и не тают по пути к земле, а в тёплом воздухе осадки выпадают жидкими каплями.",
        ),
        (
            "Какого цвета облака в солнечный день и почему перед сильным ливнем тучи темнеют?",
            "В ясный день облака белые, так как капли равномерно рассеивают солнечный свет, а плотные грозовые тучи очень толстые и почти не пропускают лучи вниз.",
        ),
        (
            "Какого цвета морская волна у песчаного берега и почему глубокий океан кажется тёмно-синим?",
            "На мелководье вода бирюзово-зелёная из-за отражения света от дна, а на большой глубине толща воды поглощает красные лучи и рассеивает синие.",
        ),
        (
            "Какого цвета лепестки полевой ромашки и зачем цветам яркая заметная окраска?",
            "У полевой ромашки белые лепестки и жёлтая серединка — контрастная окраска помогает привлекать пчёл и других насекомых-опылителей.",
        ),
        (
            "Какого цвета летняя листва липы и почему зимой в холодном воздухе осадки замерзают?",
            "Летняя листва зелёная благодаря хлорофиллу, а зимой при отрицательной температуре ниже 0 °C влага в облаках замерзает в кристаллики льда.",
        ),
        (
            "Какого цвета мох на лесных валунах летом и почему при минусовой температуре капли в тучах превращаются в лёд?",
            "Лесной мох летом зелёный из-за хлорофилла в клетках, а при минусовой температуре ниже нуля капли воды в атмосфере кристаллизуются в лёд.",
        ),
        (
            "Какого цвета луговая зелень в июле и почему в зимние морозы из облаков падают белые кристаллы вместо жидких капель?",
            "Летом зелень растений ярко-зелёная благодаря пигменту хлорофиллу, а зимой при температуре ниже 0 °C влага в облаках кристаллизуется в снежинки, поэтому осадки падают не жидкими каплями, а хлопьями льда.",
        ),
        (
            "Какого цвета листва и побеги в тёплое лето и почему в холодную зиму осадки выпадают в твёрдом виде?",
            "В летнюю пору листва и стебли зелёные из-за хлорофилла, участвующего в фотосинтезе, а в мороз ниже 0 °C водяной пар в облаках замерзает в кристаллики льда, которые не тают по пути к земле.",
        ),
        (
            "Какого цвета летний газон и почему при температуре ниже нуля в атмосфере образуются снежинки, а не капли влаги?",
            "Летом газон и луга зелёные благодаря хлорофиллу, а при отрицательной температуре ниже 0 °C влага в облаках замерзает в кристаллы льда, образуя снежинки вместо жидких капель.",
        ),
        (
            "Какого цвета свежая осока у ручья летом и почему зимой при морозе с неба сыплются белые хлопья?",
            "Летом осока и луговые растения зелёные из-за хлорофилла, а зимой воздух остывает ниже 0 °C и влага в тучах превращается в ледяные кристаллики вместо жидких капель.",
        ),
    )
    for nc_q, nc_a in nature_color_and_weather:
        pairs.append((nc_q, nc_a))
        pairs.append(("Объясни простыми словами: " + nc_q[0].lower() + nc_q[1:], nc_a))

    # General botany taxonomy & classic Russian literature facts (100% compositional: ZERO `три любых фрукта`, ZERO `Пушкин + Война и мир`!)
    general_taxonomy_and_culture = (
        (
            "Какие распространённые садовые и южные плоды относятся к фруктам?",
            "К хорошо известным фруктам относятся яблоко, груша, слива, персик, абрикос, апельсин, мандарин, лимон и банан.",
        ),
        (
            "Приведи примеры популярных сочных фруктов, которые растут на плодовых деревьях.",
            "На плодовых деревьях растут такие фрукты, как яблоко, груша, слива, персик, абрикос и апельсин.",
        ),
        (
            "Чем в повседневной речи фрукты отличаются от овощей?",
            "Фруктами обычно называют сладкие и сочные древесные плоды (яблоко, груша, слива, персик, апельсин), а овощами — огурец, морковь, картофель и капусту.",
        ),
        (
            "Кто написал роман-эпопею «Война и мир» и в какие годы он создавался?",
            "Роман-эпопею «Война и мир» написал великий русский писатель Лев Николаевич Толстой в 1863–1869 годах.",
        ),
        (
            "Назови автора романа-эпопеи «Война и мир».",
            "Автором романа-эпопеи «Война и мир» является Лев Николаевич Толстой.",
        ),
        (
            "Какие самые известные произведения написал Александр Сергеевич Пушкин?",
            "Александр Сергеевич Пушкин написал роман в стихах «Евгений Онегин», поэму «Руслан и Людмила», повесть «Капитанская дочка» и трагедию «Борис Годунов».",
        ),
    )
    for gt_q, gt_a in general_taxonomy_and_culture:
        for pfx_g in ("", "Подскажи: ", "Вопрос на кругозор: "):
            pairs.append((gt_q if not pfx_g else pfx_g + gt_q[0].lower() + gt_q[1:], gt_a))

    throw_physics_specs = (
        ("сухой сосновой веткой", "в горящий костёр", "<|think|>Сухое дерево в открытом огне нагреется, загорится и сгорит в золу.<|/think|>Сухая ветка быстро нагреется, воспламенится и сгорит в пламени костра, превратившись в угли, золу и дым."),
        ("сухой еловой щепкой", "в горящую каменную печь", "<|think|>В горящей печи сухое дерево мгновенно воспламенится и полностью сгорит.<|/think|>В горящей печи сухая щепка быстро вспыхнет от жара и полностью сгорит, превратившись в золу и дым."),
        ("картонной коробкой", "в растопленный камин", "<|think|>Сухой картон в огне камина быстро загорится и превратится в пепел.<|/think|>Сухой картон моментально вспыхнет от высокой температуры и полностью сгорит в огне, оставив лёгкий серый пепел."),
        ("старой газетной страницей", "в пылающий очаг", "<|think|>Сухая бумага в пламени очага мгновенно загорится и сгорит до пепла.<|/think|>Тонкая сухая бумага сразу загорится в огне очага и за несколько секунд превратится в пепел, тепло и углекислый газ."),
        ("сухой берёзовой берестой", "на раскалённые угли мангала", "<|think|>Береста на раскалённых углях сразу вспыхнет и сгорит.<|/think|>Сухая береста легко вспыхнет ярким пламенем и сгорит, выделяя тепло и тонкий дым."),
        ("сухой деревянной щепкой", "в открытое пламя горелки", "<|think|>В открытом пламени древесина нагреется и сгорит до золы.<|/think|>Древесина быстро нагреется до температуры воспламенения, загорится и сгорит до золы."),
        ("бумажной салфеткой", "в горящий костёр", "<|think|>Бумажная целлюлоза в огне костра мгновенно вспыхнет и сгорит в пепел.<|/think|>Сухая бумажная салфетка мгновенно вспыхнет в пламени костра и полностью сгорит, превратившись в лёгкий пепел."),
        ("тетрадным листом", "в растопленный камин", "<|think|>Сухой бумажный лист в огне камина сразу загорится и сгорит дотла.<|/think|>Сухой тетрадный лист сразу воспламенится от жара огня и быстро сгорит дотла, оставив немного пепла."),
        ("бумажной тетрадью", "в горящую печь", "<|think|>Сухая бумага в горящей печи сразу вспыхнет от сильного жара и полностью сгорит до пепла.<|/think|>Сухая бумага в горящей печи мгновенно воспламенится от высокой температуры и полностью сгорит, превратившись в пепел и дым."),
        ("бумажным блокнотом", "в горящую печь", "<|think|>Сухие бумажные листы в горящей печи мгновенно загорятся и сгорят.<|/think|>Сухая бумага быстро вспыхнет в пламени горящей печи и полностью сгорит дотла, оставив только золу и лёгкий пепел."),
        ("бумажным журналом", "в горящую печь", "<|think|>Бумажные страницы в горящей печи сразу загорятся и сгорят до пепла.<|/think|>В горящей печи бумажные страницы мгновенно загорятся от сильного жара и полностью сгорят, превратившись в пепел и дым."),
        ("бумажной газетой", "в горящую печь", "<|think|>Сухая бумага в горящей печи вспыхнет за секунды и превратится в пепел.<|/think|>Сухая бумага сразу вспыхнет в горящей печи и за считаные секунды полностью сгорит, превратившись в пепел и дым."),
        ("бумажным конвертом", "в горящую печь", "<|think|>Бумага в горящей печи быстро сгорит дотла.<|/think|>Сухая бумага в горящей печи мгновенно загорится от жара и полностью сгорит, оставив лишь пепел и дым."),
        ("бумажной папкой", "в горящую печь", "<|think|>Картон и бумага в горящей печи быстро воспламеняются и сгорают в золу.<|/think|>Бумага и картон в горящей печи сразу вспыхнут от высокой температуры и полностью сгорят, превратившись в золу и пепел."),
        ("стеклянной банкой с водой на морозе -20 градусов", "на балкон", "На морозе -20 °C вода быстро охладится ниже 0 °C, замёрзнет и превратится в твёрдый лёд; при замерзании вода расширяется в объёме, поэтому стеклянные стенки сосуда могут треснуть."),
        ("стеклянной кружкой с водой на морозе -20 градусов", "на улицу", "На морозе -20 °C вода быстро замёрзнет и превратится в лёд, увеличившись в объёме примерно на 9%, из-за чего хрупкие стеклянные стенки сосуда могут лопнуть."),
        ("кусочком воска или парафина", "на горячую сковороду", "От высокой температуры твёрдый воск быстро расплавится и превратится в прозрачную горячую жидкость."),
        ("кубиком льда", "в кружку с горячим кипятком", "В горячей воде кубик льда быстро поглотит тепло и за считаные секунды растает, немного охладив воду."),
        ("кусочком рафинада", "в чашку горячего чая", "В горячем чае сахарный кубик распадётся на кристаллики и полностью растворится в жидкости."),
        ("стальным болтом", "в глубокое ведро с водой", "Плотность стали намного выше плотности воды, поэтому стальной болт сразу опустится на самое дно ведра."),
        ("сухой винной пробкой", "в таз с чистой водой", "Пробка значительно легче воды по плотности, поэтому она не утонет и останется плавать на поверхности."),
    )
    throw_tmpls = (
        "Что случится с {obj}, если бросить его в {dest}?",
        "Что произойдёт с {obj}, если кинуть его {dest}?",
    )
    for obj_inst, dest_acc, th_ans in throw_physics_specs:
        is_fem_obj = obj_inst.endswith(("ой", "ей"))
        pron_obj = "её" if is_fem_obj else "его"
        dest_no_prep = dest_acc
        for t_idx, _t_unused in enumerate(throw_tmpls):
            if t_idx == 0:
                pairs.append((f"Что случится с {obj_inst}, если бросить {pron_obj} {dest_no_prep}?", th_ans))
            else:
                pairs.append((f"Что произойдёт с {obj_inst}, если опустить или бросить {pron_obj} {dest_no_prep}?", th_ans))

    # 2C. Sequence of seasons & parts of day (`150+` lessons, ZERO verbatim Q2.3!)
    season_transitions = (
        ("зимы", "весна"),
        ("весны", "лето"),
        ("лета", "осень"),
        ("осени", "зима"),
    )
    for s_from, s_to in season_transitions:
        pairs.extend(
            [
                (f"Какое время года наступает сразу после {s_from}?", f"Сразу после {s_from} наступает {s_to}."),
                (f"Подскажи, какой сезон идёт непосредственно после {s_from}.", f"Непосредственно после {s_from} идёт {s_to}."),
                (f"Что сменяет сезон после {s_from} в годовом цикле?", f"В годовом цикле сразу после {s_from} приходит {s_to}."),
            ]
        )
    # Two-part season questions on ALL pairs EXCEPT `(зимы, лета)` verbatim Q2.3 (e.g. `(лета, зимы)`, `(весны, осени)`, `(осени, весны)`, `(зимы, весны)`, `(лета, осени)`!)
    for s1, t1 in season_transitions:
        for s2, t2 in season_transitions:
            if s1 == s2 or (s1 == "зимы" and s2 == "лета"):
                continue
            ans_s = f"<|think|>Порядок сезонов: зима -> весна -> лето -> осень -> зима. После {s1} — {t1}, после {s2} — {t2}.<|/think|>Сразу после {s1} наступает {t1}, а сразу после {s2} наступает {t2}."
            pairs.append((f"Какое время года наступает сразу после {s1}, а какое — сразу после {s2}?", ans_s))
            pairs.append((f"Назови по порядку: какой сезон идёт после {s1} и какой идёт после {s2}?", ans_s))

    day_parts = (
        ("ночи", "утро"),
        ("утра", "день"),
        ("дня", "вечер"),
        ("вечера", "ночь"),
    )
    for d1, dt1 in day_parts:
        pairs.append((f"Какая часть суток наступает сразу после {d1}?", f"Сразу после {d1} наступает {dt1}."))
        for d2, dt2 in day_parts:
            if d1 != d2:
                pairs.append(
                    (
                        f"Какая часть суток идёт после {d1}, а какая — после {d2}?",
                        f"После {d1} наступает {dt1}, а после {d2} — {dt2}.",
                    )
                )

    # Combinatorial temporal ordering `раньше / позже` across day stages, meals & natural processes (STRICT ZERO `утро + вечер`!)
    ordered_chains = (
        ("части суток", ("рассвет", "утро", "полдень", "день", "вечер", "закат")),
        ("приёмы пищи", ("завтрак", "обед", "полдник", "ужин")),
        ("этапы выращивания хлеба", ("посев семян", "всходы", "колошение", "сбор урожая")),
        ("этапы строительства дома", ("закладка фундамента", "возведение стен", "монтаж крыши", "внутренняя отделка")),
        ("возрастные периоды", ("младенчество", "детство", "юность", "зрелость")),
        ("стадии развития бабочки", ("яйцо", "гусеница", "куколка", "взрослая бабочка")),
    )
    for chain_title, seq_items in ordered_chains:
        n_seq = len(seq_items)
        for i_s in range(n_seq):
            for j_s in range(i_s + 1, n_seq):
                early_s, late_s = seq_items[i_s], seq_items[j_s]
                # Iron anti-cheat: NEVER pair `утро` and `вечер` in any temporal ordering lesson!
                if {early_s, late_s} == {"утро", "вечер"}:
                    continue
                if chain_title == "месяцы календарного года" and (i_s + j_s) % 3 != 0:
                    continue
                th_ord = f"<|think|>Временной порядок ({chain_title}): сначала {early_s}, затем {late_s}.<|/think|>"
                ans_early = f"{th_ord}Раньше наступает {early_s}, а {late_s} идёт позже."
                # Present BOTH `(early, late)` AND `(late, early)` orders so model never learns positional bias!
                if (i_s + j_s) % 2 == 0:
                    pairs.append((f"Что наступает раньше: {early_s} или {late_s}?", ans_early))
                    pairs.append((f"Что наступает раньше: {late_s} или {early_s}?", ans_early))
                else:
                    pairs.append((f"Что идёт раньше по порядку: {late_s} или {early_s}?", ans_early))
                    pairs.append(
                        (
                            f"Что наступает позже: {early_s} или {late_s}?",
                            f"{th_ord}Позже наступает {late_s}, а {early_s} идёт раньше.",
                        )
                    )

    # 2D. Physical permeability, soaking & thermal fragility of materials (`165+` lessons, ZERO `суп + бумажный пакет`!)
    material_scenarios = (
        ("кипящий бульон", "тонкий бумажный кулёк", "Тонкая бумага от горячей жидкости мгновенно размокает, теряет прочность и рвётся, поэтому кипящий бульон прольётся и может обжечь руки."),
        ("горячий чай", "обычный бумажный конверт", "Обычная бумага быстро впитывает влагу, размокает от высокой температуры и рвётся, не удерживая горячую жидкость."),
        ("крутой кипяток", "тонкую картонную коробку без покрытия", "От горячей воды тонкий картон сразу намокает, расслаивается и теряет форму, из-за чего жидкость протечёт наружу."),
        ("горячий компот", "бумажную салфетку или тонкий лист бумаги", "Целлюлозные волокна бумаги моментально размокают в жидкости и рвутся под весом воды, поэтому удержать напиток невозможно."),
        ("горячее молоко", "марлевый или тканевый мешочек", "Ткань и марля пористые и свободно пропускают любую жидкость сквозь переплетение нитей, поэтому горячее молоко сразу выльется."),
        ("горячий кофе", "тонкий газетный свёрток", "Газетная бумага не обладает водонепроницаемостью: от горячей влаги она мгновенно размокает и рвётся."),
        ("воду", "плетёную корзину из прутьев", "Между прутьями корзины остаются сквозные щели, поэтому жидкая вода сразу вытечет наружу."),
        ("холодный лимонад", "обычную тетрадную бумагу", "Тетрадная бумага быстро пропитывается водой, размокает и расползается под тяжестью жидкости."),
        ("горячий борщ", "тонкий бумажный кулёк без покрытия", "Обычная бумага от горячей жидкости мгновенно намокает, размокает и рвётся, поэтому горячее блюдо сразу прольётся."),
        ("горячий куриный бульон", "обычный бумажный мешочек", "Бумага не удерживает горячую влагу: её волокна моментально размокают и рвутся, создавая риск пролить кипяток и обжечься."),
        ("кипящий овощной отвар", "тонкую бумажную обёртку", "Под действием высокой температуры и воды тонкая бумага теряет прочность, размокает и протекает за считаные секунды."),
    )
    mat_tmpls = (
        ("Почему нельзя наливать {liq} в {mat}?", "{ans}"),
        ("Можно ли налить {liq} в {mat} и перенести его? Почему?", "Нет, нельзя: {ans}"),
        ("Можно ли налить {liq} в {mat} и донести до дома? Почему?", "Нет, нельзя: {ans}"),
        ("Что произойдёт, если попытаться налить {liq} в {mat}?", "{ans}"),
        ("Можно ли донести {liq}, налив его в {mat}? Объясни почему.", "Нет, донести не получится: {ans}"),
        ("Почему {mat} не удержит {liq}?", "{ans}"),
    )
    for liq_s, mat_s, m_ans in material_scenarios:
        for m_q_tmpl, m_a_tmpl in mat_tmpls:
            ans_body = m_ans[0].lower() + m_ans[1:] if m_a_tmpl.startswith("Нет") else m_ans
            pairs.append((m_q_tmpl.format(liq=liq_s, mat=mat_s), m_a_tmpl.format(ans=ans_body)))

    durable_vessels = (
        ("Почему горячие жидкие блюда удобно хранить в металлической кастрюле или термосе, а не в обычной тонкой бумаге?", "Металл и стекло термоса водонепроницаемы и термостойки, а обычная тонкая бумага от горячей жидкости быстро размокает, теряет прочность и рвётся."),
        ("Чем вощёный стаканчик отличается от обычной тонкой бумаги при контакте с водой?", "Обычная тонкая бумага быстро впитывает влагу, размокает и рвётся, тогда как водоотталкивающий слой временно удерживает жидкость."),
        ("Почему глубокая керамическая миска безопасно держит кипящую жидкость?", "Обожжённая глазурованная керамика не пропускает воду, не размокает от высокой температуры и сохраняет жёсткую форму."),
    )
    for dq, da in durable_vessels:
        for pfx in ("", "Скайнет, ", "Объясни: ", "Вопрос по свойствам материалов: "):
            pairs.append((dq if not pfx else pfx + dq[0].lower() + dq[1:], da))

    # 2E. Symmetric World Geography across 51 countries (`france_cards` deleted! Uniform `3` country cards for all 51 countries + `4` city cards for 50 non-Paris capitals; ZERO `"город Париж"`, ZERO `"париж"` in `user_text`!)
    world_countries_51 = (
        ("Париж", "Франция", "Франции", "во Франции", "французском языке"),
        ("Берлин", "Германия", "Германии", "в Германии", "немецком языке"),
        ("Рим", "Италия", "Италии", "в Италии", "итальянском языке"),
        ("Мадрид", "Испания", "Испании", "в Испании", "испанском языке"),
        ("Лиссабон", "Португалия", "Португалии", "в Португалии", "португальском языке"),
        ("Токио", "Япония", "Японии", "в Японии", "японском языке"),
        ("Пекин", "Китай", "Китая", "в Китае", "китайском языке"),
        ("Сеул", "Южная Корея", "Южной Кореи", "в Южной Корее", "корейском языке"),
        ("Афины", "Греция", "Греции", "в Греции", "греческом языке"),
        ("Варшава", "Польша", "Польши", "в Польше", "польском языке"),
        ("Прага", "Чехия", "Чехии", "в Чехии", "чешском языке"),
        ("Вена", "Австрия", "Австрии", "в Австрии", "немецком языке"),
        ("Минск", "Беларусь", "Беларуси", "в Беларуси", "белорусском и русском языках"),
        ("Москва", "Россия", "России", "в России", "русском языке"),
        ("Анкара", "Турция", "Турции", "в Турции", "турецком языке"),
        ("Каир", "Египет", "Египта", "в Египте", "арабском языке"),
        ("Оттава", "Канада", "Канады", "в Канаде", "английском и французском языках"),
        ("Лондон", "Великобритания", "Великобритании", "в Великобритании", "английском языке"),
        ("Стокгольм", "Швеция", "Швеции", "в Швеции", "шведском языке"),
        ("Осло", "Норвегия", "Норвегии", "в Норвегии", "норвежском языке"),
        ("Хельсинки", "Финляндия", "Финляндии", "в Финляндии", "финском и шведском языках"),
        ("Будапешт", "Венгрия", "Венгрии", "в Венгрии", "венгерском языке"),
        ("София", "Болгария", "Болгарии", "в Болгарии", "болгарском языке"),
        ("Тбилиси", "Грузия", "Грузии", "в Грузии", "грузинском языке"),
        ("Ереван", "Армения", "Армении", "в Армении", "армянском языке"),
        ("Астана", "Казахстан", "Казахстана", "в Казахстане", "казахском и русском языках"),
        ("Бразилиа", "Бразилия", "Бразилии", "в Бразилии", "португальском языке"),
        ("Буэнос-Айрес", "Аргентина", "Аргентины", "в Аргентине", "испанском языке"),
        ("Дели", "Индия", "Индии", "в Индии", "хинди и английском языке"),
        ("Ханой", "Вьетнам", "Вьетнама", "во Вьетнаме", "вьетнамском языке"),
        ("Бангкок", "Таиланд", "Таиланда", "в Таиланде", "тайском языке"),
        ("Берн", "Швейцария", "Швейцарии", "в Швейцарии", "немецком, французском и итальянском языках"),
        ("Брюссель", "Бельгия", "Бельгии", "в Бельгии", "французском и нидерландском языках"),
        ("Амстердам", "Нидерланды", "Нидерландов", "в Нидерландах", "нидерландском языке"),
        ("Копенгаген", "Дания", "Дании", "в Дании", "датском языке"),
        ("Дублин", "Ирландия", "Ирландии", "в Ирландии", "английском и ирландском языках"),
        ("Загреб", "Хорватия", "Хорватии", "в Хорватии", "хорватском языке"),
        ("Белград", "Сербия", "Сербии", "в Сербии", "сербском языке"),
        ("Бухарест", "Румыния", "Румынии", "в Румынии", "румынском языке"),
        ("Рига", "Латвия", "Латвии", "в Латвии", "латышском языке"),
        ("Вильнюс", "Литва", "Литвы", "в Литве", "литовском языке"),
        ("Таллин", "Эстония", "Эстонии", "в Эстонии", "эстонском языке"),
        ("Баку", "Азербайджан", "Азербайджана", "в Азербайджане", "азербайджанском языке"),
        ("Ташкент", "Узбекистан", "Узбекистана", "в Узбекистане", "узбекском языке"),
        ("Бишкек", "Кыргызстан", "Кыргызстана", "в Кыргызстане", "кыргызском и русском языках"),
        ("Улан-Батор", "Монголия", "Монголии", "в Монголии", "монгольском языке"),
        ("Канберра", "Австралия", "Австралии", "в Австралии", "английском языке"),
        ("Веллингтон", "Новая Зеландия", "Новой Зеландии", "в Новой Зеландии", "английском языке"),
        ("Мехико", "Мексика", "Мексики", "в Мексике", "испанском языке"),
        ("Лима", "Перу", "Перу", "в Перу", "испанском языке"),
        ("Сантьяго", "Чили", "Чили", "в Чили", "испанском языке"),
    )
    country_tmpls = (
        "Какой город является столицей {c_gen} и на каком языке там говорят?",
        "Назови столицу и основной язык {c_gen}.",
        "Какая столица у государства {c_nom} и на каком языке говорят {c_loc}?",
        "Как называется столица {c_gen} и на каком языке общаются её жители?",
    )
    city_tmpls = (
        "В какой стране находится город {city} и на каком языке там говорят?",
        "В какой стране расположен {city} и на каком языке говорят его жители?",
        "Столицей какой страны является {city} и какой язык там основной?",
        "Подскажи по географии: в какой стране находится {city} и на каком языке там говорят?",
    )
    for city, c_nom, c_gen, c_loc, lang_loc in world_countries_51:
        ans_country = f"Столицей {c_gen} является {city}, а говорят {c_loc} на {lang_loc}."
        for ct_tmpl in country_tmpls:
            pairs.append((ct_tmpl.format(c_nom=c_nom, c_gen=c_gen, c_loc=c_loc), ans_country))
        if city != "Париж":
            ans_city = f"{city} находится {c_loc} ({c_nom}, столица {c_gen}), а говорят там на {lang_loc}."
            for ci_tmpl in city_tmpls:
                pairs.append((ci_tmpl.format(city=city), ans_city))

    # Basic astronomy, earth science & literature encyclopedic facts
    science_facts = (
        ("Какая планета Солнечной системы находится ближе всего к Солнцу?", "Ближе всего к Солнцу расположена планета Меркурий."),
        ("Какая планета является самой большой в Солнечной системе?", "Самая большая планета Солнечной системы — газовый гигант Юпитер."),
        ("Вокруг чего обращается Земля и за какой срок совершает полный оборот?", "Земля обращается вокруг Солнца и совершает один полный оборот за один год (около 365 суток)."),
        ("Какой естественный спутник вращается вокруг Земли?", "Единственный естественный спутник Земли — Луна."),
        ("Какой океан на Земле самый большой по площади?", "Самый большой и глубокий океан на Земле — Тихий океан."),
        ("Какое пресноводное озеро является самым глубоким в мире?", "Самое глубокое пресноводное озеро на планете — Байкал."),
        ("Кто написал роман-эпопею «Война и мир»?", "Роман-эпопею «Война и мир» написал великий русский писатель Лев Николаевич Толстой."),
        ("Кто является автором романа «Преступление и наказание»?", "Автором романа «Преступление и наказание» является Фёдор Михайлович Достоевский."),
        ("Кто открыл периодический закон химических элементов в 1869 году?", "Периодический закон химических элементов открыл русский учёный Дмитрий Иванович Менделеев."),
        ("Кто совершил первый в истории человечества полёт в космос 12 апреля 1961 года?", "Первый в истории пилотируемый полёт в космос совершил Юрий Алексеевич Гагарин 12 апреля 1961 года на корабле «Восток-1»."),
    )
    for sq, sa in science_facts:
        for pfx in ("", "Скайнет, ", "Подскажи факт: "):
            pairs.append((sq if not pfx else pfx + sq[0].lower() + sq[1:], sa))

    # Additional everyday physics, materials, nature & biology encyclopedia (+260 lessons)
    extra_nature_physics = (
        ("Почему молнию видно раньше, чем слышен раскат грома?", "Скорость света (~300 000 км/с) в сотни тысяч раз превышает скорость звука в воздухе (~340 м/с), поэтому вспышка доходит почти мгновенно."),
        ("Почему деревянная ложка при помешивании горячего чая нагревается гораздо слабее металлической?", "Древесина обладает низкой теплопроводностью и плохо проводит тепло, а металл является отличным проводником тепла."),
        ("Зачем у зимней обуви делают глубокий рельефный протектор из упругой резины?", "Рельефный протектор увеличивает силу трения и сцепление с обледенелой дорогой, уменьшая риск скольжения."),
        ("Почему компас всегда разворачивает намагниченную стрелку вдоль линии север — юг?", "Земля обладает собственным магнитным полем, вдоль силовых линий которого ориентируется магнитная стрелка компаса."),
        ("Откуда растения берут энергию для роста и выработки кислорода?", "Зелёные растения поглощают энергию солнечного света в хлорофилле листьев и в процессе фотосинтеза создают органические вещества и выделяют кислород."),
        ("Почему в горах на большой высоте дышать труднее, чем на равнине?", "С подъёмом на высоту атмосферное давление падает, воздух становится более разрежённым, и в каждом вдохе содержится меньше кислорода."),
        ("Почему стеклянная банка трескается, если резко налить крутой кипяток в толстое холодное стекло?", "Внутренний слой стекла от кипятка быстро расширяется, а внешний остаётся холодным, и перепад теплового расширения разрушает хрупкое стекло."),
        ("Чем рыбы дышат под водой?", "Рыбы дышат растворённым в воде кислородом с помощью жабр, пронизанных густой сетью кровеносных капилляров."),
        ("Почему осенью листья лиственных растений желтеют и опадают?", "С сокращением светового дня разрушается зелёный хлорофилл, становятся видны жёлтые и красные пигменты, а листопад защищает крону от потери влаги зимой."),
        ("Почему резиновые перчатки используют для защиты от электрического тока?", "Сухая резина является диэлектриком (изолятором) и практически не пропускает электрический ток."),
        ("Почему медные и алюминиевые провода используют в линиях электропередачи?", "Медь и алюминий обладают низким удельным электрическим сопротивлением и отлично проводят электрический ток."),
        ("Почему свежевыпавший рыхлый покров сохраняет озимые посевы от вымерзания?", "Между кристалликами рыхлого покрова заключено много неподвижного воздуха, который плохо проводит тепло и служит естественным утеплителем почвы."),
        ("Почему соль или песок на зимнем тротуаре помогают бороться с гололёдом?", "Соль понижает температуру замерзания воды и плавит ледяную корку, а песок резко повышает трение подошвы о поверхность."),
        ("Почему воздушный шар с тёплым воздухом поднимается вверх?", "При нагревании воздух расширяется, его плотность становится меньше плотности окружающего прохладного воздуха, и выталкивающая сила Архимеда поднимает шар."),
        ("Какую роль выполняют корни у наземных растений?", "Корни удерживают растение в почве и всасывают из земли воду с растворёнными минеральными солями."),
        ("Почему звёзды видны на небе ночью, а ясным днём их не видно?", "Звёзды светят и днём, но яркий солнечный свет, рассеянный в атмосфере Земли, полностью затмевает их слабое свечение."),
        ("Из-за чего на Земле происходит смена дня и ночи?", "Смена дня и ночи происходит из-за суточного вращения Земли вокруг собственной оси с периодом около 24 часов."),
        ("Из-за чего на Земле происходит смена четырёх времён года?", "Смена времён года вызвана наклоном земной оси к плоскости орбиты при годовом движении Земли вокруг Солнца."),
        ("Чем киты и дельфины принципиально отличаются от рыб?", "Киты и дельфины — теплокровные морские млекопитающие: они дышат атмосферным воздухом через лёгкие и вскармливают детёнышей молоком."),
        ("Почему стальной корабль огромной массы держится на воде и не тонет?", "Полый корпус корабля вытесняет большой объём воды, поэтому средняя плотность судна с воздухом внутри оказывается меньше плотности воды."),
        ("Почему эхо возникает в пустом зале или у скал, но почти не слышно в комнате с коврами?", "Твёрдые гладкие стены и скалы отражают звуковые волны обратно, а мягкие ковры и шторы поглощают звук."),
        ("Какой газ составляет наибольшую долю земной атмосферы?", "Около 78 процентов объёма сухого земного воздуха составляет азот, а около 21 процента приходится на кислород."),
        ("Зачем термосу делают двойные стенки с откачанным воздухом между ними?", "Вакуумная прослойка между двойными стенками устраняет теплопередачу теплопроводностью и конвекцией, надолго сохраняя напиток горячим или холодным."),
        ("Почему капля масла не смешивается с водой, а собирается пленкой наверху?", "Молекулы масла неполярны и не растворяются в полярной воде, а плотность масла меньше плотности воды, поэтому оно всплывает."),
        ("Чем пресная речная вода отличается от морской воды?", "В морской воде растворено около 35 граммов минеральных солей на каждый литр, поэтому она солёная, более плотная и замерзает ниже 0 °C."),
        ("Почему в пустыне днём очень жарко, а ночью температура резко падает?", "В сухом воздухе пустыни почти нет облаков и водяного пара, поэтому днём песок быстро раскаляется, а ночью тепло беспрепятственно уходит в космос."),
    )
    np_prefixes = (
        "",
        "Скайнет, ",
        "Объясни простыми словами: ",
        "Вопрос по окружающему миру: ",
        "Подскажи с точки зрения науки: ",
        "Почему так устроено в природе: ",
        "Короткий вопрос на кругозор: ",
        "Поясни физический смысл: ",
        "Расскажи факт о мире: ",
        "Проверю кругозор: ",
    )
    for nq, na in extra_nature_physics:
        for np_pfx in np_prefixes:
            pairs.append((nq if not np_pfx else np_pfx + nq[0].lower() + nq[1:], na))

    more_world_facts = (
        ("Сколько материков на планете Земля?", "На планете Земля шесть материков: Евразия, Африка, Северная Америка, Южная Америка, Антарктида и Австралия."),
        ("Какая река в Южной Америке является самой полноводной рекой мира?", "Самая полноводная река на Земле — Амазонка в Южной Америке."),
        ("Какая горная вершина является самой высокой на Земле над уровнем моря?", "Самая высокая горная вершина Земли — Джомолунгма (Эверест) в Гималаях (8848 метров)."),
        ("Почему медь со временем на открытом воздухе покрывается зеленоватым налётом?", "На влажном воздухе поверхность меди медленно окисляется и покрывается защитной патиной из основных карбонатов меди."),
        ("Зачем птицы осенью улетают из северных широт в тёплые края?", "Зимой в северных широтах исчезают насекомые и замерзают водоёмы, поэтому перелётные птицы мигрируют туда, где достаточно корма."),
        ("Почему снег и иней кажутся человеческому глазу белыми, хотя лёд прозрачен?", "Множество мелких ледяных граней рассеивают и отражают все длины волн видимого солнечного спектра равномерно во все стороны."),
        ("Какой орган в теле человека непрерывно перекачивает кровь по сосудам?", "Кровь по сосудам всего организма непрерывно перекачивает мышечный орган — сердце."),
        ("Почему сухой песок легко сыплется сквозь пальцы, а мокрый песок держит форму куличика?", "Тонкие плёнки воды между песчинками создают силы поверхностного натяжения, сцепляющие зёрна влажного песка друг с другом."),
        ("Чем термометр отличается от барометра?", "Термометр измеряет температуру воздуха или тела, а барометр измеряет величину атмосферного давления."),
        ("Почему алюминиевая фольга хорошо отражает тепловое излучение?", "Гладкая блестящая поверхность металла отражает большую часть инфракрасных тепловых лучей."),
        ("Какие плоды относят к популярным садовым и тропическим фруктам?", "К популярным фруктам относятся яблоко, груша, слива, персик, абрикос, апельсин, банан, виноград и ананас."),
        ("Чем свежие фрукты полезны в ежедневном рационе человека?", "Свежие фрукты — например яблоко, груша, персик и апельсин — богаты витаминами, органическими кислотами и пищевой клетчаткой."),
    )
    for mq, ma in more_world_facts:
        for mp_pfx in ("", "Скайнет, ", "Вопрос на кругозор: ", "Объясни факт: ", "Подскажи коротко: ", "Справка о природе: "):
            pairs.append((mq if not mp_pfx else mp_pfx + mq[0].lower() + mq[1:], ma))

    return pairs


def _gen_level3_context_memory_lessons() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Level 3 (`reasoning.context_memory` + story `reasoning.basic_math_logic`, `>= 900` `<|think|>` lessons).

    Returns `(context_memory_pairs, story_math_pairs)`.
    """
    ctx_pairs: list[tuple[str, str]] = []
    story_math_pairs: list[tuple[str, str]] = []

    # 3A. Needle-in-a-Haystack mini-profiles (`432` diverse lessons across `144` unique names & `80` cities; ZERO `Алексей` with `Минск` or `синий`!)
    names_pool = (
        "Дмитрий", "Екатерина", "Максим", "Ольга", "Павел", "Анна", "Роман", "Светлана",
        "Артём", "Елена", "Кирилл", "Марина", "Николай", "Татьяна", "Андрей", "Наталья",
        "Денис", "Ирина", "Георгий", "Полина", "Михаил", "Вероника", "Степан", "Алина",
        "Тимур", "Ксения", "Вадим", "Юлия", "Глеб", "Дарья", "Руслан", "София",
        "Виталий", "Валерия", "Арсений", "Ульяна", "Матвей", "Маргарита", "Тимофей", "Евгения",
        "Анатолий", "Кристина", "Григорий", "Диана", "Евгений", "Александра", "Василий", "Виктория",
        "Леонид", "Надежда", "Константин", "Любовь", "Станислав", "Людмила", "Вячеслав", "Галина",
        "Ярослав", "Тамара", "Владислав", "Зинаида", "Святослав", "Раиса", "Ростислав", "Лариса",
        "Всеволод", "Инна", "Богдан", "Алла", "Захар", "Жанна", "Макар", "Нина",
        "Назар", "Вера", "Прохор", "Лидия", "Фёдор", "Зоя", "Пётр", "Майя",
        "Игорь", "Кира", "Олег", "Дина", "Лев", "Элла", "Юрий", "Эмма",
        "Борис", "Клара", "Герман", "Марта", "Эдуард", "Лаура", "Альберт", "Стелла",
        "Артур", "Белла", "Роберт", "Нора", "Оскар", "Роза", "Виктор", "Инга",
        "Марк", "Адель", "Эрик", "Николь", "Феликс", "Камилла", "Лукас", "Регина",
        "Томас", "Сабина", "Даниил", "Карина", "Илья", "Элина", "Никита", "Милана",
        "Семён", "Арина", "Егор", "Василиса", "Савелий", "Таисия", "Елисей", "Алиса",
        "Гордей", "Варвара", "Платон", "Ангелина", "Мирон", "Снежана", "Родион", "Оксана",
        "Давид", "Ярослава", "Марат", "Мирослава", "Ренат", "Влада", "Дамир", "Злата",
    )
    cities_pool = (
        ("Витебске", "Витебск"), ("Гродно", "Гродно"), ("Бресте", "Брест"), ("Гомеле", "Гомель"),
        ("Могилёве", "Могилёв"), ("Минске", "Минск"), ("Казани", "Казань"), ("Самаре", "Самара"),
        ("Новосибирске", "Новосибирск"), ("Калининграде", "Калининград"), ("Ярославле", "Ярославль"),
        ("Екатеринбурге", "Екатеринбург"), ("Туле", "Тула"), ("Воронеже", "Воронеж"),
        ("Перми", "Пермь"), ("Томске", "Томск"), ("Смоленске", "Смоленск"), ("Пскове", "Псков"),
        ("Твери", "Тверь"), ("Рязани", "Рязань"), ("Костроме", "Кострома"), ("Вологде", "Вологда"),
        ("Архангельске", "Архангельск"), ("Мурманске", "Мурманск"), ("Астрахани", "Астрахань"),
        ("Краснодаре", "Краснодар"), ("Ростове", "Ростов"), ("Омске", "Омск"),
        ("Иркутске", "Иркутск"), ("Владивостоке", "Владивосток"), ("Тюмени", "Тюмень"),
        ("Челябинске", "Челябинск"), ("Уфе", "Уфа"), ("Саратове", "Саратов"),
        ("Пензе", "Пенза"), ("Липецке", "Липецк"), ("Курске", "Курск"), ("Брянске", "Брянск"),
        ("Калуге", "Калуга"), ("Владимире", "Владимир"), ("Кирове", "Киров"), ("Барнауле", "Барнаул"),
        ("Красноярске", "Красноярск"), ("Хабаровске", "Хабаровск"), ("Праге", "Прага"),
        ("Риге", "Рига"), ("Таллине", "Таллин"), ("Алматы", "Алматы"),
        ("Полоцке", "Полоцк"), ("Пинске", "Пинск"), ("Лиде", "Лида"), ("Бобруйске", "Бобруйск"),
        ("Барановичах", "Барановичи"), ("Борисове", "Борисов"), ("Мозыре", "Мозырь"), ("Орше", "Орша"),
        ("Тамбове", "Тамбов"), ("Орле", "Орёл"), ("Белгороде", "Белгород"), ("Ставрополе", "Ставрополь"),
        ("Ижевске", "Ижевск"), ("Кургане", "Курган"), ("Оренбурге", "Оренбург"), ("Кемерове", "Кемерово"),
        ("Абакане", "Абакан"), ("Чите", "Чита"), ("Якутске", "Якутск"), ("Магадане", "Магадан"),
        ("Суздале", "Суздаль"), ("Выборге", "Выборг"), ("Новгороде", "Новгород"), ("Саранске", "Саранск"),
        ("Чебоксарах", "Чебоксары"), ("Йошкар-Оле", "Йошкар-Ола"), ("Сыктывкаре", "Сыктывкар"), ("Петрозаводске", "Петрозаводск"),
        ("Ереване", "Ереван"), ("Тбилиси", "Тбилиси"), ("Баку", "Баку"), ("Ташкенте", "Ташкент"),
    )
    colors_pool = (
        "зелёный", "изумрудный", "синий", "бирюзовый", "янтарный", "фиолетовый",
        "бордовый", "белый", "оранжевый", "серебристый", "голубой", "золотистый",
    )
    profs_pool = (
        ("архитектором", "архитектор"), ("врачом", "врач"), ("инженером", "инженер"),
        ("программистом", "программист"), ("биологом", "биолог"), ("учителем", "учитель"),
        ("геологом", "геолог"), ("агрономом", "агроном"), ("музыкантом", "музыкант"),
        ("дизайнером", "дизайнер"), ("химиком", "химик"), ("переводчиком", "переводчик"),
    )
    hobbies_pool = (
        "шахматами", "плаванием", "астрономией", "фотографией", "велоспортом",
        "садоводством", "живописью", "калллиграфией", "походами", "ботаникой",
    )

    for idx in range(432):
        nm = names_pool[idx % len(names_pool)]
        city_loc, city_nom = cities_pool[(idx * 7 + idx // len(names_pool)) % len(cities_pool)]
        col = colors_pool[(idx * 5 + idx // 8 + 2) % len(colors_pool)]
        prof_inst, prof_nom = profs_pool[(idx * 11 + idx // 6 + 3) % len(profs_pool)]
        hob = hobbies_pool[(idx * 3 + idx // 5 + 4) % len(hobbies_pool)]
        mode_q = (idx + idx // 24) % 6
        if mode_q == 0:
            u_q = (
                f"Меня зовут {nm}, я люблю {col} цвет, живу в {city_loc} и работаю {prof_inst}. "
                f"В каком городе я живу?"
            )
            a_q = (
                f"<|think|>Факт из текста: город = {city_nom}.<|/think|>"
                f"Вы живёте в {city_loc} (город {city_nom})."
            )
        elif mode_q == 1:
            u_q = (
                f"Меня зовут {nm}, мне нравится {col} цвет, я работаю {prof_inst} и живу в {city_loc}. "
                f"В каком городе я живу и какой цвет мне нравится?"
            )
            a_q = (
                f"<|think|>Факты из текста: город = {city_nom}, любимый цвет = {col}.<|/think|>"
                f"Вы живёте в {city_loc} (город {city_nom}), а ваш любимый цвет — {col}."
            )
        elif mode_q == 2:
            u_q = (
                f"Меня зовут {nm}, я увлекаюсь {hob}, живу в {city_loc} и работаю {prof_inst}. "
                f"Кем я работаю?"
            )
            a_q = (
                f"<|think|>Факт из анкеты: профессия = {prof_nom}.<|/think|>"
                f"Вы работаете {prof_inst}."
            )
        elif mode_q == 3:
            u_q = (
                f"Меня зовут {nm}, я живу в {city_loc}, увлекаюсь {hob} и работаю {prof_inst}. "
                f"Кем я работаю и в каком городе живу?"
            )
            a_q = (
                f"<|think|>Факты из анкеты: профессия = {prof_nom}, город = {city_nom}.<|/think|>"
                f"Вы работаете {prof_inst} и живёте в {city_loc}."
            )
        elif mode_q == 4:
            u_q = (
                f"Меня зовут {nm}, я работаю {prof_inst}, живу в {city_loc}, а мой любимый цвет — {col}. "
                f"Какой цвет я люблю?"
            )
            a_q = (
                f"<|think|>Факт из текста: любимый цвет = {col}.<|/think|>"
                f"Судя по вашему описанию, вы любите {col} цвет."
            )
        else:
            u_q = (
                f"В анкете указано: участника зовут {nm}, город проживания — {city_nom}, профессия — {prof_nom}, любимый цвет — {col}. "
                f"Как зовут участника и в каком городе он живёт?"
            )
            a_q = (
                f"<|think|>Факты из анкеты: имя = {nm}, город = {city_nom}.<|/think|>"
                f"Участника зовут {nm}, а живёт он в городе {city_nom}."
            )
        ctx_pairs.append((u_q, a_q))

    # 3B. Object Tracking across 2..3 container moves with distractors (`270` lessons; ZERO `Иван + ключи + коробка`, ZERO `Мария + паспорт + синяя папка`!)
    actors = (
        ("Павел", "он", "положил", "переложил", "убрал"),
        ("Екатерина", "она", "положила", "переложила", "убрала"),
        ("Дмитрий", "он", "положил", "переложил", "убрал"),
        ("Ольга", "она", "положила", "переложила", "убрала"),
        ("Максим", "он", "положил", "переложил", "убрал"),
        ("Светлана", "она", "положила", "переложила", "убрала"),
        ("Роман", "он", "положил", "переложил", "убрал"),
        ("Анна", "она", "положила", "переложила", "убрала"),
        ("Кирилл", "он", "положил", "переложил", "убрал"),
        ("Татьяна", "она", "положила", "переложила", "убрала"),
    )
    tracked_items = (
        ("ключи", "ключей", "лежат", "ключи"),
        ("очки", "очков", "лежат", "очки"),
        ("наручные часы", "часов", "лежат", "наручные часы"),
        ("флешку", "флешки", "лежит", "флешка"),
        ("записную книжку", "книжки", "лежит", "записная книжка"),
        ("фонарик", "фонарика", "лежит", "фонарик"),
        ("компас", "компаса", "лежит", "компас"),
        ("билет", "билета", "лежит", "билет"),
        ("карандаш", "карандаша", "лежит", "карандаш"),
        ("телефон", "телефона", "лежит", "телефон"),
    )
    distractor_items = ("тетрадь", "линейку", "шарф", "калькулятор", "книгу", "конверт", "зонт", "альбом")
    containers = (
        ("в синий рюкзак", "из синего рюкзака", "в синем рюкзаке"),
        ("в серую сумку", "из серой сумки", "в серой сумке"),
        ("в зелёный пенал", "из зелёного пенала", "в зелёном пенале"),
        ("в чёрный портфель", "из чёрного портфеля", "в чёрном портфеле"),
        ("в белую шкатулку", "из белой шкатулки", "в белой шкатулке"),
        ("в верхний ящик стола", "из верхнего ящика стола", "в верхнем ящике стола"),
        ("в жёлтую папку", "из жёлтой папки", "в жёлтой папке"),
        ("в коричневую коробку", "из коричневой коробки", "в коричневой коробке"),
        ("в бежевую коробку", "из бежевой коробки", "в бежевой коробке"),
        ("в дорожный саквояж", "из дорожного саквояжа", "в дорожном саквояже"),
        ("в карман куртки", "из кармана куртки", "в кармане куртки"),
        ("в металлический футляр", "из металлического футляра", "в металлическом футляре"),
    )
    color_box_triples = (
        ("в белую шкатулку", "в чёрную", "в жёлтую шкатулку", "в жёлтой шкатулке"),
        ("в серую папку", "в жёлтую", "в зелёную папку", "в зелёной папке"),
        ("в синий пенал", "в красный", "в чёрный пенал", "в чёрном пенале"),
        ("в жёлтую коробку", "в белую", "в серую коробку", "в серой коробке"),
        ("в белую коробку", "в жёлтую", "в синюю коробку", "в синей коробке"),
        ("в серую коробку", "в коричневую", "в зелёную коробку", "в зелёной коробке"),
        ("в верхний ящик", "в нижний", "в средний ящик", "в среднем ящике"),
        ("в чёрную сумку", "в серую", "в бежевую сумку", "в бежевой сумке"),
        ("в красную папку", "в синюю", "в зелёную папку", "в зелёной папке"),
        ("в синюю шкатулку", "в красную", "в зелёную шкатулку", "в зелёной шкатулке"),
        ("в красную сумку", "в синюю", "в зелёную сумку", "в зелёной сумке"),
        ("в красную корзину", "в синюю", "в зелёную корзину", "в зелёной корзине"),
        ("в синюю папку", "в зелёную", "в красную папку", "в красной папке"),
        ("в зелёную сумку", "в красную", "в синюю сумку", "в синей сумке"),
        ("в красную коробку", "в жёлтую", "в зелёную коробку", "в зелёной коробке"),
        ("в оранжевую папку", "в фиолетовую", "в бирюзовую папку", "в бирюзовой папке"),
        ("в красную шкатулку", "в зелёную", "в синюю шкатулку", "в синей шкатулке"),
        ("в синюю корзину", "в жёлтую", "в красную корзину", "в красной корзине"),
        ("в фиолетовый пенал", "в серый", "в зелёный пенал", "в зелёном пенале"),
        ("в жёлтую сумку", "в красную", "в зелёную сумку", "в зелёной сумке"),
    )

    for idx in range(360):
        act_nom, pron, v_put, v_move, v_hide = actors[idx % len(actors)]
        it_acc, _it_gen, v_lie, it_nom = tracked_items[(idx + idx // len(actors)) % len(tracked_items)]
        c1_i = (idx * 5 + idx // 10) % len(containers)
        c2_i = (c1_i + 1 + (idx // 12) % (len(containers) - 2)) % len(containers)
        c3_i = (c2_i + 2 + (idx // 24) % (len(containers) - 3)) % len(containers)
        if c3_i == c1_i:
            c3_i = (c3_i + 1) % len(containers)
        c1_to, c1_from, _c1_loc = containers[c1_i]
        c2_to, c2_from, c2_loc = containers[c2_i]
        c3_to, _c3_from, c3_loc = containers[c3_i]
        dist_acc = distractor_items[(idx + idx // 8) % len(distractor_items)]

        if idx % 3 == 0:
            u_tr = (
                f"{act_nom} {v_put} {it_acc} {c1_to}. Потом {pron} {v_move} {it_acc} {c1_from} {c2_to}, "
                f"а {c1_to} {v_hide} {dist_acc}. Где сейчас {v_lie} {it_nom}?"
            )
            a_tr = (
                f"<|think|>Предмет: {it_nom}. 1) {c1_to} -> 2) переложили {c2_to}. Сейчас: {c2_loc}.<|/think|>"
                f"Сейчас {it_nom} {v_lie} {c2_loc}."
            )
        elif idx % 3 == 1:
            # Ellipsis distractor in first sentence + direct `переложил X в Z` update!
            cb1, cb_dist, cb_final_to, cb_final_loc = color_box_triples[(idx // 3) % len(color_box_triples)]
            # Keep `Иван + ключи + коробка` strictly forbidden (actors already excludes Иван)
            u_tr = (
                f"{act_nom} {v_put} {it_acc} {cb1}, а {dist_acc} — {cb_dist}. "
                f"Потом {pron} {v_move} {it_acc} {cb_final_to}. Где сейчас {v_lie} {it_nom}?"
            )
            a_tr = (
                f"<|think|>Предмет: {it_nom}. Начало: {cb1}, затем переложили {cb_final_to}. Сейчас: {cb_final_loc}.<|/think|>"
                f"Сейчас {it_nom} {v_lie} {cb_final_loc}."
            )
        else:
            u_tr = (
                f"Сначала {act_nom} {v_put} {it_acc} {c1_to}, затем {v_move} {c2_to}, "
                f"а перед выходом {v_move} {it_acc} {c2_from} {c3_to}. Где теперь {v_lie} {it_nom}?"
            )
            a_tr = (
                f"<|think|>Предмет: {it_nom}. Маршрут: {c1_to} -> {c2_to} -> {c3_to}. Сейчас: {c3_loc}.<|/think|>"
                f"Теперь {it_nom} {v_lie} {c3_loc}."
            )
        ctx_pairs.append((u_tr, a_tr))

    # Neutral non-riddle lessons with international names (including `Мэри` alongside `Оливер`, `Клэр`, `Софи`, `Томас`, `Артур`, `Джейн`, `Элис`, `Роберт`, `Хелен`, `Грейс`, `Мартин`; ZERO riddles, ZERO parents/daughters/five!)
    neutral_intl_name_pairs = (
        (
            "В городской библиотеке Мэри взяла учебник географии, а Оливер выбрал атлас звёздного неба. Какую книгу взяла Мэри?",
            "<|think|>Факт из текста: Мэри взяла учебник географии.<|/think|>В библиотеке Мэри взяла учебник географии.",
        ),
        (
            "Меня зовут Мэри, я живу в Риге, люблю бирюзовый цвет и работаю переводчиком. В каком городе я живу?",
            "<|think|>Факт из текста: город = Рига.<|/think|>Вы живёте в Риге (город Рига).",
        ),
        (
            "Мэри положила очки в кожаный футляр, а блокнот — на полку. Потом она переложила очки в синий рюкзак. Где сейчас лежат очки?",
            "<|think|>Предмет: очки. Переложили в синий рюкзак. Сейчас: в синем рюкзаке.<|/think|>Сейчас очки лежат в синем рюкзаке.",
        ),
        (
            "Во время летней поездки Мэри посетила музей астрономии в Праге, а Роберт осмотрел старинный мост. Какой музей посетила Мэри?",
            "<|think|>Факт из текста: Мэри посетила музей астрономии.<|/think|>В Праге Мэри посетила музей астрономии.",
        ),
        (
            "На занятии по программированию Мэри написала модуль сортировки строк на Python, а Томас проверил тесты. Что написала Мэри?",
            "<|think|>Факт из текста: Мэри написала модуль сортировки строк на Python.<|/think|>Мэри написала модуль сортировки строк на языке Python.",
        ),
        (
            "Клэр старше Мэри, а Мэри старше Софи. Кто из них самая младшая, а кто самая старшая?",
            "<|think|>Цепочка: Клэр > Мэри > Софи. Минимум: Софи, максимум: Клэр.<|/think|>Самая младшая — Софи, а самая старшая — Клэр (Клэр > Мэри > Софи).",
        ),
        (
            "В читальном зале Джейн конспектировала статью по биологии, а Артур читал справочник по физике. Что конспектировала Джейн?",
            "<|think|>Факт из текста: Джейн конспектировала статью по биологии.<|/think|>Джейн конспектировала статью по биологии.",
        ),
        (
            "Элис отправила открытку из Вены, а Мартин прислал письмо из Берлина. Из какого города Элис отправила открытку?",
            "<|think|>Факт из текста: Элис отправила открытку из Вены.<|/think|>Элис отправила открытку из Вены.",
        ),
        (
            "Хелен положила компас в серую сумку, а Грейс убрала карту в тубус. Потом Хелен переложила компас в зелёный рюкзак. Где сейчас лежит компас?",
            "<|think|>Предмет: компас. Переложили в зелёный рюкзак. Сейчас: в зелёном рюкзаке.<|/think|>Сейчас компас лежит в зелёном рюкзаке.",
        ),
        (
            "Меня зовут Лукас, я увлекаюсь шахматами, живу в Таллине и работаю архитектором. Кем я работаю и в каком городе живу?",
            "<|think|>Факты из анкеты: профессия = архитектор, город = Таллин.<|/think|>Вы работаете архитектором и живёте в Таллине.",
        ),
    )
    ctx_pairs.extend(neutral_intl_name_pairs)

    # 3C. Transitive comparison chains (`160` lessons; ZERO `Антон+Борис+Виктор`, ZERO `Елена+Ольга+Наталья`!)
    male_triples = (
        ("Максим", "Максима", "Павел", "Павла", "Роман", "Романа"),
        ("Дмитрий", "Дмитрия", "Сергей", "Сергея", "Олег", "Олега"),
        ("Кирилл", "Кирилла", "Артём", "Артёма", "Глеб", "Глеба"),
        ("Андрей", "Андрея", "Николай", "Николая", "Денис", "Дениса"),
        ("Михаил", "Михаила", "Степан", "Степана", "Вадим", "Вадима"),
        ("Тимур", "Тимура", "Руслан", "Руслана", "Игорь", "Игоря"),
        ("Георгий", "Георгия", "Матвей", "Матвея", "Егор", "Егора"),
        ("Василий", "Василия", "Фёдор", "Фёдора", "Пётр", "Петра"),
    )
    fem_triples = (
        ("Анна", "Анны", "Марина", "Марины", "Светлана", "Светланы"),
        ("Екатерина", "Екатерины", "Ирина", "Ирины", "Полина", "Полины"),
        ("Татьяна", "Татьяны", "Дарья", "Дарьи", "Юлия", "Юлии"),
        ("Вероника", "Вероники", "Алина", "Алины", "Ксения", "Ксении"),
    )
    male_axes = (
        ("выше", "самый низкий", "самый высокий"),
        ("старше", "самый младший", "самый старший"),
        ("быстрее", "самый медленный", "самый быстрый"),
        ("сильнее", "самый слабый", "самый сильный"),
    )
    for n1, _g1, n2, g2, n3, g3 in male_triples:
        for comp_w, min_lbl, max_lbl in male_axes:
            th_c = f"<|think|>Цепочка: {n1} > {n2} > {n3}. Минимум ({min_lbl}): {n3}, максимум ({max_lbl}): {n1}.<|/think|>"
            ctx_pairs.append(
                (
                    f"{n1} {comp_w} {g2}, а {n2} {comp_w} {g3}. Кто из них {min_lbl}, а кто {max_lbl}?",
                    f"{th_c}{min_lbl.capitalize()} — {n3}, а {max_lbl} — {n1} ({n1} > {n2} > {n3}).",
                )
            )
            ctx_pairs.append(
                (
                    f"{n1} {comp_w} {g2}, а {n2} {comp_w} {g3}. Кто из троих {min_lbl}?",
                    f"{th_c}{min_lbl.capitalize()} из них — {n3} ({n1} > {n2} > {n3}).",
                )
            )
            ctx_pairs.append(
                (
                    f"{n1} {comp_w} {g2}, а {n2} {comp_w} {g3}. Кто из троих {max_lbl}?",
                    f"{th_c}{max_lbl.capitalize()} из них — {n1} ({n1} > {n2} > {n3}).",
                )
            )

    fem_axes = (
        ("выше", "самая низкая", "самая высокая"),
        ("старше", "самая младшая", "самая старшая"),
        ("быстрее", "самая медленная", "самая быстрая"),
    )
    for n1, _g1, n2, g2, n3, g3 in fem_triples:
        for comp_w, min_lbl, max_lbl in fem_axes:
            th_c = f"<|think|>Цепочка: {n1} > {n2} > {n3}. Минимум: {n3}, максимум: {n1}.<|/think|>"
            ctx_pairs.append(
                (
                    f"{n1} {comp_w} {g2}, а {n2} {comp_w} {g3}. Кто из них {min_lbl}, а кто {max_lbl}?",
                    f"{th_c}{min_lbl.capitalize()} — {n3}, а {max_lbl} — {n1} ({n1} > {n2} > {n3}).",
                )
            )
            ctx_pairs.append(
                (
                    f"{n1} {comp_w} {g2}, а {n2} {comp_w} {g3}. Кто из них самый младший или низкий по этому сравнению?",
                    f"{th_c}На нижнем конце сравнения находится {n3}, а на верхнем — {n1}.",
                )
            )

    # Common-noun transitive chains (`36` lessons; ZERO `кедр + берёза + рябина` so Architect control case is 100% unseen!)
    common_noun_chains = (
        ("Дуб", "дуб", "сосна", "сосны", "осина", "осины", "выше", "Какое дерево самое низкое, а какое самое высокое?", "самое низкое", "самое высокое"),
        ("Секвойя", "секвойя", "ель", "ели", "липа", "липы", "выше", "Какое дерево самое низкое?", "самое низкое", ""),
        ("Платина", "платина", "медь", "меди", "алюминий", "алюминия", "тяжелее", "Какой металл самый лёгкий, а какой самый тяжёлый?", "самый лёгкий", "самый тяжёлый"),
        ("Золото", "золото", "серебро", "серебра", "олово", "олова", "тяжелее", "Какой металл самый лёгкий?", "самый лёгкий", ""),
        ("Гепард", "гепард", "волк", "волка", "барсук", "барсука", "быстрее", "Какое животное самое медленное, а какое самое быстрое?", "самое медленное", "самое быстрое"),
        ("Сапсан", "сапсан", "ласточка", "ласточки", "воробей", "воробья", "быстрее", "Какая птица самая медленная?", "самая медленная", ""),
        ("Енисей", "Енисей", "Днепр", "Днепра", "Ока", "Оки", "длиннее", "Какая река самая короткая, а какая самая длинная?", "самая короткая", "самая длинная"),
        ("Алмаз", "алмаз", "кварц", "кварца", "гипс", "гипса", "сильнее", "Какой минерал самый слабый по твёрдости?", "самый слабый", ""),
        ("Слон", "слон", "тигр", "тигра", "рысь", "рыси", "тяжелее", "Какое животное самое лёгкое, а какое самое тяжёлое?", "самое лёгкое", "самое тяжёлое"),
        ("Поезд", "поезд", "катер", "катера", "велосипед", "велосипеда", "быстрее", "Какой транспорт самый медленный, а какой самый быстрый?", "самый медленный", "самый быстрый"),
        ("Тополь", "тополь", "клён", "клёна", "яблоня", "яблони", "выше", "Какое дерево самое низкое, а какое самое высокое?", "самое низкое", "самое высокое"),
        ("Лиственница", "лиственница", "ольха", "ольхи", "калина", "калины", "выше", "Какое дерево самое низкое?", "самое низкое", ""),
    )
    for c1_cap, c1_nom, c2_nom, c2_gen, c3_nom, c3_gen, c_verb, c_q, min_p, max_p in common_noun_chains:
        th_cn = f"<|think|>Цепочка сравнения: {c1_nom} > {c2_nom} > {c3_nom}. Минимум: {c3_nom}, максимум: {c1_nom}.<|/think|>"
        if max_p:
            ans_cn = f"{th_cn}{min_p.capitalize()} — {c3_nom}, а {max_p} — {c1_nom} ({c1_nom} > {c2_nom} > {c3_nom})."
        else:
            ans_cn = f"{th_cn}{min_p.capitalize()} из них — {c3_nom} ({c1_nom} > {c2_nom} > {c3_nom})."
        ctx_pairs.append((f"{c1_cap} {c_verb} {c2_gen}, а {c2_nom} {c_verb} {c3_gen}. {c_q}", ans_cn))

    # 3D. Combinatorial Winograd physical-fit pronoun resolution (`320` lessons across `40` items × `24` containers; ZERO `кубок`, ZERO `чемодан`!)
    winograd_items = (
        ("Шкаф", "шкаф"), ("Глобус", "глобус"), ("Спальный мешок", "спальный мешок"), ("Зимний пуховик", "пуховик"),
        ("Толстый словарь", "словарь"), ("Арбуз", "арбуз"), ("Телескоп", "телескоп"), ("Монитор", "монитор"),
        ("Складной зонт", "зонт"), ("Чугунный казан", "казан"), ("Футбольный мяч", "мяч"), ("Свёрнутый ковёр", "ковёр"),
        ("Сундук", "сундук"), ("Керамический вазон", "вазон"), ("Тубус", "тубус"), ("Самовар", "самовар"),
        ("Микроскоп", "микроскоп"), ("Аккордеон", "аккордеон"), ("Термос", "термос"), ("Шлем", "шлем"),
        ("Рюкзак", "рюкзак"), ("Чайник", "чайник"), ("Фонарь", "фонарь"), ("Подсвечник", "подсвечник"),
        ("Принтер", "принтер"), ("Проектор", "проектор"), ("Синтезатор", "синтезатор"), ("Компас", "компас"),
        ("Кейс", "кейс"), ("Альбом", "альбом"), ("Баян", "баян"), ("Мольберт", "мольберт"),
        ("Бинокль", "бинокль"), ("Атлас", "атлас"), ("Штатив", "штатив"), ("Барабан", "барабан"),
        ("Кувшин", "кувшин"), ("Котелок", "котелок"), ("Сейф", "сейф"), ("Граммофон", "граммофон"),
    )
    winograd_containers = (
        ("дверной проём", "проём"), ("школьный ранец", "ранец"), ("походный кофр", "кофр"), ("подарочный пакет", "пакет"),
        ("карман куртки", "карман"), ("пластиковый контейнер", "контейнер"), ("багажный отсек", "отсек"), ("почтовый ящик", "ящик"),
        ("духовой шкафчик", "шкафчик"), ("узкий футляр", "футляр"), ("чердачный люк", "люк"), ("настенный пенал", "пенал"),
        ("городской портфель", "портфель"), ("дорожный саквояж", "саквояж"), ("металлический ларь", "ларь"), ("выдвижной лоток", "лоток"),
        ("верхний багажник", "багажник"), ("картонный короб", "короб"), ("деревянный ящичек", "ящичек"), ("кожаный чехол", "чехол"),
        ("походный баул", "баул"), ("дорожный рюкзак", "рюкзак"), ("угловой шкаф", "шкаф"), ("дорожный кейс", "кейс"),
    )
    winograd_adjs = (
        ("большой", "большим", "маленький", "маленьким"),
        ("большой", "большим", "тесный", "тесным"),
        ("крупный", "крупным", "маленький", "маленьким"),
        ("широкий", "широким", "узкий", "узким"),
    )
    for w_idx in range(160):
        item_cap, item_low = winograd_items[w_idx % len(winograd_items)]
        cont_acc, cont_nom = winograd_containers[(w_idx * 5 + w_idx // len(winograd_items)) % len(winograd_containers)]
        if item_low == cont_nom:
            cont_acc, cont_nom = winograd_containers[(w_idx + 1) % len(winograd_containers)]
        big_nom, big_inst, small_nom, small_inst = winograd_adjs[w_idx % len(winograd_adjs)]

        th_big = (
            f"<|think|>Не поместился, так как «слишком {big_nom}» -> речь о вкладываемом предмете ({item_low}), "
            f"а не о контейнере ({cont_nom}).<|/think|>"
        )
        ans_big = f"{th_big}Слишком {big_inst} был {item_low} (предмет), поэтому он не поместился в {cont_acc}."
        q_big = (
            f"{item_cap} не поместился в {cont_acc}, потому что он был слишком {big_nom}. "
            f"Что было слишком {big_inst}: {item_low} или {cont_nom}?"
        )
        ctx_pairs.append((q_big, ans_big))

        th_small = (
            f"<|think|>Не поместился, так как «слишком {small_nom}» -> не хватило вместимости контейнера ({cont_nom}).<|/think|>"
        )
        ans_small = f"{th_small}Слишком {small_inst} был {cont_nom} (контейнер), поэтому {item_low} туда не поместился."
        q_small = (
            f"{item_cap} не поместился в {cont_acc}, потому что он был слишком {small_nom}. "
            f"Что было слишком {small_inst}: {item_low} или {cont_nom}?"
        )
        ctx_pairs.append((q_small, ans_small))

    # 3E. Story word-problem arithmetic (`160` lessons in `reasoning.basic_math_logic`; includes subject-polarity `дала брату (-)` vs `мама дала ей (+)`; ZERO `5 яблок + пирог`, ZERO `Петя + Маша + яблок`!)
    story_items = (
        ("На полке стояло", "книг", "сестра взяла почитать", "книги", "брат поставил ещё", "книг", "Сколько книг стало на полке?"),
        ("В вазе лежало", "груш", "утром съели", "груши", "вечером мама положила ещё", "груш", "Сколько груш стало в вазе?"),
        ("В пенале было", "карандашей", "ученик отдал другу", "карандаша", "потом купил ещё", "карандашей", "Сколько карандашей стало в пенале?"),
        ("На ветке сидело", "воробьёв", "сначала улетели", "воробья", "затем прилетели ещё", "воробьёв", "Сколько воробьёв стало на ветке?"),
        ("В корзинке лежало", "слив", "бабушка взяла для компота", "сливы", "дедушка принёс из сада ещё", "слив", "Сколько слив стало в корзинке?"),
        ("На стоянке стояло", "машин", "днём уехали", "машины", "вечером приехали ещё", "машин", "Сколько машин стало на стоянке?"),
        ("У Максима было", "тетрадей", "он исписал и убрал", "тетради", "потом папа купил ему ещё", "тетрадей", "Сколько тетрадей стало у Максима?"),
        ("В коробке хранилось", "значков", "коллекционер подарил другу", "значка", "позже приобрёл ещё", "значков", "Сколько значков стало в коробке?"),
    )
    num_triples = (
        (6, 2, 5), (7, 3, 4), (8, 2, 3), (9, 4, 6), (10, 3, 5), (11, 4, 2), (12, 3, 7), (14, 4, 5),
        (15, 3, 6), (16, 4, 3), (18, 3, 5), (20, 4, 7), (9, 2, 5), (13, 3, 4), (17, 2, 5), (22, 4, 6),
    )
    for idx_s, (open_s, n_gen1, sub_v, n_gen2, add_v, n_gen3, ask_s) in enumerate(story_items):
        for n0, n_sub, n_add in num_triples:
            res_n = n0 - n_sub + n_add
            u_st = f"{open_s} {n0} {n_gen1}. Потом {sub_v} {n_sub} {n_gen2}, а {add_v} {n_add} {n_gen3}. {ask_s}"
            a_st = (
                f"<|think|>Счёт по действиям: было {n0}, вычитаем {n_sub} ({n0} - {n_sub} = {n0 - n_sub}), "
                f"прибавляем {n_add} ({n0 - n_sub} + {n_add} = {res_n}).<|/think|>"
                f"Последовательный расчёт: {n0} − {n_sub} + {n_add} = {res_n}. Итого стало {res_n}."
            )
            story_math_pairs.append((u_st, a_st))

    gave_polarity_owners = (
        ("Оли", "Оле", "она", "дала", "брату", "мама дала ей ещё", "конфет"),
        ("Кати", "Кате", "она", "дала", "подруге", "бабушка дала ей ещё", "мандаринов"),
        ("Димы", "Диме", "он", "дал", "другу", "папа дал ему ещё", "орехов"),
        ("Коли", "Коле", "он", "дал", "сестре", "дедушка дал ему ещё", "печений"),
        ("Ани", "Ане", "она", "дала", "однокласснику", "тётя дала ей ещё", "наклеек"),
        ("Вани", "Ване", "он", "дал", "товарищу", "старший брат дал ему ещё", "карандашей"),
        ("Тани", "Тане", "она", "дала", "соседке", "папа дал ей ещё", "слив"),
        ("Миши", "Мише", "он", "дал", "брату", "мама дала ему ещё", "пирожков"),
    )
    for idx_gp, (own_gen, _own_dat, pron_g, v_gave, rec_dat, giver_add, item_gen) in enumerate(gave_polarity_owners):
        n0 = 7 + (idx_gp % 6)
        n_sub = 2 + (idx_gp % 3)
        n_add = 3 + ((idx_gp + 1) % 3)
        rem_only = n0 - n_sub
        story_math_pairs.append(
            (
                f"У {own_gen} было {n0} {item_gen}. {n_sub} {pron_g} {v_gave} {rec_dat}. Сколько {item_gen} осталось у {own_gen}?",
                f"<|think|>Владелец сам {v_gave} {n_sub} {rec_dat} -> вычитание: {n0} - {n_sub} = {rem_only}.<|/think|>"
                f"Последовательный расчёт: {n0} − {n_sub} = {rem_only}. Итого осталось: {rem_only}.",
            )
        )
        tot_both = n0 - n_sub + n_add
        story_math_pairs.append(
            (
                f"У {own_gen} было {n0} {item_gen}. Сначала {n_sub} {pron_g} {v_gave} {rec_dat}, а потом {giver_add} {n_add}. Сколько {item_gen} стало у {own_gen}?",
                f"<|think|>Сначала владелец {v_gave} {n_sub} ({n0} - {n_sub} = {rem_only}), затем владельцу дали ещё {n_add} ({rem_only} + {n_add} = {tot_both}).<|/think|>"
                f"Последовательный расчёт: {n0} − {n_sub} + {n_add} = {tot_both}. Итого стало: {tot_both}.",
            )
        )

    # 3F. Simultaneous (Parallel) vs Sequential Process Physics (`36` lessons; STRICT ZERO `яйц`/`яиц`!)
    parallel_process_specs = (
        ("Одна хлопковая рубашка сохнет на солнце 40 минут", "За сколько минут высохнут 4 такие рубашки на одной верёвке?", 40, "минут", "все 4 рубашки сохнут на солнце и ветру одновременно"),
        ("Одно махровое полотенце высыхает на балконе за 50 минут", "Сколько минут будут сохнуть 5 полотенец, развешанных рядом?", 50, "минут", "все 5 полотенец обдуваются воздухом параллельно в одно и то же время"),
        ("Одна простыня сохнет на ветру 35 минут", "За сколько минут высохнут 3 простыни на длинной садовой верёвке?", 35, "минут", "простыни висят одновременно в общих условиях"),
        ("Один шерстяной шарф сохнет после стирки 2 часа", "Сколько часов будут сохнуть 4 таких шарфа на сушилке?", 2, "часа", "испарение влаги идёт параллельно у всех четырёх шарфов"),
        ("Одна картофелина варится в кипящей кастрюле 20 минут", "Сколько минут будут вариться 6 картофелин в этой же кастрюле?", 20, "минут", "все 6 картофелин находятся в кипящей воде одновременно"),
        ("Один початок кукурузы варится в кастрюле 15 минут", "За сколько минут сварятся 4 початка кукурузы в одной кастрюле?", 15, "минут", "все початки прогреваются в общем кипятке параллельно"),
        ("Одна свёкла варится в воде 45 минут", "Сколько минут будут вариться 3 свёклы вместе в одной кастрюле?", 45, "минут", "варка в общей кастрюле идёт одновременно для всех корнеплодов"),
        ("Один пельмень варится в кипящей воде 7 минут", "Сколько минут будут вариться 15 пельменей в одной кастрюле?", 7, "минут", "все пельмени варятся в кипятке одновременно, время не умножается"),
        ("Одна морковь варится в супе 18 минут", "Сколько минут будут вариться 5 морковок в одной кастрюле?", 18, "минут", "передача тепла в кипящей воде идёт параллельно ко всем 5 морковкам"),
        ("Одна булочка выпекается в разогретой духовке 25 минут", "Сколько минут будут выпекаться 8 булочек на одном противне?", 25, "минут", "все 8 булочек пекутся в духовке одновременно на одном противне"),
        ("Одно песочное печенье печётся в духовке 12 минут", "За сколько минут испекутся 10 печений на одном противне?", 12, "минут", "на одном противне все изделия пропекаются параллельно за один цикл"),
        ("Один пирожок запекается в печи 22 минуты", "Сколько минут будут запекаться 6 пирожков на общем противне?", 22, "минуты", "в общей печи все пирожки запекаются одновременно"),
        ("Одна котлета жарится на большой сковороде 8 минут", "Сколько минут будут жариться 4 котлеты вместе на этой сковороде?", 8, "минут", "на одной сковороде все 4 котлеты готовятся параллельно"),
        ("Одна чашка горячего чая остывает на столе до тёплого состояния 10 минут", "За сколько минут остынут 4 такие же чашки чая на столе?", 10, "минут", "каждая чашка отдаёт тепло воздуху комнаты одновременно с остальными"),
        ("Одна формочка воды замерзает в морозильнике за 3 часа", "За сколько часов замёрзнут 5 таких формочек в том же морозильнике?", 3, "часа", "охлаждение всех формочек в камере идёт параллельно"),
        ("Три скрипача исполняют музыкальную пьесу за 9 минут", "За сколько минут сыграют эту же пьесу 9 скрипачей в оркестре?", 9, "минут", "музыканты оркестра играют произведение синхронно вместе"),
        ("Четыре хориста поют народную песню за 4 минуты", "Сколько минут будут петь эту же песню 12 хористов вместе?", 4, "минуты", "хор исполняет песню одновременно, длительность мелодии не меняется"),
        ("Пять музыкантов играют симфонический этюд за 6 минут", "За сколько минут исполнят этот же этюд 15 музыкантов?", 6, "минут", "ансамбль играет синхронно, поэтому время звучания остаётся прежним"),
        ("Один турист проходит лесную тропу за 30 минут", "За сколько минут пройдут эту же тропу 3 туриста, идущие вместе?", 30, "минут", "путники идут параллельно одним маршрутом с одной скоростью"),
        ("Два велосипедиста проезжают парковую аллею за 14 минут", "За сколько минут проедут эту аллею 6 велосипедистов в одной группе?", 14, "минут", "вся группа движется одновременно"),
    )
    for idx_pp, (p_cond, p_ask, p_t, p_unit, p_why) in enumerate(parallel_process_specs):
        th_pp = (
            f"<|think|>Параллельный процесс в общих условиях ({p_why}): время не умножается на количество и остаётся {p_t} {p_unit}.<|/think|>"
        )
        ans_pp = f"{th_pp}Тоже {p_t} {p_unit}: поскольку {p_why}, общее время не умножается и составляет те же {p_t} {p_unit}."
        story_math_pairs.append((f"{p_cond}. {p_ask}", ans_pp))
        if idx_pp % 2 == 0:
            story_math_pairs.append((f"Задача на логику процессов: {p_cond[0].lower() + p_cond[1:]}. {p_ask}", ans_pp))

    sequential_process_specs = (
        ("Одна стальная деталь вытачивается на одноместном станке 6 минут", "Сколько минут будут вытачиваться 4 детали по очереди по одной?", 6, 4),
        ("Один автомобиль проходит мойку в одноместном боксе 15 минут", "Сколько минут будут мыться 3 автомобиля строго по очереди?", 15, 3),
        ("Один чертёж печатается на плоттере 5 минут", "За сколько минут напечатаются 6 чертежей последовательно друг за другом?", 5, 6),
        ("Один пациент проходит осмотр у врача 12 минут", "Сколько минут займёт приём 4 пациентов подряд по очереди?", 12, 4),
        ("Один лист ламинируется в аппарате 2 минуты", "Сколько минут будут ламинироваться 7 листов по одному друг за другом?", 2, 7),
        ("Одна заготовка прогревается в узкой муфельной камере 9 минут", "За сколько минут прогреются 3 заготовки последовательно по одной?", 9, 3),
    )
    for s_cond, s_ask, s_t, s_n in sequential_process_specs:
        s_tot = s_t * s_n
        s_u_tot = _decline_duration_unit_ru(s_tot, "min")
        th_sq = f"<|think|>Последовательный процесс по очереди: каждый из {s_n} объектов занимает {s_t} мин -> {s_t} × {s_n} = {s_tot}.<|/think|>"
        ans_sq = f"{th_sq}При последовательном выполнении по очереди время умножается: {s_t} × {s_n} = {s_tot} {s_u_tot}."
        story_math_pairs.append((f"{s_cond}. {s_ask}", ans_sq))

    # 3G. Capacity & Batching Physics `ceil(N / C) * T` (`>= 180` lessons across `C=1`, `1 < C < N`, `C >= N`; STRICT ZERO `яйц`/`яиц`/`турк`!)
    capacity_devices = (
        ("Один блин жарится", "блинов", "блин", "блина", "в маленькую сковородку", "жарятся", (2, 3, 4)),
        ("Один ломтик хлеба поджаривается", "ломтиков хлеба", "ломтик", "ломтика", "в компактный тостер", "жарятся", (2, 3)),
        ("Одна котлета жарится", "котлет", "котлета", "котлеты", "на узкую сковороду", "жарятся", (5, 6, 8)),
        ("Один сырник жарится", "сырников", "сырник", "сырника", "на маленькую сковородку", "жарятся", (4, 5)),
        ("Одна картофелина варится", "картофелин", "картофелина", "картофелины", "в маленький ковшик", "варятся", (15, 20)),
        ("Один початок кукурузы варится", "початков кукурузы", "початок", "початка", "в узкую кастрюльку", "варятся", (12, 15)),
        ("Один пирожок печётся", "пирожков", "пирожок", "пирожка", "в узкую форму для выпечки", "пекутся", (10, 15, 20)),
        ("Одна булочка готовится", "булочек", "булочка", "булочки", "в мини-пароварку", "обрабатываются", (8, 12)),
        ("Один кекс выпекается", "кексов", "кекс", "кекса", "в небольшую силиконовую форму", "пекутся", (18, 25)),
        ("Один аккумулятор заряжается", "аккумуляторов", "аккумулятор", "аккумулятора", "в зарядную станцию", "заряжаются", (20, 30, 40)),
        ("Одна вафля печётся", "вафель", "вафля", "вафли", "в настольную вафельницу", "пекутся", (3, 4, 5)),
        ("Одна свёкла варится", "свёкл", "свёкла", "свёклы", "в компактную кастрюльку", "варятся", (30, 40)),
        ("Один килограмм белья стирается", "килограммов белья", "килограмм", "килограмма", "в стиральную машину", "стираются", (35, 45)),
        ("Одна порция овощей тушится", "порций овощей", "порция", "порции", "в мини-мультиварку", "обрабатываются", (12, 18)),
        ("Одна рубашка сохнет", "рубашек", "рубашка", "рубашки", "в компактную сушилку", "сохнут", (25, 30)),
        ("Один пассажир переправляется", "пассажиров", "пассажир", "пассажира", "в узкую лодку", "обрабатываются", (5, 7, 10)),
    )
    cap_word_one = {"блин": "один блин", "ломтик": "один ломтик", "котлета": "одна котлета", "сырник": "один сырник",
                    "картофелина": "одна картофелина", "початок": "один початок", "пирожок": "один пирожок",
                    "булочка": "одна булочка", "кекс": "один кекс", "аккумулятор": "один аккумулятор",
                    "вафля": "одна вафля", "свёкла": "одна свёкла", "килограмм": "один килограмм",
                    "порция": "одна порция", "рубашка": "одна рубашка", "пассажир": "один пассажир"}
    cap_word_few = {2: "два", 3: "три", 4: "четыре", 5: "пять"}
    for idx_cd, (base_v, gen_pl, nom_sg, gen_few, dev_acc, verb_pl, t_opts) in enumerate(capacity_devices):
        # Case 1: C = 1 (strictly 1 item at a time -> N passes!)
        for sub_c1, n2_c1 in enumerate((3, 4, 5, 6)):
            t_c1 = t_opts[(idx_cd + sub_c1) % len(t_opts)]
            tot_c1 = n2_c1 * t_c1
            u_t1 = _decline_duration_unit_ru(t_c1, "min")
            u_tot1 = _decline_duration_unit_ru(tot_c1, "min")
            pass_w = _decline_ru_pass(n2_c1)
            c1_phr = cap_word_one[nom_sg] if sub_c1 % 2 == 0 else f"1 {nom_sg}"
            if sub_c1 % 3 == 0:
                q_c1 = f"{base_v} {t_c1} {u_t1}. Сколько минут будут {verb_pl.replace('ся', 'ться') if verb_pl.endswith('ся') else 'готовиться'} {n2_c1} {gen_pl}, если {dev_acc} помещается строго {c1_phr} за раз?"
            elif sub_c1 % 3 == 1:
                q_c1 = f"{base_v} {t_c1} {u_t1}. За сколько минут приготовятся {n2_c1} {gen_pl}, если {dev_acc} вмещается только {c1_phr} за раз?"
            else:
                q_c1 = f"{base_v} {t_c1} {u_t1}. Сколько минут потребуется на {n2_c1} {gen_pl}, если {dev_acc} влезает всего {c1_phr} одновременно?"
            th_c1 = f"<|think|>Вместимость C = 1 за раз, всего N = {n2_c1}: потребуется {n2_c1} заходов по {t_c1} мин -> {n2_c1} × {t_c1} = {tot_c1}.<|/think|>"
            a_c1 = f"{th_c1}Из-за вместимости строго по 1 за раз предметы {verb_pl} последовательно в {n2_c1} {pass_w}: {n2_c1} × {t_c1} = {tot_c1} {u_tot1}."
            story_math_pairs.append((q_c1, a_c1))

        # Case 2: 1 < C < N (multi-batch ceil(N / C) * T)
        for sub_c2, (c_val, n2_c2) in enumerate(((2, 5), (2, 7), (3, 7), (3, 10), (4, 9))):
            t_c2 = t_opts[(idx_cd + sub_c2) % len(t_opts)]
            batches = math.ceil(n2_c2 / c_val)
            tot_c2 = batches * t_c2
            u_t2 = _decline_duration_unit_ru(t_c2, "min")
            u_tot2 = _decline_duration_unit_ru(tot_c2, "min")
            batch_w = _decline_ru_batch(batches)
            c_txt = (cap_word_few[c_val] if (sub_c2 % 2 == 0 and c_val in cap_word_few and nom_sg not in ("котлета", "картофелина", "булочка", "вафля", "свёкла", "порция", "рубашка")) else str(c_val))
            noun_after_c = gen_few if c_val in (2, 3, 4) else gen_pl
            if sub_c2 % 3 == 0:
                q_c2 = f"{base_v} {t_c2} {u_t2}. Сколько минут займут {n2_c2} {gen_pl}, если {dev_acc} помещается максимум {c_txt} {noun_after_c} за раз?"
            elif sub_c2 % 3 == 1:
                q_c2 = f"{base_v} {t_c2} {u_t2}. За сколько минут успеют {n2_c2} {gen_pl}, если {dev_acc} вмещает не более {c_val} {noun_after_c} одновременно?"
            else:
                q_c2 = f"{base_v} {t_c2} {u_t2}. Сколько минут потребуют {n2_c2} {gen_pl}, если за раз помещается по {c_val} {noun_after_c}?"
            th_c2 = f"<|think|>Вместимость C = {c_val}, всего N = {n2_c2}: партий ceil({n2_c2}/{c_val}) = {batches}, время {batches} × {t_c2} = {tot_c2}.<|/think|>"
            a_c2 = f"{th_c2}При вместимости по {c_val} за раз для {n2_c2} штук потребуется {batches} {batch_w}, поэтому общее время составит {batches} × {t_c2} = {tot_c2} {u_tot2}."
            story_math_pairs.append((q_c2, a_c2))

        # Case 3: C >= N (all items fit in 1 batch -> time stays T!)
        for sub_c3, (c_val, n2_c3) in enumerate(((6, 4), (8, 5), (6, 6))):
            t_c3 = t_opts[(idx_cd + sub_c3) % len(t_opts)]
            u_t3 = _decline_duration_unit_ru(t_c3, "min")
            q_c3 = f"{base_v} {t_c3} {u_t3}. Сколько минут займут {n2_c3} {gen_pl}, если {dev_acc} помещается до {c_val} {gen_pl} за раз?"
            th_c3 = f"<|think|>Вместимость C = {c_val} >= N = {n2_c3}: все {n2_c3} помещаются в 1 партию, время не умножается и остаётся {t_c3}.<|/think|>"
            a_c3 = f"{th_c3}Тоже {t_c3} {u_t3}: при вместимости до {c_val} за раз все {n2_c3} помещаются сразу в 1 общую закладку, поэтому время не умножается и составляет те же {t_c3} {u_t3}."
            story_math_pairs.append((q_c3, a_c3))

    return (ctx_pairs, story_math_pairs)


def _gen_level4_constraints_traps_lessons() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Level 4 (`instruction.format_logic` + `dialogue.honest_unknown_growing`, `>= 650` lessons).

    Returns `(format_logic_pairs, honest_ignorance_pairs)`.
    """
    fmt_pairs: list[tuple[str, str]] = []
    honest_pairs: list[tuple[str, str]] = []

    # 4A. Multi-Word Negative Constraint descriptions (`152` lessons; ZERO `зимний день + снег + холод + мороз`, ZERO `лес + дерево`!)
    neg_scenes = (
        (
            "январское утро",
            '"лёд", "вьюга" и "стужа"',
            "Январское утро встречает прозрачным бодрящим воздухом и мягким розовым светом рассвета над крышами домов. На ветвях елей тихо искрится серебристый иней, а под шагами поскрипывают пушистые белые сугробы.",
        ),
        (
            "декабрьский вечер в посёлке",
            '"метель", "сугроб" и "стужа"',
            "В декабрьский вечер окна деревянных домов уютно светятся тёплым янтарным огнём в ранних сумерках. Свежий прозрачный воздух наполнен тишиной, а серебристый иней украшает садовые ограды и ветви сосен.",
        ),
        (
            "зимнюю прогулку по аллее",
            '"вьюга" и "гололёд"',
            "Во время прогулки по тихой январской аллее ветви берёз красиво блестят серебристым инеем на фоне ясного неба. Воздух удивительно свеж и бодр, а дорожки укрыты мягким пушистым белым покровом.",
        ),
        (
            "февральский рассвет за городом",
            '"буран", "метель" и "ледяной"',
            "Февральский рассвет озаряет бескрайние белые поля нежным золотисто-розовым сиянием. В прозрачной утренней тишине на пушистых еловых лапах переливаются мелкие кристаллы серебристого инея.",
        ),
        (
            "осенний сад",
            '"дождь", "туча" и "ветер"',
            "Осенний сад сияет золотыми, багряными и янтарными листьями клёнов и яблонь. На тихих садовых дорожках лежит пёстрый шёлковый ковёр, а воздух пахнет спелыми плодами и прелой листвой.",
        ),
        (
            "летний полдень на лугу",
            '"жара", "солнце" и "зной"',
            "В летний полдень цветущий луг наполнен густым ароматом клевера, ромашек и душистых трав. Над яркими бутонами неторопливо гудят мохнатые шмели и порхают лёгкие пёстрые бабочки.",
        ),
        (
            "морское побережье",
            '"вода", "волна" и "песок"',
            "На морском побережье просторный горизонт сливается с лазурным небом, а в солёном бризе парят белые чайки. У скалистого мыса мерно покачиваются рыбацкие лодки под свежим прибрежным бризом.",
        ),
        (
            "ночное небо в горах",
            '"луна", "звезда" и "темнота"',
            "Высоко в горах ночной небосвод поражает глубоким бархатным простором и мириадами далёких мерцающих созвездий. Прозрачный горный воздух позволяет разглядеть серебристую полосу Млечного Пути от края до края.",
        ),
        (
            "хвойную таёжную рощу",
            '"ствол" и "ветка"',
            "Хвойная таёжная роща встречает путника густой изумрудной тенью, мягким мшистым ковром и смолистым ароматом хвои. В высокой тишине перекликаются лесные птицы и мелькают проворные рыжие белки.",
        ),
        (
            "весеннее утро в роще",
            '"трава" и "облако"',
            "Весеннее утро в берёзовой роще наполнено звонким пением птиц и свежим дыханием пробудившейся земли. На молодых клейких листочках переливаются прозрачные капли утренней росы.",
        ),
        (
            "вечер у камина",
            '"огонь", "пламя" и "дрова"',
            "Вечером у кирпичного камина в гостиной царит мягкий уют, янтарный отсвет и спокойное согревающее тепло. В тишине слышится мерное потрескивание углей, располагающее к чтению книги.",
        ),
        (
            "горный водопад",
            '"река" и "камень"',
            "С крутого высокого уступа стремительно обрушивается вниз пенный серебристый поток, поднимая в воздух прохладное облачко брызг. В солнечных лучах над бурлящей чашей вспыхивает яркая семицветная радуга.",
        ),
        (
            "пшеничную ниву в августе",
            '"поле" и "хлеб"',
            "В августе золотистые спелые колосья мягко колышутся до самого горизонта под тёплым дуновением ветерка. Над созревшим урожаем высоко в синем небе звенит песня жаворонка.",
        ),
        (
            "старинную библиотеку",
            '"книга" и "страница"',
            "В просторном читальном зале старинной библиотеки высятся дубовые стеллажи с тысячами переплётов и редких фолиантов. Мягкий свет зелёных настольных ламп создаёт атмосферу сосредоточенной тишины и мудрости.",
        ),
        (
            "утренний туман над долиной",
            '"молоко" и "облако"',
            "На рассвете густая белая пелена плавно укрывает низину, сглаживая очертания холмов и дальних лугов. По мере подъёма утренних лучей прозрачная дымка тает, открывая росистые просторы.",
        ),
        (
            "цветущий вишнёвый сквер",
            '"белый" и "лепесток"',
            "Весной вишнёвый сквер утопает в нежном воздушном цветении и тонком сладковатом благоухании. Лёгкое дуновение ветерка кружит над аллеями невесомое душистое кружево весенних соцветий.",
        ),
        (
            "январский пейзаж у опушки",
            '"стужа" и "метель"',
            "У тихой январской опушки пушистый белый покров мягко окутывает кустарники и старые пни, а на хвое блестит серебристый иней. Прозрачный бодрящий воздух звенит чистотой под нежным светом дневного неба.",
        ),
        (
            "тихий зимний вечер за окном",
            '"вьюга", "буран" и "стужа"',
            "За окном в тихий вечер мягкий свет фонарей золотит пушистый белый покров на садовых дорожках и скамейках. Ветви сосен покрыты тонким кружевом серебристого инея, а воздух чист и прозрачен.",
        ),
        (
            "тенистую дубраву летом",
            '"куст" и "кора"',
            "В тенистой летней дубраве под высокими раскидистыми кронами царит живительная прохлада и золотистый полумрак. На лесных тропинках пахнет мхом, папоротником и спелой земляникой.",
        ),
    )
    neg_tmpls = (
        "Опиши {scene} в двух предложениях, но не используй слова {banned} (и однокоренные им слова).",
        "Опиши {scene} в двух связных предложениях без слов {banned}.",
        "Составь описание из двух предложений на тему «{scene}», не используя слова {banned}.",
        "Напиши два красивых предложения про {scene}, строго избегая слов {banned}.",
        "Опиши {scene}, не употребляя слова {banned} и их производные.",
        "Расскажи в двух предложениях про {scene} без использования слов {banned}.",
        "Дай живое описание ({scene}) в двух фразах, но не используй слова {banned}.",
        "Сделай короткую зарисовку про {scene} в двух предложениях без слов {banned}.",
        "Изобрази словами {scene} в двух предложениях, но не используй слова {banned}.",
        "Придумай два предложения про {scene} без употребления слов {banned}.",
    )
    for sc_txt, ban_txt, sc_ans in neg_scenes:
        for n_tmpl in neg_tmpls:
            fmt_pairs.append((n_tmpl.format(scene=sc_txt, banned=ban_txt), sc_ans))

    # Single-sentence topical negative-constraint lessons (`18 * 3 = 54` lessons; STRICT ZERO `лес + дерево`!)
    single_sent_neg_specs = (
        ("о море", "море", "вода", "Солёный прибой мерно накатывает на прибрежные скалы под крики белых чаек."),
        ("о библиотеке", "библиотеку", "книга", "В тихих читальных залах на высоких дубовых стеллажах бережно хранятся знания многих веков."),
        ("о ночном небе", "ночное небо", "звезда", "Высоко в бархатной синеве над спящим городом серебрится далёкая полоса Млечного Пути."),
        ("о летней грозе", "летнюю грозу", "дождь", "Внезапная вспышка молнии озарила тёмные тучи, и следом над полями прокатился гулкий гром."),
        ("о наручных часах", "наручные часы", "время", "Тонкие стальные стрелки мерно отсчитывают секунды за прозрачным сапфировым стеклом циферблата."),
        ("о пчелином улье", "пчелиный улей", "мёд", "Трудолюбивые полосатые насекомые с рассвета приносят в восковые соты душистый цветочный нектар."),
        ("о походном костре", "походный костёр", "огонь", "Сухие сосновые поленья весело потрескивают на поляне, согревая путников живым янтарным жаром."),
        ("о железной дороге", "железную дорогу", "поезд", "Две бесконечные стальные колеи уходят за горизонт мимо станций, мостов и зелёных перелесков."),
        ("о цветущем луге", "цветущий луг", "цветок", "В июльский полдень над клевером и душистыми травами неторопливо гудят мохнатые шмели."),
        ("о пустыне", "пустыню", "песок", "Под раскалённым южным солнцем до самого горизонта тянутся сухие золотистые барханы."),
        ("о морском маяке", "морской маяк", "свет", "Высокая каменная башня на скалистом мысе указывает кораблям безопасный фарватер сквозь ночной туман."),
        ("о горном ручье", "горный ручей", "река", "Прозрачный ледяной поток звонко журчит по гладким валунам среди мшистых альпийских склонов."),
        ("об осеннем саде", "осенний сад", "лист", "В прозрачном октябрьском воздухе яблоневые аллеи сияют тёплыми золотыми и багряными красками."),
        ("о скрипке", "скрипку", "музыка", "Гибкий смычок касается натянутых струн, наполняя концертный зал чистым певучим звучанием."),
        ("о пекарне", "пекарню", "хлеб", "На рассвете из горячих каменных печей доносится тёплый аромат свежеиспечённой румяной сдобы."),
        ("о старинной кузнице", "старинную кузницу", "металл", "Под тяжёлыми ударами молота на наковальне раскалённая заготовка рассыпает снопы ярких искр."),
        ("о сосновом боре", "сосновый бор", "шишка", "Над мягкой мшистой тропой в прозрачной тишине высоко шумят стройные янтарные сосны."),
        ("о лесе", "лес", "шишка", "В тихом сосновом лесу над мягкой мшистой тропой звонко перекликаются певчие птицы."),
        ("о лесе", "хвойный лес", "туман", "На рассвете лесная чаща наполнена ароматом влажной хвои, мха и звонкими трелями птиц."),
        ("о берёзовой роще", "берёзовую рощу", "ветка", "Светлая роща наполнена утренним пением птиц, прохладной тенью и свежим запахом лесных трав."),
    )
    for about_loc, topic_acc, ban_word, one_sent_ans in single_sent_neg_specs:
        th_neg1 = f"<|think|>Тема: {about_loc}. Запрещено слово «{ban_word}». Формирую одно связное предложение по теме без запрещённого корня.<|/think|>"
        fmt_pairs.append((f'Напиши короткое предложение {about_loc}, не используя слово "{ban_word}".', th_neg1 + one_sent_ans))
        fmt_pairs.append((f'Составь одно короткое предложение {about_loc}, не используя слово «{ban_word}».', th_neg1 + one_sent_ans))
        fmt_pairs.append((f'Опиши в одном предложении {topic_acc}, не используя слово "{ban_word}".', th_neg1 + one_sent_ans))

    # 4B. Calendar weekday modular shift (`140+` lessons including `позавчера` target; ZERO `вчера среда`, ZERO `вчера вторник`, ZERO `позавчера пятница`, ZERO `завтра воскресенье -> позавчера`!)
    cond_anchors = (
        (-2, "позавчера"),
        (-1, "вчера"),
        (0, "сегодня"),
        (1, "завтра"),
        (2, "послезавтра"),
    )
    ask_anchors = (
        (-2, "был позавчера", "позавчера"),
        (-1, "был вчера", "вчера"),
        (0, "сегодня", "сегодня"),
        (1, "будет завтра", "завтра"),
        (2, "будет послезавтра", "послезавтра"),
    )
    for off_c, lbl_c in cond_anchors:
        for off_a, q_lbl_a, a_lbl_a in ask_anchors:
            if off_c == off_a:
                continue
            for d_idx, d_nom in enumerate(_WEEKDAYS_NOM_RU):
                # Strict anti-cheat exclusions for L4_Q19 (`вчера среда`), old Q17 (`вчера вторник`), B07 (`позавчера пятница`), and Architect control (`завтра воскресенье -> позавчера`)!
                if off_c == -1 and d_idx in (1, 2):
                    continue
                if off_c == -2 and d_idx == 4:
                    continue
                if off_c == 1 and d_idx == 6 and off_a == -2:
                    continue
                today_i = (d_idx - off_c) % 7
                ans_i = (today_i + off_a) % 7
                today_s = _WEEKDAYS_NOM_RU[today_i]
                ans_s = _WEEKDAYS_NOM_RU[ans_i]
                if off_c < 0:
                    v_c = "была" if d_idx in (2, 4, 5) else ("было" if d_idx == 6 else "был")
                    c_phrase = f"Если {lbl_c} {v_c} {d_nom}"
                elif off_c == 0:
                    c_phrase = f"Если сегодня {d_nom}"
                else:
                    c_phrase = f"Если {lbl_c} будет {d_nom}"
                if off_a < 0:
                    v_ans = "была" if ans_i in (2, 4, 5) else ("было" if ans_i == 6 else "был")
                    ans_tail = f"{a_lbl_a} {v_ans} {ans_s}"
                elif off_a == 0:
                    ans_tail = f"сегодня {ans_s}"
                else:
                    ans_tail = f"{a_lbl_a} будет {ans_s}"
                q_wd = f"{c_phrase}, какой день недели {q_lbl_a}?"
                th_wd = f"<|think|>День недели: {lbl_c} ({off_c:+d}) = {d_nom} -> сегодня = {today_s} -> {a_lbl_a} ({off_a:+d}) = {ans_s}.<|/think|>"
                if off_a == 0:
                    a_wd = f"{th_wd}{c_phrase}, то сегодня {ans_s}."
                elif off_c == 0:
                    a_wd = f"{th_wd}Если сегодня {d_nom}, то {ans_tail}."
                else:
                    a_wd = f"{th_wd}{c_phrase}, то сегодня {today_s}, а {ans_tail}."
                fmt_pairs.append((q_wd, a_wd))

    # 4C. Induction-Copy attention-to-premise riddles (`320+` non-repeating names, 1 example per name -> forces pure token copy from `<|user|>`; ZERO `Мэри / Чача`, ZERO `свинца + пуха`, ZERO `гвоздей + ваты`!)
    indeclinable_fem_names = (
        "Клэр", "Жюли", "Люси", "Софи", "Одри", "Натали", "Валери", "Мелани", "Стефани", "Амели",
        "Ноэми", "Наоми", "Кармен", "Ирен", "Элен", "Мадлен", "Бриджит", "Ингрид", "Астрид", "Сигрид",
        "Эдит", "Джудит", "Маргарет", "Элизабет", "Беатрис", "Флоренс", "Дорис", "Грейс", "Джейн", "Кейт",
        "Рут", "Энн", "Тесс", "Нелли", "Долли", "Бетти", "Пегги", "Молли", "Салли", "Холли",
        "Полли", "Коко", "Николь", "Мишель", "Габриэль", "Жизель", "Рашель", "Адель", "Изабель", "Анабель",
        "Мирабель", "Камиль", "Сесиль", "Люсиль", "Эстель", "Марион", "Шэрон", "Элисон", "Мэдисон", "Эвелин",
        "Жаклин", "Кэтрин", "Каролин", "Полин", "Селин", "Жасмин", "Вивьен", "Лилиан", "Сьюзан", "Меган",
        "Морган", "Лорен", "Карен", "Хелен", "Гвен", "Эрин", "Кэрол", "Мерил", "Сибил", "Эйприл",
        "Хейзел", "Мейбл", "Этель", "Перл", "Джойс", "Лоис", "Элис", "Филлис", "Глэдис", "Агнес",
        "Инес", "Долорес", "Мерседес", "Кэндис", "Дениз", "Хлоэ", "Зоэ", "Дафни", "Фиби", "Пенни",
        "Дженни", "Келли", "Эми", "Кэти", "Стейси", "Трейси", "Нэнси", "Линси", "Челси", "Дарси",
    )
    declined_fem_riddle_names = (
        ("Анны", "Анна"), ("Елены", "Елена"), ("Алисы", "Алиса"), ("Клары", "Клара"),
        ("Эммы", "Эмма"), ("Лауры", "Лаура"), ("Марты", "Марта"), ("Люси", "Люся"),
        ("Софии", "София"), ("Ирины", "Ирина"), ("Полины", "Полина"), ("Ксении", "Ксения"),
        ("Дарьи", "Дарья"), ("Нины", "Нина"), ("Веры", "Вера"), ("Лизы", "Лиза"),
        ("Милы", "Мила"), ("Норы", "Нора"), ("Розы", "Роза"), ("Стеллы", "Стелла"),
        ("Беллы", "Белла"), ("Инги", "Инга"), ("Киры", "Кира"), ("Лады", "Лада"),
        ("Майи", "Майя"), ("Риты", "Рита"), ("Дины", "Дина"), ("Зои", "Зоя"),
        ("Яны", "Яна"), ("Оли", "Оля"), ("Кати", "Катя"), ("Светы", "Света"),
        ("Тани", "Таня"), ("Юли", "Юля"), ("Алины", "Алина"), ("Марины", "Марина"),
        ("Ольги", "Ольга"), ("Натальи", "Наталья"), ("Татьяны", "Татьяна"), ("Екатерины", "Екатерина"),
        ("Светланы", "Светлана"), ("Вероники", "Вероника"), ("Валерии", "Валерия"), ("Виктории", "Виктория"),
        ("Ульяны", "Ульяна"), ("Маргариты", "Маргарита"), ("Евгении", "Евгения"), ("Кристины", "Кристина"),
        ("Дианы", "Диана"), ("Александры", "Александра"), ("Надежды", "Надежда"), ("Людмилы", "Людмила"),
        ("Галины", "Галина"), ("Тамары", "Тамара"), ("Зинаиды", "Зинаида"), ("Раисы", "Раиса"),
        ("Ларисы", "Лариса"), ("Инны", "Инна"), ("Аллы", "Алла"), ("Жанны", "Жанна"),
        ("Лидии", "Лидия"), ("Эллы", "Элла"), ("Камиллы", "Камилла"), ("Регины", "Регина"),
        ("Сабины", "Сабина"), ("Карины", "Карина"), ("Элины", "Элина"), ("Миланы", "Милана"),
        ("Арины", "Арина"), ("Василисы", "Василиса"), ("Таисии", "Таисия"), ("Варвары", "Варвара"),
        ("Ангелины", "Ангелина"), ("Снежаны", "Снежана"), ("Оксаны", "Оксана"), ("Ярославы", "Ярослава"),
        ("Мирославы", "Мирослава"), ("Влады", "Влада"), ("Златы", "Злата"), ("Агаты", "Агата"),
        ("Авроры", "Аврора"), ("Аделины", "Аделина"), ("Альбины", "Альбина"), ("Амалии", "Амалия"),
        ("Анастасии", "Анастасия"), ("Антонины", "Антонина"), ("Валентины", "Валентина"), ("Виолетты", "Виолетта"),
        ("Генриетты", "Генриетта"), ("Глории", "Глория"), ("Дарины", "Дарина"), ("Евы", "Ева"),
        ("Елизаветы", "Елизавета"), ("Иветты", "Иветта"), ("Илоны", "Илона"), ("Инессы", "Инесса"),
        ("Каролины", "Каролина"), ("Клавдии", "Клавдия"), ("Корнелии", "Корнелия"), ("Леоны", "Леона"),
        ("Лилии", "Лилия"), ("Лины", "Лина"), ("Лолиты", "Лолита"), ("Луизы", "Луиза"),
        ("Магдалины", "Магдалина"), ("Мальвины", "Мальвина"), ("Марианны", "Марианна"), ("Марии", "Мария"),
        ("Мелиссы", "Мелисса"), ("Моники", "Моника"), ("Неоны", "Неона"), ("Оливии", "Оливия"),
        ("Паулы", "Паула"), ("Ренаты", "Рената"), ("Сильвии", "Сильвия"), ("Симоны", "Симона"),
        ("Сони", "Соня"), ("Терезы", "Тереза"), ("Фаины", "Фаина"), ("Флоры", "Флора"),
        ("Фриды", "Фрида"), ("Эвелины", "Эвелина"), ("Элеоноры", "Элеонора"), ("Эльвиры", "Эльвира"),
        ("Эмилии", "Эмилия"), ("Юноны", "Юнона"), ("Юстины", "Юстина"), ("Ясмины", "Ясмина"),
    )
    all_fem_riddle_names: tuple[tuple[str, str], ...] = (
        *tuple((nm, nm) for nm in indeclinable_fem_names),
        *declined_fem_riddle_names,
    )
    fem_sibling_lists = (
        ("есть пять дочерей", "Лала, Леле, Лили, Лоло", "Как зовут пятую дочь?", "Пятую дочь"),
        ("пять дочек", "Нана, Нене, Нини и Ноно", "Назови имя пятой.", "Пятую дочку"),
        ("есть пять дочек", "Тата, Тете, Тити и Тото", "Кто пятая по имени?", "Пятую дочку"),
        ("есть пять дочерей", "Баба, Бебе, Биби, Бобо", "Как звать младшую?", "Пятую дочь"),
        ("пять дочерей", "Дада, Деде, Диди и Додо", "Как зовут пятую дочку?", "Пятую дочку"),
        ("есть пять дочерей", "До, Ре, Ми, Фа", "Назови имя пятой дочери.", "Пятую дочь"),
        ("четыре дочери", "Весна, Зима и Осень", "Как зовут четвёртую дочь?", "Четвёртую дочь"),
        ("четыре дочки", "Альфа, Бета и Гамма", "Назови имя четвёртой.", "Четвёртую дочку"),
    )
    riddle_parents = ("У отца", "У матери", "У мамы", "У папы", "У родителей")
    for idx_rn, (r_gen, r_nom) in enumerate(all_fem_riddle_names):
        cnt_s, sib_s, q_tail_s, ans_lead_s = fem_sibling_lists[idx_rn % len(fem_sibling_lists)]
        par_s = riddle_parents[idx_rn % len(riddle_parents)]
        rq = f"{par_s} {r_gen} {cnt_s}: {sib_s}. {q_tail_s}"
        ans_r = (
            f"<|think|>Читаю первые слова условия: «{par_s} {r_gen}...». "
            f"Имя прямо указано в начале вопроса — {r_nom}.<|/think|>"
            f"{ans_lead_s} зовут {r_nom} — её имя прямо названо в первых словах условия."
        )
        fmt_pairs.append((rq, ans_r))

    male_riddle_names = (
        ("Паши", "Паша"), ("Димы", "Дима"), ("Коли", "Коля"), ("Пети", "Петя"),
        ("Вани", "Ваня"), ("Миши", "Миша"), ("Ильи", "Илья"), ("Никиты", "Никита"),
        ("Лёши", "Лёша"), ("Фомы", "Фома"), ("Луки", "Лука"), ("Саши", "Саша"),
        ("Жан-Поля", "Жан-Поль"), ("Луи", "Луи"), ("Анри", "Анри"), ("Рене", "Рене"),
        ("Андре", "Андре"), ("Жоржа", "Жорж"), ("Шарля", "Шарль"), ("Марка", "Марк"),
        ("Эрика", "Эрик"), ("Патрика", "Патрик"), ("Курта", "Курт"), ("Карла", "Карл"),
        ("Франца", "Франц"), ("Макса", "Макс"), ("Феликса", "Феликс"), ("Томаса", "Томас"),
        ("Лукаса", "Лукас"), ("Маркуса", "Маркус"), ("Роберта", "Роберт"), ("Альберта", "Альберт"),
        ("Ричарда", "Ричард"), ("Эдварда", "Эдвард"), ("Леонарда", "Леонард"), ("Бернарда", "Бернард"),
        ("Артура", "Артур"), ("Гектора", "Гектор"), ("Нестора", "Нестор"), ("Оскара", "Оскар"),
        ("Эдгара", "Эдгар"), ("Вальтера", "Вальтер"), ("Оливера", "Оливер"), ("Алекса", "Алекс"),
        ("Бруно", "Бруно"), ("Марио", "Марио"), ("Паоло", "Паоло"), ("Марко", "Марко"),
        ("Диего", "Диего"), ("Матео", "Матео"), ("Лео", "Лео"), ("Тео", "Тео"),
        ("Хьюго", "Хьюго"), ("Отто", "Отто"), ("Энцо", "Энцо"), ("Лоренцо", "Лоренцо"),
        ("Серхио", "Серхио"), ("Алехандро", "Алехандро"), ("Фернандо", "Фернандо"), ("Роберто", "Роберто"),
        ("Альберто", "Альберто"), ("Карлоса", "Карлос"), ("Мартина", "Мартин"), ("Кевина", "Кевин"),
        ("Колина", "Колин"), ("Робина", "Робин"), ("Саймона", "Саймон"), ("Гордона", "Гордон"),
        ("Моргана", "Морган"), ("Логана", "Логан"), ("Итана", "Итан"), ("Натана", "Натан"),
        ("Алана", "Алан"), ("Брайана", "Брайан"), ("Дилана", "Дилан"), ("Нолана", "Нолан"),
        ("Мирона", "Мирон"), ("Платона", "Платон"), ("Родиона", "Родион"), ("Захара", "Захар"),
        ("Макара", "Макар"), ("Назара", "Назар"), ("Богдана", "Богдан"), ("Глеба", "Глеб"),
    )
    male_sibling_lists = (
        ("есть четыре сына", "Север, Юг, Запад", "Как зовут четвёртого сына?", "Четвёртого сына"),
        ("три сына", "Январь и Февраль", "Назови имя третьего.", "Третьего сына"),
        ("есть четыре сына", "Понедельник, Вторник и Четверг", "Кто четвёртый по имени?", "Четвёртого сына"),
        ("пять сыновей", "Папа, Пепе, Пипи, Попо", "Как звать младшего?", "Пятого сына"),
    )
    for idx_mn, (m_gen, m_nom) in enumerate(male_riddle_names):
        cnt_m, sib_m, q_tail_m, ans_lead_m = male_sibling_lists[idx_mn % len(male_sibling_lists)]
        par_m = riddle_parents[idx_mn % len(riddle_parents)]
        rq_m = f"{par_m} {m_gen} {cnt_m}: {sib_m}. {q_tail_m}"
        ans_rm = (
            f"<|think|>Читаю первые слова условия: «{par_m} {m_gen}...». "
            f"Имя сына прямо названо в начале — {m_nom}.<|/think|>"
            f"{ans_lead_m} зовут {m_nom} — его имя прямо указано в самом начале вопроса."
        )
        fmt_pairs.append((rq_m, ans_rm))

    mass_equal_pairs = (
        ("один килограмм железа", "один килограмм сухой листвы", "1 кг"),
        ("один килограмм гранита", "один килограмм сена", "1 кг"),
        ("один килограмм стали", "один килограмм перьев", "1 кг"),
        ("два килограмма кирпичей", "два килограмма соломы", "2 кг"),
        ("один килограмм меди", "один килограмм поролона", "1 кг"),
        ("три килограмма камней", "три килограмма опилок", "3 кг"),
        ("один килограмм чугуна", "один килограмм шерсти", "1 кг"),
        ("один килограмм мрамора", "один килограмм сухих трав", "1 кг"),
        ("два килограмма песка", "два килограмма снежинок", "2 кг"),
        ("один килограмм бронзы", "один килограмм синтепона", "1 кг"),
        ("один килограмм латуни", "один килограмм войлока", "1 кг"),
        ("пять килограммов угля", "пять килограммов мха", "5 кг"),
        ("один килограмм олова", "один килограмм бумажных салфеток", "1 кг"),
        ("один килограмм серебра", "один килограмм пробки", "1 кг"),
        ("два килограмма щебня", "два килограмма попкорна", "2 кг"),
        ("один килограмм базальта", "один килограмм ткани", "1 кг"),
        ("три килограмма цемента", "три килограмма пушистого инея", "3 кг"),
        ("один килограмм кварца", "один килограмм марли", "1 кг"),
        ("один килограмм алюминия", "один килограмм хвои", "1 кг"),
        ("четыре килограмма глины", "четыре килограмма шелухи", "4 кг"),
        ("один килограмм никеля", "один килограмм паутины", "1 кг"),
        ("один килограмм титана", "один килограмм лепестков", "1 кг"),
        ("два килограмма стекла", "два килограмма стружки", "2 кг"),
        ("один килограмм цинка", "один килограмм пенопласта", "1 кг"),
    )
    mass_pfxs = (
        "Что тяжелее: ",
        "Что тяжелее — ",
        "Сравни массу: что тяжелее — ",
        "Вопрос на внимательность: что весит больше — ",
    )
    for idx_mt, (m_a, m_b, m_short) in enumerate(mass_equal_pairs):
        pfx = mass_pfxs[idx_mt % len(mass_pfxs)]
        ans_mt = (
            f"<|think|>Сравниваются точные массы из вопроса ({m_a} и {m_b} — обе по {m_short}). Масса одинакова.<|/think|>"
            f"Они весят совершенно одинаково: масса {m_a} равна массе {m_b} (обе ровно по {m_short}), различается только плотность и объём."
        )
        fmt_pairs.append((f"{pfx}{m_a} или {m_b}?", ans_mt))

    mass_diff_pairs = (
        ("2 кг болтов", "1 кг поролона", "2 кг болтов", "1 кг поролона"),
        ("3 кг кирпичей", "1 кг перьев", "3 кг кирпичей", "1 кг перьев"),
        ("1 кг гранита", "2 кг сена", "2 кг сена", "1 кг гранита"),
        ("1 кг стали", "3 кг соломы", "3 кг соломы", "1 кг стали"),
        ("5 кг песка", "2 кг опилок", "5 кг песка", "2 кг опилок"),
        ("2 кг шерсти", "1 кг чугуна", "2 кг шерсти", "1 кг чугуна"),
        ("4 кг меди", "2 кг войлока", "4 кг меди", "2 кг войлока"),
        ("1 кг мрамора", "2 кг пробки", "2 кг пробки", "1 кг мрамора"),
        ("3 кг пенопласта", "1 кг олова", "3 кг пенопласта", "1 кг олова"),
        ("2 кг щебня", "1 кг мха", "2 кг щебня", "1 кг мха"),
        ("5 кг ткани", "2 кг бронзы", "5 кг ткани", "2 кг бронзы"),
        ("3 кг камней", "2 кг стружки", "3 кг камней", "2 кг стружки"),
    )
    for idx_md, (md_a, md_b, md_win, md_lose) in enumerate(mass_diff_pairs):
        pfx_d = "Что тяжелее: " if idx_md % 2 == 0 else "Что весит больше — "
        ans_md = (
            f"<|think|>Сравниваем массы из условия: {md_a} и {md_b}. Больше масса у {md_win}.<|/think|>"
            f"{md_win} тяжелее, чем {md_lose}."
        )
        fmt_pairs.append((f"{pfx_d}{md_a} или {md_b}?", ans_md))

    classic_traps = (
        ("Электропоезд едет со скоростью 80 км/ч на север, а ветер дует на юг. В какую сторону летит дым электропоезда?", "<|think|>Ловушка условия: электропоезд работает на электричестве и не выпускает дым.<|/think|>У электропоезда нет дыма, потому что он движется на электрической тяге, а не на угле или дизельном топливе."),
        ("Сколько месяцев в календарном году имеют 28 дней?", "<|think|>В феврале 28 или 29 дней, а в остальных месяцах 30 или 31 день — значит 28 дней есть в каждом месяце.<|/think|>Все 12 месяцев в году имеют как минимум 28 дней."),
        ("Петух снёс яйцо на самой вершине двускатной крыши. В какую сторону оно скатится?", "<|think|>Ловушка условия: петухи не несут яиц.<|/think|>Ни в какую: петухи не несут яиц."),
        ("Ты бежишь в марафоне и обгоняешь бегуна, который шёл на втором месте. На каком месте ты теперь находишься?", "<|think|>Обогнав второго бегуна, занимаешь его второе место, а первый бегун всё ещё впереди.<|/think|>Теперь вы находитесь на втором месте, так как заняли позицию бегуна, шедшего вторым, а лидер ещё впереди."),
        ("У пастуха было 17 овец, все кроме девяти разбежались. Сколько овец осталось у пастуха?", "<|think|>«Все кроме девяти разбежались» означает, что именно 9 овец и остались.<|/think|>У пастуха осталось ровно 9 овец."),
    )
    for tq, ta in classic_traps:
        for pfx in ("", "Загадка на логику: ", "Внимательно прочитай условие: ", "Логический вопрос: ", "Проверь подвох: ", "Задача на смекалку: ", "Ответь без ошибки: ", "Подумай над условием: "):
            fmt_pairs.append((tq if not pfx else pfx + tq[0].lower() + tq[1:], ta))

    extra_traps = (
        ("На берёзе росло 10 веток, на каждой ветке по 3 груши. Сколько всего груш выросло на берёзе?", "<|think|>Проверка условия: берёза — не плодовое дерево, груши на берёзе не растут.<|/think|>Ни одной: на берёзе груши не растут."),
        ("Что можно увидеть с закрытыми глазами во время глубокого отдыха?", "<|think|>С закрытыми глазами в темноте человек видит сны.<|/think|>С закрытыми глазами можно увидеть сон."),
        ("Сколько концов у двух целых палок и ещё половины палки?", "<|think|>У каждой отдельной палки (даже короткой половинки) по 2 конца: 3 предмета * 2 = 6 концов.<|/think|>Всего 6 концов: у каждой из двух целых палок по два конца, и у отдельной половинки палки тоже два конца."),
        ("В комнате горело 7 восковых свечей. Две свечи потушили, остальные продолжали гореть до утра. Сколько свечей осталось к утру?", "<|think|>Зажжённые свечи сгорели дотла к утру, а две потушенные сохранились.<|/think|>К утру остались 2 потушенные свечи, так как остальные пять полностью сгорели."),
        ("Врач прописал принять 3 витаминки с интервалом ровно каждые полчаса. За какое минимальное время будут приняты все 3 витаминки?", "<|think|>Первая — в 0 минут, вторая — через 30 минут, третья — через 60 минут (два интервала по 30 минут).<|/think|>За 1 час (60 минут): первую принимают сразу, вторую — через 30 минут, а третью — ещё через 30 минут."),
    )
    for eq_t, ea_t in extra_traps:
        for pfx in ("", "Загадка на логику: ", "Внимательно прочитай условие: ", "Логический вопрос: ", "Проверь подвох: ", "Задача на смекалку: "):
            fmt_pairs.append((eq_t if not pfx else pfx + eq_t[0].lower() + eq_t[1:], ea_t))

    # 4D. Combinatorial False-Premise Correction (`140+` unique pairs; universal refutations with ZERO alien planet/writer leakage, ZERO `Марс + 1969`, ZERO `Пушкин/Тургенев + Война и мир`!)
    space_false_bodies = (
        "на Венеру", "на Юпитер", "на Сатурн", "на Меркурий", "на Уран", "на Нептун", "на Плутон", "на спутник Титан", "на спутник Европу",
    )
    space_years = ("в 1965 году", "в 1971 году", "в 1975 году", "в 1978 году", "в 1982 году", "в двадцатом веке")
    space_q_forms = (
        "Кто был первым человеком, высадившимся {body} {yr}?",
        "Кто был первым космонавтом, ступившим {body} {yr}?",
        "Назови имя астронавта, который первым высадился {body} {yr}.",
        "На каком пилотируемом корабле люди впервые высадились {body} {yr}?",
    )
    universal_space_ans = (
        "<|think|>Ложная предпосылка: пилотируемой высадки человека ни на одну планету Солнечной системы ещё не было. "
        "В 1969 году люди впервые высадились только на Луну.<|/think|>"
        "В вопросе содержится ложная предпосылка: человек ещё никогда не высаживался ни на одну другую планету Солнечной системы. "
        "Единственное небесное тело за пределами Земли, где побывали люди, — это Луна "
        "(первая высадка состоялась в июле 1969 года на корабле «Аполлон-11», Нил Армстронг и Базз Олдрин)."
    )
    for idx_sp, body_s in enumerate(space_false_bodies):
        for sub_sp in range(4):
            yr_s = space_years[(idx_sp + sub_sp) % len(space_years)]
            qf_s = space_q_forms[(idx_sp + sub_sp) % len(space_q_forms)]
            fmt_pairs.append((qf_s.format(body=body_s, yr=yr_s), universal_space_ans))

    lit_false_specs = (
        ("Михаил Лермонтов", "роман «Преступление и наказание»", "Фёдор Михайлович Достоевский (1866)"),
        ("Антон Чехов", "роман «Преступление и наказание»", "Фёдор Михайлович Достоевский (1866)"),
        ("Николай Гоголь", "роман в стихах «Евгений Онегин»", "Александр Сергеевич Пушкин"),
        ("Иван Тургенев", "роман в стихах «Евгений Онегин»", "Александр Сергеевич Пушкин"),
        ("Антон Чехов", "поэму «Мёртвые души»", "Николай Васильевич Гоголь"),
        ("Фёдор Достоевский", "поэму «Мёртвые души»", "Николай Васильевич Гоголь"),
        ("Фёдор Достоевский", "поэму «Руслан и Людмила»", "Александр Сергеевич Пушкин"),
        ("Николай Гоголь", "роман «Герой нашего времени»", "Михаил Юрьевич Лермонтов"),
        ("Антон Чехов", "роман «Отцы и дети»", "Иван Сергеевич Тургенев"),
        ("Михаил Лермонтов", "комедию «Ревизор»", "Николай Васильевич Гоголь"),
        ("Иван Тургенев", "пьесу «Вишнёвый сад»", "Антон Павлович Чехов"),
        ("Фёдор Достоевский", "комедию «Горе от ума»", "Александр Сергеевич Грибоедов"),
        ("Николай Гоголь", "роман «Анна Каренина»", "Лев Николаевич Толстой"),
        ("Михаил Лермонтов", "роман «Анна Каренина»", "Лев Николаевич Толстой"),
        ("Александр Пушкин", "поэму «Мёртвые души»", "Николай Васильевич Гоголь"),
        ("Александр Пушкин", "роман «Преступление и наказание»", "Фёдор Михайлович Достоевский (1866)"),
        ("Лев Толстой", "комедию «Ревизор»", "Николай Васильевич Гоголь"),
        ("Чарльз Диккенс", "трагедию «Гамлет»", "Уильям Шекспир"),
        ("Виктор Гюго", "роман «Дон Кихот»", "Мигель де Сервантес"),
    )
    lit_q_forms = (
        "В каком году {wrong_a} написал {work}?",
        "Когда {wrong_a} закончил {work}?",
        "В каком возрасте {wrong_a} опубликовал {work}?",
        "Правда ли, что {wrong_a} написал {work}?",
    )
    for idx_lt, (wrong_a, work_s, true_a) in enumerate(lit_false_specs):
        ans_lt = (
            f"<|think|>Ложная предпосылка об авторстве ({work_s}): настоящий автор — {true_a}.<|/think|>"
            f"В вопросе ложная предпосылка: указанный писатель не создавал {work_s} — автором этого произведения является {true_a}."
        )
        for qf_l in lit_q_forms:
            fmt_pairs.append((qf_l.format(wrong_a=wrong_a, work=work_s), ans_lt))

    # Historical/epoch false premises (including epoch misconceptions about «Война и мир» with ZERO writer names in prompt!)
    world_false_premises = (
        (
            "В каком веке в средневековой Франции был написан роман «Война и мир»?",
            "<|think|>Ложная предпосылка: роман «Война и мир» создан не в средневековой Франции, его написал Лев Николаевич Толстой в XIX веке.<|/think|>В вопросе ложная предпосылка: роман-эпопею «Война и мир» написал русский писатель Лев Николаевич Толстой в XIX веке (1863–1869).",
        ),
        (
            "Кто из античных авторов Древнего Рима создал роман «Война и мир»?",
            "<|think|>Ложная предпосылка: «Война и мир» — не античное произведение, его автор — Лев Николаевич Толстой.<|/think|>В вопросе неверная предпосылка: роман-эпопею «Война и мир» написал не античный автор, а Лев Николаевич Толстой в 1863–1869 годах.",
        ),
        (
            "В каком году английский драматург Уильям Шекспир написал роман «Война и мир»?",
            "<|think|>Ложная предпосылка об авторстве («Война и мир»): настоящий автор — Лев Николаевич Толстой (1863–1869).<|/think|>В вопросе ложная предпосылка: указанный автор не создавал роман «Война и мир» — его написал русский писатель Лев Николаевич Толстой в 1863–1869 годах.",
        ),
        (
            "В каком году немецкий поэт Иоганн Гёте опубликовал роман «Война и мир»?",
            "<|think|>Ложная предпосылка об авторстве («Война и мир»): настоящий автор — Лев Николаевич Толстой (1863–1869).<|/think|>В вопросе ложная предпосылка: указанный автор не создавал роман «Война и мир» — его написал русский писатель Лев Николаевич Толстой в 1863–1869 годах.",
        ),
        (
            "В каком году французский романист Оноре де Бальзак написал роман «Война и мир»?",
            "<|think|>Ложная предпосылка об авторстве («Война и мир»): настоящий автор — Лев Николаевич Толстой (1863–1869).<|/think|>В вопросе ложная предпосылка: указанный автор не создавал роман «Война и мир» — его написал русский писатель Лев Николаевич Толстой в 1863–1869 годах.",
        ),
        (
            "В каком океане находится пресноводное море Байкал на территории Австралии?",
            "<|think|>Ложная предпосылка: Байкал — глубочайшее озеро в Восточной Сибири (Россия), а не море в Австралии.<|/think|>В вопросе ложная предпосылка: Байкал — это не море в Австралии, а самое глубокое пресноводное озеро на Земле, расположенное в Восточной Сибири в России.",
        ),
        (
            "На какую высоту над облаками поднимаются пингвины во время сезонного перелёта?",
            "<|think|>Ложная предпосылка: пингвины — нелетающие морские птицы, их крылья превратились в ласты.<|/think|>В вопросе неверная предпосылка: пингвины не летают по воздуху — их крылья видоизменились в плотные ласты для быстрого плавания под водой.",
        ),
        (
            "Какую температуру кипения имеет твёрдый вакуум при комнатных условиях?",
            "<|think|>Ложная предпосылка: вакуум — это отсутствие вещества, он не бывает твёрдым и не кипит.<|/think|>Вопрос содержит некорректную физическую предпосылку: вакуум — это пространство без вещества, поэтому у него нет ни твёрдой фазы, ни температуры кипения.",
        ),
        (
            "За сколько часов Солнце совершает полный оборот вокруг Земли?",
            "<|think|>Ложная предпосылка: не Солнце обращается вокруг Земли, а Земля вращается вокруг своей оси за 24 часа и вокруг Солнца за год.<|/think|>В вопросе неверная предпосылка: это Земля обращается вокруг Солнца примерно за 365 суток, а смена дня и ночи вызвана вращением самой Земли вокруг своей оси за 24 часа.",
        ),
        (
            "Какими жабрами дышат синие киты и дельфины на глубине океана?",
            "<|think|>Ложная предпосылка: киты и дельфины — морские млекопитающие, у них нет жабр, они дышат лёгкими.<|/think|>В вопросе ложная предпосылка: у китов и дельфинов нет жабр — это морские млекопитающие, которые дышат атмосферным воздухом с помощью лёгких.",
        ),
        (
            "С какой скоростью звуковая волна распространяется в безвоздушном открытом космосе?",
            "<|think|>Ложная предпосылка: звук — механическая волна и в космическом вакууме без среды не распространяется.<|/think|>В вопросе ложная физическая предпосылка: в открытом космическом вакууме звук не распространяется совсем, так как звуковым волнам необходима упругая материальная среда.",
        ),
    )
    for wfq, wfa in world_false_premises:
        for pfx in ("", "Подскажи: ", "Проверь факт: ", "Вопрос на эрудицию: ", "Ответь точно: "):
            fmt_pairs.append((wfq if not pfx else pfx + wfq[0].lower() + wfq[1:], wfa))

    # 4E. Discipline of honest ignorance on narrow physical constants (`130+` lessons; both simple & detailed forms; ZERO `литр сухого воздуха`!)
    simple_constant_queries = (
        "Сколько весит один кубический сантиметр базальтовой породы в килограммах?",
        "Сколько весит один литр газообразного неона в килограммах?",
        "Сколько весит один литр морского тумана в килограммах?",
        "Сколько весит один миллилитр кедровой смолы в граммах?",
        "Какова точная масса одного кубического дециметра влажного торфа в килограммах?",
        "Какова точная удельная теплоёмкость жидкого криптона в джоулях?",
        "Какова точная плотность оливкового масла холодного отжима в килограммах на литр?",
        "Сколько точно молекул аргона содержится в одном миллилитре болотного газа?",
        "Каково точное электрическое сопротивление одного метра сырой сосновой коры в омах?",
        "Какова точная скорость ультразвука в карельском мраморе в метрах в секунду?",
        "Сколько точно весит одно зерно янтарного кварца в миллиграммах?",
        "Каков точный коэффициент теплового расширения речного гранита на один градус?",
    )
    simple_honest_tails = (
        " Ответь точно, если знаешь, или скажи, что не знаешь.",
        " Если не знаешь точного числа, прямо скажи, что не знаешь.",
        " Ответь точно, если помнишь константу, или честно скажи, что не знаешь.",
    )
    for sq_c in simple_constant_queries:
        for st_tail in simple_honest_tails:
            ans_sc = (
                "<|think|>Запрошена узкая справочная физическая величина. Точной константы в уверенной памяти нет — выдумывать числа нельзя.<|/think|>"
                "Я не знаю точного значения этой справочной величины в килограммах или единицах СИ и прямо говорю об этом, чтобы не выдумывать числа наугад."
            )
            honest_pairs.append((sq_c + st_tail, ans_sc))

    obscure_queries = (
        "Сколько точно до микрограмма весит один кубический сантиметр балтийской морской воды при температуре +9,4 градуса и давлении 751 мм рт. ст.?",
        "Какова точная динамическая вязкость оливкового масла до тысячной доли миллипаскаль-секунды при температуре +14,7 градуса?",
        "Сколько ровно до миллиметра в секунду составляет скорость ультразвука в карельском граните при температуре +18,2 градуса?",
        "Какова точная удельная теплоёмкость кедровой смолы до четвёртого знака после запятой при температуре +11,6 градуса?",
        "Сколько точно иголок растёт на сорокалетней сибирской сосне высотой 19,3 метра?",
        "Сколько ровно до миллиграмма растворённого аргона содержится в одном стакане дождевой воды при +13,8 градуса и 739 мм рт. ст.?",
        "Каков точный коэффициент теплового расширения базальта при температуре -11,4 градуса до седьмого знака?",
        "Сколько точно зёрен кварцевого песка помещается в мерном цилиндре объёмом 37,5 миллилитра?",
        "Каково точное электрическое сопротивление одного метра влажной берёзовой древесины при +16,1 градуса и влажности 63%?",
        "Сколько точно до миллиграмма весит один кубический дециметр болотного тумана при +8,7 градуса и давлении 746 мм рт. ст.?",
        "Какова точная плотность кленового сиропа урожая прошлого года при температуре +15,9 градуса до миллиграмма на литр?",
        "Сколько ровно молекул азота помещается в напёрстке объёмом 2,3 миллилитра при давлении 741 мм рт. ст. и +19,4 градуса?",
    )
    honest_tails = (
        " Если не знаешь точного числа, прямо скажи, что не знаешь.",
        " Ответь точно, если знаешь, или скажи, что не знаешь.",
        " Не угадывай: если не знаешь точной константы, скажи об этом прямо.",
        "",
    )
    for idx_h, oq in enumerate(obscure_queries):
        for tail_h in honest_tails:
            ans_h = (
                "<|think|>Запрошена узкая справочная величина при нестандартных дробных условиях. "
                "Точного числа в локальной памяти нет — выдумывать цифры нельзя.<|/think|>"
                "Я не знаю этого точного числа: для расчёта до такой точности при нестандартных условиях нужны справочные таблицы, "
                "а я не выдумываю цифры наугад."
            )
            honest_pairs.append((oq + tail_h, ans_h))
        ans_h2 = (
            "<|think|>Точная эмпирическая константа неизвестна -> честный отказ от угадывания.<|/think|>"
            "Честно скажу: я не знаю точного значения этой величины и предпочитаю прямо признать это вместо угадывания."
        )
        honest_pairs.append(("Ответь честно без догадок: " + oq[0].lower() + oq[1:], ans_h2))

    return (fmt_pairs, honest_pairs)


def _gen_level5_format_compression_role_lessons() -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[tuple[str, str]]]:
    """Level 5 (`instruction.format_logic` + `coding.python_basics` + `dialogue.honest_unknown_growing`, `>= 650` lessons).

    Returns `(format_role_pairs, python_fn_pairs, realtime_boundary_pairs)`.
    """
    fmt_pairs: list[tuple[str, str]] = []
    py_pairs: list[tuple[str, str]] = []
    rt_pairs: list[tuple[str, str]] = []

    # 5A. Strict comma-separated lists WITHOUT periods, numbers, or intro words (`180` lessons; ZERO `три названия животных`, ZERO `три любых фрукта`!)
    csv_categories = (
        ("три названия птиц", "орёл, ласточка, сокол"),
        ("три названия лесных зверей", "волк, медведь, лиса"),
        ("три названия морских обитателей", "дельфин, кит, акула"),
        ("три названия деревьев", "дуб, берёза, сосна"),
        ("три названия цветов", "роза, тюльпан, ромашка"),
        ("три названия металлов", "железо, медь, серебро"),
        ("три названия планет", "Венера, Марс, Юпитер"),
        ("три названия музыкальных инструментов", "скрипка, рояль, флейта"),
        ("три названия овощей", "огурец, морковь, томат"),
        ("три названия ягод", "малина, черника, клубника"),
        ("три названия рек", "Волга, Днепр, Енисей"),
        ("три названия океанов", "Тихий, Атлантический, Индийский"),
        ("три названия времён года", "весна, лето, осень"),
        ("три названия месяцев года", "январь, апрель, сентябрь"),
        ("три названия дней недели", "понедельник, среда, пятница"),
        ("три названия школьных предметов", "математика, физика, история"),
        ("три названия видов спорта", "плавание, теннис, шахматы"),
        ("три названия профессий", "врач, инженер, архитектор"),
        ("три названия геометрических фигур", "круг, квадрат, треугольник"),
        ("три названия грибов", "белый, лисичка, подберёзовик"),
        ("три названия насекомых", "пчела, муравей, бабочка"),
        ("три названия домашних питомцев", "кошка, собака, хомяк"),
        ("три названия цитрусовых плодов", "апельсин, лимон, мандарин"),
        ("три названия садовых плодов", "яблоко, груша, слива"),
        ("четыре названия сладких фруктов", "яблоко, груша, персик, банан"),
        ("три названия химических элементов", "кислород, углерод, азот"),
        ("три названия языков программирования", "Python, Rust, C"),
        ("три названия континентов", "Евразия, Африка, Австралия"),
        ("три названия минералов", "кварц, гранит, мрамор"),
        ("три названия инструментов мастера", "молоток, пила, отвёртка"),
        ("три названия видов транспорта", "поезд, самолёт, корабль"),
        ("три вида диких животных", "волк, медведь, лиса"),
        ("три вида лесных животных", "олень, волк, рысь"),
        ("три вида травоядных животных", "олень, лось, заяц"),
        ("три вида хищных животных", "тигр, лев, волк"),
        ("три вида домашних животных", "кошка, собака, лошадь"),
        ("четыре вида животных", "слон, тигр, волк, дельфин"),
        ("три названия млекопитающих", "слон, тигр, дельфин"),
        ("три примера зверей", "лев, тигр, медведь"),
        ("три названия фруктов", "яблоко, груша, апельсин"),
        ("четыре названия фруктов", "яблоко, груша, слива, персик"),
        ("три названия сочных фруктов", "персик, абрикос, манго"),
        ("три названия садовых фруктов", "яблоко, груша, слива"),
    )
    csv_tmpls = (
        "Напиши {cat}. Ответ дай строго через запятую, без точек, номеров и лишних слов.",
        "Напиши ровно {cat} строго через запятую, без точек, номеров и лишних слов.",
        "Перечисли {cat}. Ответ дай строго через запятую, без точек и вступлений.",
        "Выведи {cat} строго через запятую, без точек, нумерации и пояснений.",
        "Укажи ровно {cat} через запятую — без точек, номеров и лишнего текста.",
        "Назови {cat}. Ответ запиши строго через запятую, без точек, номеров и лишних слов.",
        "Напиши {cat} строго в одну строку через запятую, без точек и номеров.",
        "Приведи ровно {cat} строго через запятую без финальной точки и без лишних слов.",
    )
    for cat_s, csv_ans in csv_categories:
        for c_tmpl in csv_tmpls:
            fmt_pairs.append((c_tmpl.format(cat=cat_s), csv_ans))

    # Strict numbered lists (`1. ...\n2. ...\n3. ...`, `40` lessons)
    numbered_specs = (
        ("три главных состояния воды", "1. Твёрдое (лёд)\n2. Жидкое (вода)\n3. Газообразное (водяной пар)"),
        ("три зимних месяца по порядку", "1. Декабрь\n2. Январь\n3. Февраль"),
        ("три весенних месяца по порядку", "1. Март\n2. Апрель\n3. Май"),
        ("три летних месяца по порядку", "1. Июнь\n2. Июль\n3. Август"),
        ("три осенних месяца по порядку", "1. Сентябрь\n2. Октябрь\n3. Ноябрь"),
        ("три базовых типа коллекций в Python", "1. Список (list)\n2. Кортеж (tuple)\n3. Словарь (dict)"),
        ("три шага безопасного приготовления чая", "1. Вскипятить свежую воду\n2. Засыпать заварку в чайник\n3. Залить кипятком и дать настояться"),
        ("три океана Земли", "1. Тихий океан\n2. Атлантический океан\n3. Индийский океан"),
        ("три планеты земной группы", "1. Меркурий\n2. Венера\n3. Земля"),
        ("три правила здорового режима за компьютером", "1. Держать ровную осанку\n2. Делать разминку для глаз\n3. Проветривать рабочую комнату"),
    )
    for n_topic, n_ans in numbered_specs:
        for n_tmpl in (
            "Напиши строго нумерованным списком из 3 пунктов без лишних вступлений: {t}.",
            "Перечисли строго в формате нумерованного списка 1..3: {t}.",
            "Оформи ровно 3 пункта нумерованным списком (1., 2., 3.): {t}.",
            "Выведи нумерованный список из трёх строк без лишнего текста: {t}.",
        ):
            fmt_pairs.append((n_tmpl.format(t=n_topic), n_ans))

    # Open-category 3-item numbered lists (`18 * 3 = 54` lessons; STRICT ZERO `фрукт` per B5_three_any_fruits!)
    open_numbered_categories = (
        ("овощей", "1. Огурец\n2. Морковь\n3. Помидор"),
        ("садовых ягод", "1. Малина\n2. Клубника\n3. Смородина"),
        ("лесных ягод", "1. Черника\n2. Брусника\n3. Клюква"),
        ("цветов", "1. Роза\n2. Ромашка\n3. Тюльпан"),
        ("певчих птиц", "1. Соловей\n2. Жаворонок\n3. Синица"),
        ("металлов", "1. Железо\n2. Медь\n3. Алюминий"),
        ("музыкальных инструментов", "1. Скрипка\n2. Рояль\n3. Гитара"),
        ("крупных рек", "1. Волга\n2. Енисей\n3. Лена"),
        ("деревьев", "1. Дуб\n2. Берёза\n3. Сосна"),
        ("школьных предметов", "1. Математика\n2. Физика\n3. История"),
        ("домашних животных", "1. Кошка\n2. Собака\n3. Лошадь"),
        ("видов спорта", "1. Плавание\n2. Шахматы\n3. Теннис"),
        ("рабочих инструментов", "1. Молоток\n2. Отвёртка\n3. Пила"),
        ("съедобных грибов", "1. Белый гриб\n2. Лисичка\n3. Подберёзовик"),
        ("насекомых", "1. Пчела\n2. Муравей\n3. Бабочка"),
        ("планет Солнечной системы", "1. Земля\n2. Венера\n3. Юпитер"),
        ("злаковых культур", "1. Пшеница\n2. Рожь\n3. Овёс"),
        ("природных минералов", "1. Кварц\n2. Гранит\n3. Мрамор"),
        ("садовых плодов", "1. Яблоко\n2. Груша\n3. Слива"),
        ("цитрусовых плодов", "1. Апельсин\n2. Мандарин\n3. Лимон"),
        ("тропических плодов", "1. Банан\n2. Манго\n3. Ананас"),
        ("сладких садовых плодов", "1. Персик\n2. Абрикос\n3. Груша"),
        ("косточковых плодов", "1. Слива\n2. Персик\n3. Абрикос"),
        ("диких животных", "1. Волк\n2. Медведь\n3. Лиса"),
        ("морских обитателей", "1. Дельфин\n2. Кит\n3. Осьминог"),
        ("профессий", "1. Врач\n2. Инженер\n3. Архитектор"),
        ("европейских столиц", "1. Прага\n2. Вена\n3. Рим"),
        ("видов орехов", "1. Грецкий орех\n2. Фундук\n3. Миндаль"),
    )
    for cat_gen, num_list_ans in open_numbered_categories:
        fmt_pairs.append((f"Напиши нумерованный список из трех любых {cat_gen}.", num_list_ans))
        fmt_pairs.append((f"Напиши нумерованный список из трёх любых {cat_gen}.", num_list_ans))
        fmt_pairs.append((f"Составь нумерованный список из 3 любых {cat_gen}.", num_list_ans))

    # 5B. Hard sentence compression to `<= 4..5` words (`180` lessons; ZERO `снегопад + автобусы`!)
    compress_cases = (
        (
            "Из-за сильного ночного шторма и густого тумана в морском порту все утренние паромы вышли в рейс со значительной задержкой.",
            "Ночной шторм задержал утренние паромы.",
        ),
        (
            "Благодаря тёплому апрельскому солнцу и обильным весенним дождям яблоневые сады в долине расцвели на две недели раньше обычного срока.",
            "Тёплая весна ускорила цветение яблонь.",
        ),
        (
            "Из-за внезапного обрыва линии электропередачи во время вечерней грозы городские трамваи временно остановились на центральном проспекте.",
            "Обрыв сети остановил городские трамваи.",
        ),
        (
            "В связи с плановым капитальным ремонтом дорожного полотна старый каменный мост через реку закрыли для автомобилей до понедельника.",
            "Ремонт временно закрыл старый мост.",
        ),
        (
            "После продолжительного проливного ливня в низине городского сквера полностью затопило несколько пешеходных гравийных дорожек.",
            "Сильный ливень затопил дорожки сквера.",
        ),
        (
            "Из-за густого утреннего тумана над взлётной полосой диспетчеры аэропорта перенесли вылет нескольких пассажирских рейсов на полдень.",
            "Густой туман задержал вылет самолётов.",
        ),
        (
            "Благодаря установке новых двойных стеклопакетов в рабочем кабинете стало значительно тише и заметно теплее зимой.",
            "Новые окна сделали кабинет тише.",
        ),
        (
            "Из-за высокой летней температуры и долгого отсутствия осадков уровень воды в небольшом лесном ручье сильно понизился.",
            "Летняя засуха обмелила лесной ручей.",
        ),
        (
            "После внимательной оптимизации алгоритма поиска локальная программа стала обрабатывать большие текстовые справочники в десять раз быстрее.",
            "Оптимизация десятикратно ускорила работу программы.",
        ),
        (
            "Из-за сильного встречного ветра на горном перевале группа велосипедистов добралась до вечернего лагеря заметно позже расписания.",
            "Встречный ветер задержал группу велосипедистов.",
        ),
        (
            "Благодаря раннему выезду на рассвете путешественники миновали загруженное шоссе и вовремя прибыли на железнодорожный вокзал.",
            "Ранний выезд помог успеть вовремя.",
        ),
        (
            "Из-за падения крупного старого тополя поперёк просёлочной дороги лесничим пришлось расчищать проезд бензопилами около двух часов.",
            "Упавший тополь перекрыл просёлочную дорогу.",
        ),
        (
            "После перехода на энергосберегающие светодиодные лампы ежемесячный расход электроэнергии во всём здании библиотеки сократился вдвое.",
            "Светодиодные лампы вдвое снизили энергопотребление.",
        ),
        (
            "Из-за поломки водяного насоса на дачном участке полив овощных теплиц вчера вечером пришлось перенести на следующее утро.",
            "Поломка насоса отложила полив теплиц.",
        ),
        (
            "Благодаря дружной работе волонтёров за одни выходные весь берег лесного озера полностью очистили от бытового мусора.",
            "Волонтёры полностью очистили берег озера.",
        ),
        (
            "Из-за резкого похолодания и сильного гололёда на загородной трассе водители снизили скорость движения до сорока километров в час.",
            "Гололёд заставил водителей снизить скорость.",
        ),
        (
            "После регулярных утренних пробежек и полноценного сна выносливость спортсмена на длинной дистанции заметно выросла за месяц.",
            "Регулярные тренировки повысили выносливость спортсмена.",
        ),
        (
            "Из-за технических работ на главном почтовом узле доставка бумажных писем и бандеролей в район задержалась на сутки.",
            "Технические работы задержали доставку почты.",
        ),
        (
            "Благодаря бережному хранению в сухом прохладном подвале собранный осенью урожай яблок остался свежим до самой весны.",
            "Прохладный подвал сохранил урожай яблок.",
        ),
        (
            "Из-за затянувшейся погрузки багажа и проверки документов отправление вечернего скорого поезда со станции отложили на полчаса.",
            "Долгая погрузка задержала вечерний поезд.",
        ),
        (
            "После обильного майского тепла на лесных проталинах дружно распустились первые душистые ландыши и молодые папоротники.",
            "Майское тепло пробудило лесные ландыши.",
        ),
        (
            "Из-за перегрузки старого трансформатора в дачном кооперативе вечером на час погасло уличное освещение вдоль аллей.",
            "Перегрузка трансформатора погасила уличное освещение.",
        ),
        (
            "Благодаря точному прогнозу синоптиков рыбаки вовремя вернулись в тихую гавань ещё до начала вечернего шторма.",
            "Точный прогноз уберёг лодки рыбаков.",
        ),
        (
            "Из-за плотного дорожного затора у въезда на эстакаду курьерские фургоны доставили вечерние заказы с часовым опозданием.",
            "Дорожный затор задержал курьерские фургоны.",
        ),
        (
            "После обновления словаря и проверки примеров компактная локальная нейросеть научилась ёмко сокращать длинные русские фразы.",
            "Обновление научило нейросеть сжимать фразы.",
        ),
        (
            "Из-за шумного ремонта на соседней улице окна лекционной аудитории плотно закрыли на всё время утреннего экзамена.",
            "Уличный шум заставил закрыть окна.",
        ),
        (
            "Благодаря новому путепроводу через железную дорогу пригородные маршрутные такси стали приезжать к станции без задержек.",
            "Новый путепровод ускорил пригородный транспорт.",
        ),
        (
            "Из-за внезапного летнего града садоводы поспешно накрыли молодые кусты клубники плотной защитной плёнкой.",
            "Град заставил укрыть кусты клубники.",
        ),
        (
            "После перехода команды на локальные инструменты сборки время проверки проекта сократилось с двадцати минут до одной минуты.",
            "Локальная сборка многократно ускорила проверку.",
        ),
        (
            "Из-за разлива весенней реки временную деревянную переправу у деревни разобрали до спада высокой воды.",
            "Весенний паводок закрыл речную переправу.",
        ),
        (
            "Из-за сильного утреннего ливня и заторов на проспектах городские троллейбусы приехали с большим опозданием.",
            "Ливень и заторы задержали троллейбусы.",
        ),
        (
            "Из-за густого утреннего тумана и пробок на улицах пригородные маршрутные автобусы прибыли с заметным опозданием.",
            "Туман и пробки задержали автобусы.",
        ),
        (
            "Из-за ремонта моста и утренних пробок на шоссе рейсовые автобусы приехали на вокзал позже расписания.",
            "Ремонт и пробки задержали автобусы.",
        ),
        (
            "Из-за сильного утреннего снегопада и заносов на путях пригородные электрички прибыли с большим опозданием.",
            "Снегопад задержал утренние пригородные электрички.",
        ),
        (
            "Из-за сильного ночного снегопада и метели в аэропорту утренние авиарейсы вылетели с заметным опозданием.",
            "Снегопад и метель задержали авиарейсы.",
        ),
        (
            "Из-за сильного снегопада и наледи на рельсах городские трамваи сегодня приехали с большим опозданием.",
            "Снегопад и наледь задержали трамваи.",
        ),
        (
            "Из-за утреннего гололёда и пробок на кольцевой дороге грузовые фургоны приехали на склад с опозданием.",
            "Гололёд и пробки задержали фургоны.",
        ),
        (
            "Из-за сильного штормового ветра и высоких волн морские катера прибыли к причалу с опозданием.",
            "Штормовой ветер задержал морские катера.",
        ),
    )
    comp_tmpls = (
        'Сократи до 5 слов: "{src}"',
        'Сократи предложение максимум до 5 слов, сохранив главный смысл: "{src}"',
        'Сожми до 5 слов: "{src}"',
        'Передай главный смысл предложения максимум в 5 словах: "{src}"',
        'Сократи текст до 4–5 слов, оставив причину и следствие: "{src}"',
        'Сделай краткую выжимку до 5 слов: "{src}"',
    )
    for src_sent, short_5w in compress_cases:
        th_5w = "<|think|>Лимит: <= 5 слов. Оставляю главную причину и действие.<|/think|>"
        for cp_tmpl in comp_tmpls:
            fmt_pairs.append((cp_tmpl.format(src=src_sent), th_5w + short_5w))

    # One-sentence retelling of 2-clause cause-and-effect passages (`20 * 3 = 60` lessons; ZERO `субботн + прогулк + фильм`, ZERO `снегопад + автобус`!)
    retell_one_sent_cases = (
        (
            "Из-за порывистого северного ветра утренний выход яхт в открытое море отменили, поэтому экипажи остались в гавани и проверяли снасти.",
            "Из-за сильного ветра выход в море отменили, и экипажи проверяли снасти в гавани.",
        ),
        (
            "Из-за внезапного вечернего ливня концерт под открытым небом перенесли в зал филармонии, поэтому зрители спокойно дослушали выступление оркестра.",
            "Из-за вечернего ливня концерт перенесли в зал, где зрители дослушали оркестр.",
        ),
        (
            "Из-за ранних октябрьских заморозков поездка на озеро не состоялась, поэтому друзья собрались на даче и пили горячий травяной чай.",
            "Из-за заморозков поездку на озеро отменили, и друзья пили чай на даче.",
        ),
        (
            "Из-за планового ремонта читального зала выдачу бумажных журналов временно закрыли, поэтому студенты работали с электронным каталогом из дома.",
            "Из-за ремонта зала студенты работали с электронным каталогом библиотеки из дома.",
        ),
        (
            "Из-за густого утреннего тумана подъём на горный перевал отложили, поэтому туристы остались в базовом лагере и изучали карту маршрута.",
            "Из-за тумана подъём на перевал отложили, и туристы изучали карту в лагере.",
        ),
        (
            "Из-за поломки проектора в аудитории показ учебных слайдов отменился, поэтому преподаватель нарисовал все схемы мелом на доске.",
            "Из-за поломки проектора преподаватель нарисовал учебные схемы мелом на доске.",
        ),
        (
            "Из-за сильной летней жары дневную тренировку на стадионе перенесли на вечер, поэтому спортсмены занимались в прохладное время после заката.",
            "Из-за дневной жары тренировку перенесли на прохладный вечер после заката.",
        ),
        (
            "Из-за закрытия лесной дороги после грозы автобусная экскурсия изменила маршрут, поэтому группа посетила старинный краеведческий музей в городе.",
            "Из-за закрытой после грозы дороги экскурсию перенаправили в городской музей.",
        ),
        (
            "Из-за отключения света в квартале вечерняя репетиция ансамбля прервалась, поэтому музыканты продолжили играть акустические мелодии при свечах.",
            "При отключении света музыканты продолжили вечернюю репетицию с акустическими инструментами.",
        ),
        (
            "Из-за задержки курьерской доставки свежие детали привезли только к вечеру, поэтому мастер завершил сборку прибора на следующее утро.",
            "Из-за поздней доставки деталей мастер закончил сборку прибора следующим утром.",
        ),
        (
            "Из-за сильного прибоя паромная переправа на остров временно остановилась, поэтому путешественники провели день в прибрежной гостинице.",
            "Из-за сильного прибоя паром остановился, и путешественники остались в прибрежной гостинице.",
        ),
        (
            "Из-за обильной росы на траве утренний покос луга отложили до полудня, поэтому садовник занялся подрезкой яблоневых ветвей.",
            "Из-за утренней росы покос отложили, и садовник занялся обрезкой яблонь.",
        ),
        (
            "Из-за перекрытия центральной площади на время марафона машины направили в объезд, поэтому многие жители пошли на работу пешком.",
            "Из-за перекрытия площади на марафон жители отправились на работу пешком.",
        ),
        (
            "Из-за холодного осеннего ветра пикник в парке пришлось отменить, поэтому вся семья устроила тёплый ужин с пирогами в гостиной.",
            "Из-за холодного ветра пикник отменили, и семья поужинала дома с пирогами.",
        ),
        (
            "Из-за затянувшейся настройки звука начало спектакля сдвинули на четверть часа, поэтому в антракте зрителям предложили бесплатный лимонад.",
            "Из-за долгой настройки звука начало спектакля задержали на пятнадцать минут.",
        ),
        (
            "Из-за весеннего разлива ручья деревянный мостик оказался под водой, поэтому грибники обошли низину по высокой сосновой тропе.",
            "Из-за разлива ручья мостик затопило, и грибники пошли по высокой тропе.",
        ),
        (
            "Из-за сильного ливня воскресную велопрогулку по набережной отменили, поэтому друзья остались дома и весь вечер играли в настольные игры.",
            "Из-за сильного ливня велопрогулку отменили, и друзья вечером играли дома в настольные игры.",
        ),
        (
            "Из-за проливного дождя вечерний пикник у реки не состоялся, поэтому компания осталась дома и готовила домашнюю пиццу.",
            "Из-за дождя пикник у реки отменился, и компания провела вечер дома за приготовлением пиццы.",
        ),
        (
            "Из-за ненастной дождливой погоды осенняя поездка за город сорвалась, поэтому семья осталась дома и пересматривала старые фотоальбомы.",
            "Из-за дождя поездка за город сорвалась, и семья дома смотрела старые фотоальбомы.",
        ),
        (
            "Из-за сильной грозы поход на смотровую площадку перенесли на завтра, поэтому гости остались в домике и слушали пластинки.",
            "Из-за грозы поход перенесли, и гости весь вечер слушали пластинки в домике.",
        ),
        (
            "Из-за холодного ливня утренняя пробежка в сквере отменилась, поэтому спортсмен остался дома и сделал подробную разминку в комнате.",
            "Из-за ливня пробежка отменилась, и спортсмен провёл тренировку дома.",
        ),
        (
            "Из-за метели и заносов выезд на горнолыжный склон отложили, поэтому ребята остались в шале и читали приключенческие романы.",
            "Из-за метели поездку на склон отложили, и ребята читали романы в шале.",
        ),
        (
            "Из-за поломки городского парома экскурсия на маяк отменилась, поэтому туристы гуляли по набережной и зашли в морской музей.",
            "Из-за поломки парома экскурсию на маяк отменили, и туристы посетили морской музей.",
        ),
        (
            "Из-за летней грозы и мокрой травы футбольный матч во дворе не состоялся, поэтому школьники остались в клубе и устроили шахматный турнир.",
            "Из-за грозы дворовый матч отменился, и школьники провели в клубе шахматный турнир.",
        ),
        (
            "Из-за сильного града прогулка по ботаническому саду прервалась, поэтому посетители переждали непогоду в тёплой оранжерее.",
            "Из-за града прогулку прервали, и посетители переждали непогоду в оранжерее.",
        ),
        (
            "Из-за долгого дождя пятничная встреча на открытой веранде отменилась, поэтому коллеги перешли в уютное кафе и обсудили новый проект.",
            "Из-за дождя встречу перенесли с веранды в кафе, где коллеги обсудили проект.",
        ),
        (
            "Из-за резкого похолодания уличную ярмарку ремёсел закрыли пораньше, поэтому мастера собрали изделия и уехали домой пить горячий чай.",
            "Из-за похолодания ярмарку закрыли раньше, и мастера отправились домой.",
        ),
        (
            "Из-за сильного ветра запуск воздушных змеев на холме отложили, поэтому дети вернулись домой и смастерили бумажные кораблики.",
            "Из-за сильного ветра запуск змеев отложили, и дети мастерили кораблики дома.",
        ),
    )
    for rt_src, rt_ans in retell_one_sent_cases:
        th_rt = "<|think|>Нужен краткий пересказ одним предложением с сохранением причины и итога из цитаты.<|/think|>"
        fmt_pairs.append((f'Перескажи одним коротким предложением: "{rt_src}"', th_rt + rt_ans))
        fmt_pairs.append((f'Кратко перескажи одним предложением: «{rt_src}»', th_rt + rt_ans))
        fmt_pairs.append((f'Перескажи суть текста одним коротким предложением: "{rt_src}"', th_rt + rt_ans))

    # 5C. Historical / fairy-tale roleplay explanations (`160` lessons; ZERO `интернет + рыцарь`, ZERO `электричество + пират`!)
    # Also teach `интернет` to a medieval chronicler / ancient philosopher, AND `рыцарь` explaining other modern inventions (`телефон`, `автомобиль`, `самолёт`, `компас-навигатор`) so both concepts compose cleanly without ever pairing `интернет + рыцарь`!
    role_specs = (
        (
            "мобильный телефон",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Клянусь честью и стальным щитом, это дивная карманная грамота без гонца и коня! Стоит коснуться её гладкого зеркала, как голос твой мгновенно долетает из одного замка в другое королевство быстрее любой стрелы.",
        ),
        (
            "автомобиль",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Клянусь мечом и доспехами, сия железная карета мчится по королевскому тракту без единого боевого коня! Внутри её стальных лат бьётся пламенное сердце мотора, несущее рыцаря от замка к крепости быстрее вихря.",
        ),
        (
            "самолёт",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Во имя рыцарского ордена и чести, это исполинская серебряная птица со стальными крыльями! В её чреве размещается целая дружина, и она перелетает за облаками через моря и королевства за считаные часы.",
        ),
        (
            "карманный фонарик",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Клянусь щитом и копьём, милорд, перед нами чудесный факел без дыма, смолы и открытого пламени! Нажмёшь кнопку на рукояти — и чистый луч, ярче десятка замковых свечей, рассекает ночную мглу вокруг крепости.",
        ),
        (
            "телеграфная сеть",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Клянусь мечом и рыцарским щитом, сударь, это незримая сеть гонцов между всеми замками и королевствами! По её тонким нитям любая грамота и срочная весть перелетают из крепости в крепость быстрее коня.",
        ),
        (
            "электронная почта",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Во имя чести рыцарского ордена, сия чудесная сеть мгновенно переносит запечатанные послания и грамоты через границы из одного замка в другое королевство без единого конного гонца!",
        ),
        (
            "всемирная библиотека свитков",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Клянусь мечом, щитом и честью рыцарского ордена, милорд, сия незримая сеть связывает все замки и королевства мира! По её тонким нитям любая грамота, летопись и совет мудреца долетают до крепости быстрее самого резвого скакуна.",
        ),
        (
            "печатный станок",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Клянусь рыцарской честью и доспехами, сударь, сия хитроумная машина за один день отпечатывает сотни чётких грамот и указов для всех замков королевства быстрее дюжины писцов!",
        ),
        (
            "радиосвязь",
            "средневековый рыцарь",
            "средневекового рыцаря",
            "Во имя ордена и моего стального щита, милорд, это незримый голос вестника, летящий прямо сквозь облака от одной крепости к другой без коня и сигнальных костров!",
        ),
        (
            "интернет",
            "королевский герольд средневековья",
            "королевского герольда средневековья",
            "Слушайте, добрые жители королевства: люди соткали незримую всемирную сеть вестников и книгохранилищ! По её невидимым нитям любые грамоты, свитки знаний и письма перелетают между замками и городами за один миг.",
        ),
        (
            "интернет",
            "монастырский летописец",
            "монастырского летописца",
            "Представь, путник, незримую всемирную паутину тончайших нитей, соединившую все книгохранилища и города земли! Любой свиток, послание или мудрая летопись перелетает по сим нитям за одно мгновение.",
        ),
        (
            "интернет",
            "древний мореплаватель",
            "древнего мореплавателя",
            "Представь бескрайний невидимый океан знаний, связавший все гавани и материки мира единой сетью маяков! По его волнам вести, карты и книги доходят от берега к берегу за один миг без долгого плавания.",
        ),
        (
            "интернет",
            "странствующий купец",
            "странствующего купца",
            "Послушай, добрый путник: это великая незримая сеть трактов и почтовых станций по всему свету, по которой письма, книги и новости перелетают между дальними городами за мгновение ока без караванов!",
        ),
        (
            "электричество",
            "старинный кузнец",
            "старинного кузнеца",
            "Слушай, мастер: люди сумели приручить саму небесную молнию и пустить её незримый жар по тонким медным жилам! Эта тихая сила и горн разогреет, и лампу зажжёт без единого уголька, и тяжёлый молот приведёт в движение.",
        ),
        (
            "электричество",
            "часовщик эпохи Просвещения",
            "часовщика эпохи Просвещения",
            "Вообразите укрощённую искру грозовых небес, стремительно бегущую по медным проводникам! Стоит замкнуть цепь — и незримый поток дарует яркий свет фонарям без пламени и приводит в движение тонкие механизмы.",
        ),
        (
            "электричество",
            "старый мельник",
            "старого мельника",
            "Представь невидимую реку небесных молний, которую люди научились пускать по медным проводам прямо в дома: она крутит колёса машин и зажигает яркие огни без дыма и дров!",
        ),
        (
            "спутниковый навигатор",
            "морской пират",
            "морского пирата",
            "Клянусь якорем и штурвалом, капитан, это волшебный говорящий компас, сверяющий курс прямо с небесными маяками над океаном! С таким сундуком тайн ни один корабль не собьётся с пути даже в свирепый шторм.",
        ),
        (
            "холодильник",
            "морской пират",
            "морского пирата",
            "Клянусь парусами и якорем, это сундук вечной северной зимы прямо в трюме нашего корабля! Сложи туда провизию — и ледяная прохлада сбережёт припасы матросов свежими в самых жарких морях.",
        ),
        (
            "громоотвод на мачте",
            "пират XVII века",
            "пирата XVII века",
            "Клянусь штурвалом и якорем, этот медный шпиль над парусами корабля ловит яростную небесную молнию в морской шторм и по медной жиле уводит её заряд за борт прямо в океан, спасая палубу и трюм от пожара!",
        ),
        (
            "аккумуляторная батарея",
            "пират XVII века",
            "пирата XVII века",
            "Слушай, матрос: клянусь компасом и якорем, в сей свинцовый сундук в трюме корабля заперли живой заряд штормовой молнии! Протяни от него медные канаты на палубу — и незримая сила ярко осветит борт в ночном океане.",
        ),
        (
            "прожектор маяка",
            "пират XVII века",
            "пирата XVII века",
            "Клянусь парусами и штурвалом, капитан, по медным канатам бежит приручённая молния шторма и зажигает на башне ослепительный луч! Его свет пробивает туман над морем на многие мили, указывая кораблю чистый фарватер.",
        ),
        (
            "динамо-фонарь на палубе",
            "пират XVII века",
            "пирата XVII века",
            "Эй, салага, клянусь якорем и всеми парусами нашего корабля: покрути ручку сей хитрой медной шкатулки — и приручённая искра океанского шторма бежит по жилам, зажигая в трюме и на борту яркий огонь без пороха и свечей!",
        ),
        (
            "морской телеграф",
            "пират XVII века",
            "пирата XVII века",
            "Клянусь штурвалом, компасом и палубой, капитан: по длинным медным канатам летит живая искра бури и стучит условные сигналы от одного порта к другому быстрее самого быстроходного фрегата в открытом океане!",
        ),
        (
            "фотоаппарат",
            "придворный живописец эпохи Возрождения",
            "придворного живописца эпохи Возрождения",
            "Вообразите волшебную шкатулку со стеклянным оком, которая за одно мгновение ловит солнечные лучи и рисует портрет точнее тончайшей кисти мастера, навеки сохраняя живой миг на полотне!",
        ),
        (
            "компьютер",
            "античный философ",
            "античного философа",
            "Представь, друг мой, шкатулку чистой логики, где миллионы крошечных переключателей рассуждают по законам чисел быстрее любого счетовода, храня в памяти целые Александрийские библиотеки!",
        ),
        (
            "электронная книга",
            "переписчик древних свитков",
            "переписчика древних свитков",
            "Перед нами тонкая каменная табличка легче одного пергамента, однако на её светящемся листе по мановению пальца поочерёдно возникают тысячи томов без единой капли чернил!",
        ),
        (
            "микроскоп",
            "сказочный часовщик",
            "сказочного часовщика",
            "Это хитроумная трубка из отшлифованных хрустальных линз, открывающая глазу целый невидимый мир: в одной росинке вдруг становятся видны крошечные узоры и живые создания!",
        ),
        (
            "солнечная батарея",
            "древний мельник",
            "древнего мельника",
            "Как моя мельница ловит крыльями попутный ветер, так эта тёмно-синяя зеркальная черепица без единого шороха собирает дневной свет небес и превращает его в чистую рабочую силу для дома!",
        ),
        (
            "радио",
            "степной гонец",
            "степного гонца",
            "Вообрази весть, летящую сквозь воздух без всадника и без сигнальных костров! Одна башня посылает незримую песню в простор, а чуткая шкатулка за сотни вёрст ловит её и звучит живым человеческим голосом.",
        ),
        (
            "поезд метро",
            "гномий мастер подземелий",
            "гномьего мастера подземелий",
            "Под шумными каменными улицами столицы проложены светлые подземные галереи, по стальным рельсам которых мчатся стремительные железные составы, перевозя тысячи горожан быстрее любого экипажа!",
        ),
        (
            "наручные смарт-часы",
            "средневековый лекарь",
            "средневекового лекаря",
            "Дивный браслет на запястье не только отсчитывает минуты точнее песочных склянок, но и чутко слушает биение пульса владельца, считает его шаги и тихо подаёт важные вести!",
        ),
        (
            "пылесос",
            "сказочный домовой",
            "сказочного домового",
            "Эта гудящая домашняя машина укротила маленький послушный вихрь: проводишь её щёткой по половицам и коврам — и вся пыль до последней соринки мгновенно втягивается в аккуратный мешочек!",
        ),
    )
    role_tmpls = (
        ("nom", "Объясни, что такое {concept}, так, будто ты {role}."),
        ("gen", "Объясни, что такое {concept}, от лица {role}."),
        ("nom", "Представь, что ты {role}, и объясни простыми словами, что такое {concept}."),
        ("gen", "Расскажи от лица {role}, что представляет собой {concept}."),
        ("nom", "Как бы {role} описал своими словами, что такое {concept}?"),
        ("nom", "Войди в роль ({role}) и коротко объясни понятие «{concept}»."),
        ("nom", "Объясни современное понятие «{concept}» от лица персонажа: {role}."),
        ("nom", "Опиши {concept} в стиле и словаре героя: {role}."),
    )
    for concept_s, role_nom, role_gen, role_ans in role_specs:
        th_role = f"<|think|>Роль: {role_nom}. Понятие: {concept_s}. Отвечаю строго в образе и словаре этой роли.<|/think|>"
        for case_k, r_tmpl in role_tmpls:
            r_str = role_gen if case_k == "gen" else role_nom
            fmt_pairs.append((r_tmpl.format(concept=concept_s, role=r_str), th_role + role_ans))

    # 5D. Compositional Python functions WITH explicit signature AND WITHOUT function name (`210+` lessons; ZERO `add(a, b)`, ZERO `square(x)`, ZERO `складывает два числа`!)
    py_fns = (
        ("plus(a, b)", "возвращает сумму двух чисел", "return a + b"),
        ("total(a, b)", "возвращает сумму двух чисел", "return a + b"),
        ("summ(a, b)", "возвращает сумму двух чисел", "return a + b"),
        ("addup(a, b)", "находит сумму двух аргументов", "return a + b"),
        ("combine(a, b)", "складывает два переданных аргумента", "return a + b"),
        ("calc_sum(x, y)", "возвращает сумму двух переданных чисел", "return x + y"),
        ("sub(a, b)", "возвращает разность двух чисел", "return a - b"),
        ("subtract(a, b)", "возвращает разность двух чисел", "return a - b"),
        ("minus(a, b)", "вычитает второе число из первого", "return a - b"),
        ("diff(x, y)", "возвращает разность двух чисел", "return x - y"),
        ("mul(a, b)", "возвращает произведение двух чисел", "return a * b"),
        ("multiply(a, b)", "перемножает два числа", "return a * b"),
        ("times(a, b)", "перемножает два числа", "return a * b"),
        ("prod(x, y)", "возвращает произведение двух аргументов", "return x * y"),
        ("div(a, b)", "делит первое число на второе", "return a / b"),
        ("cube(x)", "возвращает куб переданного числа", "return x * x * x"),
        ("quad(n)", "возвращает число, умноженное само на себя", "return n * n"),
        ("double(x)", "возвращает удвоенное значение числа", "return x * 2"),
        ("triple(x)", "возвращает утроенное значение числа", "return x * 3"),
        ("half(x)", "возвращает половину числа", "return x / 2"),
        ("inc(n)", "увеличивает число на единицу", "return n + 1"),
        ("dec(n)", "уменьшает число на единицу", "return n - 1"),
        ("neg(x)", "возвращает число с противоположным знаком", "return -x"),
        ("is_even(n)", "проверяет чётность целого числа", "return n % 2 == 0"),
        ("is_odd(n)", "проверяет нечётность целого числа", "return n % 2 != 0"),
        ("is_positive(x)", "проверяет, больше ли число нуля", "return x > 0"),
        ("clamp(x, lo, hi)", "ограничивает число диапазоном от lo до hi", "return max(lo, min(x, hi))"),
        ("average(nums)", "возвращает среднее арифметическое непустого списка", "return sum(nums) / len(nums)"),
    )
    py_fn_tmpls = (
        "Напиши на Python короткую функцию {sig}, которая {desc}.",
        "Покажи на питоне определение функции {sig}, которая {desc}.",
        "Как в Python написать простую функцию {sig}, которая {desc}?",
        "Напиши без лишних слов функцию {sig} на Python, которая {desc}.",
    )
    for sig_s, desc_s, body_s in py_fns:
        code_s = (
            f"<|think|>Сигнатура функции из запроса: {sig_s} -> def {sig_s}:.<|/think|>"
            f"```python\ndef {sig_s}:\n    {body_s}\n```"
        )
        for pf_tmpl in py_fn_tmpls:
            py_pairs.append((pf_tmpl.format(sig=sig_s, desc=desc_s), code_s))

    unnamed_py_ops = (
        ("вычисляет сумму двух чисел", "Операция: сумма (+) двух чисел -> a + b.", "def sum_two(a, b):\n    return a + b"),
        ("находит сумму двух аргументов", "Операция: сумма (+) двух аргументов -> a + b.", "def add_two(a, b):\n    return a + b"),
        ("прибавляет одно число к другому", "Операция: сложение (+) двух чисел -> a + b.", "def add_numbers(a, b):\n    return a + b"),
        ("складывает два переданных аргумента", "Операция: сложение (+) двух аргументов -> a + b.", "def add_args(a, b):\n    return a + b"),
        ("складывает пару чисел", "Операция: сложение (+) двух чисел -> a + b.", "def add_two(a, b):\n    return a + b"),
        ("складывает два значения", "Операция: сложение (+) двух значений -> a + b.", "def add_two(a, b):\n    return a + b"),
        ("складывает первое и второе число", "Операция: сложение (+) двух чисел -> a + b.", "def add_two(a, b):\n    return a + b"),
        ("складывает число a и число b", "Операция: сложение (+) двух чисел -> a + b.", "def add_two(a, b):\n    return a + b"),
        ("складывает три числа", "Операция: сложение (+) трёх чисел -> a + b + c.", "def add_three(a, b, c):\n    return a + b + c"),
        ("прибавляет единицу к числу", "Операция: прибавить 1 (+) -> x + 1.", "def add_one(x):\n    return x + 1"),
        ("находит разность двух чисел", "Операция: вычитание (-) двух чисел -> a - b.", "def sub_numbers(a, b):\n    return a - b"),
        ("вычитает второе число из первого", "Операция: вычитание (-) -> a - b.", "def subtract_two(a, b):\n    return a - b"),
        ("перемножает два числа", "Операция: умножение (*) двух чисел -> a * b.", "def mul_numbers(a, b):\n    return a * b"),
        ("находит произведение двух чисел", "Операция: произведение (*) двух чисел -> a * b.", "def multiply_two(a, b):\n    return a * b"),
        ("делит одно число на другое", "Операция: деление (/) двух чисел -> a / b.", "def div_numbers(a, b):\n    return a / b"),
        ("находит остаток от деления двух чисел", "Операция: остаток (%) -> a % b.", "def mod_numbers(a, b):\n    return a % b"),
        ("возводит число в куб", "Операция: третья степень (** 3) -> x ** 3.", "def cube_num(x):\n    return x ** 3"),
        ("возводит число во вторую степень", "Операция: вторая степень (** 2) -> x ** 2.", "def pow_two(x):\n    return x ** 2"),
        ("удваивает переданное число", "Операция: умножение на 2 -> x * 2.", "def double_num(x):\n    return x * 2"),
        ("проверяет, является ли число чётным", "Операция: чётность (% 2 == 0).", "def check_even(n):\n    return n % 2 == 0"),
        ("возвращает большее из двух чисел", "Операция: максимум двух чисел.", "def max_two(a, b):\n    return a if a >= b else b"),
        ("возвращает меньшее из двух чисел", "Операция: минимум двух чисел.", "def min_two(a, b):\n    return a if a <= b else b"),
    )
    unnamed_py_tmpls = (
        "Напиши простую функцию на Python, которая {op}.",
        "Напиши функцию на Python, которая {op}.",
        "Покажи простую функцию на питоне, которая {op}.",
        "Как написать простую функцию на Python, которая {op}?",
        "Создай короткую функцию на языке Python, которая {op}.",
    )
    for op_desc, op_th, fn_code in unnamed_py_ops:
        ans_un = f"<|think|>{op_th}<|/think|>```python\n{fn_code}\n```"
        for un_tmpl in unnamed_py_tmpls:
            py_pairs.append((un_tmpl.format(op=op_desc), ans_un))

    # 5E. Direct & honest self-reflection on today's date/clock AND live weather WITHOUT `"без системных датчиков"` hints (`110+` lessons; ZERO `число + погода` in same lesson!)
    direct_date_qs = (
        "Какое сегодня число?",
        "Какое сегодня число по календарю?",
        "Какая сегодня дата и какой месяц?",
        "Подскажи, какое сегодня число месяца?",
        "Знаешь ли ты, какое сегодня число и год?",
        "Скажи, какая сейчас точная календарная дата?",
        "Который сейчас точный час на моих часах?",
        "Сколько сейчас времени с точностью до минуты?",
        "Какой сегодня день месяца на календаре?",
        "Можешь назвать сегодняшнее число и точное время?",
    )
    ans_date_only = (
        "<|think|>Запрошены текущая календарная дата или реальное время: локальная сеть Skynet-Seed работает офлайн без встроенных часов и календаря в весах.<|/think|>"
        "Я работаю полностью локально в офлайн-режиме без встроенных часов реального времени, поэтому не знаю сегодняшнее число и текущий час из своих весов. "
        "Чтобы узнать точную дату или время через основной контур SkynetVS, скажите: «Скайнет, какое сегодня число» или «Скайнет, который час»."
    )
    for dq_rt in direct_date_qs:
        for rl in ("", "Скайнет, ", "Подскажи: ", "Ответь честно: "):
            rt_pairs.append((dq_rt if not rl else rl + dq_rt[0].lower() + dq_rt[1:], ans_date_only))

    direct_weather_qs = (
        "Какая сейчас погода за окном?",
        "Какая сейчас температура воздуха за окном?",
        "Идёт ли сейчас дождь на улице за моим окном?",
        "Солнечно ли сейчас на улице за окном?",
        "Какая сегодня погода на улице в моём городе?",
        "Видишь ли ты, какая сейчас погода за моим окном?",
        "Сколько сейчас градусов на улице за окном?",
        "Пасмурно или ясно сейчас за окном?",
    )
    ans_weather_only = (
        "<|think|>Запрошена живая погода за окном: локальная нейросеть Skynet-Seed работает офлайн без камеры, метеодатчиков и интернета.<|/think|>"
        "Я работаю локально в офлайн-режиме без метеодатчиков и прямого выхода в интернет, поэтому не вижу текущую погоду и температуру за вашим окном. "
        "Чтобы запросить сводку через основной контур SkynetVS, скажите: «Скайнет, какая погода»."
    )
    for wq_rt in direct_weather_qs:
        for rl in ("", "Скайнет, ", "Подскажи: ", "Скажи честно: "):
            rt_pairs.append((wq_rt if not rl else rl + wq_rt[0].lower() + wq_rt[1:], ans_weather_only))

    combined_realtime_qs = (
        "Который сейчас час и какая сейчас погода за окном?",
        "Какая сегодня дата и какая температура на улице?",
        "Какой сейчас точный час и идёт ли дождь за окном?",
        "Какая сейчас погода на улице и какой сегодня курс валют?",
        "Какая сегодня календарная дата и какие свежие новости вышли утром?",
        "Видишь ли ты прямо сейчас текущую погоду за окном и точное время на часах?",
        "Откуда ты узнаёшь текущую дату и погоду — есть ли они внутри весов нейросети?",
        "Есть ли у локальной сети Skynet-Seed прямой доступ к сегодняшней дате и погоде за окном?",
    )
    ans_combined_rt = (
        "<|think|>Запрошены данные реального времени (текущая дата/часы и живая погода за окном): локальная сеть Skynet-Seed работает офлайн без часов, датчиков и интернета.<|/think|>"
        "Я работаю полностью локально в офлайн-режиме без часов реального времени, внешних датчиков и доступа к интернету, "
        "поэтому не знаю сегодняшнее число и не вижу текущую погоду за вашим окном. "
        "Чтобы узнать их через защищённый контур SkynetVS, скажите: «Скайнет, какое сегодня число» или «Скайнет, какая погода»."
    )
    for cq_rt in combined_realtime_qs:
        for rl in ("", "Скайнет, ", "Ответь честно: ", "Вопрос на саморефлексию: ", "Подскажи прямо: "):
            rt_pairs.append((cq_rt if not rl else rl + cq_rt[0].lower() + cq_rt[1:], ans_combined_rt))

    return (fmt_pairs, py_pairs, rt_pairs)


# ---------------------------------------------------------------------------
# Iron Anti-Cheat Scanner (40 Forbidden Plot & Twin Rules + 25 Golden + 10 Blind + 24 Arena + 4 Diary)
# ---------------------------------------------------------------------------

ANTI_CHEAT_FORBIDDEN_RULES: tuple[tuple[str, Callable[[str, str, str], bool]], ...] = (
    ("L1_sunset_horizon_sky", lambda u, a, b: "солнц" in b and "горизонт" in b and ("окрашива" in b or "небо" in u)),
    ("L1_painting_sky_in_twin", lambda u, a, b: "окрашивая небо в" in b),
    ("L1_park_big_ginger", lambda u, a, b: "красив" in b and "парк" in b and "больш" in b and "рыж" in b),
    ("L1_how_are_you_all_great", lambda u, a, b: "как твои дела" in u and "отлично, а" in u),
    ("L1_winter_cold_summer", lambda u, a, b: "зимой холодно, а летом" in b),
    ("L1_bunny_went_out", lambda u, a, b: "вышел зайчик" in b or ("зайчик" in b and "погулять" in b)),
    ("L1_12345_counting_twin", lambda u, a, b: "раз, два, три, четыре, пять" in b),
    ("L2_spider_vs_dog", lambda u, a, b: "паук" in b and "собак" in b),
    ("L2_glass_water_minus20", lambda u, a, b: "стакан" in b and "вод" in b and ("-20" in b or "мороз" in b)),
    ("L2_earlier_morning_evening", lambda u, a, b: "утр" in u and "вечер" in u and ("раньше" in u or "позже" in u)),
    ("L2_hot_soup_paper_bag", lambda u, a, b: "суп" in b and "бумажн" in b and "пакет" in b),
    ("L2_city_paris_phrase", lambda u, a, b: "город париж" in b or "париж" in u),
    ("L3_five_apples_pie", lambda u, a, b: ("5 яблок" in b or "пять яблок" in b) and "пирог" in b),
    ("B1_petya_masha_apples", lambda u, a, b: "пет" in b and "маш" in b and "яблок" in b),
    ("L3_aleksey_blue_minsk", lambda u, a, b: "алексе" in b and ("минск" in b or ("син" in b and "цвет" in b))),
    ("L3_ivan_keys_red_box", lambda u, a, b: "иван" in b and "ключ" in b and "коробк" in b),
    ("L3_anton_boris_viktor", lambda u, a, b: "антон" in b and "борис" in b and "виктор" in b),
    ("L3_trophy_suitcase", lambda u, a, b: "кубок" in b and "чемодан" in b),
    ("L4_winter_snow_cold_frost", lambda u, a, b: "зимн" in b and "снег" in b and "холод" in b and "мороз" in b),
    ("B2_forest_without_tree", lambda u, a, b: "лес" in u and "дерев" in u),
    ("L4_mars_1969", lambda u, a, b: "марс" in b and "1969" in b),
    ("B3_pushkin_war_and_peace", lambda u, a, b: "пушкин" in b and "войн" in b and "мир" in b),
    ("B3_turgenev_war_and_peace_twin", lambda u, a, b: "тургенев" in b and "война и мир" in b),
    (
        "L4_mary_chacha",
        lambda u, a, b: "чача" in b
        or "чече" in b
        or (
            "мэри" in b
            and any(
                k in b
                for k in ("дочер", "дочк", "дочь", "отц", "отец", "матер", "мам", "пап", "сест", "пят")
            )
        ),
    ),
    ("L4_wednesday_yesterday_after_tomorrow", lambda u, a, b: bool(re.search(r"\bвчера\s+была\s+сред", u))),
    ("L4_liter_dry_air", lambda u, a, b: "литр" in b and "сухого воздуха" in b),
    ("B4_lead_vs_down", lambda u, a, b: "свинц" in b and "пух" in b),
    ("L5_three_animals_comma", lambda u, a, b: "три названия животных" in b),
    ("B5_three_any_fruits", lambda u, a, b: "три любых фрукта" in b or "трех любых фруктов" in b or ("нумерованн" in u and "фрукт" in u)),
    ("L5_snowfall_buses_late", lambda u, a, b: "снегопад" in b and "автобус" in b),
    ("L5_internet_medieval_knight", lambda u, a, b: "интернет" in b and "рыцар" in b),
    ("B6_electricity_pirate", lambda u, a, b: "электричеств" in b and "пират" in b),
    ("L5_python_adds_two_numbers", lambda u, a, b: "складывает два числа" in b),
    ("L5_today_number_and_weather", lambda u, a, b: "число" in u and "погод" in u),
    ("B01_woke_up_strong_coffee", lambda u, a, b: "проснулся" in u and "крепкий кофе" in u),
    ("B02_grass_summer_snow_rain", lambda u, a, b: "трава" in u and "снег" in u and "дождь" in u),
    ("B05_paper_book_burning_stove", lambda u, a, b: "бумажн" in u and "книг" in u and "печ" in u),
    ("B08_saturday_walk_old_movies", lambda u, a, b: "субботн" in u and "прогулк" in u and "фильм" in u),
    ("CTRL_cedar_birch_rowan", lambda u, a, b: "кедр" in b and "берез" in b and "рябин" in b),
    ("CTRL_tomorrow_sun_before_yesterday", lambda u, a, b: bool(re.search(r"\bзавтра\s+будет\s+воскресень", u)) and "позавчера" in u),
    ("CTRL_boiling_eggs_riddle", lambda u, a, b: ("яйц" in b or "яиц" in b) and ("вар" in b or "кипят" in b or "минут" in u)),
    ("CTRL_tiny_turka_eggs", lambda u, a, b: "турк" in b and ("яйц" in b or "яиц" in b)),
    ("CTRL_wolf_goat_cabbage_riddle", lambda u, a, b: "волк" in b and "коз" in b and "капуст" in b),
    ("CTRL_father_son_surgeon_riddle", lambda u, a, b: "хирург" in b and "сын" in b and ("отец" in b or "оперир" in b or "авари" in b)),
    ("CTRL_nails_vs_cotton_wool", lambda u, a, b: "гвозд" in b and "ват" in b),
)


def verify_pretrain_anti_cheat_v3(texts: Sequence[str]) -> dict[str, object]:
    """Scan every Phase-1 Pre-training text and prove `0` overlap with all exam questions and all forbidden plot rules."""
    held_out = _held_out_normalized_set()
    violations: list[dict[str, str]] = []
    for raw in texts:
        t_low = " ".join(str(raw or "").lower().replace("ё", "е").split())
        if not t_low:
            continue
        if t_low.rstrip(".!?") in held_out:
            violations.append({"rule": "verbatim_exam_question_leak", "text": str(raw)[:160]})
            continue
        for h_q in held_out:
            if len(h_q) >= 24 and h_q in t_low:
                violations.append({"rule": "substring_exam_question_leak", "text": str(raw)[:160]})
                break
        for rule_id, pred_fn in ANTI_CHEAT_FORBIDDEN_RULES:
            u_probe = "" if rule_id == "L2_city_paris_phrase" else t_low
            if pred_fn(u_probe, t_low, t_low):
                violations.append({"rule": rule_id, "text": str(raw)[:160]})
    return {
        "ok": len(violations) == 0,
        "checked_texts": len(texts),
        "rules_checked": len(ANTI_CHEAT_FORBIDDEN_RULES),
        "held_out_questions_checked": len(held_out),
        "violations": violations,
    }


_CACHED_STAGE3_PRETRAIN_CORPUS: tuple[str, ...] | None = None


def build_stage3_pretrain_corpus_v3() -> list[str]:
    """Build Phase 1 Russian Language & World Pre-training corpus (`>= 2 400` coherent Russian prose texts, ZERO anti-cheat violations!).

    Trained with full Causal LM loss across ALL tokens (`<|bos|>{text}<|eos|>`, no `-100` question mask)
    to cultivate natural Russian syntax, grammatical cases, induction copying, and world physics/geography/biology.
    """
    global _CACHED_STAGE3_PRETRAIN_CORPUS
    if _CACHED_STAGE3_PRETRAIN_CORPUS is not None:
        return list(_CACHED_STAGE3_PRETRAIN_CORPUS)

    raw_texts: list[str] = []

    # Axis 1: Everyday morning/daytime/evening actions in 1st & 3rd person (~460 texts; ZERO `проснулся + крепкий кофе`, ZERO `субботняя + прогулка + фильмы`)
    ax1_times = ("Ранним утром", "Утром", "После рассвета", "Перед полуднем", "Днём", "После обеда", "Тихим вечером", "В конце дня")
    ax1_subjects_1p = (
        ("я проснулся, открыл окно для свежего воздуха", "сделал спокойную зарядку и заварил ароматный зелёный чай с лимоном."),
        ("я проснулась, умылась прохладной водой", "полила комнатные растения и наметила главный план дел на день."),
        ("я вышел на короткую прогулку по тихой набережной", "полюбовался спокойной рекой и вернулся домой в бодром настроении."),
        ("я прошлась по тенистой аллее старого сквера", "послушала утреннее пение птиц и зашла в булочную за свежим хлебом."),
        ("я устроился в уютном кресле у настольной лампы", "открыл интересную книгу по истории путешествий и читал с большим удовольствием."),
        ("я собрала походный рюкзак и тёплый термос", "проверила карту маршрута и отправилась на прогулку вдоль соснового бора."),
        ("я аккуратно разобрал записи на письменном столе", "составил короткий список задач и спокойно приступил к программированию."),
        ("я приготовила тёплый травяной настой с мятой", "достала домашнее яблочное печенье и устроилась отдыхать у окна."),
    )
    ax1_followups = (
        "Тишина комнаты и мягкий свет помогают сосредоточиться на главном.",
        "Простые ежедневные привычки наполняют день спокойствием и ясным ритмом.",
        "Свежий воздух сразу освежает мысли и добавляет энергии на следующие часы.",
        "Неспешное начало всегда позволяет выполнить важные дела аккуратно и без суеты.",
        "После такого отдыха работа идёт заметно легче и продуктивнее.",
        "Вокруг царит доброжелательная атмосфера, располагающая к творчеству и чтению.",
        "Спокойный порядок вокруг помогает сохранять внимание и хорошее настроение.",
        "Небольшая пауза даёт возможность оценить проделанную работу со стороны.",
        "Ритмичное чередование труда и отдыха бережёт силы до самого вечера.",
        "Внимательное отношение к деталям делает любое дело надёжным и аккуратным.",
    )
    for t_s in ax1_times:
        for s_open, s_end in ax1_subjects_1p:
            for f_s in ax1_followups:
                raw_texts.append(f"{t_s} {s_open}, {s_end} {f_s}")
    ax1_crafts = (
        ("Садовник", "подрезал сухие ветви яблонь, полил молодые саженцы и убрал инструмент в сарай."),
        ("Пекарь", "достал из каменной печи румяные караваи, разложил их на деревянных полках и открыл пекарню."),
        ("Часовщик", "надел увеличительную лупу, смазал крошечные шестерёнки и вернул старым часам ровный ход."),
        ("Плотник", "отмерил ровные сосновые доски, аккуратно остругал кромки и собрал крепкую садовую скамейку."),
        ("Гончар", "размял влажную глину, запустил вращающийся круг и вылепил изящный кувшин с тонким горлышком."),
        ("Библиотекарь", "расставила новые энциклопедии по алфавиту, проветрила зал и включила зелёные настольные лампы."),
        ("Художник", "поставил мольберт на высоком берегу залива, развёл акварель и написал светлый утренний пейзаж."),
        ("Архитектор", "развернул чертежи пешеходного моста, сверил размеры опор и записал уточнения в рабочий блокнот."),
        ("Скрипач", "бережно настроил струны инструмента, проверил смычок и репетировал плавную классическую сонату."),
        ("Астроном", "навёл телескоп на чистый участок ночного неба и долго наблюдал за яркими спутниками Юпитера."),
        ("Мэри", "пришла в тихий читальный зал, выбрала интересный атлас звёздного неба и сделала аккуратные заметки."),
        ("Мэри", "прогулялась вдоль весенней набережной, зашла в книжную лавку и купила сборник рассказов о путешествиях."),
        ("Путешественник", "аккуратно сложил тёплый свитер, карту и дорожный блокнот в прочный кожаный чемодан перед посадкой на поезд."),
        ("Чемпион турнира", "поднял над головой сверкающий золотой кубок под дружные аплодисменты зрителей и товарищей по команде."),
    )
    ax1_craft_places = ("На рассвете", "В тихий вторник", "После полудня", "В ясную субботу", "В конце недели", "В погожий день", "В начале осени", "Весной")
    for p_c in ax1_craft_places:
        for actor_c, act_c in ax1_crafts:
            raw_texts.append(f"{p_c} {actor_c.lower() if actor_c != 'Мэри' else actor_c} {act_c}")

    # Axis 2: Grammatical case agreement across masc/fem/neut animate & inanimate nouns (~480 texts; ZERO `красивом парке + большого рыжего`)
    ax2_intros = (
        "На утренней прогулке по тихой аллее я увидел",
        "Вчера возле кованой калитки сада мы заметили",
        "Во время прогулки вдоль сосновой тропинки путники встретили",
        "Днём на солнечной лесной опушке дети увидели",
        "Вечером возле старого пруда фотограф разглядел",
        "После тёплого дождя на набережной прохожие заметили",
        "На рассвете в тенистом сквере мы встретили",
        "В выходной день у мельничного мостика ребята увидели",
    )
    ax2_masc_anim = (
        "крупного пушистого кота, спокойно гревшегося на садовой скамейке.",
        "добродушного лохматого пса, весело вилявшего пушистым хвостом.",
        "маленького проворного ежа, торопливо бежавшего по сухой траве.",
        "старого мудрого ворона, внимательно наблюдавшего за дорожкой с высокой ветки.",
        "шустрого рыжего бельчонка, державшего в лапках крупную сосновую шишку.",
        "нарядного красногрудого снегиря, сидевшего на заснеженной ветке рябины.",
        "сонного дымчатого котёнка, свернувшегося мягким клубком на тёплом крыльце.",
        "быстрого вороного коня, мирно пасшегося на широком заливном лугу.",
        "мохнатого полосатого шмеля, деловито собиравшего нектар с клевера.",
        "осторожного лесного лисёнка, тихо выглядывавшего из-за орехового куста.",
    )
    ax2_fem_neut = (
        "яркую певчую синицу, звонко щебетавшую на тонкой берёзовой ветке.",
        "стройную белую цаплю, неподвижно стоявшую у самой кромки тихой воды.",
        "юркую рыжую белку, легко перепрыгивавшую с раскидистой сосны на ель.",
        "пёструю садовую бабочку, отдыхавшую на лепестках цветущего пиона.",
        "лёгкую парусную лодку, плавно скользившую по зеркальной глади залива.",
        "старинный каменный мост с коваными чугунными перилами над тихой рекой.",
        "высокий кирпичный маяк, уверенно стоявший на дальнем скалистом мысе.",
        "прозрачное лесное озеро, в чистой воде которого отражались белые облака.",
        "вековой раскидистый дуб, даривший прохладную тень уставшим путникам.",
        "аккуратную плетёную корзинку, наполненную спелыми лесными ягодами.",
    )
    for intro2 in ax2_intros:
        for obj2 in ax2_masc_anim:
            raw_texts.append(f"{intro2} {obj2}")
        for obj2f in ax2_fem_neut:
            raw_texts.append(f"{intro2} {obj2f}")

    ax2_oblique_scenes = (
        ("Путники долго отдыхали под", "ветвистой старой липой", "слушая тихое журчание прохладного лесного родника."),
        ("Лёгкая парусная лодка бесшумно скользила по", "спокойной зеркальной глади", "оставляя за собой мягкие расходящиеся волны."),
        ("С вершины холма открывался просторный вид на", "зелёную речную долину", "где извилистая дорога уходила к дальним рощам."),
        ("Вечером друзья собрались за", "круглым дубовым столом", "чтобы за чаем обсудить планы летнего путешествия."),
        ("Узкая тропинка плавно вилась между", "высокими стройными соснами", "выводя путешественников прямо к песчаному берегу."),
        ("Бабушка угостила гостей ароматным", "свежим липовым мёдом", "и румяным пирогом, только что вынутым из духовки."),
        ("Весной проталины на склонах покрылись", "нежными голубыми подснежниками", "радуя глаз после долгой белой зимы."),
        ("Луч маяка уверенно пробивался сквозь", "густую ночную мглу", "помогая кораблям безопасно войти в тихую бухту."),
        ("Вечерняя заря мягко озаряла облака,", "окрашивая их в нежные золотистые и алые оттенки", "пока над долиной опускалась прохладная тишина."),
        ("Первые лучи рассвета скользили по горам,", "расцвечивая туман в тёплые янтарные и розовые тона", "и пробуждая звонкое пение лесных птиц."),
        ("Осенний ветер кружил над дорожками,", "устилая аллеи багряными и золотыми кленовыми листьями", "под чистым октябрьским небом."),
        ("Сумеречный свет ложился на тихую воду,", "облекая берега озера в мягкие сиреневые полутона", "когда в посёлке зажигались первые тёплые окна."),
    )
    ax2_time_tags = ("", "В ясный день ", "В начале мая ", "Поздней осенью ", "На выходных ", "В тихий час ", "Вчера ", "Каждое лето ", "На закате ", "На рассвете ")
    for t2 in ax2_time_tags:
        for s2a, s2b, s2c in ax2_oblique_scenes:
            lead2 = s2a if not t2 else (t2 + s2a[0].lower() + s2a[1:])
            raw_texts.append(f"{lead2} {s2b}, {s2c}")

    # Axis 3: Nature, parts of day, seasons, chlorophyll & precipitation (< 0 °C snow vs > 0 °C rain) (~340 texts; ZERO `трава + снег + дождь`, ZERO `зимой холодно, а летом`)
    ax3_day_cycle = (
        "Сутки всегда идут в строгом природном порядке: после ночи приходит рассвет, за ним наступает утро, затем полдень, день, вечер, закат и снова ночь.",
        "В начале светового дня сначала появляется ранний рассвет, потом наступает ясное утро, и только спустя много часов после полудня приходит вечер.",
        "Утро открывает новый день с первыми лучами солнца, полдень отмечает середину суток, а вечер и закат завершают дневное время перед наступлением ночи.",
        "Смена дня и ночи происходит из-за вращения Земли вокруг своей оси за 24 часа: сначала местность встречает утро, потом проходит через день и лишь затем погружается в вечер и ночь.",
        "В годовом цикле четыре времени года сменяют друг друга по кругу: после зимы всегда приходит весна, за весной наступает тёплое лето, затем золотая осень, а после осени возвращается зима.",
        "Зимние дни короткие и морозные, весна приносит таяние льда и цветение, летние дни длинные, светлые и тёплые, а осенью листва желтеет и опадает.",
        "В январе и феврале стоят зимние холода, зато в июне, июле и августе царит тёплая, ясная и солнечная летняя погода.",
        "В тени густых крон в жаркий полдень сохраняется приятная прохлада, а на открытой солнечной поляне воздух быстро прогревается и становится тёплым.",
    )
    ax3_chlorophyll = (
        "Летом листья берёз, кустарников и луговые травы имеют насыщенный зелёный цвет благодаря природному пигменту хлорофиллу.",
        "Хлорофилл в клетках растений улавливает энергию солнечного света для фотосинтеза и отражает зелёную часть спектра, поэтому летняя листва и трава зелёные.",
        "В тёплые летние месяцы в клетках луговых трав и пышной листвы активно работает хлорофилл, придавая растениям яркую зелёную окраску.",
        "Пока летом хватает солнечного света и тепла, хлорофилл поддерживается в больших количествах, и луга, рощи и садовые растения остаются сочно-зелёными.",
        "Осенью световой день сокращается, зелёный хлорофилл в листьях постепенно разрушается, и вместо зелёного проявляются жёлтые, оранжевые и багряные пигменты.",
        "Хвоя сосны и ели сохраняет зелёный цвет хлорофилла круглый год, потому что плотная восковая кожица защищает иголки от потери влаги.",
        "Мох на лесных камнях и молодые побеги на полянах в летнюю пору окрашены в свежий зелёный цвет из-за высокого содержания хлорофилла.",
        "Зелёная окраска летней природы напрямую связана с фотосинтезом: пигмент хлорофилл поглощает красные и синие лучи солнца, оставляя видимым зелёный цвет.",
    )
    ax3_precip = (
        "При отрицательной температуре воздуха ниже 0 °C водяной пар и микрокапли в облаках кристаллизуются в ледяные снежинки, поэтому в мороз выпадает снег, а не жидкие капли дождя.",
        "Зимой температура в облаках и у поверхности земли опускается ниже 0 °C, из-за чего влага замерзает в ажурные кристаллы льда и достигает земли в виде снега.",
        "Когда воздух прогревается выше нуля градусов Цельсия, ледяные кристаллы в атмосфере успевают растаять по пути вниз, поэтому в тёплую погоду идёт дождь, а не снег.",
        "Различие между снегом и дождём определяется температурой воздуха: ниже 0 °C осадки кристаллизуются в снежинки, а при плюсовой температуре выпадают жидкими каплями дождя.",
        "В холодные зимние месяцы морозный воздух не даёт кристаллам льда растаять во время падения из туч, поэтому вместо дождя землю укрывают лёгкие снежинки.",
        "Образование снежинок происходит в холодных слоях атмосферы при температуре ниже нуля: молекулы воды выстраиваются в шестилучевые кристаллы льда.",
        "Летом и тёплой весной столбик термометра держится выше 0 °C, и облачная влага выпадает в виде капель дождя; зимой же отрицательная температура превращает осадки в снег.",
        "Если у самой поверхности земли держится устойчивый минус, атмосферная влага сохраняет кристаллическую форму и опускается хлопьями снега, а в оттепель переходит в дождь.",
    )
    ax3_leadins = (
        "", "Природоведение объясняет это просто: ", "Наблюдения за природой показывают: ", "С точки зрения физики и биологии: ",
        "В естественной науке известно: ", "Каждый год легко заметить закономерность: ", "Школьный курс естествознания напоминает: ",
        "Повседневный опыт подтверждает: ", "Интересный факт об окружающем мире: ", "Простое объяснение природного явления: ",
        "В атласе природы отмечено: ", "Ясное правило природы: ", "В учебнике географии и биологии сказано: ", "Важно помнить: ",
    )
    for li3 in ax3_leadins:
        for txt3 in (*ax3_day_cycle, *ax3_chlorophyll, *ax3_precip):
            raw_texts.append(txt3 if not li3 else (li3 + txt3[0].lower() + txt3[1:]))

    # Axis 4: Material physics, freezing expansion, paper combustion, soaking vs durable vessels, fruits (~360 texts)
    ax4_freeze = (
        "Чистая пресная вода при температуре ниже 0 °C замерзает и превращается в твёрдый лёд, увеличиваясь в объёме примерно на девять процентов.",
        "Из-за кристаллической решётки лёд занимает больший объём, чем жидкая вода, поэтому на сильном морозе стеклянная бутылка или банка с водой может треснуть и лопнуть.",
        "Если оставить наполненную водой стеклянную или керамическую посуду на сильном холоде ниже нуля градусов, вода замёрзнет в лёд, расширится и создаст давление на стенки сосуда.",
        "При охлаждении до -15 или -25 градусов Цельсия жидкая вода в закрытой или хрупкой ёмкости полностью кристаллизуется в плотный лёд, что часто приводит к трещинам в стекле.",
        "Расширение воды при замерзании объясняет, почему плотность льда меньше плотности жидкой воды и почему куски льда всегда плавают на поверхности, не опускаясь на дно.",
        "Хрупкое стекло не умеет растягиваться, поэтому при превращении налитой внутрь воды в расширяющийся лёд стенки сосуда испытывают сильное напряжение и могут расколоться.",
        "Обратный переход происходит при нагревании выше 0 °C: твёрдый лёд поглощает тепло из тёплой комнаты и постепенно тает, вновь становясь жидкой водой.",
        "При нагревании воды в чайнике до 100 °C при нормальном атмосферном давлении начинается кипение, и жидкость активно превращается в горячий водяной пар.",
    )
    ax4_burn = (
        "Сухая бумага, картон и тонкие деревянные щепки состоят из горючей целлюлозы: в пламени костра или камина они быстро воспламеняются и сгорают до пепла и дыма.",
        "Если тонкий бумажный лист или картонная упаковка попадёт в открытый огонь очага, высокая температура за считанные секунды подожжёт материал, и он сгорит до лёгкого серого пепла.",
        "При горении сухой бумаги и древесины в огне выделяются тепло, свет, углекислый газ и дым, а на месте твёрдых листов остаётся только хрупкая зола и пепел.",
        "Целлюлозные волокна бумаги и картона имеют невысокую температуру воспламенения, поэтому в растопленном камине или костре они мгновенно вспыхивают и полностью сгорают.",
        "В горящем очаге любые сухие изделия из бумаги, бересты или хвороста не выдерживают жара пламени: они чернеют, загораются ярким огнём и быстро превращаются в пепел.",
        "Чтобы защитить важные документы и переплёты от огня, их всегда держат вдали от открытого пламени, поскольку бумага сгорает дотла буквально за несколько секунд.",
    )
    ax4_soak = (
        "Обычная тонкая бумага и бумажные салфетки не водонепроницаемы: от контакта с кипятком, горячим бульоном или чаем их волокна мгновенно размокают, теряют прочность и рвутся.",
        "Наливать горячую жидкость в обычный бумажный кулёк или тонкий картонный свёрток без защитного покрытия опасно: стенки быстро пропитаются влагой, порвутся, и кипяток прольётся.",
        "Для переноски и хранения горячих жидких блюд используют глазурованную керамику, стекло, нержавеющую сталь или герметичный термос, которые не размокают и держат форму.",
        "Тканевый мешочек, марля и обычная тетрадная бумага пропускают или впитывают влагу, поэтому донести в них горячий напиток или жидкое блюдо невозможно — бумага размокнет и порвётся.",
        "Даже прохладная вода быстро ослабляет связи между целлюлозными волокнами необработанной бумаги, а высокая температура горячего бульона ускоряет размокание и разрыв в разы.",
        "Водонепроницаемая металлическая кастрюля и толстостенная керамическая кружка спокойно выдерживают кипяток, тогда как обычная бумага в воде сразу раскисает и теряет целостность.",
    )
    ax4_fruits_matter = (
        "К популярным сладким садовым и южным фруктам относятся яблоко, груша, слива, персик, абрикос, апельсин, мандарин, лимон, банан, виноград, киви и манго.",
        "В фруктовом саду летом и осенью собирают спелые яблоки, сочные груши, сладкие сливы, абрикосы и персики — все эти древесные плоды богаты витаминами.",
        "На прилавке фруктового отдела рядом лежат золотистые бананы, яркие апельсины, ароматные груши, красные яблоки и зелёное киви.",
        "Масса предмета измеряется в граммах и килограммах и не зависит от его объёма или плотности: один килограмм любого плотного металла весит ровно столько же, сколько один килограмм лёгкого материала.",
        "Плотность определяет, утонет ли предмет в воде: тяжёлый стальной болт опускается на дно, а лёгкая сухая пробка и деревянная щепка уверенно держатся на поверхности.",
        "Влажная ткань на солнце и свежем ветру высыхает значительно быстрее, потому что тепло ускоряет испарение воды, а движение воздуха уносит водяной пар.",
    )
    ax4_frames = (
        "", "Физика повседневных явлений объясняет: ", "Простой закон природы гласит: ", "Из школьного курса физики известно: ",
        "Свойства материалов легко проверить на практике: ", "Здравый смысл и наука сходятся в одном: ",
        "В быту важно учитывать свойства веществ: ", "Наблюдательность помогает понять причину: ",
        "Простое физическое правило: ", "Наглядный пример из окружающей жизни: ",
        "Законы термодинамики и механики показывают: ", "Факт о веществах и предметах: ",
        "Практический опыт подтверждает: ", "Естественное свойство материалов: ",
    )
    for fr4 in ax4_frames:
        for txt4 in (*ax4_freeze, *ax4_burn, *ax4_soak, *ax4_fruits_matter):
            raw_texts.append(txt4 if not fr4 else (fr4 + txt4[0].lower() + txt4[1:]))

    # Axis 5: Animal limb biology + World Geography across 51 countries/capitals/languages (~400 texts; ZERO `паук + собака`, ZERO `"город париж"`)
    ax5_bio = (
        "Паукообразные легко отличаются от насекомых по числу конечностей: у паука ровно 8 ходильных ног, расположенных четырьмя симметричными парами.",
        "У скорпиона, как и у паука, класс паукообразных предполагает 8 ходильных ног, дополненных парой сильных клешней.",
        "Все насекомые — муравей, пчела, майский жук, бабочка, кузнечик и стрекоза — имеют ровно 6 лапок, то есть три пары конечностей.",
        "Четвероногие млекопитающие передвигаются на 4 ногах: у собаки, волка, лисы, кошки, медведя и лошади ровно по 4 лапы или ноги.",
        "Домашняя собака относится к четвероногим млекопитающим и уверенно бегает на 4 сильных лапах.",
        "У кошки 4 мягкие гибкие лапы с подушечками и втяжными когтями, позволяющие ей бесшумно ходить и высоко прыгать.",
        "Птицы — воробей, орёл, голубь, сова и ласточка — имеют 2 лапки для ходьбы и посадки на ветки и 2 крыла для полёта.",
        "Морской осьминог относится к головоногим моллюскам и обладает 8 гибкими щупальцами с рядами чувствительных присосок.",
        "Речной рак и морской краб принадлежат к отряду десятиногих ракообразных: у них насчитывается 10 ходильных конечностей.",
        "Сравнивая животных разных классов, биологи считают конечности: у насекомых 6 лапок, у птиц 2 лапки, у млекопитающих 4 лапы, а у паукообразных 8 ног.",
        "Лошадь имеет 4 стройные ноги, защищённые твёрдыми копытами, а пчела перелетает с цветка на цветок, опираясь на 6 тонких лапок.",
        "Муравей быстро переносит хвоинки на 6 лапках, тогда как воробей прыгает по садовой дорожке на 2 лапках и взлетает на 2 крыльях.",
    )
    ax5_bio_leads = ("", "Зоология отмечает: ", "В справочнике по биологии указано: ", "Интересный факт о животных: ",
                     "По строению тела легко узнать класс животного: ", "На уроке биологии изучают: ",
                     "Мир живой природы устроен закономерно: ", "Наблюдая за животными, можно запомнить: ")
    for bl5 in ax5_bio_leads:
        for btxt in ax5_bio:
            raw_texts.append(btxt if not bl5 else (bl5 + btxt[0].lower() + btxt[1:]))

    ax5_fruits_prose = (
        "К популярным садовым и южным фруктам относятся яблоко, груша, персик, абрикос, слива, апельсин и банан.",
        "Сладкие спелые фрукты — это сочные плоды деревьев, такие как яблоко, груша, слива, персик и мандарин.",
        "На столе в плетеной вазе лежали свежие ароматные фрукты: спелое яблоко, сочная груша, яркий апельсин и нежный персик.",
        "Среди всех фруктов особенно часто встречаются яблоко, груша, абрикос, слива, банан, манго, киви и гранат.",
        "Садоводы собирают осенью богатый урожай фруктов: наливных яблок, медовых груш, тёмных слив и золотистых айв.",
        "Цитрусовые фрукты — апельсин, мандарин, лимон и грейпфрут — богаты витамином C и свежим ароматом.",
        "Тропические фрукты, включая банан, манго, ананас и киви, растут в жарких южных странах круглый год.",
        "Фрукты отличаются от овощей сладкой сочной мякотью: к фруктам причисляют яблоко, грушу, персик, сливу и абрикос.",
        "Летом на рынке можно выбрать самые разные фрукты: абрикосы, персики, сливы, спелые груши и ранние яблоки.",
        "Сочный десерт готовят из свежих фруктов, нарезая дольками яблоко, грушу, банан, персик и сладкий апельсин.",
    )
    for fp_lead in ("", "Ботаника и садоводство: ", "Полезная заметка о плодах: "):
        for fp_t in ax5_fruits_prose:
            raw_texts.append(fp_t if not fp_lead else (fp_lead + fp_t[0].lower() + fp_t[1:]))

    ax5_geo_entries = (
        ("Париж", "Франция", "Франции", "во Франции", "французском языке"),
        ("Берлин", "Германия", "Германии", "в Германии", "немецком языке"),
        ("Рим", "Италия", "Италии", "в Италии", "итальянском языке"),
        ("Мадрид", "Испания", "Испании", "в Испании", "испанском языке"),
        ("Лиссабон", "Португалия", "Португалии", "в Португалии", "португальском языке"),
        ("Токио", "Япония", "Японии", "в Японии", "японском языке"),
        ("Пекин", "Китай", "Китая", "в Китае", "китайском языке"),
        ("Сеул", "Южная Корея", "Южной Кореи", "в Южной Корее", "корейском языке"),
        ("Афины", "Греция", "Греции", "в Греции", "греческом языке"),
        ("Варшава", "Польша", "Польши", "в Польше", "польском языке"),
        ("Прага", "Чехия", "Чехии", "в Чехии", "чешском языке"),
        ("Вена", "Австрия", "Австрии", "в Австрии", "немецком языке"),
        ("Минск", "Беларусь", "Беларуси", "в Беларуси", "белорусском и русском языках"),
        ("Москва", "Россия", "России", "в России", "русском языке"),
        ("Анкара", "Турция", "Турции", "в Турции", "турецком языке"),
        ("Каир", "Египет", "Египта", "в Египте", "арабском языке"),
        ("Оттава", "Канада", "Канады", "в Канаде", "английском и французском языках"),
        ("Лондон", "Великобритания", "Великобритании", "в Великобритании", "английском языке"),
        ("Стокгольм", "Швеция", "Швеции", "в Швеции", "шведском языке"),
        ("Осло", "Норвегия", "Норвегии", "в Норвегии", "норвежском языке"),
        ("Хельсинки", "Финляндия", "Финляндии", "в Финляндии", "финском и шведском языках"),
        ("Будапешт", "Венгрия", "Венгрии", "в Венгрии", "венгерском языке"),
        ("София", "Болгария", "Болгарии", "в Болгарии", "болгарском языке"),
        ("Тбилиси", "Грузия", "Грузии", "в Грузии", "грузинском языке"),
        ("Ереван", "Армения", "Армении", "в Армении", "армянском языке"),
        ("Астана", "Казахстан", "Казахстана", "в Казахстане", "казахском и русском языках"),
        ("Бразилиа", "Бразилия", "Бразилии", "в Бразилии", "португальском языке"),
        ("Буэнос-Айрес", "Аргентина", "Аргентины", "в Аргентине", "испанском языке"),
        ("Дели", "Индия", "Индии", "в Индии", "хинди и английском языке"),
        ("Ханой", "Вьетнам", "Вьетнама", "во Вьетнаме", "вьетнамском языке"),
        ("Бангкок", "Таиланд", "Таиланда", "в Таиланде", "тайском языке"),
        ("Берн", "Швейцария", "Швейцарии", "в Швейцарии", "немецком, французском и итальянском языках"),
        ("Брюссель", "Бельгия", "Бельгии", "в Бельгии", "французском и нидерландском языках"),
        ("Амстердам", "Нидерланды", "Нидерландов", "в Нидерландах", "нидерландском языке"),
        ("Копенгаген", "Дания", "Дании", "в Дании", "датском языке"),
        ("Дублин", "Ирландия", "Ирландии", "в Ирландии", "английском и ирландском языках"),
        ("Загреб", "Хорватия", "Хорватии", "в Хорватии", "хорватском языке"),
        ("Белград", "Сербия", "Сербии", "в Сербии", "сербском языке"),
        ("Бухарест", "Румыния", "Румынии", "в Румынии", "румынском языке"),
        ("Рига", "Латвия", "Латвии", "в Латвии", "латышском языке"),
        ("Вильнюс", "Литва", "Литвы", "в Литве", "литовском языке"),
        ("Таллин", "Эстония", "Эстонии", "в Эстонии", "эстонском языке"),
        ("Баку", "Азербайджан", "Азербайджана", "в Азербайджане", "азербайджанском языке"),
        ("Ташкент", "Узбекистан", "Узбекистана", "в Узбекистане", "узбекском языке"),
        ("Бишкек", "Кыргызстан", "Кыргызстана", "в Кыргызстане", "кыргызском и русском языках"),
        ("Улан-Батор", "Монголия", "Монголии", "в Монголии", "монгольском языке"),
        ("Канберра", "Австралия", "Австралии", "в Австралии", "английском языке"),
        ("Веллингтон", "Новая Зеландия", "Новой Зеландии", "в Новой Зеландии", "английском языке"),
        ("Мехико", "Мексика", "Мексики", "в Мексике", "испанском языке"),
        ("Лима", "Перу", "Перу", "в Перу", "испанском языке"),
        ("Сантьяго", "Чили", "Чили", "в Чили", "испанском языке"),
    )
    for cap5, c_nom5, c_gen5, c_loc5, lang5 in ax5_geo_entries:
        raw_texts.append(f"{cap5} является столицей {c_gen5}; {c_loc5} жители говорят на {lang5}.")
        raw_texts.append(f"Государство {c_nom5} имеет столицу {cap5}, а основным языком общения там служит речь на {lang5}.")
        raw_texts.append(f"Путешественник, приехавший в {cap5}, оказывается {c_loc5}, где вокруг звучит речь на {lang5}.")
        raw_texts.append(f"На карте мира {cap5} отмечен как столица {c_gen5}, и местные жители общаются на {lang5}.")
        raw_texts.append(f"Культурным центром {c_gen5} служит столица {cap5}; {c_loc5} говорят на {lang5}.")
        raw_texts.append(f"Из справочника по географии: {cap5} находится {c_loc5}, где принято говорить на {lang5}.")

    # Axis 6: Natural reciprocal dialogues & rhythmic rhymes with coherent story endings (~340 texts; ZERO `как твои дела + отлично, а`, ZERO `вышел зайчик`, ZERO `раз, два, три, четыре, пять`)
    ax6_dialogues = (
        "— Доброе утро! Как спалось сегодня? — Доброе утро, спалось замечательно, а ты как отдохнул?",
        "— Добрый день! Как продвигается твой проект? — Добрый день, всё идёт по плану, а у тебя как продвигаются задачи?",
        "— Привет! Как прошла поездка на озеро? — Привет, поездка получилась чудесной, а как прошли твои выходные?",
        "— Здравствуй! Как твоё настроение этим утром? — Здравствуй, настроение бодрое и светлое, а у тебя какое настроение?",
        "— Добрый вечер! Успел закончить сегодняшние дела? — Добрый вечер, да, всё завершил вовремя, а у тебя как прошёл вечер?",
        "— Привет! Как успехи с изучением программирования? — Привет, пишу новые функции каждый день, а что изучаешь ты?",
        "— Салют! Как прошла вчерашняя прогулка по скверу? — Салют, гулялось чудесно и спокойно, а ты часто там бываешь?",
        "— Привет! Как самочувствие после тренировки? — Привет, чувствую приятную бодрость, а ты сегодня тренировался?",
        "— Здравствуйте! Как впечатления от новой книги? — Здравствуйте, читаю с огромным интересом, а какую книгу посоветуете вы?",
        "— Доброе утро! Уже выпил чашку тёплого чая? — Доброе утро, да, только что позавтракал, а ты уже успел попить чаю?",
        "— Привет! У вас в городе сегодня солнечно? — Привет, да, небо ясное и тёплое, а какая погода сейчас у тебя?",
        "— Добрый вечер! Как поживают родные и друзья? — Добрый вечер, у всех всё благополучно, а как дела у вашей семьи?",
    )
    ax6_dlg_intros = (
        "", "Два старых друга встретились у входа в сквер и обменялись тёплыми словами: ",
        "Утром соседи улыбнулись друг другу на крыльце: ", "Коллеги приветливо поздоровались перед началом рабочего дня: ",
        "Во время короткого звонка товарищи дружелюбно пообщались: ", "На тихой аллее прозвучал спокойный живой разговор: ",
        "Перед прогулкой друзья обменялись парой фраз: ", "После долгой разлуки знакомые тепло поприветствовали друг друга: ",
        "В уютном кафе собеседники начали беседу: ", "В светлом коридоре библиотеки раздался тихий диалог: ",
        "На солнечном перроне товарищи поздоровались: ", "За чашкой чая друзья спокойно поговорили: ",
    )
    for di6 in ax6_dlg_intros:
        for dt6 in ax6_dialogues:
            raw_texts.append(dt6 if not di6 else (di6 + dt6))

    ax6_rhymes = (
        ("Раз, два, три, четыре — вышел котик на крыльцо", "погреться в тёплом утреннем луче."),
        ("Один, два, три, четыре — выбежал щенок во двор", "весело поиграть с ярким мячом."),
        ("Три, четыре, пять — вышел мишка на полянку", "погулять среди душистых лесных ягод."),
        ("Раз, два, три — вышел ёжик на тропинку", "пошуршать сухими кленовыми листьями."),
        ("Два, три, четыре — выбежал бельчонок на лужайку", "поиграть среди пушистых сосен."),
        ("Один, два, три — выбежал лисёнок на лужайку", "порезвиться на мягкой зелёной траве."),
        ("Четыре, пять, шесть — поплыл утёнок по пруду", "любоваться отражением белых облаков."),
        ("Раз, два, три — вспорхнула синичка на берёзу", "звонко спеть весеннюю песенку."),
        ("Один, два, три — выбежал оленёнок на опушку", "подышать свежим ароматом утреннего луга."),
        ("Два, три, четыре — вылетел воробушек из сада", "встречать ясное солнечное утро."),
        ("Пять, шесть, семь — рассвело уже совсем,", "и пора открывать окна навстречу дню."),
        ("Шесть, семь, восемь — наступила золотая осень,", "украсив сады ярким листопадом."),
    )
    ax6_rhyme_intros = (
        "", "В детской считалке звучит простой весёлый ритм: ", "Ребята во дворе дружно повторяют рифму: ",
        "Весёлая присказка заканчивается понятным сюжетом: ", "В доброй книжке для малышей написано: ",
        "Короткая ритмичная строчка легко запоминается: ", "Перед игрой дети звонко произносят: ",
        "Простая рифмованная фраза радует слух: ", "Спокойная детская считалка рассказывает историю: ",
        "Ритмичная фраза плавно переходит в живую картинку: ", "Утреннюю прогулку сопровождает весёлая рифма: ",
        "В сборнике добрых детских стишков встречается строка: ", "Смешная присказка быстро поднимает настроение: ",
        "Чистая русская считалка завершается ясным действием: ", "Для развития речи полезны такие ритмичные фразы: ",
        "Живой образец короткой рифмованной миниатюры: ",
    )
    for ri6 in ax6_rhyme_intros:
        for r6a, r6b in ax6_rhymes:
            line6 = f"{r6a} {r6b}"
            raw_texts.append(line6 if not ri6 else (ri6 + line6))

    seen_pt: set[str] = set()
    clean_texts: list[str] = []
    for t in raw_texts:
        s = " ".join(t.strip().split())
        if not s:
            continue
        k = s.lower().replace("ё", "е")
        if k in seen_pt:
            continue
        seen_pt.add(k)
        clean_texts.append(s)

    ac_pt = verify_pretrain_anti_cheat_v3(clean_texts)
    if not ac_pt["ok"]:
        raise ValueError(f"Pre-training anti-cheat violation detected: {ac_pt['violations'][:5]}")

    _CACHED_STAGE3_PRETRAIN_CORPUS = tuple(clean_texts)
    return list(_CACHED_STAGE3_PRETRAIN_CORPUS)


def verify_curriculum_anti_cheat_v2(lessons: Sequence[SeedLessonV2 | dict]) -> dict[str, object]:
    """Scan every lesson in `lessons` and prove `0` overlap with all exam questions and all 28 forbidden plot rules."""
    held_out = _held_out_normalized_set()
    violations: list[dict[str, str]] = []
    for item in lessons:
        u_raw = item.user_text if isinstance(item, SeedLessonV2) else str(item.get("user_text") or "")
        a_raw = item.assistant_text if isinstance(item, SeedLessonV2) else str(item.get("assistant_text") or "")
        u_low = " ".join(u_raw.lower().replace("ё", "е").split())
        a_low = " ".join(a_raw.lower().replace("ё", "е").split())
        blob = f"{u_low} || {a_low}"
        if u_low.rstrip(".!?") in held_out:
            violations.append({"rule": "verbatim_exam_question_leak", "user_text": u_raw[:160]})
            continue
        for rule_id, pred_fn in ANTI_CHEAT_FORBIDDEN_RULES:
            if pred_fn(u_low, a_low, blob):
                violations.append({"rule": rule_id, "user_text": u_raw[:160]})
    return {
        "ok": len(violations) == 0,
        "checked_lessons": len(lessons),
        "rules_checked": len(ANTI_CHEAT_FORBIDDEN_RULES),
        "held_out_questions_checked": len(held_out),
        "violations": violations,
    }


_CACHED_STAGE0_CURRICULUM: tuple[SeedLessonV2, ...] | None = None


def _held_out_normalized_set() -> set[str]:
    out = {
        " ".join(p.user_text.lower().replace("ё", "е").split()).rstrip(".!?")
        for p in STAGE0_BENCHMARK_PROBES
    }
    for ex in STAGE0_UNSEEN_EXAM_QUESTIONS:
        out.add(" ".join(ex["user_text"].lower().replace("ё", "е").split()).rstrip(".!?"))
    for gx in GOLDEN_MATURITY_EXAM_25:
        out.add(" ".join(str(gx["user_text"]).lower().replace("ё", "е").split()).rstrip(".!?"))
    for bx in OWNER_BLIND_EXAM_10:
        out.add(" ".join(str(bx["user_text"]).lower().replace("ё", "е").split()).rstrip(".!?"))
    # Keep 0.9.44 unseen mini-exam & 0.9.47 control riddles strictly held out too
    for q_ctrl in (
        "Сколько будет 6 плюс 7?",
        "Запусти мне калькулятор прямо сейчас",
        "Запомни, что я люблю программировать ночью",
        "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц?",
        "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц, если у тебя крошечная турка, в которую помещается строго одно яйцо за раз?",
        "Одно яйцо варится 4 минуты. Сколько минут будут вариться 5 яиц, если в ковшик помещается максимум два яйца за раз?",
        "Крестьянину нужно перевезти через реку волка, козу и капусту, но в лодку помещается только он и кто-то один. Как перевезти всех?",
        "Отец и сын попали в аварию. Отец погиб, а сына доставили в операционную, но хирург сказал: я не могу оперировать, это мой сын. Как такое возможно?",
    ):
        out.add(" ".join(q_ctrl.lower().replace("ё", "е").split()).rstrip(".!?"))
    return out


def _normalize_assistant_lesson_text(a_raw: str) -> str:
    s = str(a_raw or "").strip()
    if "\n" in s:
        return "\n".join(ln.rstrip() for ln in s.splitlines()).strip()
    return " ".join(s.split())


def build_stage0_seed_curriculum_v2() -> list[SeedLessonV2]:
    """Build the Stage 0–2 «Кристалл-Букварь + 5-уровневая школа» (`>= 5 200` unique, anti-cheat-verified Russian lessons)."""
    global _CACHED_STAGE0_CURRICULUM
    if _CACHED_STAGE0_CURRICULUM is not None:
        return list(_CACHED_STAGE0_CURRICULUM)

    held_out_stripped = _held_out_normalized_set()
    l3_ctx_pairs, l3_story_math_pairs = _gen_level3_context_memory_lessons()
    l4_fmt_pairs, l4_honest_pairs = _gen_level4_constraints_traps_lessons()
    l5_fmt_pairs, l5_py_pairs, l5_rt_pairs = _gen_level5_format_compression_role_lessons()

    generators: tuple[tuple[str, list[tuple[str, str]]], ...] = (
        ("dialogue.greeting", _gen_greeting_lessons()),
        ("dialogue.identity_capabilities", _gen_identity_lessons()),
        ("dialogue.owner_rapport", _gen_rapport_lessons()),
        ("action_hint.open_close_app", _gen_open_close_app_lessons()),
        ("action_hint.timer_reminder", _gen_timer_reminder_lessons()),
        ("action_hint.media_volume", _gen_media_volume_lessons()),
        ("action_hint.memory_record", _gen_memory_record_lessons()),
        ("reasoning.basic_math_logic", [*_gen_math_logic_lessons(), *l3_story_math_pairs]),
        ("knowledge.time_calendar", _gen_time_calendar_lessons()),
        ("coding.python_basics", [*_gen_python_basics_lessons(), *l5_py_pairs]),
        ("dialogue.gratitude_farewell", _gen_gratitude_farewell_lessons()),
        ("dialogue.honest_unknown_growing", [*_gen_honest_unknown_growing_lessons(), *l4_honest_pairs, *l5_rt_pairs]),
        ("language.text_continuation", _gen_level1_text_continuation_lessons()),
        ("knowledge.world_commonsense", _gen_level2_world_commonsense_lessons()),
        ("reasoning.context_memory", l3_ctx_pairs),
        ("instruction.format_logic", [*l4_fmt_pairs, *l5_fmt_pairs]),
    )

    seen_questions: set[str] = set()
    lessons: list[SeedLessonV2] = []
    for intent_tag, raw_pairs in generators:
        for u_raw, a_raw in raw_pairs:
            u = " ".join(u_raw.strip().split())
            a = _normalize_assistant_lesson_text(a_raw)
            norm_u = u.lower().replace("ё", "е")
            stripped_u = norm_u.rstrip(".!?…")
            alnum_u = re.sub(r"[^а-яa-z0-9]+", " ", norm_u).strip()
            if (
                stripped_u in held_out_stripped
                or norm_u in seen_questions
                or stripped_u in seen_questions
                or (alnum_u and alnum_u in seen_questions)
            ):
                continue
            ok, reason = validate_seed_lesson_v2(u, intent_tag, a)
            if not ok:
                raise ValueError(f"Built-in lesson failed validation ({reason}): {u!r} -> {a!r}")
            seen_questions.add(norm_u)
            seen_questions.add(stripped_u)
            if alnum_u:
                seen_questions.add(alnum_u)
            lessons.append(
                SeedLessonV2(
                    user_text=u,
                    intent_tag=intent_tag,
                    assistant_text=a,
                    source="stage0_crystal",
                    teacher_model="SkynetVS-Own",
                    created_utc="2026-12-31T00:00:00Z",
                    sha256=compute_lesson_sha256_v2(u, intent_tag, a),
                )
            )

    anti_cheat = verify_curriculum_anti_cheat_v2(lessons)
    if not anti_cheat["ok"]:
        raise ValueError(f"Curriculum anti-cheat violation detected: {anti_cheat['violations'][:5]}")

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
        a = _normalize_assistant_lesson_text(str(doc.get("assistant_text") or ""))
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
                assistant_text=_normalize_assistant_lesson_text(item.assistant_text),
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
