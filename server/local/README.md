# Локальный сервер SkynetVS Desktop 0.7

В Docker Desktop откройте **Containers → skynetvs**. Проект содержит два независимых сервиса. Desktop продолжает работать при остановленном сервере.

| Сервис | Адрес в Windows | Хранение |
|---|---|---|
| diagnostics | `127.0.0.1:38741`, состояние в `/v1/status` | SQLite в именованном томе `skynetvs_events`, внутри контейнера `/store` |
| updates | `127.0.0.1:38742`, манифест в `/v1/lab/release.json` | Публичный каталог `%LOCALAPPDATA%\SkynetVS-Server\catalog`, внутри контейнера `/catalog` только для чтения |

У каждого сервиса своя bridge-сеть, доступ к своему хранилищу и политика перезапуска `unless-stopped`. Оба работают с UID/GID 65534, файловой системой только для чтения и без Linux capabilities. Снаружи порты опубликованы исключительно на IPv4 loopback. В Docker Desktop прямой запрос по IP контейнера может пересечь границу bridge-сети. Перед обработкой HTTP адаптер разрешает только локальную проверку и трафик с адреса шлюза своего моста, откуда Docker Desktop передаёт соединение Windows. Это локальная доверенная среда. Процессы пользователя с доступом к localhost могут обратиться к API, а администратор Docker контролирует контейнеры и хранилища.

## Повседневные операции

Развёрнутая конфигурация хранится отдельно от рабочего checkout. Команды PowerShell относятся только к постоянному проекту SkynetVS.

~~~powershell
$root = Join-Path $env:LOCALAPPDATA 'SkynetVS-Server'
$revision = '8cfa2b22cf6aed687a38d9819b1b93f1f10d461d'
$config = "$root/deploy/$revision/server/local/compose.yaml"
$env:SKYNETVS_CATALOG = "$root/catalog"

docker compose -p skynetvs -f $config ps
Invoke-RestMethod http://127.0.0.1:38741/v1/status
docker compose -p skynetvs -f $config logs --tail 40
~~~

Для перезапуска одного сервиса используйте `docker compose -p skynetvs -f $config restart diagnostics` или подставьте `updates`. Для плановой остановки всего проекта используйте `stop`, для запуска — `up -d --wait`. Хранилища переживают пересоздание контейнеров. Параметр `down -v` удаляет том с историей диагностики. После перезагрузки Windows контейнерам требуется работающий Docker Desktop. Автозапуск Docker Desktop определяется настройками пользователя Windows.

Диагностика Desktop 0.6.2 остаётся добровольной. Чтобы направлять события в приёмник, запустите установленный Desktop с переменной окружения `SKYNETVS_DIAGNOSTIC_SYNC=1`. Уже работающий экземпляр использует окружение своего запуска. Для обновлений клиент Lab использует кнопку «Проверить обновления», затем «Скачать пакет». Каталог раздаёт ранее одобренный Lab 0.6.3. Для Preview манифест отсутствует, HTTP 404. Публикация в Lab не разрешает установку в Preview.

## Первый запуск на другом стенде

Требуются Docker Desktop с Linux engine, Git, Python 3.12+ на машине подготовки и публичный ZIP из поставки Desktop 0.6.2. Команды выполняются из корня принятой экспериментальной ветки. Задайте `$root`, `$revision`, `$config` и `$env:SKYNETVS_CATALOG` из предыдущего примера. На новой машине проверьте, что имя проекта и порты 38741/38742 свободны. Для переноса достаточно исходников двух обработчиков, адаптера и закрытой схемы диагностики.

~~~powershell
$package = "$env:USERPROFILE/Downloads/SkynetVS-Desktop-06-Stability/LabServer/catalog/lab/package.zip"
py -3.12 -I -S -B server/local/prepare_catalog.py $package "$root/catalog"
if ($LASTEXITCODE) {throw 'catalog staging'}
$archive = Join-Path $env:TEMP ('sky-server-' + [guid]::NewGuid().ToString('N') + '.zip')
git archive --format=zip "--output=$archive" $revision -- server/local/compose.yaml server/local/Dockerfile server/local/Dockerfile.dockerignore server/local/listen.py server/desktop_updates/serve.py server/diagnostic_sync/receiver.py modules/runtime_observation_trace.py modules/diagnostic_sync/schema.py modules/diagnostic_sync/__init__.py
if ($LASTEXITCODE) {throw 'source export'}
Expand-Archive -LiteralPath $archive -DestinationPath "$root/deploy/$revision"
docker compose -p skynetvs -f $config up -d --build --wait
~~~

Подготовка сверяет точные байты решения владельца из принятого checkpoint, срок действия, размер и SHA-256 ZIP. На диске появляется целый проверенный каталог. Повторный запуск проверяет существующий каталог. Посторонние файлы и несогласованная замена пакета приводят к отказу. Образы собираются по списку разрешённых файлов.

## Выпуски и восстановление

Решение владельца для Lab 0.6.3 истекает **1 января 2027 в 19:06:13 UTC**. Сервер отдаёт публичные байты. Установленный Desktop проверяет подпись своим ключом канала, совместимость, срок действия и хеш полученного пакета. Новый выпуск требует отдельного решения владельца вне сервера. Для следующей публикации подготовьте чистый публичный каталог с проверенными `release.json` и `package.zip` соответствующего канала. Выберите его через `SKYNETVS_CATALOG` и пересоздайте только `updates` командой `up -d --no-deps --force-recreate --wait updates` с теми же `-p` и `-f`. Закрепите выбранный путь в эксплуатационном окружении. Для возврата выберите предыдущий каталог с ещё действующим решением. Закрытые ключи, файлы DPAPI и инструменты подписания остаются у издателя.

Хранение на одном ПК переживает перезапуск, но потеря диска требует резервной копии. Для согласованной файловой копии остановите только `diagnostics`, сохраните содержимое `skynetvs_events`, затем запустите сервис. Публичный каталог можно восстановить из комплекта принятой поставки. Испытана сохранность при перезапуске и пересоздании. Отдельная машина и восстановление после физической потери диска в серию не входили.
