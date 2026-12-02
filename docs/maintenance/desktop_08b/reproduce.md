# Проверка кандидата Lab 0.8.4 на Windows x64

Для приёмки достаточно ZIP из delivery.json и локальной русской Vosk 0.42. Штатный установленный менеджер и рабочий профиль пользователя для испытаний не требуются. Модель занимает 3 691 640 335 байт отдельно от приложения. До импорта Desktop сразу работает с комплектной малой. Ни один шаг ниже не обращается к серверу обновлений.

## Самостоятельная проба без IDE и Python

Распакуйте проверенный ZIP в новую короткую папку. Следующий пример использует новую временную область для приложения, профиля, выбора моделей и очереди. В отдельном окне PowerShell выполните:

~~~powershell
$zip = "$env:USERPROFILE\Downloads\SkynetVS-Lab-0.8.4-RC\SkynetVS-Desktop-Lab-0.8.4.zip"
if ((Get-FileHash -LiteralPath $zip).Hash -ne 'e77eeadfe7a1abdea5fddb414c9ce115d744487fba7cb4317dd5591fe978b19d') { throw 'Другой ZIP' }
$try = Join-Path $env:TEMP ('sky-stt-' + [guid]::NewGuid().ToString('N').Substring(0,8))
Expand-Archive -LiteralPath $zip -DestinationPath $try
$env:LOCALAPPDATA = (New-Item -ItemType Directory "$try\LabData").FullName
$env:SKYNETVS_DIAGNOSTIC_SYNC = '0'
$app = "$try\SkynetVS\SkynetVS.exe"
$import = Start-Process -FilePath $app -ArgumentList '--import-vosk "C:\Project\SkynetVS\models\model_large"' -Wait -PassThru
if ($import.ExitCode -ne 0) { throw "Импорт завершился с кодом $($import.ExitCode)" }
& $app
~~~

Проверять физический микрофон следует с одним слушающим экземпляром. Если у владельца уже работает Lab, можно приостановить его прослушивание на время пробы. Для первой проверки подходят «Скайнет, привет» и запрос времени. После пробы выйти через меню трея. Закрытие отдельного PowerShell возвращает обычную область для следующих запусков.

## Контур моделей

Импорт переносит только закреплённые данные декодера из am, conf, graph, ivector, rescore и rnnlm. Файлы модели сначала проверяются в staging. После этого устанавливается каталог по хешу полной ведомости и атомарно заменяется active.json под %LOCALAPPDATA%\SkynetVS-Models\lab. В каждом новом процессе декодера проверяются состав, тип путей, размеры и SHA-256. Смена выбранной редакции действует при следующем запуске. Импорт прежней ведомости возвращает сохранённую редакцию. Отключить внешнюю модель в тестовом профиле можно после выхода, переименовав active.json в active.saved. Такой выбор относится ко всем Lab-профилям данного LOCALAPPDATA.

Встроенная ведомость допускает только байты проверенной здесь 0.42. Следующая редакция с тем же расположением файлов может поставляться отдельно от ZIP программы. Для неё требуется внешняя ведомость в параметре --vosk-manifest и отдельное решение владельца Lab. Подписывается префикс ASCII SkynetVS/Lab/Vosk/v1, один нулевой байт и точные UTF-8 байты JSON с относительными именами, размерами и SHA-256. Внешний JSON содержит payload в base64 и signature в hex. Проверка перехода между двумя редакциями и возврата использовала временный ключ и короткие тестовые файлы. Автоматической сетевой доставки моделей в этом кандидате нет.

## Пересборка и технические проверки

Используются CPython 3.12.10 и окружение из desktop/requirements.lock, тестам также нужен psutil. В $py укажите этот интерпретатор, в $voices каталог с ранее проверенными piper.zip, ruslan.onnx и ruslan.onnx.json, в $assets каталог принятых моделей Desktop с model_small и моделью интентов. Все команды из корня экспериментальной ветки. Испытания двух больших декодеров одновременно исказят память и могут включить защиту малой модели. Запускайте серии последовательно.

~~~powershell
$d = (Resolve-Path docs/maintenance/desktop_08b).Path
$m = (Resolve-Path models).Path
$work = Join-Path $env:TEMP ('sttb-' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory $work | Out-Null
& $py -B "$d/restore.py" "$work/src"
git -C "$work/src" rev-parse 'HEAD^{tree}'
& $py -B "$work/src/desktop/build.py" --models $assets --voice-files $voices --output "$work/build"
& $py -B docs/maintenance/desktop_083/archive.py "$work/src" "$work/build/dist/SkynetVS" "$work/rebuilt.zip" "$work/rebuilt.json"
& $py -B "$d/regress.py" "$work/src" "$work/regression.json"
& $py -B "$d/verify_store.py" "$work/src" "$work/store.json"
& $py -B "$d/unpack.py" "$work/src" $zip "$work/accepted"
& $py -B "$d/verify_exe.py" "$work/accepted/SkynetVS.exe" "$work/fresh-local" "$m/model_large" "$work/exe.json"
& $py -B "$d/benchmark.py" "$m/model_small" "$d/commands.zip" "$work/small.json"
& $py -B "$d/benchmark.py" "$m/model_large" "$d/commands.zip" "$work/large.json"
& $py -B docs/maintenance/desktop_083/restore.py "$work/previous"
& $py -B "$d/previous_stream.py" "$work/previous" "$m/model_small" "$work/previous-stream.json"
& $py -B "$d/verify_stream.py" "$work/src" "$m/model_small" "$work/fresh-local" "$work/stream.json"
& $py -B "$d/paced.py" "$work/src" "$m/model_small" "$work/fresh-local" "$work/paced.json"
Copy-Item "$d/commands.zip" $work
& $py -B "$d/score.py" "$work/src" $m $work
~~~

unpack.py требует точный ZIP из ведомости. Отдельная пересборка даёт то же дерево исходников, но время сборки, новый commit и PyInstaller могут изменить SHA архива. verify_exe.py требует новую папку и активный интерактивный рабочий стол с устройством ввода. Протокол приложения и владение подписью Lab сохраняются из 0.8.3.

В commands.zip лежат точные PCM 16 кГц, mono, signed int16 little-endian. Исходные фразы перечислены в phrases.json. Для повторной генерации произнесите их через record.ps1 с отдельными параметрами -Out и -VoiceDir (каталог voice из комплекта) и выполните benchmark.py prepare WAV_FOLDER NEW_ZIP. Синтез может дать другие байты. Для сравнения опубликованных измерений используйте сохранённый корпус.
