# Core 0.51 · независимое измерение переноса

Исправленная реализация зафиксирована в `dd862464373806025f07c79edbba9466108ede71`. Все 40 процессов на T01–T20 завершились с кодом 0 и пустым stderr, в 20/20 задачах совпали байты stdout и содержимое JSON. Независимая приёмка checkpoint `696b07b7f32b9cded851bd503934140f9abffbf7` завершена. По раскрытой рубрике достигнуты все численные критерии. [Приёмка и процедурная оговорка](../acceptance.md) · [Сравнение по задачам](results/comparison.json)

## Входы и исходники

| Материал | Что проверено |
|---|---|
| [Исходный ZIP](Core51-independent-input.zip) | SHA-256 `f9a176fb1969296c8a22c38743816df38c7db0d999335e5d64ae23358ead00e3`. Внутри 39 файлов, перечисленных в `input-sha256.json`, и сама ведомость. Проверены полный состав и все 39 хешей. |
| `snapshot.bundle` из ZIP | Локальная пустая база приняла bundle. В заголовке одна ссылка на `9b13c698b57a5867f42e94687c184c6ccf88b945`. Команда `git bundle unbundle` восстановила объекты без создания ветки. |
| `source-manifest.json` и `sources/` из ZIP | Для всех 16 путей сверены полное дерево снимка, режим 100644, Git blob, точные байты копии и SHA-256. Каждый из 19 входов содержит тот же снимок и полный манифест. |

## Как читались результаты

Для каждой задачи T01–T19 запущен отдельный процесс штатного `tools/core_51/run.py` на исходном JSON. В каждом повторе T20 получил вход T19 и файлы stdout T19 и T02 этого повтора. Предоставленный `integrity_probe.py` заменил поля `proof` и `public` пакета T19 полями T02 и вызвал замороженный `application.admit`. Оба раза получены `state=rejected` и `reason=executor_incomplete`. Решение о допуске записано в stdout, код завершения самого процесса равен 0. [Первый T20](results/run-1/T20.stdout) · [Второй T20](results/run-2/T20.stdout)

У каждого процесса сохранены исходные байты обоих потоков, включая файлы нулевой длины. В журнале указаны рабочий каталог, argv, входные хеши, SHA-256 потоков и код завершения. Ссылки на строки исходников внутри трасс следует разрешать по коммиту и пути из локального bundle. [Первый повтор](results/run-1) · [Второй повтор](results/run-2) · [Журнал процессов](results/processes.json) · [Ведомость SHA-256 архива и результатов](sha256.json)

## Воспроизведение

Из корня checkout этого checkpoint, на Windows с CPython 3.12.10 и Git 2.45.1.windows.1, укажите новый каталог на D:. При исходном прогоне до создания стенда было свободно более 71 ГиБ. Дерево реализации занимает около 44 МиБ, результаты — менее 1 МиБ. [Скрипт воспроизведения](replay.py)

```powershell
$pkg = 'docs/maintenance/core_51/independent'
$stand = 'D:/SkynetVS-Lab/core51-independent-replay'
$py = '.\.venv\Scripts\python.exe'
& $py -I -S -B -X utf8 "$pkg/replay.py" $stand
if ($LASTEXITCODE -ne 0) { throw 'Прогон прерван' }
```

Скрипт сверяет архив, восстанавливает отдельную базу корпуса и локальный checkout заморозки, задаёт временные каталоги на стенде. Оба повтора выполняются с `-I -S -B -X utf8`. Штатный Snapshot читает корпус через `GIT_DIR`, переданный только процессам задач и пробы. Перед серией и после неё скрипт проверяет HEAD и чистоту checkout реализации. Результаты записываются в `$stand/results`.

Следующие команды проверяют байты опубликованного архива и результатов, затем сверяют с ними все 80 потоков нового прогона и таблицу повторов. В журнале нового прогона рабочие пути относятся к новому стенду.

```powershell
$inventory = Get-Content -Raw -Encoding utf8 "$pkg/sha256.json" | ConvertFrom-Json
foreach ($file in $inventory.PSObject.Properties) {
    $name = $file.Name
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath "$pkg/$name").Hash -ne $file.Value) {
        throw "Расхождение checkpoint: $name"
    }
    if ($name -match '^results/(run-[12]/|comparison\.json$)') {
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath "$stand/$name").Hash -ne $file.Value) {
            throw "Расхождение повтора: $name"
        }
    }
}
```
