# Воспроизведение Lab 0.8.5

Все команды выполняются из экспериментальной ветки. Используйте отдельный каталог для каждого прогона и интерактивный рабочий стол Windows x64. В примерах $py — Python 3.12.10 с зависимостями Desktop, $qa — то же окружение с pywinauto, pywin32, Pillow, PyNaCl и psutil. $models содержит принятые model_small и модель интентов, $voices — проверенные файлы Piper из рецепта 0.8.4. Для проверки большой модели нужен отдельный принятый каталог model_large. Путь $work должен быть новым.

~~~powershell
$d = (Resolve-Path docs/maintenance/desktop_085).Path
& $py -B "$d/restore.py" "$work/src"
git -C "$work/src" rev-parse 'HEAD^{tree}'
& $py -B "$work/src/desktop/build.py" --models $models --voice-files $voices --output "$work/build"
$dist = "$work/build/dist/SkynetVS"
$exe = "$dist/SkynetVS.exe"
& $py -B docs/maintenance/desktop_083/archive.py "$work/src" $dist "$work/candidate.zip" "$work/delivery.json"
& $py -B "$work/src/desktop/build_msi.py" $dist $wix3141 $maintenanceGuardDll "$work/msi"
~~~

Второй checkout должен дать дерево `405be21adb418b9707b4a98c861a13e6357c329f`. Для MSI укажите каталог инструментов WiX 3.14.1 и принятую SetupGuard.dll из этапа исправления установщика (сборка в Developer Command Prompt вне дерева командой cl /utf-8 /nologo /LD <src>/desktop/setup_guard.c msi.lib /link /out:SetupGuard.dll). Повторная сборка может отличаться байтами из-за метаданных Git, PyInstaller и MSI. Для независимого испытания именно поставленного ZIP сверьте SHA-256 по delivery.json, распакуйте в отдельный пустой каталог и укажите его EXE.

~~~powershell
$evidence = New-Item -ItemType Directory "$work/evidence"
& $qa -X utf8 -B "$d/verify_icon.py" "$work/src" $exe "$evidence/icon.json"
& $qa -X utf8 -B "$d/verify_ui.py" "$work/src" "$evidence/ui.json"
& $py -B docs/maintenance/desktop_08b/regress.py "$work/src" "$evidence/regressions.json"
& $qa -X utf8 -B "$d/screen_test.py" $exe "$work/screens" $evidence
& $qa -X utf8 -B "$d/tray.py" $exe "$work/tray" "$evidence/tray.json"
~~~

Стенд скриншотов рассчитан на экран Windows с 125% и два эффективных масштаба Qt. Он меняет переменные окружения только у дочерних процессов. Во время GUI-теста оставьте рабочий стол разблокированным. Драйвер ограничивает поиск элементов PID собственного worker. При проверке трея находит зарегистрированную в Explorer иконку по HWND и PID, подаёт нативные уведомления Qt и выбирает действия в настоящем меню.

Отдельный прогон проверяет настройку большой Vosk. Запустите в новом окне PowerShell с временным LOCALAPPDATA, чтобы профиль и модель находились только на стенде.

~~~powershell
$local = New-Item -ItemType Directory "$work/model-test"
$env:LOCALAPPDATA = $local.FullName
Start-Process -FilePath $exe -ArgumentList ('--import-vosk "' + $largeModel + '"') -Wait
& $qa -X utf8 -B "$d/model_ui.py" $exe $local "$evidence/model-ui.json"
~~~

Для перехода версий нужен отдельный адрес 127.0.0.1:41863 и свободное место для полной установки двух версий. Исходная 0.8.3 и менеджер 0.6.5 собираются с отдельным публичным ключом и портом. Этот тест устанавливает точный неизменённый целевой ZIP по его ведомости. Файл transition.json создаётся рядом со скриптом, поэтому повторяйте испытание в отдельном checkout. Секрет временного ключа остаётся у стенда.

~~~powershell
& $py -B docs/maintenance/desktop_083/build_stand.py "$work/stand" $models
& $py -B "$d/stand.py" $work "$work/stand" $models $voices
& $qa -X utf8 -B "$d/transition.py" "$work/stand" "$work/prior.zip" "$work/prior.json" $exactCandidateZip "$work/cycle"
~~~

Для проверки существующих ярлыков включите Windows Sandbox и вызовите следующий сценарий с MSI 0.6.5 и поставленным MSI 0.8.5. Внутри гостя устанавливаются оба пакета последовательно в C:\Apps\SkynetLab. Результат появится в result/shortcut-upgrade.json. Закройте созданную песочницу после получения файла.

~~~powershell
& "$d/sandbox-icons.ps1" -Old $msi065 -New $msi085 -Work "$work/guest"
~~~

[Базовая линия 0.8.4 и модели](../desktop_08b/reproduce.md) · [Стенд версий и полномочий](../desktop_083/reproduce.md) · [Принятый установщик](../desktop_install_fix/)