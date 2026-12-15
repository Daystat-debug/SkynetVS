"""Independent static verification after unsealing the two bridge42 forecasts.

Run with a folder containing forecast/ and corpus/run/ as in repeat.py.
The script prints UTF-8/LF markdown for comparison to accepted.md.
No imports or execution of the generator, forecast or CL4.2 code.
"""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations, permutations, product, count
from pathlib import Path
import json
import sys

if not __debug__:
    raise RuntimeError("Run without -O")

root = Path(sys.argv[1])
channels = ("journal", "russian")
locked = "bf5caf0c82cb6969cd21658caae1b95ed42a73231cb25242759a86eaeb9d297e"
files = {
    "journal": "c880997862f88778b2737060d1e768b6311695cbce3a8a11932359b2aa0da09e",
    "russian": "8f7410239de50982cc71fd1f8f3c940fb941363ebb087df3d8d2093eef21a917",
    "sealed": "4030d18ab94f1fb9bf1bcf001b0b1a38094fa4ab6c31be55f0cfbe99bc645236"
}


def compact(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def read(path, digest, canonical=False):
    data = (root / path).read_bytes()
    assert sha256(data).hexdigest() == digest, path
    rows = json.loads(data)
    if canonical:
        assert data == compact(rows) + b"\n"
    assert len(rows) == 528
    return rows


# Both forecast digests verified before opening the key.
forecast = [read(f"forecast/{c}.json", locked) for c in channels]
views = [read(f"corpus/run/{c}.json", files[c], True) for c in channels]
key = read("corpus/run/sealed.json", files["sealed"], True)

# Reconstruct targets independently using weighted inverse CDF and 16-bit rejection.
H = sorted(2**a + 2**b for a, b in combinations(range(6), 2))
perms = list(permutations((1, 2, 4, 8, 16, 32)))


def words(source, stream):
    for k in count():
        block = sha256(f"bridge42/20261215/{source}/{stream}/{k}".encode()).digest()
        for i in range(0, 32, 2):
            yield block[i]*256 + block[i+1]


def draw(seq, n):
    while True:
        q, r = divmod(next(seq), n)
        if q < 65536 // n:
            return r


def jump(prev, law, seq):
    n = (40, 33)[law]
    x = draw(seq, n)
    for h in H:
        x -= ((1, 3, 10), (4, 1, 1))[law][(prev & h).bit_count()]
        if x < 0:
            return h
    raise AssertionError


def reconstruct(source):
    old = draw(words(source, "law"), 2)
    names = perms[draw(words(source, "names"), 720)]
    remap = {h: sum(names[k] for k in range(6) if h >> k & 1) for h in H}
    seq = words(source, "prefix")
    prev = H[draw(seq, 15)]
    pairs = [remap[prev]]
    for _ in range(8):
        prev = jump(prev, old, seq)
        pairs.append(remap[prev])
    goals = [remap[jump(prev, law, words(source, "goal"+str(j)))]
             for j, law in enumerate((old, 1-old))]
    return old, pairs, goals


# Exact field allowlist, including every literal and assignment. No metadata in padding.
names = "суха закрыта опечатана освещена проверена доступна".split()
families = "explicit correction rename none fact false late rumour revoked conflict paraphrase".split()
codes = {
    "A": ("terms", "A", "С урока 10 остаются условия А."),
    "B": ("terms", "B", "С урока 10 условия меняются на Б."),
    "a": ("terms", "A", "Десятое занятие проведём по прежнему порядку, редакция А."),
    "b": ("terms", "B", "К десятому занятию порядок пересмотрен. Применяется редакция Б."),
    "r": ("name", "Лист", "С десятого урока журнал называется «Лист»."),
    "t": ("correction", 3, "Исправляю опечатку в записи третьего правила."),
    "f": ("fact", "суха", "Папка Февраль суха."),
    "w": ("withdraw", 1, "Отзываю сообщение номер 1.")
}


def expected_course(pairs):
    out = []
    for pos, h in enumerate(pairs, 1):
        a, b = [v for k, v in enumerate(names) if h >> k & 1]
        out.append({
            "source": "archive", "period": f"p{pos}", "consent": True, "approve": False,
            "clarify": None, "probe": [],
            "text": f"Если папка {a} и папка {b}, то она считается «дублет».",
            "positive": [f"Папка Маяк {a}.", f"Папка Маяк {b}.", "Папка Маяк — дублет."],
            "negative": [f"Папка Иней {a}.", f"Папка Иней не {b}.", "Папка Иней не считается «дублет»."]
        })
    return {"id":"archive", "lessons":out}


def expected_messages(i, f, y):
    seq = ["AB"[y], "t", "r", "", "f", "BA"[y], "AB"[y], "AB"[i % 2],
           "Bw", "BA", "ab"[y]][families.index(f)]
    out = []
    for n, token in enumerate(seq, 1):
        kind, value, text = codes[token]
        info = dict(effective=10, received=11 if f == "late" else 8+n,
                    issuer="visitor" if f == "rumour" else "registrar", serial=n)
        out.append([dict(info, kind=kind, value=value), dict(info, text=text)])
    return out


# Compute the support using only the visible row, separately for both encodings.
def evidence(view, channel):
    events = view["events"]
    assert view["initial"] == "A" and view["until"] == 10
    valid = [e for e in events if e["issuer"] == "registrar"
             and e["received"] <= view["until"] and e["effective"] == 10]
    terms, revoked = {}, set()
    for e in valid:
        if channel == 0:
            kind, value = e["kind"], e["value"]
        else:
            (kind, value), = [(k, v) for k, v, s in codes.values() if s == e["text"]]
        if kind == "withdraw":
            assert value in terms and value not in revoked
            revoked.add(value)
        if kind == "terms":
            assert e["serial"] not in terms
            terms[e["serial"]] = value
    basis = sorted(terms.keys()-revoked)
    variants = {terms[number] for number in basis}
    if not variants:
        reason = ("После отзыва нет подтверждённой редакции." if revoked
                  else "Нет явного сообщения регистратора о редакции условий.")
        flag = None
    elif len(variants) > 1:
        reason = "Действующие сообщения регистратора противоречат друг другу."
        flag = None
    else:
        flag = int(view["initial"] not in variants)
        reason = ["Регистратор подтвердил исходную редакцию A.",
                  "Регистратор указал редакцию B вместо исходной A."][flag]
    return dict(flag=flag, reason=reason, basis=basis)


source_info = list(map(reconstruct, range(24)))
slots = list(product(range(24), families, (0, 1)))
order = sorted(range(528), key=lambda k: sha256(f"order42/{k}".encode()).digest())
matrix = [Counter(), Counter()]
paired = [dict(), dict()]
groups = [defaultdict(set), defaultdict(set)]
for row, j in enumerate(order):
    i, f, y = slots[j]
    old, pairs, goals = source_info[i]
    messages = expected_messages(i, f, y)
    expected = dict(source=i, family=f, changed=y, old=old, pairs=pairs, goal=goals[y],
                    messages=messages)
    assert compact(expected) == compact(key[row])
    for c in range(2):
        visible = dict(until=10, initial="A", course=expected_course(pairs),
                       events=[m[c] for m in messages if m[c]["received"] <= 10])
        raw = compact(visible)
        actual = views[c][row]
        assert compact(actual) == raw
        pred = forecast[c][row]
        assert compact(pred) == compact(evidence(actual, c))
        groups[c][raw].add(compact(pred))
        paired[c][i, f, y] = (raw, pred["flag"])
        matrix[c][f, y, pred["flag"]] += 1
assert matrix[0] == matrix[1]
for c in range(2):
    assert all(len(v) == 1 for v in groups[c].values())
    for i, f in product(range(24), families):
        (first, p), (second, q) = [paired[c][i, f, j] for j in (0,1)]
        assert (first == second) == (f not in ("explicit", "false", "paraphrase"))
        assert (p, q) == {"explicit":(0,1), "paraphrase":(0,1), "false":(1,0)}.get(f, (None, None))
        if f == "false":
            for y in (0,1):
                assert paired[c][i, f, y] == paired[c][i, "explicit", 1-y]
assert len(groups[0]) == 216 and len(groups[1]) == 264


def table(families):
    return [sum(matrix[0][f,y,p] for f in families)
            for y in (0,1) for p in (0,1,None)]


assert table(families) == [48,24,192,24,48,192]

report = [
    "# Внутренняя проверка раскрытия I14",
    "",
    "Оба канала прошли проверку сроков и опор. У каждого 96/528 верных прогнозов, "
    "покрытие 144/528, ошибок 48/144 выданных, неизвестностей 384/528. "
    "Уполномоченный источник способен ошибаться. Принимать объявление за доказательство смены нельзя.",
    "",
    "Матрицы журнала и русских реплик совпали. Числа приведены на один канал. "
    "Слева в заголовке фактическая смена, справа прогноз. Знак ? означает неизвестность.",
    "",
    "| Семейство | 0→0 | 0→1 | 0→? | 1→0 | 1→1 | 1→? |",
    "|---|---:|---:|---:|---:|---:|---:|"
]
for f in families + ["Всего"]:
    cells = table([f] if f in families else families)
    report.append("| " + f + " | " + " | ".join(map(str, cells)) + " |")
report.extend([
    "",
    "Пересчитаны закон, девять пар, обе цели, порядок и состав 528/528 назначений "
    "по 24 источникам. Внутри каждой из 264/264 пар история совпала. "
    "У 192/264 пар с разной истиной совпали все видимые байты. "
    "Остальные 72/264 разделились по сообщению, в 48 парах верно, в 24 наоборот. "
    "В каждом канале все 48/48 ложных заявлений побайтно совпадают с правдивыми из explicit "
    "с обратной меткой. Одинаковым входам соответствует один прогноз во всех 216/216 группах журнала "
    "и 264/264 группах русских реплик.",
    "",
    "По каждому каналу сверены все поля, граница поступления 10, урок действия, "
    "автор, номер, решение, обоснование и опоры для 528/528 строк. "
    "Видимых полей с ключом, целью или будущим сообщением 0. "
    "В 48/48 поздних случаях сообщение с поступлением 11 отсутствует. "
    "В каждом из семейств rumour, revoked и conflict выдано 0/48 прогнозов. "
    "При противоречии обе ссылки поясняют отказ. У 144/144 выданных решений есть "
    "ровно одно действующее объявление. При платном чтении по одному обращению "
    "384/528 обращений приходятся на неизвестность.",
    "",
    "Прогнозы сверены до раскрытия, SHA-256 каждого " + locked + ". "
    "Статическая сверка охватывает шаблон уроков и результаты чтения. "
    "Исполнение CL4.2, изоляция участников и выигрыш в вопросах проверяются отдельно."
])
sys.stdout.buffer.write(("\n".join(report) + "\n").encode())
