# CHECKPOINT_SKYNET_MAIN_DIAGNOSTIC_01

Проверенный пакет CS03 опубликован в `main` одним fast-forward коммитом по разовому разрешению владельца проекта. [Интеграционный коммит](https://github.com/Daystat-debug/SkynetVS/commit/69f5b37cacfe530a65905c13071a3367d3a7bac8)

| Проверено | Полный идентификатор |
|---|---|
| Прежний удалённый main и единственный родитель | `1c6ac3040471661837fd6ff900652ef6b4a5e0b3` |
| Новый удалённый main | `69f5b37cacfe530a65905c13071a3367d3a7bac8` |
| Полное дерево, повторно полученное с GitHub | `eb86d86b9db945cadd3ba6704d54fd101151a2fd` |
| Принятый checkpoint CS03 | `bfdc2830e834e811e230fbd488b1f7f8d4b1a4ff` |
| SHA-256 байтов патча из Git | `4c3abcd7e5e2fb8494533a4a297745e4745196e4dec54b89ce7b945e85d278ef` |

В отдельном чистом checkout проверены хеш патча, совпадение всех 16 изменённых путей с манифестом и результат `git write-tree`. После публикации выполнен `git fetch --depth=2` удалённого `refs/heads/main` в пустой репозиторий. Из полученного объекта независимо прочитаны SHA, единственный родитель, дерево и список изменений. Совпадение дерева позволяет использовать измерения CS03; 1 800 вызовов повторно не проводились. [Манифест и патч](https://github.com/Daystat-debug/SkynetVS/tree/bfdc2830e834e811e230fbd488b1f7f8d4b1a4ff/docs/maintenance/client_server_03) · [Принятые проверки](https://github.com/Daystat-debug/SkynetVS/blob/bfdc2830e834e811e230fbd488b1f7f8d4b1a4ff/docs/maintenance/client_server_03/checks.json) · [Первичные измерения](https://github.com/Daystat-debug/SkynetVS/blob/bfdc2830e834e811e230fbd488b1f7f8d4b1a4ff/docs/maintenance/client_server_03/results.json)

Пакет включает подключение в `main.py` и `RuntimeObservationTrace`, клиент с ограниченной очередью в памяти и устойчивым приёмом после COMMIT, локальный приёмник с закрытой схемой, эксплуатационную инструкцию и адресные проверки. Пилот по умолчанию выключен. Перенос пользовательских данных и настроек, исследовательский Core и сборка exe в состав публикации не входят. [Эксплуатация и ограничения](https://github.com/Daystat-debug/SkynetVS/blob/69f5b37cacfe530a65905c13071a3367d3a7bac8/server/diagnostic_sync/README.md)
