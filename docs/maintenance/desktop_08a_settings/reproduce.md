# Воспроизведение Lab 0.8.2

Требуется интерактивная Windows x64, доступный микрофон для готовности приложения, аудиовыход и обычные права пользователя. Команды запускаются из экспериментального checkout. Использовался CPython 3.12.10 с зависимостями `desktop/requirements.lock`. Для UI-проверок нужны также pywinauto 0.6.9, pywin32 и psutil. В переменных `$py` и `$qa` указать полные пути соответствующих интерпретаторов. Для полного сравнения голосов Windows необходим русский речевой пакет с Ириной и Павлом.

~~~powershell
$d = (Resolve-Path docs/maintenance/desktop_08a_settings).Path
$prev = (Resolve-Path docs/maintenance/desktop_08a).Path
$work = Join-Path $env:TEMP ('sky-voice-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null
& $py -B "$d/restore.py" "$work/src"
git -C "$work/src" rev-parse 'HEAD^{tree}'
# $models — каталог _internal/models принятой Desktop, $inputs — каталог ресурсов голоса.
# Использовать piper.zip, ruslan.onnx и ruslan.onnx.json из ../desktop_08a/inputs.json.
& $py -B "$work/src/desktop/build.py" --models $models --voice-files $inputs --output "$work/build"
$app = "$work/build/dist/SkynetVS"
& $py -B "$d/archive.py" "$work/src" $app "$work/rebuilt.zip" "$work/rebuilt.json"
& $py -B "$d/verify_audio.py" "$work/src" $app "$work/samples" "$work/audio.json"
& $py -B "$d/verify_stress.py" "$work/src" "$work/stress.json"
& $qa -B "$prev/verify_candidate.py" "$app/SkynetVS.exe" "$work/stability.json"
& $qa -B "$d/verify_windows_cancel.py" "$app/SkynetVS.exe" "$work/windows.json"
~~~

Восстановление проверяет базу и итоговое дерево. Независимая пересборка PE и ZIP может иметь другой SHA. Сквозная проверка ниже предназначена для **поставленных** байтов, перечисленных в delivery.json. Перед запуском сверить `Get-FileHash $zip`. Стенд использует только отдельный каталог для данных и отдельный порт 41791. Никаких действий с рабочей установкой MSI или действующим сервером не требуется. Тестовые средства смотрят UI Automation окон принадлежащего им процесса.

~~~powershell
& $py -B "$d/make_fixture.py" "$work/authority"
& $py -B "$work/authority/host/desktop/build.py" --models $models --output "$work/hostbuild"
& $qa -B "$d/verify_update.py" "$work/hostbuild/dist/SkynetVS/SkynetVS.exe" $zip "$work/authority/fixture.secret" "$work/update.json" "$work/run"
& $py -B "$d/verify_authority.py" "$work/src" $zip "$work/run/catalog/lab/release.json" "$work/channel.json"
& $py -B "$d/verify_container.py" "$work/run/catalog" "$work/docker.json"
Push-Location "$work/src"
try {
    foreach ($t in 'eval_tts_settings','eval_tts_runtime','eval_tts_lifecycle','eval_tts_health_runtime','eval_speech_interrupt','eval_speech_io','test_desktop_spoken_commands','eval_runtime_architecture_audit') {
        & $py -B -X utf8 -m "tools.$t"
        if ($LASTEXITCODE) {throw $t}
    }
    & $py -B "$prev/../desktop_06_stability/test_speech_policy.py" ManagedSpeech.test_expired_operation_reaps_child ManagedSpeech.test_stop_before_synthesis_never_spawns_or_retries
} finally { Pop-Location }
~~~

Для последующего переноса оператор передаёт независимый подписанный конверт из Lab, точный ZIP и новый каталог во внешний для сервера каталог подготовки. Команда `& $py -B "$d/stage_accepted.py" "$work/src" $zip $signedEnvelope $newCatalog` создаёт только проверенную копию. Смена mount и активация в Docker относятся к публикации после приёмки. Тестовый закрытый ключ создаётся на стенде заново и используется только с тестовым клиентом.
