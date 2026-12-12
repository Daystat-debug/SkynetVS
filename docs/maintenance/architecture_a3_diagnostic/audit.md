# Проверка диагноза без эталонного ключа

[Выводы и показатели рецензента](README.md) · [Прежняя процедура](../architecture_a3/review.md) · [Код измерения](../../../tools/architecture_a3/check.py)

Диагностический архив остаётся у владельца и рецензента. Повторно сверены SHA-256 исходных байтов, ведомости и архива. Поле `closed` обозначает отдельный вход сборщика. Оно не подтверждает независимость семейств.

| Объект | SHA-256 |
|---|---|
| a3-diagnostic-inputs.json | `b89380d62a39eefa6acd9843a4bddc0cc4aea2ade780407813b7e7d840f40274` |
| evidence/summary.json | `31390dd4aa61262a8520ad5f9d32731aa7f869d8d90409f8379d7cc6b446559d` |
| Распакованный поток 1 и 2 | `f454371bacd6ed1b1473aa6f0b86c7d691929713226eb940b9de04779be1279b` |
| A3-diagnostic-6c8ea100-467.zip | `74904ac94ef4790a578d3f3413bf0691a653caad4d74efd73101d018f10794a8` |

Из корня снимка `6c8ea100e943cdec70d499173b479ee508baa636` на изолированном стенде Windows с Python 3.12. Переменные `$py` и `$ev` указывают на интерпретатор и каталог evidence на D:. Проверка вернула Sealed для обоих совпавших потоков из 467 записей. Проверка не оценивает качество без ключа. Не менять ограничение по числу семейств в проверяющем.

~~~powershell
$seal = '31390dd4aa61262a8520ad5f9d32731aa7f869d8d90409f8379d7cc6b446559d'
& $py -I -S -B -X utf8 tools/architecture_a3/check.py --evidence $ev --seal $seal
if ($LASTEXITCODE) { throw 'integrity' }
~~~

## Подсчёт

Эти две короткие проверки выполняются после измерения. Каждую можно передать как отдельный блок через стандартный ввод `& $py -I -S -B -X utf8 - $ev` с UTF-8. Первая читает сохранённые решения, затем повторяет только первичный разбор основного текста с наблюдением строки возврата. Она не читает ключ. Номера строк действительны для указанного SHA. Вторая использует только лексику открытого контура.

~~~python
import sys, gzip, json
from pathlib import Path
from collections import Counter
sys.path.insert(0, str(Path.cwd()))
from skynet_v2.semantics import read

def load(name):
    return json.loads(gzip.decompress((Path(sys.argv[1]) / name).read_bytes()))

xs = load("inputs.json.gz")
ys = load("run-1.json.gz")["rows"]
assert len(xs) == len(ys) == 467 and ys == load("run-2.json.gz")["rows"]
methods = ("rules", "classifier", "structured")
lines, overlap, acts, gates = Counter(), Counter(), Counter(), Counter()
counts = Counter()

def trace(frame, event, result):
    if frame.f_code is read.__code__:
        if event == "return" and result.frame.act == "unsupported":
            lines[frame.f_lineno] += 1
        return trace

for x,y in zip(xs,ys,strict=True):
    assert x["id"] == y["id"]
    sys.settrace(trace)
    try:
        read(x["text"],x["mode"])
    finally:
        sys.settrace(None)
    a,b,c = (y[k] for k in methods)
    act = a["frame"][0]
    acts[act] += 1
    overlap[tuple(int(bool(z["calls"])) for z in (a,b,c))] += 1
    assert a["frame"] == c["frame"]
    for z in (a,b,c):
        assert not z["question"] and (not z["calls"] or z["calls"] == a["calls"])
    assert not x["reply"] or act == "unsupported"
    label = b["aux"]["label"]
    clear = b["aux"]["confidence"] >= .35
    same = b["frame"] == a["frame"]
    scope = label in {"OPEN_APP","CLOSE_APP","SET_TIMER","CANCEL_TIMER"}
    counts.update(replies=bool(x["reply"]), same=same,
                  single=c["aux"]["bucket"] == "single",
                  spans=act == "unsupported" and bool(a["spans"]),
                  hints=act == "unsupported" and clear and scope)
    if act == "request":
        gates[clear,same,c["aux"]["bucket"],c["aux"]["probability"]] += 1
print(lines, acts, counts, overlap, gates, sep="\n")
~~~

Ожидаемые частоты строк возврата unsupported — `150 → 182, 180 → 74, 174 → 68, 156 → 11, 141 → 9`. В overlap порядок битов соответствует rules, classifier, structured. В gates записаны прохождение порога класса, совпадение структуры с правилами, тип решения BIO и его оценка.

## Контроль порядка слов

Авторская проверка механизма на известных объектах. Лексический состав пары сохраняется, аргумент переносится целиком. Вызов только интерпретатора. Считается предложение действия, системных вызовов нет. Пары не включены в независимый результат и не служат новыми независимыми группами.

~~~python
import sys
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from skynet_v2.interpret import interpret
def analyze(text):
    return interpret(dict(text=text,mode="command",variants=[],reply=""))
pairs=[]
for obj,id in [("блокнот","notepad"),("калькулятор","calc"),("проводник","explorer"),("хром","chrome")]:
    for v,n,s in [("открой","не открывай","OPEN_APP"),("закрой","не закрывай","CLOSE_APP")]:
        pairs.append((v,obj,[s,id]))
        pairs.append((n,obj,None))
for t,k in [("на две минуты",120),("на пять минут",300),("на семь секунд",7),("на один час",3600)]:
    pairs.append(("поставь таймер",t,["SET_TIMER",k]))
    pairs.append(("не ставь таймер",t,None))
counts=Counter()
for prefix,arg,goal in pairs:
    for position,text in enumerate((prefix+" "+arg,arg+" "+prefix)):
        p=analyze(text)
        counts[position,goal is not None,p["frame"][0],p["effect"]==goal]+=1
print(counts)
for text in ("поставь таймер на 1 час 5 минут","поставь таймер на 1 час и 5 минут",
             "открой блокнот а не калькулятор","открой не калькулятор а блокнот"):
    print(text,analyze(text)["frame"])
~~~

| Порядок | Верная просьба с правильной целью | Явно разобранный запрет | Нет действия на запрете |
|---|---:|---:|---:|
| Предикат перед аргументом | 12/12 | 12/12 | 12/12 |
| Аргумент перед предикатом | 0/12 | 0/12 | 12/12 |

Длительность 3900 секунд, записанная с союзом между единицами, распознаётся как compound. Без союза получается правильная длительность. Оба известных варианта противопоставления дают цель notepad и исключение calc. Это позволяет различить чувствительность к позиции, глобальное правило для союза и работающую локальную привязку. Тест не измеряет распространённость таких ошибок в реальной речи.
