# Воспроизведение кандидата Desktop 0.6

Запускать из корня опубликованного checkpoint. Временные каталоги должны быть новыми. Скрипт читает патчи из Git, создаёт отдельный detached checkout от main `69f5b37cacfe530a65905c13071a3367d3a7bac8` и сравнивает полное дерево после каждого шага. Для переноса в main предназначен один файл `candidate.patch`. Две лабораторные надстройки отдельно меняют канал и версию.

~~~powershell
$qa = (Resolve-Path docs/maintenance/desktop_06).Path
$work = Join-Path $env:TEMP ('sky06-' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory $work | Out-Null
foreach ($lane in 'preview','lab','fixture') {
    py -3.12 -I -S -B "$qa/restore.py" "$work/$lane" --lane $lane
    if ($LASTEXITCODE) {throw "restore $lane"}
}
~~~

| Вариант | Ожидаемое Git-дерево |
|---|---|
| Preview 0.6.0 | `a30b1e322e33eef181ce710cd77205a1fb093c7f` |
| Lab 0.6.0 | `2d4cc08f45ac7eb63ed7b8cd9dac8c126d49128f` |
| Lab 0.6.1 | `80d186758d3c2de590b028aaaa814d081a012b0f` |

## Сборка

На машине разработчика нужны CPython 3.12.10, зависимости из `desktop/requirements.lock`, принятые ресурсы Vosk и NLU, Windows SDK и x64 MSVC. Использовался MSVC 14.44 в среде x64 Developer PowerShell. Нативный DLL модуля MSI проверяет, закрыт ли соответствующий канал приложения. Архив компилятора WiX 3.14.1 `wix314-binaries.zip` имеет SHA-256 `6ac824e1642d6f7277d0ed7ea09411a508f6116ba6fae0aa5f2c7daa2ff43d31`. Распакуйте его в `$work/wix`. Эти инструменты нужны только на стороне сборки. [Архив выпуска WiX](https://github.com/wixtoolset/wix3/releases/tag/wix3141rtm).

~~~powershell
py -3.12 -m venv "$work/env"
$py = "$work/env/Scripts/python.exe"
& $py -m pip install -r "$work/preview/desktop/requirements.lock"
$models = "$env:USERPROFILE/Downloads/SkynetVS-DesktopPreview-04/_internal/models"
Push-Location $work
try {
    cl /nologo /W4 /O2 /MT /LD "$work/preview/desktop/setup_guard.c" /link msi.lib /OUT:SetupGuard.dll
    if ($LASTEXITCODE) {throw "native guard"}
} finally { Pop-Location }
foreach ($lane in 'preview','lab','fixture') {
    & $py -B "$work/$lane/desktop/build.py" --models $models --output "$work/out-$lane"
    if ($LASTEXITCODE) {throw "freeze $lane"}
    if ($lane -ne 'fixture') {
        & $py -B "$work/$lane/desktop/build_msi.py" "$work/out-$lane/dist/SkynetVS" "$work/wix" "$work/SetupGuard.dll" "$work/msi-$lane"
        if ($LASTEXITCODE) {throw "package $lane"}
    }
}
$dist = "$work/out-fixture/dist/SkynetVS"
& $py -I -S -B docs/maintenance/desktop_03/package.py $dist $dist
~~~

`desktop/build.py` сверяет ресурсы и записывает локальный commit/tree в квитанцию. Новый локальный commit, сборка PE, упаковка MSI и ZIP могут изменить байтовые хеши. Эталон точных поставленных файлов приведён в [ведомости](delivery.json). Пересобранный Lab ZIP требует отдельного решения для своего хеша. Владелец использует `server/desktop_updates/sign_release.py accept` с ключом Lab, точным самостоятельно проверенным SHA-256 и отдельным выходным JSON. Передавать ключ в сервер или клиент не требуется.

Для портативного тестового сервера из внешнего рабочего каталога выполните:

~~~powershell
& $py -B -m PyInstaller --name LocalCatalog --onefile --console --noupx --distpath "$work/LabServer" --workpath "$work/server-work" --specpath $work "$work/preview/server/desktop_updates/serve.py"
~~~

В `LabServer/catalog/lab` поместите точные принятые `release.json` и `package.zip`, а `Start-Lab-Server.cmd` — рядом с `LocalCatalog.exe`. Для поставленных байтов открытое описание лежит в [feeds/lab.json](feeds/lab.json).

## Испытание

Используйте разблокированный рабочий стол отдельной тестовой учётной записи Windows x64, свободные loopback-порты 38741/38742, доступный микрофон и звук. Не запускайте стенд поверх существующей установки Lab или Preview. Он проверяет занятость продукта и каталогов до начала, а после проверки удаления оставляет проверенный профиль. Для повторного прогона используйте свежий тестовый профиль Windows. Ранее принятый EXE 0.2 нужен исключительно для воспроизводимого наполнения профиля в стенде.

~~~powershell
& $py -m pip install pywinauto==0.6.9 pillow==11.3.0
$kit = "$env:USERPROFILE/Downloads/SkynetVS-Desktop-06"
$seed = "$env:USERPROFILE/Downloads/SkynetVS-DesktopPreview-02/SkynetVS.exe"
Push-Location "$work/preview"
try {
    & $py -B "$qa/test_install_policy.py"
    & $py -B -m tools.test_desktop_spoken_commands
    & $py -B -m tools.eval_runtime_architecture_audit
} finally { Pop-Location }
Push-Location "$work/lab"
try { & $py -B "$qa/test_install_policy.py" } finally { Pop-Location }
~~~

Для проверки конкретной поставки передайте в стенд соответствующий ей замороженный каталог `dist/SkynetVS`. Он используется как побайтовый эталон. Если исходный dist недоступен, его можно извлечь административной установкой того же MSI в отдельный каталог: `msiexec /a "полный_путь_к_MSI" /qn TARGETDIR="абсолютный_новый_каталог"`. При таком повторе эталон состава и установленная копия происходят из одного MSI. В исходном испытании эталон был взят непосредственно из независимой стадии PyInstaller.

~~~powershell
& $py -B "$qa/verify_installer.py" $kit "$work/lab" "$work/out-lab/dist/SkynetVS" $seed "$work/run-lab" "$work/lab-result.json"
& $py -B "$qa/verify_preview.py" $kit "$work/out-preview/dist/SkynetVS" "$work/run-preview" "$work/preview-result.json"
~~~

В стенде Lab во время получения окончательного решения используется управляемый loopback-сервер с тем же обработчиком, что в поставке. Это позволяет воспроизводимо удерживать и отклонять решение. Работоспособность отдельного серверного EXE проверяется своим запросом. Фразы для проверки сохранности напоминания поступают после STT. Для этой проверки явно выбирается локальный резервный голос Windows через отказ внешнего синтеза.
