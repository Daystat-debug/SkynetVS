# Воспроизведение Core 0.48

Основание — `4636e2267f66a56abef64a1ddf177b8ee7075524`. Коммит `565a829f024effc45f4f629c0e5d90fe1cb60620` фиксирует корпус, рубрики, выборки исходников, алгоритмы, инструкции, бюджеты и критерии до модельных измерений. Для воспроизведения нужен Git-репозиторий с этим основанием и CPython 3.12.10 с psutil 7.2.1. Исследуемые модули разбираются через AST из неизменяемых Git-объектов. [Публичные пакеты](packets.json) · [Рубрики оценщика](rubrics.json) · [Протокол измерения](protocol.md)

## Пересчёт по сохранённым первичным ответам

Из корня опубликованного checkpoint выполнить команды ниже. Первая команда заново строит пакет и простые трактовки, восстанавливает каждый модельный запрос по хешу и повторяет штатное доказательство и допуск. Вторая пересчитывает оценки из индивидуальной ведомости. Третья сверяет происхождение всех 128 фрагментов, отбрасывание поддельных ссылок, старые вопросы и состояние подтверждённой памяти.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -I -B -X utf8 tools/run_core48.py . verify context
if ($LASTEXITCODE) { throw 'Пакеты или доказательства различаются' }
& $py -I -S -B -X utf8 tools/score_core48.py context verify
if ($LASTEXITCODE) { throw 'Расхождение при подсчёте' }
& $py -I -S -B -X utf8 tools/audit_core48.py context verify
if ($LASTEXITCODE) { throw 'Расхождение при аудите' }
```

Команда `tools/score_core48.py context blind` показывает ответы и выданные факты под слепыми метками. Три бита в ведомости соответствуют объекту, отношению и условиям. Отдельная колонка отмечает объём доказательного ответа или чужое утверждение. В первичном архиве сохранены точные финальные ответы, причины остановки, время, токены и выборки RSS процесса и общей занятой VRAM. [Первичные ответы](context-raw.json.gz) · [Трактовки, ссылки и следы исполнителя](context-records.json.gz) · [Индивидуальные оценки](context-ratings.txt) · [Сводка и оценки по вопросам](context-summary.json)

## Новый прогон

На D: создать отдельный стенд с каталогами models, runtime, runs, cache и tmp. В models поместить принятые `qwen.gguf` и `nemotron.gguf`, в runtime — 53 проверенных файла llama.cpp Vulkan из 0.46. Перед запуском проверить хеши runtime. Изолированный драйвер открывает процессы только в пределах нового стенда. Для выполненного опыта использованы жёсткие ссылки на том же диске. При 76,5 ГБ свободного места оценка дополнительных данных была менее 1 ГиБ. [Модели, лицензии и SHA-256](../core_46/inventory.md) · [Хеши runtime](../core_46/runtime-files.json)

```powershell
$stand = 'D:\SkynetVS-Lab\core-48-replay'
$env:TEMP = $env:TMP = $env:TMPDIR = "$stand\tmp"
$env:PIP_CACHE_DIR = $env:PYTHONPYCACHEPREFIX = "$stand\cache"
$py = '.\.venv\Scripts\python.exe'
foreach ($file in (Get-Content docs/maintenance/core_46/runtime-files.json -Raw | ConvertFrom-Json)) {
    if ((Get-FileHash -LiteralPath (Join-Path "$stand\runtime" $file.file)).Hash -ne $file.sha256) { throw $file.file }
}
foreach ($phase in 'initial','context') {
    foreach ($model in 'qwen','nemotron') {
        & $py -I -B -X utf8 tools/run_core48.py $stand $model $phase
        if ($LASTEXITCODE) { throw "$phase $model" }
    }
}
```

Для записи нового архива применять `record` в отдельном экспериментальном checkout на D: без файлов результатов этого повтора. Исходные ведомости ходов служат материалом для независимой приёмки. Медианы и p95 относятся к первоначальному прогону.
