"""Produce Piper's text-mode IPA input for utterances containing a dictionary hit."""
import ctypes
import os
from pathlib import Path
import re
import sys
import unicodedata

from modules.desktop_voice import segments


def phonemize(folder, text):
    # Runs only in the bounded helper. eSpeak's global state is private to this process.
    with os.add_dll_directory(str(folder)):
        api = ctypes.CDLL(str(folder / "espeak-ng.dll"))
        if api.espeak_Initialize(2, 0, os.fsencode(folder), 0) <= 0 or api.espeak_SetVoiceByName(b"ru") != 0:
            raise RuntimeError("Russian phonemizer unavailable")
        api.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]
        api.espeak_TextToPhonemes.restype = ctypes.c_char_p
        output = []
        for part, override in segments(text):
            if override is not None:
                output.append(override)
                continue
            for phrase in re.split(r"([.,!?;:…]+)", part):
                if not phrase:
                    continue
                if not phrase.strip() or re.fullmatch(r"[.,!?;:…]+", phrase):
                    output.append(phrase)
                    continue
                raw = phrase.encode("utf8")
                cursor = ctypes.c_char_p(raw)
                if phrase[0].isspace():
                    output.append(" ")
                while cursor.value:
                    phones = api.espeak_TextToPhonemes(ctypes.byref(cursor), 1, 2)
                    if not phones:
                        break
                    output.append(phones.decode("utf8"))
                if phrase[-1].isspace():
                    output.append(" ")
        return unicodedata.normalize("NFD", "".join(output))


def run():
    data = sys.stdin.buffer.read(32769)
    if not 0 < len(data) <= 32768:
        return 2
    sys.stdout.buffer.write(phonemize(Path(sys._MEIPASS) / "voice", data.decode("utf8")).encode("utf8"))
    return 0
