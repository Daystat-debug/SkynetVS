# Публикация Desktop Lab 0.8.6

3 декабря 2026 года по разрешению владельца пересоздан только сервис `updates` постоянного Compose-проекта `skynetvs`. На адресе `127.0.0.1:38742` проверены штатная подпись Lab, версия, дерево, размер и SHA-256 полного ZIP, полученного по HTTP. Отдельно получены пакет малой Vosk и дельта от точной базы 0.8.5. Применение полученной дельты воспроизвело байты принятого ZIP. После загрузок сервер повторно вернул тот же манифест. Состояние контейнера — `healthy`. [Результаты HTTP-проверки](published.json) · [Подписанный манифест](release.json)

Рабочий каталог выпуска — `%LOCALAPPDATA%\SkynetVS-Server\catalog-0.8.6-608ca829e477`. Прежний каталог `%LOCALAPPDATA%\SkynetVS-Server\catalog` содержит проверенные ZIP и подписанный манифест 0.8.5. Образ 0.8.6 закреплён локальным тегом `skynetvs-updates:lab-086-608ca829e477`, ID `sha256:3d0c8c2562cd4de49ed96aef3c66641cc3421da1b7f51e2dcd5603ecba69b55d`. Прежний образ сохранён под тегом `skynetvs-updates:recovery-085-872926d4fbda`, ID `sha256:c39bd9300a4435ccee32023787c46b0d6ff03c59588e5ad6d589449e9a8c42b1`.

Для управления действующим сервисом используйте оба зафиксированных Compose-файла. Команда для просмотра состояния:

~~~powershell
$store = Join-Path $env:LOCALAPPDATA SkynetVS-Server
$base = "$store/deploy/8cfa2b22cf6aed687a38d9819b1b93f1f10d461d/server/local/compose.yaml"
$updates = "$store/deploy/updates-0.8.6-608ca829e477/updates.yaml"
docker compose -p skynetvs -f $base -f $updates ps updates
~~~

Для восстановления раздачи 0.8.5 сверить срок и подпись её манифеста, хеш ZIP и ID сохранённого образа. Базовый Compose-файл использует тег `skynetvs-updates:latest`, который на момент публикации по-прежнему указывает на сохранённый прежний образ. При совпадении ID задать `$env:SKYNETVS_CATALOG = "$store/catalog"` и выполнить `docker compose -p skynetvs -f $base up -d --no-deps --no-build --pull never --force-recreate --wait updates`. Затем повторно проверить манифест и ZIP с постоянного адреса. Откат раздачи меняет каталог на сервере. Уже установленные клиентские версии управляются локальным менеджером.
