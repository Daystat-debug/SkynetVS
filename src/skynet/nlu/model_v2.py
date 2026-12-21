"""Portable stdlib inference & deterministic Slot Binding Gate for sv-nlu-v2.

Zero runtime dependencies on sklearn/numpy/pickle.
- Hybrid feature extraction: word unigrams + word bigrams + Russian morphological
  pseudo-stems + char_wb (3..5).
- Lazy thread-safe loading of `weights_v2.json` (< 2.5 ms CPU inference per phrase).
- Strict acceptance gate: label != OUT_OF_DOMAIN, prob >= 0.65, margin >= 0.25,
  explicit anchor & polarity compatibility, mandatory Level-2 anchors, and
  deterministic slot extraction (never invents default arguments).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .morphology import CanonicalCommand


MIN_CONFIDENCE = 0.65
MIN_MARGIN = 0.25

_TOKEN_RE = re.compile(r"[а-яa-z0-9]+")
_CYR_WORD_RE = re.compile(r"^[а-я]+$")

# Ordered longest-first Russian light suffix list for morphological pseudo-stemming.
_RU_SUFFIXES: tuple[str, ...] = (
    "иваться", "ываться", "оваться", "еваться",
    "аться", "яться", "иться", "еться", "уться",
    "ивать", "ывать", "овать", "евать",
    "айте", "яйте", "ите", "ете", "ешь", "ишь",
    "ать", "ять", "ить", "еть", "уть", "ют", "ут", "ат", "ят",
    "ами", "ями", "ого", "его", "ому", "ему", "ыми", "ими",
    "ою", "ею", "ия", "ие", "ий", "ой", "ей", "ый", "ая", "яя", "ое", "ее", "ые",
    "ов", "ев", "ам", "ям", "ах", "ях", "ом", "ем", "ую", "юю",
    "ай", "яй", "ся", "сь", "ал", "ил", "ел", "ул", "ет", "ит", "ем", "им",
    "а", "я", "у", "ю", "ы", "и", "е", "о", "ь",
)


def ru_pseudo_stem(word: str) -> str:
    """Deterministic light Russian pseudo-stemmer (keeps root >= 3 chars)."""
    if len(word) < 4 or not _CYR_WORD_RE.match(word):
        return word
    for suf in _RU_SUFFIXES:
        if word.endswith(suf) and (len(word) - len(suf)) >= 3:
            return word[:-len(suf)]
    return word


def extract_features_v2(text: str) -> list[str]:
    """Extract deterministic hybrid features (word 1..2, RU stems, char_wb 3..5).

    Imported by both `ops/fit_v2.py` (training) and `NLUv2Classifier` (runtime)
    to guarantee exact feature parity (export_max_abs_error < 1e-5).
    """
    norm = str(text or "").lower().replace("ё", "е")
    words = _TOKEN_RE.findall(norm)
    if not words:
        return []
    feats: list[str] = []
    # 1. Word unigrams + Russian pseudo-stems + char_wb (3..5)
    for w in words:
        feats.append("w:" + w)
        if len(w) >= 4 and _CYR_WORD_RE.match(w):
            stem = ru_pseudo_stem(w)
            if stem != w:
                feats.append("s:" + stem)
        wb = " " + w + " "
        wlen = len(wb)
        for n in (3, 4, 5):
            if n > wlen:
                break
            limit = wlen - n + 1
            for i in range(limit):
                feats.append("c:" + wb[i:i + n])
    # 2. Word bigrams
    for i in range(len(words) - 1):
        feats.append("b:" + words[i] + "_" + words[i + 1])
    return feats


@dataclass(frozen=True)
class ModelPrediction:
    label: str
    prob: float
    second_label: str
    second_prob: float
    margin: float
    ranking: tuple[tuple[str, float], ...]


class NLUv2Classifier:
    """Pure-stdlib calibrated LinearSVC inference engine (`format == "sv-nlu-v2"`)."""

    def __init__(self, data: bytes | str | Path) -> None:
        if isinstance(data, Path):
            raw = data.read_bytes()
        elif isinstance(data, str):
            raw = data.encode("utf-8")
        else:
            raw = data
        doc = json.loads(raw.decode("utf-8"))
        if doc.get("format") != "sv-nlu-v2":
            raise ValueError("Invalid sv-nlu-v2 model format")
        self.labels: list[str] = list(doc["classes"])
        self.num_classes: int = len(self.labels)
        self.num_folds: int = len(doc["folds"])
        if self.num_classes < 2 or self.num_folds < 1:
            raise ValueError("Invalid sv-nlu-v2 classes/folds")

        self.features: dict[str, tuple[int, float]] = {
            name: (idx, float(idf))
            for idx, (name, idf) in enumerate(doc["features"])
        }
        num_feats = len(self.features)

        # Build fast feature-major inverted index for < 1 ms CPU inference!
        # For each fold: biases/scales/shifts arrays + per-feature list of (cls_idx, weight).
        self._biases: list[list[float]] = []
        self._scales: list[list[float]] = []
        self._shifts: list[list[float]] = []
        feat_index: list[list[tuple[int, float]]] = [[] for _ in range(num_feats)]
        n_cls = self.num_classes

        for f_idx, fold in enumerate(doc["folds"]):
            if len(fold) != n_cls:
                raise ValueError("Fold class count mismatch")
            b_arr: list[float] = []
            a_arr: list[float] = []
            c_arr: list[float] = []
            base_slot = f_idx * n_cls
            for c_idx, cls_row in enumerate(fold):
                bias, scale, shift, sparse_w = cls_row
                b_arr.append(float(bias))
                a_arr.append(float(scale))
                c_arr.append(float(shift))
                slot = base_slot + c_idx
                for fi, wt in sparse_w:
                    feat_index[int(fi)].append((slot, float(wt)))
            self._biases.append(b_arr)
            self._scales.append(a_arr)
            self._shifts.append(c_arr)

        self._feat_index: tuple[tuple[tuple[int, float], ...], ...] = tuple(
            tuple(row) for row in feat_index
        )
        self._total_slots: int = self.num_folds * n_cls

    def rank(self, text: str) -> list[tuple[str, float]]:
        feats = extract_features_v2(text)
        if not feats:
            return []
        fmap = self.features
        x: list[tuple[int, float]] = []
        sq_sum = 0.0
        for g, cnt in Counter(feats).items():
            entry = fmap.get(g)
            if entry is not None:
                fi, idf = entry
                val = cnt * idf
                x.append((fi, val))
                sq_sum += val * val
        if sq_sum <= 0.0:
            return []
        inv_norm = 1.0 / math.sqrt(sq_sum)

        dots = [0.0] * self._total_slots
        f_idx_tbl = self._feat_index
        for fi, val in x:
            v = val * inv_norm
            for slot, wt in f_idx_tbl[fi]:
                dots[slot] += wt * v

        n_cls = self.num_classes
        n_folds = self.num_folds
        y = [0.0] * n_cls
        exp_fn = math.exp
        for f_idx in range(n_folds):
            base = f_idx * n_cls
            biases = self._biases[f_idx]
            scales = self._scales[f_idx]
            shifts = self._shifts[f_idx]
            probs = [0.0] * n_cls
            total = 0.0
            for c_idx in range(n_cls):
                decision = biases[c_idx] + dots[base + c_idx]
                z = scales[c_idx] * decision + shifts[c_idx]
                p = 1.0 / (1.0 + exp_fn(700.0 if z > 700.0 else (-700.0 if z < -700.0 else z)))
                probs[c_idx] = p
                total += p
            if total > 0.0:
                inv_tot = 1.0 / (total * n_folds)
                for c_idx in range(n_cls):
                    y[c_idx] += probs[c_idx] * inv_tot

        ranked = list(zip(self.labels, y))
        ranked.sort(key=lambda pair: -pair[1])
        return ranked

    def predict(self, text: str) -> ModelPrediction | None:
        ranked = self.rank(text)
        if len(ranked) < 2:
            return None
        lbl1, p1 = ranked[0]
        lbl2, p2 = ranked[1]
        return ModelPrediction(
            label=lbl1,
            prob=p1,
            second_label=lbl2,
            second_prob=p2,
            margin=p1 - p2,
            ranking=tuple(ranked[:5]),
        )


_MODEL_LOCK = threading.Lock()
_CACHED_MODEL: NLUv2Classifier | None = None
_MODEL_LOAD_ATTEMPTED = False


def get_nlu_v2_model() -> NLUv2Classifier | None:
    """Lazy, thread-safe loader for `src/skynet/nlu/weights_v2.json`."""
    global _CACHED_MODEL, _MODEL_LOAD_ATTEMPTED
    if _MODEL_LOAD_ATTEMPTED:
        return _CACHED_MODEL
    with _MODEL_LOCK:
        if _MODEL_LOAD_ATTEMPTED:
            return _CACHED_MODEL
        _MODEL_LOAD_ATTEMPTED = True
        wpath = Path(__file__).with_name("weights_v2.json")
        if wpath.is_file():
            try:
                _CACHED_MODEL = NLUv2Classifier(wpath)
            except Exception:
                _CACHED_MODEL = None
        return _CACHED_MODEL


def reload_nlu_v2_model() -> NLUv2Classifier | None:
    """Reset lazy cache (useful after training or in tests)."""
    global _CACHED_MODEL, _MODEL_LOAD_ATTEMPTED
    with _MODEL_LOCK:
        _CACHED_MODEL = None
        _MODEL_LOAD_ATTEMPTED = False
    return get_nlu_v2_model()


# ---------------------------------------------------------------------------
# Anchor, Polarity & Deterministic Slot Binding Gate
# ---------------------------------------------------------------------------

_WEATHER_FORBID_GATE_RE = re.compile(
    r"\b(?:завтра|послезавтра|вчера|позавчера|недел\w*|выходн\w*|месяц\w*|"
    r"понедельник\w*|вторник\w*|сред[уа]\w*|четверг\w*|пятниц\w*|суббот\w*|воскресен\w*)\b",
    re.I,
)
_DATE_FORBID_GATE_RE = re.compile(r"\b(?:завтра|послезавтра|вчера|позавчера)\b", re.I)

# Polarity / anchor checks per class (all patterns tested on normalized lowercase `ё->е` text)
_CLASS_MUST_MATCH: dict[str, tuple[re.Pattern[str], ...]] = {
    # Level-2 destructive / critical skills: STRICT dual anchors (verb + object)!
    "EMPTY_RECYCLE_BIN": (
        re.compile(r"\b(?:корзин\w*|мусор\w*)\b", re.I),
        re.compile(r"\b(?:очист\w*|почист\w*|освобод\w*|выкин\w*|удал\w*|убер\w*|убра\w*|вытрях\w*|сброс\w*|вымет\w*|опустош\w*)\b", re.I),
    ),
    "LOCK_SCREEN": (
        re.compile(r"\b(?:экран\w*|комп\w*|пк|сеанс\w*|винд\w*|windows|систем\w*|рабоч\w*|ноут\w*)\b", re.I),
        re.compile(r"\b(?:блок\w*|заблок\w*|залоч\w*|локн\w*|запр\w*|запер\w*|замоч\w*|парол\w*)\b", re.I),
    ),
    "CLOSE_ACTIVE_WINDOW": (
        re.compile(r"\b(?:окн\w*|приложен\w*|программ\w*|текущ\w*|активн\w*|эт[оу]\w*|передн\w*)\b", re.I),
        re.compile(r"\b(?:закр\w*|выкл\w*|выруб\w*|убер\w*|убра\w*|захлоп\w*|прикр\w*|заверш\w*|грохн\w*)\b", re.I),
    ),
    "CLOSE_APP": (
        re.compile(r"\b(?:закр\w*|выкл\w*|выруб\w*|убер\w*|убра\w*|захлоп\w*|прикр\w*|заверш\w*|останов\w*|грохн\w*)\b", re.I),
    ),
    "RESTART_SKYNETVS": (
        re.compile(r"\b(?:скайнет\w*|помощник\w*|ассистент\w*|себ\w*|программ\w*|приложен\w*)\b", re.I),
        re.compile(r"\b(?:перезап\w*|перезагр\w*|рестарт\w*|ребут\w*)\b", re.I),
    ),
    "EXIT_SKYNETVS": (
        re.compile(r"\b(?:скайнет\w*|помощник\w*|ассистент\w*|работ\w*|себ\w*|программ\w*|приложен\w*|дежурств\w*)\b", re.I),
        re.compile(r"\b(?:выйд\w*|выход\w*|закр\w*|выкл\w*|заверш\w*|откл\w*|выруб\w*|спать|вырубай\w*)\b", re.I),
    ),
    # Polarity-sensitive & domain-anchored skills
    "AUDIO_OUTPUT_HEADPHONES": (re.compile(r"\b(?:наушник\w*|уш[иа]\w*|гарнитур\w*|headphone\w*)\b", re.I),),
    "AUDIO_OUTPUT_SPEAKERS": (re.compile(r"\b(?:колонк\w*|динамик\w*|саундбар\w*|speaker\w*)\b", re.I),),
    "AUDIO_OUTPUT_TOGGLE": (
        re.compile(r"\b(?:выход\w*|вывод\w*|аудио\w*|звук\w*|устройств\w*)\b", re.I),
        re.compile(r"\b(?:переключ\w*|смен\w*|поменя\w*|перекин\w*|друг\w*)\b", re.I),
    ),
    "MUTE": (re.compile(r"\b(?:звук\w*|громк\w*|беззвуч\w*|тишин\w*|мьют\w*|mute|выруб\w*|заглуш\w*|выкл\w*|откл\w*|заткн\w*)\b", re.I),),
    "UNMUTE": (re.compile(r"\b(?:звук\w*|громк\w*|анмьют\w*|unmute|верн\w*|вкл\w*|восстанов\w*)\b", re.I),),
    "WEATHER": (re.compile(r"\b(?:погод\w*|градус\w*|температур\w*|улиц\w*|окн\w*|дожд\w*|снег\w*|холодн\w*|жарк\w*|тепл\w*|прогноз\w*|метео\w*)\b", re.I),),
    "CLOCK_TIME": (
        re.compile(r"\b(?:врем\w*|час\w*|тика\w*|минут\w*)\b", re.I),
        re.compile(r"\b(?:что|че|сколько|который|какой|какое|глянь|посмотр\w*|скаж\w*|подскаж\w*|назов\w*|узна\w*|покаж\w*|натика\w*|стукн\w*|часах|текущ\w*|точн\w*)\b", re.I),
    ),
    "CLOCK_DATE": (re.compile(r"\b(?:дат\w*|числ\w*|ден\w*|календар\w*|недел\w*)\b", re.I),),
    "VOICE_UPDATE_CHECK": (re.compile(r"\b(?:обнов\w*|апдейт\w*|верси\w*|патч\w*|свеж\w*|нов\w*|релиз\w*|сборк\w*)\b", re.I),),
    "MUSIC_PAUSE": (re.compile(r"\b(?:плеер\w*|музык\w*|музон\w*|трек\w*|песн\w*|композиц\w*|пауз\w*|играт\w*|воспроизв\w*|проигрыв\w*|стопан\w*|запауз\w*|тормоз\w*|притормоз\w*|придерж\w*|попридерж\w*)\b", re.I),),
    "OPEN_FOLDER_SCREENSHOTS": (
        re.compile(r"\b(?:скрин\w*|снимк\w*|снимок\w*)\b", re.I),
        re.compile(r"\b(?:откр\w*|покаж\w*|где|зайд\w*|перейд\w*|заглян\w*|посмотр\w*|вывед\w*)\b", re.I),
    ),
    "OPEN_FOLDER_RECORDINGS": (
        re.compile(r"\b(?:запис\w*)\b", re.I),
        re.compile(r"\b(?:откр\w*|покаж\w*|где|зайд\w*|перейд\w*|заглян\w*|посмотр\w*|вывед\w*)\b", re.I),
    ),
    "SCREENSHOT": (re.compile(r"\b(?:скрин\w*|сним\w*|щелк\w*|фот\w*|сфот\w*|запечатл\w*|картинк\w*|захват\w*|зафиксир\w*)\b", re.I),),
    "TIMER_STATUS": (re.compile(r"\b(?:таймер\w*|остал\w*|тика\w*|обратн\w*)\b", re.I),),
    "CANCEL_TIMER": (re.compile(r"\b(?:таймер\w*)\b", re.I),),
    "LIST_REMINDERS": (re.compile(r"\b(?:напоминан\w*|дел[ао]\w*|задач\w*|список\w*|план\w*)\b", re.I),),
    "OPEN_TASK_MANAGER": (re.compile(r"\b(?:диспетчер\w*|процесс\w*|задач\w*|taskmgr)\b", re.I),),
    "SHOW_IP": (re.compile(r"\b(?:ip|айпи|адрес\w*|сетев\w*)\b", re.I),),
    "DICTATION_MODE_ON": (re.compile(r"\b(?:диктов\w*|дикту\w*|надикт\w*)\b", re.I),),
    "DICTATION_MODE_OFF": (re.compile(r"\b(?:диктов\w*|дикту\w*)\b", re.I),),
    "ACTIVE_WINDOW_INFO": (re.compile(r"\b(?:окн\w*|приложен\w*|программ\w*|открыт\w*|активн\w*|фокус\w*|передн\w*)\b", re.I),),
    "SYSTEM_STATUS": (re.compile(r"\b(?:систем\w*|статус\w*|состоян\w*|диагностик\w*|здоров\w*|сервис\w*|ресурс\w*|озу|памят\w*)\b", re.I),),
}

_CLASS_FORBID: dict[str, re.Pattern[str]] = {
    "VOLUME_UP": re.compile(
        r"\b(?:потиш\w*|тише|убав\w*|уменьш\w*|сниз\w*|пониз\w*|приглуш\w*|орет|орешь|слишком\s+громко|бьет\s+по\s+ушам|выкл\w*|выруб\w*|заглуш\w*)\b",
        re.I,
    ),
    "VOLUME_DOWN": re.compile(
        r"\b(?:погромч\w*|громче|прибав\w*|увелич\w*|добав\w*|подним\w*|плохо\s+слышно|еле\s+слышно|ничего\s+не\s+слышно|тихо\s+слишком)\b",
        re.I,
    ),
    "MUTE": re.compile(r"\b(?:вкл\w*|верн\w*|восстанов\w*|разблок\w*|анмьют\w*|unmute|громч\w*|прибав\w*)\b", re.I),
    "UNMUTE": re.compile(r"\b(?:выкл\w*|откл\w*|выруб\w*|заглуш\w*|убер\w*|убра\w*|без\s+звук\w*|тишин\w*|мьют\w*)\b", re.I),
    "AUDIO_OUTPUT_HEADPHONES": re.compile(r"\b(?:колонк\w*|динамик\w*|саундбар\w*)\b", re.I),
    "AUDIO_OUTPUT_SPEAKERS": re.compile(r"\b(?:наушник\w*|уш[иа]\w*|гарнитур\w*)\b", re.I),
    "MUSIC_PLAY": re.compile(r"\b(?:пауз\w*|стоп\w*|останов\w*|притормоз\w*|тормоз\w*|выкл\w*|откл\w*|выруб\w*|хватит|замолч\w*)\b", re.I),
    "MUSIC_PAUSE": re.compile(r"\b(?:следующ\w*|предыдущ\w*|прошл\w*|заново|сначала|перемот\w*)\b", re.I),
    "MUSIC_NEXT": re.compile(r"\b(?:предыдущ\w*|прошл\w*|назад|верн\w*|заново|сначала)\b", re.I),
    "MUSIC_PREV": re.compile(r"\b(?:следующ\w*|дальше|скип\w*|пропуст\w*|вперед)\b", re.I),
    "DICTATION_MODE_ON": re.compile(r"\b(?:выкл\w*|откл\w*|останов\w*|законч\w*|заверш\w*|выйд\w*|хватит|стоп\w*)\b", re.I),
    "DICTATION_MODE_OFF": re.compile(r"\b(?:вкл\w*|запуст\w*|начн\w*|начина\w*|активир\w*)\b", re.I),
    "WEATHER": _WEATHER_FORBID_GATE_RE,
    "CLOCK_DATE": _DATE_FORBID_GATE_RE,
    "LIST_REMINDERS": re.compile(r"\b(?:запиш\w*|записыв\w*|сохран\w*|созда\w*|добав\w*|постав\w*)\b", re.I),
}

# Static canonical templates for non-slot skills
_STATIC_CANONICAL_INTENT: dict[str, str] = {
    "MUSIC_PLAY": "включи музыку",
    "MUSIC_PAUSE": "поставь музыку на паузу",
    "MUSIC_NEXT": "следующий трек",
    "MUSIC_PREV": "предыдущий трек",
    "MUSIC_RESTART": "трек сначала",
    "VOLUME_UP": "громче",
    "VOLUME_DOWN": "тише",
    "MUTE": "выключи звук",
    "UNMUTE": "включи звук",
    "AUDIO_OUTPUT_HEADPHONES": "переключи на наушники",
    "AUDIO_OUTPUT_SPEAKERS": "переключи на колонки",
    "AUDIO_OUTPUT_TOGGLE": "переключи звук",
    "TIMER_STATUS": "статус таймера",
    "CANCEL_TIMER": "отмени таймер",
    "LIST_REMINDERS": "список напоминаний",
    "SCREENSHOT": "сделай скриншот",
    "ACTIVE_WINDOW_INFO": "какое окно активно",
    "SYSTEM_STATUS": "состояние системы",
    "GREET": "привет",
    "DICTATION_MODE_ON": "включи диктовку",
    "DICTATION_MODE_OFF": "выключи диктовку",
    "OPEN_TASK_MANAGER": "открой диспетчер задач",
    "CLOSE_ACTIVE_WINDOW": "закрой активное окно",
    "EMPTY_RECYCLE_BIN": "очисти корзину",
    "LOCK_SCREEN": "заблокируй экран",
    "RESTART_SKYNETVS": "перезапусти скайнет",
    "EXIT_SKYNETVS": "закрой скайнет",
}

_STATIC_CANONICAL_SHELL: dict[str, tuple[str, str, str]] = {
    "CLOCK_TIME": ("который час", "clock", "time"),
    "CLOCK_DATE": ("какая сегодня дата", "clock", "date"),
    "VOICE_UPDATE_CHECK": ("проверь обновления", "update_check", "update_check"),
    "OPEN_FOLDER_SCREENSHOTS": ("открой папку снимков", "folder", "screenshots"),
    "OPEN_FOLDER_RECORDINGS": ("открой папку записей", "folder", "recordings"),
}

_SLOT_WEATHER_CITY_RE = re.compile(
    r"\b(?:в|во)\s+(?P<city>[а-яa-z-]{2,32}(?:\s+[а-яa-z-]{2,20})?)(?:\s*$|\s+(?:сейчас|сегодня)\b)",
    re.I,
)
_SLOT_TIMER_SPAN_RE = re.compile(
    r"(?P<span>"
    r"полтора\s+часа|(?:один\s+)?час\s+с\s+половиной|"
    r"полторы\s+минуты|(?:одн[ау]\s+)?минут[ау]\s+с\s+половиной|"
    r"четверть\s+часа|пол\s*час(?:а|ика)|пол\s*минут(?:ы|ки)|"
    r"пар[уа]\s+(?:часов|часиков|минут(?:ок)?|секунд(?:очек)?)|"
    r"(?:одн[ау]\s+)?минут(?:ку|очку)|(?:одн[ау]\s+)?секундочку|"
    r"(?:\d+|один|одну|одна|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|"
    r"одиннадцать|двенадцать|пятнадцать|двадцать|тридцать|сорок|сорок\s+пять|пятьдесят)\s+"
    r"(?:час(?:а|ов|ик|иков)?|минут(?:у|ы|ку|ки|ок)?|секунд(?:у|ы|очку|очки)?)"
    r")",
    re.I,
)
_SLOT_VOL_NUM_RE = re.compile(r"\b(\d{1,3})\s*(?:%|процент(?:а|ов)?)?\b", re.I)


_BARE_INCOMPLETE_WORDS: frozenset[str] = frozenset({
    "открой", "закрой", "включи", "выключи", "поставь", "установи", "сделай",
    "переключи", "найди", "напомни", "удали", "почисти", "запусти", "останови",
    "покажи", "проверь", "обнови", "заблокируй", "перезапусти", "напиши",
})
_DANGLING_PREP_RE = re.compile(r"(?:^|\s)(?:в|во|на|через|до|после|из|к|с|о|об|про)$", re.I)


def _anchors_ok(label: str, clause: str) -> bool:
    clean_words = _TOKEN_RE.findall(clause.lower().replace("ё", "е"))
    if not clean_words:
        return False
    if len(clean_words) == 1 and clean_words[0] in _BARE_INCOMPLETE_WORDS:
        return False
    if label == "WEATHER" and _DANGLING_PREP_RE.search(clause.strip()):
        return False
    if label == "VOICE_UPDATE_CHECK" and len(clean_words) == 1 and clean_words[0] != "обновись":
        return False
    forbid = _CLASS_FORBID.get(label)
    if forbid is not None and forbid.search(clause):
        return False
    must = _CLASS_MUST_MATCH.get(label)
    if must:
        for rx in must:
            if not rx.search(clause):
                return False
    return True


def _extract_app_slot(clause: str, is_open: bool) -> tuple[str, str, str] | None:
    """Deterministically bind an app/game from classic entities.json or App Atlas / PCAppIndex.

    Returns `(canonical_text, skill, value)` or None if NO known app is explicitly present.
    """
    from .. import targets as skynet_targets
    from .app_atlas import resolve_app_alias
    from .morphology import _APP_GENITIVE_MAP

    words = _TOKEN_RE.findall(clause.lower().replace("ё", "е"))
    if not words:
        return None
    verb = "открой" if is_open else "закрой"
    skill = "OPEN_APP" if is_open else "CLOSE_APP"

    # Try longest contiguous n-grams (4 down to 1 words) to prefer multi-word names like «лигу легенд»
    for n in (4, 3, 2, 1):
        if len(words) < n:
            continue
        for i in range(len(words) - n + 1):
            span = " ".join(words[i:i + n])
            # 1. Classic colloquial alias map
            classic = _APP_GENITIVE_MAP.get(span)
            if classic:
                if classic == "диспетчер задач":
                    if is_open:
                        return ("открой диспетчер задач", "OPEN_TASK_MANAGER", "")
                    continue
                cand = f"{verb} {classic}"
                req = skynet_targets.request(cand)
                if req is not None and req.skill == skill:
                    return (cand, skill, req.value)
            # 2. Classic entities.json APP targets
            cand = f"{verb} {span}"
            req = skynet_targets.request(cand)
            if req is not None and req.skill == skill:
                return (cand, skill, req.value)
            # 3. Built-in Atlas + live PCAppIndex
            res = resolve_app_alias(span)
            if res is not None:
                return (f"{verb} приложение dyn:{res.key}", skill, f"dyn:{res.key}")
    return None


_CHAIN_MARKER_IN_SINGLE_RE = re.compile(
    r"(?:;|\b(?:затем|потом|а\s+также|после\s+этого|после\s+чего|и\s+наконец)\b)",
    re.I,
)


def classify_and_bind_v2(
    raw_body: str,
    raw_clause: str,
    stripped_clause: str,
    *,
    now: float | None = None,
    was_healed: bool = False,
) -> "CanonicalCommand | None":
    """Run sv-nlu-v2 classifier + anchor/polarity check + deterministic Slot Binding Gate."""
    if not stripped_clause or len(stripped_clause) > 120:
        return None
    if _CHAIN_MARKER_IN_SINGLE_RE.search(stripped_clause):
        return None
    if len(stripped_clause.split()) > 10:
        return None
    from .. import temporal as skynet_temporal
    from ..kernel.language import parse as kparse
    from .morphology import (
        CanonicalCommand,
        _expand_duration_span,
        _shell_cmd,
        _verify_intent,
    )

    model = get_nlu_v2_model()
    if model is None:
        return None

    pred = model.predict(stripped_clause)
    if pred is None:
        return None
    if pred.label == "OUT_OF_DOMAIN":
        return None
    if pred.prob < MIN_CONFIDENCE or pred.margin < MIN_MARGIN:
        return None

    label = pred.label
    # Check anchors/polarity against BOTH raw_clause (catches forbidden future words!) and stripped_clause
    if not _anchors_ok(label, raw_clause) or not _anchors_ok(label, stripped_clause):
        return None

    # 1. Static shell routes
    if label in _STATIC_CANONICAL_SHELL:
        canon_txt, skind, starget = _STATIC_CANONICAL_SHELL[label]
        base = _shell_cmd(
            raw_body,
            canon_txt,
            skind,
            starget,
            transformed=True,
            healed=was_healed,
            reason="nlu_v2_model",
        )
        return CanonicalCommand(
            raw_text=base.raw_text,
            canonical_text=base.canonical_text,
            kind=base.kind,
            skill=base.skill,
            value=base.value,
            shell_kind=base.shell_kind,
            shell_target=base.shell_target,
            transformed=True,
            healed=was_healed,
            reason="nlu_v2_model",
            model_label=label,
            model_conf=round(pred.prob, 4),
            model_margin=round(pred.margin, 4),
        )

    # 2. Static non-slot intents
    if label in _STATIC_CANONICAL_INTENT:
        canon_txt = _STATIC_CANONICAL_INTENT[label]
        cmd = _verify_intent(
            raw_body,
            canon_txt,
            now=now,
            transformed=True,
            healed=was_healed,
            reason="nlu_v2_model",
        )
        if cmd is not None and cmd.skill == label:
            return CanonicalCommand(
                raw_text=cmd.raw_text,
                canonical_text=cmd.canonical_text,
                kind=cmd.kind,
                skill=cmd.skill,
                value=cmd.value,
                transformed=True,
                healed=was_healed,
                reason="nlu_v2_model",
                model_label=label,
                model_conf=round(pred.prob, 4),
                model_margin=round(pred.margin, 4),
            )
        return None

    # 3. Deterministic Slot Binding Gate (NEVER invents default arguments!)
    if label == "SET_TIMER":
        m_dur = _SLOT_TIMER_SPAN_RE.search(stripped_clause)
        if not m_dur:
            return None
        exp_dur, _ = _expand_duration_span(m_dur.group("span"))
        if not exp_dur:
            return None
        canon_txt = f"поставь таймер на {exp_dur}"
        cmd = _verify_intent(
            raw_body, canon_txt, now=now, transformed=True, healed=was_healed, reason="nlu_v2_model"
        )
        if cmd is not None and cmd.skill == "SET_TIMER" and cmd.value and kparse(str(cmd.value)).act == "set":
            return CanonicalCommand(
                raw_text=cmd.raw_text,
                canonical_text=cmd.canonical_text,
                kind=cmd.kind,
                skill=cmd.skill,
                value=cmd.value,
                transformed=True,
                healed=was_healed,
                reason="nlu_v2_model",
                model_label=label,
                model_conf=round(pred.prob, 4),
                model_margin=round(pred.margin, 4),
            )
        return None

    if label == "SET_VOLUME":
        vol_val: int | None = None
        m_num = _SLOT_VOL_NUM_RE.search(stripped_clause)
        if m_num:
            n = int(m_num.group(1))
            if 0 <= n <= 100:
                vol_val = n
        elif re.search(r"\b(?:половину|наполовину|середину|пополам)\b", stripped_clause):
            vol_val = 50
        elif re.search(r"\b(?:максимум|полную|всю|максимальную)\b", stripped_clause):
            vol_val = 100
        elif re.search(r"\b(?:минимум|минимальную)\b", stripped_clause):
            vol_val = 10
        else:
            # Try Russian spoken number words (e.g. «сорок», «семьдесят пять»)
            words = _TOKEN_RE.findall(stripped_clause)
            for n in (2, 1):
                for i in range(len(words) - n + 1):
                    q = skynet_temporal.quantity(" ".join(words[i:i + n]))
                    if q is not None and 0 <= q <= 100:
                        vol_val = q
                        break
                if vol_val is not None:
                    break
        if vol_val is None:
            return None
        cmd = _verify_intent(
            raw_body, f"громкость {vol_val}", now=now, transformed=True, healed=was_healed, reason="nlu_v2_model"
        )
        if cmd is not None and cmd.skill == "SET_VOLUME":
            return CanonicalCommand(
                raw_text=cmd.raw_text,
                canonical_text=cmd.canonical_text,
                kind=cmd.kind,
                skill=cmd.skill,
                value=cmd.value,
                transformed=True,
                healed=was_healed,
                reason="nlu_v2_model",
                model_label=label,
                model_conf=round(pred.prob, 4),
                model_margin=round(pred.margin, 4),
            )
        return None

    if label == "WEATHER":
        m_city = _SLOT_WEATHER_CITY_RE.search(stripped_clause)
        city = ""
        if m_city:
            cand_city = m_city.group("city").strip()
            if cand_city.lower() not in ("доме", "комнате", "квартире", "окне", "улице", "городе"):
                if _WEATHER_FORBID_GATE_RE.search(cand_city):
                    return None
                city = cand_city
        canon_txt = f"какая погода в {city}" if city else "какая погода"
        cmd = _verify_intent(
            raw_body, canon_txt, now=now, transformed=True, healed=was_healed, reason="nlu_v2_model"
        )
        if cmd is not None and cmd.skill == "WEATHER":
            return CanonicalCommand(
                raw_text=cmd.raw_text,
                canonical_text=cmd.canonical_text,
                kind=cmd.kind,
                skill=cmd.skill,
                value=cmd.value,
                transformed=True,
                healed=was_healed,
                reason="nlu_v2_model",
                model_label=label,
                model_conf=round(pred.prob, 4),
                model_margin=round(pred.margin, 4),
            )
        return None

    if label == "SHOW_IP":
        if re.search(r"\b(?:внешн\w*|публичн\w*|наружн\w*|бел\w*)\b", stripped_clause):
            canon_txt = "покажи внешний ip"
        elif re.search(r"\b(?:локальн\w*|внутренн\w*|сер\w*)\b", stripped_clause):
            canon_txt = "покажи локальный ip"
        else:
            canon_txt = "покажи ip"
        cmd = _verify_intent(
            raw_body, canon_txt, now=now, transformed=True, healed=was_healed, reason="nlu_v2_model"
        )
        if cmd is not None and cmd.skill == "SHOW_IP":
            return CanonicalCommand(
                raw_text=cmd.raw_text,
                canonical_text=cmd.canonical_text,
                kind=cmd.kind,
                skill=cmd.skill,
                value=cmd.value,
                transformed=True,
                healed=was_healed,
                reason="nlu_v2_model",
                model_label=label,
                model_conf=round(pred.prob, 4),
                model_margin=round(pred.margin, 4),
            )
        return None

    if label in ("OPEN_APP", "CLOSE_APP"):
        bound = _extract_app_slot(stripped_clause, is_open=(label == "OPEN_APP"))
        if bound is None:
            return None
        canon_txt, b_skill, b_val = bound
        if b_val.startswith("dyn:"):
            return CanonicalCommand(
                raw_text=raw_body,
                canonical_text=canon_txt,
                kind="intent",
                skill=b_skill,
                value=b_val,
                transformed=True,
                healed=was_healed,
                reason="nlu_v2_model",
                model_label=label,
                model_conf=round(pred.prob, 4),
                model_margin=round(pred.margin, 4),
            )
        cmd = _verify_intent(
            raw_body, canon_txt, now=now, transformed=True, healed=was_healed, reason="nlu_v2_model"
        )
        if cmd is not None and cmd.skill == b_skill:
            return CanonicalCommand(
                raw_text=cmd.raw_text,
                canonical_text=cmd.canonical_text,
                kind=cmd.kind,
                skill=cmd.skill,
                value=cmd.value,
                transformed=True,
                healed=was_healed,
                reason="nlu_v2_model",
                model_label=label,
                model_conf=round(pred.prob, 4),
                model_margin=round(pred.margin, 4),
            )
        return None

    return None
