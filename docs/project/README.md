# SkynetVS · состояние и передача работы

Локальный помощник Windows. Владелец сохраняет контроль над действиями и опытом. Цель — собственное понимание, память, рассуждение и обучение с заменяемыми речевыми моделями.

## Где остановились

Ветка `codex/architecture-v2`. [A0](../maintenance/architecture_v2_01/acceptance.md), [A1](../maintenance/architecture_a2/a1-acceptance.md), [A2](../maintenance/architecture_a3/a2-acceptance.md) и [малый опыт внутри A3](../maintenance/a3_final/acceptance-506b841.md) приняты со статусом PASS WITH LIMITATIONS. A3 продолжается. [Диагностический FAIL](../maintenance/architecture_a3_diagnostic/README.md) сохраняется. Действующий Desktop, профили, production и сервер обновлений вне работ. Core 0.56 и A4 не открыты.

В новом чате сверить `git status -sb`, `git rev-parse HEAD`, ветку и задачу владельца. Основная копия на ПК владельца — `C:\Project\SkynetVS`. Испытания только на D:. Следующая проверка — [готовность A3](../maintenance/a3_final/protocol.md). Закрытый диагностический материал вне Git, обучения и настройки. [План](transition.md)

| Какой вопрос | Где ответ |
|---|---|
| Как вернуть основной, исследовательский и выпущенный снимки | [Теги, проверенные SHA и расхождения](../maintenance/architecture_v2_01/README.md) · [Репетиция](../maintenance/architecture_v2_01/restore.md) |
| Что поставлено | [Действующие контракты](contracts.md) · [Операции и ограничения](operations.md). В Lab 0.8.9 есть голосовой путь и отдельный чат с закреплённым Core 0.53 |
| Что доказано в лаборатории | [Исследования](research.md). В 0.55 подтверждён перенос в рамках двух теорий. Совокупная гипотеза получила FAIL. Преимущество адаптации не установлено |
| Какое решение принято | [Архитектура](../architecture/target/README.md) · [Что сохранить и заменить](../architecture/target/decisions.md) |
| Что проверять дальше | [План A0–A7](transition.md) · [Методика](../architecture/target/evaluation.md) · [Идеи владельца](backlog.md) |
| Какие файлы нужны для задачи | [Карта ответственности, исходники и проверки](documentation.md) · [Правила агента](../../AGENTS.md) |

[Последняя вводная исследовательской линии](https://github.com/Daystat-debug/SkynetVS/blob/bbd952d9ad15e7c6a5d47d9151f13591260549bc/docs/project/README.md) сохраняет прежнюю очередь и решения. Исторические планы и разрешения не задают этапы этой ветки.
