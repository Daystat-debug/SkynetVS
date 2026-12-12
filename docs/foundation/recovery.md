# Где находится прежняя система

> Архив A. Команды и ссылки на исходники относятся к [базе afe9673](https://github.com/Daystat-debug/SkynetVS/tree/afe967367b6e799a4896987cc9f89e4f0628f2e8). Для текущего Desktop см. [отчёт B](../desktop/README.md).

Снимок `54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61`, дерево `08feb4bff9a398e366bf55bd949f6891f1803560`, остаётся прямым предком ветки. [Полный состав](https://github.com/Daystat-debug/SkynetVS/tree/54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61) · [прошлое состояние](https://github.com/Daystat-debug/SkynetVS/tree/54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61/docs/project/README.md) · [решения A0](https://github.com/Daystat-debug/SkynetVS/tree/54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61/docs/architecture/target/decisions.md) · [возврат выпуска](https://github.com/Daystat-debug/SkynetVS/tree/54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61/docs/maintenance/architecture_v2_01/restore.md) · [Core 0.55](https://github.com/Daystat-debug/SkynetVS/tree/bbd952d9ad15e7c6a5d47d9151f13591260549bc/docs/maintenance/core_55) · [исследования языка](https://github.com/Daystat-debug/SkynetVS/tree/54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61/docs/maintenance/a3_transfer).

[Ведомость объектов](evidence/history.json.gz) хранит путь, blob и теги с тем же содержимым. [Проверка](https://github.com/Daystat-debug/SkynetVS/blob/afe967367b6e799a4896987cc9f89e4f0628f2e8/ops/history.py) пересчитывает Git ID из байтов, сверяет дерево, перенос семи модулей, открытые фразы и выборку трассы A1. Из 2406 файлов у 2066 есть совпадение по байтам в тегах. Для остальных 340 нужен именно родитель, в том числе для поздней архитектурной линии. Используйте полный клон с историей.

| return/2026-12-12/… | Коммит |
|---|---|
| desktop-lab-0.8.9 | 069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba |
| main | 30516bb093f3775066a381fbace5c5a6544d65f7 |
| research-core-055 | bbd952d9ad15e7c6a5d47d9151f13591260549bc |

## Обоснование замены дерева

Владелец разрешил перенести историческую систему в историю Git целиком. Старый Desktop со своими входами, фоновые службы, native, server, Router, дублирующие обработчики и их упаковка образовывали другую поставку. Совместное сохранение двух систем оставляло независимый путь к действию. Законченные эксперименты, обучение, CLI и документация имели взаимные ссылки и привязки к исходным путям. Их следует воспроизводить в исходном дереве, включая собственную NLU, данные и первичные протоколы. Это сохраняет возможность проверить как исходные успехи, так и отрицательные результаты.

Заменены 2402 отслеживаемых пути родителя, часть занята новыми источниками истины. Оставлены правила работы, атрибуты, исключения и очередь владельца. В рабочей системе сохранены контракты, брокер и выдача разрешения из modules/action_*, четыре модуля A2 из skynet_v2 с переносом импортов, точная копия data/intents.json и пары ID/текст из 958 событий A1. Проверены граф импортов, точка сборки, перечни PYZ, реальные запуски, тесты, ссылки и доступность исходных версий. Новая сборка использует собственное дерево src. Исходники прежней серверной части остались в истории, развёрнутые сервисы не менялись. Неотслеживаемые данные, модели, ключи и явные исключения Git не входят в возврат исходников. Удаление их не выполнялось.

## Репетиция

В отдельном клоне на D: с точным HEAD выполнены проверки A1, A2, переноса, связывания и покрытия A3. Результаты сохранены в [evidence](evidence). Команды после настройки окружения из [инструкции](run.md)

~~~powershell
& $py -I -S -B -X utf8 ops/history.py
if ($LASTEXITCODE) {throw 'inventory'}
$old = Join-Path $lab 'snapshot'
git clone --local --no-hardlinks --no-checkout --single-branch --branch codex/architecture-v2 . $old
if ($LASTEXITCODE) {throw 'clone'}
git -C $old -c core.autocrlf=false checkout --detach 54f45a71ffb9470630d0f7fb3cbbd5ddaae84e61
if ($LASTEXITCODE) {throw 'checkout'}
Push-Location $old
try {
  foreach ($file in 'tools/architecture_a1/check.py','tools/architecture_a2/check.py','tools/a3_transfer/audit.py','tools/a3_binding/binding.py','tools/a3_coverage/coverage.py') {
    & $py -I -S -B -X utf8 $file
    if ($LASTEXITCODE) {throw $file}
  }
} finally {Pop-Location}
~~~

Для возврата к конкретной исторической версии используйте её SHA в отдельном клоне. Не сбрасывайте рабочую ветку. Внешние модели, закрытая разметка и выпущенные пакеты имеют отдельный порядок хранения. Повторный запуск всех прежних исследований, сборка 0.8.9 и работающий сервер в этой проверке не участвовали.
