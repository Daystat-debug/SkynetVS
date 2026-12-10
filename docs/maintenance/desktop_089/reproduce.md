# Восстановление и проверка Desktop Lab 0.8.9

Для независимой приёмки достаточно сверить существующую поставку. В корне экспериментальной ветки выполните следующую команду. Она читает артефакты и объекты Git.

```powershell
.\.venv\Scripts\python.exe -I -S -B -X utf8 docs/maintenance/desktop_089/verify.py D:\SkynetVS-Lab\desktop-089\delivery
```

## Восстановление исходников

Нужны Git-объекты принятого Desktop, экспериментальной ветки с Core 0.53 и файл `desktop.bundle` из этого checkpoint. Bundle добавляет два коммита поверх `30516bb093f3775066a381fbace5c5a6544d65f7`. Пример использует новый стенд на D: с запасом 25 ГиБ. Сборка требует Windows x64, CPython 3.12.10 и C++ Build Tools, используемые штатным Desktop.

```powershell
$repo = (Resolve-Path .).Path
$s = 'D:\SkynetVS-Lab\desktop-089-rebuild'
if (Test-Path -LiteralPath $s) { throw 'Выберите новый каталог' }
if ((Get-PSDrive D).Free -lt 25GB) { throw 'Недостаточно места для стенда' }
New-Item -ItemType Directory -Path "$s/tmp","$s/cache","$s/local","$s/roaming","$s/inputs","$s/delivery" | Out-Null
$env:TMP = "$s/tmp"
$env:TEMP = $env:TMP
$env:TMPDIR = $env:TMP
$env:PIP_CACHE_DIR = "$s/cache/pip"
$env:PYINSTALLER_CONFIG_DIR = "$s/cache/pyinstaller"
$env:LOCALAPPDATA = "$s/local"
$env:APPDATA = "$s/roaming"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
git clone --local --shared --no-checkout $repo "$s/src"
git -C "$s/src" bundle verify "$repo/docs/maintenance/desktop_089/desktop.bundle"
git -C "$s/src" fetch "$repo/docs/maintenance/desktop_089/desktop.bundle" HEAD
git -C "$s/src" checkout --detach 069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba
git -C "$s/src" rev-parse 'HEAD^{tree}'
git -C "$s/src" diff --stat 30516bb093f3775066a381fbace5c5a6544d65f7 HEAD
```

Ожидаемое дерево — `f8127dcacd811986c32bdce1d7d295c6f514f7cc`. Штатная сборка проверяет чистоту дерева, версии зависимостей и ресурсы Desktop. Добавленный сборочный модуль сверяет 82 файла по зафиксированной реализации и создаёт базу из 13 Git-объектов. Полученный ZIP CPython проверяется по SHA-256 `4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3`. Хеши компонентов Git for Windows 2.45.1.windows.1 хранятся в `desktop/cognitive/git-files.json` дерева сборки. [Дистрибутив CPython](https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip) · [Исходники Git for Windows](https://github.com/git-for-windows/git/tree/v2.45.1.windows.1)

```powershell
$python = 'C:\Users\User\AppData\Local\Programs\Python\Python312\python.exe'
$assets = 'D:\SkynetVS-Lab\main-integration-02-accept-dee12a13\resources'
$prior = 'D:\SkynetVS-Lab\desktop-088-final-7dd35149\delivery\SkynetVS-Desktop-Lab-0.8.8.zip'
$docs = "$repo/docs/maintenance/desktop_089"
& $python -I -m venv "$s/env"
$py = "$s/env/Scripts/python.exe"
& $py -m pip install -r "$s/src/desktop/requirements.lock"
Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' -OutFile "$s/inputs/python.zip"
& $py -B "$s/src/desktop/build.py" --models "$assets/models" --voice-files "$assets/voice" --output "$s/final" --embedded-python "$s/inputs/python.zip" --git-distribution 'C:\Program Files\Git'
& $py -I -B -X utf8 "$docs/check_portable.py" "$s/final/dist/SkynetVS" "$s/portable.json"
& $py -I -B -X utf8 "$docs/package.py" "$s/src" "$s/final/dist/SkynetVS" $prior "$s/delivery"
```

Пересборка создаёт самостоятельный кандидат со своей ведомостью и SHA-256. Для проверки хеша опубликованного checkpoint используйте исходный ZIP поставки.

## Повтор переходов и проверки голоса

На стенде приёмки сохранены `D:\SkynetVS-Lab\desktop-089\fixture\build-ok\dist\SkynetVS`, источник тестового менеджера, тестовый ключ и сборочное окружение. В отдельном PowerShell задайте пути к исходным ресурсам, опубликованному ZIP 0.8.8 и новому каталогу результата внутри этого стенда. Нужен активный рабочий стол и парные вход/выход Steam Streaming Microphone Wave на WDM-KS. Функция проверки использует официальный ZIP малой Vosk и выбранный WAV из проверок 0.8.8. Полученные скриншоты нейтральной сцены остаются в тестовом профиле.

```powershell
$s = 'D:\SkynetVS-Lab\desktop-089'
$py = "$s/env/Scripts/python.exe"
$env:TEMP = "$s/tmp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:LOCALAPPDATA = "$s/local"
$env:APPDATA = "$s/roaming"
$old = 'D:\SkynetVS-Lab\desktop-088-final-7dd35149'
$assets = 'D:\SkynetVS-Lab\main-integration-02-accept-dee12a13\resources'
& $py -I -B -X utf8 docs/maintenance/desktop_089/check_updates.py $s "$s/recheck" "$old/delivery/SkynetVS-Desktop-Lab-0.8.8.zip" "$assets/model-30ff51459d0d48c54e9016777c6b4cc2276bd9bfa08f48adf6e2cfca9acf07c1.zip" "$old/fixtures/positive-MicrosoftPavel-0.wav"
```

Для новой машины подготовьте испытательный менеджер по прежней схеме двух подписей. В отдельном checkout `fixture/manager` используйте принятый `e5f3bd4eb66c9e554244f588791f8c5134e10e54` (0.8.7). Создайте новый Ed25519-ключ только для стенда, сохраните его 32 байта в `fixture/test.secret`. Только в этом checkout замените открытый ключ Lab на соответствующий проверочный ключ и порт на 41863. Зафиксируйте локальный коммит и соберите штатным `desktop/build.py` в `fixture/build-ok`. Модель NLU возьмите из опубликованного ZIP 0.8.7, остальные голосовые ресурсы — из принятого набора. Для UI Automation установите в `$s/test-tools` пакеты pywinauto 0.6.9, pywin32 312, six 1.17.0 и comtypes 1.5.0. В поставляемых EXE 0.8.8 и 0.8.9 сохранены их исходные параметры канала. [Прежняя схема тестовых ключей](../desktop_083/build_stand.py) · [Историческая сборка 0.8.7](../desktop_087_timeouts/README.md)
