# Core 0.53 · диагностическое измерение

На замороженной реализации `ce802a464bc41929b9256efd7c18ab61a9383c1c` выполнены два повтора 28 диагностических испытаний. Каждый вызов штатного `tools/core_53/probe.py` получил исходную задачу и готовое эталонное обязательство. Все 56 процессов завершились с кодом 0 и пустым stderr. У всех 28 пар совпали байты stdout, JSON и байты stderr. [Журнал процессов](results/processes.json) · [Сравнение повторов](results/comparison.json) · [Первый повтор](results/run-1) · [Второй повтор](results/run-2)

| Диагностическое состояние за один повтор | Число | Что установил исполнитель |
|---|---:|---|
| `proved` | 26 | Обратное чтение сохранило эталонное обязательство, доказатель выдал сертификат. Сюда входят Q11 и Q24. |
| `unproved` | 1 | Для Q18 обратное чтение сохранило обязательство. Доказатель вернул `unresolved_competitor` и не установил единственность решения. |
| `inexpressible` | 1 | Для Q25 требование «за весь вызов» затрагивает поля `boundary` и `conditions`. Проверка выразимости остановила передачу до формирования канонического вопроса. |

У Q11 эталон после уточнения задаёт замкнутый интервал от 5 до 7, у Q24 — первый текст как источник. В обоих случаях CLI получил исходный текст задачи и соответствующий файл `--reference`. Эти два результата входят в приведённые 26 диагностических доказательств. Для оценки самостоятельного понимания сохранена отдельная серия из 132 процессов. Окончательная независимая приёмка Core 0.53 предстоит. [Q11](results/run-1/Q11-diagnostic.stdout) · [Q24](results/run-1/Q24-diagnostic.stdout) · [Q18](results/run-1/Q18-diagnostic.stdout) · [Q25](results/run-1/Q25-diagnostic.stdout) · [Самостоятельная серия на её checkpoint](https://github.com/Daystat-debug/SkynetVS/tree/1eae9d32b3d304563fe3d605d3cbe28a22d8c8b1/docs/maintenance/core_53/independent)

## Целостность и воспроизведение

До запуска сверены SHA-256 Git-объектов по 17/17 позициям ведомости заморозки и 273/273 позициям ведомости самостоятельного измерения. Реализация в каталогах `tools` и `modules` совпала на обоих checkpoint. В свежую bare-базу восстановлены три снимка из прежнего корпуса. Сверены 72/72 позиции его внутренней ведомости, 35/35 исходников и манифесты всех 32 задач. SHA-256 диагностического ZIP совпал с переданным владельцем значением `4473c6414f1d88b7ac990a2034661610507b013296dd0e935cefad0ba40fa8ec`. Сверены все 29 внутренних хешей — план и 28 эталонов. [Диагностический ZIP](Core53-diagnostic-input.zip) · [Ведомость материалов этапа](sha256.json)

В каждом процессе пути к задаче и эталону были абсолютными, а `GIT_DIR` указывал на восстановленную базу корпуса. Журнал содержит фактические аргументы, хеши входов, stdout и stderr, коды завершения и время каждого запуска. SHA реализации, чистота checkout и хеши извлечённых файлов проверены до и после двух серий. [Скрипт измерения](measure_diagnostic.py) · [Параметры и хеши процессов](results/processes.json)

Для воспроизведения на Windows выполните из корня опубликованного checkpoint в новом каталоге стенда:

```powershell
$ErrorActionPreference = 'Stop'
$stand = 'D:/SkynetVS-Lab/core53-diagnostic-replay'
$stage = 'docs/maintenance/core_53'
if (Test-Path -LiteralPath $stand) { throw 'Нужен новый каталог стенда' }
New-Item -ItemType Directory -Path "$stand/tmp" | Out-Null
$env:TEMP = "$stand/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PIP_CACHE_DIR = "$stand/tmp/pip"
Copy-Item -LiteralPath "$stage/independent/Core53-independent-input.zip" -Destination $stand
Copy-Item -LiteralPath "$stage/diagnostic/Core53-diagnostic-input.zip" -Destination $stand
git clone --local --shared --no-checkout . "$stand/implementation"
if ($LASTEXITCODE) { throw 'clone' }
git -C "$stand/implementation" config core.autocrlf false
if ($LASTEXITCODE) { throw 'config' }
git -C "$stand/implementation" config core.eol lf
if ($LASTEXITCODE) { throw 'config' }
git -C "$stand/implementation" checkout --detach ce802a464bc41929b9256efd7c18ab61a9383c1c
if ($LASTEXITCODE) { throw 'checkout' }
& .\.venv\Scripts\python.exe -I -S -B -X utf8 "$stage/diagnostic/measure_diagnostic.py" $stand
if ($LASTEXITCODE) { throw 'measurement' }
$inventory = Get-Content -Raw -Encoding utf8 "$stage/diagnostic/sha256.json" | ConvertFrom-Json
foreach ($file in $inventory.PSObject.Properties) {
    if ($file.Name -match '^results/(run-[12]/|comparison\.json$)') {
        if ((Get-FileHash -LiteralPath "$stand/$($file.Name)").Hash -ne $file.Value) { throw $file.Name }
    }
}
```
