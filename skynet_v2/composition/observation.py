"""Typed surface evidence. No command recognizer or dispatch decision."""
from dataclasses import dataclass
import re
from ..language import NUMBERS, UNITS

OPEN, CLOSE, SET, STOP = "OPEN_APP", "CLOSE_APP", "SET_TIMER", "CANCEL_TIMER"
DEFAULT = (("блокнот", "notepad"), ("калькулятор", "calc"), ("кальк", "calc"),
           ("проводник", "explorer"), ("хром", "chrome"), ("гугл хром", "chrome"),
           ("эдж", "edge"), ("браузер", "chrome"), ("браузер", "edge"),
           ("дискорд", "discord"), ("редактор кода", "editor"), ("пейнт", "paint"))
TOKEN = re.compile(r"[а-яёa-z]+|[0-9]+|[^\s]", re.I)
PARTICLES = {"не":"neg","а":"contrast","на":"prep","и":"join","таймер":"timer",
             "пожалуйста":"courtesy","программу":"noun","приложение":"noun"}
BOUNDARY = {"если":"condition", "когда":"condition", "как":"question", "почему":"question",
            "скажи":"question", "?":"question", "цитата":"quote", "напиши":"quote",
            "затем":"compound", ";":"compound", **dict.fromkeys('"«»“”' + "'", "quote")}


@dataclass(frozen=True)
class Input:
    text: str
    catalog: tuple = DEFAULT
    mode: str = "command"
    variants: tuple = ()
    session: str = "local"
    epoch: int = 1
    event: str = "initial"


@dataclass(frozen=True)
class Atom:
    kind: str
    start: int
    end: int
    word: str
    values: tuple = ()


@dataclass(frozen=True)
class Frame:
    act: str
    skill: str = ""
    target: str | int | None = None
    exclude: str | int | None = None
    hole: str = ""


@dataclass(frozen=True)
class Claim:
    frame: Frame
    head: int = -1
    focus: int = -1
    except_at: int = -1


def scan(text, catalog):
    """Longest catalog span keeps every matching id. Offsets refer to unmodified input."""
    if type(text) is not str or len(text) > 256:
        raise ValueError("input_budget")
    tokens = list(TOKEN.finditer(text))
    words = [x[0].lower().replace("ё","е") for x in tokens]
    aliases = {}
    for alias, uid in catalog:
        parts = tuple(alias.split())
        if (not uid or not parts or len(parts)>4 or any(
                k in PARTICLES or k in BOUNDARY or k in UNITS or k in NUMBERS
                or not re.fullmatch("[а-яa-z]+",k) for k in parts)):
            raise ValueError("reserved_alias")
        aliases.setdefault(parts, set()).add(uid)
    widths = sorted({len(k) for k in aliases}, reverse=True)
    atoms = []
    i = 0
    while i < len(tokens):
        w = words[i]
        j, vals = i+1, ()
        kind = BOUNDARY.get(w) or PARTICLES.get(w, "word")
        if w in UNITS:
            kind, vals = "unit", (UNITS[w],)
        elif w in NUMBERS or re.fullmatch("[1-9][0-9]{0,4}",w):
            kind, vals = "number", (NUMBERS[w] if w in NUMBERS else int(w),)
        elif w == "," or (w in {".","!"} and j == len(words)):
            kind = "punct"
        elif kind == "word":
            for width in widths:
                segment = tuple(words[i:i+width])
                if len(segment) == width and segment in aliases:
                    kind, vals = "app", tuple(sorted(aliases[segment]))
                    j = i + width
                    break
        atoms.append(Atom(kind,tokens[i].start(),tokens[j-1].end()," ".join(words[i:j]),vals))
        i = j
    if len(atoms) > 32:
        raise ValueError("fragment_budget")
    return tuple(atoms)


def groups(atoms):
    """Candidate argument spans, with no choice of their role."""
    found = {}
    i = 0
    while i < len(atoms):
        a = atoms[i]
        if a.kind == "app":
            found[i] = ("app",a.values,i+1)
            i += 1
        elif a.kind in ("number","unit"):
            start = i
            total, scale = 0, 3601
            while i < len(atoms) and atoms[i].kind in ("number","unit"):
                v = 1
                if atoms[i].kind == "number":
                    v = atoms[i].values[0]
                    i += 1
                    if i == len(atoms) or atoms[i].kind != "unit":
                        if total or v > 86400:
                            raise ValueError("incomplete_duration")
                        found[start] = ("number",(v,),i)
                        break
                elif atoms[i].word not in {"час","минуту","секунду"}:
                    raise ValueError("missing_number")
                unit = atoms[i].values[0]
                if unit >= scale or total + unit*v > 86400:
                    raise ValueError("duration_range")
                total, scale = total + unit*v, unit
                i += 1
                if i+1 < len(atoms) and atoms[i].kind == "join" and atoms[i+1].kind in ("number","unit"):
                    i += 1
            if total:
                found[start] = ("duration",(total,),i)
        else:
            i += 1
    return found
