# Восстановление исходной точки A0

На ПК владельца комплект расположен в `D:\SkynetVS-Lab\architecture-v2-bbd952d9\recovery`. Код, история и отчёты хранятся в `SkynetVS.bundle`. [Ведомость Git](recovery.json) фиксирует его длину и SHA-256. [Ведомость внешних файлов](artifacts.json) охватывает оба выпущенных ZIP, дельту, малую Vosk, архив CPython, дополнительный bundle сборки и квитанции. EXE, веса классификатора, локальный голос и автономный Core находятся внутри поставки.

Поле `artifacts_sha256` относится к файлу `recovery\artifacts.json` на диске (CRLF). В Git та же ведомость с LF. Проверка сверяет хеш локальной копии и каждую запись по версии из Git.

Это возврат к трём снимкам проекта и точным пакетам. Он не включает личные профили, неподконтрольные Git локальные эксперименты, необязательную большую Vosk, окружение сборочной машины, секреты и состояние сервера. Сохранённая копия на D: не защищает от потери самого диска. Для независимого хранения владелец может перенести весь каталог recovery на отдельный носитель и сверить отпечатки по принятому A0.

## Безопасная репетиция

В PowerShell из корня ветки архитектуры. Используйте новый каталог на D: с запасом места. На диске изменяется только новый каталог. Запустите в отдельной сессии PowerShell, поскольку меняются пути временных файлов процесса. Вместо последнего switch можно выбрать любой из трёх тегов. Каждый раз сверяйте commit и tree. Не перемещайте существующие ветки.

```powershell
$ErrorActionPreference = 'Stop'
$vault = 'D:\SkynetVS-Lab\architecture-v2-bbd952d9\recovery'
$stand = Join-Path 'D:\SkynetVS-Lab' ('restore-' + [guid]::NewGuid().ToString('N'))
$dest = Join-Path $stand 'source'
$index = 'docs/maintenance/architecture_v2_01'
$meta = Get-Content -Raw -Encoding utf8 "$index/recovery.json" | ConvertFrom-Json
$files = Get-Content -Raw -Encoding utf8 "$index/artifacts.json" | ConvertFrom-Json
function Test-ReturnFile($name, $spec) {
    $p = Join-Path $vault $name
    if ((Get-Item -LiteralPath $p).Length -ne $spec.bytes -or
        (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne $spec.sha256) { throw $name }
}
Test-ReturnFile $meta.bundle.file $meta.bundle
if ((Get-FileHash -LiteralPath "$vault/artifacts.json" -Algorithm SHA256).Hash -ne $meta.artifacts_sha256) { throw 'artifacts.json' }
foreach ($f in $files.PSObject.Properties) { Test-ReturnFile $f.Name $f.Value }
if ((Test-Path -LiteralPath $stand) -or (Get-PSDrive D).Free -lt 4GB) { throw 'Проверьте D:' }
New-Item -ItemType Directory -Path $stand,$dest,"$stand/tmp","$stand/cache" | Out-Null
$env:TEMP = $env:TMP = $env:TMPDIR = "$stand/tmp"
$env:PIP_CACHE_DIR = $env:PYINSTALLER_CONFIG_DIR = "$stand/cache"
function Invoke-ReturnGit {
    git -C $dest @args
    if ($LASTEXITCODE) { throw 'Ошибка восстановления Git' }
}
Invoke-ReturnGit init -q
Invoke-ReturnGit config core.autocrlf false
Invoke-ReturnGit config core.eol lf
Invoke-ReturnGit config core.longpaths true
Invoke-ReturnGit bundle verify "$vault/SkynetVS.bundle"
Invoke-ReturnGit fetch --no-tags "$vault/SkynetVS.bundle" 'refs/tags/return/2026-12-12/*:refs/tags/return/2026-12-12/*'
foreach ($r in $meta.refs) {
    $tag = 'refs/tags/' + $r.tag
    if ((Invoke-ReturnGit rev-parse $tag) -ne $r.object -or
        (Invoke-ReturnGit rev-parse "$tag^{commit}") -ne $r.commit -or
        (Invoke-ReturnGit rev-parse "$tag^{tree}") -ne $r.tree) { throw $tag }
}
Invoke-ReturnGit fsck --full --no-dangling
Invoke-ReturnGit switch --detach refs/tags/return/2026-12-12/desktop-lab-0.8.9
Invoke-ReturnGit status --short --branch
```

Без локального bundle для исходников выполните fetch из `https://github.com/Daystat-debug/SkynetVS.git` с тем же точным refspec и теми же тремя проверками. Исторический локальный main доступен по `$meta.local_main`. При расхождении хеша остановитесь. Не заменяйте отсутствующие бинарники пересборкой с тем же номером.

## Проверка двоичных файлов

В отдельной копии на теге исследований [verify.py](https://github.com/Daystat-debug/SkynetVS/blob/bbd952d9ad15e7c6a5d47d9151f13591260549bc/docs/maintenance/desktop_089/verify.py) читает каталог recovery как аргумент delivery. Запускать с Python 3.12 в режиме `-I -S -B -X utf8`. Для повторной проверки подписи нужен клиент из тега Desktop с зависимостями [lock](../../../desktop/requirements.lock). Проверить [подпись](../../../modules/desktop_updates.py) в архивном режиме, затем сравнить размер, SHA и дерево из полезной нагрузки с комплектом. Сопоставить 0.8.8 с recovery-release.json, 0.8.9 с release.json. [Реконструктор](../../../modules/desktop_delta.py) получает открытый базовый ZIP, дельту, её длину, отдельный поток вывода и проверенный Release. Сравнить байты с 0.8.9.

Архивный режим нужен только для сверки сохранённой поставки. Срок действия подписи при новой раздаче проверяется штатно. Возврат к исходникам не устанавливает приложение, не меняет слоты пользователя и не разрешает публикацию. [Прежняя процедура релиза](https://github.com/Daystat-debug/SkynetVS/blob/bbd952d9ad15e7c6a5d47d9151f13591260549bc/docs/maintenance/desktop_089/publication/README.md) · [Условия владельца](../../../AGENTS.md)
