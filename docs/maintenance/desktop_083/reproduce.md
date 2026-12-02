# Воспроизведение кандидата 0.8.3

Запуск из корня экспериментального checkout на Windows x64. Требуются CPython 3.12.10 с зависимостями `desktop/requirements.lock`, отдельный интерпретатор QA с pywinauto и pywin32, интерактивный рабочий стол, микрофон и аудиовыход. Для системных голосов нужен русский голосовой пакет Windows, для Светланы — доступ к сервису Edge. Указать пути к этим интерпретаторам в `$py` и `$qa`. В `$models` указать каталог принятых моделей Desktop, в `$voices` — проверенные piper.zip, ruslan.onnx и ruslan.onnx.json из [ведомости входных данных](../desktop_08a/inputs.json).

~~~powershell
$d = (Resolve-Path docs/maintenance/desktop_083).Path
$work = Join-Path $env:TEMP ('sky083-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null
& $py -B "$d/restore.py" "$work/src"
git -C "$work/src" rev-parse 'HEAD^{tree}'
& $py -B "$work/src/desktop/build.py" --models $models --voice-files $voices --output "$work/build"
$app = "$work/build/dist/SkynetVS"
& $py -B "$d/archive.py" "$work/src" $app "$work/rebuilt.zip" "$work/rebuilt.json"
& $py -B "$d/verify_voices.py" "$work/src" $app "$work/samples" "$work/voices.json"
& $py -B "$d/edge_sample.py" "$work/src" "$app/SkynetVS.exe" "$work/samples/svetlana.mp3" "$work/edge.json"
& $qa -B "$d/verify_speech.py" "$app/SkynetVS.exe" "$work/speech.json"
& $qa -B "$d/local_regression.py" "$app/SkynetVS.exe" "$work/local.json"
& $qa -B docs/maintenance/desktop_08a_settings/verify_windows_cancel.py "$app/SkynetVS.exe" "$work/windows.json"
~~~

Восстановление сверяет исходное дерево. Хеш независимо собранного ZIP может отличаться. Для повторения сквозного испытания использовать именно поставленный ZIP из delivery.json в `$zip`. Стенд сначала активирует независимый слот 0.6.3 у базового приложения 0.6.2 менеджера 0.6.5. Отдельная временная пара ключей и порт 41863 действуют только на стенде. Единственные изменения двух исторических исходных деревьев при сборке стенда — публичный ключ Lab и порт.

~~~powershell
& $py -B "$d/build_stand.py" "$work/stand" $models
$stand = "$work/stand"
& $py -B "$d/archive.py" "$stand/manager" "$stand/previous-build/dist/SkynetVS" "$work/prior.zip" "$work/prior.json"
& $qa -B "$d/verify_slots.py" "$stand/manager-build/dist/SkynetVS/SkynetVS.exe" $zip "$work/prior.zip" "$work/prior.json" "$stand/test.secret" "$work/cycle.json" "$work/cycle"
& $py -B "$d/verify_authority.py" "$work/src" $zip "$work/cycle/catalog/lab/release.json" "$work/authority.json"
& $qa -B "$d/native_buttons.py" calibrate $stand "$work/cycle" "$work/cal" "$work/buttons.json" "$work/cal.json"
& $py -B "$d/native_buttons.py" native $stand "$work/cycle" "$work/native" "$work/buttons.json" "$work/native.json"
& $qa -B "$d/native_buttons.py" recover-calibrate $stand "$work/cycle" "$work/base-cal" "$work/basebuttons.json" "$work/base-cal.json"
& $py -B "$d/native_buttons.py" recover-native $stand "$work/cycle" "$work/recovery" "$work/basebuttons.json" "$work/recovery.json"
~~~

Сетевые испытания проводить последовательно, на свободном порту, в течение часа действия тестового решения. Перед повтором использовать новый рабочий каталог. Положение кнопок калибруется на одноразовом экземпляре. Рабочий процесс следующей серии получает обычные сообщения кнопок мыши в принадлежащее ему окно через Win32. Включение доступности UI Automation на этом процессе меняет условия испытания. Результат перехода указан в JSON в поле `activated`.

Для проверки подлинной установки воспроизводится принятая конфигурация настоящего установленного менеджера. Скрипт проверяет SHA менеджера, копирует только ранее подписанный слот в новый лабораторный каталог, проверяет архив и каждый файл, затем выполняет три запуска на новом профиле. Устаревший бинарник 0.6.3 на данной машине при остановке без UI Automation возвращал код access violation. Подробности представлены в installed.json.

~~~powershell
& $py -B docs/maintenance/desktop_install_fix/restore.py lab "$work/realbase"
& $py -B "$d/installed.py" "$work/realbase" "$work/exact" "$work/installed.json"
~~~

В восстановленном дереве также прогнаны `tools.eval_tts_settings`, `tools.eval_tts_runtime`, `tools.eval_tts_lifecycle`, `tools.eval_tts_health_runtime`, `tools.eval_speech_interrupt`, `tools.eval_speech_io`, `tools.test_desktop_spoken_commands` и `tools.eval_runtime_architecture_audit` через `$py -B -m`. Две адресные проверки ManagedSpeech на истечение бюджета и отмену до запуска берутся из desktop_06_stability/test_speech_policy.py.
