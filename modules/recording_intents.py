"""Desktop capture actions exposed to the command processor."""
import re

RECORDING_MODES = {
    "START_SCREEN_RECORDING": "screen",
    "START_AUDIO_RECORDING": "audio",
    "STOP_RECORDING": "stop",
}
RECORDING_REPLIES = {
    "START_SCREEN_RECORDING": "Запись экрана началась.",
    "START_AUDIO_RECORDING": "Запись звука началась.",
    "STOP_RECORDING": "Запись завершена.",
}

# An additional precision guard can only refuse a model prediction. It never
# selects a mode. Merely mentioning a device is not consent to capture it.
_CAPTURE = re.compile(r"\b(?:аудиозапис|видеозапис|запис|запиш|видеозахват|захват|снимать\b|сним\w* на видео)")
# Reject indirect speech before considering a capture. This tests the form of
# a direct request, independently of the action or its object.
_DIRECT_REQUEST = re.compile(
    r"^(?:(?:ну|пожалуйста|давай|сейчас|теперь|ты)\s+)*"
    r"(?:можешь|можете|пора|прошу|\w+(?:и|й|нь|ите|йте|ьте))\b"
)
_NON_COMMAND = re.compile(
    r"\b(?:не|нет|без|нельзя|никогда|если|когда|как|зачем|кто|где|почему|вчера|"
    r"завтра|потом|напомни|пример|фраз\w*|команд[ауые]|цитат\w*|слова|"
    r"он[аи]?|они|ли|сказал\w*|говорил\w*|забыл\w*|попросил\w*|"
    r"\w+(?:ает|ают|яет|яют|или|ила)|с\s+(?:видео|аудио)?записью)\b"
)


def permits_capture(text):
    return bool(_DIRECT_REQUEST.match(text) and _CAPTURE.search(text) and not _NON_COMMAND.search(text))
