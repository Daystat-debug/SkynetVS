# Воспроизведение Core 0.49

Понадобятся локальный checkout экспериментальной ветки с Git-объектами основания, CPython 3.12.10 и psutil 7.2.1 из прежнего стенда. Для пересчёта по архиву GPU и новая генерация не нужны. Команды выполняются из корня checkout.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -I -S -B -X utf8 tools/material_core49.py verify
if ($LASTEXITCODE) { throw 'Изменились тело функции, зависимости или результат исполнения' }
& $py -I -S -B -X utf8 tools/audit_core49.py . novelty verify
if ($LASTEXITCODE) { throw 'Расхождение при проверке новизны' }
foreach ($panel in 'debug','control') {
    & $py -I -B -X utf8 tools/run_core49.py . verify $panel
    if ($LASTEXITCODE) { throw "Расхождение запросов $panel" }
    & $py -I -S -B -X utf8 tools/score_core49.py . $panel verify
    if ($LASTEXITCODE) { throw "Расхождение прогноза, разметки или агрегатов $panel" }
    & $py -I -S -B -X utf8 tools/audit_core49.py . $panel verify
    if ($LASTEXITCODE) { throw "Расхождение режима или числа вызовов $panel" }
}
```

Первая команда порождает новый дочерний процесс, извлекает определения из Git по фиксированному адресу и повторяет все вызовы. Ответы моделей никогда не передаются в исполнитель. Проверка модели по архиву восстанавливает все сообщения R и O из точного текста A. Проверка оценщика также сверяет каждое посчитанное объяснение с анонимно предъявленным текстом. [Локаторы и код](sources.json) · [Наблюдения](observations.json) · [Проверочные результаты](targets.json) · [Первичные контрольные запросы и ответы](control-raw.json.gz) · [Ключ раскрытия](control-key.json)

## Повторный запуск локальных моделей

На D: подготовить отдельный каталог с пустыми runs, review, tmp, cache, а также каталогами models и runtime с прежними проверенными весами qwen.gguf и nemotron.gguf и 53 файлами Vulkan runtime. Каталог выполненного опыта — `D:\SkynetVS-Lab\core-49-92246517`. В нём GGUF и бинарные файлы доступны по жёстким ссылкам. До подготовки было свободно 76 558 213 120 байт, план дополнительного объёма — менее 1 ГиБ. [Ревизии, лицензии и параметры](../core_46/inventory.md) · [Хеши предъявленных бинарных файлов и состояние памяти](runtime-audit.json)

```powershell
$stand = 'D:\SkynetVS-Lab\core-49-replay'
$env:TEMP = $env:TMP = $env:TMPDIR = "$stand\tmp"
$env:PIP_CACHE_DIR = $env:PYTHONPYCACHEPREFIX = "$stand\cache"
& $py -I -B -X utf8 tools/audit_core49.py $stand runtime verify
if ($LASTEXITCODE) { throw 'Расхождение весов, runtime или памяти' }
foreach ($panel in 'debug','control') {
    foreach ($model in 'qwen','nemotron') {
        & $py -I -B -X utf8 tools/run_core49.py $stand $model $panel
        if ($LASTEXITCODE) { throw "$model $panel" }
    }
}
```

Для независимого нового архива применять `tools/run_core49.py $stand record $panel` в отдельном экспериментальном checkout на D: без выходных файлов этого повтора. Команда `tools/score_core49.py $stand $panel blind` создаёт слепую ведомость и отдельный закрытый ключ в каталоге review стенда. Рецензент получает только ведомость. После записи оценок ключ копируют в каталог результатов под именем `<panel>-key.json`. Затем `tools/score_core49.py $stand $panel record` пересчитывает прогнозы, сравнивает ветви и сохраняет агрегаты. Срочные изменения настроек или подмена ответов нарушили бы сравнимость с первоначальным прогоном. [Исходный протокол](protocol.md) · [Анонимные объяснения](control-blind.json) · [Оценки рецензента](control-ratings.json)
