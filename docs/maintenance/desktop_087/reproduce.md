# Воспроизведение Desktop 0.8.7

На Windows x64 нужны принятые зависимости CPython 3.12.10 из `desktop/requirements.lock`, ресурсы моделей и Piper из рецепта 0.8.6, MSVC x64 и Windows SDK. На испытательном ПК использовались MSVC 14.50 и SDK 10.0.26100. Для живого захвата нужны интерактивный рабочий стол, устройство ввода и устройство воспроизведения. Подготовьте минимум 25 ГиБ под одновременные сборки, слоты и модели. Укажите `$py`, `$models`, `$voices` и запустите команды из корня экспериментальной ветки. [Рецепт исходного этапа](../desktop_086/reproduce.md)

~~~powershell
$work = 'D:\SkynetVS-Lab\reproduce-087-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$null = New-Item -ItemType Directory -Path "$work\temp","$work\local","$work\cache","$work\out"
$env:TEMP = $env:TMP = $env:TMPDIR = "$work\temp"
$env:LOCALAPPDATA = "$work\local"
$env:PYINSTALLER_CONFIG_DIR = $env:PIP_CACHE_DIR = $env:XDG_CACHE_HOME = $env:NUMBA_CACHE_DIR = $env:MPLCONFIGDIR = "$work\cache"
$env:PYTHONDONTWRITEBYTECODE = '1'
$d = (Resolve-Path docs/maintenance/desktop_087).Path
& $py -B "$d/restore.py" "$work/src"
git -C "$work/src" rev-parse 'HEAD^{tree}'
& $py -B "$work/src/desktop/build.py" --models $models --voice-files $voices --output "$work/build"
& $py -B docs/maintenance/desktop_083/archive.py "$work/src" "$work/build/dist/SkynetVS" "$work/out/SkynetVS-Desktop-Lab-0.8.7.zip" "$work/out/delivery.json"
~~~

Восстановленное дерево должно совпасть с `delivery.json`. Для независимой приёмки конкретной поставки используйте сохранённый ZIP из ведомости. Пересборка создаёт новые бинарные файлы. Можно распаковать ZIP кандидата в стенд и назначить `$app` путь к каталогу с `SkynetVS.exe`. Для запуска готового приложения в изолированном профиле сначала импортируйте проверенную малую Vosk из поставки 0.8.6.

~~~powershell
$app = "$work/build/dist/SkynetVS"
& "$app/SkynetVS.exe" --import-small-vosk $smallModelZip
& "$app/SkynetVS.exe" --profile "$work/local/SkynetVS-Profiles/lab/qa"
~~~

## Захват и воспроизведение

Для акустической проверки произнесите голосовые команды, откройте результат системным проигрывателем и проверьте слышимость собственной речи и звука воспроизведения. Проверьте остановку из трея со свёрнутым главным окном. Очистите поле папки и отмените системный диалог после остановки. Откройте сохранённый файл кнопкой папки несохранённых записей.

Следующий драйвер открывает видимую тестовую сцену и индикатор. Он снимает показатели одного процесса захвата раз в секунду и одновременно подаёт поток физического микрофона отдельному экземпляру Vosk. Выбирайте новый пустой каталог для каждого прогона. Для синхронизации драйвер трижды включает белый фон и проигрывает тон 613 Гц. В исходном измерении сравнивали первый светлый кадр в верхнем левом углу и превышение 45% пиковой амплитуды тона по окнам 10 мс. Разницу умножали на 1000 для перевода в миллисекунды.

~~~powershell
& $py -B "$d/verify_capture.py" --src "$work/src" --app $app --models $models --work "$work/video" --mode screen --seconds 120
& $py -B "$d/verify_capture.py" --src "$work/src" --app $app --models $models --work "$work/audio" --mode audio --seconds 300
& $py -B docs/maintenance/desktop_08b/regress.py "$work/src" "$work/regression.json"
& $py -B docs/maintenance/desktop_085/verify_ui.py "$work/src" "$work/ui.json"
~~~

## Обновление

Понадобятся точный принятый ZIP 0.8.6, его восстановленные исходники, точный кандидат 0.8.7 и тестовый менеджер из рецепта 0.8.6. Драйвер использует локальный порт 41863, тестовый ключ и отдельную копию менеджера. Он измеряет тела HTTP-ответов при записи в сокет, проверяет SHA-256 восстановленного ZIP и дожидается готовности его EXE.

~~~powershell
& $py -B docs/maintenance/desktop_086/restore.py "$work/prior-src"
& $py -B "$d/verify_update.py" --run "$work/transport" --src "$work/src" --prior-src "$work/prior-src" --stand $stand --prior $accepted086 --target $candidate087
~~~

На исходном ПК точные ZIP и дельта доступны в каталогах поставок на D:. В `D:\SkynetVS-Lab\desktop-087-20261203` оставлены также локальные записи, автономные сценарии использованных испытаний и исходные измерения. Для повторного запуска сценария, который обращается к `final-build/dist/SkynetVS`, распакуйте ZIP кандидата в `final-build/dist`. Исходные профили испытаний содержат собственные записи и настройки.
