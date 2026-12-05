# Проверка Desktop Lab 0.8.6

Запускайте команды из экспериментального checkout на Windows x64. Нужны Python 3.12.10 с зависимостями из `desktop/requirements.lock`, модели исходной сборки и принятые ресурсы Piper из рецепта 0.8.5. Для полного графического теста нужны микрофон, интерактивный рабочий стол, pywinauto и pywin32 в окружении проверок. Во время прогона использовался только локальный порт 41863. Предусмотрите минимум 25 ГиБ свободного пространства при одновременной сборке вариантов и проверке большой модели.

~~~powershell
$work = 'D:\SkynetVS-Lab\reproduce-086-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$null = New-Item -ItemType Directory -Path "$work\temp","$work\local","$work\cache","$work\out"
$env:TEMP = $env:TMP = $env:TMPDIR = "$work\temp"
$env:LOCALAPPDATA = "$work\local"
$env:PYINSTALLER_CONFIG_DIR = $env:PIP_CACHE_DIR = $env:XDG_CACHE_HOME = $env:NUMBA_CACHE_DIR = $env:MPLCONFIGDIR = "$work\cache"
$env:PYTHONDONTWRITEBYTECODE = '1'
$d = (Resolve-Path docs/maintenance/desktop_086).Path
& $py -B "$d/restore.py" "$work/src"
git -C "$work/src" rev-parse 'HEAD^{tree}'
& $py -B "$work/src/desktop/build.py" --models $models --voice-files $voices --output "$work/build"
& $py -B docs/maintenance/desktop_083/archive.py "$work/src" "$work/build/dist/SkynetVS" "$work/out/SkynetVS-Desktop-Lab-0.8.6.zip" "$work/out/delivery.json"
& $py -B "$work/src/desktop/package_small_model.py" "$models/model_small" "$work/out"
& $py -B "$d/test_transport.py" "$work/src" -v
& $py -B docs/maintenance/desktop_085/verify_ui.py "$work/src" "$work/ui.json"
& $py -B docs/maintenance/desktop_08b/verify_store.py "$work/src" "$work/store.json"
& $py -B docs/maintenance/desktop_08b/regress.py "$work/src" "$work/regress.json"
~~~

Восстановленное дерево должно совпасть с `delivery.json`. Повторная компиляция может изменить байты EXE и ZIP. Для проверки конкретной поставки используйте ZIP с хешем из ведомости. `$priorZip` — точный выпущенный ZIP Lab 0.8.5. `$stand` — отдельный стенд менеджера с тестовым публичным ключом и соответствующим тестовым секретом. Его можно восстановить по принятому рецепту. Драйвер проверяет, что ключ отличается от ключа выпуска Lab.

~~~powershell
& $py -B docs/maintenance/desktop_085/restore.py "$work/prior-src"
& $py -B docs/maintenance/desktop_083/build_stand.py "$work/stand" $models
$stand = "$work/stand"
& $py -B "$d/make_fixtures.py" --src "$work/src" --work $work --stand $stand --models $models --voices $voices
$model = (Get-Item "$work/out/model-*.zip").FullName
& $qa -B "$d/verify.py" --src "$work/src" --prior-src "$work/prior-src" --stand $stand --prior $priorZip --target $candidateZip --next "$work/measure.zip" --large "$models/model_large" --model $model --ui-fixture "$work/ui.zip" --run "$work/accept"
~~~

Для быстрой повторной приёмки на исходном ПК сохранились точные `measure.zip` и `ui.zip` в папке `fixtures` рядом с папкой `candidate`. Скрипт создаёт отдельную копию менеджера и тестовые профили внутри нового каталога `--run`. Результаты отдельных операций находятся в `results.json`. Проверки через UI Automation обращаются только к дочернему процессу тестового менеджера.

## Подготовка отдельного тестового каталога

Сервер использует прежний подписанный `lab/release.json` и `lab/package.zip`. Клиенты 0.8.6 могут запросить дополнительный файл. Его имя содержит полные SHA-256 целевого и исходного ZIP, расположенные в этом порядке. Создавайте файл в стенде по точным байтам обоих архивов и размещайте только после успешной генерации. Для независимой выдачи малой Vosk поместите в эту же тестовую папку `model-<идентификатор списка файлов>.zip` из поставки. Ключи подписи серверу не требуются.

~~~powershell
$from = (Get-FileHash $baseZip -Algorithm SHA256).Hash.ToLowerInvariant()
$to = (Get-FileHash $targetZip -Algorithm SHA256).Hash.ToLowerInvariant()
& $py -B server/desktop_updates/make_delta.py $baseZip $targetZip "$work/out/$to-$from.delta"
~~~

Проверенный путь 0.8.5 → 0.8.6 обходится без дельты. На постоянном Docker-сервере выдача дельт и отдельного пакета модели потребует обновления только образа сервиса обновлений с новым `serve.py`. В этом этапе обработчик проверен на отдельном HTTP-сервере Windows. Развёртывание образа и подписание выпуска в постоянный канал требуют отдельного решения владельца.

