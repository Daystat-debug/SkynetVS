# Стенд и независимый повтор

> Архив A. Команды и ссылки на исходники относятся к [базе afe9673](https://github.com/Daystat-debug/SkynetVS/tree/afe967367b6e799a4896987cc9f89e4f0628f2e8). Для текущего Desktop см. [отчёт B](../desktop/README.md).

## Среда

Windows 11 x64 10.0.26300, CPython 3.12.10 с Tk, PowerShell 7. Источник приложения и семантический прогон работают с `-I -S -B`. Для проверки подписи нужен PyNaCl 1.6.2. Для повторной упаковки и просмотра состава EXE нужен PyInstaller 6.16.0. Отдельная проверка распознавания использует vosk 0.3.45 и Microsoft Irina Desktop для подготовки аудио. В саму поставку STT и тестовый синтезатор не включаются. Не используйте рабочий профиль Desktop, модели из установки или его процессы. Указанный Python — окружение испытательного стенда.

Из корня проверяемого checkout выделите свежий каталог на D:. Проверяйте остаток перед запуском. На исходном ПК было доступно более 59 ГБ. На повтор с распаковками и временными файлами предусмотрите несколько ГБ.

~~~powershell
$ErrorActionPreference='Stop'
$py='D:\SkynetVS-Lab\desktop-089\env\Scripts\python.exe'
Get-PSDrive D
$id='sv'+[guid]::NewGuid().ToString('N').Substring(0,10)
$lab="D:\SkynetVS-Lab\$id"
New-Item -ItemType Directory -Path $lab | Out-Null
foreach ($d in 'tmp','cache','local') {New-Item -ItemType Directory -Path "$lab\$d" | Out-Null}
$env:TEMP=$env:TMP=$env:TMPDIR="$lab\tmp"
$env:PIP_CACHE_DIR=$env:PYINSTALLER_CONFIG_DIR=$env:XDG_CACHE_HOME="$lab\cache"
$env:LOCALAPPDATA=$env:APPDATA=$env:USERPROFILE=$env:HOME="$lab\local"
$env:SKYNETVS_DESKTOP_PROFILE="$lab\empty-profile"
~~~

Выполняйте в отдельном процессе PowerShell. Все профили создаются как `D:\SkynetVS-Lab\foundation-ИМЯ`, имя уникально для прогона и имеет до 48 знаков. Не указывайте пути вместо имён. Окно запускается по [примеру](https://github.com/Daystat-debug/SkynetVS/blob/afe967367b6e799a4896987cc9f89e4f0628f2e8/README.md). Параметр `--check-ui` строит и закрывает скрытое окно, проверяя отказ создания сокета. Параметр `--pipe` открывает доверенную консоль с JSON-массивами строк. У неё есть права владельца. Не соединяйте её с недоверенной программой.

Пример диалога консоли. Вместо NONCE или ID используйте актуальные поля из ответа. Для ответа на уточнение nonce передаётся второй строкой после текста, для новой команды поле пустое. Время жизни подтверждения до 15 секунд.

~~~json
["teach","alias","заметки","notepad"]
["approve","NONCE"]
["inspect"]
["text","открой моё заметки","","event-1"]
["approve","NONCE"]
["revoke","ID"]
["erase","ID"]
~~~

Также доступны `cancel`, `context` home/work, `save`, `restore`, `disable` и `enable` по идентификатору эффекта, `ack` по ID сигнала. Вводите только синтетические данные. Поля просмотра содержат локальную информацию и предназначены владельцу.

## Что сверять

[Ведомость](evidence/sha256.json) включает 49 файлов исходников, проверки и первичных материалов. SHA-256 `37f1b7f07223e7b18183446fd28d6589d1aa5ade771a9ff329ac870d64f9397c`. Режим `--seal` предназначен только для создания первой ведомости новой серии. При проверке он не используется. Архивы EXE хранятся отдельно в `D:\SkynetVS-Lab\A47-54f45a71\bundle`. В Git лежат их подписанные ведомости и тестовый публичный ключ. При отсутствии архивов вызов check.py без параметра сверяет только файлы Git, включая подписи и исходники.

~~~powershell
$bundle='D:\SkynetVS-Lab\A47-54f45a71\bundle'
& $py -I -B -X utf8 verification/check.py $bundle
if ($LASTEXITCODE) {throw 'evidence'}
& $py -I -S -B -X utf8 ops/history.py
if ($LASTEXITCODE) {throw 'history'}
foreach ($n in 1,2) {
  $out="$lab\$id-run$n"
  & $py -I -S -B -X utf8 verification/runtime.py $out
  if ($LASTEXITCODE) {throw 'runtime'}
  if ((Get-FileHash "$out\runtime.json.gz").Hash -ne (Get-FileHash "docs/foundation/evidence/run-$n.json.gz").Hash) {throw 'semantic repeat'}
}
~~~

[История и проверка прежнего кода](recovery.md). Время хранится отдельно. Семантические повторы Windows с указанным интерпретатором должны совпадать побайтно. Для другой версии gzip дополнительно сравните распакованный JSON. Семантический поток фиксирует состояния после операций, контрольные ответы и инъекции, исключая случайные ID. Часть защит проверяется падением сценария при нарушении, без отдельной строки на каждую проверку.

## EXE, звук и обновление

Отпечаток тестового ключа SHA-256 `0e5ba778171bb2dac8a75b5c8d35be82f9f44be320790b6367d09182a3bc805c`. Сверяйте его по независимой передаче. Подпись тестовая и не даёт прав выпуска. Передавайте каталог с двумя ZIP, соответствующими JSON, SIG и test.pub. Тестовые слоты используйте только на D:.

~~~powershell
$pin='0e5ba778171bb2dac8a75b5c8d35be82f9f44be320790b6367d09182a3bc805c'
$model='D:\SkynetVS-Lab\desktop-089\u3\SkynetVS-Models\lab\small\30ff51459d0d48c54e9016777c6b4cc2276bd9bfa08f48adf6e2cfca9acf07c1'
& ./verification/voices.ps1 "$lab\audio"
& $py -I -B -X utf8 verification/release.py $bundle "$lab\$id-exe" $model "$lab\audio" $pin
if ($LASTEXITCODE) {throw 'EXE'}
& $py -I -B -X utf8 -c "import sys;sys.path.insert(0,'verification');from check import *;release(read(Path(sys.argv[1])),packages(layers(),sys.argv[2]))" "$lab\$id-exe\release.json.gz" $bundle
if ($LASTEXITCODE) {throw 'EXE replay'}
~~~

Результат release.json.gz содержит две смены версии, состояния, состав PYZ, повторы уроков, эффекты, выключенные маршруты, WAV, ответы и задержки. ID профилей, времена, подписи новой сборки и фактические распознавания могут различаться. Для повторной сборки вызовите `& $py -I -B -X utf8 ops/package.py "$lab\build"` и передайте новый каталог и его новый отпечаток в release.py. Сравнение точных байтов с исходной подписью применимо только к исходным двум ZIP. Для изготовления WAV используется вывод в файл, физический микрофон не нужен.

Для ручного знакомства после проверки запустите `& $py -I -B -X utf8 ops/client.py $bundle "$lab\manual" $pin $id`. После выхода из окна те же аргументы с дополнительными `$model "$lab\audio\0.wav"` откроют однократное предложение из файла. Пропущенный срок, отказ или ошибка оставят действие без подтверждения. Режим `--rollback-format` проверяется автоматически на синтетических профилях. Никогда не подменяйте рабочую установку этим пакетом.
