# Воспроизведение Desktop 0.6.2

Использовались Windows x64, интерактивный рабочий стол, CPython 3.12.10 и закреплённые версии зависимостей принятой Desktop 0.6. Для внешнего голоса нужны доступ к Edge Speech и устройство воспроизведения. UI-стенду нужны psutil и pywinauto. Входные команды в Lab поступают через существующий интерфейс после STT. Для испытания достаточно отдельной тестовой учётной записи со свободными каталогами Lab и Preview. Стенды не предназначены для рабочей установки.

В корне checkout опубликованного checkpoint задайте пути и восстановите три дерева:

~~~powershell
$qa = (Resolve-Path docs/maintenance/desktop_06_stability).Path
$work = Join-Path $env:TEMP ('sky-stability-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null
foreach ($lane in 'preview','lab','fixture') {
    py -3.12 -I -S -B "$qa/restore.py" "$work/$lane" --lane $lane
    if ($LASTEXITCODE) {throw "restore $lane"}
}
~~~

Для сборки используйте раздел «Сборка» предыдущего рецепта, с восстановленными здесь деревьями и новыми выходными каталогами. Версии 0.6.2 и 0.6.3 зашиты в исходники. Проверка ZIP сравнивает каждый файл с frozen-каталогом. Материалы сборки, правила подписи Lab и воспроизводимости PE/MSI описаны в [рецепте Desktop 0.6](../desktop_06/reproduce.md). Поставленные байты, исходные commit/tree и проверенные хеши приведены в [ведомости](delivery.json). Для поставленного ZIP использовать [соответствующее решение Lab](feeds/lab.json). Пересборка с другим дайджестом требует нового отдельного решения тестового издателя.

**Проверки исходников.** Здесь и ниже `$py` — интерпретатор сборочного окружения. `$ui` — Python того же семейства с UI-зависимостями предыдущего стенда. Desktop и его речевой subprocess используют собственный комплект установленного MSI.

~~~powershell
Push-Location "$work/preview"
try {
    foreach ($t in 'eval_tts_runtime','eval_tts_lifecycle','eval_tts_health_runtime','eval_tts_settings','eval_speech_interrupt','eval_speech_io','eval_runtime_architecture_audit','test_desktop_spoken_commands') {
        & $py -B -m "tools.$t"
        if ($LASTEXITCODE) {throw $t}
    }
    & $py -B "$qa/../desktop_06/test_install_policy.py"
    if ($LASTEXITCODE) {throw 'install policy'}
} finally {Pop-Location}
Push-Location "$work/lab"
try {
    & $py -B "$qa/test_speech_policy.py"
    if ($LASTEXITCODE) {throw 'speech policy'}
} finally {Pop-Location}
~~~

**Исходный отказ.** На свободный тестовый профиль установите принятый Lab 0.6.0. Для снятия стеков нужен py-spy 0.4.4. Передайте полный путь к его EXE. Для каждого запуска используйте новый каталог с уникальным именем. Профиль создаётся только для него. Скрипту разрешено завершить только запущенный им лабораторный экземпляр по истечении времени наблюдения.

~~~powershell
$case = New-Item -ItemType Directory "$work/baseline-network"
& $ui -B "$qa/stalled_network.py" $case.FullName $spy
~~~

**Проверка поставленного MSI.** Установите Lab 0.6.2 в свободный тестовый канал. Для проверки полученного EXE сверьте хеш с ведомостью. Первый сценарий вызывает приветствие, создаёт и запрашивает напоминания. Стенд открывает меню трея и вызывает настоящий пункт «Выйти». Отдельно записываются ожидание от активации пункта и полная длительность жеста UI Automation. Числа для живого сервиса зависят от сети. В случае недоступности Edge при проверке остановки его плеера сохраняется `edge_available=false`. Такой прогон не подтверждает остановку плеера Edge.

~~~powershell
& $ui -B "$qa/verify_speech.py" "$work/speech.json" live_sequence network_cancel synthesis_cancel player_timeout player_cancel network_timeout edge_player_cancel
~~~

**Обновление и откат.** После речевых испытаний закройте и удалите только свою тестовую MSI-установку. На чистом Lab с незанятым профилем Default выполните принятый цикл с подписанным пакетом Lab 0.6.3. `$kit` — каталог двух поставленных MSI и LabServer. При повторном запуске нужны новый тестовый профиль и свободные каталоги. Старый EXE используется для подготовки двух видов данных и диагностической очереди на отдельном профиле. Установленный клиент и сервер запускаются в системном PATH.

~~~powershell
$seed = "$env:USERPROFILE/Downloads/SkynetVS-DesktopPreview-02/SkynetVS.exe"
& $ui -B "$qa/installer_regression.py" lab $kit "$work/lab" "$work/out-lab/dist/SkynetVS" $seed "$work/run-lab" "$work/lab.json"
if ($LASTEXITCODE) {throw 'Lab'}
& $ui -B "$qa/installer_regression.py" preview $kit "$work/out-preview/dist/SkynetVS" "$work/run-preview" "$work/preview.json"
if ($LASTEXITCODE) {throw 'Preview'}
~~~

Обёртка проверяет SHA-256 исходных тестов и подставляет версии артефактов и каталог новой ведомости. Проверки подписи, активации, сохранности данных, количества процессов и условий отката взяты из принятого стенда.
