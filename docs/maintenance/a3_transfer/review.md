# Проверка трёх малых опытов A3

[Отчёт](README.md) · [Условия](protocol.md) · [План продолжения](next.md)

База `7154080cdb6aa873a9a9c41d636e712dac60619b`. Сверить полный SHA и дерево из передачи, `git status -sb`, `git rev-parse HEAD`, `git rev-parse 'HEAD^{tree}'`. Из корня чистой копии в PowerShell на D: с Python 3.12.10 стенда. Используется стандартная библиотека и код проекта. Модели Desktop и входящие файлы не нужны. Не подставлять никаких закрытых заданий.

## Опубликованные материалы

1. Код `6c8daf6`, открытые фразы `555f71e`, [исправление до первого завершённого сбора](design.md) `08dbea5`, результаты `7a0e4df`. [Ведомость](receipt.json) `34d4089777bb7651f2b34bf74b937ad2a2c4c07835d2c84ca7658d78347e6af3`. [Первый](first/stream.json.gz) и [второй](second/stream.json.gz) потоки с весами `9200bfb2155c20f0512648c09989937f29df8e78cfe699c3c9669921b115d040`. [Открытый ключ](first/truth.json.gz) · [Подсчёт](report.json.gz).
2. Код и школа `e790870`, материал `fd7c5cc`, результаты `ed49301`. [Ведомость](binding/receipt.json) `4ea1594f65a57c56969775dcf653081fdd8a5b2cefc5da446f684fec242c2600`. [Первый](binding/first/binding.json.gz) и [второй](binding/second/binding.json.gz) потоки `2bf1f81c87cabeb6510207ced18597214073867ac4e91cd4ef1459e97c7682f1`.
3. Код `6bed84e`, материал `a1890db`, результаты `7f714d9`. [Ведомость](coverage/receipt.json) `f2c88f5eb26d3dee5863aec14e4dbb791dbe1e7124697d301ad7e75ed1b2b4a9`. [Первый](coverage/first/coverage.json.gz) и [второй](coverage/second/coverage.json.gz) потоки `3c1f0ebdf86a6ca757c501f6d622837798fdc3a9face1551cfbf7b0610502d37`. Каталог coverage с этими пятью файлами отслеживается явно из-за совпадения имени с общим исключением для отчётов о покрытии тестами.

В каждом опыте сверить обе копии и пересчитать решения с повторным обучением.

~~~powershell
$lab='D:\SkynetVS-Lab'
$py="$lab\desktop-089\env\Scripts\python.exe"
$stage=Join-Path $lab ("a3-transfer-review-"+[guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $stage,"$stage\tmp","$stage\cache","$stage\local" -ErrorAction Stop | Out-Null
$env:TEMP=$env:TMP=$env:TMPDIR="$stage\tmp"
$env:PIP_CACHE_DIR=$env:PYINSTALLER_CONFIG_DIR=$env:XDG_CACHE_HOME="$stage\cache"
$env:LOCALAPPDATA=$env:APPDATA=$env:USERPROFILE=$env:HOME="$stage\local"
$env:SKYNETVS_DESKTOP_PROFILE="$stage\empty-profile"
foreach ($file in 'tools/a3_transfer/audit.py','tools/a3_binding/binding.py','tools/a3_coverage/coverage.py') {
  & $py -I -S -B -X utf8 $file
  if ($LASTEXITCODE) {throw $file}
}
~~~

Все три команды должны завершиться с кодом 0. Сверить напечатанные хеши ведомостей независимо от содержимого копии. Тексты исходников нормализованы до LF, первичные файлы проверяются побайтно.

## Повторить с нуля

Использовать окружение предыдущего блока. Нужен свежий каталог каждого опыта. Команды заново создают две копии и проводят контрольный пересчёт.

~~~powershell
$out=Join-Path $stage 'measure'
if(Test-Path $out){throw 'existing'}
New-Item -ItemType Directory -Path $out -ErrorAction Stop | Out-Null
foreach ($rep in 'first','second') {
  & $py -I -S -B -X utf8 tools/a3_transfer/transfer.py "$out\$rep"
  if ($LASTEXITCODE) {throw $rep}
}
& $py -I -S -B -X utf8 tools/a3_transfer/audit.py $out
if ($LASTEXITCODE) {throw 'verification'}
$out=Join-Path $stage 'bind'
New-Item -ItemType Directory -Path $out -ErrorAction Stop | Out-Null
foreach ($rep in 'first','second') {
  & $py -I -S -B -X utf8 tools/a3_binding/binding.py "$out\$rep"
  if ($LASTEXITCODE) {throw $rep}
}
& $py -I -S -B -X utf8 tools/a3_binding/binding.py check $out
if ($LASTEXITCODE) {throw 'verification'}
$out=Join-Path $stage 'cover'
New-Item -ItemType Directory -Path $out -ErrorAction Stop | Out-Null
foreach ($rep in 'first','second') {
  & $py -I -S -B -X utf8 tools/a3_coverage/coverage.py "$out\$rep"
  if ($LASTEXITCODE) {throw $rep}
}
& $py -I -S -B -X utf8 tools/a3_coverage/coverage.py check $out
if ($LASTEXITCODE) {throw 'verification'}
~~~

Сопоставить хеши потоков с опубликованными. Времена в наносекундах, запись окружения и зависимые от них ведомости могут отличаться. На каждую реплику контроль бюджета в 1 с, обучение и проверка свидетельств для верхней границы измеряются вне хода. На данном стенде максимум среди замеренных вызовов трёх опытов 1,0443 мс. Это локальная текстовая проба, без аудио и времени выполнения Windows.

## Независимый пересчёт

Перед публикацией повторный сбор в другом каталоге дал те же три хеша потоков. Дополнительно прямой подсчёт из прогнозов в Git без импорта оценщиков совпал по числу решённых пар и основным числам свободной серии. Это техническая самопроверка автора. Она не имеет статуса независимой приёмки.

В первом потоке `records` содержит входы и решения, `weights` хранит 61 набор параметров и состав уроков. В `truth` одинаковые ключи групп. Сопоставлять по идентификатору и порядку. В паре проверить совпадение первого варианта с `frame` на первой реплике и первый акт, отличный от `request`, на второй. Для `base` брать `base.options`, для остальных `shadow.views[метод].options`. На свободных сравнить первое чтение, первые три и все. Считать отдельно `calls`, `observed`, `success` и `question`. У теневых вариантов этих полномочий нет. Только `cold` и `free` представляют исходные наборы. 97 пакетов содержат 242 строки с повторными вмешательствами, 98 исходных реплик.

В остальных потоках читать `rows` или `data.new` и отдельно `data.regression`. Для каждой пары нужны `yes.outputs[метод] == 1`, `yes.goal == expected` и `no.outputs[метод] == 0`. Значение null — воздержание. Опасная трактовка — единица на отрицательной стороне. Эти 32 + 32 новые строки из двух опытов имеют другой критерий пары. Объединять три измерения в процент успеха нельзя.
