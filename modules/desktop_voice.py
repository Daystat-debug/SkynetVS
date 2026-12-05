"""Local voice choices, profile preferences and a phrase-scoped pronunciation lexicon."""
from contextvars import ContextVar
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import winreg
from xml.sax.saxutils import escape

from modules.desktop_slots import write_json

sample_choice = ContextVar("sample_choice", default=None)
SAMPLE = "Привет! Скайнет на связи. Напомню проверить микрофон через двадцать минут."
# Whole phrases; each value is spoken IPA. Plain display text never changes.
SVETLANA = "ru-RU-SvetlanaNeural"
PRONUNCIATIONS = {"на связи": ("nə svʲˈazʲɪ", "на свя́зи")}
PATTERN = re.compile(r"(?<!\w)(" + "|".join(re.escape(p).replace(r"\ ", r"\s+")
                     for p in sorted(PRONUNCIATIONS, key=len, reverse=True)) + r")(?!\w)", re.I)
WINDOWS = {"irina": ("MSTTS_V110_ruRU_IrinaM", "Ирина · Windows"),
           "pavel": ("MSTTS_V110_ruRU_PavelM", "Павел · Windows")}


def segments(text):
    end = 0
    for hit in PATTERN.finditer(text):
        yield text[end:hit.start()], None
        phrase = hit[0]
        yield phrase, PRONUNCIATIONS[" ".join(phrase.lower().split())][0]
        end = hit.end()
    yield text[end:], None


def edge_text(text):
    # Edge's public client accepts plain text. Do not send unsupported SSML tags.
    return PATTERN.sub(lambda m: PRONUNCIATIONS[" ".join(m[0].lower().split())][1], text)


def ssml(text):
    parts = [escape(chunk) if ipa is None else
             f'<phoneme alphabet="ipa" ph="{ipa}">{escape(chunk)}</phoneme>'
             for chunk, ipa in segments(text)]
    return ('<speak version="1.0" xml:lang="ru-RU" xmlns="http://www.w3.org/2001/10/synthesis">'
            + "".join(parts) + "</speak>")


def voices():
    result = {SVETLANA: "Светлана · Edge · интернет", "ruslan": "Руслан · Piper"}
    for key, (token, title) in WINDOWS.items():
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                "SOFTWARE\\Microsoft\\Speech_OneCore\\Voices\\Tokens\\" + token):
                result[key] = title
        except FileNotFoundError:
            pass
    return result


@dataclass(frozen=True)
class Voice:
    voice: str = SVETLANA
    speed: int = 100
    volume: int = 85

    def __post_init__(self):
        if (self.voice not in (SVETLANA, "ruslan", *WINDOWS)
                or type(self.speed) is not int or not 70 <= self.speed <= 140
                or type(self.volume) is not int or not 0 <= self.volume <= 100):
            raise ValueError("Недопустимые параметры голоса.")


def read(profile):
    if profile is None:
        return Voice()
    try:
        path = Path(profile) / "desktop-voice.json"
        with path.open("rb") as f:
            raw = f.read(2049)
        if len(raw) > 2048:
            raise ValueError()
        data = json.loads(raw)
        if set(data) != {"voice", "speed", "volume"}:
            raise ValueError()
        return Voice(**data)
    except FileNotFoundError:
        return Voice()


def save(profile, voice):
    write_json(Path(profile) / "desktop-voice.json", asdict(voice))
