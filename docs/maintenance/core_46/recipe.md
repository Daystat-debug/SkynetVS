# Воспроизведение Core 0.46

Коммит `7dc0707f2c8844df9b562d0742bdaec335d4d7c4` фиксирует рубрики, входы, автора слепого чтения, предобработку, модели, инструкции, бюджеты и проверку до начала сравнительных измерений. Для проверки итогового архива нужен checkout итогового checkpoint.

## Проверить опубликованный результат без GPU

Запустить в корне репозитория. Первая команда заново строит графы по исходным ответам, применяет фильтр и воспроизводит сводку. Точка в аргументе обозначает текущий каталог и в режиме verify не используется для данных. Вторая команда независимо обходит ссылки через владельцев и сравнивает каждый исторический граф baseline и его решение с архивом 0.45.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -I -S -B -X utf8 tools/eval_core46.py . verify
if ($LASTEXITCODE) { throw 'Расхождение первичного оценщика' }
& $py -I -S -B -X utf8 tools/audit_core46.py
if ($LASTEXITCODE) { throw 'Расхождение независимого обхода' }
& $py -I -S -B -X utf8 tools/diagnose_core46.py verify
if ($LASTEXITCODE) { throw 'Расхождение диагностики компонентов' }
```

[Выводы и отсчёты памяти](records.json.gz) · [Графы и построчные решения](scores.json.gz) · [Сводка](summary.json)

## Повторить локальный вывод

Создать новый каталог на D: с подкаталогами `tmp`, `cache`, `models`, `runtime`, `runs`. Для двух измеряемых моделей достаточно одного файла на модель. Скопировать проверенный Vulkan runtime b11960 и имеющуюся Qwen из установленного пилота. Для Nemotron использовать закреплённый файл по ссылке в инвентаризации, скачать только в models. Локальные имена для драйвера — `qwen.gguf` и `nemotron.gguf`. Драйвер проверяет полный SHA-256 перед каждым сеансом. Проверить DLL и EXE по ведомости runtime. При повторном слепом чтении дополнительно нужен файл `review.gguf`. В архиве рецензента уже сохранены первоначальная и итоговая редакции вопросов. [Точные источники и лицензии](inventory.md) · [Протокол измерения](protocol.md)

```powershell
$stand = 'D:\SkynetVS-Lab\core-46-replay'
$env:TEMP = $env:TMP = $env:TMPDIR = "$stand\tmp"
$env:PIP_CACHE_DIR = $env:PYTHONPYCACHEPREFIX = "$stand\cache"
$py = '.\.venv\Scripts\python.exe'
foreach ($panel in 'primary','repeat') {
    & $py -I -B -X utf8 tools/eval_core46.py $stand $panel
    if ($LASTEXITCODE) { throw "Сбой baseline $panel" }
}
foreach ($run in 'qwen primary','nemotron primary','nemotron repeat','qwen repeat') {
    $parts = $run.Split(' ')
    & $py -I -B -X utf8 tools/run_core46_local.py $stand @parts
    if ($LASTEXITCODE) { throw "Сбой $run" }
}
```

Каждая команда создаёт новый каталог своего сеанса и не перезаписывает существующий. Первичные обращения вместе с исторической диагностикой перемешаны. Первое и повторное измерения используют отдельные процессы. Для пересчёта результатов нового опыта используйте копию checkout на D: и шаг `tools/eval_core46.py $stand score` только в ней: этот шаг записывает новые scores, records и summary в исследовательский каталог репозитория. Время и показания памяти зависят от состояния ПК. Для сравнения выводов между машинами используйте графы и решения по каждому ID.
