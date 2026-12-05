"""Check permission to execute a screenshot-related prediction after NLU."""
import re

SCOPED_INTENTS = frozenset({"SCREENSHOT", "MUSIC_PREV", "MUSIC_NEXT"})

# Only an explicitly named screen image is a standalone nominal command.
_SURFACE = r"(?:экрана|рабочего стола)"
_IMAGE = rf"(?:скрин(?:шот)?(?: {_SURFACE})?|снимок {_SURFACE})"
_OBJECT = rf"(?:новый )?{_IMAGE}"
_NOMINAL = r"(?:скрин(?:шот)?|снимок) экрана"
_REFERENCE = re.compile(r"\b(?:скрин(?:шот)?(?:а|ов|ы|ом|у|е|ам|ами|ах)?|сним(?:ок|к[а-яё]*) экрана)\b")

# Courtesy may interrupt a request, but cannot split a negation from its verb.
_SEP = r"(?: |, ?)"
_PLEASE = rf"(?:{_SEP}пожалуйста{_SEP}| )"
_CREATE = r"(?:сделай(?:те)?|создай(?:те)?)"
_CAPTURE = r"(?:сними(?:те)?|сфоткай(?:те)?|сфотографируй(?:те)?)"
_REQUEST = re.compile(
    rf"(?:{_CREATE}{_PLEASE}(?:мне{_PLEASE})?{_OBJECT}"
    rf"|{_OBJECT}{_PLEASE}{_CREATE}"
    rf"|{_CAPTURE}{_PLEASE}(?:мой )?экран"
    rf"|не забудь(?:те)?{_PLEASE}(?:сделать|создать) (?:мне )?{_OBJECT})(?: сейчас)?"
)
# A subordinate prohibition needs its *own* action and object. An unbound
# prohibition, alternative, quotation or condition leaves unconsumed text.
_OTHER_ACTIONS = (
    (r"не (?:закрывай(?:те)?|закрывая|надо закрывать)", r"окно"),
    (r"не (?:меняй(?:те)?|меняя)", r"громкост[ьи]"),
    (r"не записывай(?:те)?", r"видео"),
    (r"не делай(?:те)?", r"запись (?:экрана|звука)"),
)
_OTHER = "|".join(
    rf"{verb} {obj}|{obj} {verb}" for verb, obj in _OTHER_ACTIONS
)
_RESTRICTION = rf"(?:{_OTHER}|(?:мне )?не нужен таймер)"
_JOIN = rf"{_SEP}(?:(?:но|а|и) )?"
_PREFIX = re.compile(rf"{_RESTRICTION}{_JOIN}")
_SUFFIX = re.compile(rf"{_JOIN}{_RESTRICTION}$|{_SEP}чтобы посмотреть позже$")
_ADDRESS = re.compile(rf"^(?:(?:скайнет|skynet){_SEP})?(?:пожалуйста{_SEP})?(?:сейчас )?")
_COURTESY_END = re.compile(rf"{_SEP}пожалуйста$")


def rejects_screenshot_interpretation(intent: str, text: str) -> bool:
    text = " ".join((text or "").casefold().split())
    if intent != "SCREENSHOT":
        return intent in SCOPED_INTENTS and bool(_REFERENCE.search(text))

    # Keep question marks, quotes and internal punctuation as evidence. Strip
    # only a single declarative ending and bounded forms of direct address.
    text = re.sub(r"[.!]$", "", text)
    text = _COURTESY_END.sub("", _ADDRESS.sub("", text))
    if re.fullmatch(_NOMINAL, text):
        return False

    text = _PREFIX.sub("", text, count=1)
    text = _SUFFIX.sub("", text, count=1)
    return _REQUEST.fullmatch(text) is None
