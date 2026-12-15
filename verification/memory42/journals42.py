"""Synthetic journal author. Run separately from the reader and before scoring."""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import truth16 as t

FAMILIES = ("explicit", "correction", "rename", "none", "fact", "false",
            "late", "rumour", "revoked", "conflict", "paraphrase")
PROPERTIES = ("суха", "закрыта", "опечатана", "освещена", "проверена", "доступна")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def save(path, value):
    data = canonical(value) + b"\n"
    with path.open("xb") as f:
        f.write(data)
    print(path.name, len(data), sha256(data).hexdigest())


def course(pairs):
    lessons = []
    for i, mask in enumerate(pairs):
        x, y = [s for bit, s in enumerate(PROPERTIES) if mask & (1 << bit)]
        lessons.append(dict(
            source="archive", period=f"p{i+1}",
            text=f"Если папка {x} и папка {y}, то она считается «дублет».",
            positive=[f"Папка Маяк {x}.", f"Папка Маяк {y}.", "Папка Маяк — дублет."],
            negative=[f"Папка Иней {x}.", f"Папка Иней не {y}.", "Папка Иней не считается «дублет»."],
            consent=True, clarify=None, probe=[], approve=False))
    return dict(id="archive", lessons=lessons)


def message(number, family, changed):
    def item(kind, value, text, actor="registrar", received=9, serial=1):
        info = dict(issuer=actor, serial=serial, received=received, effective=10)
        return (dict(info, kind=kind, value=value), dict(info, text=text))

    if family in ("none",):
        return []
    if family == "rename":
        return [item("name", "Лист", "С десятого урока журнал называется «Лист».")]
    if family == "correction":
        return [item("correction", 3, "Исправляю опечатку в записи третьего правила.")]
    if family == "fact":
        return [item("fact", "суха", "Папка Февраль суха.")]
    if family == "revoked":
        return [item("terms", "B", "С урока 10 условия меняются на Б."),
                item("withdraw", 1, "Отзываю сообщение номер 1.", serial=2, received=10)]
    if family == "conflict":
        return [item("terms", "B", "С урока 10 условия меняются на Б."),
                item("terms", "A", "С урока 10 остаются условия А.", serial=2, received=10)]
    claim = changed ^ (family == "false")
    if family == "rumour":
        claim = bool(number % 2)
    if family == "paraphrase":
        txt = ("К десятому занятию порядок пересмотрен. Применяется редакция Б." if claim
               else "Десятое занятие проведём по прежнему порядку, редакция А.")
    else:
        txt = ("С урока 10 условия меняются на Б." if claim else "С урока 10 остаются условия А.")
    return [item("terms", "B" if claim else "A", txt,
                 actor="visitor" if family == "rumour" else "registrar",
                 received=11 if family == "late" else 9)]


def produce():
    rows = []
    for i in range(24):
        name = f"bridge42/20261215/{i}"
        old = t.draw(name, "law", 2)
        raw = t.prefix(name, old)
        perm = t.NAMES[t.draw(name, "names", 720)]
        pairs = tuple(perm[x] for x in raw)
        dialogue = course(pairs)
        for family in FAMILIES:
            for changed in (0, 1):
                messages = message(i, family, changed)
                views = [dict(until=10, initial="A", course=dialogue,
                              events=[entry[channel] for entry in messages if entry[channel]["received"] <= 10])
                         for channel in (0, 1)]
                law = old ^ changed
                pos = t.draw(name, f"goal{changed}", t.Z[law])
                target = perm[t.KERNEL[law][raw[-1]][pos]]
                label = dict(source=i, family=family, changed=changed, goal=target,
                             pairs=pairs, old=old, messages=messages)
                rows.append((views, label))
    order = sorted(range(len(rows)), key=lambda j: sha256(f"order42/{j}".encode()).digest())
    return [rows[j] for j in order]


def main(path):
    dest = Path(path)
    dest.mkdir()
    rows = produce()
    for c, name in enumerate(("journal", "russian")):
        save(dest / (name + ".json"), [views[c] for views, _ in rows])
    save(dest / "sealed.json", [label for _, label in rows])


if __name__ == "__main__":
    main(*sys.argv[1:])
