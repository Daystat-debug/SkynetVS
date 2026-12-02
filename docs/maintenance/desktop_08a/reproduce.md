# Воспроизведение Desktop 0.8A

Использовать Windows x64, интерактивный рабочий стол, включённый аудиовыход и отдельные временные каталоги. Запускать команды из корня экспериментального checkout на опубликованном checkpoint. Для быстрого прослушивания готовый ZIP достаточно распаковать полностью и открыть Listening/index.html. Для запуска приложения использовать Start-Lab.cmd.

## Дерево и сборка

В примере `$research` — интерпретатор отдельного лабораторного venv CPython 3.12.10 с torch 2.15.0 CPU, numpy 2.4.1, av 16.1.0, psutil 7.2.1, edge-tts 7.3.1 и PyAudioWPatch 0.2.12.9. `$buildPython` — отдельный CPython 3.12.10 с зависимостями из desktop/requirements.lock восстановленного дерева. Для сборки модель намерений и малая Vosk берутся из принятого комплекта Desktop. Указать их родительский каталог _internal/models в `$models`. Сборщик сверяет все ресурсы с исходными SHA.

~~~powershell
$d = (Resolve-Path docs/maintenance/desktop_08a).Path
$work = Join-Path $env:TEMP ('sky-08a-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null
& $research -B "$d/restore.py" "$work/src"
git -C "$work/src" rev-parse 'HEAD^{tree}'
$inputs = Get-Content "$d/inputs.json" -Raw | ConvertFrom-Json
foreach ($item in $inputs.PSObject.Properties) {
    $out = Join-Path $work $item.Name
    curl.exe --fail --location --output $out $item.Value.url
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash $out).Hash -ne $item.Value.sha256) { throw $item.Name }
}
& $buildPython -B "$work/src/desktop/build.py" --models $models --voice-files $work --output "$work/build"
$exe = "$work/build/dist/SkynetVS/SkynetVS.exe"
~~~

База Lab 0.6.2 имеет дерево `71b3c91860829f79f0a6ff2925aed549c052f30b`. После применения патча обязательно дерево `25698bd4fbd6c36e6dceb3c55a51a84b294701f4`. Дата и автор локального восстановительного коммита могут отличаться. SHA конкретной поставленной сборки, её исходного коммита и архива — в [ведомости](delivery.json). Рецепт обеспечивает восстановление дерева и проверку входных файлов. Побитовая идентичность независимо собранных EXE не проверялась.

## Сравнение звука

Для штатного онлайн-маршрута `$oldExe` — оригинальный Lab EXE 0.6.2 с SHA-256 `c63005df20ef67f27a4f70b3a301a9d9291e5ab1d997703c28354a09d28cbaf4`, `$oldSrc` — источники соответствующего дерева. При необходимости восстановить их командой `& $research -B docs/maintenance/desktop_06_stability/restore.py "$work/old" --lane lab`. Для исследования нужен тихий аудиовыход. Не отключать его и не проигрывать параллельно музыку. Веб-запросы Edge отправляют только три опубликованные тестовые фразы. Сетевой результат может отличаться.

~~~powershell
$common = @('--baseline',$oldExe,'--baseline-src',$oldSrc,'--candidate',$exe,'--silero',"$work/v5_6_ru.pt")
& $research -B "$d/measure.py" @common --out "$work/final"
& $research -B "$d/measure.py" @common --out "$work/others" --voices irina baya eugene aidar --irina "$work/irina.onnx" --repeats 1
& $research -B "$d/warm_silero.py" "$work/v5_6_ru.pt" "$work/warm.json"
# Дополнительная попытка нужна только при отсутствии успешного третьего образца Edge.
& $research -B "$d/supplement.py" $oldExe "$work/supplement"
New-Item -ItemType Directory "$work/samples" | Out-Null
pwsh -NoProfile -File "$d/sapi_examples.ps1" -Destination "$work/samples"
& $research -B "$d/listening.py" $work "$work/Listening"
~~~

В основной серии каждый синтез и каждый плеер запускались в новом процессе. Подсчёт CPU и выборки рабочей памяти относятся к процессу, который реально выполнял соответствующую работу. Посмотреть обе фазы можно в каждой строке JSON. Для онлайн-альтернативы вычисления облака недоступны. Задержка измерена до первого сигнала на Windows loopback. Она включает запуск, синтез, передачу результата и запуск плеера. PCM для прослушивания получен из сохранённых успешных результатов рендереров. Синтетические фразы и код подготовки открыты, WAV и сторонние веса находятся только в локальном комплекте или лаборатории. В ZIP присутствуют примеры всех голосов и веса одного кандидата Ruslan.

## Работа приложения и регрессии

`$qaPython` — тестовое окружение с pywinauto 0.6.9, psutil 7.2.1, pillow 11.3.0 и зависимостями Desktop. При раздельной установке QA-библиотек использовать site.addsitedir для обработки pywin32 .pth. Распакованное приложение должно находиться вне репозитория. Тесты создают свои временные профили и каталоги пакетов. Перед проверкой клика в трее требуется закрыть другие запущенные Desktop.

~~~powershell
& $qaPython -B "$d/verify_candidate.py" $exe "$work/desktop.json"
& $qaPython -B "$d/verify_tray.py" $exe "$work/tray.json"
Push-Location "$work/src"
try {
    foreach ($t in 'eval_tts_settings','eval_tts_runtime','eval_tts_lifecycle','eval_tts_health_runtime','eval_speech_interrupt','eval_speech_io','test_desktop_spoken_commands','eval_runtime_architecture_audit') {
        & $buildPython -B -m "tools.$t"
        if ($LASTEXITCODE) {throw $t}
    }
    & $buildPython -B "$d/../desktop_06_stability/test_speech_policy.py" ManagedSpeech.test_expired_operation_reaps_child ManagedSpeech.test_stop_before_synthesis_never_spawns_or_retries
} finally { Pop-Location }
~~~

Менеджер и рабочий процесс проверены на подготовленной реплике, включённой после STT. Для испытания зависания стенд останавливает только принадлежащий тестовому работнику процесс синтеза или плеер. Отдельная проверка активирует пункт меню трея реального EXE. Для ручной диктовки и прослушивания можно запустить Start-Lab.cmd из готового комплекта, сказать «Скайнет, привет» и создать тестовое напоминание. Штатный установленный Desktop и его профиль лабораторному запуску не требуются.
