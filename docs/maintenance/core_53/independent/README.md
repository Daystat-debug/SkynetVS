# Core 0.53 · самостоятельное измерение

10 декабря 2026 года выполнены 132 запланированных вызова CLI на реализации `ce802a464bc41929b9256efd7c18ab61a9383c1c`. Каждый из двух повторов включает 32 исходных вопроса в двух режимах и два ответа на уточнение. Все процессы завершились с кодом 0 и пустым stderr. У всех 66 пар совпали байты stdout, JSON и байты stderr. [Сравнение повторов](results/comparison.json) · [Первый повтор](results/run-1) · [Второй повтор](results/run-2)

## Наблюдаемые состояния

| Испытания одного повтора | Результат CLI |
|---|---|
| Baseline 0.52, исходные вопросы | Все 32 вернули `insufficient`. |
| Самостоятельный 0.53, исходные вопросы | 16 `proved`, 1 `unproved` (Q18, `unresolved_competitor`), 15 `not_attempted`. |
| Языковое решение до доказательства, те же 32 вопроса | 17 `unique`, 8 `unparsed`, 2 `missing`, 2 `ambiguous`, 2 `unknown_concept`, 1 `unsupported`. |
| Q11 и Q24 после единственного предусмотренного ответа | На исходном вопросе оба вернули `missing`. После ответа оба вернули `unique / proved`. |

На исходном вопросе `proved` вернули Q02, Q03, Q04, Q05, Q06, Q08, Q09, Q10, Q12, Q14, Q15, Q16, Q17, Q21, Q28 и Q29. Это состояние доказательства для канонической формулировки. Зачёт полного ответа на исходный вопрос, контрастных пар, специальных исходов и корректности уточнений требует независимой оценки смысла по закрытой рубрике. [Контракт и критерии](../contract.md) · [Q18](results/run-1/Q18-independent.stdout) · [Исходный Q11](results/run-1/Q11-independent.stdout) · [Q11 после уточнения](results/run-1/Q11-reply.stdout) · [Исходный Q24](results/run-1/Q24-independent.stdout) · [Q24 после уточнения](results/run-1/Q24-reply.stdout)

## Фиксация и входы

До измерения отдельный коммит зафиксировал предварительный PASS ревьюера и SHA-256 закрытого дополнения. Для этого этапа использован переданный открытый ZIP. Содержимое закрытых материалов в измерение не поступало. [Запись до измерения](preflight.md) · [Коммит фиксации](https://github.com/Daystat-debug/SkynetVS/commit/49f2d093ca67f27753d1a916816d33dc4470a8a9)

| Материал | SHA-256 |
|---|---|
| [Переданный корпус](Core53-independent-input.zip), проверен по байтам | `5cbcb1bde9d3f8aa291213dd6cff43b71cb06a0b94c8b4ead5937ebf6b77f138` |
| Закрытая рубрика, хеш из задания | `8ce77b3ae99e80661f9d520b7ca8dc7de28c6dfa184e98d4593010d38a929307` |
| Закрытый диагностический архив, хеш из задания | `4473c6414f1d88b7ac990a2034661610507b013296dd0e935cefad0ba40fa8ec` |
| Дополнение к рубрике, хеш из подтверждения владельца | `3e74fcb5560e69cff47c15d14d09c9af09d7354409fb8062654dffe1281139c2` |

Сверены 72/72 позиции внутренней ведомости ZIP. В отдельной bare-базе на D: восстановлены три снимка из `snapshot.bundle`. Для каждого снимка проверены полное дерево Git и байты каждого исходника (всего 35). У всех 32 задач манифест совпал с деревом указанного коммита. До и после двух серий проверены SHA и чистота checkout реализации и SHA-256 всех извлечённых файлов, включая саму ведомость.

Фактические аргументы, пути, время, версии среды, хеши входов и обоих потоков, коды завершения и Git blob каждого исходника сохранены в журнале. Основной процесс получал абсолютный путь к задаче и `GIT_DIR` отдельной базы корпуса. Ответ на уточнение передавался одним аргументом. [Журнал 132 процессов](results/processes.json) · [Ведомость материалов](sha256.json)

## Регрессия

Все восемь команд завершились с кодом 0. Для контроля 0.51 совпала 81/81 позиция прежней ведомости потоков и сравнения повторов, для 0.52 — 105/105. Распакованные трассы 24 открытых вопросов и 33 прежних входов через 0.53, а также трассы 12 адресных проверок неоднозначности побайтно совпали с заморозкой. Сводка открытой серии также совпала с Git-байтами `scores.json`. В Windows-checkout текстовые файлы имели окончания строк CRLF, поэтому для сравнения сводки использован blob замороженного коммита. Архив содержит журналы двух прежних контролей и их первичные потоки, трассы открытых и адресных проверок 0.53. [Команды и результаты сравнения](regression.json) · [Первичные материалы регрессии](regression.zip)

## Воспроизведение самостоятельной серии

Из корня опубликованного checkpoint на Windows с CPython 3.12.10 и Git создайте новый стенд. При исходном прогоне на D: было свободно 70,52 ГиБ. Для регрессии используйте отдельный каталог и рецепт замороженной реализации. [Скрипт измерения](measure.py) · [Рецепт регрессии на проверенном SHA](https://github.com/Daystat-debug/SkynetVS/blob/ce802a464bc41929b9256efd7c18ab61a9383c1c/docs/maintenance/core_53/README.md#данные-и-воспроизведение)

```powershell
$ErrorActionPreference = 'Stop'
$pkg = 'docs/maintenance/core_53/independent'
$stand = 'D:/SkynetVS-Lab/core53-independent-replay'
if (Test-Path -LiteralPath $stand) { throw 'Нужен новый каталог стенда' }
New-Item -ItemType Directory -Path "$stand/tmp" | Out-Null
$env:TEMP = "$stand/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PIP_CACHE_DIR = "$stand/tmp/pip"
Copy-Item -LiteralPath "$pkg/Core53-independent-input.zip" -Destination $stand
git clone --local --shared --no-checkout . "$stand/implementation"
if ($LASTEXITCODE) { throw 'clone' }
git -C "$stand/implementation" config core.autocrlf false
if ($LASTEXITCODE) { throw 'config' }
git -C "$stand/implementation" checkout --detach ce802a464bc41929b9256efd7c18ab61a9383c1c
if ($LASTEXITCODE) { throw 'checkout' }
& .\.venv\Scripts\python.exe -I -S -B -X utf8 "$pkg/measure.py" $stand
if ($LASTEXITCODE) { throw 'measurement' }
$inventory = Get-Content -Raw -Encoding utf8 "$pkg/sha256.json" | ConvertFrom-Json
foreach ($file in $inventory.PSObject.Properties) {
    if ($file.Name -match '^results/(run-[12]/|comparison\.json$)') {
        if ((Get-FileHash -LiteralPath "$stand/$($file.Name)").Hash -ne $file.Value) { throw $file.Name }
    }
}
```
