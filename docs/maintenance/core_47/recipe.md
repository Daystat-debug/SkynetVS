# Воспроизведение Core 0.47

Основание — `ef1be396621631c698309572f9daf60a17d230dc`. Коммит `d388fce101f1e6edac67d52f0869e2ba74f23dae` фиксирует алгоритмы, инструкции, бюджеты и правила выбора политики. В `fce5da1539531e892bee0b0677a3dbd3ffe82727` записаны новые вопросы и рубрики. Коммит `ff28b667ccfff694e824c387955e02f3a87f930e` фиксирует выбранные правила хоста до измерения на новой серии. В `be28ea737f4cf1fb1a85d4d7c5c99909da95b8a6` записана оценка всех 120 пересказов до итоговой формализации. Исходные параметры и старые ответы находятся в принятом дереве 0.46. [Исходная ведомость](../core_46/sha256.json) · [Протокол](protocol.md)

## Пересчёт из архива

Из корня итогового checkout с CPython 3.12.10 и psutil 7.2.1 выполнить команды ниже. Пересчёт использует исходные финальные тексты моделей и замороженные параметры. Решения по свободному тексту перечитываются из ручных ведомостей. Записанные время и память относятся к измерительному запуску.

```powershell
$py = '.\.venv\Scripts\python.exe'
foreach ($panel in 'diagnostic','calibration','control') {
    & $py -I -B -X utf8 tools/eval_core47.py . $panel verify
    if ($LASTEXITCODE) { throw "Расхождение при формализации $panel" }
    & $py -I -S -B -X utf8 tools/audit_core47.py $panel verify
    if ($LASTEXITCODE) { throw "Расхождение чтений или графов $panel" }
}
& $py -I -B -X utf8 tools/check_core47_inputs.py verify
if ($LASTEXITCODE) { throw 'Изменились входы или происхождение' }
& $py -I -S -B -X utf8 tools/analyze_core47_losses.py verify
if ($LASTEXITCODE) { throw 'Расхождение потерь' }
```

Команда `tools/audit_core47.py control blind` показывает ответы без названий моделей. В каждой строке [ведомости чтения](control-reading.txt) записаны ID вопроса, слепая метка, три бита и причина снятия балла. Независимый обход графов проверяет каждый статус принятия и заново сравнивает координаты и семантические пути. [Первичные ответы и ресурсы](control-raw.json.gz) · [Фрагменты, свидетельства и решения](control-scores.json.gz) · [Происхождение записей](input-audit.json)

Контрольные суммы в ведомости относятся к байтам Git. Для проверки выполните из корня опубликованного checkpoint следующую команду CPython. Она читает каждый файл непосредственно из HEAD, в том числе при включённом в checkout преобразовании окончаний строк. [Ведомость SHA-256](sha256.json)

```powershell
@'
import hashlib, json, subprocess
def blob(path):
    return subprocess.check_output(["git", "show", "HEAD:" + path])
files = json.loads(blob("docs/maintenance/core_47/sha256.json"))["git_blobs"]
for path, spec in files.items():
    data = blob(path)
    assert len(data) == spec["bytes"] and hashlib.sha256(data).hexdigest() == spec["sha256"], path
print(len(files), "OK")
'@ | & $py -I -S -B -
```

## Повторный запуск моделей

На D: создать отдельный пустой стенд с каталогами models, runtime, runs, cache и tmp. Использовать прежние GGUF, сверенные с опубликованными SHA-256, и копию 53 файлов Vulkan runtime из 0.46. В этой работе для GGUF использованы жёсткие ссылки на том же диске. Уникальные байты весов на диске не дублируются. Локальные имена — qwen.gguf и nemotron.gguf. На первоначальной инвентаризации свободно 76 688 076 800 байт, план дополнительного места менее 1 ГиБ. Копия runtime занимает 105 017 629 байт. Стенд — Ryzen 7 9800X3D, Windows 11 Pro, 31,11 ГиБ видимой RAM, RTX 5070 Ti, драйвер 610.88. На входе 13 800 МиБ свободной VRAM из 16 303 МиБ. [Модели, лицензии и контрольные суммы](../core_46/inventory.md) · [Ведомость runtime](../core_46/runtime-files.json)

```powershell
$stand = 'D:\SkynetVS-Lab\core-47-replay'
$env:TEMP = $env:TMP = $env:TMPDIR = "$stand\tmp"
$env:PIP_CACHE_DIR = $env:PYTHONPYCACHEPREFIX = "$stand\cache"
$py = '.\.venv\Scripts\python.exe'
foreach ($panel in 'diagnostic','calibration') {
    foreach ($model in 'qwen','nemotron') {
        & $py -I -B -X utf8 tools/run_core47.py $stand $model $panel fragments prose direct thinking
        if ($LASTEXITCODE) { throw "$model $panel" }
    }
}
foreach ($model in 'qwen','nemotron') {
    & $py -I -B -X utf8 tools/run_core47.py $stand $model control prose
    if ($LASTEXITCODE) { throw "$model prose" }
}
foreach ($model in 'qwen','nemotron') {
    & $py -I -B -X utf8 tools/run_core47.py $stand $model control literal46 direct fragments thinking
    if ($LASTEXITCODE) { throw "$model control" }
}
```

Драйвер создаёт новый каталог для каждого запуска. Для формирования нового архива применять `record` в отдельном экспериментальном checkout на D: с отсутствующими файлами результатов этого повтора. Для диагностического literal46 оценщик повторно использует 12 оригинальных ответов каждого соперника из 0.46. У нового сеанса могут отличаться генерация и время. Первичный архив остаётся эталоном пересчёта.
